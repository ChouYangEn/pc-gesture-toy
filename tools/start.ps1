# Start GestureToy on Windows. Creates .venv and installs packages the first time.
#
#   .\tools\start.ps1              # mouse/keyboard only
#   .\tools\start.ps1 -Camera      # also install the webcam packages and turn the camera on
#   .\tools\start.ps1 -Check       # only validate config\actions.toml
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

$req = if ($Camera) { "requirements-camera.txt" } else { "requirements.txt" }
$stamp = Join-Path $root (".venv\installed-" + $req)
if (-not (Test-Path $stamp)) {
    Write-Host "Installing $req ..."
    & $py -m pip install -r $req
    if ($LASTEXITCODE -ne 0) { throw "pip install failed" }
    New-Item -ItemType File -Path $stamp -Force | Out-Null
}

$env:PYTHONUTF8 = "1"
if ($Check) {
    & $py -m gesture_toy --check
} elseif ($Camera) {
    & $py -m gesture_toy --camera on
} else {
    & $py -m gesture_toy
}
