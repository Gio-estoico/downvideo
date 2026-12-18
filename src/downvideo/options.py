"""Download choices: qualities with their size, containers and a time estimate.

The estimate uses the speed measured on the previous download; with no history
there is no estimate.
"""

import json
import os
from pathlib import Path

CONTAINERS = ("mp4", "mkv", "webm")


def _has_video(f: dict) -> bool:
    return f.get("vcodec") != "none" and bool(f.get("height"))


def _res(f: dict) -> int:
    """yt-dlp's "res": the smaller side, so a vertical 720x1280 video is 720p."""
    return min(f.get("width") or f["height"], f["height"])


def _size(f: dict, duration) -> int:
    exact = f.get("filesize") or f.get("filesize_approx")
    if exact:
        return int(exact)
    return int((f.get("tbr") or 0) * 125 * (duration or 0))  # kbit/s -> bytes


def _best(formats: list, ext: str):
    return max(formats, key=lambda f: (f.get("ext") == ext, f.get("tbr") or f.get("abr") or 0))


def qualities(info: dict) -> list:
    """[{"res": 720, "bytes": int (0 = unknown)}], best first."""
    formats = info.get("formats") or [info]
    duration = info.get("duration")
    audios = [f for f in formats if f.get("vcodec") == "none" and f.get("acodec") != "none"]
    audio = _size(_best(audios, "m4a"), duration) if audios else 0
    by_res = {}
    for f in formats:
        if _has_video(f):
            by_res.setdefault(_res(f), []).append(f)
    out = []
    for res in sorted(by_res, reverse=True):
        v = _best(by_res[res], "mp4")
        size = _size(v, duration)
        if size and v.get("acodec") == "none":
            size += audio
        out.append({"res": res, "bytes": size})
    return out


def containers(info: dict, res: int = 0) -> list:
    """webm only when the source already has it: nothing is ever re-encoded."""
    formats = info.get("formats") or [info]
    webm = [f for f in formats if f.get("ext") == "webm"]
    video = any(_has_video(f) and (not res or _res(f) == res) for f in webm)
    audio = any(f.get("acodec") not in (None, "none") for f in webm)
    return ["mp4", "mkv"] + (["webm"] if video and audio else [])


# -- speed history ---------------------------------------------------------
def _speed_file() -> Path:
    base = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".cache")
    return Path(base) / "downvideo" / "speed.json"


def save_speed(size: int, seconds: float) -> None:
    """Skip runs too short to mean anything (e.g. already downloaded)."""
    if seconds < 1 or size < 500_000:
        return
    try:
        f = _speed_file()
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"bytes_per_second": size / seconds}), encoding="utf-8")
    except OSError:
        pass


def load_speed() -> float:
    try:
        return float(json.loads(_speed_file().read_text(encoding="utf-8"))["bytes_per_second"])
    except (OSError, ValueError, KeyError, TypeError):
        return 0.0


def describe(size: int, speed: float) -> str:
    """'~120 MB · ~40 s' with whatever is actually known."""
    parts = []
    if size:
        parts.append(f"~{size / 1e6:.0f} MB" if size >= 1e7 else f"~{size / 1e6:.1f} MB")
    if size and speed:
        s = max(1, round(size / speed))
        parts.append(f"~{s} s" if s < 90 else f"~{round(s / 60)} min")
    return " · ".join(parts) or "tamaño sin dato"
