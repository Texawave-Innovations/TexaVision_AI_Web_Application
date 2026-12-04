# Final test report (2026-12-04, branch `develop`)

| Suite | Result |
|---|---|
| Backend automated (pytest) incl. live PostgreSQL tests on `texavision_test` | **192 passed, 0 failed, 0 skipped** (~2m50s) |
| Backend automated, SQLite only (no PG env) | 161+ passed (PG-only tests skipped) |
| Real-Chrome E2E of the new UI (dev server) | **24/24** |
| Same E2E against the **production build served by the backend** (:8000) | **24/24** |
| Phase 5 E2E (earlier, simulated camera) | 37/37 |
| Production frontend build (`vite build`) | succeeds |
| Original system after the work | cam1/cam2 reached LIVE after start, readiness `ready`, no camera auth failures |

## What the automated tests cover
- Migrations 0001-0006 on SQLite and PostgreSQL; byte-identical preservation of existing notification rows.
- **Authentication sweep:** every one of the 98 documented `/api/v1` operations returns 401 without a token (except the public auth/health ones).
- **Tenant isolation:** notifications, alert rules, templates, analytics, platform endpoints (403 for tenant admins), cross-tenant 404s.
- Notifications: inbox/unread/read-all, preferences, de-duplication (DB-enforced, including concurrent PostgreSQL inserts), templates with safe placeholders.
- E-mail: outbox, opt-in only, retry with backoff, FAILED after 5 attempts, error redaction, no send to inactive users, real `smtplib` delivery against a local SMTP sink, header-injection guard. **Tests never read the real SMTP login (autouse guard).**
- Alert rules: validation, scope, cooldown, long-vacancy and camera-offline evaluators, idempotency.
- Analytics: interval maths, UNKNOWN excluded from utilization, timezones/DST, bucket boundaries, range caps; CSV (formula-injection safe) and PDF validity; audit entries.
- Super Admin: plans, subscription assignment (limits copied to the organization), plan-limit and expired/suspended enforcement, suspend/reactivate lockout, platform stats/audit/usage.
- Configuration validation never leaks values; error responses contain no stack traces.

## E2E UI checks (real Chrome)
Default original dashboard; login; role-based navigation (admin/employee/Super Admin); dashboard tiles from real APIs; notification bell (count, dropdown, mark-all-read); preferences saved to the API; branch creation; analytics page + CSV download; audit page; blocked direct URL for a forbidden page; mobile layout (burger menu, no horizontal overflow); Super Admin overview + plan creation; no uncaught browser errors.

## Not tested (see KNOWN_LIMITATIONS.md)
Real SMTP delivery, Docker deployment, real-camera occupancy (only the simulated camera), PDF visual layout review, non-Chrome browsers, load/performance.
