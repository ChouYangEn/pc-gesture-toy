<#
.SYNOPSIS
  Installs GestureToy-Setup-*.exe silently into a throw-away folder, exercises it, upgrades it in place and
  uninstalls it while it runs, then installs and uninstalls once more with /DELETEUSERDATA.

.DESCRIPTION
  Like the KaraStrum and MuSheefacT smoke tests: everything happens under -WorkDir, in folders whose names
  contain Chinese characters and spaces (like a Taiwanese user profile): the program folder (/DIR=), and
  %APPDATA% / %LOCALAPPDATA% (environment variables, which GestureToy and its uninstaller both read;
  GESTURE_TOY_HOME is cleared). Without -WithShortcuts it passes /NOSHORTCUTS, so the real Start menu,
  desktop and Startup folder are never touched; CI (a throw-away runner) passes -WithShortcuts and checks
  that the Start menu, desktop and Startup shortcuts appear and disappear. It refuses to run when GestureToy
  is really installed on this computer (the smoke test installs and uninstalls the same AppId).

  1. silent install: files, uninstall registration (HKCU ...\Uninstall\{AppId}_is1), shortcuts
  2. the installed GestureToy.exe --selftest
  3. start it for real (--no-browser): the page answers, it announces itself for --stop, the settings appear
     in %APPDATA%\GestureToy, nothing is written into the program folder
  4. run the installer again while it runs (upgrade in place): Setup asks it to quit first (--stop)
  5. start it again, uninstall silently while it runs: the uninstaller asks it to quit; the program folder,
     the registration and the shortcuts are gone; your settings and local data are kept (the default)
  6. install again, uninstall with /DELETEUSERDATA: the settings and local data are gone too

  One line per check, [OK] / [XX] / [--] like start.bat, on the console and in -Report (UTF-8).
  Exit code = number of failed checks. This file must stay ASCII (Windows PowerShell 5.1 reads it as cp950).

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1 -Installer dist\GestureToy-Setup-0.3.0.exe -Report smoke.txt
#>
param(
  [string]$Installer = "",
  [string]$WorkDir = "",
  [string]$Report = "",
  [int]$Port = 8798,
  [switch]$WithShortcuts
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
$Root = Split-Path -Parent $PSScriptRoot
$AppId = "{C868061E-5726-4985-B589-44AC90215323}"
$UninstKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\${AppId}_is1"

$lines = New-Object System.Collections.Generic.List[string]
$fails = New-Object System.Collections.Generic.List[string]
function Say([string]$s) { Write-Host $s; $lines.Add($s) }
function Info([string]$s) { Say "[--] $s" }
function Check([string]$name, [bool]$ok, [string]$detail = "") {
  if ($ok) { Say "[OK] $name"; return }
  Say "[XX] $name"
  if ($detail) { foreach ($d in ($detail -split "`r?`n")) { if ($d.Trim()) { Say "     $d" } } }
  $fails.Add($name)
}
function Finish {
  Say ""
  if ($fails.Count) { Say "Smoke test FAILED: $($fails.Count) check(s): $($fails -join '; ')" } else { Say "Smoke test passed." }
  if ($Report) {
    $dir = Split-Path -Parent ([IO.Path]::GetFullPath($Report))
    New-Item -ItemType Directory -Force $dir | Out-Null
    [IO.File]::WriteAllLines([IO.Path]::GetFullPath($Report), $lines, (New-Object Text.UTF8Encoding $false))
  }
  exit $fails.Count
}

# anything unexpected (a cmdlet error with -ErrorAction Stop) still ends as an [XX] line and a report
trap { Check "the smoke test itself ran to the end" $false "$($_.Exception.Message) (line $($_.InvocationInfo.ScriptLineNumber))"; Finish }

if (-not $Installer) {
  $Installer = (Get-ChildItem (Join-Path $Root "dist") -Filter "GestureToy-Setup-*.exe" -ErrorAction SilentlyContinue |
                Sort-Object LastWriteTime | Select-Object -Last 1).FullName
}
if (-not $Installer -or -not (Test-Path $Installer)) { Check "installer found" $false "Build it first: tools\build-installer.bat"; Finish }
$Installer = (Resolve-Path $Installer).Path
if (-not $WorkDir) { $WorkDir = Join-Path $env:TEMP "gesturetoy-smoke" }
$WorkDir = [IO.Path]::GetFullPath($WorkDir)

# folder names with Chinese characters and spaces, written as code points so this file stays ASCII
function Z([int[]]$c) { -join ($c | ForEach-Object { [char]$_ }) }
$User     = Join-Path $WorkDir ((Z 0x6E2C,0x8A66) + " " + (Z 0x4F7F,0x7528,0x8005))   # test user
$App      = Join-Path $User ("GestureToy " + (Z 0x7A0B,0x5F0F))                       # GestureToy program
$Roaming  = Join-Path $User ("AppData " + (Z 0x6F2B,0x904A))                          # AppData roaming
$LocalApp = Join-Path $User ("AppData " + (Z 0x672C,0x6A5F))                          # AppData local
$Settings = Join-Path $Roaming "GestureToy"
$Local    = Join-Path $LocalApp "GestureToy"
$Tmp      = Join-Path $WorkDir "tmp"
if (-not $App.StartsWith($WorkDir) -or -not $Local.StartsWith($WorkDir)) { throw "bad paths (is this file saved as ASCII?)" }

$StartLnk = Join-Path ([Environment]::GetFolderPath("Programs")) "GestureToy.lnk"
$DeskLnk  = Join-Path ([Environment]::GetFolderPath("Desktop")) "GestureToy.lnk"
$BootLnk  = Join-Path ([Environment]::GetFolderPath("Startup")) "GestureToy.lnk"
if (Test-Path $UninstKey) {
  Check "GestureToy is not installed on this computer" $false "Uninstall it first: the smoke test installs and uninstalls the same AppId $AppId."
  Finish
}
if ($WithShortcuts -and ((Test-Path $StartLnk) -or (Test-Path $DeskLnk) -or (Test-Path $BootLnk))) {
  Check "no GestureToy shortcuts yet" $false "A GestureToy.lnk is already in the Start menu, on the desktop or in Startup; -WithShortcuts would replace it."
  Finish
}
if (Test-Path $User) { Remove-Item -Recurse -Force $User }   # a previous run's test folder (only ours, under -WorkDir)
New-Item -ItemType Directory -Force $Tmp, $Roaming, $LocalApp | Out-Null
Remove-Item Env:GESTURE_TOY_HOME -ErrorAction SilentlyContinue
$env:APPDATA = $Roaming
$env:LOCALAPPDATA = $LocalApp
$env:TEMP = $Tmp; $env:TMP = $Tmp
$Exe = Join-Path $App "GestureToy.exe"
$Unins = Join-Path $App "unins000.exe"
$Tasks = if ($WithShortcuts) { "desktopicon,autostart" } else { "" }

Info "installer: $Installer ($([math]::Round((Get-Item $Installer).Length / 1MB, 1)) MB)"
Info "program:   $App"
Info "settings:  $Settings"
Info "local:     $Local"

function Invoke-Setup([string]$log) {
  $argv = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/DIR=`"$App`"", "/TASKS=`"$Tasks`"", "/LOG=`"$log`"")
  if (-not $WithShortcuts) { $argv += "/NOSHORTCUTS" }
  $t0 = Get-Date
  $p = Start-Process -FilePath $Installer -Wait -PassThru -ArgumentList $argv
  return @($p.ExitCode, [int]((Get-Date) - $t0).TotalSeconds)
}
function Invoke-Uninstall([string]$log, [string[]]$extra = @()) {
  $argv = @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/LOG=`"$log`"") + $extra
  $p = Start-Process -FilePath $Unins -Wait -PassThru -ArgumentList $argv
  # the uninstaller finishes in a copy of itself: wait for the program folder to go
  for ($i = 0; $i -lt 240 -and (Test-Path $App); $i++) { Start-Sleep -Milliseconds 500 }
  return $p.ExitCode
}
function Start-App {
  $p = Start-Process -FilePath $Exe -ArgumentList @("--no-browser", "--port", "$Port") -PassThru
  $null = $p.Handle  # keep the handle: ExitCode and HasExited stay readable
  $ok = $false
  for ($i = 0; $i -lt 120 -and -not $p.HasExited; $i++) {
    Start-Sleep -Milliseconds 500
    try {
      $r = Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 -Uri "http://127.0.0.1:$Port/"
      if ($r.StatusCode -eq 200 -and $r.Content -match "GestureToy") { $ok = $true; break }
    } catch { }
  }
  return @{ Process = $p; Ok = $ok }
}
function Wait-Exit($p, [int]$seconds) {
  for ($i = 0; $i -lt $seconds * 2 -and -not $p.HasExited; $i++) { Start-Sleep -Milliseconds 500 }
  return $p.HasExited
}
function Test-LogLine([string]$log, [string]$text) {
  if (-not (Test-Path $log)) { return $false }
  return [bool](Select-String -LiteralPath $log -SimpleMatch -Pattern $text -Quiet)
}
function Get-LinkTarget([string]$lnk) {
  try { return (New-Object -ComObject WScript.Shell).CreateShortcut($lnk).TargetPath } catch { return "" }
}
function Get-Listing([string]$dir) {
  if (-not (Test-Path $dir)) { return @() }
  return @(Get-ChildItem -LiteralPath $dir -Recurse -File -Force | ForEach-Object { $_.FullName.Substring($dir.Length + 1) })
}
function Stop-Leftover($p) { if ($p -and -not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue } }

