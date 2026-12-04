"""Occupancy analytics and CSV/PDF reports (Phase 6E/6F). Read-only, tenant-scoped.
`analytics.read` for the JSON endpoints, `reports.export` (+ audit entry) for downloads. Day/week/month boundaries use the
organization's timezone unless a valid IANA `tz` is passed. Windows are limited to 366 days."""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from ....analytics import export, service
from ....analytics.compute import buckets, get_tz, local_range
from ....core import audit
from ....core.deps import DbSession, OrgId, perm
from ....core.exceptions import ValidationError
from ....models.auth import User
from ....models.organization import Organization

router = APIRouter(tags=["analytics"])


class Window:
    def __init__(self, tz, start, end, d_from: date, d_to: date, tz_name: str):
        self.tz, self.start, self.end, self.d_from, self.d_to, self.tz_name = tz, start, end, d_from, d_to, tz_name


async def _window(db, org_id, date_from: date | None, date_to: date | None, tz_name: str | None) -> Window:
    org = await db.get(Organization, org_id)
    name = tz_name or (org.timezone if org and org.timezone else "UTC")
    try:
        tz = get_tz(name)
    except ValueError as e:
        raise ValidationError(str(e))
    d_to = date_to or datetime.now(tz).date()
    d_from = date_from or d_to - timedelta(days=6)
    try:
        start, end = local_range(d_from, d_to, tz)
    except ValueError as e:
        raise ValidationError(str(e))
    return Window(tz, start, end, d_from, d_to, name)


class Filters:
    def __init__(self, workstation_id: uuid.UUID | None = Query(None), camera_id: uuid.UUID | None = Query(None),
                 team_id: uuid.UUID | None = Query(None)):
        self.kw = {"workstation_id": workstation_id, "camera_id": camera_id, "team_id": team_id}


from fastapi import Depends  # noqa: E402

DateFrom = Query(None, alias="from", description="First local date (YYYY-MM-DD); default 6 days before `to`")
DateTo = Query(None, alias="to", description="Last local date, inclusive; default today")
Tz = Query(None, description="IANA timezone override; default the organization's timezone", max_length=64)


async def _load(db, org_id, w: Window, f: Filters):
    return await service.load(db, org_id, w.start, w.end, **f.kw)


def _meta(w: Window) -> dict:
    return {"from": w.d_from.isoformat(), "to": w.d_to.isoformat(), "timezone": w.tz_name}


@router.get("/analytics/summary")
async def analytics_summary(db: DbSession, org_id: OrgId, f: Filters = Depends(), date_from: date | None = DateFrom,
                            date_to: date | None = DateTo, tz: str | None = Tz, _: User = perm("analytics.read")):
    w = await _window(db, org_id, date_from, date_to, tz)
    return {**_meta(w), **service.summary(await _load(db, org_id, w, f))}


@router.get("/analytics/timeseries")
async def analytics_timeseries(db: DbSession, org_id: OrgId, period: Literal["daily", "weekly", "monthly"] = "daily",
                               f: Filters = Depends(), date_from: date | None = DateFrom, date_to: date | None = DateTo,
                               tz: str | None = Tz, _: User = perm("analytics.read")):
    w = await _window(db, org_id, date_from, date_to, tz)
    d = await _load(db, org_id, w, f)
    return {**_meta(w), "period": period, "items": service.timeseries(d, buckets(w.start, w.end, period, w.tz), w.tz)}


@router.get("/analytics/seats")
async def analytics_seats(db: DbSession, org_id: OrgId, f: Filters = Depends(), date_from: date | None = DateFrom,
                          date_to: date | None = DateTo, tz: str | None = Tz, _: User = perm("analytics.read")):
    w = await _window(db, org_id, date_from, date_to, tz)
    return {**_meta(w), "items": service.per_seat(await _load(db, org_id, w, f))}


@router.get("/analytics/workstations")
async def analytics_workstations(db: DbSession, org_id: OrgId, f: Filters = Depends(), date_from: date | None = DateFrom,
                                 date_to: date | None = DateTo, tz: str | None = Tz, _: User = perm("analytics.read")):
    w = await _window(db, org_id, date_from, date_to, tz)
    return {**_meta(w), "items": service.per_workstation(await _load(db, org_id, w, f))}


@router.get("/analytics/cameras")
async def analytics_cameras(db: DbSession, org_id: OrgId, f: Filters = Depends(), date_from: date | None = DateFrom,
                            date_to: date | None = DateTo, tz: str | None = Tz, _: User = perm("analytics.read")):
    w = await _window(db, org_id, date_from, date_to, tz)
    return {**_meta(w), "items": service.per_camera(await _load(db, org_id, w, f))}


# ---- reports (CSV / PDF) ---------------------------------------------------------------------------
_PCT = ("utilization_pct", "Utilization %")
_COMMON = [_PCT, ("occupied_seconds", "Occupied (s)"), ("empty_seconds", "Empty (s)"), ("unknown_seconds", "Unknown (s)"),
           ("vacancy_events", "Vacancy events"), ("avg_vacancy_seconds", "Avg vacancy (s)"),
           ("longest_vacancy_seconds", "Longest vacancy (s)")]
REPORTS = {
    "seats": ("Seat utilization", [("workstation", "Workstation"), ("seat", "Seat"), *_COMMON]),
    "workstations": ("Workstation utilization", [("workstation", "Workstation"), ("seats", "Seats"), *_COMMON]),
    "cameras": ("Camera utilization", [("camera", "Camera"), ("status", "Status"), ("seats", "Seats"), *_COMMON]),
    "timeseries": ("Occupancy over time", [("bucket", "Period"), *_COMMON]),
    "vacancy_events": ("Vacancy events", [("seat", "Seat"), ("workstation", "Workstation"), ("confirmed_at", "Vacant since (UTC)"),
                                          ("ended_at", "Ended (UTC)"), ("duration_seconds", "Duration (s)"), ("open", "Still vacant")]),
}


@router.get("/reports/export")
async def export_report(request: Request, db: DbSession, org_id: OrgId,
                        report: Literal["seats", "workstations", "cameras", "timeseries", "vacancy_events"],
                        format: Literal["csv", "pdf"] = "csv", period: Literal["daily", "weekly", "monthly"] = "daily",
                        f: Filters = Depends(), date_from: date | None = DateFrom, date_to: date | None = DateTo,
                        tz: str | None = Tz, actor: User = perm("reports.export")):
    w = await _window(db, org_id, date_from, date_to, tz)
    d = await _load(db, org_id, w, f)
    title, columns = REPORTS[report]
    rows = {"seats": service.per_seat, "workstations": service.per_workstation, "cameras": service.per_camera,
            "vacancy_events": service.vacancy_events,
            "timeseries": lambda x: service.timeseries(x, buckets(w.start, w.end, period, w.tz), w.tz)}[report](d)
    org = await db.get(Organization, org_id)
    name = f"{report}_{w.d_from}_{w.d_to}.{format}"
    audit.record(db, action="report.export", user=actor, org_id=org_id, resource_type="report", resource_id=None,
                 detail=f"{report} {format} {w.d_from}..{w.d_to} rows={len(rows)}", request=request)
    await db.commit()
    if format == "csv":
        body, mime = export.to_csv(columns, rows), "text/csv; charset=utf-8"
    else:
        sub = f"{org.name if org else ''} | {w.d_from} to {w.d_to} ({w.tz_name})"
        body, mime = export.to_pdf(f"{title}", sub, columns, rows), "application/pdf"
    return Response(content=body, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                             "Cache-Control": "no-store"})
