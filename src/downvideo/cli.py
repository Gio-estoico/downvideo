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
from .config import short
from .pipeline import (EXIT_CANCELLED, EXIT_ERROR, EXIT_OK, EXIT_USAGE, DownVideoError)

COMMANDS = {"get", "file", "folder", "info", "read", "doctor", "model", "update",
            "guide", "mcp", "config"}

STAGE_LABEL = {"scan": "Buscando el video en la pagina", "download": "Descargando", "audio": "Extrayendo audio",
               "model": "Cargando modelo", "model_download": "Bajando modelo (~700 MB, 1.a vez)",
               "transcribe": "Transcribiendo",
               "translator_download": "Bajando traductor (~120 MB, 1.a vez)",
               "translate": "Traduciendo subtitulos"}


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
    link = ""  # set when the interactive flow already resolved the video
    if not urls:
        if out.json or not sys.stdin.isatty():
            return out.error("falta el link (downvideo get <url>)", EXIT_USAGE)
        welcome(out)
        _first_run(out)
        while True:
            ans = _ask(out, "Pegá el link del video, o el de la página donde lo ves",
                       "YouTube, Vimeo, Loom, Wistia o una página pública que tenga el video"
                       "  ·  c = configuración", "Link")
            if ans.lower() not in ("c", "config"):
                break
            _settings_menu(out)
        urls = [ans]
        if not urls[0]:
            return out.error("no pegaste ningun link", EXIT_USAGE)
        link = _ask_choices(a, out, urls[0])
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
                                      choose=_chooser(out), quality=a.quality,
                                      container=a.container, audio=not a.mute,
                                      resolved=link, subtitles=a.subtitles)
        except DownVideoError as e:
            code = out.error(str(e), e.code)
            continue
        from rich.markup import escape
        d = r["detalle"]
        subs = ([f"  Subtitulos:    {escape(Path(r['subtitulos']).name)}"]
                if r.get("subtitulos") else [])
        if r.get("subtitulos_es"):
            subs.append(f"  En español:    {escape(Path(r['subtitulos_es']).name)}")
        if r.get("aviso"):
            subs.append(f"  [yellow]![/] {escape(r['aviso'])}")
        r["segundos_total"] = round(time.time() - t0, 1)
        out.done(r, [
            f"[green]Listo[/green] en {r['segundos_total']:.0f} s "
            f"({_mmss(d['duracion_seg'])} de video, {d['dispositivo']})",
            f"  Carpeta:       {escape(short(r['carpeta']))}",
            f"  Transcripcion: {escape(Path(r['transcripcion']).name)}",
            *subs,
            "  Apuntes: pedile a tu IA 'escribi los apuntes de esta carpeta' "
            "(ver: downvideo guide)" if d["segmentos"] else
            "  [yellow]No se detectó voz: la transcripción quedó vacía.[/yellow]",
        ])
    return code


LANGS = [("auto", "automático"), ("es", "español"), ("en", "inglés"), ("pt", "portugués"),
         ("fr", "francés"), ("de", "alemán"), ("it", "italiano")]
MODEL_NAMES = {"nemo-parakeet-tdt-0.6b-v3": "Parakeet v3",
               "onnx-community/whisper-large-v3-turbo": "Whisper large v3 turbo"}


def _ask_folder(out: Out, enter_keeps: bool = True) -> None:
    from rich.markup import escape

    from . import config
    current = config.base_dir()
    out.console.print()
    out.console.print("¿En qué carpeta guardo tus videos?", style="bold #f2ede8")
    out.console.print(f"Enter = {escape(short(current))}", style="grey62")
    while True:
        ans = out.console.input("[bold #e02626]›[/] Carpeta: ").strip()
        if not ans and not enter_keeps:
            return
        try:
            saved = config.set_folder(ans or str(current))
        except ValueError as e:
            out.console.print(f"[yellow]![/] {escape(str(e))}")
            continue
        out.console.print(f"Guardado: {escape(short(saved))}", style="grey62")
        return


