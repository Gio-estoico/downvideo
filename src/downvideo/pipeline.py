"""The actual work, shared by the CLI and the MCP server.

Every step reports through on_event(dict). Event shapes:
  {"event": "info", "title": str, "duration_s": int|None}
  {"event": "stage", "stage": "download"|"audio"|"model"|"model_download"|"transcribe"}
  {"event": "progress", "stage": str, "percent": int|None, "text": str}
  {"event": "log", "text": str}
  {"event": "embeds", "page": str, "candidates": [str]}   (page with several videos)
Stage "scan" = looking for a video embedded in a web page.
"""
import re
from pathlib import Path

from . import engine, media
from .config import BASE_DIR, FORMATS, MEDIA_EXT, protected_root, resolve


class DownVideoError(RuntimeError):
    """Expected failure with a message meant for the user. `code` = CLI exit code."""

    def __init__(self, msg: str, code: int = 1):
        super().__init__(msg)
        self.code = code


# exit codes (documented in `downvideo guide` and AGENTS.md)
EXIT_OK, EXIT_ERROR, EXIT_USAGE, EXIT_DOWNLOAD, EXIT_TRANSCRIBE, EXIT_CANCELLED = 0, 1, 2, 3, 4, 130

_PCT = re.compile(r"(\d{1,3}(?:\.\d)?)%")


def out_path(src: str, fmt: str, name_as_folder: bool = False) -> str:
    p = Path(src)
    name = p.parent.name if name_as_folder else p.stem
    return str(p.parent / f"{name}.{fmt}")


def check_format(fmt: str) -> str:
    f = (fmt or "txt").lower().lstrip(".")
    if f not in FORMATS:
        raise DownVideoError(f"formato invalido: {fmt} (usa: {', '.join(FORMATS)})", EXIT_USAGE)
    return f


def check_writable(path) -> None:
    d = protected_root(path)
    if d:
        raise DownVideoError(f"carpeta protegida ({d}): no escribo ahi (DOWNVIDEO_PROTECTED).",
                             EXIT_USAGE)


def _throttled(on_event, step: int = 5):
    """Drop progress events that moved less than `step` percent (keeps 0 and 100)."""
    last = {}

    def emit(e: dict):
        if e["event"] == "progress" and e.get("percent") is not None:
            p, prev = e["percent"], last.get(e["stage"], -step)
            if p < 100 and p - prev < step:
                return
            if p == 100 and prev == 100:
                return
            last[e["stage"]] = p
        on_event(e)
    return emit


def _ytdlp_events(on_event):
    on_event = _throttled(on_event)

    def on_line(kind: str, text: str):
        if kind == "info":
            dur, _, title = text.partition(" ")
            try:
                d = round(float(dur))
            except ValueError:
                d = None
            on_event({"event": "info", "title": title, "duration_s": d})
            on_event({"event": "stage", "stage": "download"})
        elif kind == "progress":
            m = _PCT.search(text)
            on_event({"event": "progress", "stage": "download",
                      "percent": int(float(m.group(1))) if m else None,
                      "text": text.replace("[download]", "").strip()})
        else:
            on_event({"event": "log", "text": text})
    return on_line


def _engine_progress(on_event):
    started = []

    def progress(msg: str):
        if msg.startswith("descargando el modelo"):
            on_event({"event": "stage", "stage": "model_download", "text": msg})
        elif msg == "cargando modelo":
            on_event({"event": "stage", "stage": "model"})
        elif msg == "extrayendo audio":
            on_event({"event": "stage", "stage": "audio"})
        else:
            if not started:
                started.append(1)
                on_event({"event": "stage", "stage": "transcribe"})
            m = _PCT.search(msg)
            on_event({"event": "progress", "stage": "transcribe",
                      "percent": int(m.group(1)) if m else None, "text": msg})
    return progress


def transcribe_file(src: str, out: str, fmt: str = "txt", language: str = "auto",
                    model: str = "", on_event=lambda e: None,
                    cancelled=lambda: False) -> dict:
    try:
        return engine.transcribe(src, out, fmt, language, model,
                                 progress=_engine_progress(on_event), cancelled=cancelled)
    except RuntimeError as e:
        code = EXIT_CANCELLED if "cancelado" in str(e) else EXIT_TRANSCRIBE
        raise DownVideoError(str(e), code) from e


