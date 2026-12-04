# Production deployment notes

**Status: the files in `deploy/` were written but NOT executed - Docker is not installed on the development machine.** Treat them as a starting point and test in staging.

- `deploy/Dockerfile` - multi-stage (Node builds the dashboard, Python image runs `alembic upgrade head` then uvicorn as a non-root user, healthcheck on `/api/v1/health/live`).
- `deploy/docker-compose.yml` - PostgreSQL 16, MediaMTX, backend, nginx TLS proxy. Fill `deploy/.env.production` from `deploy/.env.production.example` (git-ignored).
- `deploy/nginx.conf` - HTTPS redirect, security headers; put certificate/key in `deploy/certs/` (git-ignored).

Checklist before go-live
1. `ENVIRONMENT=production`; strong `SECRET_KEY`, `CREDENTIAL_ENCRYPTION_KEY`, DB password (the startup check refuses defaults).
2. TLS in front of the app (nginx or equivalent); do not expose PostgreSQL or the MediaMTX API.
3. Cameras must be reachable from the backend host (LAN); on Linux use host networking for backend/mediamtx if needed. WebRTC needs UDP 8189 reachable by browsers.
4. Run **one** backend process: the occupancy engine, e-mail dispatcher and alert evaluator are in-process singletons (multiple workers/replicas would duplicate engine work; notification creation itself is de-duplicated by the database).
5. Schedule `scripts\backup-db.ps1` ([BACKUP_RESTORE.md](BACKUP_RESTORE.md)).
6. Monitor `/api/v1/health/ready` (503 when the DB is down or migrations are behind).
