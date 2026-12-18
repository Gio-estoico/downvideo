"""The interactive console: welcome banner, questions and settings menu."""

import os
import sys

from rich.markup import escape
from rich.table import Table
from rich.text import Text

from . import __version__, config, options, pipeline, translate
from .banner import COLS, gear_text
from .config import short
from .output import Out, mmss

ACCENT = "#e02626"
ACCENT_DARK = "#600606"
TEXT = "#f2ede8"
MUTED = "grey62"
PROMPT = f"[bold {ACCENT}]›[/]"
TITLE = f"bold {TEXT}"

LANGS = [
    ("auto", "automático"),
    ("es", "español"),
    ("en", "inglés"),
    ("pt", "portugués"),
    ("fr", "francés"),
    ("de", "alemán"),
    ("it", "italiano"),
]
MODEL_NAMES = {config.PARAKEET: "Parakeet v3", config.WHISPER: "Whisper large v3 turbo"}
SUBTITLE_CHOICES = ["", "original", "es"]


def welcome(out: Out) -> None:
    """Print the banner: gear, pipeline steps, download folder and key hints."""
    info = Text()
    info.append("D O W N V I D E O", style=TITLE)
    info.append(f"   v{__version__}\n\n", style=MUTED)
    for i, step in enumerate(("video", "transcripción", "apuntes")):
        if i:
            info.append("  ›  ", style=f"bold {ACCENT}")
        info.append(step, style=TEXT)
    info.append("\n\nSe guarda en\n", style=MUTED)
    info.append(f"{short(config.base_dir())}\n\n", style="white")
    info.append("c  configuración  ·  Ctrl+C  salir\n", style=MUTED)
    info.append("downvideo --help  ·  downvideo guide", style=MUTED)
    out.console.print()
    # On narrow terminals the gear would squeeze the text, so it is left out.
    if out.console.width >= COLS + 3 + 40:
        grid = Table.grid(padding=(0, 3))
        grid.add_column()
        grid.add_column(vertical="middle")
        grid.add_row(gear_text(), info)
        out.console.print(grid)
    else:
        out.console.print(info)
        out.console.print()
    out.console.rule(style=ACCENT_DARK)


def _question(out: Out, title: str, hint: str = "") -> None:
    out.console.print()
    out.console.print(title, style=TITLE)
    if hint:
        out.console.print(hint, style=MUTED)


def _input(out: Out, label: str) -> str:
    return out.console.input(f"{PROMPT} {label}: ").strip()


def _menu(out: Out, title: str, rows: list, default: int = 0) -> int:
    """Numbered choice. Returns the index; Enter takes the default."""
    _question(out, title)
    for n, row in enumerate(rows, 1):
        out.console.print(f"  [bold {ACCENT}]{n}[/]  {row}")
    while True:
        answer = _input(out, f"1-{len(rows)} [{MUTED}](Enter = {default + 1})[/]")
        if not answer:
            return default
        if answer.isdigit() and 1 <= int(answer) <= len(rows):
            return int(answer) - 1


def chooser(out: Out):
    """Picker for pages with several videos. None when nobody can answer."""
    if out.json or not sys.stdin.isatty():
        return None

    def choose(candidates: list) -> int:
        out.stop_bar()
        rows = [escape(url) for url in candidates]
        return _menu(out, f"La página tiene {len(candidates)} videos. ¿Cuál bajo?", rows)

    return choose


def _ask_folder(out: Out, enter_keeps: bool = True) -> None:
    """Ask for the download folder until a usable one is given.

    With enter_keeps, an empty answer saves the current folder; without it, the
    question is just cancelled.
    """
    current = config.base_dir()
    _question(out, "¿En qué carpeta guardo tus videos?", f"Enter = {escape(short(current))}")
    while True:
        answer = _input(out, "Carpeta")
        if not answer and not enter_keeps:
            return
        try:
            saved = config.set_folder(answer or str(current))
        except ValueError as e:
            out.console.print(f"[yellow]![/] {escape(str(e))}")
            continue
        out.console.print(f"Guardado: {escape(short(saved))}", style=MUTED)
        return


def _first_run(out: Out) -> None:
    """Ask where to save the first time; the answer is remembered."""
    if not os.environ.get("DOWNVIDEO_DIR") and not config.settings().get("folder"):
        _ask_folder(out)


def _fixed_by(variable: str) -> str:
    return f"  [yellow](fijado por {variable})[/]" if os.environ.get(variable) else ""


def settings_menu(out: Out) -> None:
    """Change folder, language or model until the user goes back."""
    back = 3
    while True:
        lang, model = config.default_lang(), config.default_model()
        folder = escape(short(config.base_dir()))
        choice = _menu(
            out,
            "Configuración",
            [
                f"Carpeta  [{MUTED}]{folder}[/]{_fixed_by('DOWNVIDEO_DIR')}",
                f"Idioma   [{MUTED}]{dict(LANGS).get(lang, lang)}[/]",
                f"Modelo   [{MUTED}]{MODEL_NAMES.get(model, model)}[/]"
                f"{_fixed_by('DOWNVIDEO_MODEL')}",
                "Volver",
            ],
            default=back,
        )
        if choice == back:
            return
        if choice == 0 and not os.environ.get("DOWNVIDEO_DIR"):
            out.console.print("Lo ya descargado no se mueve.", style=MUTED)
            _ask_folder(out, enter_keeps=False)
        elif choice == 1:
            _ask_language(out)
        elif choice == 2 and not os.environ.get("DOWNVIDEO_MODEL"):
            _ask_model(out)


