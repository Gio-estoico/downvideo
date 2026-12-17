# DownVideo installer for Windows.
#   .\scripts\install.ps1          auto-detects an NVIDIA GPU
#   .\scripts\install.ps1 -Gpu     force GPU build
#   .\scripts\install.ps1 -Cpu     force CPU build
param([switch]$Gpu, [switch]$Cpu, [switch]$SkipModel)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Falta uv. Instalalo con:  winget install astral-sh.uv   (o https://docs.astral.sh/uv/)" -ForegroundColor Red
    exit 1
}

$extra = "cpu"
if ($Gpu) { $extra = "gpu" }
elseif (-not $Cpu -and (Get-Command nvidia-smi -ErrorAction SilentlyContinue)) {
    & nvidia-smi -L 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) { $extra = "gpu" }
}
Write-Host "Instalando DownVideo ($extra)... la primera vez baja ~1-2 GB." -ForegroundColor Cyan
uv sync --python 3.12 --extra $extra
if ($LASTEXITCODE -ne 0) { Write-Host "uv sync fallo." -ForegroundColor Red; exit 1 }

if (-not $SkipModel) { uv run --no-sync downvideo model }
uv run --no-sync downvideo doctor
Write-Host "`nListo. Reinicia Claude Code para que cargue el servidor." -ForegroundColor Green
