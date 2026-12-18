"""External tools: ffmpeg and yt-dlp (both shipped inside the venv)."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from .config import MEDIA_EXT
from .errors import Cancelled

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def ffmpeg_exe() -> str:
    """DOWNVIDEO_FFMPEG, then PATH, then the binary bundled by imageio-ffmpeg."""
    env = os.environ.get("DOWNVIDEO_FFMPEG")
    if env and os.path.isfile(env):
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:
        raise RuntimeError(
            "No encuentro ffmpeg. Instalalo (winget install Gyan.FFmpeg / brew install ffmpeg "
            "/ apt install ffmpeg) o definí DOWNVIDEO_FFMPEG con la ruta al ejecutable."
        ) from e


def deno_exe() -> str:
    """JS runtime yt-dlp needs for YouTube. '' if none is available."""
    try:
        import deno

        p = deno.find_deno_bin()
        if p and os.path.isfile(p):
            return p
    except Exception:  # noqa: BLE001
        pass
    return shutil.which("deno") or ""


def ytdlp_version() -> str:
    """Installed yt-dlp version, or the import error."""
    try:
        from yt_dlp.version import __version__

        return __version__
    except Exception as e:  # noqa: BLE001
        return f"error: {e}"


def normalize_url(video: str) -> str:
    """Full URL (also inside pasted text), bare YouTube ID (11 chars) or bare Vimeo ID."""
    v = video.strip().strip("<>\"'")
    m = re.search(r"https?://\S+", v)
    if m:
        return m.group(0).rstrip(").,;\"'>")
    if "://" in v:
        return v
    if v.isdigit():
        return f"https://player.vimeo.com/video/{v}"
    if len(v) == 11 and re.fullmatch(r"[\w-]{11}", v):
        return f"https://www.youtube.com/watch?v={v}"
    return v


def has_extractor(url: str) -> bool:
    """True if a site-specific yt-dlp extractor handles the URL (not the generic one)."""
    try:
        from yt_dlp.extractor import gen_extractor_classes

        return any(ie.suitable(url) for ie in gen_extractor_classes() if ie.ie_key() != "Generic")
    except Exception:  # noqa: BLE001
        return True  # unknown: let yt-dlp decide


# Video players commonly embedded in course sites, blogs and landing pages.
_EMBEDS = [
    (
        r"(?:youtube(?:-nocookie)?\.com/(?:embed/|watch\?v=|shorts/|live/|v/)|youtu\.be/)"
        r"([\w-]{11})",
        "https://www.youtube.com/watch?v={}",
    ),
    (
        r"(?:player\.vimeo\.com/video/|vimeo\.com/)(\d{6,})(?:\?h=|/)?([0-9a-f]{6,})?",
        None,
    ),  # handled below: keeps the private hash
    (
        r"(?:fast\.wistia\.(?:net|com)/embed/(?:iframe|medias)/|wistia_async_)([a-z0-9]{8,})",
        "https://fast.wistia.net/embed/iframe/{}",
    ),
    (r"loom\.com/(?:share|embed)/([0-9a-f]{32})", "https://www.loom.com/share/{}"),
    (r"(https://player-vz-[\w.-]+\.pandavideo\.com\.br/embed/\?v=[0-9a-f-]{36})", "{}"),
    (r"(https://iframe\.mediadelivery\.net/(?:embed|play)/\d+/[0-9a-f-]{36})", "{}"),
    (r"(https?://[^\s\"'<>]+?\.(?:m3u8|mp4)(?:\?[^\s\"'<>]*)?)", "{}"),
]


def find_embeds(page_url: str, timeout: int = 15) -> list:
    """Video URLs embedded in a web page, in order of appearance, without duplicates."""
    import html
    import urllib.request

    req = urllib.request.Request(
        page_url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
            "Accept-Language": "es,en;q=0.8",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(5_000_000).decode("utf-8", "replace")
    except Exception:  # noqa: BLE001
        return []
    text = html.unescape(raw).replace("\\/", "/")
    found = []
    for pat, tpl in _EMBEDS:
        for m in re.finditer(pat, text, re.I):
            start = m.start()
            if tpl is None:  # vimeo
                vid, h = m.group(1), m.group(2)
                u = f"https://player.vimeo.com/video/{vid}" + (f"?h={h}" if h else "")
            else:
                u = tpl.format(m.group(1))
            found.append((start, u))
    out, seen = [], set()
    for _, u in sorted(found):
        key = re.sub(r"[?&]h=.*", "", u)
        if key not in seen and u != page_url:
            seen.add(key)
            out.append(u)
    return out


def _ytdlp_base(referer: str) -> list:
    """yt-dlp invocation shared by downloads and metadata lookups."""
    cmd = [sys.executable, "-m", "yt_dlp", "--no-update", "--no-playlist"]
    # Without this, piped output uses the Windows code page and drops characters
    # from titles and file paths.
    cmd += ["--encoding", "utf-8"]
    deno = deno_exe()
    if deno:
        cmd += ["--js-runtimes", f"deno:{deno}"]
    if referer:
        cmd += ["--referer", referer]
    return cmd


def metadata(url: str, referer: str = "") -> dict:
    """yt-dlp's JSON for one video, without downloading."""
    r = subprocess.run(
        [*_ytdlp_base(referer), "--skip-download", "--dump-single-json", url],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    if r.returncode != 0:
        raise RuntimeError(explain_ytdlp_error((r.stderr or "").splitlines()))
    return json.loads(r.stdout)


def ytdlp_cmd(
    url: str,
    dest: Path,
    referer: str = "",
    audio_only: bool = False,
    folder_from_title: bool = False,
    quality: int = 0,
    container: str = "",
) -> list:
    """folder_from_title: save into dest/<video title>/ (one folder per video)."""
    ff = ffmpeg_exe()
    name = "%(title).120B [%(id)s].%(ext)s"
    if folder_from_title:
        name = "%(title).80B/" + name
    cmd = [
        *_ytdlp_base(referer),
        "--newline",
        "--ffmpeg-location",
        ff,
        # DV_INFO arrives once metadata is known; DV_FILE carries the final path.
        "--no-simulate",
        "--progress",
        "--print",
        "before_dl:DV_INFO %(duration)s %(title)s",
        "--print",
        "after_move:DV_FILE %(filepath)s",
        "-o",
        str(dest / name),
    ]
    if audio_only:
        cmd += ["-f", "bestaudio/best", "-x", "--audio-format", "m4a"]
    else:
        cmd += ["-f", "bv*+ba/b", "--merge-output-format", container or "mp4"]
        sort = [f"res:{quality}"] if quality else []
        if quality or container:
            sort.append("ext:webm:webm" if container == "webm" else "ext:mp4:m4a")
            cmd += ["-S", ",".join(sort)]
        if container:
            cmd += ["--remux-video", container]  # repackage only, never re-encode
    cmd.append(url)
    return cmd


# Common yt-dlp failures and what to tell the user about each.
_HINTS = [
    (r"Private video|members-only|Join this channel", "El video es privado o solo para miembros."),
    (
        r"Sign in to confirm|not a bot|cookies",
        "YouTube pide iniciar sesión para este video y DownVideo no baja videos con login.",
    ),
    (
        r"Video unavailable|video is unavailable|has been removed|does not exist|404",
        "El video no existe o fue borrado. Revisá el link.",
    ),
    (r"not available in your country|geo", "El video está bloqueado en tu país."),
    (
        r"Unsupported URL",
        "yt-dlp no reconoce ese sitio. Si es un embed, pasá el link del reproductor y el referer.",
    ),
    (
        r"HTTP Error 403",
        "El sitio rechazó la descarga (403). Si es un embed privado, "
        "pasá referer con el dominio del curso.",
    ),
    (
        r"JavaScript runtime|n challenge|nsig",
        "Falta o falló el runtime de JavaScript (deno) que YouTube exige. Corré: downvideo doctor.",
    ),
]


def explain_ytdlp_error(lines: list) -> str:
    """Turn yt-dlp's output into a message a person can act on."""
    errs = [line for line in lines if "ERROR" in line]
    raw = errs[-1] if errs else (lines[-1] if lines else "sin detalle")
    for pat, hint in _HINTS:
        if re.search(pat, raw, re.I):
            return f"{hint} (yt-dlp: {raw[:200]})"
    return (
        f"yt-dlp falló: {raw[:300]}. Si pasa con todos los links, "
        "actualizá yt-dlp: downvideo update"
    )


def run_ytdlp(cmd: list, dest: Path, on_line, cancelled) -> dict:
    """Run yt-dlp; on_line(kind, text) receives 'info' / 'progress' / 'log'."""
    dest.mkdir(parents=True, exist_ok=True)
    p = subprocess.Popen(
        cmd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    tail, files = [], []
    for line in p.stdout:
        line = line.strip()
        if not line:
            continue
        if line.startswith("DV_FILE "):
            files.append(line[8:])
        elif line.startswith("DV_INFO "):
            on_line("info", line[8:])
        elif line.startswith("[download]") and "%" in line:
            on_line("progress", line[:120])
        else:
            tail = [*tail, line[:300]][-30:]
            on_line("log", line[:200])
        if cancelled():
            p.kill()
            raise Cancelled
    rc = p.wait()
    media = [f for f in files if os.path.isfile(f) and f.lower().endswith(MEDIA_EXT)]
    if not media:
        if rc != 0:
            raise RuntimeError(explain_ytdlp_error(tail))
        raise RuntimeError("la descarga no dejó un archivo de audio o video reconocible")
    return {"media": media, "carpeta": str(Path(media[0]).parent)}


def _ffmpeg(args: list, failure: str) -> None:
    """Run ffmpeg; raise RuntimeError with `failure` and the end of its log."""
    r = subprocess.run(
        [ffmpeg_exe(), "-nostdin", "-y", "-v", "error", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=_NO_WINDOW,
    )
    if r.returncode != 0:
        raise RuntimeError(f"{failure}: {(r.stderr or '').strip()[-300:]}")


def strip_audio(media: str) -> None:
    """Remove the audio track in place, without re-encoding the video."""
    p = Path(media)
    tmp = p.with_name(f"{p.stem}.mute{p.suffix}")
    try:
        _ffmpeg(
            ["-i", media, "-map", "0:v", "-c", "copy", str(tmp)], "ffmpeg no pudo quitar el audio"
        )
    except RuntimeError:
        tmp.unlink(missing_ok=True)
        raise
    os.replace(tmp, p)


def to_wav16k(media: str, wav: str) -> None:
    """Extract the audio as 16 kHz mono WAV, the input the models expect."""
    _ffmpeg(
        ["-i", media, "-vn", "-ac", "1", "-ar", "16000", wav],
        f"ffmpeg no pudo leer el audio de {Path(media).name}",
    )
