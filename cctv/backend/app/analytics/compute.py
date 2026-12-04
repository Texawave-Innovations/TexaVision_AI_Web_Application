"""Pure occupancy-analytics maths (Phase 6E). No database, no clock: everything is a function of its arguments.

Model: occupancy records are state TRANSITIONS per seat. A record's status holds until the seat's next record (or the end
of the window). Time is split into OCCUPIED / EMPTY / UNKNOWN seconds; utilization = occupied / (occupied + empty), so time the
system could not see the seat (UNKNOWN, or no data yet) never counts as "vacant".
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

MAX_RANGE_DAYS = 366
Interval = tuple[datetime, datetime, str]          # start, end, status ("occupied" | "empty" | "unknown")


def get_tz(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, KeyError, OSError):
        raise ValueError(f"Unknown timezone '{name}'")


def local_range(date_from: date, date_to: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """Inclusive local dates -> [start, end) as aware UTC datetimes (DST-correct: midnight local, not 24 h arithmetic)."""
    if date_to < date_from:
        raise ValueError("'to' must not be before 'from'")
    if (date_to - date_from).days + 1 > MAX_RANGE_DAYS:
        raise ValueError(f"Date range is limited to {MAX_RANGE_DAYS} days")
    start = datetime.combine(date_from, time.min, tzinfo=tz)
    end = datetime.combine(date_to + timedelta(days=1), time.min, tzinfo=tz)
    return start.astimezone(timezone.utc), end.astimezone(timezone.utc)


def aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)       # SQLite returns naive datetimes


def seat_intervals(initial: str | None, records: Sequence[tuple[datetime, str]], start: datetime, end: datetime) -> list[Interval]:
    """Status intervals of one seat clipped to [start, end). `initial` = status in force at `start` (None = unknown).
    `records` = (detected_at, status) with detected_at inside the window, any order."""
    out: list[Interval] = []
    cur_t, cur_s = start, (initial or "unknown")
    for t, st in sorted(((aware(t), s) for t, s in records), key=lambda x: x[0]):
        if t >= end:
            break
        t = max(t, start)
        if t > cur_t:
            out.append((cur_t, t, cur_s))
        cur_t, cur_s = t, st
    if end > cur_t:
        out.append((cur_t, end, cur_s))
    return out


def clip(intervals: Iterable[Interval], a: datetime, b: datetime) -> dict[str, float]:
    tot = {"occupied": 0.0, "empty": 0.0, "unknown": 0.0}
    for s, e, st in intervals:
        lo, hi = max(s, a), min(e, b)
        if hi > lo:
            tot[st if st in tot else "unknown"] += (hi - lo).total_seconds()
    return tot


def utilization(tot: dict[str, float]) -> float | None:
    seen = tot["occupied"] + tot["empty"]
    return None if seen <= 0 else round(100.0 * tot["occupied"] / seen, 1)


@dataclass(frozen=True)
class Bucket:
    label: str
    start: datetime      # UTC
    end: datetime


def buckets(start: datetime, end: datetime, period: str, tz: ZoneInfo) -> list[Bucket]:
    """Local-calendar buckets (day / ISO week starting Monday / month) covering [start, end), clipped to the window."""
    if period not in ("daily", "weekly", "monthly"):
        raise ValueError("period must be daily, weekly or monthly")
    out: list[Bucket] = []
    cur = start.astimezone(tz).date()
    last = (end - timedelta(microseconds=1)).astimezone(tz).date()
    while cur <= last:
        if period == "daily":
            nxt, label = cur + timedelta(days=1), cur.isoformat()
        elif period == "weekly":
            monday = cur - timedelta(days=cur.weekday())
            nxt, label = monday + timedelta(days=7), f"{monday.isoformat()} (week)"
        else:
            nxt = date(cur.year + (cur.month == 12), cur.month % 12 + 1, 1)
            label = f"{cur.year}-{cur.month:02d}"
        b_start = max(start, datetime.combine(cur if period == "daily" else
                                              (cur - timedelta(days=cur.weekday()) if period == "weekly" else cur.replace(day=1)),
                                              time.min, tzinfo=tz).astimezone(timezone.utc))
        b_end = min(end, datetime.combine(nxt, time.min, tzinfo=tz).astimezone(timezone.utc))
        if b_end > b_start:
            out.append(Bucket(label, b_start, b_end))
        cur = nxt
    return out


def vacancy_stats(events: Iterable[tuple[datetime, datetime | None, int | None]], start: datetime, end: datetime,
                  now: datetime) -> dict:
    """Vacancy events overlapping the window: (confirmed_at, ended_at, duration_seconds). Open events run until `now`."""
    n, total, longest = 0, 0.0, 0.0
    for confirmed, ended, dur in events:
        c = aware(confirmed)
        e = aware(ended) if ended else min(now, end)
        if c >= end or e <= start:
            continue
        n += 1
        seconds = (min(e, end) - max(c, start)).total_seconds()
        if ended is not None and dur is not None and start <= c and e <= end:
            seconds = float(dur) if dur else seconds
        total += max(0.0, seconds)
        longest = max(longest, seconds)
    return {"vacancy_events": n, "vacant_seconds": round(total), "longest_vacancy_seconds": round(longest),
            "avg_vacancy_seconds": round(total / n) if n else 0}
