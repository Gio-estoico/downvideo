"""downvideo: video -> local transcript -> study notes.

Humans get progress bars; scripts and AI agents get JSON Lines (one event per
line on stdout) whenever stdout is not a terminal, or with --json.
Run `downvideo guide` for the full agent-oriented reference.
"""

import argparse
import contextlib
import json
import sys
import time
from pathlib import Path

from . import __version__, config, pipeline
from .config import short
from .errors import EXIT_CANCELLED, EXIT_ERROR, EXIT_OK, EXIT_USAGE, DownVideoError
from .output import Out, mmss

COMMANDS = {
    "get",
    "file",
    "folder",
    "info",
    "read",
    "doctor",
    "model",
    "update",
    "guide",
    "mcp",
    "config",
    "connect",
}
OUTPUT_FLAGS = ("--json", "--human", "-q", "--quiet")


def cmd_get(args, out: Out) -> int:
    urls = args.urls
    link = ""  # already resolved when the interactive console looked the video up
    if not urls:
        if out.json or not sys.stdin.isatty():
            return out.error("falta el link (downvideo get <url>)", EXIT_USAGE)
        from . import interactive

        urls = [interactive.ask_link(out)]
        if not urls[0]:
            return out.error("no pegaste ningún link", EXIT_USAGE)
        link = interactive.ask_choices(args, out, urls[0])
    if args.name and len(urls) > 1:
        return out.error("--name sirve para un solo link", EXIT_USAGE)

    code = EXIT_OK
    for url in urls:
        try:
            _get_one(args, out, url, link)
        except DownVideoError as e:
            code = out.error(str(e), e.code)
    return code


def _get_one(args, out: Out, url: str, resolved: str) -> None:
    """Download and transcribe one link, then report it."""
    choose = None
    if not out.json:
        from . import interactive

        choose = interactive.chooser(out)
    folder = args.name or ""
    if args.dir:
        folder = str(Path(args.dir) / folder) if folder else args.dir

    started = time.time()
    result = pipeline.process_link(
        url,
        folder=folder,
        language=args.lang,
        fmt=args.format,
        model=args.model,
        keep_video=not args.audio_only,
        referer=args.referer,
        name_as_folder=bool(args.name),
        on_event=out.event,
        choose=choose,
        quality=args.quality,
        container=args.container,
        audio=not args.mute,
        resolved=resolved,
        subtitles=args.subtitles,
    )
    result["segundos_total"] = round(time.time() - started, 1)
    out.done(result, [] if out.json else _summary(result))


def _summary(result: dict) -> list:
    """Human-readable lines for a finished download."""
    from rich.markup import escape

    def name(path: str) -> str:
        return escape(Path(path).name)

    detail = result["detalle"]
    lines = [
        f"[green]Listo[/green] en {result['segundos_total']:.0f} s "
        f"({mmss(detail['duracion_seg'])} de video, {detail['dispositivo']})",
        f"  Carpeta:       {escape(short(result['carpeta']))}",
        f"  Transcripción: {name(result['transcripcion'])}",
    ]
    if result.get("subtitulos"):
        lines.append(f"  Subtítulos:    {name(result['subtitulos'])}")
    if result.get("subtitulos_es"):
        lines.append(f"  En español:    {name(result['subtitulos_es'])}")
    if result.get("aviso"):
        lines.append(f"  [yellow]![/] {escape(result['aviso'])}")
    if detail["segmentos"]:
        lines.append(
            "  Apuntes: pedile a tu IA 'escribi los apuntes de esta carpeta' (ver: downvideo guide)"
        )
    else:
        lines.append("  [yellow]No se detectó voz: la transcripción quedó vacía.[/yellow]")
    return lines


def cmd_file(args, out: Out) -> int:
    src = config.resolve(args.path)
    if not src.is_file():
        return out.error(f"no existe el archivo: {src}", EXIT_USAGE)
    fmt = pipeline.check_format(args.format)
    result = pipeline.transcribe_file(
        str(src), pipeline.out_path(str(src), fmt), fmt, args.lang, args.model, out.event
    )
    out.done(result, [f"[green]Listo[/green]: {result['salida']}"])
    return EXIT_OK


