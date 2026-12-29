"""AC1: the v1 HTTP contract (books / readers / loans) keeps working."""
from helpers import BOOK_FIELDS, LOAN_FIELDS, READER_FIELDS, T0, at, expect_due_after_borrow


def test_health_books_listing_and_pagination(client):
    assert client.get("/api/health").json() == {"status": "ok"}

    page = client.get("/api/books", headers=at(T0)).json()
    assert page["total"] == 6 and page["limit"] == 50 and page["offset"] == 0
    ids = [b["id"] for b in page["items"]]
    assert ids == [1, 2, 3, 4, 5, 6]
    for book in page["items"]:
        for field in BOOK_FIELDS:
            assert field in book, f"missing book field {field}: {book}"
    first = page["items"][0]
    assert first["title"] == "Clean Code" and first["available_copies"] == 2 and first["total_copies"] == 3
    assert page["items"][2]["available_copies"] == 0  # book 3 is fully lent out
    assert page["items"][5]["available_copies"] == 0  # book 6 is fully lent out

    sliced = client.get("/api/books", params={"limit": 2, "offset": 1}).json()
    assert sliced["total"] == 6 and [b["id"] for b in sliced["items"]] == [2, 3]

    found = client.get("/api/books", params={"q": "clean"}).json()
    assert found["total"] == 1 and found["items"][0]["id"] == 1

    for bad in ({"limit": 0}, {"limit": 101}, {"offset": -1}):
        assert client.get("/api/books", params=bad).status_code == 422


def test_book_reader_loan_detail_and_404s(client):
    book = client.get("/api/books/1").json()
    assert book["isbn"] == "9780132350884" and book["available_copies"] == 2
    missing = client.get("/api/books/999")
    assert missing.status_code == 404 and missing.json()["detail"] == "Book not found"

    readers = client.get("/api/readers").json()
    assert readers["total"] == 4 and [r["name"] for r in readers["items"]][0] == "Alice Chen"
    for field in READER_FIELDS:
        assert field in readers["items"][0]
    missing = client.get("/api/readers/999")
    assert missing.status_code == 404 and missing.json()["detail"] == "Reader not found"

    loan = client.get("/api/loans/1", headers=at(T0)).json()
    for field in LOAN_FIELDS:
        assert field in loan
    assert loan["book_id"] == 1 and loan["reader_id"] == 1 and loan["due_date"] == "2026-03-11"
    assert loan["status"] == "active" and loan["returned_on"] is None
    missing = client.get("/api/loans/999")
    assert missing.status_code == 404 and missing.json()["detail"] == "Loan not found"


def test_loans_listing_filters_and_validation(client):
    all_loans = client.get("/api/loans", headers=at(T0)).json()
    assert all_loans["total"] == 4 and [l["id"] for l in all_loans["items"]] == [1, 2, 3, 4]

    returned = client.get("/api/loans", params={"status": "returned"}, headers=at(T0)).json()
    assert returned["total"] == 1 and returned["items"][0]["id"] == 3
    assert returned["items"][0]["returned_on"] == "2026-02-14"

    by_reader = client.get("/api/loans", params={"reader_id": 2}, headers=at(T0)).json()
    assert [l["id"] for l in by_reader["items"]] == [2]

    by_book = client.get("/api/loans", params={"book_id": 6}, headers=at(T0)).json()
    assert [l["id"] for l in by_book["items"]] == [4]

    combined = client.get("/api/loans", params={"status": "active", "book_id": 1}, headers=at(T0)).json()
    assert combined["total"] == 1 and combined["items"][0]["id"] == 1

    sliced = client.get("/api/loans", params={"limit": 1, "offset": 1}, headers=at(T0)).json()
    assert sliced["total"] == 4 and [l["id"] for l in sliced["items"]] == [2]

    assert client.get("/api/loans", params={"status": "bogus"}, headers=at(T0)).status_code == 422
    assert client.get("/api/loans", params={"limit": 0}).status_code == 422


def test_borrow_and_return_round_trip(client):
    created = client.post("/api/loans", json={"book_id": 2, "reader_id": 1}, headers=at(T0))
    assert created.status_code == 201, created.text
    loan = created.json()
    assert loan["book_id"] == 2 and loan["reader_id"] == 1
    assert loan["borrowed_on"] == "2026-03-10"
    assert loan["due_date"] == expect_due_after_borrow("2026-03-10") == "2026-03-24"
    assert loan["status"] == "active" and loan["returned_on"] is None
    assert loan.get("renew_count", 0) == 0

    after = client.get("/api/books/2", headers=at(T0)).json()
    assert after["available_copies"] == 1

    returned = client.post(f"/api/loans/{loan['id']}/return", headers=at("2026-03-12T10:00:00Z"))
    assert returned.status_code == 200, returned.text
    body = returned.json()
    assert body["status"] == "returned" and body["returned_on"] == "2026-03-12"
    assert body.get("fine") is None

    restored = client.get("/api/books/2", headers=at(T0)).json()
    assert restored["available_copies"] == 2


def test_borrow_conflicts_and_validation(client):
    missing_book = client.post("/api/loans", json={"book_id": 999, "reader_id": 1}, headers=at(T0))
    assert missing_book.status_code == 404 and missing_book.json()["detail"] == "Book not found"

    missing_reader = client.post("/api/loans", json={"book_id": 1, "reader_id": 999}, headers=at(T0))
    assert missing_reader.status_code == 404 and missing_reader.json()["detail"] == "Reader not found"

    no_copies = client.post("/api/loans", json={"book_id": 3, "reader_id": 1}, headers=at(T0))
    assert no_copies.status_code == 409 and no_copies.json()["detail"] == "No copies available"

    invalid = client.post("/api/loans", json={"book_id": "not-an-int"}, headers=at(T0))
    assert invalid.status_code == 422

    again = client.post("/api/loans/3/return", headers=at(T0))
    assert again.status_code == 409 and again.json()["detail"] == "Loan already returned"
