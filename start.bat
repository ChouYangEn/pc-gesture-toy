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
rem The only thing it can install outside .venv is Python 3.12 for this Windows user,
rem and only after you answer Y (it never asks when GESTURE_TOY_NONINTERACTIVE=1).
rem
rem Keep this file ASCII with CRLF line endings. cmd.exe reads .bat files in the system code page
rem (cp950 on a Traditional Chinese Windows) and mis-parses files with LF-only line endings.
rem Style: no multi-line ( ) blocks, only goto. A path with ")" in it breaks a block.
rem DisableDelayedExpansion: some machines turn it on in the registry, and then "[!!]" would vanish.
setlocal EnableExtensions DisableDelayedExpansion
cd /d "%~dp0"
title GestureToy

rem GESTURE_TOY_NONINTERACTIVE=1: never ask, never wait for a key (scripts and CI). Questions count as "no".
set "ASK=1"
if "%GESTURE_TOY_NONINTERACTIVE%"=="1" set "ASK="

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

rem ---------------------------------------------------------------- Python 3.11 to 3.15, 3.12 first
rem The camera packages (mediapipe, opencv, numpy) publish Windows wheels for Python 3.11 to 3.15.
rem A newer Python may not even install the base packages. So: 3.12, 3.11, 3.13, 3.14, 3.15, then
rem whatever "py -3" or "python" is (accepted only inside that range), then a per-user Python 3.12
rem install that this window's PATH does not know about yet.
rem Keep 3, 11 and 3, 15 in sync with PY_MIN and CAMERA_PY_MAX in gesture_toy\doctor.py (tests check it).
set "PY="
set "PYVER="
set "OLDPY="
set "NEWPY="
set "NEWPYVER="
set "NOCAM="
call :find_python
if defined PY goto :python_ok
if defined NEWPY echo [!!] Only Python %NEWPYVER% was found. It is newer than the camera packages support (3.11 to 3.15).
if defined OLDPY echo [XX] Python %OLDPY% is too old. GestureToy needs Python 3.11 to 3.15 (3.12 is best).
if not defined NEWPY if not defined OLDPY echo [XX] Python was not found. GestureToy needs Python 3.11 to 3.15 (3.12 is best).
call :offer_python
if defined PY goto :python_ok
if defined NEWPY goto :python_new_only
echo      Fix: open a new terminal window and run
echo             winget install -e --id Python.Python.3.12 --scope user
echo           or download Python 3.12 from https://www.python.org/downloads/
echo           and tick "Add python.exe to PATH" in the installer.
echo      If typing python opens the Microsoft Store, that is only a shortcut, not Python.
echo      Then close this window and double-click start.bat again.
goto :fail
:python_new_only
if /i "%MODE%"=="camera" goto :python_new_camera
echo [!!] Using Python %NEWPYVER% for mouse and keyboard only: the camera stays off.
echo      Its packages may fail to install too. For the camera, install Python 3.12:
echo        winget install -e --id Python.Python.3.12 --scope user
set "PY=%NEWPY%"
set "PYVER=%NEWPYVER%"
set "NOCAM=1"
goto :python_done
:python_new_camera
echo [XX] The camera needs Python 3.11 to 3.15; this computer only has Python %NEWPYVER%.
echo      Fix: winget install -e --id Python.Python.3.12 --scope user
echo      then close this window and double-click start-camera.bat again.
goto :fail
:python_ok
echo [OK] Python %PYVER% found (%PY%)
:python_done

rem ---------------------------------------------------------------- .venv
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" goto :make_venv
"%VPY%" -c "import sys; v = sys.version_info[:2]; sys.exit(0 if (3, 11) <= v <= (3, 15) else 3 if v > (3, 15) else 1)" >nul 2>nul
set "VRC=%ERRORLEVEL%"
if "%VRC%"=="0" goto :venv_ok
if not "%VRC%"=="3" goto :fix_venv
if defined NOCAM goto :venv_ok
echo [!!] .venv was made with a Python that is too new for the camera. Rebuilding it with Python %PYVER% ...
goto :rebuild_venv
:venv_ok
echo [OK] .venv is ready
goto :venv_done
:fix_venv
echo [!!] .venv stopped working (Python was upgraded, moved or removed). Rebuilding it ...
:rebuild_venv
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
echo      If it still fails, reinstall Python:  winget install -e --id Python.Python.3.12 --scope user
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
if not defined ASK goto :end
echo This window closes in a few seconds.
timeout /t 6 >nul 2>nul
goto :end
:checked
echo.
echo Checks done. Double-click start.bat (without "check") to start GestureToy.
if defined ASK pause
goto :end

