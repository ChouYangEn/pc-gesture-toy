@echo off
rem Build GestureToy on this Windows machine: double-click tools\build-installer.bat
rem
rem   Output:  dist\GestureToy-Setup-VERSION.exe          the installer: give this to people
rem            dist\GestureToy-Setup-VERSION.exe.sha256   its SHA-256
rem            dist\GestureToy\                             the app folder the installer is made from
rem
rem The same steps as CI (.github\workflows\windows.yml), in the style of the KaraStrum and MuSheefacT
rem installers. Details: docs\build.md
rem   1. Python 3.12 (CI uses it; 3.11 to 3.14 also work)
rem   2. a build venv .venv-build in the repo folder (not .venv: that one belongs to start.bat)
rem   3. pip install every requirements*.txt plus packaging\requirements-build.txt (pinned PyInstaller)
rem   4. Inno Setup: an installed ISCC.exe, or the pinned Inno Setup 6.7.4 that packaging\build.ps1
rem      downloads (SHA-256 and signature checked) and runs from build\installer\tools
rem   5. PyInstaller with packaging\gesture_toy.spec (downloads the hand model once, checks its SHA-256)
rem   6. GestureToy.exe --selftest must pass
rem   7. packaging\build.ps1 compiles packaging\gesture_toy.iss into the installer and writes its .sha256
rem Nothing is installed system-wide and no admin rights are needed.
rem Try the installer without touching your real Start menu or settings:
rem   powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1
rem
rem Lines start with [OK] fine, [!!] works but read this, [XX] must be fixed, [..] working.
rem Keep this file ASCII with CRLF line endings, and only goto (no multi-line ( ) blocks): see start.bat.
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0.."
title GestureToy build

echo.
echo  GestureToy - build the installer
echo  --------------------------------

rem ---------------------------------------------------------------- Python 3.12 first
set "PY="
set "PYVER="
call :try_python py -3.12
if not defined PY call :try_python py -3.11
if not defined PY call :try_python py -3.13
if not defined PY call :try_python py -3.14
if not defined PY call :try_python python
if not defined PY goto :no_python
echo [OK] Python %PYVER% found (%PY%)
if not "%PYVER:~0,5%"=="3.12." echo [!!] CI builds with Python 3.12. Python %PYVER% should work too.
goto :python_done
:no_python
echo [XX] Python 3.11 to 3.14 was not found. Python 3.12 is best: CI builds with it.
echo      Fix: winget install -e --id Python.Python.3.12 --scope user
echo      Then close this window and run tools\build-installer.bat again.
goto :fail
:python_done

rem ---------------------------------------------------------------- .venv-build
set "BPY=.venv-build\Scripts\python.exe"
if not exist "%BPY%" goto :make_venv
"%BPY%" -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>nul
if errorlevel 1 goto :fix_venv
echo [OK] .venv-build is ready
goto :venv_done
:fix_venv
echo [!!] .venv-build stopped working (Python was upgraded, moved or removed). Rebuilding it ...
%PY% -m venv --clear .venv-build
if errorlevel 1 goto :venv_failed
if not exist "%BPY%" goto :venv_failed
echo [OK] .venv-build rebuilt
goto :venv_done
:make_venv
echo [..] Creating .venv-build (first build only) ...
%PY% -m venv .venv-build
if errorlevel 1 goto :venv_failed
if not exist "%BPY%" goto :venv_failed
echo [OK] .venv-build created
goto :venv_done
:venv_failed
echo [XX] Could not create .venv-build with %PY%.
echo      Fix: delete the .venv-build folder and run tools\build-installer.bat again.
goto :fail
:venv_done

rem ---------------------------------------------------------------- packages
set "REQS="
for %%f in (requirements*.txt) do call set "REQS=%%REQS%% -r %%f"
echo [..] Installing into .venv-build:%REQS% -r packaging\requirements-build.txt
"%BPY%" -m pip install --disable-pip-version-check %REQS% -r packaging\requirements-build.txt
if errorlevel 1 goto :pip_failed
echo [OK] Packages installed
goto :pip_done
:pip_failed
echo [XX] pip install failed. Read the pip messages above.
echo      Fix: check your internet connection or proxy, then run tools\build-installer.bat again.
goto :fail
:pip_done

