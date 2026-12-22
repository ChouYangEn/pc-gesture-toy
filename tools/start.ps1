# Start GestureToy on Windows. Creates .venv and installs packages the first time.
# start.bat at the repo root does the same from a double-click.
#
#   .\tools\start.ps1              # mouse/keyboard only
#   .\tools\start.ps1 -Camera      # also install the webcam packages and turn the camera on
#   .\tools\start.ps1 -Check       # only run the environment checks (same as start.bat check)
#
# This file must stay ASCII: Windows PowerShell 5.1 reads BOM-less scripts as cp950.
param(
    [switch]$Camera,
    [switch]$Check
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) {
    Write-Host "Creating .venv ..."
    if (Get-Command py -ErrorAction SilentlyContinue) { & py -3 -m venv .venv } else { & python -m venv .venv }
    if (-not (Test-Path $py)) { throw "Could not create .venv (Python 3.11+ is required)" }
}

# Packages, config, browser and port are checked by the same doctor that start.bat runs.
# --fix installs requirements into .venv only when they changed (no reinstall on every launch).
$env:PYTHONUTF8 = "1"
$camArgs = @()
if ($Camera) { $camArgs = @("--camera", "on") }
& $py -m gesture_toy --doctor --fix @camArgs
if ($LASTEXITCODE -ne 0) { throw "Environment check failed: fix the [XX] lines above" }
if ($Check) { return }
& $py -m gesture_toy @camArgs
