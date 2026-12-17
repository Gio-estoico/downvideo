#!/usr/bin/env sh
# DownVideo installer for macOS / Linux.
#   ./scripts/install.sh          auto-detects an NVIDIA GPU (Linux)
#   ./scripts/install.sh --gpu    force GPU build
#   ./scripts/install.sh --cpu    force CPU build
set -e
cd "$(dirname "$0")/.."

if ! command -v uv >/dev/null 2>&1; then
  echo "Falta uv. Instalalo: curl -LsSf https://astral.sh/uv/install.sh | sh"
  exit 1
fi

extra=cpu
case "$1" in
  --gpu) extra=gpu ;;
  --cpu) extra=cpu ;;
  *) if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then extra=gpu; fi ;;
esac

echo "Instalando DownVideo ($extra)... la primera vez baja ~1-2 GB."
uv sync --python 3.12 --extra "$extra"
[ "$2" = "--skip-model" ] || uv run --no-sync downvideo model
uv run --no-sync downvideo doctor
echo "Listo. Reinicia Claude Code para que cargue el servidor."
