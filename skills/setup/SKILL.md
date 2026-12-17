---
name: setup
description: "Install, repair, diagnose or update DownVideo: creates its Python environment (GPU or CPU), downloads the transcription model, and checks ffmpeg/yt-dlp/deno. Use for /downvideo:setup, when the DownVideo tools are missing, or when downloads or transcription start failing. Arguments: (none) install, 'doctor' diagnose, 'update' update yt-dlp, 'gpu' / 'cpu' force a build."
argument-hint: "[doctor | update | gpu | cpu]"
---

# DownVideo setup

Talk to the user in their language.

The plugin root is the folder two levels above this skill's base directory (it contains `pyproject.toml`). Run every command from there, and quote the path: it may contain spaces or accents.

## 1. Requirement: uv

Check that `uv --version` works. If it doesn't, tell the user how to install it and stop:
- Windows: `winget install astral-sh.uv`
- macOS/Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`

They will need to open a new terminal or restart Claude Code afterwards.

## 2. Do what the argument asks

| Argument | Windows (PowerShell) | macOS / Linux |
|---|---|---|
| none | `& "<root>\scripts\install.ps1"` | `sh "<root>/scripts/install.sh"` |
| `gpu` | `& "<root>\scripts\install.ps1" -Gpu` | `sh "<root>/scripts/install.sh" --gpu` |
| `cpu` | `& "<root>\scripts\install.ps1" -Cpu` | `sh "<root>/scripts/install.sh" --cpu` |
| `doctor` | `uv run --directory "<root>" --no-sync downvideo doctor` | same |
| `update` | `uv run --directory "<root>" --no-sync downvideo update` | same |

The first install downloads about 1–2 GB of libraries plus about 700 MB of model, so allow up to 10 minutes and run it in the background if you can. Don't start it a second time while it runs.

On Windows, `uv sync` can fail with "being used by another process" (os error 32). That happens because the DownVideo server for this session is running from the same environment. Tell the user to disable it with `/mcp` and run setup again, or to run the script from a separate terminal and then restart Claude Code.

## 3. Explain the result

The script ends with the `doctor` report, as JSON. Translate it for the user:
- `dispositivo: cuda` means it runs on the GPU and is fast. `cpu` means it works, but slowly. If they have an NVIDIA card and still got `cpu`, suggest running setup with `gpu` and updating the graphics driver.
- Read each item in `avisos` back to them in plain words.
- After an install, they must **restart Claude Code** so the server loads.

Don't edit the plugin's code to work around an error. Report the exact message instead.
