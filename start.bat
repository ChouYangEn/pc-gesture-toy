@echo off
rem GestureToy for Windows: double-click this file.
rem
rem   start.bat           mouse and keyboard only
rem   start.bat camera    also install the webcam packages (once) and turn the camera on
rem   start.bat check     only run the environment checks, do not start
rem
rem Every launch checks the environment first and prints one line per check:
rem   [OK] fine   [!!] works, but read this   [XX] must be fixed   [--] info
rem Nothing is installed system-wide and no admin rights are needed: packages go into .venv here.
rem
rem Keep this file ASCII with CRLF line endings. cmd.exe reads .bat files in the system code page
rem (cp950 on a Traditional Chinese Windows) and mis-parses files with LF-only line endings.
rem Style: no multi-line ( ) blocks, only goto. A path with ")" in it breaks a block.
rem DisableDelayedExpansion: some machines turn it on in the registry, and then "[!!]" would vanish.
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title GestureToy

set "MODE=%~1"
if "%MODE%"=="" set "MODE=run"
set "CAMARG="
if /i "%MODE%"=="camera" set "CAMARG=--camera on"
if /i "%MODE%"=="run" goto :mode_ok
if /i "%MODE%"=="camera" goto :mode_ok
if /i "%MODE%"=="check" goto :mode_ok
echo Unknown option: %MODE%
echo Use one of:  start.bat   start.bat camera   start.bat check
goto :fail
:mode_ok

echo.
echo  GestureToy - checking your computer first
echo  ------------------------------------------

rem ---------------------------------------------------------------- Windows
set "WINVER="
set "WINMAJOR="
set "WINBUILD="
for /f "tokens=2 delims=[]" %%a in ('ver') do set "WINVER=%%a"
for /f "tokens=2 delims=. " %%m in ("%WINVER%") do set "WINMAJOR=%%m"
for /f "tokens=4 delims=. " %%b in ("%WINVER%") do set "WINBUILD=%%b"
if "%WINMAJOR%"=="" goto :win_unknown
if "%WINBUILD%"=="" set "WINBUILD=0"
if %WINMAJOR% LSS 10 goto :win_old
set "WINNAME=Windows 10"
if %WINBUILD% GEQ 22000 set "WINNAME=Windows 11"
echo [OK] %WINNAME% (build %WINBUILD%)
goto :win_done
:win_old
echo [!!] Windows %WINMAJOR% is older than Windows 10. It may work, but it is not tested.
goto :win_done
:win_unknown
echo [!!] Could not read the Windows version. Continuing anyway.
:win_done

rem ---------------------------------------------------------------- Python 3.11+
set "PY="
set "PYVER="
set "OLDPY="
call :try_python py -3
if not defined PY call :try_python python
if not defined PY goto :no_python
echo [OK] Python %PYVER% found (%PY%)
goto :python_done
:no_python
if defined OLDPY echo [XX] Python %OLDPY% is too old. GestureToy needs Python 3.11 or newer.
if not defined OLDPY echo [XX] Python was not found. GestureToy needs Python 3.11 or newer.
echo      Fix: open a new terminal window and run
echo             winget install Python.Python.3.12
echo           or download Python from https://www.python.org/downloads/
echo           and tick "Add python.exe to PATH" in the installer.
echo      If typing python opens the Microsoft Store, that is only a shortcut, not Python.
echo      Then close this window and double-click start.bat again.
goto :fail
:python_done

rem ---------------------------------------------------------------- .venv
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" goto :make_venv
"%VPY%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto :fix_venv
echo [OK] .venv is ready
goto :venv_done
:fix_venv
echo [!!] .venv stopped working (Python was upgraded, moved or removed). Rebuilding it ...
%PY% -m venv --clear .venv
if errorlevel 1 goto :venv_failed
if not exist "%VPY%" goto :venv_failed
echo [OK] .venv rebuilt
goto :venv_done
:make_venv
echo [..] Creating .venv next to start.bat (first run only) ...
%PY% -m venv .venv
if errorlevel 1 goto :venv_failed
if not exist "%VPY%" goto :venv_failed
echo [OK] .venv created
goto :venv_done
:venv_failed
echo [XX] Could not create .venv with %PY%.
echo      Fix: delete the .venv folder next to start.bat and double-click start.bat again.
echo      If it still fails, reinstall Python:  winget install Python.Python.3.12
goto :fail
:venv_done

rem ---------------------------------------------------------------- the rest is checked in Python
rem packages (installed only when requirements changed), camera packages, config, browser, port
set "PYTHONUTF8=1"
"%VPY%" -m gesture_toy --doctor --fix %CAMARG%
if errorlevel 1 goto :fail
if /i "%MODE%"=="check" goto :checked

rem ---------------------------------------------------------------- start
echo.
echo Starting GestureToy. Keep this window open: closing it (or Ctrl+C) quits GestureToy.
echo Summon or hide the launcher any time with its hotkey (Ctrl+Alt+Space unless you changed it).
echo.
"%VPY%" -m gesture_toy %CAMARG%
set "RC=%ERRORLEVEL%"
if "%RC%"=="0" goto :end
if "%RC%"=="-1073741510" goto :end
if "%RC%"=="4" goto :already
echo.
echo [XX] GestureToy stopped with an error (exit code %RC%). Read the messages above.
goto :fail
:already
echo This window closes in a few seconds.
timeout /t 6 >nul 2>nul
goto :end
:checked
echo.
echo Checks done. Double-click start.bat (without "check") to start GestureToy.
pause
goto :end

rem ---------------------------------------------------------------- helpers
:try_python
rem Usage: call :try_python py -3
rem Sets PY and PYVER when that command is Python 3.11 or newer; sets OLDPY when it is older.
set "FOUND="
for /f "tokens=2" %%v in ('%* --version 2^>nul') do set "FOUND=%%v"
if not defined FOUND goto :eof
%* -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 goto :try_python_old
set "PY=%*"
set "PYVER=%FOUND%"
goto :eof
:try_python_old
if not defined OLDPY set "OLDPY=%FOUND%"
goto :eof

:fail
echo.
echo GestureToy did not start. Read the [XX] lines above, fix them, then run start.bat again.
pause
endlocal
exit /b 1

:end
endlocal
exit /b 0