rem ---------------------------------------------------------------- helpers
:find_python
rem Sets PY and PYVER to the first Python 3.11 to 3.15; remembers NEWPY (too new) and OLDPY (too old).
call :try_python py -3.12
if not defined PY call :try_python py -3.11
if not defined PY call :try_python py -3.13
if not defined PY call :try_python py -3.14
if not defined PY call :try_python py -3.15
if not defined PY call :try_python py -3
if not defined PY call :try_python python
if not defined PY call :try_local
goto :eof

:try_local
rem A per-user Python 3.12 (python.org or winget) that this window's PATH does not know yet.
if not exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" goto :eof
set "CAND="%LOCALAPPDATA%\Programs\Python\Python312\python.exe""
goto :try_cand

:try_python
rem Usage: call :try_python py -3.12
set "CAND=%*"
:try_cand
rem Exit code of the probe: 0 = 3.11 to 3.15, 3 = newer, 2 = older, anything else = not there.
%CAND% -c "import sys; v = sys.version_info[:2]; sys.exit(0 if (3, 11) <= v <= (3, 15) else 3 if v > (3, 15) else 2)" >nul 2>nul
set "PRC=%ERRORLEVEL%"
if "%PRC%"=="0" goto :try_good
if "%PRC%"=="3" goto :try_new
if "%PRC%"=="2" goto :try_old
goto :eof
:try_good
call :py_version
set "PY=%CAND%"
set "PYVER=%FOUND%"
goto :eof
:try_new
if defined NEWPY goto :eof
call :py_version
set "NEWPY=%CAND%"
set "NEWPYVER=%FOUND%"
goto :eof
:try_old
if defined OLDPY goto :eof
call :py_version
set "OLDPY=%FOUND%"
goto :eof

:py_version
rem Sets FOUND to the version of %CAND%, e.g. 3.12.8 (through a file: no for /f quoting trouble).
set "FOUND=?"
set "VERFILE=%TEMP%\gesturetoy-pyver.txt"
%CAND% -c "import sys; print(*sys.version_info[:3], sep='.')" > "%VERFILE%" 2>nul
set /p FOUND=<"%VERFILE%"
del "%VERFILE%" >nul 2>nul
goto :eof

:offer_python
rem Asks once whether to install Python 3.12 for this user with winget; installs only after Y.
if not defined ASK goto :eof
where winget >nul 2>nul
if errorlevel 1 goto :eof
echo.
echo      GestureToy can install Python 3.12 now, for this Windows user only (no admin rights):
echo        winget install -e --id Python.Python.3.12 --scope user
echo      This accepts the Python license and the winget source terms on your behalf.
choice /c YN /n /m "     Install Python 3.12 now? [Y/N] "
if errorlevel 2 goto :eof
echo [..] Installing Python 3.12 with winget. This can take a few minutes ...
winget install -e --id Python.Python.3.12 --scope user --accept-source-agreements --accept-package-agreements
set "WRC=%ERRORLEVEL%"
if not "%WRC%"=="0" echo [!!] winget finished with exit code %WRC%. Looking for Python 3.12 anyway ...
set "PY="
call :try_local
if not defined PY call :try_python py -3.12
if defined PY echo [OK] Python 3.12 is installed. No need to restart: continuing.
if not defined PY echo [XX] Python 3.12 still cannot be found. Close this window and double-click start.bat again.
goto :eof

:fail
echo.
echo GestureToy did not start. Read the [XX] lines above, fix them, then run start.bat again.
if defined ASK pause
endlocal
exit /b 1

:end
endlocal
exit /b 0