def cmd_folder(args, out: Out) -> int:
    root = config.resolve(args.path)
    if not root.is_dir():
        return out.error(f"no existe la carpeta: {root}", EXIT_USAGE)
    todo = pipeline.pending(str(root), not args.no_recursive)
    if not todo:
        out.done({"procesados": 0}, ["Nada pendiente: todo tiene transcripción."])
        return EXIT_OK
    out.say(f"{len(todo)} archivos pendientes")
    fmt = pipeline.check_format(args.format)
    outputs = []
    for i, media_path in enumerate(todo, 1):
        out.say(f"[{i}/{len(todo)}] {Path(media_path).name}")
        out.emit({"event": "item", "index": i, "total": len(todo), "media": media_path})
        result = pipeline.transcribe_file(
            media_path,
            pipeline.out_path(media_path, fmt),
            fmt,
            args.lang,
            args.model,
            out.event,
        )
        outputs.append(result["salida"])
    out.done(
        {"procesados": len(outputs), "salidas": outputs},
        [f"[green]Listo[/green]: {len(outputs)} transcripciones"],
    )
    return EXIT_OK


def cmd_info(args, out: Out) -> int:
    info = pipeline.video_info(args.url, args.referer)
    lines = [
        f"[bold]{info['titulo']}[/bold]",
        f"  Duración: {mmss(info['duracion_seg'])} · Canal: {info['canal']}"
        f" · Sitio: {info['sitio']}",
    ]
    lines += [f"  {mmss(c['inicio'])}  {c['titulo']}" for c in info["capitulos"]]
    out.done(info, lines)
    return EXIT_OK


def cmd_read(args, out: Out) -> int:
    path = config.resolve(args.path)
    if path.is_dir():
        transcripts = sorted(path.glob("*.txt"))
        if not transcripts:
            return out.error(f"no hay .txt en {path}", EXIT_USAGE)
        path = transcripts[0]
    if not path.is_file():
        return out.error(f"no existe: {path}", EXIT_USAGE)
    chunk = pipeline.read_chunk(path, args.start, args.max)
    if out.json:
        out.emit({"event": "done", **chunk})
    else:
        sys.stdout.write(chunk["texto"])
    return EXIT_OK


def cmd_doctor(args, out: Out) -> int:
    from . import doctor

    data = doctor.report()
    deno = "[green]ok[/green]" if data["deno"] != "no encontrado" else "falta"
    ffmpeg = "falta" if data["ffmpeg"].startswith("FALTA") else "[green]ok[/green]"
    model = "descargado" if data["modelo_descargado"] else "falta bajar"
    out.done(
        data,
        [
            f"DownVideo {data['version']} · Python {data['python']}",
            f"  Dispositivo: {data['dispositivo']}",
            f"  Modelo:      {data['modelo']} ({model})",
            f"  Carpeta:     {data['carpeta_base']}",
            f"  yt-dlp {data['yt_dlp']} · deno {deno} · ffmpeg {ffmpeg}",
            *(f"  [yellow]![/yellow] {w}" for w in data["avisos"]),
        ],
    )
    return EXIT_OK if data["ok"] else EXIT_ERROR


def cmd_model(args, out: Out) -> int:
    from . import engine

    started = time.time()
    out.say("Bajando y cargando el modelo (solo la primera vez, ~700 MB)...")
    engine.load()
    result = {"segundos": round(time.time() - started, 1), "dispositivo": engine.device()}
    out.done(
        result,
        [f"[green]Listo[/green] en {result['segundos']:.0f} s · {result['dispositivo']}"],
    )
    return EXIT_OK


def cmd_update(args, out: Out) -> int:
    import shutil
    import subprocess
    from importlib import reload

    uv = shutil.which("uv")
    if uv:
        installer = [uv, "pip", "install", "--python", sys.executable]
    else:
        installer = [sys.executable, "-m", "pip", "install"]
    code = subprocess.call(
        [*installer, "-U", "yt-dlp[default]"], stdout=subprocess.DEVNULL if out.json else None
    )

    from yt_dlp import version

    reload(version)  # report the version just installed, not the imported one
    out.done({"ok": code == 0, "yt_dlp": version.__version__}, [f"yt-dlp {version.__version__}"])
    return EXIT_OK if code == 0 else EXIT_ERROR


def cmd_guide(args, out: Out) -> int:
    from importlib.resources import files

    # Always plain Markdown: it is documentation, not command output.
    sys.stdout.write(files("downvideo").joinpath("GUIDE.md").read_text(encoding="utf-8"))
    return EXIT_OK


