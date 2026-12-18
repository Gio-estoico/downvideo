"""CLI output: JSON Lines for machines, Rich text and progress bars for people."""

import json

STAGE_LABEL = {
    "scan": "Buscando el video en la pagina",
    "download": "Descargando",
    "audio": "Extrayendo audio",
    "model": "Cargando modelo",
    "model_download": "Bajando modelo (~700 MB, 1.a vez)",
    "transcribe": "Transcribiendo",
    "translator_download": "Bajando traductor (~120 MB, 1.a vez)",
    "translate": "Traduciendo subtitulos",
}


def mmss(seconds) -> str:
    """MM:SS, or H:MM:SS from one hour on."""
    seconds = int(seconds or 0)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes:02d}:{secs:02d}"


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

    def emit(self, obj: dict):
        """One JSON line; ignored in human mode."""
        if self.json:
            print(json.dumps(obj, ensure_ascii=False), flush=True)

    def say(self, text: str, style: str = ""):
        """Human-readable line; ignored in JSON and quiet modes."""
        if not self.json and not self.quiet:
            self.console.print(text, style=style)

    def _bar(self):
        if self._progress is None:
            from rich.progress import (
                BarColumn,
                Progress,
                SpinnerColumn,
                TextColumn,
                TimeElapsedColumn,
            )

            self._progress = Progress(
                SpinnerColumn(),
                TextColumn("{task.description}"),
                BarColumn(),
                TextColumn("{task.percentage:>3.0f}%"),
                TimeElapsedColumn(),
                console=self.console,
                transient=True,
            )
            self._progress.start()
            self._task = self._progress.add_task("", total=100)
        return self._progress

    def event(self, e: dict):
        """Render a pipeline event as a JSON line or on the progress bar."""
        if self.json:
            if e["event"] != "log":
                self.emit(e)
            return
        kind = e["event"]
        if kind == "log" and e.get("topic") == "found":
            self.stop_bar()
            self.say(f"[cyan]{e['text']}[/cyan]")
        elif kind == "info":
            duration = e.get("duration_s")
            self.stop_bar()
            suffix = f"  ({mmss(duration)})" if duration else ""
            self.say(f"[bold]{e['title']}[/bold]{suffix}")
        elif kind == "stage" and not self.quiet:
            self._stage = e["stage"]
            label = STAGE_LABEL.get(e["stage"], e["stage"])
            self._bar().update(self._task, description=label, completed=0)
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
        """Final result: the whole dict as JSON, or the summary lines."""
        self.stop_bar()
        if self.json:
            self.emit({"event": "done", **result})
        else:
            for line in human_lines:
                self.say(line)

    def error(self, msg: str, code: int) -> int:
        """Report an error and return `code`, so callers can `return out.error(...)`."""
        self.stop_bar()
        if self.json:
            self.emit({"event": "error", "code": code, "message": msg})
        else:
            self.console.print(f"[red]Error:[/red] {msg}")
        return code
