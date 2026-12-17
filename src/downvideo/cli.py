"""Command line: downvideo doctor | model | update | transcribe <file-or-url>."""
import json
import subprocess
import sys
import time

from . import __version__


def doctor_report() -> dict:
    from . import engine, media
    from .config import BASE_DIR, DEFAULT_MODEL, PROTECTED
    rep = {"version": __version__, "python": sys.version.split()[0],
           "carpeta_base": str(BASE_DIR), "modelo": DEFAULT_MODEL,
           "modelo_descargado": engine.model_cached(DEFAULT_MODEL),
           "dispositivo": engine.device(), "carpetas_protegidas": PROTECTED,
           "yt_dlp": media.ytdlp_version(), "deno": media.deno_exe() or "no encontrado"}
    try:
        rep["ffmpeg"] = media.ffmpeg_exe()
    except RuntimeError as e:
        rep["ffmpeg"] = f"FALTA: {e}"
    problems = []
    if rep["dispositivo"] != "cuda":
        problems.append("Corre en CPU: anda, pero un video de 1 h tarda varios minutos. "
                        "Con GPU NVIDIA, reinstala con: install --gpu")
    if not rep["modelo_descargado"]:
        problems.append("El modelo todavia no se bajo (~700 MB). Corre: downvideo model")
    if rep["deno"] == "no encontrado":
        problems.append("Falta deno: YouTube puede fallar. Reinstala o instala deno.")
    if str(rep["ffmpeg"]).startswith("FALTA"):
        problems.append(rep["ffmpeg"])
    rep["avisos"] = problems
    rep["ok"] = not any(p.startswith("Falta") or "FALTA" in p for p in problems)
    return rep


def _print(d):
    print(json.dumps(d, ensure_ascii=False, indent=2))


def main(argv=None):
    sys.stdout.reconfigure(encoding="utf-8")
    a = list(sys.argv[1:] if argv is None else argv)
    cmd = a[0] if a else "help"

    if cmd == "doctor":
        _print(doctor_report())
    elif cmd == "model":
        from . import engine
        t = time.time()
        print("Bajando y cargando el modelo (solo la primera vez, ~700 MB)...", flush=True)
        engine.load()
        print(f"Listo en {time.time() - t:.0f} s. Dispositivo: {engine.device()}")
    elif cmd == "update":
        import shutil
        uv = shutil.which("uv")
        if uv:  # uv venvs have no pip
            return subprocess.call([uv, "pip", "install", "--python", sys.executable,
                                    "-U", "yt-dlp[default]"])
        return subprocess.call([sys.executable, "-m", "pip", "install", "-U", "yt-dlp[default]"])
    elif cmd == "transcribe" and len(a) > 1:
        from . import engine, media
        from .config import resolve
        src = a[1]
        if "://" in src:
            dest = resolve("_pruebas")
            dl = media.run_ytdlp(media.ytdlp_cmd(src, dest, audio_only=True), dest,
                                 lambda k, t: print(t) if k != "log" else None, lambda: False)
            src = dl["media"][0]
        out = src.rsplit(".", 1)[0] + ".txt"
        _print(engine.transcribe(src, out, progress=lambda m: print(m, flush=True)))
    else:
        print(__doc__)
        print("  doctor      revisa GPU, modelo, ffmpeg, yt-dlp y deno\n"
              "  model       baja el modelo de transcripcion\n"
              "  update      actualiza yt-dlp (hacelo si YouTube empieza a fallar)\n"
              "  transcribe  prueba rapida con un archivo o link")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
