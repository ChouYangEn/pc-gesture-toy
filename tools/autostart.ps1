# Put a GestureToy shortcut in your Startup folder (runs at login, no console window).
#
#   .\tools\autostart.ps1           # add (or update) the shortcut
#   .\tools\autostart.ps1 -Remove   # remove it
#
# Run start.bat (or .\tools\start.ps1) once first so that .venv exists.
# This is for the source checkout. The installer (GestureToy-Setup-*.exe) has the same option
# ("start GestureToy when you sign in to Windows") and writes the same Startup\GestureToy.lnk, so there is
# only ever one: whichever you set last wins, and uninstalling the installed copy removes the shortcut.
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
if (Test-Path $lnk) {
    $old = (New-Object -ComObject WScript.Shell).CreateShortcut($lnk).TargetPath
    if ($old -and $old -ne $pyw) { Write-Host "Replacing the Startup shortcut that started $old" }
}

$shell = New-Object -ComObject WScript.Shell
$s = $shell.CreateShortcut($lnk)
$s.TargetPath = $pyw
$s.Arguments = "-m gesture_toy"
$s.WorkingDirectory = $root
$s.Description = "GestureToy launcher"
$s.Save()
Write-Host "Added $lnk"
Write-Host "Logs go to var\logs\gesture-toy.log (there is no console window)."