def resolve_link(url: str, referer: str = "", on_event=lambda e: None,
                 choose=None) -> tuple:
    """Turn whatever was pasted into a downloadable video URL.

    A link to a page that only *contains* a video (course lesson, blog post,
    landing) is scanned for embedded players. Returns (video_url, referer).
    choose(candidates) -> index picks one when the page has several; without
    it the first is used and the list goes out in an "embeds" event."""
    link = media.normalize_url(url)
    if not link.startswith("http") or media.has_extractor(link):
        return link, referer
    on_event({"event": "stage", "stage": "scan"})
    cands = media.find_embeds(link)
    if not cands:
        return link, referer  # let yt-dlp's generic extractor try
    i = 0
    if len(cands) > 1:
        on_event({"event": "embeds", "page": link, "candidates": cands})
        if choose:
            i = choose(cands)
    on_event({"event": "log", "text": f"video encontrado en la pagina: {cands[i]}"})
    return cands[i], referer or link


def process_link(url: str, folder: str = "", language: str = "auto", fmt: str = "txt",
                 model: str = "", keep_video: bool = True, referer: str = "",
                 name_as_folder: bool = False, on_event=lambda e: None,
                 cancelled=lambda: False, choose=None) -> dict:
    """Download + transcribe. Empty folder: new folder named after the video title,
    and the transcript takes that name."""
    fmt = check_format(fmt)
    dest = resolve(folder) if folder else BASE_DIR
    check_writable(dest)
    auto = not folder
    page = media.normalize_url(url)
    link, referer = resolve_link(url, referer, on_event, choose)
    cmd = media.ytdlp_cmd(link, dest, referer, audio_only=not keep_video,
                          folder_from_title=auto)
    try:
        dl = media.run_ytdlp(cmd, dest, _ytdlp_events(on_event), cancelled)
    except RuntimeError as e:
        code = EXIT_CANCELLED if "cancelado" in str(e) else EXIT_DOWNLOAD
        raise DownVideoError(str(e), code) from e
    if not dl["media"]:
        raise DownVideoError("la descarga no dejo un archivo de audio o video reconocible",
                             EXIT_DOWNLOAD)
    src = dl["media"][0]
    tr = transcribe_file(src, out_path(src, fmt, auto or name_as_folder), fmt, language,
                         model, on_event, cancelled)
    return {"url": link, "pagina": page if page != link else None,
            "carpeta": dl["carpeta"], "video": src,
            "transcripcion": tr["salida"], "notas_sugeridas":
                str(Path(dl["carpeta"]) / f"{Path(dl['carpeta']).name}.md"),
            "detalle": tr}


def pending(root: str, recursive: bool = True) -> list:
    pat = "**/*" if recursive else "*"
    out = []
    for f in sorted(Path(root).glob(pat)):
        if f.suffix.lower() not in MEDIA_EXT or not f.is_file():
            continue
        done = any(Path(out_path(str(f), x, a)).exists() for x in FORMATS for a in (False, True))
        if not done:
            out.append(str(f))
    return out


def video_info(url: str, referer: str = "") -> dict:
    """Title, duration, channel... without downloading."""
    import json
    import subprocess
    import sys
    cmd = [sys.executable, "-m", "yt_dlp", "--no-update", "--no-playlist",
           "--skip-download", "--dump-single-json"]
    dn = media.deno_exe()
    if dn:
        cmd += ["--js-runtimes", f"deno:{dn}"]
    link, referer = resolve_link(url, referer)
    if referer:
        cmd += ["--referer", referer]
    r = subprocess.run(cmd + [link], capture_output=True, text=True,
                       encoding="utf-8", errors="replace",
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise DownVideoError(media.explain_ytdlp_error((r.stderr or "").splitlines()),
                             EXIT_DOWNLOAD)
    d = json.loads(r.stdout)
    return {"titulo": d.get("title"), "duracion_seg": d.get("duration"),
            "canal": d.get("uploader") or d.get("channel"), "fecha": d.get("upload_date"),
            "sitio": d.get("extractor_key"), "url": d.get("webpage_url"),
            "idioma": d.get("language"),
            "capitulos": [{"inicio": c.get("start_time"), "titulo": c.get("title")}
                          for c in (d.get("chapters") or [])]}