def _ask_model(out: Out) -> None:
    models = [config.PARAKEET, config.WHISPER]
    current = config.default_model()
    choice = _menu(
        out,
        "Modelo de transcripción",
        [
            f"Parakeet v3             [{MUTED}]rápido, 25 idiomas europeos (recomendado)[/]",
            f"Whisper large v3 turbo  [{MUTED}]otros idiomas; se descarga la primera vez[/]",
        ],
        default=models.index(current) if current in models else 0,
    )
    config.save_setting("model", models[choice])


def _ask_language(out: Out) -> None:
    codes = [code for code, _ in LANGS]
    current = config.default_lang()
    out.console.print(
        "\nCon Parakeet el idioma se detecta solo; elegirlo ayuda a filtrar errores.",
        style=MUTED,
    )
    choice = _menu(
        out,
        "Idioma de tus videos",
        [name for _, name in LANGS] + ["otro (código, ej. ja)"],
        default=codes.index(current) if current in codes else 0,
    )
    if choice < len(codes):
        code = codes[choice]
    else:
        code = _input(out, "Código de 2 letras").lower()
        if len(code) != 2 or not code.isalpha():
            return
    config.save_setting("lang", code)
    unsupported = code != "auto" and code not in config.PARAKEET_LANGS
    if unsupported and "parakeet" in config.default_model():
        question = "Parakeet no entiende ese idioma. ¿Cambio a Whisper?"
        if _menu(out, question, ["Sí", "No"]) == 0:
            config.save_setting("model", config.WHISPER)


def ask_link(out: Out) -> str:
    """Welcome the user and ask for a link, opening the settings on request."""
    welcome(out)
    _first_run(out)
    while True:
        _question(
            out,
            "Pegá el link del video, o el de la página donde lo ves",
            "YouTube, Vimeo, Loom, Wistia o una página pública que tenga el video"
            "  ·  c = configuración",
        )
        answer = _input(out, "Link")
        if answer.lower() not in ("c", "config"):
            return answer
        settings_menu(out)


def _probe(args, out: Out, url: str) -> tuple:
    """Look the video up behind a spinner. Returns (link, metadata)."""
    choose = chooser(out)
    with out.console.status("Buscando el video...") as status:

        def pick(candidates):
            status.stop()
            index = choose(candidates)
            status.start()
            return index

        link, args.referer, info = pipeline.probe(
            url, args.referer, out.event, pick if choose else None
        )
    return link, info


def _ask_quality(args, out: Out, info: dict) -> None:
    found = [] if args.audio_only else options.qualities(info)
    if len(found) <= 1 or args.quality:
        return
    speed = options.load_speed()
    rows = [
        f"{q['res']}p".ljust(7) + f"[{MUTED}]{options.describe(q['bytes'], speed)}[/]"
        for q in found
    ]
    choice = _menu(out, "Calidad", [*rows, "Solo audio"])
    if choice == len(found):
        args.audio_only = True
    else:
        args.quality = found[choice]["res"]
    if not speed:
        out.console.print("El tiempo estimado aparece desde la segunda descarga.", style=MUTED)


def _ask_video_options(args, out: Out, info: dict) -> None:
    """Container, audio track and subtitles; skipped for audio-only downloads."""
    if args.audio_only:
        return
    if not args.container:
        kinds = options.containers(info, args.quality)
        args.container = kinds[_menu(out, "Formato", kinds)]
    if not args.mute:
        args.mute = _menu(out, "Audio", ["Con audio", "Sin audio"]) == 1
    if not args.subtitles:
        first = "" if translate.cached_path() else ", baja ~120 MB la 1.a vez"
        choice = _menu(
            out,
            "Subtítulos",
            [
                "No",
                f"Sí, en el idioma del video  [{MUTED}](.srt)[/]",
                f"Sí, en español              [{MUTED}](traducido del inglés{first})[/]",
            ],
        )
        args.subtitles = SUBTITLE_CHOICES[choice]


def ask_choices(args, out: Out, url: str) -> str:
    """Fill the download options into `args`. Returns the resolved video link."""
    link, info = _probe(args, out, url)
    title = info.get("title") or "video"
    duration = info.get("duration")
    out.console.print()
    suffix = f"  ({mmss(duration)})" if duration else ""
    out.console.print(Text(title + suffix, style="bold"))

    _ask_quality(args, out, info)
    _ask_video_options(args, out, info)
    if not args.name:
        _question(out, "¿Con qué nombre guardo la carpeta?", "Enter = usa el título del video")
        args.name = _input(out, "Carpeta")
    return link
