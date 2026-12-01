@echo off
setlocal
cd /d "%~dp0"
if not defined CAMERA_PYTHON set "CAMERA_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%CAMERA_PYTHON%" (
 echo Python not found. Set CAMERA_PYTHON to your Python 3.10 or newer executable.
 pause
 exit /b 1
)
"%CAMERA_PYTHON%" "%~dp0webrtc_server.py" --port 8768 --open-browser
pause
