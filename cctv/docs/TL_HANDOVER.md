# TexaVision AI - TL handover summary (2026-12-04)

## Status by area
| Area | Status |
|---|---|
| Phases 1-5 (foundation, auth/RBAC, camera integration, seat occupancy) | Complete (unchanged; committed earlier) |
| 6 Notifications: APIs, inbox, unread count, preferences, templates | **Complete** |
| 6 SMTP e-mail: outbox, dispatcher, retry/failure tracking, test-email, delivery status | **Complete; tested on a local sink AND a real Gmail SMTP send accepted (inbox receipt unconfirmed)** |
| 6 Alert rules (seat vacant, long vacancy, camera offline), cooldown, de-dup | **Complete**; cam1 verified on the physical camera via the legacy bridge (real vacancy event + notification); real camera-offline not provoked |
| 6 Analytics (daily/weekly/monthly, seat/workstation/camera) + CSV/PDF export | **Complete** |
| 7 Frontend: shell + role-based nav, dashboard, org structure, people/users/roles, cameras+live+occupancy (Phase 5), notifications+preferences, alert rules/templates, analytics+export, audit, Super Admin | **Complete**; verified in real Chrome (24/24 + 14/14 against the real backend), responsive; Super Admin has a Legacy cameras tab |
| 8 Super Admin: stats, org usage, plans, subscription assignment/status, limit enforcement, suspend/reactivate, platform audit | **Complete** incl. renewal, trial conversion, plan-edit propagation, expiry notices, tenant subscription view; payment gateway **not implemented (needs provider + credentials)** |
| 9 Env validation, health/readiness, tenant/auth tests, backup/restore scripts, deploy files, docs, regression | **Complete except Docker**: never run (no Docker here); equivalent no-container production deployment incl. nginx/TLS verified (24/24); production-start bug found and fixed |
| Docker run; payment gateway; cam2 occupancy; real camera-offline alert; mailbox confirmation | **Pending / external** |

## Where things are
- Backend: `backend/app` - new: `notifications/` (service, mailer, dispatcher, alerts), `analytics/` (compute, service, export), `core/quota.py`, `core/envcheck.py`, endpoints `notifications.py alerts.py analytics.py platform.py health.py`.
- Migrations: head **0007** (adds `camera_registry.legacy_camera_id`; additive, applied to the real DB).
- Frontend: `frontend/src` - `Shell.jsx` (nav), `components/ui.jsx` (shared kit), `pages/*`, `lib/api/*`.
- Docs: `INSTALLATION.md`, `DEPLOYMENT.md`, `BACKUP_RESTORE.md`, `API_REFERENCE.md` (generated: `python backend/scripts/gen_api_docs.py`), `TEST_REPORT.md`, `KNOWN_LIMITATIONS.md`, `SAAS_IMPLEMENTATION_STATUS.md`.

## Suggested first actions for the TL
1. Review `docs/KNOWN_LIMITATIONS.md`; decide on payment provider and Celery. cam1 is linked to the test org `Real Cameras bcdc220b`; link cam1/cam2 to the real customer org via Super Admin -> Legacy cameras (a test org must delete its camera first to free cam1).
2. Send the first real test e-mail from the UI (needs approval of mail credentials).
3. Rotate camera passwords (old values are in git history) and schedule `scripts\backup-db.ps1`.
4. Stage a Docker/TLS deployment from `deploy/`.
5. Phases 6B-9 are committed (`0f0015e`). The final verification pass (migration 0007, legacy bridge, subscription lifecycle, envcheck fix, Legacy cameras UI, rebuilt `frontend/dist`, docs) is in the working tree and awaits approval to commit.
6. If port 8000 serves a different app on 127.0.0.1, another project is bound there (seen on this machine); use the LAN IP or stop it.
