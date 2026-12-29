"""AC4: R2 reservations, FIFO queue, 24h holds, expiry cascade, cancel."""
from helpers import T0, at, expect_due_after_borrow


def test_reservation_requires_no_copies_and_no_duplicates(client):
    available = client.post("/api/books/1/reservations", json={"reader_id": 2}, headers=at(T0))
    assert available.status_code == 409 and available.json()["detail"] == "Copies are available"

    ok = client.post("/api/books/3/reservations", json={"reader_id": 1}, headers=at(T0))
    assert ok.status_code == 201, ok.text
    res = ok.json()
    assert res["book_id"] == 3 and res["reader_id"] == 1
    assert res["status"] == "waiting" and res["position"] == 1
    assert res["created_at"] == T0 and res["ready_at"] is None and res["expires_at"] is None

    dup = client.post("/api/books/3/reservations", json={"reader_id": 1}, headers=at(T0))
    assert dup.status_code == 409
    assert dup.json()["detail"] == "Reader already has an active reservation for this book"

    assert client.post("/api/books/999/reservations", json={"reader_id": 1}, headers=at(T0)).status_code == 404
    assert client.post("/api/books/3/reservations", json={"reader_id": 999}, headers=at(T0)).status_code == 404

    queue = client.get("/api/books/3/reservations", headers=at(T0)).json()
    assert queue["total"] == 1 and queue["items"][0]["id"] == res["id"]


def test_queue_positions_follow_fifo_and_cancel_releases(client):
    ids = {}
    for reader in (1, 2, 3):
        res = client.post("/api/books/6/reservations", json={"reader_id": reader}, headers=at(T0))
        assert res.status_code == 201, res.text
        ids[reader] = res.json()["id"]
        assert res.json()["position"] == reader

    queue = client.get("/api/books/6/reservations", headers=at(T0)).json()
    assert [(i["reader_id"], i["position"], i["status"]) for i in queue["items"]] == [
        (1, 1, "waiting"),
        (2, 2, "waiting"),
        (3, 3, "waiting"),
    ]

    cancelled = client.delete(f"/api/reservations/{ids[2]}", headers=at(T0))
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled" and cancelled.json()["position"] is None

    queue = client.get("/api/books/6/reservations", headers=at(T0)).json()
    assert [(i["reader_id"], i["position"]) for i in queue["items"]] == [(1, 1), (3, 2)]

    again = client.delete(f"/api/reservations/{ids[2]}", headers=at(T0))
    assert again.status_code == 409 and again.json()["detail"] == "Reservation is not active"
    assert client.delete("/api/reservations/9999", headers=at(T0)).status_code == 404

    by_reader = client.get("/api/readers/2/reservations", headers=at(T0)).json()
    assert by_reader["total"] == 1 and by_reader["items"][0]["status"] == "cancelled"


def test_return_holds_copy_for_queue_head(client):
    first = client.post("/api/books/6/reservations", json={"reader_id": 1}, headers=at(T0)).json()
    second = client.post("/api/books/6/reservations", json={"reader_id": 2}, headers=at(T0)).json()
    assert (first["position"], second["position"]) == (1, 2)

    returned = client.post("/api/loans/4/return", headers=at(T0))
    assert returned.status_code == 200, returned.text
    assert returned.json()["status"] == "returned" and returned.json().get("fine") is None

    queue = client.get("/api/books/6/reservations", headers=at(T0)).json()
    assert [(i["reader_id"], i["status"], i["position"]) for i in queue["items"]] == [
        (1, "ready", 1),
        (2, "waiting", 2),
    ]
    ready = queue["items"][0]
    assert ready["ready_at"] == T0 and ready["expires_at"] == "2026-03-11T09:00:00Z"

    # The returned copy is held for reader 1, so it is not available to others.
    assert client.get("/api/books/6", headers=at(T0)).json()["available_copies"] == 0
    blocked = client.post("/api/loans", json={"book_id": 6, "reader_id": 3}, headers=at(T0))
    assert blocked.status_code == 409 and blocked.json()["detail"] == "No copies available"


