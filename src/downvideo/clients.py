"""Register the MCP server in AI clients."""

import json
import os
import shutil
import sys
from datetime import datetime
from pathlib import Path

CONFIG_NAME = "claude_desktop_config.json"


def server_entry() -> dict:
    """How an MCP client launches this installation's server (absolute path)."""
    exe = shutil.which("downvideo-mcp")
    if exe:
        return {"command": str(Path(exe).absolute())}
    return {"command": sys.executable, "args": ["-m", "downvideo.server"]}


def _claude_desktop_dirs() -> list:
    """Folders where the different builds of Claude Desktop keep their config."""
    home = Path.home()
    if sys.platform == "darwin":
        return [home / "Library" / "Application Support" / "Claude"]
    if sys.platform != "win32":
        return [home / ".config" / "Claude"]
    local = Path(os.environ.get("LOCALAPPDATA") or home / "AppData" / "Local")
    roaming = Path(os.environ.get("APPDATA") or home / "AppData" / "Roaming")
    return [
        *local.glob("Claude-Data/*"),
        *local.glob("Packages/Claude_*/LocalCache/Roaming/Claude"),
        roaming / "Claude",
    ]


def claude_desktop_config() -> Path | None:
    """The config file in use: the most recently written one among the known places.

    Without any config file, the first existing data folder. None when Claude
    Desktop does not seem to be installed.
    """
    folders = _claude_desktop_dirs()
    files = [f / CONFIG_NAME for f in folders if (f / CONFIG_NAME).is_file()]
    if files:
        return max(files, key=lambda f: f.stat().st_mtime)
    return next((f / CONFIG_NAME for f in folders if f.is_dir()), None)


def register(config: Path) -> Path | None:
    """Add or update the "downvideo" server in `config`, keeping everything else.

    Returns the backup of the previous file, or None when there was none.
    Raises ValueError when the file exists but is not a JSON object.
    """
    data, backup = {}, None
    if config.is_file():
        text = config.read_text(encoding="utf-8-sig")
        if text.strip():
            try:
                data = json.loads(text)
            except json.JSONDecodeError as e:
                raise ValueError(f"{config} no es un JSON válido (línea {e.lineno}).") from e
        if not isinstance(data, dict):
            raise ValueError(f"{config} no tiene el formato esperado.")
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = config.with_name(f"{config.name}.antes-de-downvideo-{stamp}")
        shutil.copy2(config, backup)
    data.setdefault("mcpServers", {})["downvideo"] = server_entry()
    config.parent.mkdir(parents=True, exist_ok=True)
    temp = config.with_name(f"{config.name}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temp, config)
    return backup
