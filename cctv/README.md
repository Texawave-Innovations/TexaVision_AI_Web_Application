# CCTV Stream — Mech Room (two cameras)

One dashboard for both cameras: live grid, per-camera status, reconnect, full-screen.
Browser playback uses **WebRTC (WHEP)** from **MediaMTX**; a **FastAPI** backend manages each camera independently.

> **Status: dashboard, discovery, state machine, MediaMTX and RTSP adapter work. Live footage from the
> actual cameras does NOT work yet**, because the cameras expose only the proprietary KP2P port
> (TCP 10000) and no RTSP/ONVIF. See [docs/KP2P-CAPTURE.md](docs/KP2P-CAPTURE.md).
> Until then both cameras honestly show `ERROR`; no fake video is ever shown.

## Layout
```
backend/app/        FastAPI: config, camera_discovery (MAC->IP), camera_manager (state + backoff),
                    adapters/ (kp2p, rtsp), services/mediamtx, api/routes, main
backend/config/     cameras.yaml  (camera registry, no secrets)
backend/.env        credentials (git-ignored; copy .env.example)
frontend/           React + Vite dashboard (built to frontend/dist, served by the backend)
mediamtx/           mediamtx.yml (paths cam1, cam2; WebRTC/WHEP)
scripts/            start.ps1, stop.ps1, diagnose.py
tools/              portable Node.js + MediaMTX (git-ignored)
logs/               backend.log (credentials redacted), process logs
```

## Run
- Start: double-click `START-CCTV.cmd` (opens http://localhost:8000). Stop: `STOP-CCTV.cmd`.
- Other devices on the LAN: open `http://<laptop-ip>:8000`; also set `webrtcAdditionalHosts` in
  `mediamtx/mediamtx.yml` to the laptop IP and allow ports 8000, 8889, 8189 in Windows Firewall.

## Setup from scratch
1. Python venv: `python -m venv .venv` then `.venv\Scripts\pip install -r backend\requirements.txt`
2. Frontend: with Node 22+ on PATH: `cd frontend`, `npm install`, `npm run build`
   (this project used the portable Node in `tools\`).
3. MediaMTX v1.21.4 binary in `tools\mediamtx\` (https://github.com/bluenviron/mediamtx/releases).
4. FFmpeg (installed via winget, `Gyan.FFmpeg`) is needed only when a future KP2P adapter must transcode.
5. `copy backend\.env.example backend\.env` and fill in camera credentials if/when RTSP is available.

## API
`GET /api/health` · `GET /api/cameras` · `GET /api/cameras/{id}` · `POST /api/cameras/{id}/reconnect` ·
`GET /api/cameras/{id}/stream` (returns the WHEP URL only while the camera is LIVE).

## Adding a camera
Append an entry to `backend/config/cameras.yaml` (id, name, MAC, protocol) and a matching path to
`mediamtx/mediamtx.yml`. New protocols: add an adapter in `backend/app/adapters/` and register it in `adapters/__init__.py`.

## DHCP / IP changes
Cameras are found by **MAC address** (ARP cache, then a /24 ping sweep) every connection attempt; the IPs
in `cameras.yaml` are only hints. Still, **reserve fixed IPs in your router's DHCP settings** (bind
each camera's MAC address to fixed addresses) so addresses stop moving.
Check current IPs any time: `.venv\Scripts\python.exe scripts\diagnose.py`.

## States
`CONNECTING`, `LIVE`, `OFFLINE` (not on LAN / port closed), `ERROR` (reachable but cannot stream),
`NOT_CONFIGURED`. Each camera retries on its own with exponential backoff (2 s doubling to ~60 s);
the Reconnect button retries immediately. One camera failing never affects the other.

## Troubleshooting
- **Both cameras ERROR "KP2P ... not implemented"**: expected today. Enable RTSP/ONVIF in the app or provide a packet capture.
- **OFFLINE "MAC not found"**: camera off, on another network, or router Wi-Fi/AP isolation is on. Ping it; run `diagnose.py`.
- **Dashboard blank / "Backend unreachable"**: run `START-CCTV.cmd`; see `logs\uvicorn.err.log`.
- **"MediaMTX down" badge**: see `logs\mediamtx.err.log`. Port conflicts on 8889/8189/8554 are the usual cause.
- **LIVE but black video in a browser on another PC**: set `webrtcAdditionalHosts` and open UDP/TCP 8189.
- **Windows Firewall prompt**: allow on Private networks only. Set the Wi-Fi profile to Private if devices cannot reach the laptop.

## AI model (YOLOv8) installation
The trained model **is included in this repository** at
`runs/detect/runs/cctv/yolov8s_v13_baseline/weights/` (`best.pt` used for inference, `last.pt` last epoch), together with
`args.yaml`, `results.csv` and `results.png` (training settings and metrics). It is the default path used by
`predict_colored.py` and `backend/app/services/detector.py`; override with the `DETECT_MODEL` env var.
No extra download is needed to run detection. `yolov8s.pt` (training only) is downloaded automatically by Ultralytics.

**Licence note:** the model is fine-tuned from Ultralytics YOLOv8 (AGPL-3.0), so it and code that uses it are subject to
AGPL-3.0 terms. Review with the project owner before any external redistribution or commercial use.

Detector settings (`backend/.env`): `DETECT_ENABLED` (1/0), `DETECT_CONF` (0.25), `DETECT_IMGSZ` (640), `DETECT_MODEL`.
Classes: `0 EMPTY`, `1 OCCUPIED`, `2 PERSON`, `3 UNCERTAIN`.

## Dataset setup (training only)
The dataset is **not published** (its frames show identifiable employees in the mech room, so it stays internal). It is the Roboflow export *CCTV Seat Occupancy Detection v13* (CC BY 4.0, 1316 images, 4 classes):
https://universe.roboflow.com/royals-workspace-oadp3/cctv-seat-occupancy-detection
1. Obtain it from the project owner (or export it from Roboflow in **YOLOv8** format) and extract into `dataset/` (`train/`, `valid/`, `test/`, `data.yaml`).
2. Set `path:` in `dataset/data.yaml` to your local `dataset` folder.
3. Train: `yolo detect train model=yolov8s.pt data=dataset/data.yaml epochs=100 imgsz=640 project=runs/cctv name=yolov8s_v13_baseline`
   (move/copy the resulting `weights/best.pt` to `runs/detect/runs/cctv/yolov8s_v13_baseline/weights/`).

## Run the AI on an image or video
`.venv\Scripts\python.exe predict_colored.py --source <image | video | folder>`
(needs a CUDA GPU; outputs go to `runs/detect/predict_colored*`). Live detection in the dashboard is switched on per camera.

## Never commit
`backend/.env`, `backend/config/cameras.yaml` (real MACs / device IDs), `auto.key` / `auto.crt` (MediaMTX TLS), footage,
datasets, logs, `tools/`. This repository is public.
