# TexaVision SaaS — Implementation Status

**Platform:** TexaVision AI CCTV SaaS  
**Started:** 2026-12-03  
**Branch:** develop  
**Rule:** Zero existing files deleted or overwritten.

---

## Phase Summary

| Phase | Status | Description |
|-------|--------|-------------|
| Phase 1 | ✅ Complete | Project audit & baseline inventory |
| Phase 2 | ✅ Complete (verified on real PostgreSQL 16) | Database foundation & multi-tenant backend |
| Phase 2.5 | ✅ Verified on real PostgreSQL 16 | Migration 0001 bug fixed; upgrade/downgrade/upgrade, drift, tenant isolation, health endpoint all pass |
| Phase 3 | ✅ Complete (SQLite + real PostgreSQL tests, real-Chrome E2E) | Authentication, RBAC & organization management |
| Phase 4 | ✅ Implemented; verified with SIMULATED devices (no brand-hardware claims) | Universal camera integration & live monitoring (see Phase 4 section) |
| Phase 5 | ✅ Backend implemented; verified with a SIMULATED camera + real PostgreSQL (frontend done; cam1 verified on the physical camera through the legacy bridge, cam2 linked and LIVE but occupancy not exercised - see Final verification pass) | YOLO integration & occupancy workflow (see Phase 5 section) |
| Phase 6 | ✅ Complete; real SMTP accepted by Gmail (inbox receipt not confirmed by me) | Notifications, alerts & analytics |
| Phase 7 | ✅ Complete; real-Chrome E2E against the real backend (14/14 final pass + 24/24 earlier) | Complete frontend & UI integration |
| Phase 8 | ✅ Complete except payment collection (**no gateway - external dependency**) | Subscription management & Super Admin |
| Phase 9 | 🟡 Complete except Docker: Dockerfile/compose were **never executed** (no Docker on this machine); the same stack was verified without containers | Security, deployment & end-to-end testing |

---

## Phase 1 — Project Audit & Baseline ✅

**Completed:** 2026-12-03

### Files Created
- `docs/EXISTING_PROJECT_INVENTORY.md` — Full baseline inventory
- `docs/SAAS_IMPLEMENTATION_STATUS.md` — This file

### Existing Files Modified
_None._

### Existing Functionality Verified (by code inspection)
- FastAPI backend starts with lifespan (MediaMTX + CameraManager + Detector)
- KP2P and RTSP camera adapters exist
- YOLO detector (4 classes: EMPTY/OCCUPIED/PERSON/UNCERTAIN) loads trained model
- WebRTC WHEP streaming via MediaMTX
- React SPA with camera grid, AI overlay, 3s poll
- 7 REST API endpoints working
- Startup scripts: START-CCTV.cmd, STOP-CCTV.cmd, scripts/start.ps1

### Findings
- Frontend page directories (admin, analytics, auth, cameras, dashboard, employees) exist but are empty — ready for SaaS UI
- `backend/app/api/v1/endpoints/` exists but is empty — ready for SaaS API v1
- `backend/app/models/`, `backend/app/schemas/`, `backend/app/core/` exist but are empty — ready for SQLAlchemy models
- `backend/alembic/versions/` exists but has no migrations yet
- No authentication, no DB, no multi-tenancy yet

### Next Steps → Phase 2

---

## Phase 2 — Database Foundation ✅

**Completed:** 2026-12-03

### Files created (all new)
- `backend/app/core/`: `settings.py` (env-only config), `database.py` (async engine/session, `check_db_connection`), `security.py` (Argon2 + PyJWT), `exceptions.py`, `deps.py` (current user, role check), `tenant.py` (tenant scoping helpers)
- `backend/app/models/`: `base.py`, `auth.py` (User, Role, AuditLog), `organization.py` (Organization, Branch, Department, Team, Employee), `platform.py` (SubscriptionPlan, Subscription, Payment), `cameras.py` (CameraRegistry, CameraCredential), `occupancy.py` (Workstation, Seat, OccupancyRecord, OccupancyEvent), `notifications.py`
- `backend/app/schemas/`: `common.py`, `organizations.py`, `auth.py`
- `backend/app/api/v1/`: `router.py`, `endpoints/health.py` → `GET /api/v1/health/db`
- `backend/alembic.ini`, `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/0001_initial_saas_schema.py`
- `backend/tests/` (13 tests), `backend/pytest.ini`, `backend/.env.saas.example`

### Existing files modified
- `backend/app/main.py`: +6 lines, includes the `/api/v1` router inside try/except so the original CCTV app still starts if SaaS deps fail.
- `backend/requirements.txt`: appended SaaS dependencies only (existing lines untouched).

### Schema (19 tables)
Platform-level: `subscription_plans`, `subscriptions`, `payments`, `organizations`. Org-level (all carry `organization_id`, indexed, FK cascade): `users`, `audit_logs`, `branches`, `departments`, `teams`, `employees` (unique per org+code), `camera_registry`, `camera_credentials`, `workstations`, `seats`, `occupancy_records`, `occupancy_events`, `notification_templates`, `notifications`.
Camera credentials: no plaintext password column (`password_hash` / `env_prefix` only); real camera secrets stay in `.env`.

