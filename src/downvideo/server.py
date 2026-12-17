"""DownVideo MCP server.

Transcribing takes minutes, so every heavy tool starts a background job and
returns a job_id at once. Follow it with job_estado(job_id).
"""
import glob
import os
import threading
import time
import uuid
from pathlib import Path

from mcp.server.fastmcp import FastMCP

from . import engine, media
from .config import BASE_DIR, FORMATS, MEDIA_EXT, protected_root, resolve

mcp = FastMCP("downvideo")

# --------------------------------------------------------------------------
# Jobs
# --------------------------------------------------------------------------
_jobs: dict = {}
_jobs_lock = threading.Lock()


def _new_job(kind: str, detail: str) -> str:
    jid = f"{kind}-{uuid.uuid4().hex[:8]}"
    with _jobs_lock:
        _jobs[jid] = {"id": jid, "tipo": kind, "detalle": detail, "estado": "corriendo",
                      "progreso": "iniciando", "titulo": None, "duracion_video_seg": None,
                      "inicio": time.time(), "fin": None, "resultado": None,
                      "error": None, "cancelar": False, "log": []}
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


def _run_bg(jid: str, fn):
    def wrapper():
        try:
            res = fn()
            _upd(jid, estado="listo", resultado=res, progreso="completo", fin=time.time())
        except Exception as e:  # noqa: BLE001
            _upd(jid, estado="error", error=str(e) or type(e).__name__, fin=time.time())
    threading.Thread(target=wrapper, daemon=True).start()


def _ytdlp_listener(jid: str):
    def on_line(kind: str, text: str):
        if kind == "info":
            dur, _, title = text.partition(" ")
            try:
                d = round(float(dur))
            except ValueError:
                d = None
            _upd(jid, titulo=title, duracion_video_seg=d, progreso="descargando")
        elif kind == "progress":
            _upd(jid, progreso=text)
        else:
            _upd(jid, log_add=text)
    return on_line


def _transcribe(jid, src, out, language, model, fmt):
    return engine.transcribe(src, out, fmt, language, model,
                             progress=lambda m: _upd(jid, progreso=m),
                             cancelled=lambda: _cancelled(jid))


def _out_path(src: str, fmt: str, name_as_folder: bool = False) -> str:
    p = Path(src)
    name = p.parent.name if name_as_folder else p.stem
    return str(p.parent / f"{name}.{fmt}")


def _fmt(fmt: str) -> str:
    f = (fmt or "txt").lower().lstrip(".")
    return f if f in FORMATS else "txt"


def _blocked(path) -> dict:
    d = protected_root(path)
    return {"error": f"carpeta protegida ({d}): este servidor no escribe ahi "
                     "(DOWNVIDEO_PROTECTED)."} if d else {}


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------
@mcp.tool()
def transcribir_link(url: str, carpeta: str = "", idioma: str = "auto",
                     formato: str = "txt", modelo: str = "", guardar_video: bool = True,
                     referer: str = "", nombrar_como_carpeta: bool = False) -> dict:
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
    dest = resolve(carpeta) if carpeta else BASE_DIR
    if _blocked(dest):
        return _blocked(dest)
    auto_folder = not carpeta
    if auto_folder:
        nombrar_como_carpeta = True
    link = media.normalize_url(url)
    fmt = _fmt(formato)
    try:
        cmd = media.ytdlp_cmd(link, dest, referer, audio_only=not guardar_video,
                              folder_from_title=auto_folder)
    except RuntimeError as e:
        return {"error": str(e)}
    jid = _new_job("link", link)

    def work():
        dl = media.run_ytdlp(cmd, dest, _ytdlp_listener(jid), lambda: _cancelled(jid))
        if not dl["media"]:
            raise RuntimeError("la descarga no dejo un archivo de audio o video reconocible")
        src = dl["media"][0]
        out = _out_path(src, fmt, nombrar_como_carpeta)
        return {"descarga": dl, "transcripcion": _transcribe(jid, src, out, idioma, modelo, fmt)}

    _run_bg(jid, work)
    return {"job_id": jid, "url": link, "destino": str(dest)}


