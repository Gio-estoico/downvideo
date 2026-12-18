"""Speech-to-text with onnx-asr. Default: NVIDIA Parakeet TDT 0.6B v3.

One model per process, loaded on first use. GPU (CUDA) when onnxruntime-gpu is
installed and works, CPU otherwise.
"""

import contextlib
import os
import re
import tempfile
import threading
import time
from pathlib import Path

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from .config import default_lang, default_model
from .errors import Cancelled
from .media import to_wav16k

LATIN_LANGS = {
    "es",
    "en",
    "pt",
    "fr",
    "de",
    "it",
    "nl",
    "ro",
    "pl",
    "cs",
    "sk",
    "sl",
    "hr",
    "hu",
    "fi",
    "sv",
    "da",
    "et",
    "lv",
    "lt",
    "mt",
}
# Non-Latin script fragments: Parakeet sometimes hallucinates these on noisy audio.
NON_LATIN = re.compile(
    r"[\u0370-\u03FF\u0400-\u04FF\u0590-\u06FF\u3040-\u30FF\u4E00-\u9FFF]+"
    r"[\s\u0370-\u03FF\u0400-\u04FF]*"
)

_lock = threading.Lock()  # one transcription at a time: GPU memory is shared
_models = {}


def providers() -> list:
    import onnxruntime as ort

    ort.set_default_logger_severity(3)  # errors only; the graph warnings are noise
    if hasattr(ort, "preload_dlls"):
        with contextlib.suppress(Exception):
            ort.preload_dlls()  # loads CUDA/cuDNN from the nvidia-* wheels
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
    """The model with voice activity detection, cached for the whole process."""
    import onnx_asr

    name = name or default_model()
    if name not in _models:
        prov = providers()
        _models[name] = onnx_asr.load_model(name, providers=prov).with_vad(
            onnx_asr.load_vad("silero", providers=prov)
        )
    return _models[name]


def _hms(sec: float, comma: bool = True) -> str:
    """Subtitle timestamp: HH:MM:SS,mmm (SRT) or HH:MM:SS.mmm (VTT)."""
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    ms = int((sec - int(sec)) * 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{',' if comma else '.'}{ms:03d}"


def _line(fmt: str, i: int, start: float, end: float, text: str) -> str:
    """One entry of the output file in the given format."""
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
    for tok, t in zip(tokens, times, strict=False):
        if tok.startswith(" ") or not words:
            words.append([seg.start + t, tok.strip()])
        else:
            words[-1][1] += tok
    cues, cur = [], []
    for start, word in words:
        if cur:
            text = " ".join(w for _, w in cur)
            if (
                text.endswith((".", "?", "!"))
                or len(text) + 1 + len(word) > CUE_CHARS
                or start - cur[0][0] > CUE_SECONDS
            ):
                cues.append((cur[0][0], start, text))
                cur = []
        cur.append((start, word))
    if cur:
        cues.append((cur[0][0], seg.end, " ".join(w for _, w in cur)))
    return cues


def transcribe(
    media: str,
    out: str,
    fmt: str = "txt",
    language: str = "auto",
    model: str = "",
    progress=lambda stage, percent=None, text="": None,
    cancelled=lambda: False,
    subtitles: str = "",
) -> dict:
    """Write the transcript of `media` to `out`, plus an .srt at `subtitles` if given.

    The transcript is written as segments arrive, so a cancelled run keeps what
    it had. `progress` receives the stage name and, while transcribing, a percent.
    """
    started = time.time()
    model = model or default_model()
    if (language or "auto") == "auto":
        language = default_lang()
    lang = "" if language == "auto" else language.lower()[:2]
    handle, wav = tempfile.mkstemp(suffix=".wav")
    os.close(handle)
    filtered = 0

    def clean(text: str) -> tuple:
        """(text, whether non-Latin noise was removed)."""
        if lang in LATIN_LANGS and NON_LATIN.search(text):
            return NON_LATIN.sub("[?] ", text).strip(), True
        return text, False

    try:
        progress("audio")
        to_wav16k(media, wav)
        import soundfile as sf

        duration = sf.info(wav).duration
        with _lock:
            if model_cached(model):
                progress("model")
            else:
                progress(
                    "model_download",
                    text=f"descargando el modelo {model} (~700 MB, solo la primera vez)",
                )
            recognizer = load(model)
            kwargs = {"language": lang} if "whisper" in model.lower() and lang else {}
            Path(out).parent.mkdir(parents=True, exist_ok=True)
            count, last_percent, cues = 0, -1, []
            timed = fmt in ("srt", "vtt")
            srt = subtitles if subtitles and Path(subtitles) != Path(out) else ""
            with open(out, "w", encoding="utf-8") as f:
                if fmt == "vtt":
                    f.write("WEBVTT\n\n")
                elif fmt == "md":
                    f.write(f"# {Path(media).stem}\n\n")
                for seg in recognizer.with_timestamps().recognize(wav, **kwargs):
                    if cancelled():
                        raise Cancelled
                    pieces = _cues(seg) if timed or srt else []
                    whole = [(seg.start, seg.end, seg.text.strip())]
                    for begin, end, raw in pieces if timed else whole:
                        text, noisy = clean(raw)
                        filtered += noisy
                        if text:
                            count += 1
                            f.write(_line(fmt, count, begin, end, text))
                    for begin, end, raw in pieces if srt else []:
                        if text := clean(raw)[0]:
                            cues.append(_line("srt", len(cues) + 1, begin, end, text))
                    percent = min(99, int(seg.end / duration * 100)) if duration else 0
                    if percent >= last_percent + 5:
                        last_percent = percent
                        progress(
                            "transcribe",
                            percent,
                            f"{percent}% ({int(seg.end)}s de {int(duration)}s)",
                        )
            if cues:  # without speech there is no subtitle file
                Path(srt).write_text("".join(cues), encoding="utf-8")
        return {
            "media": media,
            "salida": out,
            "formato": fmt,
            "segmentos": count,
            "duracion_seg": round(duration, 1),
            "segundos_proceso": round(time.time() - started, 1),
            "modelo": model,
            "dispositivo": device(),
            "alucinaciones_filtradas": filtered,
            "bytes": os.path.getsize(out),
        }
    finally:
        with contextlib.suppress(OSError):
            os.remove(wav)