def _first_run(out: Out) -> None:
    """Ask once where to save; the answer is remembered."""
    import os

    from . import config
    if not os.environ.get("DOWNVIDEO_DIR") and not config.settings().get("folder"):
        _ask_folder(out)


def _settings_menu(out: Out) -> None:
    import os

    from rich.markup import escape

    from . import config
    while True:
        lang, model = config.default_lang(), config.default_model()
        fixed = lambda var: f"  [yellow](fijado por {var})[/]" if os.environ.get(var) else ""  # noqa: E731
        i = _menu(out, "Configuración", [
            f"Carpeta  [grey62]{escape(short(config.base_dir()))}[/]{fixed('DOWNVIDEO_DIR')}",
            f"Idioma   [grey62]{dict(LANGS).get(lang, lang)}[/]",
            f"Modelo   [grey62]{MODEL_NAMES.get(model, model)}[/]{fixed('DOWNVIDEO_MODEL')}",
            "Volver",
        ], default=3)
        if i == 3:
            return
        if i == 0:
            if not os.environ.get("DOWNVIDEO_DIR"):
                out.console.print("Lo ya descargado no se mueve.", style="grey62")
                _ask_folder(out, enter_keeps=False)
        elif i == 1:
            _ask_language(out)
        elif not os.environ.get("DOWNVIDEO_MODEL"):
            names = [config.PARAKEET, config.WHISPER]
            j = _menu(out, "Modelo de transcripción", [
                "Parakeet v3             [grey62]rápido, 25 idiomas europeos (recomendado)[/]",
                "Whisper large v3 turbo  [grey62]otros idiomas; se descarga la primera vez[/]",
            ], default=names.index(model) if model in names else 0)
            config.save_setting("model", names[j])


def _ask_language(out: Out) -> None:
    from . import config
    codes = [c for c, _ in LANGS]
    current = config.default_lang()
    out.console.print("\nCon Parakeet el idioma se detecta solo; elegirlo ayuda a filtrar errores.",
                      style="grey62")
    j = _menu(out, "Idioma de tus videos", [n for _, n in LANGS] + ["otro (código, ej. ja)"],
              default=codes.index(current) if current in codes else 0)
    if j < len(codes):
        code = codes[j]
    else:
        code = out.console.input("[bold #e02626]›[/] Código de 2 letras: ").strip().lower()
        if len(code) != 2 or not code.isalpha():
            return
    config.save_setting("lang", code)
    if code != "auto" and code not in config.PARAKEET_LANGS and "parakeet" in config.default_model():
        if _menu(out, "Parakeet no entiende ese idioma. ¿Cambio a Whisper?", ["Sí", "No"]) == 0:
            config.save_setting("model", config.WHISPER)


def _menu(out: Out, title: str, rows: list, default: int = 0) -> int:
    """Numbered choice; Enter takes the default."""
    out.console.print()
    out.console.print(title, style="bold #f2ede8")
    for n, row in enumerate(rows, 1):
        out.console.print(f"  [bold #e02626]{n}[/]  {row}")
    while True:
        ans = out.console.input(
            f"[bold #e02626]›[/] 1-{len(rows)} [grey62](Enter = {default + 1})[/]: ").strip()
        if not ans:
            return default
        if ans.isdigit() and 1 <= int(ans) <= len(rows):
            return int(ans) - 1