### Tenant isolation
`core/tenant.py`: `effective_org_id` (non-super-admin users can only act on their own org; cross-org -> 403), `scoped()` / `get_scoped()` (other tenants' rows are invisible -> 404). Enforced at the application layer; PostgreSQL row-level security is a possible Phase 9 hardening.

### Migration status
`0001` upgrade -> downgrade -> upgrade verified on SQLite; `alembic check` reports no model drift; PostgreSQL SQL generated offline (CREATE TYPE/TABLE OK). Downgrade also drops the Postgres enum types it created. No database was reset or dropped.

### Tests (all pass: 13/13)
Model chain and defaults, unique constraints, tenant isolation, effective-org rules, no plaintext camera password column, Argon2 hashing, JWT access/refresh, DB-health endpoint (503 without leaking driver text), migration round-trip + drift check, existing `/api/*` routes still registered.

### Existing functionality verified
Existing API routes still registered; trained model file present; `cameras.yaml` loads cam1/cam2; no existing file removed or overwritten. NOT verified live: running the full server against real cameras/MediaMTX (to avoid disturbing running streams) - please run START-CCTV.cmd and check the site once.

### Remaining blockers
- No PostgreSQL or Docker on this machine: migrations have not run against a real Postgres, and `/api/v1/health/db` was only tested with mocks. Need a Postgres instance (install locally or Docker Engine) and `DATABASE_URL` in `backend/.env`.
- Default `SECRET_KEY` is a placeholder; set a real one in `.env` (enforced in production).
- Valkey/Celery/docker-compose/Nginx not started yet (not needed for the schema; planned for later phases).

### Next -> Phase 3
Auth endpoints (register company, login, refresh), RBAC permission model, organization/user/employee CRUD, audit logging.

---

## Phase 2.5 — PostgreSQL validation checkpoint ✅

### ACTUALLY VERIFIED on this machine (real runs, 2026-12-03)
- PostgreSQL 16 service `postgresql-x64-16` is installed, running, and `pg_isready` reports "accepting connections" on localhost:5432.
- `/api/v1/health/db` against the real, unconfigured server returned **503** (`{"status":"error","database":"unavailable"}`): the app correctly degrades and no driver/DSN text reaches the client. (The server log showed `password authentication failed`, i.e. the placeholder role does not exist yet.)
- **Existing system via the real `scripts/start.ps1` (what START-CCTV.cmd runs), run twice** (once before Phase 3 code, once after restart with all new code):
  - Website `http://localhost:8000` -> HTTP 200.
  - `/api/health`: `status ok`, MediaMTX up, **cam1 LIVE and cam2 LIVE** (live 2/2); WHEP URL issued for cam1.
  - YOLO: model `best.pt` loaded, "running on GPU"; `/api/cameras/{cam1,cam2}/detections` returned fresh EMPTY/OCCUPIED/PERSON boxes.
  - Observation: on the first start cam1 logged one transient `ProcessLookupError` then self-recovered; cam2 needed ~2 retries (LAN sweep) before LIVE. Existing adapter behaviour, not touched by this work.

### Migration 0001 failure on real PostgreSQL - root cause and fix (2026-12-03)
First real `alembic upgrade head` on `texavision` failed: `cannot drop type cameraprotocol because other objects depend on it`.
- **Root cause (my bug):** `0001.upgrade()` ended with a stray `_drop_enums()` call. It was meant for `downgrade()` only. SQLite has no enum types, so every SQLite test hid it. On PostgreSQL, `CREATE TABLE camera_registry` had already created `cameraprotocol`, and the stray call then tried to drop it while the column still depended on it.
- **State after the failure (inspected before any change):** PostgreSQL transactional DDL rolled everything back. `texavision` had 0 tables, 0 enum types and no `alembic_version` table. Nothing needed manual cleanup, and nothing was dropped or reset.
- **Fix (`backend/alembic/versions/0001_initial_saas_schema.py` only):**
  1. Removed the stray `_drop_enums()` from `upgrade()`.
  2. The 9 enum types are now created exactly once, explicitly, via `_create_enums()` (PostgreSQL only, `checkfirst=True`) at the start of `upgrade()`. `notificationchannel` and `seatstatus` are each used by two tables, so implicit per-table creation was also a duplicate-type risk.
  3. Columns use `sa.Enum(..., create_type=False)`, so `CREATE TABLE` never creates or drops a type.
  4. `downgrade()` drops the types as its last step, after every table is dropped. Plain `DROP TYPE`, **no CASCADE**.
  5. SQLite is unaffected: the helpers are no-ops there, and the SQLite suite still passes.
- **Offline SQL check (no DB):** upgrade emits 9 `CREATE TYPE`, 0 `DROP TYPE`, 19 `CREATE TABLE`. Downgrade emits 9 `DROP TYPE`, 0 `CASCADE`, all after the last `DROP TABLE`.

### Second real-PostgreSQL finding - ORM org delete (fixed, ORM only)
The live tenant-isolation test failed on `session.delete(organization)`: the ORM tried to set children's `organization_id` to NULL (`NotNullViolation`) before the database's `ON DELETE CASCADE` could act. SQLite never showed this. Fix: `passive_deletes=True` on the five `Organization` child relationships in `app/models/organization.py`, so the DB cascade does the work. No schema change and no migration (`alembic check` reports no drift).

### REAL PostgreSQL 16 results (this machine, 2026-12-03) - kept separate from SQLite results
| Check | Result |
|---|---|
| `alembic upgrade head` on `texavision` | OK, 0001 -> 0002. `alembic current` = `0002 (head)`. 21 tables plus `alembic_version`, 9 enum types. |
| `alembic check` (drift) on `texavision` | "No new upgrade operations detected" |
| upgrade -> downgrade -> upgrade -> check on `texavision_test` | PASS (`test_alembic_upgrade_downgrade_upgrade_check`) |
| Server is PostgreSQL | PASS |
| Tenant isolation, 2 orgs, separate real connections, cascade delete of one tenant only | PASS (after the `passive_deletes` fix) |
| PG enforces enum values and foreign keys | PASS |
| `/api/v1/health/db` against the real DB | PASS in `test_health_endpoint_against_real_database`. The running server also returned HTTP 200 `{"status":"ok","database":"connected"}`. |
| `tests/test_postgres_live.py` | **5 passed** |
| Full suite (no live env vars) | 27 passed, 5 skipped (the 5 live tests) |
- The migration round trip ran only on `texavision_test`. On `texavision` I ran only `upgrade head` (additive) and `check`, with no downgrade and no deletes.
- Existing system re-checked after the fix without restarting it: website HTTP 200, cam1 LIVE. The stack was not touched.
- Not yet covered: the first 0001 run had already failed before this fix, so a clean-DB run of the fixed file is what the results above reflect. PostgreSQL RLS is still deferred to Phase 9.

---

## Phase 3 — Authentication, RBAC, organizations, employees, audit ✅ (SQLite-tested)

### Files created
- `core/`: `permissions.py` (catalog + default role permissions + per-org overrides), `audit.py`, `ratelimit.py`
- `models/auth.py` additions: `RefreshToken`, `RolePermission`; migration `alembic/versions/0002_auth_refresh_tokens_and_role_permissions.py` (21 tables total)
- `api/v1/endpoints/`: `auth.py`, `users.py`, `roles.py`, `organizations.py` (+ branches/departments/teams, platform admin), `employees.py`, `audit.py`; `api/v1/router.py` updated
- `schemas/`: extended `auth.py`, `common.py` (Page), `organizations.py`
- Tests: `tests/test_phase3_api.py` (14 tests), `tests/test_postgres_live.py`
- Docs: `POSTGRES_SETUP_WINDOWS.md`, `postgres/setup.sql`

### Existing files modified
None in Phase 3 beyond files created in Phase 2 (`core/deps.py`, `core/security.py`, `schemas/*`, `models/__init__.py`, `router.py` were my own Phase 2 files). `main.py` unchanged since Phase 2.

### Features
- **Registration**: creates company + first Company Admin. **Login**: Argon2 verify with timing equalisation, 5-failure/15-min throttle (in-process), rehash on login, `last_login`, suspended-org block.
- **JWT**: 60-min access token; 7-day refresh token with server-side `jti` record, rotation on use, reuse detection (revokes all sessions of that user), logout revocation.
- **RBAC**: 10 org permissions + `platform.manage`; defaults per role; Company Admin / Super Admin locked; Company Admin can override permissions of other roles per organization (`PUT /roles/{role}/permissions`); delegated role managers cannot grant permissions they lack.
- **Users**: create/list/update/deactivate; subscription `max_users` enforced; cannot create Super Admin, cannot self-demote/deactivate, org must keep >=1 active Company Admin.
- **Organizations**: view/edit own org; Super Admin platform list/update (suspend, limits); suspended orgs lose access immediately (also existing tokens).
- **Structure + employees**: branches/departments/teams (soft-disable), employees with filters/pagination/search, unique code per org, cross-tenant reference rejection (422), soft delete.
- **Audit log**: register, login ok/failed, refresh-reuse, logout, user/role/org/structure/employee changes; viewable per org (`audit.read`); no passwords/tokens recorded.

### Test results (kept separate)
| Suite | Backend | Result |
|---|---|---|
| Models, security, migration round-trip, API, Phase 3 (14 API tests) | **SQLite / mocks (not PostgreSQL proof)** | 27 passed |
| `test_postgres_live.py` | **Real PostgreSQL** | 5 skipped (no credentials) - 0 real-PG results yet |
| Existing site, cameras, streams, YOLO | **Real running system** | Verified (see Phase 2.5) |

A real bug found and fixed by tests: after UPDATE, `updated_at` was expired and crashed response serialization (`save()` helper now flushes+refreshes).

### Known limitations / security notes
- Login throttle is per-process (move to Valkey with multiple workers). Registration reveals whether an email exists (409) - acceptable for now, revisit in Phase 9.
- Email verification, password reset, 2FA not implemented. Trial subscription is not auto-created yet (Phase 8); default limits are 5 cameras / 10 users.
- Tenant isolation is enforced in application code (`core/tenant.py`); PostgreSQL row-level security is a Phase 9 option.
- `/api/v1/auth/*` needs the database: with no `DATABASE_URL` configured they error (existing `/api/*` CCTV routes are unaffected).
- Frontend not yet built for these APIs (Phase 7).

---

## Phase 4 — Universal camera integration & live monitoring ✅ (simulator-verified)

Plan, reuse map and blockers: `docs/PHASE4_PLAN.md`. Branch: `feature/saas-phase4`. **Nothing committed or pushed.**

### What was built (all additive; KP2P/RTSP adapters, `camera_manager.py`, `cameras.yaml`, `detector.py` untouched)
- **Credential vault** (`core/vault.py`): the old `password_hash` column could never work for cameras (a camera password must be *sent* to the camera). Passwords are now Fernet-encrypted (free `cryptography` library) in the new column `password_encrypted`. Key rotation is supported (`CREDENTIAL_ENCRYPTION_KEY`, comma-separated), with an HKDF-from-`SECRET_KEY` fallback. Plaintext is never stored, logged, audited or returned by any API (verified in API tests, on real PostgreSQL, and in the browser DOM).
- **Migrations 0003 + 0004** (additive only): device_type, channel, rtsp_tls, stream_url_path, onvif_profile_token, last_checked_at, last_seen_at, last_error, consecutive_failures, host (IP or DNS name), password_encrypted. No enum changes.
- **Adapter architecture** (`app/camera_integration/`): `profiles.py` (brand path templates incl. NVR/DVR channel addressing), `source.py` (target builder, RTSP/RTSPS URLs, credential redaction, **SSRF guard**), `probe.py` (RTSP/RTSPS DESCRIBE with Basic + Digest auth, codec detection, TLS certificate fingerprint), `onvif.py` (SOAP client with WS-Security digest and clock-skew compensation, plus WS-Discovery), `service.py` (resolve + probe, shared by "test" and "live"), `runtime.py` (per-camera supervised tasks, MediaMTX publishing, health monitoring, backoff, frame grabber feeding the existing `DETECTOR`).
- **API** `/api/v1/cameras`: list/create/get/patch/delete, `/test` (unsaved camera), `/{id}/test`, `/discover`, `/{id}/health`, `/{id}/stream`, `/{id}/reconnect`, `/{id}/detections`, `/{id}/detection`, `/brands`. New permissions `cameras.read` (Viewer, Team Lead, Manager, Admin) and `cameras.manage` (Manager, Admin). Tenant-scoped, audited, plan camera limit enforced.
- **Frontend** (additive; `App.jsx`, `CameraTile.jsx`, `api.js`, `styles.css` untouched; `main.jsx` now mounts `Shell.jsx`): tab "Local dashboard" (the original, default) and tab "Platform cameras" (login/register, add camera/NVR channel, test connection, ONVIF discovery, live WebRTC tiles with AI overlay, reconnect, delete). Built with `--emptyOutDir false`; the previous build is preserved in `frontend/dist.bak-before-phase4/` and the old hashed bundles remain in `dist/assets/`. This UI is plain JSX like the existing app; the React+TypeScript+Tailwind/shadcn rebuild is Phase 7.

### Security decisions
- **SSRF guard**: tenants supply hosts the server connects to. Loopback, link-local (including cloud metadata 169.254.169.254), multicast, unspecified and reserved addresses are rejected; the host is resolved once and the IP is pinned for the connection. ONVIF-advertised hosts/XAddrs are ignored (the configured host is always used). `CAMERA_ALLOW_LOOPBACK=1` exists for simulators only and is OFF on the running server.
- Untrusted XML is parsed with `defusedxml` (entity-bomb test included). Stream URLs with embedded credentials are only ever handed to MediaMTX, never logged or stored.
- Known limits: MediaMTX WHEP is unauthenticated (existing behaviour); SaaS stream paths are unguessable `t-<uuid>` until per-viewer stream auth in Phase 9. The probe lets a manager connect to arbitrary ports on allowed hosts (a port-probe primitive); rate limiting is a Phase 9 item.

### Real bugs found by real testing (and fixed)
1. The ONVIF `GetSystemDateAndTime` parser looked for `Hour/Year` as direct children of `UTCDateTime`; the schema nests them under `Time`/`Date`. It failed silently to skew=0, which would break WS-Security on any camera with a drifting clock. Found by the clock-skew simulator test.
2. ORM `session.delete(camera)` tried to NULL `camera_credentials.camera_id` (NOT NULL) before the database cascade could act, the same class of bug as the earlier org-delete one. Fixed with `cascade="all, delete-orphan", passive_deletes=True`; proven on SQLite and on real PostgreSQL.
3. Frontend: the session was not restored after a page reload because the 401-refresh guard excluded `/auth/me`. Found by the real-browser test.

### Verification evidence (2026-12-03): what each result does and does NOT prove
| Test | Environment | Result |
|---|---|---|
| Unit/API suite | pytest, SQLite + in-process simulators | 70 passed in total (including the 6 live PostgreSQL tests) |
| Digest auth against the RFC 2617 published vector | pure function | PASS |
| RTSP/RTSPS probe: Basic + Digest, 404, closed port, non-RTSP, cert fingerprint | in-process RTSP/RTSPS simulator | PASS |
| Probe against an independent real RTSP server (MediaMTX with auth) | real server, simulated camera | good credentials OK + H264 detected; wrong/missing credentials rejected |
| ONVIF flow incl. 1-hour clock skew, wrong password, XML entity bomb, host pinning | httpx mock "ONVIF camera" | PASS |
| Migrations 0001-0004 up/down/up/check; camera storage; credential encrypted at rest; ORM delete cascade; tenant scoping | **real PostgreSQL 16** (`texavision_test`) | 6/6 live tests PASS; `texavision` upgraded to 0004, no drift |
| Live server E2E part 1 (19 checks) + part 2 (15 checks) | running app + real MediaMTX + **simulated IP camera** (second MediaMTX on :8654 with authentication, fed by ffmpeg looping `test video.mp4`, addressed by LAN IP so the SSRF guard ran in its real configuration) | 34/34 PASS: create -> LIVE, H264 track in MediaMTX, ffprobe decodes the stream, the existing YOLO detector returns EMPTY/OCCUPIED/PERSON for it, stream loss -> OFFLINE, auto-recovery, wrong stored password -> AUTH_FAILED (no secret in any payload), credential rotation, audit trail, delete removes the MediaMTX path, another tenant gets 404 on every endpoint |
| Real-browser E2E (Chrome via Playwright) | running app + simulator | 12/12 PASS: original dashboard intact (cam1 + cam2 LIVE), register, wrong-password test shown as AUTH_FAILED, good test shows H264, camera goes LIVE, **WebRTC video plays (848px wide, time advancing)**, AI counts shown, session survives reload, delete, sign-out. One benign HTTP 400 from MediaMTX WHEP was seen during stream teardown (not investigated further). |
| Existing system after every increment | real cam1/cam2 (TP-Link KP2P) | cam1 LIVE, cam2 LIVE, site 200, `/api/v1/health/db` ok, all 6 original `/api/cameras*` routes present |

### NOT verified / NOT claimed
- **No camera brand is claimed as supported.** All brand profiles (Hikvision, Dahua/Amcrest, Tapo/VIGI, Reolink, Axis) are untested URL templates (`verified=false` everywhere, shown as "template" in the UI). Only simulators and the two existing TP-Link KP2P cameras have been used, and the KP2P cameras still run only through the original adapter.
- **ONVIF** is verified against a mock SOAP server I wrote from the spec, **not** against a real ONVIF device. **WS-Discovery**: response parsing is unit-tested; a real multicast probe on this LAN found 0 devices (the two TP-Link cameras do not answer), so its network path is unverified on hardware.
- **RTSPS into MediaMTX** (certificate-fingerprint pinning via `sourceFingerprint`) is verified only up to the probe; MediaMTX pulling an RTSPS source was not exercised.
- **NVR/DVR channel addressing** is covered by path-template unit tests only; no NVR/DVR exists here.
- **Manufacturer HTTP APIs and vendor P2P SDKs are NOT implemented** (the API rejects `kp2p`/`http`/`usb` for registered cameras; KP2P keeps running from `cameras.yaml`). P2P SDKs are proprietary/licensed and would need vendor terms.
- No load testing; no concurrency test beyond cam1 + cam2 + one simulated camera.

### Housekeeping / things you should know
- **Test data in your real `texavision` database** was created by my live E2E runs through the real API: 5 organizations (`E2E ffc83f55`, `Other ffc83f55`, and three `Browser Co ...`), 1 user each, plus audit rows. All test cameras and credentials were deleted through the API (the camera and credential tables are empty). I did NOT delete the organizations (that would be a destructive DB action); tell me if you want them removed.
- `backend/.env` is **tracked by git** and shows as modified. Do not commit it (it contains secrets); consider `git rm --cached backend/.env` and adding it to `.gitignore` when you approve commits.
- Python dependencies added to `requirements.txt`: `cryptography`, `defusedxml` (both free/OSS). Playwright was used only from a scratch folder and is not part of the project.
- Please set a dedicated `CREDENTIAL_ENCRYPTION_KEY` in `backend/.env` (see `backend/.env.saas.example`); until then the key is derived from `SECRET_KEY`.

---

## Phase 5 — YOLO seat-occupancy workflow ✅ backend + frontend (simulator-verified; see the frontend subsection below)

Branch: `feature/saas-phase4` (Phase 5 work is also uncommitted). **Nothing committed or pushed.** Per the instruction "do not implement the frontend until the backend workflow is tested and verified", **no Phase 5 UI exists yet**; everything below is backend + API.

### What was built
- **Pure logic** (`app/occupancy/matcher.py`, `statemachine.py`): one deterministic state machine per seat with an injected clock. Seats never share state.
  - Matcher: a seat is a normalized ROI on the camera frame. A box belongs to a seat if its centre is inside the ROI or IoU >= 0.3. **OCCUPIED/PERSON evidence wins over EMPTY** (fail-safe against false vacancy alerts). `UNCERTAIN`, low-confidence, unknown classes and malformed boxes are **UNKNOWN, never EMPTY**.
  - State machine: `EMPTY` only starts a *candidate*. Vacancy is confirmed after `confirm_seconds` (default **5.0**) of uninterrupted EMPTY evidence with >= 3 observations and no gap > 2 s. OCCUPIED cancels the candidate immediately. UNKNOWN never confirms; after the grace period the candidate is discarded. Camera loss / stale data discards candidates and makes the seat UNKNOWN. An open vacancy is closed at the **last valid observation** after `lost_close_seconds` (default 30) of blindness (`end_reason=observation_lost`); a return needs `return_debounce_seconds` (2 s) of OCCUPIED (`end_reason=returned`). Return-and-vacate within `merge_window_seconds` (10 s) re-opens the previous event (no duplicate event, no second notification).
- **Engine** (`engine.py`): consumes the EXISTING detector through a new additive `DETECTOR.add_listener()` hook (the only change to `services/detector.py`; inference code untouched). Results are coalesced per camera, processed on the asyncio loop, and only *transitions* are written (ordered single-writer queue, retries, reconcile pass after DB outages). Snapshot of the confirmation frame with the seat ROI outlined is saved under `backend/data/snapshots/<org>/<event>.jpg` (path stored in PostgreSQL). Restart recovery resumes an open vacancy instead of duplicating it. Wired into the app lifespan after the SaaS camera runtime; failures are contained (the original dashboard and Phase 4 are unaffected).
- **Notifications** (`notifier.py`): in-app `Notification` rows, one per recipient per event (idempotent), to active users whose role is in the organization's `notify_roles` (default `company_admin,manager`). E-mail/advanced routing = Phase 6 (hook point is in place).
- **Migration 0005** (additive only; no enum changes, no drops): `workstations.team_id`; `seats` ROI columns + `status_since`/`last_observed_at` + ROI CHECK; `occupancy_events` `confirmed_at`, `camera_id`, `end_reason` (CHECK), `confidence_avg`, `reopen_count`, `notified_at`; **partial unique index "one open vacancy per seat"**; query indexes; new `occupancy_policies` table (per-organization thresholds, CHECK-validated). ORM cascade fixed with `passive_deletes` for workstation→seats→history (same PG-only bug class as Phase 2.5/4).
- **API** (`/api/v1`): `workstations` and `seats` CRUD (ROI validated 0-1, ordered, min size), `occupancy/live`, `occupancy/events` (filters, pagination), `occupancy/events/{id}`, `occupancy/events/{id}/snapshot` (path-traversal guarded), `occupancy/policy` GET/PUT. New permissions `occupancy.read` (Viewer, Team Lead, Manager, Admin) and `occupancy.manage` (Manager, Admin). Tenant-scoped (cross-tenant = 404), audited. Creating a seat with a region switches AI detection on for its camera.

### Evidence (2026-12-03). What each result does and does NOT prove
| Test | Environment | Result |
|---|---|---|
| Matcher + state machine (4.9 s vs 5.0 s, cancel, UNCERTAIN, grace/gap, camera loss, silence, debounce, merge, outage close, restart resume, independence) | pytest, pure logic | 22/22 PASS |
| Engine (lifecycle, timer, snapshot, notification recipients, few writes, disconnect/reconnect, detection off, long outage, restart, duplicate guard, tenant isolation incl. hostile cross-tenant mapping, independent seats, org policy, seat removal, DB outage + reconcile) | pytest, SQLite + fake detector/clock | 13/13 PASS |
| API (RBAC, ROI validation, tenancy 404s, filters/pagination, snapshot serving + traversal guard, policy validation) | pytest, SQLite + stubs | 9/9 PASS |
| Migration 0005 up/down/up/check; one-open-event-per-seat index; ROI/policy/end_reason CHECKs; ORM cascade of seat history; engine lifecycle with real timestamptz; two engines racing to open one vacancy (exactly one event, one notification) | **real PostgreSQL 16** (`texavision_test`) | 2 new live tests PASS (8/8 live in total); `texavision` upgraded to **0005**, `alembic check`: no drift |
| Whole suite | pytest | **116 passed** (70 before Phase 5 + 46 new) |
| Live run: real YOLO + real pipeline + **simulated IP camera** (second MediaMTX + ffmpeg looping `test video.mp4`), 2 seats with ROIs, ~10 min | running app, real PostgreSQL | 7 vacancy events; every one with confirmed − started >= 5 s (measured 5.0 s); never more than 1 open event per seat; exactly 1 notification per event (7/7 distinct); 30 `occupancy_records` rows for the whole run (transitions only); annotated snapshot served by the API (image/jpeg, ROI outlined) |
| Live outage: feed stopped while a vacancy was open | same | camera reported not-OK within ~2 s; both seats became UNKNOWN (never EMPTY); event closed `observation_lost` at the last valid observation after the configured 10 s; on restore a **fresh 5 s verification** (5.1 s) preceded the next event |
| Live backend restart during an open vacancy (`lost_close` 60 s) | same | the same event id survived the restart, stayed blind while the camera was down, resumed when evidence returned; no duplicate event, no second notification. (With `lost_close` = 10 s the engine correctly closed it and opened a new one after a fresh verification, because start-up takes > 10 s.) |
| Live tenant isolation | same | second organization: 0 events, 0 seats, 404 on foreign event/snapshot/seat PATCH |
| Existing system | real cam1/cam2 (TP-Link KP2P) | cam1 LIVE, cam2 LIVE after every restart; legacy YOLO still returns boxes for both (detection switched back OFF afterwards); site 200; `/api/v1/health/db` ok; no tracebacks in `uvicorn.err.log` |

### Decisions taken / assumptions (please confirm or correct)
- **A1:** "5-second verification" = EMPTY must persist **uninterrupted for 5 s**; `started_at` = first EMPTY observation, `confirmed_at` = start + 5 s; `duration_seconds` = `ended_at − confirmed_at` (the timer starts only after confirmation, as specified). Configurable per organization (1–600 s).
- **D1:** the additive `add_listener` hook in `detector.py` was used (no inference change).
- **D3:** an open vacancy is closed at the last observed time after 30 s (configurable) of camera loss/blindness; blind periods < 30 s are included in the duration. A later vacancy needs a fresh 5 s verification.
- **D2 (not done):** cam1/cam2 are **not mapped to seats**. They run only through the legacy KP2P path and are not DB cameras (the SSRF guard blocks loopback registration). Real-camera validation of Phase 5 therefore has NOT been done. Option: register them as `kp2p` DB cameras keyed to the legacy detector id. Needs your approval.

### NOT verified / NOT claimed
- **YOLO accuracy on real seats is not evaluated.** The logic is verified; whether the model labels your seats correctly needs ground-truth footage. In the simulator, the model sometimes emits EMPTY and OCCUPIED/PERSON boxes for overlapping areas, and the scene is a looping clip, so the event pattern in the live run is not a measure of real behaviour. Thresholds (`min_conf_empty` 0.5, `min_conf_occupied` 0.35, IoU 0.3) are defaults, not tuned.
- **No real-hardware run** of Phase 5 (simulator + the legacy detector sanity check only).
- ~~No frontend~~ (built afterwards; see the frontend subsection below).
- **Notifications are in-app only**; no e-mail, no per-team routing (Phase 6).
- **Single process**: the engine assumes one uvicorn worker (no leader election; Phase 9 with Celery/Valkey). One GPU thread is shared by all cameras (~4 fps each).
- **No retention**: `occupancy_records`, events and snapshot files grow without a cleanup job; deleting a workstation/seat removes the database rows but **not** the snapshot files (orphans). A retention job is Phase 6/9.
- No load test (more than 1 simulated camera + 2 seats).

### Housekeeping
- The live runs created two more test organizations in the real `texavision` database (`P5 <tag>` and `P5 other <tag>`), 1 user each, plus audit rows. The test workstation, seats, events, records, notifications and camera were deleted through the API; the organizations were not (destructive; tell me if you want them removed). Total test organizations now: 7.
- My simulator processes were stopped. `backend/data/snapshots/` is a new (empty) runtime folder: add `backend/data/` to `.gitignore` when you approve commits.
- Running the pytest suite writes to `logs/backend.log` through the app's file logger (including expected "write failed" lines from the deliberate DB-outage test); these are not runtime errors.

---

### Phase 5 frontend ✅ (real-browser verified; `frontend/dist` NOT rebuilt)
Built as additive JSX inside the Platform tab (the original dashboard is still the default tab and its files are untouched; `LiveTile.jsx` got two optional slots and now uses the shared coordinate helper).
- **Seat regions on the existing video**: `SeatLayer.jsx` is a canvas layered over the SAME `<video>` of `LiveTile` (no second stream). Coordinates are normalized to the video frame and mapped by `lib/videoRect.js`, the same function the AI detection boxes now use, so both overlays share one coordinate system. Draw by dragging; click a region to select; move it; resize with corner handles (opposite corner stays fixed); rename; activate/deactivate; delete. Several seats per workstation; workstations are created per camera in the UI.
- **Live states** (`lib/seatState.js`, from `GET /occupancy/live`): OCCUPIED, EMPTY (confirmed only), EMPTY? (pending, with the `x / 5 s` verification timer and a progress bar on the region), UNKNOWN (with the reason: camera offline, AI detection off, detector unavailable, stale observations, or uncertain), NOT MONITORED. A seat is never shown as EMPTY unless the backend says the vacancy is confirmed AND the camera is delivering analysed frames.
- **Occupancy tab**: live seat board + vacancy events table (seat, vacancy started, confirmed = timer start, ended, duration (ongoing events tick live), end reason, snapshot viewer via authenticated fetch) with seat/camera/status/date filters and 20-per-page pagination.
- **Permissions**: `occupancy.read` shows regions, states and the Occupancy tab; `occupancy.manage` adds the edit controls; users without either see nothing (API enforces the same rules; tenant scoping is by the bearer token, the browser never sends an organization id).
- **Backend changes made for the UI (additive, reported)**: `GET /occupancy/live` gained `pending_for_seconds`, `confirm_seconds`, `stale_seconds`, `blind`, `seconds_since_valid_observation`, `camera_reason` (ok | detector_down | detection_off | camera_offline), because the first version of the endpoint could not tell the UI how long a candidate had been pending or why a seat was unknown. No endpoint was invented.
- **Real bug found and fixed (Phase 3)**: `POST /auth/register` returned its tokens before the database commit finished (the `get_db` commit can run after the response is sent), so an immediate follow-up call could fail with "User not found or inactive". Fixed with an explicit commit before responding.

Evidence (2026-12-03; Chrome via Playwright against the running backend + simulated camera; frontend served by the Vite dev server so `frontend/dist` was not touched):
| Test | Result |
|---|---|
| Original dashboard default, cam1+cam2 LIVE; Platform tab; WebRTC plays on one video element | PASS |
| Draw 2 seats on one workstation; saved ROI equals the drawn region (±0.01); outline painted on the frame edge (pixel check); detection switched on by saving a seat | PASS |
| Select, resize by corner, rename, save (PATCH); persists across reload (session restored) | PASS |
| Live states from the real engine/YOLO: EMPTY, EMPTY?, OCCUPIED, UNKNOWN; verification timer shown | PASS |
| Camera outage (feed killed): "Camera offline" within 2.4 s, no seat ever shown EMPTY while offline; clears on recovery | PASS |
| Events: real events listed, snapshot opens; 46-event table: totals, page 1/2/3, Previous/Next states, seat/status/camera/date filters match the API, empty state, columns | PASS |
| Permissions: viewer (no edit controls, API 403), manager (edit control), employee (access message), viewer with `occupancy.read` revoked (Cameras only, no seat panel/Occupancy tab) | PASS |
| Tenant isolation: org B sees no cameras/seats/events; API 0 events, foreign event 404 | PASS |
| No uncaught browser errors | PASS (37/37 checks) |
| Pure-logic checks of the state mapping and letterbox math (`node`) | PASS |
| Backend suite after the backend changes | 117 passed (incl. 8 live PostgreSQL) |
| Existing system | cam1/cam2 LIVE, legacy YOLO returns boxes for both (detection switched back OFF), site 200, no tracebacks |

NOT verified / limits (frontend):
- **`frontend/dist` has not been rebuilt**, per instruction. The :8000 site still serves the Phase 4 build; to get the new UI there run `npm run build -- --emptyOutDir false` in `frontend/` (the previous build is backed up in `frontend/dist.bak-before-phase4/`). The build itself was verified to compile (to a scratch folder).
- Only Chrome (desktop, headless) was tested; no mobile/touch layout test; no automated frontend unit-test framework exists in the project (the E2E script and node checks live outside the repo).
- The events list cannot be filtered by end reason or workstation because the API has no such filters (not invented). While a new page is loading, the previous rows stay visible for a moment.
- The occupancy policy form (5-second window, notification roles) has no UI yet; the API exists.
- Test data: the E2E runs left test organizations in the real `texavision` database (20 in total across all Phase 3–5 test runs, all named E2E/Other/Browser Co/P5/UI A/UI B + a random tag; none has cameras, seats or events; not deleted) (users, audit rows); their cameras, workstations, seats and events were removed through the API, and test snapshot files were deleted.

---

## Blockers / Notes

1. **Phase 2.5:** done (see above). Confirm `SECRET_KEY` in `backend/.env` is a real random value, not a placeholder.
2. Set a real `SECRET_KEY` (placeholder default in use).
3. Trained model path is intact; KP2P video decoding comment in `cameras.yaml` is outdated (cameras stream fine) - not changed.
4. Nothing committed or pushed; git working tree contains only new files plus the 2 Phase-2 edits (`main.py`, `requirements.txt`).

---

## Phases 6C-9 - completion (2026-12-04)
Implemented in dependency order; details and honest limits in [TL_HANDOVER.md](TL_HANDOVER.md), [TEST_REPORT.md](TEST_REPORT.md), [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
- **6B** notification core/APIs; **6C** SMTP outbox + dispatcher; **6D** alert rules/templates + evaluators; **6E/6F** analytics + CSV/PDF (ReportLab added to requirements).
- **8** `core/quota.py`, `/platform/*` (stats, usage, plans, subscriptions, suspend/reactivate, audit); org timezone now editable.
- **7** frontend shell with role-based navigation and 9 page groups (see handover).
- **9** `/health/live`, `/health/ready`, startup configuration check, `scripts/backup-db.ps1`, `scripts/restore-db.ps1`, `deploy/*` (untested), docs, `docs/API_REFERENCE.md`.
- Tests: 192 backend (incl. PostgreSQL) + 24/24 browser E2E (dev and production build).
- Not committed: all Phase 6B-9 work is in the working tree on `develop`.


---

## Final verification pass (2026-12-04, working tree on `develop`, NOT committed)
Goal of this pass: close real functional/verification gaps rather than edit status. Evidence below; limits are stated explicitly.

### Real cameras -> platform (migration **0007**, additive)
- New nullable `camera_registry.legacy_camera_id` (+ unique partial index). A **Super Admin** links a `cameras.yaml` camera to ONE organization (`POST /platform/organizations/{org}/legacy-cameras/{id}`, UI: Super Admin -> Legacy cameras). The original KP2P/RTSP pipeline, MediaMTX path, `cameras.yaml` and the legacy YOLO detector are untouched and keep owning the connection; no credential is copied. State is mirrored into the platform camera every 5 s; detection on/off maps to the existing detector; the occupancy engine maps legacy detector results to the platform camera. Unlinking (tenant deletes the camera) never touches the physical camera.
- **Physical verification (cam1, real KP2P pipeline, real YOLO):** linked to a NEW test org (`Real Cameras bcdc220b`); tenant API/UI showed protocol kp2p, LIVE, no stored credentials, a working stream URL; real YOLO boxes (5-6 persons, chairs) reached the occupancy engine; 4 seats drawn on a real frame; a seat with a person seated stayed OCCUPIED with no false vacancy over 90 s; the model does not classify one black chair so it stayed UNKNOWN (the engine never assumes empty). **A genuine vacancy happened on the physical camera**: the brown-chair seat was confirmed vacant for 44 s, the long-vacancy rule notified, and the event closed as `returned` (events + in-app notifications recorded in PostgreSQL).
- **cam2:** linked through the Super Admin UI to a test org and showed LIVE as a platform camera; then unlinked. Detection/occupancy on cam2 was **not** exercised.
- **Not done on hardware:** a real camera-offline alert (would need unplugging a camera; covered only by automated tests with a fake manager) and analytics over a long real period (the real data window is minutes, not days). cam1 stays linked to the test org with detection OFF.
- Automated: `tests/test_legacy_bridge.py` (uses a FAKE manager - proves wiring only, not hardware).

### Real SMTP
- Direct send and the full application path (user opted in -> `POST /notifications/test-email` -> outbox -> dispatcher) were **accepted by Gmail's SMTP server** (row status `sent`). Credentials were read from `.env`, never printed or changed. **Inbox receipt was not confirmed by me** (no mailbox access); the owner should confirm two messages arrived.

### Deployment
- **Docker Compose was NOT run**: no Docker/Podman/WSL/hypervisor on this machine; installing needs admin + reboot. `deploy/Dockerfile` and `deploy/docker-compose.yml` are therefore untested (YAML parses; services db/mediamtx/backend/proxy).
- Substitute, no containers: clean copy of the project (no `.env`, empty `cameras.yaml`) -> `npm ci && npm run build`, `pip` resolve, production-mode backend on a fresh PostgreSQL DB, real nginx 1.26 using `deploy/nginx.conf` (ports/cert adapted): TLS proxy, HTTP->HTTPS 301, security headers, `/health/ready`, and the full browser E2E through nginx **24/24**.
- **Bug found and fixed by that test:** with `ENVIRONMENT=production` and the default `SECRET_KEY` the app *started* because a settings validation error was swallowed in startup. `envcheck` now converts it to a `RuntimeError`, enforcement runs first in `lifespan`, and a subprocess regression test covers it.

### Backup / restore
- Fresh dump of the live DB restored into a brand-new database on an **isolated scratch PostgreSQL 16 instance** (port 5433): all 24 table row counts equal live, `alembic_version` 0007. The `texavision` role still lacks `CREATEDB` (granting it needs the postgres superuser, not changed); `restore-db.ps1` now fails loudly with that explanation instead of silently continuing. Migrations 0001->0007 from an empty DB and 0007 down/up were also verified.
- Honest gap: the "before" row counts for the real-DB 0007 migration were not captured (script path error); safety rested on additive DDL, a fresh backup taken first and a rehearsal on a restored copy.

### Subscription lifecycle (new)
- Tenant `GET /organizations/current/subscription` (plan, effective status, limits, usage, days remaining) + panel on the Organization page; `POST /platform/organizations/{id}/subscription/renew` (also converts trial -> active; refuses cancelled/suspended); editing a plan's camera/user limits now propagates to current subscribers; in-app expiry notices to organization admins (7 days before, and on expiry; idempotent) from the evaluator loop; Super Admin org list is newest-first with name search. Enforcement (expired/cancelled/suspended blocks new cameras/users/branches; plan branch limit) was already in place. Tests: `tests/test_subscription_lifecycle.py`.
- **Payment gateway: NOT implemented, by design.** No provider has been approved and no credentials exist; no payment is ever recorded or simulated as successful. See KNOWN_LIMITATIONS.md for the integration plan.

### Test results for this pass
| Suite | Result |
|---|---|
| Backend, SQLite | 183 passed, 14 skipped (PG-only) |
| Backend, real PostgreSQL (`texavision_test`, restored real data at 0007) | **197 passed, 0 skipped** |
| Real-Chrome E2E vs the REAL running backend (PostgreSQL, real cameras): subscription assign/renew, legacy-camera link (cam2), tenant subscription panel, employee + user CRUD, role sign-in, deactivate lock-out, alert-rule creation, CSV + PDF export (valid `%PDF-`), suspend/reactivate lock-out | **14/14** |
| Production build (`vite build`), `frontend/dist` rebuilt | succeeds |
| Clean-copy production deployment through nginx (earlier in this pass) | 24/24 |

### Still not verified / external dependencies
Docker run; payment gateway (needs provider + credentials + decision); real camera-offline alert; occupancy on cam2; inbox receipt of the test e-mails; non-Chrome browsers; load testing; camera password rotation (CAM1/CAM2 values in `.env` equal those in git history - deliberately not rotated); granting `CREATEDB` to the app role.

---

## Phase C - account security and secure video (2026-12-04, working tree, NOT committed)
- **Migration 0008** (additive: new table `password_reset_tokens`; applied to the real DB after a fresh backup - row counts of all other tables unchanged; 0006->0008 and 0008 down/up rehearsed on a scratch instance).
- **Password reset:** `POST /auth/forgot-password` (identical answer for known/unknown e-mail, per-IP throttle, max 3 e-mails/account/15 min) -> single-use, 30-minute token stored only as SHA-256, link e-mailed through the verified SMTP path; `POST /auth/reset-password` consumes the token atomically, sets the password, revokes all sessions. A real reset e-mail was handed to Gmail's SMTP server for a test account (accepted; inbox receipt not confirmed by me).
- **Change password:** `POST /auth/change-password` verifies the current password, revokes every refresh token, returns a fresh pair; access tokens now carry the password version, so older access tokens stop working immediately.
- **Registration:** `ALLOW_REGISTRATION=0` disables it (403); otherwise 5 attempts per IP per hour (429).
- **Legacy `/api/cameras*` guarded:** a signed-in user is required; Super Admin sees all cameras.yaml cameras; everyone else only cameras linked to their organization (404 otherwise), `cameras.manage` for detection/reconnect. `/api/health` stays public (liveness only).
- **Secure video enforced at MediaMTX:** `authMethod: http` -> `POST /api/v1/media/auth`. Browsers need a 60-second signed token naming exactly one path (issued only after org + permission checks, for platform AND legacy cameras); loopback RTSP (backend ffmpeg publishers, detector) is the only token-free path; WHIP publish, HLS, SRT, playback and the built-in player page are denied; backend down = deny. The Local dashboard now requires sign-in and plays video through this flow. Camera credentials never reach the browser.
- **CLI:** `python -m app.cli create-superadmin` (hidden password prompt, never overwrites) - needed because cam1/cam2 not linked to an organization are visible to Super Admins only.
- **Tests:** SQLite 193 passed / 14 skipped; real PostgreSQL 207 passed / 0 skipped; real-Chrome E2E vs the real running stack **21/21** (video authorization against the real MediaMTX and physical cam1: no/garbage/expired/wrong-path/API-access tokens refused, WHIP and player page refused, RTSP 8554 unreachable from the LAN, valid token opens the stream, Local dashboard plays real cam1 video 640x720 through authenticated WebRTC, other tenant sees no video, forgot/reset UI, change-password) plus the earlier workflow E2E **14/14**; production build OK.
- **Not verified:** Docker (compose now sets MTX_* variables and a fixed network for the token-free internal RTSP path - never executed); non-legacy (UUID-path) platform cameras on real MediaMTX with real hardware (authorization logic is unit-tested and the same code path serves cam2/cam1); e-mail inbox receipt; TOTP/2FA and e-mail verification remain unimplemented.

### Phase C, part 2 - operations hardening (2026-12-04, working tree, NOT committed)
- **Payment ledger (no gateway):** `POST/GET /platform/organizations/{id}/payments` records money the operator RECEIVED offline (bank transfer, cash, cheque, UPI, other); gateway-style methods are rejected, a reference is mandatory, duplicates (method+reference) are refused, the recording Super Admin is audited, `extend_days` renews the subscription in the same step. Tenant admins see their own history read-only. Nothing is ever marked paid automatically. A real provider (Stripe/Razorpay) is still an external decision: it needs an account, API + webhook secrets, and a signed-webhook handler that is the only writer of provider payments.
- **Observability:** `X-Request-ID` on every response (client ids kept only if safe) and in every log line; `GET /platform/metrics` (Super Admin only, Prometheus text format: request counters, latency, camera/e-mail/worker gauges; per process). Log file now rotates (10 MB x 5).
- **Retention:** `python -m app.cli purge-occupancy-records --days N` is a DRY RUN unless `--execute`, minimum 30 days, deletes only raw `occupancy_records` samples (never events, notifications, audit or any other record). Never scheduled automatically and NOT run on the real database.
- **Backups:** `backup-db.ps1` now verifies the archive catalogue after writing it (a fresh real backup verified: 224 entries). `scripts/schedule-backup.ps1` registers a daily Windows task (`-WhatIf` shown; the task was NOT registered - that is a system change for the owner to approve).
- **Repository hygiene:** private TLS keys (`auto.key`, 3 copies) and 7 runtime log files are no longer tracked (files remain on disk; `*.key`, `*.pem`, `logs/` are git-ignored). They remain in git HISTORY (rewriting history is prohibited) - the keys are self-signed and unused by MediaMTX/nginx here, but treat them as exposed. A duplicate nested `cctv/cctv` tree (~2,750 tracked files) was left untouched.
- **CI + repeatable E2E:** `.github/workflows/ci.yml` (backend tests on a PostgreSQL service + migration up/down/up, frontend build + `npm audit`, static deploy checks + `docker compose config`) - written but NOT executed (no GitHub run yet). `scripts/check-deploy.py` static checks pass locally. `e2e/workflows.py` and `e2e/video_auth.py` are the browser suites, now in the repo with a README (random throw-away passwords).
- **Tests:** SQLite 197 passed / 14 skipped; real PostgreSQL 211 passed / 0 skipped; repo E2E `workflows.py` **16/16** and `video_auth.py` **21/21** against the real running stack; production build OK.
