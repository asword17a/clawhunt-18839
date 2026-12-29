"""AC7: R5 due-soon / overdue reminders (segments, sorting, filters, pages)."""
from helpers import T0, at


def test_reminders_segments_and_sorting(client):
    page = client.get("/api/reminders", headers=at(T0)).json()
    assert page["total"] == 2 and page["page"] == 1 and page["page_size"] == 20
    items = page["items"]
    # Sorted by due_date ascending: overdue first, then due soon.
    assert [(i["loan_id"], i["segment"], i["due_date"], i["days_until_due"]) for i in items] == [
        (2, "overdue", "2026-03-06", -4),
        (1, "due_soon", "2026-03-11", 1),
    ]
    assert items[0]["book_id"] == 3 and items[0]["reader_id"] == 2
    assert items[0]["book_title"] == "Introduction to Algorithms"
    assert items[0]["reader_name"] == "Bruno Silva"
    assert items[1]["book_id"] == 1 and items[1]["renew_count"] == 0

    only_overdue = client.get("/api/reminders", params={"segment": "overdue"}, headers=at(T0)).json()
    assert [i["loan_id"] for i in only_overdue["items"]] == [2]
    only_soon = client.get("/api/reminders", params={"segment": "due_soon"}, headers=at(T0)).json()
    assert [i["loan_id"] for i in only_soon["items"]] == [1]
    assert client.get("/api/reminders", params={"segment": "late"}, headers=at(T0)).status_code == 422

    # A loan due today (borrow 2026-02-24 -> due 2026-03-10) joins as due_soon with 0 days.
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 3}, headers=at("2026-02-24T10:00:00Z"))
    assert created.status_code == 201, created.text
    new_id = created.json()["id"]
    assert created.json()["due_date"] == "2026-03-10"

    merged = client.get("/api/reminders", headers=at(T0)).json()
    assert [(i["loan_id"], i["segment"], i["days_until_due"]) for i in merged["items"]] == [
        (2, "overdue", -4),
        (new_id, "due_soon", 0),
        (1, "due_soon", 1),
    ]


def test_reminders_filters_pagination_and_bounds(client):
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 3}, headers=at("2026-02-24T10:00:00Z"))
    assert created.status_code == 201
    new_id = created.json()["id"]

    combined = client.get("/api/reminders", headers=at(T0)).json()
    assert combined["total"] == 3
    assert [i["loan_id"] for i in combined["items"]] == [2, new_id, 1]

    page1 = client.get("/api/reminders", params={"page": 1, "page_size": 2}, headers=at(T0)).json()
    assert page1["total"] == 3 and [i["loan_id"] for i in page1["items"]] == [2, new_id]
    page2 = client.get("/api/reminders", params={"page": 2, "page_size": 2}, headers=at(T0)).json()
    assert page2["total"] == 3 and [i["loan_id"] for i in page2["items"]] == [1]

    by_reader = client.get("/api/reminders", params={"reader_id": 1}, headers=at(T0)).json()
    assert by_reader["total"] == 1 and by_reader["items"][0]["loan_id"] == 1
    by_book = client.get("/api/reminders", params={"book_id": 2}, headers=at(T0)).json()
    assert by_book["total"] == 1 and by_book["items"][0]["loan_id"] == new_id
    assert client.get("/api/reminders", params={"reader_id": 4}, headers=at(T0)).json()["total"] == 0

    sec = client.get(
        "/api/reminders", params={"segment": "overdue", "reader_id": 1}, headers=at(T0)
    ).json()
    assert sec["total"] == 0

    for bad in ({"page": 0}, {"page_size": 0}, {"page_size": 101}):
        assert client.get("/api/reminders", params=bad, headers=at(T0)).status_code == 422
