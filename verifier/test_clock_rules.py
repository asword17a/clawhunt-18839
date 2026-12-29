"""AC2: injectable UTC clock and borrow due-date rules (closed-day roll)."""
from helpers import T0, at, expect_due_after_borrow


def test_borrow_due_date_rolls_over_weekends_and_holidays(client):
    # Saturday 2026-03-14 + 14 days = Saturday 2026-03-28 -> Monday 2026-03-30
    sat = client.post("/api/loans", json={"book_id": 2, "reader_id": 1}, headers=at("2026-03-14T10:00:00Z"))
    assert sat.status_code == 201, sat.text
    assert sat.json()["borrowed_on"] == "2026-03-14"
    assert sat.json()["due_date"] == expect_due_after_borrow("2026-03-14") == "2026-03-30"

    # Friday 2026-04-17 + 14 days = Friday 2026-05-01 (holiday) -> Mon 2026-05-04
    fri = client.post("/api/loans", json={"book_id": 4, "reader_id": 2}, headers=at("2026-04-17T10:00:00Z"))
    assert fri.status_code == 201, fri.text
    assert fri.json()["due_date"] == expect_due_after_borrow("2026-04-17") == "2026-05-04"

    # Late-evening UTC instant still belongs to the same UTC calendar day.
    evening = client.post("/api/loans", json={"book_id": 1, "reader_id": 3}, headers=at("2026-03-10T23:59:59Z"))
    assert evening.status_code == 201, evening.text
    assert evening.json()["borrowed_on"] == "2026-03-10"
    assert evening.json()["due_date"] == "2026-03-24"


def test_clock_header_validation_and_default_clock(client):
    bad = client.get("/api/books", headers={"X-Library-Now": "definitely-not-a-date"})
    assert bad.status_code == 422

    # Without the header the service still works using its own UTC clock.
    ok = client.get("/api/books")
    assert ok.status_code == 200 and ok.json()["total"] == 6
    loans = client.get("/api/loans")
    assert loans.status_code == 200 and loans.json()["total"] == 4
