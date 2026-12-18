"""downvideo: video -> local transcript -> study notes.

Humans get progress bars; scripts and AI agents get JSON Lines (one event per
line on stdout) whenever stdout is not a terminal, or with --json.
Run `downvideo guide` for the full agent-oriented reference.
"""
import argparse
import json
import sys
import time
from pathlib import Path

from . import __version__
from .pipeline import (EXIT_CANCELLED, EXIT_ERROR, EXIT_OK, EXIT_USAGE, DownVideoError)

COMMANDS = {"get", "file", "folder", "info", "read", "doctor", "model", "update",
            "guide", "mcp", "config"}

STAGE_LABEL = {"scan": "Buscando el video en la pagina", "download": "Descargando", "audio": "Extrayendo audio",
               "model": "Cargando modelo", "model_download": "Bajando modelo (~700 MB, 1.a vez)",
               "transcribe": "Transcribiendo"}


# --------------------------------------------------------------------------
# Output: JSON Lines for machines, rich for people
# --------------------------------------------------------------------------
class Out:
    def __init__(self, as_json: bool, quiet: bool = False):
        self.json = as_json
        self.quiet = quiet
        self._progress = None
        self._task = None
        self._stage = None
        if not as_json:
            from rich.console import Console
            self.console = Console(stderr=False, highlight=False)

    # -- machine
    def emit(self, obj: dict):
        if self.json:
            print(json.dumps(obj, ensure_ascii=False), flush=True)

    # -- human
    def say(self, text: str, style: str = ""):
        if not self.json and not self.quiet:
            self.console.print(text, style=style)

    def _bar(self):
        if self._progress is None:
            from rich.progress import (BarColumn, Progress, SpinnerColumn, TextColumn,
                                       TimeElapsedColumn)
            self._progress = Progress(SpinnerColumn(), TextColumn("{task.description}"),
                                      BarColumn(), TextColumn("{task.percentage:>3.0f}%"),
                                      TimeElapsedColumn(), console=self.console, transient=True)
            self._progress.start()
            self._task = self._progress.add_task("", total=100)
        return self._progress

    def event(self, e: dict):
        """Pipeline event -> JSON line or progress bar."""
        if self.json:
            if e["event"] != "log":
                self.emit(e)
            return
        kind = e["event"]
        if kind == "log" and e["text"].startswith("video encontrado"):
            self.stop_bar()
            self.say(f"[cyan]{e['text']}[/cyan]")
        elif kind == "info":
            d = e.get("duration_s")
            self.stop_bar()
            self.say(f"[bold]{e['title']}[/bold]" + (f"  ({_mmss(d)})" if d else ""))
        elif kind == "stage" and not self.quiet:
            self._stage = e["stage"]
            bar = self._bar()
            bar.update(self._task, description=STAGE_LABEL.get(e["stage"], e["stage"]),
                       completed=0)
        elif kind == "progress" and not self.quiet and e.get("percent") is not None:
            bar = self._bar()
            if e["stage"] != self._stage:
                self._stage = e["stage"]
                bar.update(self._task, description=STAGE_LABEL.get(e["stage"], e["stage"]))
            bar.update(self._task, completed=e["percent"])

    def stop_bar(self):
        if self._progress is not None:
            self._progress.stop()
            self._progress = None

    def done(self, result: dict, human_lines: list):
        self.stop_bar()
        if self.json:
            self.emit({"event": "done", **result})
        else:
            for line in human_lines:
                self.say(line)

    def error(self, msg: str, code: int):
        self.stop_bar()
        if self.json:
            self.emit({"event": "error", "code": code, "message": msg})
        else:
            self.console.print(f"[red]Error:[/red] {msg}")
        return code