def cmd_config(args, out: Out) -> int:
    if args.action:
        aliases = {"carpeta": "folder", "idioma": "lang", "modelo": "model"}
        key = aliases.get(args.key, args.key)
        if args.action != "set" or key not in aliases.values() or not args.value:
            return out.error("uso: downvideo config set carpeta|idioma|modelo <valor>", EXIT_USAGE)
        try:
            if key == "folder":
                config.set_folder(args.value)
            else:
                config.save_setting(key, args.value)
        except ValueError as e:
            return out.error(str(e), EXIT_USAGE)
    elif not out.json and sys.stdin.isatty():
        from . import interactive

        interactive.settings_menu(out)
        return EXIT_OK
    values = {
        "DOWNVIDEO_DIR": str(config.base_dir()),
        "DOWNVIDEO_MODEL": config.default_model(),
        "DOWNVIDEO_PROTECTED": config.PROTECTED,
        "idioma": config.default_lang(),
    }
    out.done(values, [f"{key} = {value}" for key, value in values.items()])
    return EXIT_OK


def cmd_connect(args, out: Out) -> int:
    from . import clients

    entry = clients.server_entry()
    if not args.client:
        snippet = {"mcpServers": {"downvideo": entry}}
        out.done(
            snippet,
            [
                "Para Claude Desktop:  downvideo connect claude-desktop",
                "Para otro cliente MCP, agregá esto a su configuración:",
                "",
                json.dumps(snippet, ensure_ascii=False, indent=2).replace("[", "\\["),
            ],
        )
        return EXIT_OK
    config = clients.claude_desktop_config()
    if config is None:
        return out.error("no encontré Claude Desktop en esta computadora", EXIT_ERROR)
    try:
        backup = clients.register(config)
    except (OSError, ValueError) as e:
        return out.error(str(e), EXIT_ERROR)
    out.done(
        {"config": str(config), "respaldo": str(backup) if backup else None, "server": entry},
        [
            "[green]Listo[/green]: DownVideo agregado a Claude Desktop.",
            f"  Configuración: {short(config)}",
            "  Cerrá Claude del todo (ícono junto al reloj, Salir) y volvé a abrirlo.",
        ],
    )
    return EXIT_OK


