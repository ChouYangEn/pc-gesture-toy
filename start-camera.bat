@echo off
rem GestureToy with hand gestures: same as "start.bat camera".
rem Installs the webcam packages the first time (into .venv only) and turns the camera on.
rem Keep this file ASCII with CRLF line endings (see start.bat).
call "%~dp0start.bat" camera