@mcp.tool()
def transcribir_archivo(ruta: str, idioma: str = "auto", formato: str = "txt",
                        modelo: str = "", salida: str = "") -> dict:
    """Transcribe a local video or audio file. Returns job_id immediately.

    ruta: file path (absolute, or relative to the DownVideo base folder).
    salida: explicit output path (default: next to the file, same name).
    """
    src = resolve(ruta)
    if not src.is_file():
        return {"error": f"no existe el archivo: {src}"}
    fmt = _fmt(formato)
    out = str(resolve(salida)) if salida else _out_path(str(src), fmt)
    if _blocked(out):
        return _blocked(out)
    jid = _new_job("archivo", src.name)
    _run_bg(jid, lambda: _transcribe(jid, str(src), out, idioma, modelo, fmt))
    return {"job_id": jid, "media": str(src), "salida": out}


def _pending(root: str, recursive: bool = True) -> list:
    pat = "**/*" if recursive else "*"
    out = []
    for f in glob.glob(os.path.join(root, pat), recursive=recursive):
        if not f.lower().endswith(MEDIA_EXT):
            continue
        done = any(os.path.exists(_out_path(f, fmt, as_folder))
                   for fmt in FORMATS for as_folder in (False, True))
        if not done:
            out.append(f)
    return sorted(out)


@mcp.tool()
def transcribir_carpeta(carpeta: str, idioma: str = "auto", formato: str = "txt",
                        modelo: str = "", recursivo: bool = True,
                        nombrar_como_carpeta: bool = False) -> dict:
    """Transcribe every video/audio in a folder that has no transcript yet. Returns job_id."""
    root = resolve(carpeta)
    if not root.is_dir():
        return {"error": f"no existe la carpeta: {root}"}
    if _blocked(root):
        return _blocked(root)
    fmt = _fmt(formato)
    todo = _pending(str(root), recursivo)
    if not todo:
        return {"error": "no hay archivos pendientes en esa carpeta"}
    jid = _new_job("lote", f"{len(todo)} archivos en {root.name}")

    def work():
        done = []
        for i, v in enumerate(todo, 1):
            if _cancelled(jid):
                break
            _upd(jid, log_add=f"[{i}/{len(todo)}] {os.path.basename(v)}")
            done.append(_transcribe(jid, v, _out_path(v, fmt, nombrar_como_carpeta),
                                    idioma, modelo, fmt))
        return {"procesados": len(done), "detalle": done}

    _run_bg(jid, work)
    return {"job_id": jid, "pendientes": len(todo)}


@mcp.tool()
def descargar_video(url: str, carpeta: str = "", solo_audio: bool = False,
                    referer: str = "") -> dict:
    """Download only (no transcription). Returns job_id."""
    dest = resolve(carpeta) if carpeta else BASE_DIR
    if _blocked(dest):
        return _blocked(dest)
    link = media.normalize_url(url)
    try:
        cmd = media.ytdlp_cmd(link, dest, referer, solo_audio)
    except RuntimeError as e:
        return {"error": str(e)}
    jid = _new_job("descarga", link)
    _run_bg(jid, lambda: media.run_ytdlp(cmd, dest, _ytdlp_listener(jid),
                                         lambda: _cancelled(jid)))
    return {"job_id": jid, "url": link, "destino": str(dest)}


@mcp.tool()
def job_estado(job_id: str) -> dict:
    """Job state: corriendo | listo | error, with progreso, titulo and resultado."""
    with _jobs_lock:
        j = _jobs.get(job_id)
        if not j:
            return {"error": f"job desconocido: {job_id} (los jobs se pierden si el servidor se reinicia)"}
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
        return {"jobs": [{"id": j["id"], "tipo": j["tipo"], "detalle": j["detalle"],
                          "titulo": j["titulo"], "estado": j["estado"],
                          "progreso": j["progreso"]} for j in _jobs.values()]}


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
    txt = p.read_text(encoding="utf-8", errors="replace")
    chunk = txt[desde:desde + max_chars]
    nxt = desde + len(chunk)
    return {"ruta": str(p), "chars_total": len(txt), "desde": desde,
            "siguiente": nxt if nxt < len(txt) else None, "texto": chunk}


@mcp.tool()
def listar_pendientes(carpeta: str, recursivo: bool = True) -> dict:
    """List videos/audios in a folder that have no transcript yet."""
    root = resolve(carpeta)
    if not root.is_dir():
        return {"error": f"no existe la carpeta: {root}"}
    p = _pending(str(root), recursivo)
    return {"carpeta": str(root), "pendientes": len(p), "archivos": p[:100]}


@mcp.tool()
def diagnostico() -> dict:
    """Health check: device (cuda/cpu), model, folders, ffmpeg, yt-dlp, deno."""
    from .cli import doctor_report
    return doctor_report()


def main():
    mcp.run()


if __name__ == "__main__":
    main()
