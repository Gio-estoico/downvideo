"""Speech-to-text with onnx-asr. Default: NVIDIA Parakeet TDT 0.6B v3.

One model per process, loaded on first use. GPU (CUDA) when onnxruntime-gpu is
installed and works, CPU otherwise.
"""
import os
import re
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from .config import default_lang, default_model
from .media import to_wav16k

LATIN_LANGS = {"es", "en", "pt", "fr", "de", "it", "nl", "ro", "pl", "cs", "sk", "sl", "hr",
               "hu", "fi", "sv", "da", "et", "lv", "lt", "mt"}
# Non-Latin script fragments: Parakeet sometimes hallucinates these on noisy audio.
NON_LATIN = re.compile(r"[\u0370-\u03FF\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF]+"
                       r"[\s\u0370-\u03FF\u0400-\u04FF]*")

_lock = threading.Lock()      # one transcription at a time (GPU memory)
_models = {}


def providers() -> list:
    import onnxruntime as ort
    ort.set_default_logger_severity(3)  # errors only; the graph warnings are noise
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()  # loads CUDA/cuDNN from the nvidia-* wheels
        except Exception:  # noqa: BLE001
            pass
    avail = ort.get_available_providers()
    return [p for p in ("CUDAExecutionProvider", "CPUExecutionProvider") if p in avail]


def device() -> str:
    try:
        return "cuda" if "CUDAExecutionProvider" in providers() else "cpu"
    except Exception as e:  # noqa: BLE001
        return f"error: {e}"


def model_cached(name: str = "") -> bool:
    """True if the model is already in the Hugging Face cache (no download needed)."""
    try:
        from huggingface_hub import scan_cache_dir
        # onnx-asr aliases ("nemo-parakeet-tdt-0.6b-v3") map to hub repos
        # like "istupakov/parakeet-tdt-0.6b-v3-onnx".
        key = (name or default_model()).split("/")[-1].lower().removeprefix("nemo-")
        return any(key in r.repo_id.lower() for r in scan_cache_dir().repos)
    except Exception:  # noqa: BLE001
        return False


def load(name: str = ""):
    import onnx_asr
    name = name or default_model()
    if name not in _models:
        prov = providers()
        _models[name] = onnx_asr.load_model(name, providers=prov).with_vad(
            onnx_asr.load_vad("silero", providers=prov))
    return _models[name]


def _hms(sec: float, comma: bool = True) -> str:
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    ms = int((sec - int(sec)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{ms:03d}"


def _line(fmt: str, i: int, start: float, end: float, text: str) -> str:
    if fmt == "srt":
        return f"{i}\n{_hms(start)} --> {_hms(end)}\n{text}\n\n"
    if fmt == "vtt":
        return f"{_hms(start, False)} --> {_hms(end, False)}\n{text}\n\n"
    if fmt == "md":
        return f"**[{_hms(start).split(',')[0]}]** {text}\n\n"
    h, r = divmod(int(start), 3600)
    m, s = divmod(r, 60)
    stamp = f"{h:d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"
    return f"[{stamp}] {text}\n"  # txt: one timestamp per segment


CUE_CHARS, CUE_SECONDS = 84, 6.0  # two subtitle lines, readable time


def _cues(seg) -> list:
    """(start, end, text) pieces of a speech segment, short enough for subtitles.

    Cuts after a sentence, or before a word that would make the cue too long.
    Without word timestamps the segment stays whole."""
    tokens, times = getattr(seg, "tokens", None), getattr(seg, "timestamps", None)
    if not tokens or not times:
        return [(seg.start, seg.end, seg.text.strip())]
    words = []  # [start, text]
    for tok, t in zip(tokens, times):
        if tok.startswith(" ") or not words:
            words.append([seg.start + t, tok.strip()])
        else:
            words[-1][1] += tok
    cues, cur = [], []
    for start, word in words:
        if cur:
            text = " ".join(w for _, w in cur)
            if (text.endswith((".", "?", "!")) or len(text) + 1 + len(word) > CUE_CHARS
                    or start - cur[0][0] > CUE_SECONDS):
                cues.append((cur[0][0], start, text))
                cur = []
        cur.append((start, word))
    if cur:
        cues.append((cur[0][0], seg.end, " ".join(w for _, w in cur)))
    return cues


def transcribe(media: str, out: str, fmt: str = "txt", language: str = "auto",
               model: str = "", progress=lambda msg: None, cancelled=lambda: False,
               subtitles: str = "") -> dict:
    t0 = time.time()
    model = model or default_model()
    if (language or "auto") == "auto":
        language = default_lang()
    lang = language.lower()[:2]
    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False).name
    try:
        progress("extrayendo audio")
        to_wav16k(media, tmp)
        import soundfile as sf
        dur = sf.info(tmp).duration
        with _lock:
            if not model_cached(model):
                progress(f"descargando el modelo {model} (~700 MB, solo la primera vez)")
            else:
                progress("cargando modelo")
            m = load(model)
            kwargs = {}
            if "whisper" in model.lower() and lang != "au":
                kwargs["language"] = lang
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            n = filtered = 0
            last = -1
            srt = subtitles if subtitles and Path(subtitles) != Path(out) else ""
            cues = []
            with open(out, "w", encoding="utf-8") as f:
                if fmt == "vtt":
                    f.write("WEBVTT\n\n")
                elif fmt == "md":
                    f.write(f"# {Path(media).stem}\n\n")
                for seg in m.with_timestamps().recognize(tmp, **kwargs):
                    if cancelled():
                        raise RuntimeError("cancelado por el usuario")
                    pieces = (_cues(seg) if fmt in ("srt", "vtt") or srt
                              else [(seg.start, seg.end, seg.text.strip())])

                    def clean(text):
                        nonlocal filtered
                        if lang in LATIN_LANGS and NON_LATIN.search(text):
                            filtered += 1
                            text = NON_LATIN.sub("[?] ", text).strip()
                        return text

                    if fmt in ("srt", "vtt"):
                        for begin, stop, text in pieces:
                            if text := clean(text):
                                n += 1
                                f.write(_line(fmt, n, begin, stop, text))
                    elif whole := clean(seg.text.strip()):
                        n += 1
                        f.write(_line(fmt, n, seg.start, seg.end, whole))
                    if srt:
                        for begin, stop, text in pieces:
                            if text := clean(text):
                                cues.append(_line("srt", len(cues) + 1, begin, stop, text))
                    pct = min(99, int(seg.end / dur * 100)) if dur else 0
                    if pct >= last + 5:
                        last = pct
                        progress(f"{pct}% ({int(seg.end)}s de {int(dur)}s)")
            if cues:  # no speech: no empty subtitle file
                Path(srt).write_text("".join(cues), encoding="utf-8")
        return {
            "media": media, "salida": out, "formato": fmt, "segmentos": n,
            "duracion_seg": round(dur, 1), "segundos_proceso": round(time.time() - t0, 1),
            "modelo": model, "dispositivo": device(),
            "alucinaciones_filtradas": filtered, "bytes": os.path.getsize(out),
        }
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass
