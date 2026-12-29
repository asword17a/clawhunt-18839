"""Injectable UTC clock.

Every request may carry ``X-Library-Now: <ISO-8601 datetime>`` (e.g.
``2026-03-10T09:00:00Z``). When present it is the service's current instant;
when absent the server's UTC clock is used. All date-based rules (due dates,
renewal windows, reminders, fines, 24h reservation holds) are derived from it.
"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, Request

from .config import HOLD_HOURS, RENEW_DAYS

HEADER = "X-Library-Now"


def parse_instant(raw: str) -> datetime:
    text = raw.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        value = datetime.fromisoformat(text)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid X-Library-Now header") from exc
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def now_utc(request: Request) -> datetime:
    raw = request.headers.get(HEADER)
    if raw:
        return parse_instant(raw)
    return datetime.now(timezone.utc)


def iso_z(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso_z(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def hold_expiry(ready_at: datetime) -> str:
    from datetime import timedelta

    return iso_z(ready_at + timedelta(hours=HOLD_HOURS))
