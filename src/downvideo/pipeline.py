"""The actual work, shared by the CLI and the MCP server.

Every step reports through on_event(dict). Event shapes:
  {"event": "info", "title": str, "duration_s": int|None}
  {"event": "stage", "stage": "download"|"audio"|"model"|"model_download"|"transcribe"}
  {"event": "progress", "stage": str, "percent": int|None, "text": str}
  {"event": "log", "text": str}
  {"event": "embeds", "page": str, "candidates": [str]}   (page with several videos)
Stage "scan" = looking for a video embedded in a web page.
"""

import os
import re
import time
from pathlib import Path

from . import engine, media, options, translate
from .config import FORMATS, MEDIA_EXT, base_dir, protected_root, resolve
from .errors import (
    EXIT_CANCELLED,
    EXIT_DOWNLOAD,
    EXIT_ERROR,
    EXIT_TRANSCRIBE,
    EXIT_USAGE,
    Cancelled,
    DownVideoError,
)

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
        raise DownVideoError(
            f"carpeta protegida ({d}): no escribo ahi (DOWNVIDEO_PROTECTED).", EXIT_USAGE
        )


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


def ytdlp_events(on_event):
    """Adapt yt-dlp output lines (see media.run_ytdlp) into pipeline events."""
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
            on_event(
                {
                    "event": "progress",
                    "stage": "download",
                    "percent": int(float(m.group(1))) if m else None,
                    "text": text.replace("[download]", "").strip(),
                }
            )
        else:
            on_event({"event": "log", "text": text})

    return on_line


def _engine_progress(on_event):
    """Adapt engine progress calls into pipeline events."""
    transcribing = False

    def progress(stage: str, percent=None, text: str = ""):
        nonlocal transcribing
        if stage != "transcribe":
            event = {"event": "stage", "stage": stage}
            on_event({**event, "text": text} if text else event)
            return
        if not transcribing:
            transcribing = True
            on_event({"event": "stage", "stage": stage})
        on_event({"event": "progress", "stage": stage, "percent": percent, "text": text})

    return progress


def transcribe_file(
    src: str,
    out: str,
    fmt: str = "txt",
    language: str = "auto",
    model: str = "",
    on_event=lambda e: None,
    cancelled=lambda: False,
    subtitles: str = "",
) -> dict:
    """Transcribe a local file into `out`, plus an .srt at `subtitles` if given."""
    try:
        return engine.transcribe(
            src,
            out,
            fmt,
            language,
            model,
            progress=_engine_progress(on_event),
            cancelled=cancelled,
            subtitles=subtitles,
        )
    except Cancelled as e:
        raise DownVideoError(str(e), EXIT_CANCELLED) from e
    except RuntimeError as e:
        raise DownVideoError(str(e), EXIT_TRANSCRIBE) from e


def resolve_link(url: str, referer: str = "", on_event=lambda e: None, choose=None) -> tuple:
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
    on_event(
        {"event": "log", "topic": "found", "text": f"video encontrado en la pagina: {cands[i]}"}
    )
    return cands[i], referer or link


def process_link(
    url: str,
    *,
    folder: str = "",
    language: str = "auto",
    fmt: str = "txt",
    model: str = "",
    keep_video: bool = True,
    referer: str = "",
    name_as_folder: bool = False,
    on_event=lambda e: None,
    cancelled=lambda: False,
    choose=None,
    quality: int = 0,
    container: str = "",
    audio: bool = True,
    resolved: str = "",
    subtitles="",
) -> dict:
    """Download and transcribe one link.

    An empty folder creates one named after the video title, and the transcript
    takes that name. `resolved` skips the page scan when probe() already did it.
    `subtitles` is "" (none), "original" or "es".
    """
    fmt = check_format(fmt)
    dest = resolve(folder) if folder else base_dir()
    check_writable(dest)
    auto = not folder
    page = media.normalize_url(url)
    if container and container not in options.CONTAINERS:
        raise DownVideoError(
            f"contenedor invalido: {container} (usa: {', '.join(options.CONTAINERS)})", EXIT_USAGE
        )
    if resolved:
        link = resolved
    else:
        link, referer = resolve_link(url, referer, on_event, choose)
    cmd = media.ytdlp_cmd(
        link,
        dest,
        referer,
        audio_only=not keep_video,
        folder_from_title=auto,
        quality=quality,
        container=container,
    )
    events, started = ytdlp_events(on_event), [time.time()]

    def on_line(kind: str, text: str):
        if kind == "info":  # sent right before the download, so speed excludes the lookup
            started[0] = time.time()
        events(kind, text)

    try:
        dl = media.run_ytdlp(cmd, dest, on_line, cancelled)
    except Cancelled as e:
        raise DownVideoError(str(e), EXIT_CANCELLED) from e
    except RuntimeError as e:
        raise DownVideoError(str(e), EXIT_DOWNLOAD) from e
    if not dl["media"]:
        raise DownVideoError(
            "la descarga no dejo un archivo de audio o video reconocible", EXIT_DOWNLOAD
        )
    src = dl["media"][0]
    options.save_speed(Path(src).stat().st_size, time.time() - started[0])
    # same name as the video, so players such as VLC load it on their own
    srt = out_path(src, "srt") if subtitles else ""
    tr = transcribe_file(
        src,
        out_path(src, fmt, auto or name_as_folder),
        fmt,
        language,
        model,
        on_event,
        cancelled,
        subtitles=srt,
    )
    if srt and not tr["segmentos"]:
        srt = ""
    spanish, warning = "", ""
    if srt and subtitles == "es":
        srt, spanish, warning = spanish_subtitles(srt, on_event)
    # The audio track is removed last because transcription needs it.
    if keep_video and not audio:
        try:
            media.strip_audio(src)
        except RuntimeError as e:
            raise DownVideoError(str(e), EXIT_ERROR) from e
    return {
        "url": link,
        "pagina": page if page != link else None,
        "carpeta": dl["carpeta"],
        "video": src,
        "transcripcion": tr["salida"],
        "subtitulos": srt or None,
        "subtitulos_es": spanish or None,
        "aviso": warning or None,
        "notas_sugeridas": str(Path(dl["carpeta"]) / f"{Path(dl['carpeta']).name}.md"),
        "detalle": tr,
    }


