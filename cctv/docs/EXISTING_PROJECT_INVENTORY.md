# Existing Project Inventory — TexaVision CCTV Baseline

**Audited:** 2026-12-03  
**Branch:** develop  
**Purpose:** Pre-SaaS baseline — record every existing feature so nothing is accidentally broken.

---

## 1. Root Structure

| Path | Type | Purpose |
|------|------|---------|
| `.claude/` | dir | Claude Code project config |
| `.github/workflows/` | dir | CI/CD workflows |
| `.venv/` | dir | Python virtual environment |
| `backend/` | dir | FastAPI backend |
| `cctv/` | dir | Nested project copy (legacy) |
| `dataset/` | dir | YOLO training dataset |
| `docs/` | dir | Documentation |
| `frontend/` | dir | React SPA |
| `logs/` | dir | Runtime logs |
| `mediamtx/` | dir | MediaMTX config |
| `nginx/` | dir | Nginx config |
| `runs/detect/` | dir | YOLO inference output runs |
| `scripts/` | dir | PowerShell/Python helper scripts |
| `tools/` | dir | Bundled binaries (MediaMTX exe, Node.js) |
| `auto.crt` / `auto.key` | files | Self-signed TLS certificate |
| `predict_colored.py` | file | Standalone YOLO prediction script |
| `README.md` | file | Project readme |
| `START-CCTV.cmd` / `STOP-CCTV.cmd` | files | Windows startup/shutdown scripts |
| `test video.mp4` | file | Test video for inference |
| `yolov8s.pt` | file | YOLOv8s base model weights |

---

## 2. Backend — `backend/`

### Tech Stack
- **Framework:** FastAPI (>=0.115) with async lifespan
- **Runtime:** Uvicorn
- **AI:** Ultralytics YOLOv8 (>=8.3)
- **CV:** OpenCV headless (>=4.9)
- **Config:** PyYAML + python-dotenv
- **HTTP client:** httpx
- **Database:** None yet (alembic folder exists but no migrations)

### Entry Point — `backend/app/main.py`
- FastAPI app with lifespan context manager
- Starts `MediaMTX`, `CameraManager`, and `DETECTOR` on startup
- Serves React SPA from `frontend/dist/`
- All routes under `/api`

### Configuration — `backend/app/config.py`
- `Settings` dataclass reads from `.env`
- `CameraConfig` dataclass: id, name, model, device_id, firmware, mac, last_known_ip, protocol, ports
- Credentials read from env at call-time only (never logged or sent to browser)
- Camera registry loaded from `backend/config/cameras.yaml`

### Environment Variables (`backend/.env.example`)
```
MEDIAMTX_API=http://127.0.0.1:9997
MEDIAMTX_WEBRTC_PORT=8889
MEDIAMTX_RTSP_PORT=8554
CAM1_USER / CAM1_PASSWORD / CAM1_PASSWORD_FORMAT
CAM2_USER / CAM2_PASSWORD / CAM2_PASSWORD_FORMAT
DETECT_MODEL, DETECT_CONF, DETECT_IMGSZ, DETECT_ENABLED
SCAN_SUBNET, LOG_LEVEL
```

### Camera Registry — `backend/config/cameras.yaml`
Currently 2 cameras:
| ID | Name | Model | Protocol | MAC |
|----|------|-------|----------|-----|
| cam1 | Mech Room Camera 1 | TI8184-A | kp2p | A4:86:DB:1F:E6:C5 |
| cam2 | Mech Room Camera 2 | TI8205-A | kp2p | A4:86:DB:DC:BF:70 |

### API Routes — `backend/app/api/routes.py`

| Method | Path | Function |
|--------|------|----------|
| GET | `/api/health` | System health, MediaMTX status, camera states |
| GET | `/api/cameras` | List all cameras with public info |
| GET | `/api/cameras/{id}` | Single camera detail |
| GET | `/api/cameras/{id}/detections` | Latest YOLO detections for camera |
| POST | `/api/cameras/{id}/detection?enabled=` | Toggle AI detection on/off |
| POST | `/api/cameras/{id}/reconnect` | Force reconnect |
| GET | `/api/cameras/{id}/stream` | WHEP URL for WebRTC playback |

### Camera Adapters — `backend/app/adapters/`
- `base.py` — Abstract base adapter
- `kp2p.py` — TP-Link KP2P proprietary P2P protocol adapter
- `kp2p_protocol.py` — KP2P wire protocol implementation
- `rtsp.py` — Generic RTSP adapter (via FFmpeg/OpenCV)

### Services — `backend/app/services/`
- `detector.py` — YOLO inference engine (singleton `DETECTOR`)
  - Threaded worker; processes newest frame only (stale frames dropped)
  - Classes: 0=EMPTY, 1=OCCUPIED, 2=PERSON, 3=UNCERTAIN
  - Per-camera on/off toggling
  - Results: normalized boxes (0-1), counts, confidence
  - Model path: `runs/detect/runs/cctv/yolov8s_v13_baseline/weights/best.pt`
