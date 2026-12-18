"""English -> Spanish subtitles with opus-mt-en-es (quantized ONNX, CPU).

The model (~117 MB) is downloaded on first use and runs offline afterwards.
"""

import json
import re
import threading
from pathlib import Path

REPO = "Xenova/opus-mt-en-es"  # ONNX export of Helsinki-NLP/opus-mt-en-es (Apache 2.0)
REVISION = "4b002a4c7edd54a7ced58877258b87f7efd3f892"  # the tested files
FILES = [
    "vocab.json",
    "source.spm",
    "onnx/encoder_model_quantized.onnx",
    "onnx/decoder_model_quantized.onnx",
]
EOS, PAD, BEAMS = 0, 65000, 4

_lock = threading.Lock()
_model = {}  # one per process (the MCP server stays alive)

_ENGLISH = {
    "the",
    "and",
    "is",
    "are",
    "was",
    "you",
    "of",
    "to",
    "that",
    "it",
    "he",
    "this",
    "with",
    "his",
    "have",
    "not",
    "what",
    "we",
    "they",
    "so",
}
_SPANISH = {
    "que",
    "de",
    "el",
    "la",
    "los",
    "las",
    "y",
    "es",
    "un",
    "una",
    "por",
    "con",
    "pero",
    "como",
    "para",
    "lo",
    "se",
    "del",
    "porque",
    "yo",
}


def language_of(text: str) -> str:
    """'en', 'es' or '' (something else, or too little text to tell)."""
    words = re.findall(r"[^\W\d_]+", text.lower())
    if not words:
        return ""
    en = sum(w in _ENGLISH for w in words) / len(words)
    es = sum(w in _SPANISH for w in words) / len(words)
    if max(en, es) < 0.12:
        return ""
    return "en" if en > es else "es"


def _path(cache_dir, local: bool) -> Path:
    from huggingface_hub import snapshot_download

    return Path(
        snapshot_download(
            REPO,
            revision=REVISION,
            allow_patterns=FILES,
            cache_dir=cache_dir,
            local_files_only=local,
        )
    )


def cached_path(cache_dir=None):
    """Folder of the downloaded model, or None."""
    try:
        p = _path(cache_dir, True)
    except Exception:  # noqa: BLE001
        return None
    return p if all((p / f).is_file() for f in FILES) else None


def _load(on_download=lambda: None, cache_dir=None) -> dict:
    with _lock:
        if not _model:
            import onnxruntime as ort
            import sentencepiece as spm

            path = cached_path(cache_dir)
            if path is None:
                on_download()
                path = _path(cache_dir, False)
            vocab = json.loads((path / "vocab.json").read_text(encoding="utf-8"))

            def session(name):
                return ort.InferenceSession(
                    str(path / f"onnx/{name}_model_quantized.onnx"),
                    providers=["CPUExecutionProvider"],
                )

            _model.update(
                vocab=vocab,
                pieces={i: p for p, i in vocab.items()},
                # bytes, not a path: the native library fails on non-ASCII folders
                sp=spm.SentencePieceProcessor(model_proto=(path / "source.spm").read_bytes()),
                enc=session("encoder"),
                dec=session("decoder"),
            )
    return _model


def _sentence(m: dict, text: str) -> str:
    """Beam search over one sentence."""
    import numpy as np

    vocab = m["vocab"]
    ids = [vocab.get(p, vocab["<unk>"]) for p in m["sp"].encode(text, out_type=str)] + [EOS]
    x = np.array([ids], dtype=np.int64)
    mask = np.ones_like(x)
    hidden = m["enc"].run(None, {"input_ids": x, "attention_mask": mask})[0]
    beams, done = [([PAD], 0.0)], []
    for _ in range(min(200, len(ids) * 3 + 10)):
        logits = m["dec"].run(
            ["logits"],
            {
                "input_ids": np.array([b for b, _ in beams], dtype=np.int64),
                "encoder_hidden_states": np.repeat(hidden, len(beams), 0),
                "encoder_attention_mask": np.repeat(mask, len(beams), 0),
            },
        )[0][:, -1]
        logits[:, PAD] = -1e9
        logp = logits - logits.max(-1, keepdims=True)
        logp -= np.log(np.exp(logp).sum(-1, keepdims=True))
        candidates = [
            ([*seq, int(t)], score + float(row[t]))
            for (seq, score), row in zip(beams, logp, strict=False)
            for t in np.argsort(row)[-BEAMS * 2 :]
        ]
        beams = []
        for seq, score in sorted(candidates, key=lambda c: -c[1]):
            if seq[-1] == EOS:
                done.append((seq[1:-1], score / (len(seq) - 1)))
            else:
                beams.append((seq, score))
            if len(beams) == BEAMS:
                break
        if len(done) >= BEAMS:
            break
    best = max(done, key=lambda d: d[1])[0] if done else beams[0][0][1:]
    return "".join(m["pieces"][i] for i in best).replace("\u2581", " ").strip()


def read_srt(path: str) -> list:
    """[(time line, text)] for every cue of a .srt file."""
    blocks = Path(path).read_text(encoding="utf-8").strip().split("\n\n")
    return [(lines[1], " ".join(lines[2:])) for b in blocks if len(lines := b.split("\n")) > 2]


def _spread(words: list, cues: list) -> list:
    """Share the translated words among the cues of one sentence: [(time line, text)].

    A cue that gets no word hands its time to the previous one."""
    total, seen, start, out = sum(len(t) for _, t in cues) or 1, 0, 0, []
    for times, text in cues:
        seen += len(text)
        end = round(len(words) * seen / total)
        if end > start:
            out.append((times, " ".join(words[start:end])))
        elif out:
            out[-1] = (out[-1][0].split(" --> ")[0] + " --> " + times.split(" --> ")[1], out[-1][1])
        start = max(start, end)
    return out


def translate_srt(
    src: str, dst: str, on_percent=lambda p: None, on_download=lambda: None, cache_dir=None
) -> None:
    """Write a Spanish copy of an English .srt, keeping its timing."""
    cues = read_srt(src)
    groups, current = [], []
    for cue in cues:  # join cues until the sentence ends
        current.append(cue)
        if cue[1].endswith((".", "?", "!")) or len(current) == 8:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    m = _load(on_download, cache_dir)
    out = []
    for i, group in enumerate(groups, 1):
        text = " ".join(t for _, t in group)
        # one sentence at a time: the model drops sentences when given a paragraph
        spanish = " ".join(_sentence(m, s) for s in re.split(r"(?<=[.?!])\s+", text))
        out += _spread(spanish.split(), group)
        on_percent(int(i / len(groups) * 100))
    Path(dst).write_text(
        "".join(f"{n}\n{times}\n{text}\n\n" for n, (times, text) in enumerate(out, 1)),
        encoding="utf-8",
    )