def _ask_choices(a, out: Out, url: str) -> str:
    """Quality, container, audio and folder name. Returns the resolved video link."""
    from rich.text import Text

    from . import options, pipeline
    choose = _chooser(out)
    with out.console.status("Buscando el video...") as status:
        def pick(cands):
            status.stop()
            i = choose(cands)
            status.start()
            return i
        link, a.referer, info = pipeline.probe(url, a.referer, out.event,
                                               pick if choose else None)
    title = info.get("title") or "video"
    dur = info.get("duration")
    out.console.print()
    out.console.print(Text(title + (f"  ({_mmss(dur)})" if dur else ""), style="bold"))

    found = [] if a.audio_only else options.qualities(info)
    if len(found) > 1 and not a.quality:
        speed = options.load_speed()
        rows = [f"{q['res']}p".ljust(7) + f"[grey62]{options.describe(q['bytes'], speed)}[/]"
                for q in found]
        rows.append("Solo audio")
        i = _menu(out, "Calidad", rows)
        if i == len(found):
            a.audio_only = True
        else:
            a.quality = found[i]["res"]
        if not speed:
            out.console.print("El tiempo estimado aparece desde la segunda descarga.",
                              style="grey62")
    if not a.audio_only:
        if not a.container:
            kinds = options.containers(info, a.quality)
            a.container = kinds[_menu(out, "Formato", kinds)]
        if not a.mute:
            a.mute = _menu(out, "Audio", ["Con audio", "Sin audio"]) == 1
    if not a.audio_only and not a.subtitles:
        from . import translate
        first = "" if translate.cached_path() else ", baja ~120 MB la 1.a vez"
        a.subtitles = ["", "original", "es"][_menu(out, "Subtítulos", [
            "No",
            "Sí, en el idioma del video  [grey62](.srt)[/]",
            f"Sí, en español              [grey62](traducido del inglés{first})[/]"])]
    if not a.name:
        out.console.print()
        out.console.print("¿Con qué nombre guardo la carpeta?", style="bold #f2ede8")
        out.console.print("Enter = usa el título del video", style="grey62")
        a.name = out.console.input("[bold #e02626]›[/] Carpeta: ").strip()
    return link


def welcome(out: Out) -> None:
    """Banner for the interactive console."""
    from rich.table import Table
    from rich.text import Text

    from .banner import COLS, gear_text
    from .config import base_dir
    info = Text()
    info.append("D O W N V I D E O", style="bold #f2ede8")
    info.append(f"   v{__version__}\n\n", style="grey62")
    for i, step in enumerate(("video", "transcripción", "apuntes")):
        if i:
            info.append("  ›  ", style="bold #e02626")
        info.append(step, style="#f2ede8")
    info.append("\n\nSe guarda en\n", style="grey62")
    info.append(f"{short(base_dir())}\n\n", style="white")
    info.append("c  configuración  ·  Ctrl+C  salir\n", style="grey62")
    info.append("downvideo --help  ·  downvideo guide", style="grey62")
    out.console.print()
    if out.console.width >= COLS + 3 + 40:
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
    from .config import PROTECTED, base_dir, default_model
    model = default_model()
    rep = {"version": __version__, "python": sys.version.split()[0],
           "carpeta_base": str(base_dir()), "modelo": model,
           "modelo_descargado": engine.model_cached(model),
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
    from . import config
    if a.action:
        key = {"carpeta": "folder", "idioma": "lang", "modelo": "model"}.get(a.key, a.key)
        if a.action != "set" or key not in ("folder", "lang", "model") or not a.value:
            return out.error("uso: downvideo config set carpeta|idioma|modelo <valor>", EXIT_USAGE)
        try:
            if key == "folder":
                config.set_folder(a.value)
            else:
                config.save_setting(key, a.value)
        except ValueError as e:
            return out.error(str(e), EXIT_USAGE)
    elif not out.json and sys.stdin.isatty():
        _settings_menu(out)
        return EXIT_OK
    r = {"DOWNVIDEO_DIR": str(config.base_dir()), "DOWNVIDEO_MODEL": config.default_model(),
         "DOWNVIDEO_PROTECTED": config.PROTECTED, "idioma": config.default_lang()}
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
    g.add_argument("--quality", type=int, default=0, help="altura maxima, ej. 720 (default: mejor)")
    g.add_argument("--container", default="", choices=["", "mp4", "mkv", "webm"],
                   help="formato del video (default mp4)")
    g.add_argument("--mute", action="store_true", help="guardar el video sin audio")
    g.add_argument("--subtitles", nargs="?", const="original", default="",
                   choices=["original", "es"],
                   help="ademas, un .srt; 'es' lo traduce del ingles")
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
    c = sub.add_parser("config", parents=[common], help="ver o cambiar la configuracion")
    c.add_argument("action", nargs="?", default="", help="set")
    c.add_argument("key", nargs="?", default="", help="carpeta | idioma | modelo")
    c.add_argument("value", nargs="?", default="")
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