def test_hold_expiry_cascades_to_next_reader(client):
    client.post("/api/books/6/reservations", json={"reader_id": 1}, headers=at(T0))
    client.post("/api/books/6/reservations", json={"reader_id": 2}, headers=at(T0))
    client.post("/api/loans/4/return", headers=at(T0))

    before = client.get("/api/books/6/reservations", headers=at("2026-03-11T08:59:59Z")).json()
    assert [(i["reader_id"], i["status"]) for i in before["items"]] == [(1, "ready"), (2, "waiting")]

    after = client.get("/api/books/6/reservations", headers=at("2026-03-11T09:00:01Z")).json()
    assert [(i["reader_id"], i["status"], i["position"]) for i in after["items"]] == [(2, "ready", 1)]
    assert after["items"][0]["ready_at"] == "2026-03-11T09:00:00Z"
    assert after["items"][0]["expires_at"] == "2026-03-12T09:00:00Z"

    # Reader 1's hold is expired and stays expired in history.
    history = client.get("/api/readers/1/reservations", headers=at("2026-03-11T09:00:01Z")).json()
    assert history["items"][0]["status"] == "expired" and history["items"][0]["position"] is None

    # Nobody picks up: after the second window the copy is free again.
    freed = client.get("/api/books/6", headers=at("2026-03-12T09:00:01Z")).json()
    assert freed["available_copies"] == 1
    empty = client.get("/api/books/6/reservations", headers=at("2026-03-12T09:00:01Z")).json()
    assert empty["total"] == 0


def test_ready_reader_borrows_and_cancel_releases_hold(client):
    client.post("/api/books/6/reservations", json={"reader_id": 1}, headers=at(T0))
    second = client.post("/api/books/6/reservations", json={"reader_id": 2}, headers=at(T0)).json()
    client.post("/api/loans/4/return", headers=at(T0))

    # Reader 2 is only waiting and cannot jump the queue.
    early = client.post("/api/loans", json={"book_id": 6, "reader_id": 2}, headers=at(T0))
    assert early.status_code == 409 and early.json()["detail"] == "No copies available"

    borrowed = client.post("/api/loans", json={"book_id": 6, "reader_id": 1}, headers=at(T0))
    assert borrowed.status_code == 201, borrowed.text
    loan = borrowed.json()
    assert loan["borrowed_on"] == "2026-03-10"
    assert loan["due_date"] == expect_due_after_borrow("2026-03-10") == "2026-03-24"

    queue = client.get("/api/books/6/reservations", headers=at(T0)).json()
    assert [(i["reader_id"], i["status"], i["position"]) for i in queue["items"]] == [(2, "waiting", 1)]
    assert client.get("/api/books/6", headers=at(T0)).json()["available_copies"] == 0

    # Returning the copy immediately promotes reader 2 to a 24h hold.
    back = client.post(f"/api/loans/{loan['id']}/return", headers=at("2026-03-10T09:30:00Z"))
    assert back.status_code == 200, back.text
    promoted = client.get("/api/books/6/reservations", headers=at("2026-03-10T09:30:00Z")).json()
    assert promoted["items"][0]["id"] == second["id"]
    assert promoted["items"][0]["status"] == "ready" and promoted["items"][0]["position"] == 1
    assert promoted["items"][0]["expires_at"] == "2026-03-11T09:30:00Z"

    # Cancelling a ready hold hands the copy to the next waiting reader at once.
    third = client.post("/api/books/6/reservations", json={"reader_id": 3}, headers=at("2026-03-10T09:31:00Z")).json()
    assert third["position"] == 2
    cancelled = client.delete(f"/api/reservations/{second['id']}", headers=at("2026-03-10T09:32:00Z"))
    assert cancelled.status_code == 200
    after = client.get("/api/books/6/reservations", headers=at("2026-03-10T09:32:00Z")).json()
    assert [(i["reader_id"], i["status"], i["position"]) for i in after["items"]] == [(3, "ready", 1)]
    assert after["items"][0]["expires_at"] == "2026-03-11T09:32:00Z"
