<#
.SYNOPSIS
  Builds the GestureToy Windows installer (dist\GestureToy-Setup-<version>.exe) with Inno Setup.

.DESCRIPTION
  The same approach as the owner's KaraStrum and MuSheefacT installers (docs\build.md): a pinned Inno Setup,
  a pinned Traditional Chinese message file, a .sha256 next to the installer and a size limit.
  Input: the PyInstaller one-folder app (-AppDir, default dist\GestureToy), built and selftested first by
  tools\build-installer.bat or the Windows CI.

  1. Version: pyproject.toml [project] version, which must equal gesture_toy\__init__.py __version__.
  2. Checks -AppDir: GestureToy.exe, _internal\, LICENSE.txt and THIRD-PARTY-LICENSES.txt.
  3. Finds ISCC.exe: -Iscc, PATH, the Inno Setup 6 uninstall entries in the registry, a portable copy in
     -WorkDir; else downloads Inno Setup 6.7.4 (SHA-256 + Authenticode checked) and unpacks it in portable
     mode into -WorkDir\tools (no registry entries, no Start menu, nothing installed). -PinnedInno skips
     PATH and the registry, so every build uses exactly 6.7.4 (CI).
  4. Downloads the pinned ChineseTraditional.isl (SHA-256 checked).
  5. Compiles packaging\gesture_toy.iss from a UTF-8-with-BOM, CRLF copy (ISCC reads scripts without a BOM in
     the ANSI code page).
  6. Writes <installer>.sha256 ("<sha256> *<name>") and fails when the installer is bigger than -MaxMB.
  Every download is pinned (URL + SHA-256). Lines start with [OK], [!!], [XX] or [..] like start.bat.
  -FindIscc only reports where ISCC.exe is (exit 0) or that it would be downloaded (exit 1).