def _mmss(s) -> str:
    s = int(s or 0)
    h, r = divmod(s, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


# --------------------------------------------------------------------------
# Commands
# --------------------------------------------------------------------------
def cmd_get(a, out: Out) -> int:
    from . import pipeline
    urls = a.urls
    if not urls:
        if out.json or not sys.stdin.isatty():
            return out.error("falta el link (downvideo get <url>)", EXIT_USAGE)
        welcome(out)
        urls = [_ask(out, "Pegá el link del video, o el de la página donde lo ves",
                     "YouTube, Vimeo, Loom, Wistia o una página pública que tenga el video", "Link")]
        if not urls[0]:
            return out.error("no pegaste ningun link", EXIT_USAGE)
        if not a.name:
            a.name = _ask(out, "¿Con qué nombre guardo la carpeta?",
                          "Enter = usa el título del video", "Carpeta")
    if a.name and len(urls) > 1:
        return out.error("--name sirve para un solo link", EXIT_USAGE)
    code = EXIT_OK
    for url in urls:
        t0 = time.time()
        folder = a.name or ""
        if a.dir:
            folder = str(Path(a.dir) / folder) if folder else a.dir
        try:
            r = pipeline.process_link(url, folder, a.lang, a.format, a.model,
                                      keep_video=not a.audio_only, referer=a.referer,
                                      name_as_folder=bool(a.name), on_event=out.event,
                                      choose=_chooser(out))
        except DownVideoError as e:
            code = out.error(str(e), e.code)
            continue
        d = r["detalle"]
        r["segundos_total"] = round(time.time() - t0, 1)
        out.done(r, [
            f"[green]Listo[/green] en {r['segundos_total']:.0f} s "
            f"({_mmss(d['duracion_seg'])} de video, {d['dispositivo']})",
            f"  Carpeta:       {r['carpeta']}",
            f"  Transcripcion: {Path(r['transcripcion']).name}",
            "  Apuntes: pedile a tu IA 'escribi los apuntes de esta carpeta' "
            "(ver: downvideo guide)",
        ])
    return code


def welcome(out: Out) -> None:
    """Banner for the interactive console."""
    from rich.table import Table
    from rich.text import Text

    from .banner import SIZE, gear_text
    from .config import BASE_DIR
    info = Text()
    info.append("D O W N V I D E O", style="bold #f2ede8")
    info.append(f"   v{__version__}\n\n", style="grey62")
    for i, step in enumerate(("video", "transcripción", "apuntes")):
        if i:
            info.append("  ›  ", style="bold #e02626")
        info.append(step, style="#f2ede8")
    info.append("\n\nSe guarda en\n", style="grey62")
    info.append(f"{BASE_DIR}\n\n", style="white")
    info.append("Ctrl+C  salir\n", style="grey62")
    info.append("downvideo --help  ·  downvideo guide", style="grey62")
    out.console.print()
    if out.console.width >= SIZE + 3 + 40:
        grid = Table.grid(padding=(0, 3))
        grid.add_column()
        grid.add_column(vertical="middle")
        grid.add_row(gear_text(), info)
        out.console.print(grid)
    else:  # narrow terminal: the gear would squeeze the text
        out.console.print(info)
        out.console.print()
    out.console.rule(style="#600606")


def _ask(out: Out, title: str, hint: str, label: str) -> str:
    """One interactive question: what to do, a muted hint, then the input line."""
    out.console.print()
    out.console.print(title, style="bold #f2ede8")
    out.console.print(hint, style="grey62")
    return out.console.input(f"[bold #e02626]›[/] {label}: ").strip()


def _chooser(out: Out):
    """Page with several videos: ask a person; agents get the first + an embeds event."""
    if out.json or not sys.stdin.isatty():
        return None

    def choose(cands: list) -> int:
        out.stop_bar()
        out.console.print(f"\nLa página tiene {len(cands)} videos", style="bold #f2ede8")
        for n, c in enumerate(cands, 1):
            out.console.print(f"  {n}. {c}", markup=False)
        while True:
            ans = out.console.input(
                f"[bold #e02626]›[/] ¿Cuál bajo? [grey62](1-{len(cands)}, Enter = 1)[/]: ").strip()
            if not ans:
                return 0
            if ans.isdigit() and 1 <= int(ans) <= len(cands):
                return int(ans) - 1
    return choose


def cmd_file(a, out: Out) -> int:
    from . import pipeline
    from .config import resolve
    src = resolve(a.path)
    if not src.is_file():
        return out.error(f"no existe el archivo: {src}", EXIT_USAGE)
    try:
        fmt = pipeline.check_format(a.format)
        dst = pipeline.out_path(str(src), fmt)
        r = pipeline.transcribe_file(str(src), dst, fmt, a.lang, a.model, out.event)
    except DownVideoError as e:
        return out.error(str(e), e.code)
    out.done(r, [f"[green]Listo[/green]: {r['salida']}"])
    return EXIT_OK


def cmd_folder(a, out: Out) -> int:
    from . import pipeline
    from .config import resolve
    root = resolve(a.path)
    if not root.is_dir():
        return out.error(f"no existe la carpeta: {root}", EXIT_USAGE)
    todo = pipeline.pending(str(root), not a.no_recursive)
    if not todo:
        out.done({"procesados": 0}, ["Nada pendiente: todo tiene transcripcion."])
        return EXIT_OK
    out.say(f"{len(todo)} archivos pendientes")
    hechos = []
    try:
        fmt = pipeline.check_format(a.format)
        for i, v in enumerate(todo, 1):
            out.say(f"[{i}/{len(todo)}] {Path(v).name}")
            out.emit({"event": "item", "index": i, "total": len(todo), "media": v})
            hechos.append(pipeline.transcribe_file(v, pipeline.out_path(v, fmt), fmt,
                                                   a.lang, a.model, out.event)["salida"])
    except DownVideoError as e:
        return out.error(str(e), e.code)
    out.done({"procesados": len(hechos), "salidas": hechos},
             [f"[green]Listo[/green]: {len(hechos)} transcripciones"])
    return EXIT_OK


def cmd_info(a, out: Out) -> int:
    from . import pipeline
    try:
        r = pipeline.video_info(a.url, a.referer)
    except DownVideoError as e:
        return out.error(str(e), e.code)
    lines = [f"[bold]{r['titulo']}[/bold]",
             f"  Duracion: {_mmss(r['duracion_seg'])} · Canal: {r['canal']} · Sitio: {r['sitio']}"]
    lines += [f"  {_mmss(c['inicio'])}  {c['titulo']}" for c in r["capitulos"]]
    out.done(r, lines)
    return EXIT_OK


def cmd_read(a, out: Out) -> int:
    from .config import resolve
    p = resolve(a.path)
    if p.is_dir():
        txts = sorted(p.glob("*.txt"))
        if not txts:
            return out.error(f"no hay .txt en {p}", EXIT_USAGE)
        p = txts[0]
    if not p.is_file():
        return out.error(f"no existe: {p}", EXIT_USAGE)
    txt = p.read_text(encoding="utf-8", errors="replace")
    chunk = txt[a.start:a.start + a.max] if a.max else txt[a.start:]
    nxt = a.start + len(chunk)
    if out.json:
        out.emit({"event": "done", "ruta": str(p), "chars_total": len(txt), "desde": a.start,
                  "siguiente": nxt if nxt < len(txt) else None, "texto": chunk})
    else:
        sys.stdout.write(chunk)
    return EXIT_OK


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
    warn = []
    if rep["dispositivo"] != "cuda":
        warn.append("Corre en CPU: anda, pero un video de 1 h tarda varios minutos. "
                    "Con GPU NVIDIA, reinstala con el extra gpu (ver README).")
    if not rep["modelo_descargado"]:
        warn.append("El modelo todavia no se bajo (~700 MB). Corre: downvideo model")
    if rep["deno"] == "no encontrado":
        warn.append("Falta deno: YouTube puede fallar.")
    if str(rep["ffmpeg"]).startswith("FALTA"):
        warn.append(rep["ffmpeg"])
    rep["avisos"] = warn
    rep["ok"] = not any(w.startswith(("Falta", "FALTA")) for w in warn)
    return rep


def cmd_doctor(a, out: Out) -> int:
    r = doctor_report()
    ok = "[green]ok[/green]"
    out.done(r, [
        f"DownVideo {r['version']} · Python {r['python']}",
        f"  Dispositivo: {r['dispositivo']}",
        f"  Modelo:      {r['modelo']} ({'descargado' if r['modelo_descargado'] else 'falta bajar'})",
        f"  Carpeta:     {r['carpeta_base']}",
        f"  yt-dlp {r['yt_dlp']} · deno {ok if r['deno'] != 'no encontrado' else 'falta'}"
        f" · ffmpeg {ok if not str(r['ffmpeg']).startswith('FALTA') else 'falta'}",
    ] + [f"  [yellow]![/yellow] {w}" for w in r["avisos"]])
    return EXIT_OK if r["ok"] else EXIT_ERROR


def cmd_model(a, out: Out) -> int:
    from . import engine
    t = time.time()
    out.say("Bajando y cargando el modelo (solo la primera vez, ~700 MB)...")
    engine.load()
    r = {"segundos": round(time.time() - t, 1), "dispositivo": engine.device()}
    out.done(r, [f"[green]Listo[/green] en {r['segundos']:.0f} s · {r['dispositivo']}"])
    return EXIT_OK


def cmd_update(a, out: Out) -> int:
    import shutil
    import subprocess
    uv = shutil.which("uv")
    cmd = ([uv, "pip", "install", "--python", sys.executable] if uv
           else [sys.executable, "-m", "pip", "install"]) + ["-U", "yt-dlp[default]"]
    rc = subprocess.call(cmd, stdout=subprocess.DEVNULL if out.json else None)
    from importlib import reload

    from yt_dlp import version
    reload(version)
    out.done({"ok": rc == 0, "yt_dlp": version.__version__},
             [f"yt-dlp {version.__version__}"])
    return EXIT_OK if rc == 0 else EXIT_ERROR


def cmd_guide(a, out: Out) -> int:
    from importlib.resources import files
    # always plain Markdown: it is documentation, agents read it best as text
    sys.stdout.write(files("downvideo").joinpath("GUIDE.md").read_text(encoding="utf-8"))
    return EXIT_OK


def cmd_config(a, out: Out) -> int:
    from .config import BASE_DIR, DEFAULT_MODEL, PROTECTED
    r = {"DOWNVIDEO_DIR": str(BASE_DIR), "DOWNVIDEO_MODEL": DEFAULT_MODEL,
         "DOWNVIDEO_PROTECTED": PROTECTED}
    out.done(r, [f"{k} = {v}" for k, v in r.items()])
    return EXIT_OK


def cmd_mcp(a, out: Out) -> int:
    from .server import main as serve
    serve()
    return EXIT_OK


# --------------------------------------------------------------------------
# Parser
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--json", action="store_true", help="JSON Lines output (default when piped)")
    common.add_argument("--human", action="store_true", help="human output even when piped")
    common.add_argument("-q", "--quiet", action="store_true", help="no progress bars")

    tr = argparse.ArgumentParser(add_help=False)
    tr.add_argument("-f", "--format", default="txt", help="txt | srt | vtt | md (default txt)")
    tr.add_argument("-l", "--lang", default="auto", help="ISO code, e.g. es, en (default auto)")
    tr.add_argument("-m", "--model", default="", help="onnx-asr model (default Parakeet v3)")

    p = argparse.ArgumentParser(
        prog="downvideo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Ejemplos:\n"
               "  downvideo https://youtu.be/XXXX\n"
               "  downvideo get https://youtu.be/XXXX -n \"Curso Python\" --audio-only\n"
               "  downvideo info https://youtu.be/XXXX --json\n"
               "  downvideo guide        instrucciones para agentes de IA\n"
               "\nExit codes: 0 ok, 1 error, 2 uso, 3 descarga, 4 transcripcion, 130 cancelado")
    p.add_argument("--version", action="version", version=f"downvideo {__version__}")
    sub = p.add_subparsers(dest="cmd", metavar="COMANDO")

    g = sub.add_parser("get", parents=[common, tr], help="bajar y transcribir uno o mas links (default)")
    g.add_argument("urls", nargs="*", help="links o IDs de YouTube/Vimeo")
    g.add_argument("-n", "--name", default="", help="nombre de la carpeta (default: titulo del video)")
    g.add_argument("-d", "--dir", default="", help="carpeta base (default: DOWNVIDEO_DIR)")
    g.add_argument("-a", "--audio-only", action="store_true", help="no guardar el video, solo audio")
    g.add_argument("--referer", default="", help="para embeds privados de plataformas de cursos")

    f = sub.add_parser("file", parents=[common, tr], help="transcribir un archivo local")
    f.add_argument("path")
    fo = sub.add_parser("folder", parents=[common, tr], help="transcribir todo lo pendiente de una carpeta")
    fo.add_argument("path")
    fo.add_argument("--no-recursive", action="store_true")

    i = sub.add_parser("info", parents=[common], help="titulo, duracion y capitulos sin descargar")
    i.add_argument("url")
    i.add_argument("--referer", default="")

    r = sub.add_parser("read", parents=[common], help="leer una transcripcion (archivo o carpeta)")
    r.add_argument("path")
    r.add_argument("--start", type=int, default=0, help="desde este caracter")
    r.add_argument("--max", type=int, default=0, help="como maximo N caracteres")

    sub.add_parser("doctor", parents=[common], help="revisar GPU, modelo, ffmpeg, yt-dlp, deno")
    sub.add_parser("model", parents=[common], help="bajar el modelo de transcripcion")
    sub.add_parser("update", parents=[common], help="actualizar yt-dlp")
    sub.add_parser("guide", parents=[common], help="guia completa para agentes de IA")
    sub.add_parser("config", parents=[common], help="ver la configuracion actual")
    sub.add_parser("mcp", help="arrancar el servidor MCP (stdio)")
    return p


def main(argv=None) -> int:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    args = list(sys.argv[1:] if argv is None else argv)
    # agents often write the output flags first (`downvideo --json doctor`):
    # move them after the command, where argparse expects them
    flags = [x for x in args if x in ("--json", "--human", "-q", "--quiet")]
    args = [x for x in args if x not in flags]
    if args and args[0] not in COMMANDS and not args[0].startswith("-"):
        args = ["get"] + args
    if args and args[0] in COMMANDS and args[0] != "mcp":
        args = args[:1] + flags + args[1:]
    elif flags and not args:
        args = ["get"] + flags
    # `downvideo <url>` == `downvideo get <url>`; bare `downvideo` in a terminal = interactive
    if not args:
        if sys.stdin.isatty() and sys.stdout.isatty():
            args = ["get"]
        else:
            build_parser().print_help()
            return EXIT_USAGE
    elif args[0] not in COMMANDS and not args[0].startswith("-"):
        args = ["get"] + args
    try:
        a = build_parser().parse_args(args)
    except SystemExit as e:  # argparse: --help/--version (0) or bad usage (2)
        if e.code and ("--json" in flags or (not sys.stdout.isatty() and "--human" not in flags)):
            Out(True).error("argumentos invalidos (ver downvideo --help)", EXIT_USAGE)
        return e.code or 0
    if a.cmd == "mcp":
        return cmd_mcp(a, None)
    as_json = getattr(a, "json", False) or (not sys.stdout.isatty() and not getattr(a, "human", False))
    out = Out(as_json, getattr(a, "quiet", False))
    try:
        return globals()[f"cmd_{a.cmd}"](a, out)
    except KeyboardInterrupt:
        return out.error("cancelado", EXIT_CANCELLED)
    except DownVideoError as e:
        return out.error(str(e), e.code)
    except Exception as e:  # noqa: BLE001
        return out.error(f"{type(e).__name__}: {e}", EXIT_ERROR)


if __name__ == "__main__":
    sys.exit(main())
