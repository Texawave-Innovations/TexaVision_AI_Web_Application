# TexaVision AI - API reference

Generated from the running application's OpenAPI schema (`python scripts/gen_api_docs.py`). Interactive docs are served at `/docs` (Swagger UI) and `/openapi.json` when the backend runs.

All `/api/v1` endpoints except those marked **public** require `Authorization: Bearer <access token>` (from `POST /api/v1/auth/login`). Organization data is automatically scoped to the caller's organization; another tenant's records return 404. Errors are JSON `{"detail": ...}`; list endpoints return `{items,total}` unless noted.

## alerts

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/alert-rules` | org_id | auth |
| POST | `/api/v1/alert-rules` | org_id | auth |
| GET | `/api/v1/alert-rules/{rule_id}` | org_id | auth |
| PATCH | `/api/v1/alert-rules/{rule_id}` | org_id | auth |
| GET | `/api/v1/notification-templates` | org_id | auth |
| POST | `/api/v1/notification-templates` | org_id | auth |
| GET | `/api/v1/notification-templates/catalog` |  | auth |
| PATCH | `/api/v1/notification-templates/{tpl_id}` | org_id | auth |

## analytics

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/analytics/cameras` | from, to, tz, org_id, workstation_id, camera_id, team_id | auth |
| GET | `/api/v1/analytics/seats` | from, to, tz, org_id, workstation_id, camera_id, team_id | auth |
| GET | `/api/v1/analytics/summary` | from, to, tz, org_id, workstation_id, camera_id, team_id | auth |
| GET | `/api/v1/analytics/timeseries` | period, from, to, tz, org_id, workstation_id, camera_id, team_id | auth |
| GET | `/api/v1/analytics/workstations` | from, to, tz, org_id, workstation_id, camera_id, team_id | auth |
| GET | `/api/v1/reports/export` | report, format, period, from, to, tz, org_id, workstation_id, camera_id, team_id | auth |

## audit

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/audit-logs` | action, user_id, limit, offset, org_id | auth |

## auth

| Method | Path | Query parameters | Access |
|---|---|---|---|
| POST | `/api/v1/auth/change-password` |  | auth |
| POST | `/api/v1/auth/forgot-password` |  | auth |
| POST | `/api/v1/auth/login` |  | public |
| POST | `/api/v1/auth/logout` |  | public |
| GET | `/api/v1/auth/me` |  | auth |
| POST | `/api/v1/auth/refresh` |  | public |
| POST | `/api/v1/auth/register` |  | public |
| POST | `/api/v1/auth/reset-password` |  | auth |

## cameras

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/cameras` | status, q, limit, offset, org_id | auth |
| POST | `/api/v1/cameras` | org_id | auth |
| GET | `/api/v1/cameras/brands` |  | auth |
| POST | `/api/v1/cameras/discover` | org_id | auth |
| POST | `/api/v1/cameras/test` | org_id | auth |
| DELETE | `/api/v1/cameras/{camera_id}` | org_id | auth |
| GET | `/api/v1/cameras/{camera_id}` | org_id | auth |
| PATCH | `/api/v1/cameras/{camera_id}` | org_id | auth |
| POST | `/api/v1/cameras/{camera_id}/detection` | enabled, org_id | auth |
| GET | `/api/v1/cameras/{camera_id}/detections` | org_id | auth |
| GET | `/api/v1/cameras/{camera_id}/health` | org_id | auth |
| POST | `/api/v1/cameras/{camera_id}/reconnect` | org_id | auth |
| GET | `/api/v1/cameras/{camera_id}/stream` | org_id | auth |
| POST | `/api/v1/cameras/{camera_id}/test` | org_id | auth |

## employees

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/employees` | department_id, team_id, branch_id, is_active, q, limit, offset, org_id | auth |
| POST | `/api/v1/employees` | org_id | auth |
| DELETE | `/api/v1/employees/{employee_id}` | org_id | auth |
| GET | `/api/v1/employees/{employee_id}` | org_id | auth |
| PATCH | `/api/v1/employees/{employee_id}` | org_id | auth |

## health

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/health/db` |  | public |
| GET | `/api/v1/health/live` |  | public |
| GET | `/api/v1/health/ready` |  | public |

## media

| Method | Path | Query parameters | Access |
|---|---|---|---|
| POST | `/api/v1/media/auth` |  | auth |

