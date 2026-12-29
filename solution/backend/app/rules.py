"""Pure business rules: calendar, due dates, fines, ISBN, CSV import checks.

Every function here is deterministic and has no I/O, so expected values in the
verifier can be derived from the same public rules (see task.md).
"""
from __future__ import annotations

import csv
from datetime import date, timedelta

from .config import (
    CLOSED_MONTH_DAYS,
    FINE_CAP_CENTS,
    FINE_PER_DAY_CENTS,
    LOAN_DAYS,
    RENEW_DAYS,
)

IMPORT_COLUMNS = ["isbn", "title", "author", "year", "category", "total_copies"]
MAX_TITLE = 200
MAX_AUTHOR = 120
MAX_CATEGORY = 50
MIN_YEAR = 1900
MAX_COPIES = 100


def is_closed_day(day: date) -> bool:
    """The library is closed on weekends and on Jan 1 / May 1 / Oct 1."""
    return day.weekday() >= 5 or (day.month, day.day) in CLOSED_MONTH_DAYS


def roll_to_open_day(day: date) -> date:
    while is_closed_day(day):
        day += timedelta(days=1)
    return day


def borrow_due_date(borrow_on: date) -> date:
    """Borrow day + 14 days, rolled forward over closed days."""
    return roll_to_open_day(borrow_on + timedelta(days=LOAN_DAYS))


def renew_due_date(current_due: date) -> date:
    """Current due date + 14 days, rolled forward over closed days."""
    return roll_to_open_day(current_due + timedelta(days=RENEW_DAYS))


def overdue_days(due: date, on: date) -> int:
    return max(0, (on - due).days)


def fine_amount_cents(days_overdue: int) -> int:
    if days_overdue <= 0:
        return 0
    return min(days_overdue * FINE_PER_DAY_CENTS, FINE_CAP_CENTS)


def renewal_block_reason(
    *,
    status: str,
    renew_count: int,
    due: date,
    today: date,
    reserved_by_other: bool,
) -> str | None:
    """Return None when the loan can be renewed, else the blocking reason.

    Precedence: returned > already_renewed > overdue > reserved.
    """
    if status != "active":
        return "returned"
    if renew_count >= 1:
        return "already_renewed"
    if today > due:
        return "overdue"
    if reserved_by_other:
        return "reserved"
    return None


def normalize_isbn(raw: str) -> str:
    return raw.replace("-", "").replace(" ", "").strip()


def isbn13_valid(isbn: str) -> bool:
    if len(isbn) != 13 or not isbn.isdigit():
        return False
    total = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(isbn[:12]))
    check = (10 - total % 10) % 10
    return check == int(isbn[12])


def _err(line: int, field: str, code: str, message: str) -> dict:
    return {"line": line, "field": field, "code": code, "message": message}


def validate_import_csv(csv_text: str, existing_isbns: set[str], current_year: int):
    """Validate a books CSV.

    Returns ``(rows, errors)``. ``rows`` is only populated when ``errors`` is
    empty (all-or-nothing import). Line numbers are 1-based physical lines of
    ``csv_text``; line 1 is the header. Blank lines are ignored.
    """
    errors: list[dict] = []
    rows: list[dict] = []

    if csv_text is None or not csv_text.strip():
        return [], [_err(1, "csv", "empty_csv", "CSV text is empty")]

    lines = csv_text.splitlines()
    header_cells = [c.strip() for c in next(csv.reader([lines[0]]))]
    if header_cells != IMPORT_COLUMNS:
        return [], [
            _err(
                1,
                "header",
                "invalid_header",
                "Header must be exactly: " + ",".join(IMPORT_COLUMNS),
            )
        ]

    seen = set(existing_isbns)
    for idx in range(1, len(lines)):
        raw_line = lines[idx]
        line_no = idx + 1
        if not raw_line.strip():
            continue
        cells = next(csv.reader([raw_line]))
        if len(cells) != len(IMPORT_COLUMNS):
            errors.append(
                _err(
                    line_no,
                    "row",
                    "column_count",
                    f"Expected {len(IMPORT_COLUMNS)} columns, got {len(cells)}",
                )
            )
            continue
        values = [c.strip() for c in cells]
        isbn_raw, title, author, year_raw, category, copies_raw = values
        row_errors: list[dict] = []

        isbn = normalize_isbn(isbn_raw)
        if not isbn:
            row_errors.append(_err(line_no, "isbn", "required", "ISBN is required"))
        elif len(isbn) != 13 or not isbn.isdigit():
            row_errors.append(
                _err(line_no, "isbn", "isbn_format", "ISBN must be 13 digits (hyphens allowed)")
            )
        elif not isbn13_valid(isbn):
            row_errors.append(
                _err(line_no, "isbn", "isbn_checksum", "ISBN-13 check digit is invalid")
            )
        elif isbn in seen:
            row_errors.append(
                _err(line_no, "isbn", "duplicate_isbn", "ISBN already exists or is duplicated in the file")
            )
        if isbn:
            seen.add(isbn)

        if not title:
            row_errors.append(_err(line_no, "title", "required", "Title is required"))
        elif len(title) > MAX_TITLE:
            row_errors.append(_err(line_no, "title", "too_long", f"Title exceeds {MAX_TITLE} chars"))

        if not author:
            row_errors.append(_err(line_no, "author", "required", "Author is required"))
        elif len(author) > MAX_AUTHOR:
            row_errors.append(_err(line_no, "author", "too_long", f"Author exceeds {MAX_AUTHOR} chars"))

        year_val = None
        try:
            year_val = int(year_raw)
        except (TypeError, ValueError):
            row_errors.append(_err(line_no, "year", "not_integer", "Year must be an integer"))
        else:
            if year_val < MIN_YEAR or year_val > current_year:
                row_errors.append(
                    _err(
                        line_no,
                        "year",
                        "year_range",
                        f"Year must be between {MIN_YEAR} and {current_year}",
                    )
                )

        if not category:
            row_errors.append(_err(line_no, "category", "required", "Category is required"))
        elif len(category) > MAX_CATEGORY:
            row_errors.append(
                _err(line_no, "category", "too_long", f"Category exceeds {MAX_CATEGORY} chars")
            )

        copies_val = None
        try:
            copies_val = int(copies_raw)
        except (TypeError, ValueError):
            row_errors.append(
                _err(line_no, "total_copies", "not_integer", "total_copies must be an integer")
            )
        else:
            if copies_val < 1 or copies_val > MAX_COPIES:
                row_errors.append(
                    _err(
                        line_no,
                        "total_copies",
                        "copies_range",
                        f"total_copies must be between 1 and {MAX_COPIES}",
                    )
                )

        if row_errors:
            errors.extend(row_errors)
        else:
            rows.append(
                {
                    "isbn": isbn,
                    "title": title,
                    "author": author,
                    "year": year_val,
                    "category": category,
                    "total_copies": copies_val,
                }
            )

    if errors:
        errors.sort(key=lambda e: (e["line"], e["field"], e["code"]))
        return [], errors
    return rows, []
