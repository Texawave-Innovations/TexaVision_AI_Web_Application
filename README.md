# TexaVision AI Web Application

CCTV AI monitoring and seat-occupancy detection: camera connectivity, live WebRTC streaming,
a FastAPI backend with YOLOv8 detection, and a React monitoring dashboard.

## Repository layout

| Folder | Purpose |
|---|---|
| `cctv/` | Main application. `backend/` (FastAPI, camera adapters `kp2p`/`rtsp`, MediaMTX + FFmpeg publishing, YOLOv8 `detector.py`), `frontend/` (React + Vite dashboard, WHEP playback), `mediamtx/` config, `scripts/`, `docs/`. |
| `camera-live/` | Earlier standalone prototype: KP2P camera protocol client, local viewer, WebRTC server, optional fire/smoke ONNX detection, ERP documentation generators. |

The two folders are independent (no cross-imports); each carries its own copy of the KP2P protocol code.

## Not included in this repository

For security, size and licensing reasons the following are **not** in Git and must be supplied locally:

- **Model weights.** None are committed. Obtain them separately:
  - Seat occupancy: train or obtain a YOLOv8 model (classes `EMPTY`, `OCCUPIED`, `PERSON`, `UNCERTAIN`) and place it where `cctv/backend/app/services/detector.py` expects it. The base `yolov8s.pt` can be downloaded from [Ultralytics](https://docs.ultralytics.com/models/yolov8/).
  - Fire/smoke detection (`camera-live`): `fire-smoke.onnx`; see `camera-live/FIRE-AI-SETUP.txt`. Check the model's licence before use.
- **Training dataset.** Excluded until its Roboflow licence and redistribution terms are verified.
- **Secrets and device data.** `backend/.env` (camera credentials), TLS keys/certificates, `backend/config/cameras.yaml` (device IDs, MACs, IPs), packet captures, footage and logs.
- **Environments and binaries.** `.venv`, `node_modules`, `mediamtx.exe`, bundled runtimes.

## Setup (`cctv/`)

1. `cd cctv`, create a virtualenv and `pip install -r backend/requirements.txt`.
2. `copy backend\.env.example backend\.env` and fill in camera credentials (never commit this file).
3. `copy backend\config\cameras.example.yaml backend\config\cameras.yaml` and enter your cameras' details.
4. Download [MediaMTX](https://github.com/bluenviron/mediamtx/releases) and use `cctv/mediamtx/mediamtx.yml`.
5. Add model weights as described above.
6. `cd frontend && npm install && npm run build`.
7. Start with `START-CCTV.cmd`; stop with `STOP-CCTV.cmd`. See `cctv/README.md` for details.

## Security notes

- Credentials are read only by the backend and never sent to the browser.
- Do not expose the local servers to the public internet.
- Only capture traffic from cameras and apps you own.
