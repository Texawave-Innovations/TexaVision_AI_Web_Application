# Phase 4 Plan — Universal Camera Integration & Live Monitoring

Branch: `feature/saas-phase4` (from `develop`). Nothing is committed or pushed without approval.

## What is reused (not rewritten)
| Existing component | How Phase 4 uses it |
|---|---|
| `adapters/kp2p.py`, `kp2p_protocol.py`, `rtsp.py`, `camera_manager.py`, `cameras.yaml` | Untouched. cam1/cam2 keep running through them exactly as before. |
| `services/mediamtx.py` (`set_source`, `path_ready`) | Every SaaS camera is published as a MediaMTX path; the browser keeps using WebRTC/WHEP. |
| `services/ffmpeg_publisher.py` | Unchanged (KP2P). SaaS cameras need no publisher: MediaMTX pulls RTSP/RTSPS itself. |
| `services/detector.py` (`DETECTOR.submit/latest/set_enabled`) | Unchanged. A new frame grabber reads the MediaMTX path and calls `DETECTOR.submit(str(camera_uuid), jpeg)`. |
| `camera_discovery.tcp_probe` | Reused for reachability checks. |
| `models/cameras.py` `CameraRegistry` / `CameraCredential`, `core/tenant.py`, `core/deps.py` (RBAC, org scoping), `core/audit.py` | Extended additively; every new endpoint is tenant-scoped and audited. |
| `frontend/src/CameraTile.jsx`, `whep.js` | Reused for live view of SaaS cameras. |

## Blockers / honest constraints
1. **Credential model is wrong for cameras.** `CameraCredential.password_hash` is a one-way hash, but a camera password must be *sent* to the camera. Fix: reversible encryption (Fernet, from the free `cryptography` package) in a new column `password_encrypted`; the old column stays, unused and never written. Needs an encryption key in env (`CREDENTIAL_ENCRYPTION_KEY`). I will not write to your real `.env`; until you set it the key is derived from `SECRET_KEY` and the docs say so.
2. **No hardware beyond the 2 KP2P TP-Link cameras.** No ONVIF/RTSP brand hardware is available. Per your rule, a brand is only "supported" after a test on real hardware or a documented simulator. I will build simulators (RTSP source via ffmpeg → MediaMTX; an ONVIF SOAP simulator) and label results "simulator-verified", never "brand X supported". Brand URL templates ship as **untested templates**.
3. **P2P SDKs** (vendor cloud P2P) are proprietary/licensed; only the already-working KP2P adapter exists. Other P2P SDKs are an extension point only, not implemented (would need a vendor licence).
4. **WHEP is unauthenticated on MediaMTX** (existing behaviour). SaaS paths use unguessable names (`t-<uuid>`); real per-viewer stream auth is Phase 9.
5. **LAN scanning**: WS-Discovery is multicast and only works on the server's own LAN segment.

## Increments (each verified, existing cameras re-checked after each)
| # | Increment | Verification |
|---|---|---|
| 4.1 | Credential vault (Fernet) + migration 0003 (additive columns) | unit tests, real PG upgrade on `texavision_test`, drift check |
| 4.2 | Adapter architecture: `StreamSource` resolvers (RTSP/RTSPS, ONVIF, HTTP/manufacturer templates, NVR/DVR channels) + brand profile registry | unit tests; simulator |
| 4.3 | Connection test, WS-Discovery, ONVIF client (SOAP + WS-UsernameToken digest) | simulator tests |
| 4.4 | SaaS camera runtime: supervised MediaMTX publishing, health monitor, frame grabber → DETECTOR | simulator end-to-end on the live MediaMTX |
| 4.5 | `/api/v1/cameras` CRUD, test, discover, health, stream, detection (tenant-scoped, RBAC, audited) | API tests (SQLite + real PG) |
| 4.6 | Frontend: login + camera management/live page wired to the APIs, existing dashboard untouched | `vite build`, real browser-level API check |

Existing-system regression check after every increment: website 200, `/api/cameras` cam1/cam2 LIVE, `/api/v1/health/db` ok, full pytest.
