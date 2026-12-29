"""AC3: R1 renewals (limit, blocks, due date roll-over, reason precedence)."""
from helpers import T0, at, expect_due_after_renew


def test_renew_extends_due_date_and_marks_loan(client):
    first = client.post("/api/loans/1/renew", headers=at(T0))
    assert first.status_code == 200, first.text
    loan = first.json()
    assert loan["due_date"] == expect_due_after_renew("2026-03-11") == "2026-03-25"
    assert loan["renew_count"] == 1
    assert loan["renewable"] is False and loan["renew_block_reason"] == "already_renewed"

    listed = client.get("/api/loans", params={"status": "active"}, headers=at(T0)).json()
    renewed = next(l for l in listed["items"] if l["id"] == 1)
    assert renewed["due_date"] == "2026-03-25" and renewed["renew_count"] == 1

    detail = client.get("/api/loans/1", headers=at(T0)).json()
    assert detail["renew_count"] == 1 and detail["renew_block_reason"] == "already_renewed"


def test_renew_due_date_rolls_over_holiday(client):
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 1}, headers=at("2026-04-03T10:00:00Z"))
    assert created.status_code == 201, created.text
    loan_id = created.json()["id"]
    assert created.json()["due_date"] == "2026-04-17"

    renewed = client.post(f"/api/loans/{loan_id}/renew", headers=at("2026-04-10T10:00:00Z"))
    assert renewed.status_code == 200, renewed.text
    # 2026-04-17 + 14 = 2026-05-01 (holiday) -> Sat/Sun -> Monday 2026-05-04
    assert renewed.json()["due_date"] == expect_due_after_renew("2026-04-17") == "2026-05-04"
    assert renewed.json()["renew_count"] == 1


def test_renew_rejects_second_attempt_returned_and_missing(client):
    assert client.post("/api/loans/1/renew", headers=at(T0)).status_code == 200
    second = client.post("/api/loans/1/renew", headers=at(T0))
    assert second.status_code == 409 and second.json()["detail"] == "Loan already renewed"

    returned = client.post("/api/loans/3/renew", headers=at(T0))
    assert returned.status_code == 409 and returned.json()["detail"] == "Loan already returned"

    missing = client.post("/api/loans/999/renew", headers=at(T0))
    assert missing.status_code == 404 and missing.json()["detail"] == "Loan not found"


def test_renew_rejects_overdue_and_reserved_loans(client):
    # Loan 2 is 4 days overdue on 2026-03-10.
    overdue = client.post("/api/loans/2/renew", headers=at(T0))
    assert overdue.status_code == 409 and overdue.json()["detail"] == "Overdue loan cannot be renewed"
    assert client.get("/api/loans/2", headers=at(T0)).json()["renew_block_reason"] == "overdue"

    # Fill book 1 (3 copies) with two more active loans, then reserve it for reader 2.
    for reader in (3, 4):
        created = client.post("/api/loans", json={"book_id": 1, "reader_id": reader}, headers=at(T0))
        assert created.status_code == 201, created.text
    assert client.get("/api/books/1", headers=at(T0)).json()["available_copies"] == 0
    res = client.post("/api/books/1/reservations", json={"reader_id": 2}, headers=at(T0))
    assert res.status_code == 201, res.text

    blocked = client.post("/api/loans/1/renew", headers=at(T0))
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "Book is reserved by another reader"
    assert client.get("/api/loans/1", headers=at(T0)).json()["renew_block_reason"] == "reserved"

    # The reservation does not block the holder's own... it blocks every loan of that book.
    loans = client.get("/api/loans", params={"book_id": 1, "status": "active"}, headers=at(T0)).json()["items"]
    for loan in loans:
        assert loan["renewable"] is False and loan["renew_block_reason"] == "reserved"


def test_renew_still_allowed_on_the_due_date(client):
    ok = client.post("/api/loans/1/renew", headers=at("2026-03-11T23:59:59Z"))
    assert ok.status_code == 200, ok.text
    assert ok.json()["due_date"] == "2026-03-25"

    # One second into the next UTC day the same loan would be overdue - checked on a fresh loan.
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 1}, headers=at("2026-03-10T09:00:00Z"))
    assert created.status_code == 201
    loan_id = created.json()["id"]
    late = client.post(f"/api/loans/{loan_id}/renew", headers=at("2026-03-25T00:00:01Z"))
    assert late.status_code == 409 and late.json()["detail"] == "Overdue loan cannot be renewed"
