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
  - `cli.py` is the console and JSON Lines layer.
  - `server.py` is the MCP layer, with background jobs.
  - `engine.py` handles onnx-asr.
  - `media.py` handles yt-dlp and ffmpeg.
- Keep the CLI and MCP outputs in sync: both go through `pipeline.py`.
- Don't hardcode user paths. All configuration lives in `config.py` (environment variables).
- Smoke test: `uv run downvideo get jNQXAC9IVRw -d <tmp> --json` should end with a `done` event.