## notifications

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/notifications` | unread, limit, offset | auth |
| GET | `/api/v1/notifications/delivery` | org_id | auth |
| GET | `/api/v1/notifications/preferences` |  | auth |
| PUT | `/api/v1/notifications/preferences` |  | auth |
| POST | `/api/v1/notifications/read-all` |  | auth |
| POST | `/api/v1/notifications/test-email` | org_id | auth |
| GET | `/api/v1/notifications/unread-count` |  | auth |
| POST | `/api/v1/notifications/{notification_id}/read` |  | auth |

## occupancy

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/occupancy/events` | seat_id, camera_id, is_open, since, until, limit, offset, org_id | auth |
| GET | `/api/v1/occupancy/events/{event_id}` | org_id | auth |
| GET | `/api/v1/occupancy/events/{event_id}/snapshot` | org_id | auth |
| GET | `/api/v1/occupancy/live` | org_id | auth |
| GET | `/api/v1/occupancy/policy` | org_id | auth |
| PUT | `/api/v1/occupancy/policy` | org_id | auth |
| GET | `/api/v1/seats` | workstation_id, camera_id, limit, offset, org_id | auth |
| POST | `/api/v1/seats` | org_id | auth |
| DELETE | `/api/v1/seats/{seat_id}` | org_id | auth |
| PATCH | `/api/v1/seats/{seat_id}` | org_id | auth |
| GET | `/api/v1/workstations` | camera_id, limit, offset, org_id | auth |
| POST | `/api/v1/workstations` | org_id | auth |
| DELETE | `/api/v1/workstations/{workstation_id}` | org_id | auth |
| PATCH | `/api/v1/workstations/{workstation_id}` | org_id | auth |

## organizations

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/branches` | org_id | auth |
| POST | `/api/v1/branches` | org_id | auth |
| GET | `/api/v1/branches/{obj_id}` | org_id | auth |
| PATCH | `/api/v1/branches/{obj_id}` | org_id | auth |
| GET | `/api/v1/departments` | org_id | auth |
| POST | `/api/v1/departments` | org_id | auth |
| GET | `/api/v1/departments/{obj_id}` | org_id | auth |
| PATCH | `/api/v1/departments/{obj_id}` | org_id | auth |
| GET | `/api/v1/organizations/current` | org_id | auth |
| PATCH | `/api/v1/organizations/current` | org_id | auth |
| GET | `/api/v1/organizations/current/payments` | org_id | auth |
| GET | `/api/v1/organizations/current/subscription` | org_id | auth |
| GET | `/api/v1/platform/organizations` | limit, offset | auth |
| PATCH | `/api/v1/platform/organizations/{org_id}` |  | auth |
| GET | `/api/v1/teams` | org_id | auth |
| POST | `/api/v1/teams` | org_id | auth |
| GET | `/api/v1/teams/{obj_id}` | org_id | auth |
| PATCH | `/api/v1/teams/{obj_id}` | org_id | auth |

## platform

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/platform/audit-logs` | org_id, action, limit, offset | auth |
| GET | `/api/v1/platform/legacy-cameras` |  | auth |
| GET | `/api/v1/platform/metrics` |  | auth |
| GET | `/api/v1/platform/organizations/{org_id}` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/legacy-cameras/{legacy_id}` |  | auth |
| GET | `/api/v1/platform/organizations/{org_id}/payments` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/payments` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/reactivate` |  | auth |
| PATCH | `/api/v1/platform/organizations/{org_id}/subscription` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/subscription` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/subscription/renew` |  | auth |
| GET | `/api/v1/platform/organizations/{org_id}/subscriptions` |  | auth |
| POST | `/api/v1/platform/organizations/{org_id}/suspend` |  | auth |
| GET | `/api/v1/platform/plans` |  | auth |
| POST | `/api/v1/platform/plans` |  | auth |
| PATCH | `/api/v1/platform/plans/{plan_id}` |  | auth |
| GET | `/api/v1/platform/stats` |  | auth |
| GET | `/api/v1/platform/usage` | limit, offset, q | auth |

## roles

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/permissions` |  | auth |
| GET | `/api/v1/roles` | org_id | auth |
| PUT | `/api/v1/roles/{role}/permissions` | org_id | auth |

## users

| Method | Path | Query parameters | Access |
|---|---|---|---|
| GET | `/api/v1/users` | limit, offset, org_id | auth |
| POST | `/api/v1/users` | org_id | auth |
| PATCH | `/api/v1/users/{user_id}` | org_id | auth |
