@echo off
setlocal
cd /d "%~dp0"
if not defined CAMERA_PYTHON set "CAMERA_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%CAMERA_PYTHON%" (
  echo Python was not found at the configured path. See README.txt.
  pause
  exit /b 1
)
echo Camera Live will open at http://127.0.0.1:8765
echo Keep this window open while viewing cameras.
"%CAMERA_PYTHON%" "%~dp0server.py" --open-browser
pause
