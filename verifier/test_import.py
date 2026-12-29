"""AC6: R4 bulk CSV import (all-or-nothing, line-level error report)."""
from helpers import T0, at, err_pairs

HEADER = "isbn,title,author,year,category,total_copies"


def test_import_valid_csv_inserts_all_rows(client):
    csv_text = "\n".join(
        [
            HEADER,
            "978-1-000000-01-6,Designing Data-Intensive Applications,Martin Kleppmann,2017,distributed,2",
            "9781000000023,Refactoring,Martin Fowler,2018,programming,1",
        ]
    )
    resp = client.post("/api/books/import", json={"csv_text": csv_text}, headers=at(T0))
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["imported"] == 2
    first, second = body["books"]
    assert first["id"] == 7 and second["id"] == 8
    assert first["isbn"] == "9781000000016"  # hyphens stripped
    assert first["title"] == "Designing Data-Intensive Applications"
    assert first["author"] == "Martin Kleppmann" and first["year"] == 2017
    assert first["category"] == "distributed" and first["total_copies"] == 2
    assert first["available_copies"] == 2
    assert second["isbn"] == "9781000000023" and second["available_copies"] == 1

    assert client.get("/api/books", headers=at(T0)).json()["total"] == 8
    detail = client.get("/api/books/7", headers=at(T0)).json()
    assert detail["isbn"] == "9781000000016" and detail["available_copies"] == 2
    # A freshly imported book is immediately borrowable.
    loan = client.post("/api/loans", json={"book_id": 7, "reader_id": 1}, headers=at(T0))
    assert loan.status_code == 201, loan.text


def test_import_reports_all_row_errors_and_inserts_nothing(client):
    csv_text = "\n".join(
        [
            HEADER,
            "9781000000010,Bad Checksum,Author One,2020,programming,1",
            "9781000000030,Bad Year And Copies,Author Two,1800,programming,0",
            "9781000000047,,,2020,programming,1",
            "9781000000054,Too Few Columns,Author Three",
            "9781000000016,First Valid Row,Author Four,2020,programming,1",
            "9781000000016,Duplicate In File,Author Five,2021,design,2",
            "9780132350884,Already In Library,Author Six,2008,programming,1",
        ]
    )
    resp = client.post("/api/books/import", json={"csv_text": csv_text}, headers=at(T0))
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["imported"] == 0
    expected = [
        (2, "isbn", "isbn_checksum"),
        (3, "total_copies", "copies_range"),
        (3, "year", "year_range"),
        (4, "author", "required"),
        (4, "title", "required"),
        (5, "row", "column_count"),
        (7, "isbn", "duplicate_isbn"),
        (8, "isbn", "duplicate_isbn"),
    ]
    assert err_pairs(body["errors"]) == expected
    for item in body["errors"]:
        assert item["message"]

    # All-or-nothing: even the valid rows (line 6) were not inserted.
    assert client.get("/api/books", headers=at(T0)).json()["total"] == 6


def test_import_header_errors_and_recovery_after_failures(client):
    bad_header = client.post(
        "/api/books/import", json={"csv_text": "isbn,title,author,year,category\nx"}, headers=at(T0)
    )
    assert bad_header.status_code == 422
    assert err_pairs(bad_header.json()["errors"]) == [(1, "header", "invalid_header")]

    empty = client.post("/api/books/import", json={"csv_text": "   \n  "}, headers=at(T0))
    assert empty.status_code == 422
    assert err_pairs(empty.json()["errors"]) == [(1, "csv", "empty_csv")]

    duplicate = client.post(
        "/api/books/import",
        json={"csv_text": HEADER + "\n9780132350884,Clean Code Again,Someone,2008,programming,1"},
        headers=at(T0),
    )
    assert duplicate.status_code == 422
    assert err_pairs(duplicate.json()["errors"]) == [(2, "isbn", "duplicate_isbn")]
    assert client.get("/api/books", headers=at(T0)).json()["total"] == 6

    # Blank lines are ignored and a corrected file imports normally.
    good = client.post(
        "/api/books/import",
        json={"csv_text": HEADER + "\n\n9781000000030,Refactoring Patterns,Catalog Team,2022,patterns,3\n\n"},
        headers=at(T0),
    )
    assert good.status_code == 201, good.text
    assert good.json()["imported"] == 1
    assert good.json()["books"][0]["id"] == 7
    assert client.get("/api/books", headers=at(T0)).json()["total"] == 7
