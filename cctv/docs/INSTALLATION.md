# TexaVision AI - installation and configuration guide

Target: Windows 10/11 single machine (the current deployment). For containers/Linux see [DEPLOYMENT.md](DEPLOYMENT.md).

## 1. Prerequisites
Python 3.11, Node 20+ (build only), PostgreSQL 16 (service on :5432), FFmpeg (on PATH or `FFMPEG_PATH`), MediaMTX (`tools\mediamtx\mediamtx.exe`), the YOLO weights `yolov8s.pt` in the repo root.

## 2. Database
Follow [POSTGRES_SETUP_WINDOWS.md](POSTGRES_SETUP_WINDOWS.md) (creates role `texavision`, databases `texavision` and `texavision_test`). Then apply the schema:
```powershell
cd backend
..\.venv\Scripts\python.exe -m alembic upgrade head      # head = 0006 (additive migrations only)
```

## 3. Backend
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
copy backend\.env.example backend\.env                    # then edit - never commit .env
```
Required in `backend\.env` (see `.env.example`): `DATABASE_URL`, `DATABASE_URL_SYNC`, `SECRET_KEY` (32+ random chars), `CREDENTIAL_ENCRYPTION_KEY` (Fernet key), camera credentials `CAM1_*`/`CAM2_*`, `MEDIAMTX_*`.
Optional e-mail: `SMTP_HOST/PORT/USER/PASSWORD/FROM/SECURITY` **or** the legacy `SENDER_EMAIL` + `SENDER_PASSWORD` (a gmail.com sender defaults to `smtp.gmail.com:587` STARTTLS; use an app password). No e-mail settings = in-app notifications only.
Validate the configuration (prints findings, never values): `cd backend; ..\.venv\Scripts\python.exe -m app.core.envcheck`. With `ENVIRONMENT=production` startup aborts on errors.

## 4. Frontend
```powershell
cd frontend; npm ci; npm run build        # writes frontend\dist, served by the backend
```

## 5. Run / stop
`START-CCTV.cmd` (or `scripts\start.ps1`) starts MediaMTX + backend on http://localhost:8000. `STOP-CCTV.cmd` stops them. Health: `/api/v1/health/live`, `/api/v1/health/ready`.

## 6. First use
1. Open the site -> *Sign in* -> *Create an organization* (first user becomes Company Admin).
2. Super Admin accounts are not self-service: create the platform user directly in the database (role `SUPER_ADMIN`, no organization) using the same Argon2 hashing as `app.core.security.hash_password`.
3. Organization -> create branches/departments/teams; People -> employees/users; Cameras -> add cameras; draw seats; Alert rules -> configure alerts; Notifications -> Preferences (e-mail is opt-in per user).

## 7. Tests
`cd backend; ..\.venv\Scripts\python.exe -m pytest -q` (SQLite). To include the live-PostgreSQL tests set `TEST_DATABASE_URL_SYNC/ASYNC` to a database whose name ends in `_test`.
