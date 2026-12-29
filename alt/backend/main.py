"""LibDesk v2 - independent alternative implementation (raw aiosqlite + SQL).

Written from task.md only, without sharing code with solution/backend:
- same public HTTP contract and business rules;
- keeps the legacy v1 tables (books / readers / loans) readable in place;
- stores renewals, reservation holds and fines in its own tables
  (alt_renewals / alt_holds / alt_fines) instead of altering the loans table.
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import aiosqlite
from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

BASE = Path(__file__).resolve().parent
DB = os.environ.get("LIBRARY_DB") or str(BASE / "data" / "library.db")
SEED = os.environ.get("LIBRARY_SEED") or str(BASE / "data" / "seed.json")

LOAN_DAYS = 14
RENEW_DAYS = 14
HOLD_HOURS = 24
FINE_PER_DAY = 50
FINE_MAX = 1500
HOLIDAYS = {(1, 1), (5, 1), (10, 1)}
IMPORT_HEADER = ["isbn", "title", "author", "year", "category", "total_copies"]

DDL = """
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
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    borrowed_on TEXT NOT NULL,
    due_date TEXT NOT NULL,
    returned_on TEXT,
    status TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alt_renewals (
    loan_id INTEGER PRIMARY KEY,
    renewed_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS alt_holds (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id INTEGER NOT NULL,
    reader_id INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    ready_at TEXT,
    expires_at TEXT
);
CREATE TABLE IF NOT EXISTS alt_fines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    loan_id INTEGER NOT NULL UNIQUE,
    reader_id INTEGER NOT NULL,
    amount_cents INTEGER NOT NULL,
    days_overdue INTEGER NOT NULL,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    paid_at TEXT
);
"""

WRITE_LOCK = asyncio.Lock()


def stamp(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def un_stamp(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def instant(request: Request) -> datetime:
    raw = request.headers.get("x-library-now")
    if not raw:
        return datetime.now(timezone.utc)
    txt = raw.strip()
    if txt.endswith(("Z", "z")):
        txt = txt[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(txt)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Invalid X-Library-Now header") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def closed(day: date) -> bool:
    return day.weekday() in (5, 6) or (day.month, day.day) in HOLIDAYS


def next_open(day: date) -> date:
    while closed(day):
        day += timedelta(days=1)
    return day


def add_borrow_days(day: date) -> date:
    return next_open(day + timedelta(days=LOAN_DAYS))


def add_renew_days(day: date) -> date:
    return next_open(day + timedelta(days=RENEW_DAYS))


def fee_for(days_late: int) -> int:
    return min(days_late * FINE_PER_DAY, FINE_MAX) if days_late > 0 else 0


async def connect() -> aiosqlite.Connection:
    db = await aiosqlite.connect(DB, timeout=30)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA foreign_keys=ON")
    await db.execute("PRAGMA busy_timeout=30000")
    return db


async def fetchall(db, sql, args=()):
    cursor = await db.execute(sql, args)
    return await cursor.fetchall()


async def fetchone(db, sql, args=()):
    cursor = await db.execute(sql, args)
    return await cursor.fetchone()


async def init_storage() -> None:
    Path(DB).parent.mkdir(parents=True, exist_ok=True)
    db = await connect()
    try:
        await db.executescript(DDL)
        count = (await fetchone(db, "SELECT COUNT(*) AS n FROM books"))["n"]
        if count == 0 and Path(SEED).exists():
            seed = json.loads(Path(SEED).read_text(encoding="utf-8"))
            for book in seed["books"]:
                await db.execute(
                    "INSERT INTO books (id, isbn, title, author, year, category, total_copies, available_copies)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (book["id"], book["isbn"], book["title"], book["author"], book["year"],
                     book["category"], book["total_copies"], book["available_copies"]),
                )
            for reader in seed["readers"]:
                await db.execute(
                    "INSERT INTO readers (id, name, email, card_no) VALUES (?, ?, ?, ?)",
                    (reader["id"], reader["name"], reader["email"], reader["card_no"]),
                )
            for loan in seed["loans"]:
                await db.execute(
                    "INSERT INTO loans (id, book_id, reader_id, borrowed_on, due_date, returned_on, status)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (loan["id"], loan["book_id"], loan["reader_id"], loan["borrowed_on"],
                     loan["due_date"], loan["returned_on"], loan["status"]),
                )
        await db.commit()
    finally:
        await db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_storage()
    yield


app = FastAPI(title="LibDesk alternative implementation", lifespan=lifespan)


class LoanIn(BaseModel):
    book_id: int
    reader_id: int


class HoldIn(BaseModel):
    reader_id: int


class CsvIn(BaseModel):
    csv_text: str


async def free_copies(db, book_id: int, total: int) -> int:
    loans = (await fetchone(db, "SELECT COUNT(*) AS n FROM loans WHERE book_id=? AND status='active'", (book_id,)))["n"]
    holds = (await fetchone(db, "SELECT COUNT(*) AS n FROM alt_holds WHERE book_id=? AND status='ready'", (book_id,)))["n"]
    return max(0, total - loans - holds)


async def lift_next(db, book_id: int, base: datetime) -> bool:
    book = await fetchone(db, "SELECT total_copies FROM books WHERE id=?", (book_id,))
    if book is None or await free_copies(db, book_id, book["total_copies"]) <= 0:
        return False
    nxt = await fetchone(
        db, "SELECT id FROM alt_holds WHERE book_id=? AND status='waiting' ORDER BY id LIMIT 1", (book_id,)
    )
    if nxt is None:
        return False
    await db.execute(
        "UPDATE alt_holds SET status='ready', ready_at=?, expires_at=? WHERE id=?",
        (stamp(base), stamp(base + timedelta(hours=HOLD_HOURS)), nxt["id"]),
    )
    return True


async def lift_all(db, book_id: int, base: datetime) -> None:
    for _ in range(1000):
        if not await lift_next(db, book_id, base):
            return


async def sweep(db, now: datetime) -> None:
    now_text = stamp(now)
    while True:
        row = await fetchone(
            db,
            "SELECT id, book_id, expires_at FROM alt_holds WHERE status='ready' AND expires_at <= ?"
            " ORDER BY expires_at, id LIMIT 1",
            (now_text,),
        )
        if row is None:
            return
        base = un_stamp(row["expires_at"])
        await db.execute("UPDATE alt_holds SET status='expired' WHERE id=?", (row["id"],))
        await lift_next(db, row["book_id"], base)


def book_json(row, free: int) -> dict:
    return {
        "id": row["id"], "isbn": row["isbn"], "title": row["title"], "author": row["author"],
        "year": row["year"], "category": row["category"], "total_copies": row["total_copies"],
        "available_copies": free,
    }


def reader_json(row) -> dict:
    return {"id": row["id"], "name": row["name"], "email": row["email"], "card_no": row["card_no"]}


async def renew_count(db, loan_id: int) -> int:
    row = await fetchone(db, "SELECT COUNT(*) AS n FROM alt_renewals WHERE loan_id=?", (loan_id,))
    return row["n"]


async def reserved_by_others(db, book_id: int, reader_id: int) -> bool:
    row = await fetchone(
        db,
        "SELECT COUNT(*) AS n FROM alt_holds WHERE book_id=? AND status IN ('waiting','ready') AND reader_id != ?",
        (book_id, reader_id),
    )
    return row["n"] > 0


def loan_json(loan, renewals: int, blocked: str | None) -> dict:
    return {
        "id": loan["id"], "book_id": loan["book_id"], "reader_id": loan["reader_id"],
        "borrowed_on": loan["borrowed_on"], "due_date": loan["due_date"],
        "returned_on": loan["returned_on"], "status": loan["status"], "renew_count": renewals,
        "renewable": blocked is None, "renew_block_reason": blocked,
    }


def block_reason(loan, renewals: int, today: date, reserved: bool) -> str | None:
    if loan["status"] != "active":
        return "returned"
    if renewals >= 1:
        return "already_renewed"
    if today > date.fromisoformat(loan["due_date"]):
        return "overdue"
    if reserved:
        return "reserved"
    return None


def fine_json(row) -> dict:
    return {
        "id": row["id"], "loan_id": row["loan_id"], "reader_id": row["reader_id"],
        "amount_cents": row["amount_cents"], "days_overdue": row["days_overdue"],
        "status": row["status"], "created_at": row["created_at"], "paid_at": row["paid_at"],
    }


def hold_json(row, position) -> dict:
    return {
        "id": row["id"], "book_id": row["book_id"], "reader_id": row["reader_id"],
        "status": row["status"], "position": position, "created_at": row["created_at"],
        "ready_at": row["ready_at"], "expires_at": row["expires_at"],
    }


async def positions_map(db, book_id: int) -> dict[int, int]:
    rows = await fetchall(
        db, "SELECT id FROM alt_holds WHERE book_id=? AND status IN ('waiting','ready') ORDER BY id", (book_id,)
    )
    return {row["id"]: idx + 1 for idx, row in enumerate(rows)}


@app.get("/api/health")
async def health():
    return {"status": "ok"}


@app.get("/api/books")
async def books(
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = None,
):
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        where, args = "", []
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            where = " WHERE LOWER(title) LIKE ? OR LOWER(author) LIKE ? OR isbn LIKE ?"
            args = [like, like, f"%{q.strip()}%"]
        total = (await fetchone(db, f"SELECT COUNT(*) AS n FROM books{where}", args))["n"]
        rows = await fetchall(db, f"SELECT * FROM books{where} ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset))
        items = [book_json(r, await free_copies(db, r["id"], r["total_copies"])) for r in rows]
        await db.commit()
        return {"total": total, "limit": limit, "offset": offset, "items": items}
    finally:
        await db.close()


def check_csv(text: str, known: set[str], year_now: int):
    errors: list[dict] = []

    def add(line, field, code, msg):
        errors.append({"line": line, "field": field, "code": code, "message": msg})

    if not text or not text.strip():
        return [], [{"line": 1, "field": "csv", "code": "empty_csv", "message": "CSV text is empty"}]
    lines = text.splitlines()
    head = [c.strip() for c in next(csv.reader([lines[0]]))]
    if head != IMPORT_HEADER:
        return [], [{"line": 1, "field": "header", "code": "invalid_header",
                      "message": "Header must be exactly: " + ",".join(IMPORT_HEADER)}]
    seen = set(known)
    good = []
    for pos in range(1, len(lines)):
        lineno = pos + 1
        if not lines[pos].strip():
            continue
        cells = next(csv.reader([lines[pos]]))
        if len(cells) != 6:
            add(lineno, "row", "column_count", f"Expected 6 columns, got {len(cells)}")
            continue
        isbn_raw, title, author, year_s, category, copies_s = [c.strip() for c in cells]
        row_bad = False
        isbn = isbn_raw.replace("-", "").replace(" ", "")
        if not isbn:
            add(lineno, "isbn", "required", "ISBN is required"); row_bad = True
        elif len(isbn) != 13 or not isbn.isdigit():
            add(lineno, "isbn", "isbn_format", "ISBN must be 13 digits"); row_bad = True
        else:
            total_chk = sum((1 if i % 2 == 0 else 3) * int(ch) for i, ch in enumerate(isbn[:12]))
            if (10 - total_chk % 10) % 10 != int(isbn[12]):
                add(lineno, "isbn", "isbn_checksum", "Invalid ISBN-13 check digit"); row_bad = True
            elif isbn in seen:
                add(lineno, "isbn", "duplicate_isbn", "Duplicate ISBN"); row_bad = True
        if isbn:
            seen.add(isbn)
        if not title:
            add(lineno, "title", "required", "Title is required"); row_bad = True
        elif len(title) > 200:
            add(lineno, "title", "too_long", "Title too long"); row_bad = True
        if not author:
            add(lineno, "author", "required", "Author is required"); row_bad = True
        elif len(author) > 120:
            add(lineno, "author", "too_long", "Author too long"); row_bad = True
        year_v = None
        try:
            year_v = int(year_s)
            if year_v < 1900 or year_v > year_now:
                add(lineno, "year", "year_range", "Year out of range"); row_bad = True
        except ValueError:
            add(lineno, "year", "not_integer", "Year must be an integer"); row_bad = True
        if not category:
            add(lineno, "category", "required", "Category is required"); row_bad = True
        elif len(category) > 50:
            add(lineno, "category", "too_long", "Category too long"); row_bad = True
        copies_v = None
        try:
            copies_v = int(copies_s)
            if copies_v < 1 or copies_v > 100:
                add(lineno, "total_copies", "copies_range", "Copies out of range"); row_bad = True
        except ValueError:
            add(lineno, "total_copies", "not_integer", "Copies must be an integer"); row_bad = True
        if not row_bad:
            good.append({"isbn": isbn, "title": title, "author": author, "year": year_v,
                         "category": category, "total_copies": copies_v})
    if errors:
        errors.sort(key=lambda e: (e["line"], e["field"], e["code"]))
        return [], errors
    return good, []


@app.post("/api/books/import")
async def import_books(request: Request, payload: CsvIn):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            known = {r["isbn"] for r in await fetchall(db, "SELECT isbn FROM books")}
            good, errors = check_csv(payload.csv_text, known, now.year)
            if errors:
                await db.commit()
                return JSONResponse(status_code=422, content={"detail": "Books import validation failed", "imported": 0, "errors": errors})
            top = (await fetchone(db, "SELECT COALESCE(MAX(id), 0) AS m FROM books"))["m"]
            out = []
            for idx, row in enumerate(good):
                bid = top + idx + 1
                await db.execute(
                    "INSERT INTO books (id, isbn, title, author, year, category, total_copies, available_copies)"
                    " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (bid, row["isbn"], row["title"], row["author"], row["year"], row["category"],
                     row["total_copies"], row["total_copies"]),
                )
                out.append({"id": bid, **row, "available_copies": row["total_copies"]})
            await db.commit()
            return JSONResponse(status_code=201, content={"imported": len(out), "books": out})
        finally:
            await db.close()


@app.get("/api/books/{book_id}")
async def book_detail(book_id: int, request: Request):
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        row = await fetchone(db, "SELECT * FROM books WHERE id=?", (book_id,))
        await db.commit()
        if row is None:
            raise HTTPException(status_code=404, detail="Book not found")
        return book_json(row, await free_copies(db, book_id, row["total_copies"]))
    finally:
        await db.close()


@app.get("/api/books/{book_id}/reservations")
async def book_holds(book_id: int, request: Request):
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        if await fetchone(db, "SELECT id FROM books WHERE id=?", (book_id,)) is None:
            await db.commit()
            raise HTTPException(status_code=404, detail="Book not found")
        pos = await positions_map(db, book_id)
        rows = await fetchall(
            db, "SELECT * FROM alt_holds WHERE book_id=? AND status IN ('waiting','ready') ORDER BY id", (book_id,)
        )
        await db.commit()
        return {"book_id": book_id, "total": len(rows), "items": [hold_json(r, pos[r["id"]]) for r in rows]}
    finally:
        await db.close()


@app.post("/api/books/{book_id}/reservations", status_code=201)
async def make_hold(book_id: int, request: Request, payload: HoldIn):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            book = await fetchone(db, "SELECT * FROM books WHERE id=?", (book_id,))
            if book is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Book not found")
            if await fetchone(db, "SELECT id FROM readers WHERE id=?", (payload.reader_id,)) is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Reader not found")
            if await free_copies(db, book_id, book["total_copies"]) > 0:
                await db.commit()
                raise HTTPException(status_code=409, detail="Copies are available")
            dup = await fetchone(
                db,
                "SELECT id FROM alt_holds WHERE book_id=? AND reader_id=? AND status IN ('waiting','ready')",
                (book_id, payload.reader_id),
            )
            if dup is not None:
                await db.commit()
                raise HTTPException(status_code=409, detail="Reader already has an active reservation for this book")
            cur = await db.execute(
                "INSERT INTO alt_holds (book_id, reader_id, status, created_at) VALUES (?, ?, 'waiting', ?)",
                (book_id, payload.reader_id, stamp(now)),
            )
            hid = cur.lastrowid
            await db.commit()
            pos = await positions_map(db, book_id)
            row = await fetchone(db, "SELECT * FROM alt_holds WHERE id=?", (hid,))
            return hold_json(row, pos[hid])
        finally:
            await db.close()


@app.get("/api/readers")
async def readers(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    db = await connect()
    try:
        total = (await fetchone(db, "SELECT COUNT(*) AS n FROM readers"))["n"]
        rows = await fetchall(db, "SELECT * FROM readers ORDER BY id LIMIT ? OFFSET ?", (limit, offset))
        return {"total": total, "limit": limit, "offset": offset, "items": [reader_json(r) for r in rows]}
    finally:
        await db.close()


@app.get("/api/readers/{reader_id}")
async def reader_detail(reader_id: int):
    db = await connect()
    try:
        row = await fetchone(db, "SELECT * FROM readers WHERE id=?", (reader_id,))
        if row is None:
            raise HTTPException(status_code=404, detail="Reader not found")
        return reader_json(row)
    finally:
        await db.close()


ALL_STATES = ("waiting", "ready", "expired", "cancelled", "fulfilled")


@app.get("/api/readers/{reader_id}/reservations")
async def reader_holds(
    reader_id: int,
    request: Request,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    if status is not None and status not in ALL_STATES:
        raise HTTPException(status_code=422, detail="Invalid reservation status")
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        if await fetchone(db, "SELECT id FROM readers WHERE id=?", (reader_id,)) is None:
            await db.commit()
            raise HTTPException(status_code=404, detail="Reader not found")
        cond, args = "reader_id=?", [reader_id]
        if status is not None:
            cond += " AND status=?"
            args.append(status)
        total = (await fetchone(db, f"SELECT COUNT(*) AS n FROM alt_holds WHERE {cond}", args))["n"]
        rows = await fetchall(
            db, f"SELECT * FROM alt_holds WHERE {cond} ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset)
        )
        pos_maps: dict[int, dict[int, int]] = {}
        items = []
        for row in rows:
            position = None
            if row["status"] in ("waiting", "ready"):
                if row["book_id"] not in pos_maps:
                    pos_maps[row["book_id"]] = await positions_map(db, row["book_id"])
                position = pos_maps[row["book_id"]].get(row["id"])
            items.append(hold_json(row, position))
        await db.commit()
        return {"reader_id": reader_id, "total": total, "limit": limit, "offset": offset, "items": items}
    finally:
        await db.close()


async def enrich_loans(db, rows, today: date) -> list[dict]:
    out = []
    for loan in rows:
        renewals = await renew_count(db, loan["id"])
        blocked = block_reason(loan, renewals, today, await reserved_by_others(db, loan["book_id"], loan["reader_id"]))
        out.append(loan_json(loan, renewals, blocked))
    return out


@app.get("/api/loans")
async def loans(
    request: Request,
    status: str | None = None,
    reader_id: int | None = None,
    book_id: int | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    if status is not None and status not in ("active", "returned"):
        raise HTTPException(status_code=422, detail="status must be 'active' or 'returned'")
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        conds, args = [], []
        if status is not None:
            conds.append("status=?"); args.append(status)
        if reader_id is not None:
            conds.append("reader_id=?"); args.append(reader_id)
        if book_id is not None:
            conds.append("book_id=?"); args.append(book_id)
        where = (" WHERE " + " AND ".join(conds)) if conds else ""
        total = (await fetchone(db, f"SELECT COUNT(*) AS n FROM loans{where}", args))["n"]
        rows = await fetchall(db, f"SELECT * FROM loans{where} ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset))
        items = await enrich_loans(db, rows, now.date())
        await db.commit()
        return {"total": total, "limit": limit, "offset": offset, "items": items}
    finally:
        await db.close()


@app.get("/api/loans/{loan_id}")
async def loan_detail(loan_id: int, request: Request):
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        row = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
        if row is None:
            await db.commit()
            raise HTTPException(status_code=404, detail="Loan not found")
        renewals = await renew_count(db, loan_id)
        blocked = block_reason(row, renewals, now.date(), await reserved_by_others(db, row["book_id"], row["reader_id"]))
        await db.commit()
        return loan_json(row, renewals, blocked)
    finally:
        await db.close()


@app.post("/api/loans", status_code=201)
async def borrow(request: Request, payload: LoanIn):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            book = await fetchone(db, "SELECT * FROM books WHERE id=?", (payload.book_id,))
            if book is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Book not found")
            if await fetchone(db, "SELECT id FROM readers WHERE id=?", (payload.reader_id,)) is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Reader not found")
            unpaid = (await fetchone(
                db, "SELECT COUNT(*) AS n FROM alt_fines WHERE reader_id=? AND status='unpaid'", (payload.reader_id,)
            ))["n"]
            if unpaid:
                await db.commit()
                raise HTTPException(status_code=409, detail="Reader has unpaid fines")
            hold = await fetchone(
                db,
                "SELECT id FROM alt_holds WHERE book_id=? AND reader_id=? AND status='ready' ORDER BY id LIMIT 1",
                (payload.book_id, payload.reader_id),
            )
            if hold is not None:
                await db.execute("UPDATE alt_holds SET status='fulfilled' WHERE id=?", (hold["id"],))
            elif await free_copies(db, payload.book_id, book["total_copies"]) <= 0:
                await db.commit()
                raise HTTPException(status_code=409, detail="No copies available")
            today = now.date()
            cur = await db.execute(
                "INSERT INTO loans (book_id, reader_id, borrowed_on, due_date, status) VALUES (?, ?, ?, ?, 'active')",
                (payload.book_id, payload.reader_id, today.isoformat(), add_borrow_days(today).isoformat()),
            )
            loan_id = cur.lastrowid
            await db.commit()
            row = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
            blocked = block_reason(row, 0, today, await reserved_by_others(db, row["book_id"], row["reader_id"]))
            return loan_json(row, 0, blocked)
        finally:
            await db.close()


@app.post("/api/loans/{loan_id}/return")
async def give_back(loan_id: int, request: Request):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            loan = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
            if loan is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Loan not found")
            if loan["status"] != "active":
                await db.commit()
                raise HTTPException(status_code=409, detail="Loan already returned")
            today = now.date()
            await db.execute(
                "UPDATE loans SET status='returned', returned_on=? WHERE id=?", (today.isoformat(), loan_id)
            )
            late = max(0, (today - date.fromisoformat(loan["due_date"])).days)
            fine_row = None
            if late > 0:
                cur = await db.execute(
                    "INSERT INTO alt_fines (loan_id, reader_id, amount_cents, days_overdue, status, created_at)"
                    " VALUES (?, ?, ?, ?, 'unpaid', ?)",
                    (loan_id, loan["reader_id"], fee_for(late), late, stamp(now)),
                )
                fine_row = await fetchone(db, "SELECT * FROM alt_fines WHERE id=?", (cur.lastrowid,))
            await lift_all(db, loan["book_id"], now)
            updated = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
            renewals = await renew_count(db, loan_id)
            blocked = block_reason(updated, renewals, today, await reserved_by_others(db, updated["book_id"], updated["reader_id"]))
            data = loan_json(updated, renewals, blocked)
            data["fine"] = fine_json(fine_row) if fine_row else None
            await db.commit()
            return data
        finally:
            await db.close()


@app.post("/api/loans/{loan_id}/renew")
async def renew(loan_id: int, request: Request):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            loan = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
            if loan is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Loan not found")
            renewals = await renew_count(db, loan_id)
            blocked = block_reason(loan, renewals, now.date(), await reserved_by_others(db, loan["book_id"], loan["reader_id"]))
            if blocked is not None:
                await db.commit()
                detail = {
                    "returned": "Loan already returned",
                    "already_renewed": "Loan already renewed",
                    "overdue": "Overdue loan cannot be renewed",
                    "reserved": "Book is reserved by another reader",
                }[blocked]
                raise HTTPException(status_code=409, detail=detail)
            new_due = add_renew_days(date.fromisoformat(loan["due_date"])).isoformat()
            await db.execute("UPDATE loans SET due_date=? WHERE id=?", (new_due, loan_id))
            await db.execute("INSERT INTO alt_renewals (loan_id, renewed_at) VALUES (?, ?)", (loan_id, stamp(now)))
            await db.commit()
            updated = await fetchone(db, "SELECT * FROM loans WHERE id=?", (loan_id,))
            new_count = renewals + 1
            after = block_reason(updated, new_count, now.date(), await reserved_by_others(db, updated["book_id"], updated["reader_id"]))
            return loan_json(updated, new_count, after)
        finally:
            await db.close()


@app.delete("/api/reservations/{reservation_id}")
async def cancel_hold(reservation_id: int, request: Request):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            hold = await fetchone(db, "SELECT * FROM alt_holds WHERE id=?", (reservation_id,))
            if hold is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Reservation not found")
            if hold["status"] not in ("waiting", "ready"):
                await db.commit()
                raise HTTPException(status_code=409, detail="Reservation is not active")
            was_ready = hold["status"] == "ready"
            await db.execute("UPDATE alt_holds SET status='cancelled' WHERE id=?", (reservation_id,))
            if was_ready:
                await lift_all(db, hold["book_id"], now)
            await db.commit()
            updated = await fetchone(db, "SELECT * FROM alt_holds WHERE id=?", (reservation_id,))
            return hold_json(updated, None)
        finally:
            await db.close()


@app.get("/api/fines")
async def fines(
    request: Request,
    status: str | None = None,
    reader_id: int | None = None,
    loan_id: int | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    if status is not None and status not in ("unpaid", "paid"):
        raise HTTPException(status_code=422, detail="status must be 'unpaid' or 'paid'")
    now = instant(request)
    db = await connect()
    try:
        await sweep(db, now)
        conds, args = [], []
        if status is not None:
            conds.append("status=?"); args.append(status)
        if reader_id is not None:
            conds.append("reader_id=?"); args.append(reader_id)
        if loan_id is not None:
            conds.append("loan_id=?"); args.append(loan_id)
        where = (" WHERE " + " AND ".join(conds)) if conds else ""
        total = (await fetchone(db, f"SELECT COUNT(*) AS n FROM alt_fines{where}", args))["n"]
        rows = await fetchall(db, f"SELECT * FROM alt_fines{where} ORDER BY id LIMIT ? OFFSET ?", (*args, limit, offset))
        await db.commit()
        return {"total": total, "limit": limit, "offset": offset, "items": [fine_json(r) for r in rows]}
    finally:
        await db.close()


@app.post("/api/fines/{fine_id}/pay")
async def pay_fine(fine_id: int, request: Request):
    now = instant(request)
    async with WRITE_LOCK:
        db = await connect()
        try:
            await sweep(db, now)
            fine = await fetchone(db, "SELECT * FROM alt_fines WHERE id=?", (fine_id,))
            if fine is None:
                await db.commit()
                raise HTTPException(status_code=404, detail="Fine not found")
            if fine["status"] == "paid":
                await db.commit()
                raise HTTPException(status_code=409, detail="Fine already paid")
            await db.execute("UPDATE alt_fines SET status='paid', paid_at=? WHERE id=?", (stamp(now), fine_id))
            await db.commit()
            row = await fetchone(db, "SELECT * FROM alt_fines WHERE id=?", (fine_id,))
            return fine_json(row)
        finally:
            await db.close()


@app.get("/api/reminders")
async def reminders(
    request: Request,
    segment: str | None = None,
    reader_id: int | None = None,
    book_id: int | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    if segment is not None and segment not in ("due_soon", "overdue"):
        raise HTTPException(status_code=422, detail="segment must be 'due_soon' or 'overdue'")
    now = instant(request)
    today = now.date()
    db = await connect()
    try:
        await sweep(db, now)
        conds, args = ["status='active'"], []
        if reader_id is not None:
            conds.append("reader_id=?"); args.append(reader_id)
        if book_id is not None:
            conds.append("book_id=?"); args.append(book_id)
        where = " WHERE " + " AND ".join(conds)
        rows = await fetchall(db, f"SELECT * FROM loans{where}", args)
        book_cache, reader_cache = {}, {}
        collected = []
        for loan in rows:
            due = date.fromisoformat(loan["due_date"])
            delta = (due - today).days
            if delta < 0:
                seg = "overdue"
            elif delta <= 3:
                seg = "due_soon"
            else:
                continue
            if segment is not None and seg != segment:
                continue
            if loan["book_id"] not in book_cache:
                b = await fetchone(db, "SELECT title FROM books WHERE id=?", (loan["book_id"],))
                book_cache[loan["book_id"]] = b["title"] if b else None
            if loan["reader_id"] not in reader_cache:
                r = await fetchone(db, "SELECT name FROM readers WHERE id=?", (loan["reader_id"],))
                reader_cache[loan["reader_id"]] = r["name"] if r else None
            collected.append({
                "loan_id": loan["id"], "book_id": loan["book_id"], "book_title": book_cache[loan["book_id"]],
                "reader_id": loan["reader_id"], "reader_name": reader_cache[loan["reader_id"]],
                "due_date": loan["due_date"], "days_until_due": delta, "segment": seg,
                "renew_count": await renew_count(db, loan["id"]),
            })
        collected.sort(key=lambda x: (x["due_date"], x["loan_id"]))
        start = (page - 1) * page_size
        await db.commit()
        return {"total": len(collected), "page": page, "page_size": page_size, "items": collected[start:start + page_size]}
    finally:
        await db.close()