# ---------------------------------------------------------------- 1. install
$r = Invoke-Setup (Join-Path $WorkDir "install-1.log")
Check "silent install (exit $($r[0]), $($r[1]) s)" ($r[0] -eq 0) "See $WorkDir\install-1.log"
foreach ($f in "GestureToy.exe", "_internal", "_internal\gesture_toy\web\index.html", "_internal\models\hand_landmarker.task",
               "LICENSE.txt", "THIRD-PARTY-LICENSES.txt", "unins000.exe") {
  Check "installed $f" (Test-Path (Join-Path $App $f))
}
Check "license files only at the top of the program folder" (-not (Test-Path (Join-Path $App "_internal\THIRD-PARTY-LICENSES.txt")))
if (Test-Path $App) {
  $files = Get-Listing $App
  Info ("program folder: {0} files, {1:N1} MB" -f $files.Count, ((Get-ChildItem -LiteralPath $App -Recurse -File | Measure-Object Length -Sum).Sum / 1MB))
}
$reg = Get-ItemProperty $UninstKey -ErrorAction SilentlyContinue
Check "registered for uninstalling (HKCU, $($reg.DisplayName), version $($reg.DisplayVersion))" ($null -ne $reg -and $reg.DisplayName -like "GestureToy*")
if ($WithShortcuts) {
  Check "Start menu shortcut starts the installed exe" ((Get-LinkTarget $StartLnk) -eq $Exe) "$StartLnk -> $(Get-LinkTarget $StartLnk)"
  Check "desktop shortcut starts the installed exe" ((Get-LinkTarget $DeskLnk) -eq $Exe) "$DeskLnk -> $(Get-LinkTarget $DeskLnk)"
  Check "Startup shortcut (autostart) starts the installed exe" ((Get-LinkTarget $BootLnk) -eq $Exe) "$BootLnk -> $(Get-LinkTarget $BootLnk)"
} else {
  Check "no shortcuts (/NOSHORTCUTS)" (-not ((Test-Path $StartLnk) -or (Test-Path $DeskLnk) -or (Test-Path $BootLnk)))
}

