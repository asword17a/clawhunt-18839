"""LibDesk v1 - legacy single-file FastAPI + sqlite3 lending service.

Existing behaviour (v1): books, readers, loans (borrow / return / list).
Storage is a local SQLite file seeded once from ``data/seed.json``.
Everything lives in this single module and uses synchronous ``sqlite3``.
New requirements (renewals, reservations, fines, import, reminders) are NOT
implemented here; see task.md for the v2 requirement change.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = Path(os.environ.get("LIBRARY_DB") or (BASE_DIR / "data" / "library.db"))
SEED_PATH = Path(os.environ.get("LIBRARY_SEED") or (BASE_DIR / "data" / "seed.json"))
LOAN_DAYS = 14

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id INTEGER PRIMARY KEY,
    isbn TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    author TEXT NOT NULL,
    year INTEGER NOT NULL,
    category TEXT NOT NULL,
    total_copies INTEGER NOT NULL,
    available_copies INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS readers (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    card_no TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY,
    book_id INTEGER NOT NULL REFERENCES books(id),
    reader_id INTEGER NOT NULL REFERENCES readers(id),
    borrowed_on TEXT NOT NULL,
    due_date TEXT NOT NULL,
    returned_on TEXT,
    status TEXT NOT NULL
);
"""


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = connect()
    try:
        conn.executescript(SCHEMA)
        count = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        if count == 0 and SEED_PATH.exists():
            seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
            conn.executemany(
                "INSERT INTO books (id, isbn, title, author, year, category, total_copies, available_copies)"
                " VALUES (:id, :isbn, :title, :author, :year, :category, :total_copies, :available_copies)",
                seed["books"],
            )
            conn.executemany(
                "INSERT INTO readers (id, name, email, card_no) VALUES (:id, :name, :email, :card_no)",
                seed["readers"],
            )
            conn.executemany(
                "INSERT INTO loans (id, book_id, reader_id, borrowed_on, due_date, returned_on, status)"
                " VALUES (:id, :book_id, :reader_id, :borrowed_on, :due_date, :returned_on, :status)",
                seed["loans"],
            )
        conn.commit()
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title="LibDesk (v1)", lifespan=lifespan)


def today() -> str:
    """Legacy v1 clock: server UTC date, no injection header."""
    return datetime.now(timezone.utc).date().isoformat()


def book_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "isbn": row["isbn"],
        "title": row["title"],
        "author": row["author"],
        "year": row["year"],
        "category": row["category"],
        "total_copies": row["total_copies"],
        "available_copies": row["available_copies"],
    }


def reader_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "card_no": row["card_no"],
    }


def loan_out(row: sqlite3.Row) -> dict:
    return {
        "id": row["id"],
        "book_id": row["book_id"],
        "reader_id": row["reader_id"],
        "borrowed_on": row["borrowed_on"],
        "due_date": row["due_date"],
        "returned_on": row["returned_on"],
        "status": row["status"],
    }


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/books")
def list_books(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = None,
):
    conn = connect()
    try:
        where, params = "", []
        if q:
            where = " WHERE LOWER(title) LIKE ? OR LOWER(author) LIKE ? OR isbn LIKE ?"
            like = f"%{q.strip().lower()}%"
            params = [like, like, f"%{q.strip()}%"]
        total = conn.execute(f"SELECT COUNT(*) FROM books{where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM books{where} ORDER BY id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return {"total": total, "limit": limit, "offset": offset, "items": [book_out(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/books/{book_id}")
def get_book(book_id: int):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Book not found")
        return book_out(row)
    finally:
        conn.close()


@app.get("/api/readers")
def list_readers(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    conn = connect()
    try:
        total = conn.execute("SELECT COUNT(*) FROM readers").fetchone()[0]
        rows = conn.execute(
            "SELECT * FROM readers ORDER BY id ASC LIMIT ? OFFSET ?", (limit, offset)
        ).fetchall()
        return {"total": total, "limit": limit, "offset": offset, "items": [reader_out(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/readers/{reader_id}")
def get_reader(reader_id: int):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM readers WHERE id = ?", (reader_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Reader not found")
        return reader_out(row)
    finally:
        conn.close()


@app.get("/api/loans")
def list_loans(
    status: str | None = None,
    reader_id: int | None = None,
    book_id: int | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    if status is not None and status not in ("active", "returned"):
        raise HTTPException(status_code=422, detail="status must be 'active' or 'returned'")
    conn = connect()
    try:
        clauses, params = [], []
        if status is not None:
            clauses.append("status = ?")
            params.append(status)
        if reader_id is not None:
            clauses.append("reader_id = ?")
            params.append(reader_id)
        if book_id is not None:
            clauses.append("book_id = ?")
            params.append(book_id)
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        total = conn.execute(f"SELECT COUNT(*) FROM loans{where}", params).fetchone()[0]
        rows = conn.execute(
            f"SELECT * FROM loans{where} ORDER BY id ASC LIMIT ? OFFSET ?",
            [*params, limit, offset],
        ).fetchall()
        return {"total": total, "limit": limit, "offset": offset, "items": [loan_out(r) for r in rows]}
    finally:
        conn.close()


@app.get("/api/loans/{loan_id}")
def get_loan(loan_id: int):
    conn = connect()
    try:
        row = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Loan not found")
        return loan_out(row)
    finally:
        conn.close()


@app.post("/api/loans", status_code=201)
def create_loan(payload: dict):
    book_id = payload.get("book_id")
    reader_id = payload.get("reader_id")
    if not isinstance(book_id, int) or not isinstance(reader_id, int):
        raise HTTPException(status_code=422, detail="book_id and reader_id must be integers")
    conn = connect()
    try:
        book = conn.execute("SELECT * FROM books WHERE id = ?", (book_id,)).fetchone()
        if book is None:
            raise HTTPException(status_code=404, detail="Book not found")
        reader = conn.execute("SELECT * FROM readers WHERE id = ?", (reader_id,)).fetchone()
        if reader is None:
            raise HTTPException(status_code=404, detail="Reader not found")
        if book["available_copies"] <= 0:
            raise HTTPException(status_code=409, detail="No copies available")
        borrowed = today()
        due = (datetime.strptime(borrowed, "%Y-%m-%d").date() + timedelta(days=LOAN_DAYS)).isoformat()
        cur = conn.execute(
            "INSERT INTO loans (book_id, reader_id, borrowed_on, due_date, status) VALUES (?, ?, ?, ?, 'active')",
            (book_id, reader_id, borrowed, due),
        )
        conn.execute("UPDATE books SET available_copies = available_copies - 1 WHERE id = ?", (book_id,))
        conn.commit()
        row = conn.execute("SELECT * FROM loans WHERE id = ?", (cur.lastrowid,)).fetchone()
        return loan_out(row)
    finally:
        conn.close()


@app.post("/api/loans/{loan_id}/return")
def return_loan(loan_id: int):
    conn = connect()
    try:
        loan = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
        if loan is None:
            raise HTTPException(status_code=404, detail="Loan not found")
        if loan["status"] != "active":
            raise HTTPException(status_code=409, detail="Loan already returned")
        conn.execute(
            "UPDATE loans SET status = 'returned', returned_on = ? WHERE id = ?", (today(), loan_id)
        )
        conn.execute("UPDATE books SET available_copies = available_copies + 1 WHERE id = ?", (loan["book_id"],))
        conn.commit()
        row = conn.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
        return loan_out(row)
    finally:
        conn.close()
