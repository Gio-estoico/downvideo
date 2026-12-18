"""Environment health check, used by the CLI and the MCP server."""

import sys

from . import __version__, engine, media
from .config import PROTECTED, base_dir, default_model


def report() -> dict:
    """Versions, device, model and tools, plus warnings in "avisos"."""
    model = default_model()
    data = {
        "version": __version__,
        "python": sys.version.split()[0],
        "carpeta_base": str(base_dir()),
        "modelo": model,
        "modelo_descargado": engine.model_cached(model),
        "dispositivo": engine.device(),
        "carpetas_protegidas": PROTECTED,
        "yt_dlp": media.ytdlp_version(),
        "deno": media.deno_exe() or "no encontrado",
    }
    try:
        data["ffmpeg"] = media.ffmpeg_exe()
    except RuntimeError as e:
        data["ffmpeg"] = f"FALTA: {e}"

    warnings = []
    if data["dispositivo"] != "cuda":
        warnings.append(
            "Corre en CPU: anda, pero un video de 1 h tarda varios minutos. "
            "Con GPU NVIDIA, reinstalá con el extra gpu (ver README)."
        )
    if not data["modelo_descargado"]:
        warnings.append("El modelo todavía no se bajó (~700 MB). Corré: downvideo model")
    if data["deno"] == "no encontrado":
        warnings.append("Falta deno: YouTube puede fallar.")
    if data["ffmpeg"].startswith("FALTA"):
        warnings.append(data["ffmpeg"])
    data["avisos"] = warnings
    data["ok"] = not any(w.startswith(("Falta", "FALTA")) for w in warnings)
    return data
