# AGENTS.md

## Using DownVideo (any agent)

If the user asks for notes, a summary or a transcript of a video, use the `downvideo` CLI.

1. Read the full contract, the workflow and the notes format with `downvideo guide`. The same text is in `src/downvideo/GUIDE.md`.
2. If `downvideo` is not on PATH, check with `uv run --directory <this repo> downvideo doctor` first.
3. To install: `uv tool install "downvideo[gpu] @ git+https://github.com/Gio-estoico/downvideo"`. Use `[cpu]` when there is no NVIDIA GPU.

When piped, output is JSON Lines. The last line is always `done` or `error`. Exit codes: 0 ok, 2 usage, 3 download, 4 transcription.

## Working on this repo

- Python 3.11–3.13, managed with `uv`. Set up with `uv sync --extra gpu` (or `--extra cpu`), then run `uv run downvideo doctor`.
- Layout:
  - `src/downvideo/pipeline.py` does the work and reports events.
  - `cli.py` parses arguments and runs commands; `output.py` renders JSON Lines or Rich output; `interactive.py` is the question-driven console.
  - `server.py` is the MCP layer, with background jobs; `clients.py` registers it in AI clients. The server must not import numpy, onnxruntime or the models: heavy work goes through `worker.py` in a child process (memory, and a Windows deadlock over stdio). Child processes must not inherit stdin.
  - `engine.py` handles onnx-asr; `translate.py` the English to Spanish subtitles.
  - `media.py` handles yt-dlp and ffmpeg; `options.py` the download choices and time estimate.
  - `config.py`, `errors.py`, `doctor.py` and `banner.py` hold settings, exit codes, the health check and the logo.
- Keep the CLI and MCP outputs in sync: both go through `pipeline.py`.
- Don't hardcode user paths. All configuration lives in `config.py` (environment variables and saved settings).
- Before committing: `uv run pytest`, `uv run ruff check src tests` and `uv run ruff format src tests`. Tests are offline; keep them that way.
- Smoke test: `uv run downvideo get jNQXAC9IVRw -d <tmp> --json` should end with a `done` event.
