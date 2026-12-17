"""Configuration, all from environment variables (no hardcoded paths).

DOWNVIDEO_DIR        base folder for downloads and relative paths
                     (default: ~/Documents/DownVideo, or ~/DownVideo)
DOWNVIDEO_MODEL      onnx-asr model name (default: nemo-parakeet-tdt-0.6b-v3)
DOWNVIDEO_PROTECTED  folders the server must never write into, separated by ';'
                     (default: none)
DOWNVIDEO_FFMPEG     path to ffmpeg.exe (default: PATH, then the bundled one)
"""
import os
from pathlib import Path

HOME = Path.home()


def _default_dir() -> Path:
    docs = HOME / "Documents"
    return (docs if docs.is_dir() else HOME) / "DownVideo"


BASE_DIR = Path(os.environ.get("DOWNVIDEO_DIR") or _default_dir()).expanduser()
DEFAULT_MODEL = os.environ.get("DOWNVIDEO_MODEL") or "nemo-parakeet-tdt-0.6b-v3"

PROTECTED = [
    os.path.normcase(os.path.abspath(os.path.expanduser(d.strip())))
    for d in (os.environ.get("DOWNVIDEO_PROTECTED") or "").split(";")
    if d.strip()
]

MEDIA_EXT = (".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".wmv", ".flv",
             ".mp3", ".wav", ".m4a", ".flac", ".ogg", ".aac", ".opus", ".wma")
FORMATS = ("txt", "srt", "vtt", "md")

# Languages Parakeet v3 handles. Outside this list, use a Whisper model.
PARAKEET_LANGS = {"bg", "hr", "cs", "da", "nl", "en", "et", "fi", "fr", "de", "el",
                  "hu", "it", "lv", "lt", "mt", "pl", "pt", "ro", "sk", "sl", "es",
                  "sv", "ru", "uk"}


def resolve(path: str) -> Path:
    """Absolute path; relative paths hang from BASE_DIR."""
    p = Path(os.path.expandvars(path)).expanduser()
    return p if p.is_absolute() else BASE_DIR / p


def protected_root(path) -> str:
    """The protected folder that contains `path`, or '' if it is free."""
    r = os.path.normcase(os.path.abspath(str(path)))
    for d in PROTECTED:
        if r == d or r.startswith(d + os.sep):
            return d
    return ""