rem ---------------------------------------------------------------- Inno Setup
rem build.ps1 -FindIscc prints [OK] with the path of ISCC.exe, or [!!] with what happens instead
rem (the pinned portable Inno Setup is downloaded at step 7) and how to install it yourself.
set "PS=powershell -NoProfile -ExecutionPolicy Bypass -File"
%PS% packaging\build.ps1 -FindIscc

rem ---------------------------------------------------------------- build
echo [..] Building with PyInstaller. This takes a few minutes ...
"%BPY%" -m PyInstaller --noconfirm --clean --log-level WARN --workpath build\pyinstaller --distpath dist packaging\gesture_toy.spec
if errorlevel 1 goto :build_failed
if not exist "dist\GestureToy\GestureToy.exe" goto :build_failed
echo [OK] Built dist\GestureToy\GestureToy.exe
goto :build_done
:build_failed
echo [XX] PyInstaller failed. Read its messages above.
echo      If GestureToy.exe from dist is running, quit it first: its folder cannot be replaced while it runs.
goto :fail
:build_done

rem ---------------------------------------------------------------- selftest
rem The exe is a window program: "start /wait" waits for it and passes on its exit code.
rem GESTURE_TOY_HOME keeps the selftest away from your real settings in %APPDATA%\GestureToy
rem and your logs and model cache in %LOCALAPPDATA%\GestureToy.
echo [..] Selftest of the new GestureToy.exe ...
set "GESTURE_TOY_HOME=%CD%\build\selftest-home"
if exist "build\selftest.txt" del "build\selftest.txt"
start "" /wait "dist\GestureToy\GestureToy.exe" --selftest "%CD%\build\selftest.txt"
set "RC=%ERRORLEVEL%"
set "GESTURE_TOY_HOME="
if exist "build\selftest.txt" type "build\selftest.txt"
if not exist "build\selftest.txt" echo      The selftest wrote no report.
if not "%RC%"=="0" goto :selftest_failed
echo [OK] Selftest passed
goto :selftest_done
:selftest_failed
echo [XX] GestureToy.exe --selftest failed (exit code %RC%). Read the [XX] lines above.
goto :fail
:selftest_done

rem ---------------------------------------------------------------- installer
echo [..] Building the installer with Inno Setup ...
%PS% packaging\build.ps1 -AppDir dist\GestureToy -OutDir dist
if errorlevel 1 goto :installer_failed
goto :installer_done
:installer_failed
echo [XX] The installer was not built. Read the [XX] line above.
goto :fail
:installer_done

echo.
echo Done.
echo   Give people:  dist\GestureToy-Setup-*.exe  - it installs into %%LOCALAPPDATA%%\Programs\GestureToy
echo   Try it first: powershell -NoProfile -ExecutionPolicy Bypass -File packaging\smoke_test.ps1
echo   Settings live in %%APPDATA%%\GestureToy, logs in %%LOCALAPPDATA%%\GestureToy, never in the program folder.
pause
goto :end

rem ---------------------------------------------------------------- helpers
:try_python
rem Usage: call :try_python py -3.12
rem Sets PY and PYVER when that command is Python 3.11 to 3.14.
set "FOUND="
for /f "tokens=2" %%v in ('%* --version 2^>nul') do set "FOUND=%%v"
if not defined FOUND goto :eof
%* -c "import sys; sys.exit(0 if (3, 11) <= sys.version_info[:2] <= (3, 14) else 1)" >nul 2>nul
if errorlevel 1 goto :eof
set "PY=%*"
set "PYVER=%FOUND%"
goto :eof

:fail
echo.
echo The build did not finish. Read the [XX] lines above, fix them, then run tools\build-installer.bat again.
pause
endlocal
exit /b 1

:end
endlocal
exit /b 0
