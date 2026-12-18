"""DownVideo MCP server.

Transcribing takes minutes, so every heavy tool starts a background job and
returns a job_id at once. Follow it with job_estado(job_id).
"""

import threading
import time
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import doctor, media, pipeline
from .config import base_dir, resolve
from .errors import DownVideoError

mcp = FastMCP("downvideo")

_jobs: dict = {}
_jobs_lock = threading.Lock()


def _new_job(kind: str, detail: str) -> str:
    jid = f"{kind}-{uuid.uuid4().hex[:8]}"
    with _jobs_lock:
        _jobs[jid] = {
            "id": jid,
            "tipo": kind,
            "detalle": detail,
            "estado": "corriendo",
            "etapa": "iniciando",
            "progreso": None,
            "titulo": None,
            "duracion_video_seg": None,
            "inicio": time.time(),
            "fin": None,
            "resultado": None,
            "error": None,
            "cancelar": False,
            "log": [],
        }
    return jid


def _upd(jid: str, **kw):
    with _jobs_lock:
        j = _jobs.get(jid)
        if not j:
            return
        line = kw.pop("log_add", None)
        j.update(kw)
        if line:
            j["log"] = (j["log"] + [line])[-20:]


def _cancelled(jid: str) -> bool:
    with _jobs_lock:
        j = _jobs.get(jid)
        return bool(j and j["cancelar"])


def _events(jid: str):
    def on_event(e: dict):
        kind = e["event"]
        if kind == "info":
            _upd(jid, titulo=e["title"], duracion_video_seg=e["duration_s"])
        elif kind == "stage":
            _upd(jid, etapa=e["stage"], progreso=e.get("text"))
        elif kind == "progress":
            _upd(jid, etapa=e["stage"], progreso=e["text"])
        elif kind == "log":
            _upd(jid, log_add=e["text"])

    return on_event


def _run_bg(jid: str, fn):
    def wrapper():
        try:
            res = fn()
            _upd(
                jid, estado="listo", resultado=res, etapa="completo", progreso=None, fin=time.time()
            )
        except Exception as e:  # noqa: BLE001
            _upd(jid, estado="error", error=str(e) or type(e).__name__, fin=time.time())

    threading.Thread(target=wrapper, daemon=True).start()


def _err(e: Exception) -> dict:
    return {"error": str(e)}


@mcp.tool()
def info_video(url: str, referer: str = "") -> dict:
    """Title, duration, channel and chapters of a video WITHOUT downloading it (a few seconds).
    Useful to confirm the right video, warn about long ones or suggest a folder name."""
    try:
        return pipeline.video_info(url, referer)
    except DownVideoError as e:
        return _err(e)


@mcp.tool()
def transcribir_link(
    url: str,
    carpeta: str = "",
    idioma: str = "auto",
    formato: str = "txt",
    modelo: str = "",
    guardar_video: bool = True,
    subtitulos: str = "",
    referer: str = "",
    nombrar_como_carpeta: bool = False,
) -> dict:
    """Download a video from the internet and transcribe it. Returns job_id immediately.

    url: any link yt-dlp supports (YouTube, Vimeo, Drive, Loom, X...) or a bare
         YouTube/Vimeo ID.
    carpeta: destination; relative paths hang from the DownVideo base folder.
             Empty: a new folder named after the video title, and the
             transcript takes that name too.
    idioma: 'auto' or ISO code ('es', 'en'). With Parakeet it only filters
            hallucinated non-Latin text; it does not force the language.
    formato: txt (one [MM:SS] timestamp per line) | srt | vtt | md.
    modelo: onnx-asr model name. Default Parakeet v3 (25 European languages).
    guardar_video: True keeps the .mp4; False downloads audio only (faster).
    referer: only for private embeds that require it (course platforms).
    nombrar_como_carpeta: name the transcript after the folder instead of the video.
    The job's 'titulo' and 'duracion_video_seg' appear as soon as yt-dlp reads them.
    """
    try:
        pipeline.check_format(formato)
        pipeline.check_writable(resolve(carpeta) if carpeta else base_dir())
    except DownVideoError as e:
        return _err(e)
    link = media.normalize_url(url)
    jid = _new_job("link", link)
    _run_bg(
        jid,
        lambda: pipeline.process_link(
            link,
            folder=carpeta,
            language=idioma,
            fmt=formato,
            model=modelo,
            keep_video=guardar_video,
            referer=referer,
            name_as_folder=nombrar_como_carpeta,
            on_event=_events(jid),
            cancelled=lambda: _cancelled(jid),
            subtitles=subtitulos,
        ),
    )
    return {"job_id": jid, "url": link}


@mcp.tool()
def transcribir_archivo(
    ruta: str, idioma: str = "auto", formato: str = "txt", modelo: str = "", salida: str = ""
) -> dict:
    """Transcribe a local video or audio file. Returns job_id immediately.

    ruta: file path (absolute, or relative to the DownVideo base folder).
    salida: explicit output path (default: next to the file, same name).
    """
    src = resolve(ruta)
    if not src.is_file():
        return {"error": f"no existe el archivo: {src}"}
    try:
        fmt = pipeline.check_format(formato)
        out = str(resolve(salida)) if salida else pipeline.out_path(str(src), fmt)
        pipeline.check_writable(out)
    except DownVideoError as e:
        return _err(e)
    jid = _new_job("archivo", src.name)
    _run_bg(
        jid,
        lambda: pipeline.transcribe_file(
            str(src), out, fmt, idioma, modelo, _events(jid), lambda: _cancelled(jid)
        ),
    )
    return {"job_id": jid, "media": str(src), "salida": out}


