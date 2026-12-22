# Put a GestureToy shortcut in your Startup folder (runs at login, no console window).
#
#   .\tools\autostart.ps1           # add (or update) the shortcut
#   .\tools\autostart.ps1 -Remove   # remove it
#
# Run start.bat (or .\tools\start.ps1) once first so that .venv exists.
# This file must stay ASCII: Windows PowerShell 5.1 reads BOM-less scripts as cp950.
param([switch]$Remove)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$startup = [Environment]::GetFolderPath("Startup")
$lnk = Join-Path $startup "GestureToy.lnk"

if ($Remove) {
    if (Test-Path $lnk) { Remove-Item $lnk; Write-Host "Removed $lnk" } else { Write-Host "No shortcut to remove." }
    return
}

$pyw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pyw)) { throw "No .venv yet. Double-click start.bat (or run .\tools\start.ps1) first." }

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = "-m gesture_toy"
$s.WorkingDirectory = $root
$s.Description = "GestureToy launcher"
$s.Save()
Write-Host "Added $lnk"
Write-Host "Logs go to var\logs\gesture-toy.log (there is no console window)."