- `mediamtx.py` — MediaMTX API client (health check, stream management)
- `ffmpeg_publisher.py` — FFmpeg-based RTSP→MediaMTX publisher

### Other Modules
- `camera_manager.py` — Manages camera runtime states (LIVE/OFFLINE/RECONNECTING)
- `camera_discovery.py` — LAN camera discovery (MAC→IP via ARP/scan)
- `logging_setup.py` — Structured logging to `logs/`

---

## 3. AI / YOLO

### Dataset — `dataset/`
- **Classes (nc=4):** EMPTY, OCCUPIED, PERSON, UNCERTAIN
- **Splits:** train/images, valid/images, test/images + corresponding labels
- **Config:** `dataset/data.yaml`

### Trained Model
- Path: `runs/detect/runs/cctv/yolov8s_v13_baseline/weights/best.pt`
- Base: YOLOv8s
- Inference runs on CPU (GPU if CUDA available)
- Predict runs: `runs/detect/predict*`, `runs/detect/predict_colored*`

### Standalone Script — `predict_colored.py`
- Runs YOLO inference on video/image with colored bounding boxes
- Same class colors as the backend detector
- Independent of the web server

---

## 4. Frontend — `frontend/`

### Tech Stack
- **Framework:** React 19 (Vite 7)
- **Language:** JavaScript (JSX)
- **State:** useState/useEffect only (no Redux/Zustand yet)
- **Styling:** `styles.css` (plain CSS)

### Source Files
| File | Purpose |
|------|---------|
| `src/main.jsx` | React root entry |
| `src/App.jsx` | Main app component, polls `/api/cameras` and `/api/health` every 3s |
| `src/CameraTile.jsx` | Per-camera tile with WebRTC WHEP playback + AI overlay |
| `src/api.js` | Fetch wrappers for all backend API calls |
| `src/whep.js` | WHEP (WebRTC) protocol client for browser playback |
| `src/styles.css` | Global styles |

### Existing Page Directories (empty placeholders)
- `src/pages/admin/`
- `src/pages/analytics/`
- `src/pages/auth/`
- `src/pages/cameras/`
- `src/pages/dashboard/`
- `src/pages/employees/`
- `src/components/`
- `src/hooks/`
- `src/lib/`

### Existing UI Features
- Camera grid dashboard
- Live WebRTC (WHEP) video per camera
- AI detection overlay (bounding boxes drawn on canvas over video)
- Camera status (LIVE / OFFLINE)
- MediaMTX health indicator
- Poll every 3 seconds
- Manual reconnect button per camera
- AI detection toggle per camera

---

## 5. MediaMTX — `mediamtx/` and `tools/mediamtx/`

- Binary: `tools/mediamtx/mediamtx.exe` (v1.21.4 Windows AMD64)
- Config: `mediamtx/mediamtx.yml` and `tools/mediamtx/mediamtx.yml`
- TLS: `mediamtx/auto.crt` / `auto.key`
- Purpose: RTSP relay → WebRTC/WHEP for browser playback

---

## 6. Startup / Ops

| File | Purpose |
|------|---------|
| `START-CCTV.cmd` | Start MediaMTX + Uvicorn (Windows batch) |
| `STOP-CCTV.cmd` | Stop all processes |
| `scripts/start.ps1` | PowerShell start script |
| `scripts/stop.ps1` | PowerShell stop script |
| `scripts/diagnose.py` | System diagnostic tool |
| `logs/pids.txt` | Runtime PIDs |

---

## 7. What Does NOT Exist Yet (SaaS gaps)

- Authentication / JWT
- Multi-tenancy / Organizations
- PostgreSQL / SQLAlchemy / Alembic migrations
- User management, RBAC, roles
- Employee / Department / Team models
- Subscription plans
- Notifications (email/in-app)
- Analytics / reporting
- Camera discovery wizard UI
- Workstation / seat assignment
- Occupancy event workflow with timer
- Super Admin dashboard
- Billing integration

---

## 8. How to Test Existing Features

```bash
# 1. Start services
START-CCTV.cmd

# 2. Health check
curl http://localhost:8000/api/health

# 3. Camera list
curl http://localhost:8000/api/cameras

# 4. Stream URL for cam1
curl http://localhost:8000/api/cameras/cam1/stream

# 5. Enable AI detection
curl -X POST http://localhost:8000/api/cameras/cam1/detection?enabled=true

# 6. Get detections
curl http://localhost:8000/api/cameras/cam1/detections

# 7. Standalone YOLO predict
python predict_colored.py
```

---

## 9. Files That Must Never Be Touched Without Explicit Approval

- `backend/config/cameras.yaml` — live camera registry
- `backend/.env` — credentials
- `auto.crt` / `auto.key` — TLS certs
- `yolov8s.pt` — base model weights
- `runs/detect/runs/cctv/yolov8s_v13_baseline/weights/best.pt` — trained model
- `dataset/` — training data
- `tools/mediamtx/mediamtx.exe` — binary
- `START-CCTV.cmd` / `STOP-CCTV.cmd` — startup scripts
