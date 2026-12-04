# Known limitations and remaining work

## Not verified (honest list)
- **Real e-mail:** the SMTP path is tested against a local sink only. A real send needs the user's mail credentials, so no real message was sent. First step after handover: sign in as an admin -> Notifications -> Preferences -> *Send test e-mail to me* (needs an address at the SMTP provider's domain rules; Gmail requires an app password).
- **Docker/compose/nginx files are untested** (no Docker on the dev machine).
- **Occupancy on the real cameras:** cam1/cam2 are legacy `cameras.yaml` cameras, not database cameras, so seat occupancy, camera-offline alerts and analytics apply to *platform cameras* only. Seat monitoring was validated on a simulated camera, never on the physical TP-Link cameras. To use them, register them as platform cameras (the vault stores credentials encrypted).
- Not load-tested. Only Chrome (desktop + 390 px mobile viewport) was tested.
- Restore into a *new* database could not be tested (role lacks CREATEDB); restore into an existing scratch DB was.

## Design limits
- One backend process only (in-process engine/dispatcher/evaluator). Celery/Valkey workers are a later step if scale demands.
- E-mail is opt-in per user and plain text; no digest e-mails, no HTML templates, no SMS/WhatsApp/push.
- `seat_vacant` rule cooldown uses the seat's previously notified event; long-vacancy/offline cooldown uses the rule's last notification.
- Camera-offline "since" = `last_seen_at` (or last update); the platform has no separate outage-start column.
- Analytics are computed from occupancy transitions on request (capped to 366 days); no pre-aggregated tables/caching.
- Plans copy camera/user limits to the organization at assignment; editing a plan later does not retro-apply to existing subscribers (re-assign), and a manual PATCH of org limits can diverge from the plan.
- **Payment gateway: pending.** No billing provider is integrated; subscriptions/expiry are set manually by the Super Admin. No invoices.
- Super Admin accounts must be created in the database (no UI/registration path, by design).
- Frontend uses plain JSX + custom CSS (not TypeScript/Tailwind) to keep the existing codebase style; there are no frontend unit tests, only the external E2E script.
- Users cannot change their own password/e-mail in the UI (the backend has no such endpoint).
- PDF reports are simple tables (capped at 2,000 rows; CSV up to 50,000).

## Operational follow-ups
- Camera passwords: the CAM1/CAM2 values in `.env` are the ones also present in earlier git history -> rotate when convenient.
- Old secrets remain in the scratchpad backup `env.backup.pre-pgrotate` (not in the repo); delete when no longer needed.
- ~30 test organizations created by E2E runs remain in the real `texavision` database (not deleted by policy).
- `frontend/dist` was rebuilt for Phase 7; the previous build is kept in `frontend/dist.bak-before-phase7` (git-ignored).
