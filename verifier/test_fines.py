"""AC5: R3 fines (per-day, cap, settlement on return, block, pay, renew base)."""
from helpers import T0, at, expect_fine


def test_return_overdue_creates_fine_settled_at_return(client):
    late_days = 4  # due 2026-03-06, returned 2026-03-10
    returned = client.post("/api/loans/2/return", headers=at(T0))
    assert returned.status_code == 200, returned.text
    body = returned.json()
    assert body["status"] == "returned" and body["returned_on"] == "2026-03-10"
    fine = body["fine"]
    assert fine is not None
    assert fine["loan_id"] == 2 and fine["reader_id"] == 2
    assert fine["amount_cents"] == expect_fine(late_days) == 200
    assert fine["days_overdue"] == late_days and fine["status"] == "unpaid"
    assert fine["created_at"] == T0 and fine["paid_at"] is None

    listed = client.get("/api/fines", params={"loan_id": 2}, headers=at(T0)).json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == fine["id"]
    assert listed["items"][0]["amount_cents"] == 200

    unpaid = client.get("/api/fines", params={"reader_id": 2, "status": "unpaid"}, headers=at(T0)).json()
    assert unpaid["total"] == 1
    assert client.get("/api/fines", params={"status": "bogus"}, headers=at(T0)).status_code == 422


def test_fine_is_capped_per_loan(client):
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 3}, headers=at("2026-01-02T10:00:00Z"))
    assert created.status_code == 201, created.text
    loan = created.json()
    assert loan["due_date"] == "2026-01-16"

    returned = client.post(f"/api/loans/{loan['id']}/return", headers=at(T0))
    assert returned.status_code == 200, returned.text
    fine = returned.json()["fine"]
    assert fine["days_overdue"] == 53
    assert fine["amount_cents"] == expect_fine(53) == 1500


def test_unpaid_fine_blocks_borrowing_until_paid(client):
    returned = client.post("/api/loans/2/return", headers=at(T0)).json()
    fine_id = returned["fine"]["id"]

    blocked = client.post("/api/loans", json={"book_id": 2, "reader_id": 2}, headers=at(T0))
    assert blocked.status_code == 409 and blocked.json()["detail"] == "Reader has unpaid fines"

    paid = client.post(f"/api/fines/{fine_id}/pay", headers=at("2026-03-10T09:05:00Z"))
    assert paid.status_code == 200, paid.text
    assert paid.json()["status"] == "paid" and paid.json()["paid_at"] == "2026-03-10T09:05:00Z"

    again = client.post(f"/api/fines/{fine_id}/pay", headers=at(T0))
    assert again.status_code == 409 and again.json()["detail"] == "Fine already paid"
    assert client.post("/api/fines/9999/pay", headers=at(T0)).status_code == 404

    ok = client.post("/api/loans", json={"book_id": 2, "reader_id": 2}, headers=at(T0))
    assert ok.status_code == 201, ok.text


def test_later_fine_uses_renewed_due_date_as_base(client):
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 3}, headers=at("2026-03-02T10:00:00Z"))
    assert created.status_code == 201, created.text
    loan = created.json()
    assert loan["due_date"] == "2026-03-16"

    renewed = client.post(f"/api/loans/{loan['id']}/renew", headers=at("2026-03-15T10:00:00Z"))
    assert renewed.status_code == 200, renewed.text
    assert renewed.json()["due_date"] == "2026-03-30"

    returned = client.post(f"/api/loans/{loan['id']}/return", headers=at("2026-04-02T10:00:00Z"))
    assert returned.status_code == 200, returned.text
    fine = returned.json()["fine"]
    # 2026-04-02 - 2026-03-30 = 3 days (old due date would have been 17 days).
    assert fine["days_overdue"] == 3
    assert fine["amount_cents"] == expect_fine(3) == 150
