@echo off
setlocal
cd /d "%~dp0"
if not defined CAMERA_PYTHON set "CAMERA_PYTHON=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if not exist "%CAMERA_PYTHON%" (
  echo Python was not found. Set CAMERA_PYTHON to your Python 3.10 or newer executable.
  pause
  exit /b 1
)
echo Installing the optional image-inference runtime into this project folder.
echo This requires access to the Python package index and may download large dependencies.
"%CAMERA_PYTHON%" -m pip install --disable-pip-version-check --index-url https://pypi.org/simple --target "%~dp0ai-runtime-repaired" onnxruntime opencv-python-headless
if errorlevel 1 (
  echo Installation failed. Check the package-index/network settings and try again.
  pause
  exit /b 1
)
echo Runtime installed. The included fire-smoke.onnx model will be loaded automatically.
echo Restart START-MECH-WEBRTC.cmd after adding the model.
pause