# ---------------------------------------------------------------- 2. selftest of the installed exe
$st = Join-Path $WorkDir "installed-selftest.txt"
$p = Start-Process -FilePath $Exe -ArgumentList @("--selftest", "`"$st`"") -PassThru
$null = $p.Handle
if (-not $p.WaitForExit(180000)) { Stop-Leftover $p }
$stText = if (Test-Path $st) { [IO.File]::ReadAllText($st, [Text.Encoding]::UTF8) } else { "(no report)" }
$bad = ($stText -split "`r?`n" | Where-Object { $_ -match "^\[XX\]" }) -join "`n"
Check "installed GestureToy.exe --selftest (exit $(if ($p.HasExited) { $p.ExitCode } else { 'timeout' }))" ($p.HasExited -and $p.ExitCode -eq 0) $bad

# ---------------------------------------------------------------- 3. start it for real
$before = Get-Listing $App
$live = Start-App
Check "starts and serves its page on 127.0.0.1:$Port" $live.Ok
Check "announces itself for --stop (run\instance.json)" (Test-Path (Join-Path $Local "run\instance.json"))
Check "settings created in %APPDATA%\GestureToy\actions.toml" (Test-Path (Join-Path $Settings "actions.toml"))

# ---------------------------------------------------------------- 4. upgrade in place while it runs
$r = Invoke-Setup (Join-Path $WorkDir "install-2.log")
Check "upgrade in place while it runs (exit $($r[0]), $($r[1]) s)" ($r[0] -eq 0) "See $WorkDir\install-2.log"
Check "Setup asked the running copy to quit first" ((Wait-Exit $live.Process 5) -and (Test-LogLine (Join-Path $WorkDir "install-2.log") "GestureToy.exe --stop: exit code 0"))
Stop-Leftover $live.Process
Check "still one uninstall registration, same folder" ((Test-Path $UninstKey) -and ((Get-ItemProperty $UninstKey).InstallLocation.TrimEnd("\") -eq $App))
$added = @(Get-Listing $App | Where-Object { $before -notcontains $_ })
Check "nothing written into the program folder" ($added.Count -eq 0) ($added -join "`n")

# ---------------------------------------------------------------- 5. uninstall while it runs: your data stays
$live = Start-App
Check "starts again after the upgrade" $live.Ok
$wrote = @((Get-Listing $Settings | ForEach-Object { "settings\$_" }) + (Get-Listing $Local | ForEach-Object { "local\$_" }))
Info ("GestureToy wrote: " + ($wrote -join ", "))
$code = Invoke-Uninstall (Join-Path $WorkDir "uninstall-1.log")
Check "silent uninstall while it runs (exit $code)" ($code -eq 0) "See $WorkDir\uninstall-1.log"
Check "the uninstaller asked the running copy to quit" (Wait-Exit $live.Process 5)
Stop-Leftover $live.Process
Check "program folder removed" (-not (Test-Path $App)) ((Get-Listing $App) -join "`n")
Check "uninstall registration removed" (-not (Test-Path $UninstKey))
if ($WithShortcuts) {
  Check "shortcuts removed (Start menu, desktop, Startup)" (-not ((Test-Path $StartLnk) -or (Test-Path $DeskLnk) -or (Test-Path $BootLnk)))
}
Check "your settings are kept (default)" (Test-Path (Join-Path $Settings "actions.toml"))
Check "your local data is kept (default)" (Test-Path (Join-Path $Local "logs\gesture-toy.log"))
Check "no run file left behind" (-not (Test-Path (Join-Path $Local "run")))

# ---------------------------------------------------------------- 6. install + uninstall /DELETEUSERDATA
$r = Invoke-Setup (Join-Path $WorkDir "install-3.log")
Check "install again (exit $($r[0]), $($r[1]) s)" ($r[0] -eq 0) "See $WorkDir\install-3.log"
$code = Invoke-Uninstall (Join-Path $WorkDir "uninstall-2.log") @("/DELETEUSERDATA")
Check "silent uninstall /DELETEUSERDATA (exit $code)" ($code -eq 0) "See $WorkDir\uninstall-2.log"
Check "program folder removed" (-not (Test-Path $App))
Check "settings removed (/DELETEUSERDATA)" (-not (Test-Path $Settings)) ((Get-Listing $Settings) -join "`n")
Check "local data removed (/DELETEUSERDATA)" (-not (Test-Path $Local)) ((Get-Listing $Local) -join "`n")
Finish