def cmd_mcp(args, out) -> int:
    from .server import main as serve

    serve()
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--json", action="store_true", help="JSON Lines output (default when piped)"
    )
    common.add_argument("--human", action="store_true", help="human output even when piped")
    common.add_argument("-q", "--quiet", action="store_true", help="no progress bars")

    tr = argparse.ArgumentParser(add_help=False)
    tr.add_argument("-f", "--format", default="txt", help="txt | srt | vtt | md (default txt)")
    tr.add_argument("-l", "--lang", default="auto", help="ISO code, e.g. es, en (default auto)")
    tr.add_argument("-m", "--model", default="", help="onnx-asr model (default Parakeet v3)")

    parser = argparse.ArgumentParser(
        prog="downvideo",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Ejemplos:\n"
        "  downvideo https://youtu.be/XXXX\n"
        '  downvideo get https://youtu.be/XXXX -n "Curso Python" --audio-only\n'
        "  downvideo info https://youtu.be/XXXX --json\n"
        "  downvideo guide        instrucciones para agentes de IA\n"
        "\nExit codes: 0 ok, 1 error, 2 uso, 3 descarga, 4 transcripción, 130 cancelado",
    )
    parser.add_argument("--version", action="version", version=f"downvideo {__version__}")
    sub = parser.add_subparsers(dest="cmd", metavar="COMANDO")

    def command(name, handler, help_text, parents=(common,)):
        added = sub.add_parser(name, parents=list(parents), help=help_text)
        added.set_defaults(handler=handler)
        return added

    get = command("get", cmd_get, "bajar y transcribir uno o más links (default)", (common, tr))
    get.add_argument("urls", nargs="*", help="links o IDs de YouTube/Vimeo")
    get.add_argument(
        "-n", "--name", default="", help="nombre de la carpeta (default: título del video)"
    )
    get.add_argument("-d", "--dir", default="", help="carpeta base (default: DOWNVIDEO_DIR)")
    get.add_argument(
        "-a", "--audio-only", action="store_true", help="no guardar el video, solo audio"
    )
    get.add_argument(
        "--quality", type=int, default=0, help="altura máxima, ej. 720 (default: mejor)"
    )
    get.add_argument(
        "--container",
        default="",
        choices=["", "mp4", "mkv", "webm"],
        help="formato del video (default mp4)",
    )
    get.add_argument("--mute", action="store_true", help="guardar el video sin audio")
    get.add_argument(
        "--subtitles",
        nargs="?",
        const="original",
        default="",
        choices=["original", "es"],
        help="además, un .srt; 'es' lo traduce del inglés",
    )
    get.add_argument("--referer", default="", help="para embeds privados de plataformas de cursos")

    file = command("file", cmd_file, "transcribir un archivo local", (common, tr))
    file.add_argument("path")
    folder = command(
        "folder", cmd_folder, "transcribir todo lo pendiente de una carpeta", (common, tr)
    )
    folder.add_argument("path")
    folder.add_argument("--no-recursive", action="store_true")

    info = command("info", cmd_info, "título, duración y capítulos sin descargar")
    info.add_argument("url")
    info.add_argument("--referer", default="")

    read = command("read", cmd_read, "leer una transcripción (archivo o carpeta)")
    read.add_argument("path")
    read.add_argument("--start", type=int, default=0, help="desde este carácter")
    read.add_argument("--max", type=int, default=0, help="como máximo N caracteres")

    command("doctor", cmd_doctor, "revisar GPU, modelo, ffmpeg, yt-dlp, deno")
    command("model", cmd_model, "bajar el modelo de transcripción")
    command("update", cmd_update, "actualizar yt-dlp")
    command("guide", cmd_guide, "guía completa para agentes de IA")
    settings = command("config", cmd_config, "ver o cambiar la configuración")
    settings.add_argument("action", nargs="?", default="", help="set")
    settings.add_argument("key", nargs="?", default="", help="carpeta | idioma | modelo")
    settings.add_argument("value", nargs="?", default="")
    connect = command("connect", cmd_connect, "conectar con Claude Desktop u otra IA (MCP)")
    connect.add_argument("client", nargs="?", default="", choices=["", "claude-desktop"])
    command("mcp", cmd_mcp, "arrancar el servidor MCP (stdio)", ())
    return parser


def normalize_args(args: list) -> list:
    """Accept `downvideo <url>` and output flags written before the command.

    Returns [] when no command can be inferred.
    """
    flags = [a for a in args if a in OUTPUT_FLAGS]
    rest = [a for a in args if a not in OUTPUT_FLAGS]
    if rest and rest[0] not in COMMANDS and not rest[0].startswith("-"):
        rest = ["get", *rest]
    if rest and rest[0] in COMMANDS and rest[0] != "mcp":
        return [rest[0], *flags, *rest[1:]]
    if flags and not rest:
        return ["get", *flags]
    return rest


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(Exception):
            stream.reconfigure(encoding="utf-8")
    raw = list(sys.argv[1:] if argv is None else argv)
    args = normalize_args(raw)
    if not args:
        if not (sys.stdin.isatty() and sys.stdout.isatty()):
            build_parser().print_help()
            return EXIT_USAGE
        args = ["get"]  # bare `downvideo` in a terminal opens the interactive console

    try:
        parsed = build_parser().parse_args(args)
    except SystemExit as e:  # argparse exits with 0 for --help/--version, 2 for bad usage
        wants_json = "--json" in raw or (not sys.stdout.isatty() and "--human" not in raw)
        if e.code and wants_json:
            Out(True).error("argumentos inválidos (ver downvideo --help)", EXIT_USAGE)
        return e.code or 0
    if parsed.cmd == "mcp":
        return parsed.handler(parsed, None)

    as_json = getattr(parsed, "json", False) or (
        not sys.stdout.isatty() and not getattr(parsed, "human", False)
    )
    out = Out(as_json, getattr(parsed, "quiet", False))
    try:
        return parsed.handler(parsed, out)
    except KeyboardInterrupt:
        return out.error("cancelado", EXIT_CANCELLED)
    except DownVideoError as e:
        return out.error(str(e), e.code)
    except Exception as e:  # noqa: BLE001
        return out.error(f"{type(e).__name__}: {e}", EXIT_ERROR)


if __name__ == "__main__":
    sys.exit(main())
