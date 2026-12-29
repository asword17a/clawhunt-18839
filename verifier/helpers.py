"""Shared constants and independent expectation helpers (no app imports).

Every expected date / fine below is derived from the rules written in
task.md, not from the implementation under test.
"""
from __future__ import annotations

from datetime import date, timedelta

# Injectable clock values used across tests (UTC).
T0 = "2026-03-10T09:00:00Z"  # Tuesday
T1 = "2026-03-12T10:00:00Z"  # Thursday

LOAN_DAYS = 14
RENEW_DAYS = 14
HOLD_HOURS = 24
FINE_PER_DAY = 50
FINE_CAP = 1500
HOLIDAYS = {(1, 1), (5, 1), (10, 1)}

BOOK_FIELDS = [
    "id", "isbn", "title", "author", "year", "category", "total_copies", "available_copies",
]
READER_FIELDS = ["id", "name", "email", "card_no"]
LOAN_FIELDS = [
    "id", "book_id", "reader_id", "borrowed_on", "due_date", "returned_on", "status",
]


def at(ts: str) -> dict:
    """Request headers that pin the service clock to ``ts``."""
    return {"X-Library-Now": ts}


def closed(day: date) -> bool:
    return day.weekday() >= 5 or (day.month, day.day) in HOLIDAYS


def roll(day: date) -> date:
    while closed(day):
        day += timedelta(days=1)
    return day


def expect_due_after_borrow(borrowed_on: str) -> str:
    d = date.fromisoformat(borrowed_on) + timedelta(days=LOAN_DAYS)
    return roll(d).isoformat()


def expect_due_after_renew(current_due: str) -> str:
    d = date.fromisoformat(current_due) + timedelta(days=RENEW_DAYS)
    return roll(d).isoformat()


def expect_fine(days_overdue: int) -> int:
    return min(days_overdue * FINE_PER_DAY, FINE_CAP) if days_overdue > 0 else 0


def days_late(due_date: str, returned_on: str) -> int:
    return max(0, (date.fromisoformat(returned_on) - date.fromisoformat(due_date)).days)


def err_pairs(errors: list[dict]) -> list[tuple]:
    return [(e["line"], e["field"], e["code"]) for e in errors]


def positive_isbn(seed12: str) -> str:
    """Build a valid ISBN-13 from the first 12 digits."""
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(seed12))
    return seed12 + str((10 - total % 10) % 10)
