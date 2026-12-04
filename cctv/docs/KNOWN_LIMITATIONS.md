# Known limitations and remaining work

## Not verified (honest list)
- **Real e-mail:** a real message was accepted by Gmail's SMTP server through both a direct send and the full app path (status `sent`). I could not open the mailbox, so **inbox receipt is unconfirmed** - the owner should confirm. SMTP login is read from `.env` only.
- **Docker/compose are untested** (no Docker/WSL/hypervisor on the dev machine). `deploy/nginx.conf` WAS verified with a native nginx, and the backend/frontend/PostgreSQL stack was verified in production mode without containers. A real `docker compose up --build` is the first thing to run on a Docker host; expect to fix container-specific issues (camera LAN access from a container, MediaMTX networking).
- **Occupancy on the real cameras:** cam1 is bridged to platform cameras (Super Admin -> Legacy cameras) and was verified on the physical camera (real YOLO, seats, a genuine vacancy event and notification). cam2 links and shows LIVE but occupancy was not exercised. A real camera-offline alert was not provoked on hardware. YOLO does not classify every chair type (e.g. a black chair stayed UNKNOWN - the engine then never reports empty).
- A cameras.yaml camera links to one organization at a time; the bridge mirrors state every 5 s and shares the original detector (detection is per camera, not per organization).
- Not load-tested. Only Chrome (desktop + 390 px mobile viewport) was tested.
- Restore into a *new* database was verified on an isolated scratch PostgreSQL instance (all table counts equal). The app role still lacks CREATEDB; run restore with an admin role or pre-create the target database.

## Design limits
- One backend process only (in-process engine/dispatcher/evaluator). Celery/Valkey workers are a later step if scale demands.
- E-mail is opt-in per user and plain text; no digest e-mails, no HTML templates, no SMS/WhatsApp/push.
- `seat_vacant` rule cooldown uses the seat's previously notified event; long-vacancy/offline cooldown uses the rule's last notification.
- Camera-offline "since" = `last_seen_at` (or last update); the platform has no separate outage-start column.
- Analytics are computed from occupancy transitions on request (capped to 366 days); no pre-aggregated tables/caching.
- Plans copy camera/user limits to the organization at assignment; editing a plan's camera/user limits now propagates to current subscribers, but a manual PATCH of an organization's limits can still diverge from its plan until the next plan edit/renewal. Expiry notices are in-app only (no e-mail).
- **Payments:** an offline ledger exists (Super Admin records bank transfer/cash/cheque/UPI receipts, audited, optional renewal); it verifies nothing and collects nothing.
- **Payment gateway: NOT implemented (external dependency).** No provider has been approved and no sandbox/live credentials exist, so nothing collects money and no payment is ever recorded as successful. Subscriptions are assigned/renewed by the Super Admin. When a provider is chosen (e.g. Stripe or Razorpay - a business decision), the plan is: hosted checkout session per plan, a signed webhook endpoint (`checkout.completed`/`invoice.paid`/`payment_failed`) that is the ONLY thing allowed to mark a `payments` row paid and call the existing renew logic, idempotency keys, and provider secrets in `.env`. The `payments` table and renew/expiry logic already exist. Needs: provider account, API/webhook secrets, currency/tax decisions.
- Super Admin accounts must be created in the database (no UI/registration path, by design).
- Frontend uses plain JSX + custom CSS (not TypeScript/Tailwind) to keep the existing codebase style; there are no frontend unit tests, only the external E2E script.
- Users cannot change their own password/e-mail in the UI (the backend has no such endpoint).
- PDF reports are simple tables (capped at 2,000 rows; CSV up to 50,000).

## Operational follow-ups
- Camera passwords: the CAM1/CAM2 values in `.env` are the ones also present in earlier git history -> rotate when convenient.
- Old secrets remain in the scratchpad backup `env.backup.pre-pgrotate` (not in the repo); delete when no longer needed.
- ~30 test organizations created by E2E runs remain in the real `texavision` database (not deleted by policy).
- `frontend/dist` was rebuilt for Phase 7; the previous build is kept in `frontend/dist.bak-before-phase7` (git-ignored).

## Added in Phase C (2026-12-04)
- Metrics are per process and Super-Admin-only; there is no alerting/dashboard stack (Prometheus/Grafana) shipped.
- Occupancy-record retention is a manual CLI (dry run by default); no automatic purge. Scheduled backups need the owner to run `scripts\schedule-backup.ps1` (or cron on Linux).
- CI workflow is untested until it runs on GitHub; Docker steps in it need a runner with Docker (GitHub's hosted runners have it).
- TLS private keys that were committed earlier stay in git history; treat them as exposed and do not reuse them.
- Password reset needs `APP_BASE_URL` in production; no 2FA / e-mail verification.
