"""Configuration: flags win over environment variables, those over saved settings.

Saved settings (folder, language, model) live in settings.json in the user's
app-data folder; DOWNVIDEO_SETTINGS points somewhere else.

DOWNVIDEO_DIR        base folder for downloads and relative paths
                     (default: ~/Documents/DownVideo, or ~/DownVideo)
DOWNVIDEO_MODEL      onnx-asr model name (default: nemo-parakeet-tdt-0.6b-v3)
DOWNVIDEO_PROTECTED  folders the server must never write into, separated by ';'
                     (default: none)
DOWNVIDEO_FFMPEG     path to ffmpeg.exe (default: PATH, then the bundled one)
"""

import json
import os
from pathlib import Path

HOME = Path.home()
PARAKEET = "nemo-parakeet-tdt-0.6b-v3"
WHISPER = "onnx-community/whisper-large-v3-turbo"


def _default_dir() -> Path:
    docs = HOME / "Documents"
    return (docs if docs.is_dir() else HOME) / "DownVideo"


def settings_file() -> Path:
    """settings.json in the app-data folder, unless DOWNVIDEO_SETTINGS overrides it."""
    env = os.environ.get("DOWNVIDEO_SETTINGS")
    if env:
        return Path(env)
    base = os.environ.get("APPDATA") or str(HOME / ".config")
    return Path(base) / "downvideo" / "settings.json"


def settings() -> dict:
    """Saved settings; a missing or damaged file means none."""
    try:
        d = json.loads(settings_file().read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_setting(key: str, value: str) -> None:
    """Store one setting, replacing the file atomically."""
    d = settings()
    d[key] = value
    f = settings_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, f)


# The three defaults below are read on every use, so a change applies at once,
# including in a running MCP server.
def base_dir() -> Path:
    return Path(
        os.environ.get("DOWNVIDEO_DIR") or settings().get("folder") or _default_dir()
    ).expanduser()


def default_model() -> str:
    return os.environ.get("DOWNVIDEO_MODEL") or settings().get("model") or PARAKEET


def default_lang() -> str:
    return settings().get("lang") or "auto"


PROTECTED = [
    os.path.normcase(os.path.abspath(os.path.expanduser(d.strip())))
    for d in (os.environ.get("DOWNVIDEO_PROTECTED") or "").split(";")
    if d.strip()
]

MEDIA_EXT = (
    ".mp4",
    ".mkv",
    ".webm",
    ".mov",
    ".avi",
    ".m4v",
    ".wmv",
    ".flv",
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".ogg",
    ".aac",
    ".opus",
    ".wma",
)
FORMATS = ("txt", "srt", "vtt", "md")

# Languages Parakeet v3 handles. Outside this list, use a Whisper model.
PARAKEET_LANGS = {
    "bg",
    "hr",
    "cs",
    "da",
    "nl",
    "en",
    "et",
    "fi",
    "fr",
    "de",
    "el",
    "hu",
    "it",
    "lv",
    "lt",
    "mt",
    "pl",
    "pt",
    "ro",
    "sk",
    "sl",
    "es",
    "sv",
    "ru",
    "uk",
}


def short(path) -> str:
    """For the screen: the user's home shows as ~, so no user name appears."""
    p = Path(path)
    try:
        return str(Path("~") / p.relative_to(HOME))
    except ValueError:
        return str(p)


def set_folder(text: str) -> Path:
    """Validate, create and remember the download folder. ValueError explains why not."""
    raw = text.strip().strip("\"'")  # Windows "Copy as path" adds quotes
    p = Path(os.path.expandvars(raw)).expanduser()
    if not raw or not p.is_absolute():
        raise ValueError("escribí la ruta completa, por ejemplo " + short(_default_dir()))
    if protected_root(p):
        raise ValueError("esa carpeta está protegida (DOWNVIDEO_PROTECTED)")
    try:
        p.mkdir(parents=True, exist_ok=True)
        probe = p / ".downvideo-write-test"
        probe.write_text("", encoding="utf-8")
        probe.unlink()
    except OSError as e:
        raise ValueError(f"no puedo escribir ahí: {e.strerror or e}") from e
    save_setting("folder", str(p))
    return p


def resolve(path: str) -> Path:
    """Absolute path; relative paths hang from the download folder."""
    p = Path(os.path.expandvars(path)).expanduser()
    return p if p.is_absolute() else base_dir() / p


def protected_root(path) -> str:
    """The protected folder that contains `path`, or '' if it is free."""
    r = os.path.normcase(os.path.abspath(str(path)))
    for d in PROTECTED:
        if r == d or r.startswith(d + os.sep):
            return d
    return ""