@mcp.tool()
def transcribir_carpeta(
    carpeta: str,
    idioma: str = "auto",
    formato: str = "txt",
    modelo: str = "",
    recursivo: bool = True,
    nombrar_como_carpeta: bool = False,
) -> dict:
    """Transcribe every video/audio in a folder that has no transcript yet. Returns job_id."""
    root = resolve(carpeta)
    if not root.is_dir():
        return {"error": f"no existe la carpeta: {root}"}
    try:
        fmt = pipeline.check_format(formato)
        pipeline.check_writable(root)
    except DownVideoError as e:
        return _err(e)
    todo = pipeline.pending(str(root), recursivo)
    if not todo:
        return {"error": "no hay archivos pendientes en esa carpeta"}
    jid = _new_job("lote", f"{len(todo)} archivos en {root.name}")

    def work():
        done = []
        for i, v in enumerate(todo, 1):
            if _cancelled(jid):
                break
            _upd(jid, log_add=f"[{i}/{len(todo)}] {Path(v).name}")
            done.append(
                pipeline.transcribe_file(
                    v,
                    pipeline.out_path(v, fmt, nombrar_como_carpeta),
                    fmt,
                    idioma,
                    modelo,
                    _events(jid),
                    lambda: _cancelled(jid),
                )
            )
        return {"procesados": len(done), "detalle": done}

    _run_bg(jid, work)
    return {"job_id": jid, "pendientes": len(todo)}


@mcp.tool()
def descargar_video(
    url: str, carpeta: str = "", solo_audio: bool = False, referer: str = ""
) -> dict:
    """Download only (no transcription). Returns job_id."""
    dest = resolve(carpeta) if carpeta else base_dir()
    try:
        pipeline.check_writable(dest)
        cmd = media.ytdlp_cmd(
            media.normalize_url(url), dest, referer, solo_audio, folder_from_title=not carpeta
        )
    except (DownVideoError, RuntimeError) as e:
        return _err(e)
    jid = _new_job("descarga", url)
    _run_bg(
        jid,
        lambda: media.run_ytdlp(
            cmd, dest, pipeline.ytdlp_events(_events(jid)), lambda: _cancelled(jid)
        ),
    )
    return {"job_id": jid, "url": url}


@mcp.tool()
def job_estado(job_id: str) -> dict:
    """Job state: corriendo | listo | error, with etapa, progreso, titulo and resultado."""
    with _jobs_lock:
        j = _jobs.get(job_id)
        if not j:
            return {
                "error": f"job desconocido: {job_id} "
                "(los jobs se pierden si el servidor se reinicia)"
            }
        d = dict(j)
    d["transcurrido_seg"] = round((d["fin"] or time.time()) - d["inicio"], 1)
    for k in ("inicio", "fin", "cancelar"):
        d.pop(k, None)
    if d["estado"] != "error":
        d["log"] = d["log"][-5:]
    return d


@mcp.tool()
def jobs_listar() -> dict:
    """List this server session's jobs."""
    with _jobs_lock:
        return {
            "jobs": [
                {
                    "id": j["id"],
                    "tipo": j["tipo"],
                    "titulo": j["titulo"],
                    "estado": j["estado"],
                    "etapa": j["etapa"],
                    "progreso": j["progreso"],
                }
                for j in _jobs.values()
            ]
        }


@mcp.tool()
def job_cancelar(job_id: str) -> dict:
    """Ask a running job to stop."""
    with _jobs_lock:
        j = _jobs.get(job_id)
        if not j:
            return {"error": f"job desconocido: {job_id}"}
        j["cancelar"] = True
    return {"ok": True, "id": job_id, "nota": "se detiene en el proximo chequeo"}


@mcp.tool()
def leer_transcripcion(ruta: str, desde: int = 0, max_chars: int = 60000) -> dict:
    """Read a transcript. For long ones, page with desde = previous 'siguiente'."""
    p = resolve(ruta)
    if not p.is_file():
        return {"error": f"no existe: {p}"}
    return pipeline.read_chunk(p, desde, max_chars)


@mcp.tool()
def listar_pendientes(carpeta: str, recursivo: bool = True) -> dict:
    """List videos/audios in a folder that have no transcript yet."""
    root = resolve(carpeta)
    if not root.is_dir():
        return {"error": f"no existe la carpeta: {root}"}
    p = pipeline.pending(str(root), recursivo)
    return {"carpeta": str(root), "pendientes": len(p), "archivos": p[:100]}


@mcp.tool()
def diagnostico() -> dict:
    """Health check: device (cuda/cpu), model, folders, ffmpeg, yt-dlp, deno."""
    return doctor.report()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