.EXAMPLE
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File packaging\build.ps1 -AppDir D:\tmp\GestureToy -OutDir D:\tmp\out
#>
param(
  [string]$Version = "",
  [string]$AppDir = "",
  [string]$OutDir = "",
  [string]$WorkDir = "",
  [string]$Iscc = "",
  [int]$MaxMB = 120,
  [switch]$PinnedInno,
  [switch]$FindIscc
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

# ---- pinned downloads (the same Inno Setup and message file pins as KaraStrum and MuSheefacT)
$InnoVer  = "6.7.4"
$InnoUrl  = "https://github.com/jrsoftware/issrc/releases/download/is-6_7_4/innosetup-6.7.4.exe"
$InnoSha  = "a549929319f9120716677c685535ca4671e4b937b5fdc87e2585f32d8eb30e8c"
$IslUrl   = "https://raw.githubusercontent.com/jrsoftware/issrc/is-6_7_4/Files/Languages/Unofficial/ChineseTraditional.isl"
$IslSha   = "ab22b0ebf82969d1c9a7208e0e9f60e5119c0c95b9dacc00eb8e5582c7d3c604"
$AppName  = "GestureToy"

$Pack = $PSScriptRoot
$Root = Split-Path -Parent $Pack
if (-not $AppDir) { $AppDir = Join-Path $Root "dist\GestureToy" }
if (-not $OutDir) { $OutDir = Join-Path $Root "dist" }
if (-not $WorkDir) { $WorkDir = Join-Path $Root "build\installer" }
$AppDir = [IO.Path]::GetFullPath($AppDir)
$OutDir = [IO.Path]::GetFullPath($OutDir)
$WorkDir = [IO.Path]::GetFullPath($WorkDir)
$Dl = Join-Path $WorkDir "downloads"
$Portable = Join-Path $WorkDir "tools\innosetup-$InnoVer\ISCC.exe"

function Say([string]$level, [string]$msg) { Write-Host "[$level] $msg" }
function Fail([string]$msg, [string]$fix = "") {
  Say "XX" $msg
  if ($fix) { Write-Host "     $fix" }
  exit 1
}

# ---------------------------------------------------------------- ISCC.exe
function Find-InstalledIscc {
  if ($Iscc) { return $Iscc }
  if ($PinnedInno) { return "" }
  $c = Get-Command ISCC.exe -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  foreach ($k in "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1",
                 "HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1",
                 "HKLM:\Software\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1") {
    $loc = (Get-ItemProperty $k -ErrorAction SilentlyContinue).InstallLocation
    if ($loc -and (Test-Path (Join-Path $loc "ISCC.exe"))) { return (Join-Path $loc "ISCC.exe") }
  }
  return ""
}

if ($FindIscc) {
  $found = Find-InstalledIscc
  if (-not $found -and (Test-Path $Portable)) { $found = $Portable }
  if ($found) { Say "OK" "Inno Setup compiler: $found"; exit 0 }
  Say "!!" "Inno Setup 6 is not installed."
  Write-Host "     The build downloads the pinned Inno Setup $InnoVer (SHA-256 and signature checked) into"
  Write-Host "     build\installer\tools and runs it from there; nothing gets installed on this computer."
  Write-Host "     To install it yourself instead: winget install -e --id JRSoftware.InnoSetup"
  exit 1
}

function Get-Verified([string]$Url, [string]$Sha, [string]$Dest) {
  if ((Test-Path $Dest) -and ((Get-FileHash $Dest -Algorithm SHA256).Hash -eq $Sha.ToUpper())) { return }
  New-Item -ItemType Directory -Force (Split-Path $Dest) | Out-Null
  $part = "$Dest.part"
  Say ".." "download $Url"
  $curl = Join-Path $env:SystemRoot "System32\curl.exe"
  if (Test-Path $curl) {
    & $curl -fL --retry 5 --retry-delay 3 -sS -o $part $Url
    if ($LASTEXITCODE -ne 0) { Fail "download failed: $Url" "Check the internet connection or proxy, then build again." }
  } else {
    Invoke-WebRequest -UseBasicParsing -Uri $Url -OutFile $part
  }
  $got = (Get-FileHash $part -Algorithm SHA256).Hash
  if ($got -ne $Sha.ToUpper()) {
    Remove-Item $part -Force
    Fail "SHA-256 mismatch for $Url (expected $Sha, got $got)"
  }
  Move-Item -Force $part $Dest
}

function Get-Iscc {
  $found = Find-InstalledIscc
  if ($found) { return $found }
  if (Test-Path $Portable) { return $Portable }
  $exe = Join-Path $Dl "innosetup-$InnoVer.exe"
  Get-Verified $InnoUrl $InnoSha $exe
  $sig = Get-AuthenticodeSignature $exe
  if ($sig.Status -ne "Valid") { Fail "Inno Setup installer signature: $($sig.Status)" }
  # portable mode: no uninstaller, no registry entries, no Start menu or desktop icons
  $dir = Split-Path $Portable
  $p = Start-Process -FilePath $exe -Wait -PassThru -ArgumentList @("/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART",
        "/CURRENTUSER", "/PORTABLE=1", "/NOICONS", "/DIR=`"$dir`"")
  if ($p.ExitCode -ne 0 -or -not (Test-Path $Portable)) { Fail "unpacking Inno Setup $InnoVer failed (exit $($p.ExitCode))" }
  return $Portable
}

# ---------------------------------------------------------------- 1. version (one place: pyproject.toml)
if (-not $Version) {
  $pyproject = [IO.File]::ReadAllText((Join-Path $Root "pyproject.toml"), [Text.Encoding]::UTF8)
  $init = [IO.File]::ReadAllText((Join-Path $Root "gesture_toy\__init__.py"), [Text.Encoding]::UTF8)
  $m = [regex]::Match($pyproject, '(?m)^version\s*=\s*"([^"]+)"')
  $n = [regex]::Match($init, '(?m)^__version__ = "([^"]+)"')
  if (-not $m.Success) { Fail "no version in pyproject.toml" }
  if (-not $n.Success -or $n.Groups[1].Value -ne $m.Groups[1].Value) {
    Fail "pyproject.toml says $($m.Groups[1].Value) but gesture_toy\__init__.py says $($n.Groups[1].Value)" `
         "Set the same version in both files."
  }
  $Version = $m.Groups[1].Value
}
# Windows version resources take only numbers: 0.3.0-beta.1 -> 0.3.0, 0.4.0.dev0 -> 0.4.0, 0.4.0rc1 -> 0.4.0
$NumVersion = [regex]::Match($Version, '^\d+(\.\d+){1,3}(?=$|[^\d.]|\.[^\d])').Value
if ($NumVersion -notmatch '^\d+(\.\d+){1,3}$') { Fail "version $Version does not start with X.Y.Z" }
Say "OK" "Version $Version"

# ---------------------------------------------------------------- 2. the app folder
foreach ($f in "$AppName.exe", "_internal", "_internal\LICENSE.txt", "_internal\THIRD-PARTY-LICENSES.txt") {
  if (-not (Test-Path (Join-Path $AppDir $f))) {
    Fail "$AppDir has no $f" "Build the app first: tools\build-installer.bat (PyInstaller packaging\gesture_toy.spec)."
  }
}
$files = @(Get-ChildItem $AppDir -Recurse -File)
$appMB = ($files | Measure-Object Length -Sum).Sum / 1MB
Say "OK" ("App folder {0}: {1} files, {2:N1} MB" -f $AppDir, $files.Count, $appMB)

# ---------------------------------------------------------------- 3. + 4. Inno Setup and the Chinese messages
New-Item -ItemType Directory -Force $Dl, $OutDir | Out-Null
$IsccExe = Get-Iscc
$isccVer = (Get-Item $IsccExe).VersionInfo.ProductVersion
Say "OK" "Inno Setup compiler $isccVer : $IsccExe"
$IslDir = Join-Path $WorkDir "isl"
Get-Verified $IslUrl $IslSha (Join-Path $IslDir "ChineseTraditional.isl")
Say "OK" "ChineseTraditional.isl (Inno Setup $InnoVer, SHA-256 checked)"

# ---------------------------------------------------------------- 5. compile
$iss = Join-Path $WorkDir "gesture_toy.iss"
$text = [IO.File]::ReadAllText((Join-Path $Pack "gesture_toy.iss"), [Text.Encoding]::UTF8) -replace "`r?`n", "`r`n"
[IO.File]::WriteAllText($iss, $text, (New-Object Text.UTF8Encoding $true))
$setup = Join-Path $OutDir "$AppName-Setup-$Version.exe"
if (Test-Path $setup) { Remove-Item -Force $setup }
Say ".." "Compiling the installer (LZMA2 ultra, a few minutes) ..."
& $IsccExe /Qp "/DAppVersion=$Version" "/DNumVersion=$NumVersion" "/DAppDir=$AppDir" "/DOutDir=$OutDir" `
  "/DIslDir=$IslDir" "/DIconFile=$(Join-Path $Pack 'gesture_toy.ico')" $iss
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $setup)) { Fail "ISCC failed (exit $LASTEXITCODE)" "Read the ISCC messages above." }

# ---------------------------------------------------------------- 6. checksum + size
$sha = (Get-FileHash $setup -Algorithm SHA256).Hash.ToLower()
$name = Split-Path $setup -Leaf
[IO.File]::WriteAllText("$setup.sha256", "$sha *$name`n", (New-Object Text.UTF8Encoding $false))
$mb = (Get-Item $setup).Length / 1MB
Say "OK" ("Installer {0} ({1:N1} MB; app folder {2:N1} MB in {3} files)" -f $setup, $mb, $appMB, $files.Count)
Say "OK" "SHA-256 $sha (also in $name.sha256)"
if ($mb -gt $MaxMB) {
  Fail ("the installer is {0:N1} MB, more than -MaxMB {1}" -f $mb, $MaxMB) "Something big got bundled: see build\pruned.txt and packaging\prune.py."
}
exit 0