def spanish_subtitles(srt: str, on_event=lambda e: None) -> tuple:
    """(original, spanish, warning) paths. Never fails: the download is already done."""
    original = Path(srt)
    lang = translate.language_of(" ".join(t for _, t in translate.read_srt(srt)))

    def named(code):
        return original.with_name(f"{original.stem}.{code}.srt")

    if lang == "es":
        os.replace(original, named("es"))
        return "", str(named("es")), "el video ya está en español: no hizo falta traducir"
    if lang != "en":
        return srt, "", "solo traduzco desde inglés: quedaron los subtítulos originales"

    def stage(name):
        on_event({"event": "stage", "stage": name})

    try:
        emit = _throttled(on_event)
        stage("translate")
        translate.translate_srt(
            srt,
            str(named("es")),
            on_percent=lambda p: emit(
                {"event": "progress", "stage": "translate", "percent": p, "text": f"{p}%"}
            ),
            on_download=lambda: stage("translator_download"),
        )
    except Exception as e:  # noqa: BLE001
        return srt, "", f"no pude traducir ({e}): quedaron los subtítulos originales"
    os.replace(original, named("en"))
    return str(named("en")), str(named("es")), ""


def pending(root: str, recursive: bool = True) -> list:
    """Media files under `root` that have no transcript yet."""
    pattern = "**/*" if recursive else "*"
    found = []
    for f in sorted(Path(root).glob(pattern)):
        if f.suffix.lower() not in MEDIA_EXT or not f.is_file():
            continue
        done = any(Path(out_path(str(f), x, a)).exists() for x in FORMATS for a in (False, True))
        if not done:
            found.append(str(f))
    return found


def read_chunk(path, start: int = 0, limit: int = 0) -> dict:
    """A page of a text file; limit 0 reads to the end. "siguiente" is the next start."""
    text = Path(path).read_text(encoding="utf-8", errors="replace")
    chunk = text[start : start + limit] if limit else text[start:]
    following = start + len(chunk)
    return {
        "ruta": str(path),
        "chars_total": len(text),
        "desde": start,
        "siguiente": following if following < len(text) else None,
        "texto": chunk,
    }


def probe(url: str, referer: str = "", on_event=lambda e: None, choose=None) -> tuple:
    """(video_url, referer, metadata): what is needed to offer download choices."""
    link, referer = resolve_link(url, referer, on_event, choose)
    try:
        return link, referer, media.metadata(link, referer)
    except RuntimeError as e:
        raise DownVideoError(str(e), EXIT_DOWNLOAD) from e


def video_info(url: str, referer: str = "") -> dict:
    """Title, duration, channel and chapters, without downloading."""
    d = probe(url, referer)[2]
    return {
        "titulo": d.get("title"),
        "duracion_seg": d.get("duration"),
        "canal": d.get("uploader") or d.get("channel"),
        "fecha": d.get("upload_date"),
        "sitio": d.get("extractor_key"),
        "url": d.get("webpage_url"),
        "idioma": d.get("language"),
        "capitulos": [
            {"inicio": c.get("start_time"), "titulo": c.get("title")}
            for c in (d.get("chapters") or [])
        ],
    }
