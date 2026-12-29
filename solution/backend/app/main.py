"""LibDesk v2 API: v1 contract preserved + renewals, reservations, fines,
bulk import and due/overdue reminders (see task.md)."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import date, datetime

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from . import config, rules
from .clock import hold_expiry, iso_z, now_utc, parse_iso_z
from .db import create_engine_and_session, init_database
from .models import Book, Fine, Loan, Reader, Reservation

engine, session_factory = create_engine_and_session()
WRITE_LOCK = asyncio.Lock()

ACTIVE_RESERVATION = ("waiting", "ready")
ALL_RESERVATION_STATES = ("waiting", "ready", "expired", "cancelled", "fulfilled")


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_database(engine, session_factory)
    yield
    await engine.dispose()


app = FastAPI(title="LibDesk (v2)", lifespan=lifespan)


# --------------------------------------------------------------------------- #
# Dependencies & request bodies
# --------------------------------------------------------------------------- #
async def get_session():
    async with session_factory() as session:
        yield session


class LoanCreate(BaseModel):
    book_id: int
    reader_id: int


class ReservationCreate(BaseModel):
    reader_id: int


class ImportRequest(BaseModel):
    csv_text: str


# --------------------------------------------------------------------------- #
# Core helpers
# --------------------------------------------------------------------------- #
async def _settle_expired(session: AsyncSession, now: datetime) -> None:
    """Expire ready holds whose 24h window has passed; cascade to the next reader."""
    now_iso = iso_z(now)
    while True:
        res = (
            await session.execute(
                select(Reservation)
                .where(Reservation.status == "ready", Reservation.expires_at <= now_iso)
                .order_by(Reservation.expires_at.asc(), Reservation.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if res is None:
            break
        base = parse_iso_z(res.expires_at)
        res.status = "expired"
        await session.flush()
        await _promote_waiting(session, res.book_id, base)
    await session.flush()


async def _available_copies(session: AsyncSession, book: Book) -> int:
    active_loans = (
        await session.execute(
            select(func.count())
            .select_from(Loan)
            .where(Loan.book_id == book.id, Loan.status == "active")
        )
    ).scalar_one()
    ready_holds = (
        await session.execute(
            select(func.count())
            .select_from(Reservation)
            .where(Reservation.book_id == book.id, Reservation.status == "ready")
        )
    ).scalar_one()
    return max(0, book.total_copies - active_loans - ready_holds)


async def _availability_map(session: AsyncSession, book_ids: list[int]) -> dict[int, int]:
    if not book_ids:
        return {}
    loans_rows = (
        await session.execute(
            select(Loan.book_id, func.count())
            .where(Loan.book_id.in_(book_ids), Loan.status == "active")
            .group_by(Loan.book_id)
        )
    ).all()
    holds_rows = (
        await session.execute(
            select(Reservation.book_id, func.count())
            .where(Reservation.book_id.in_(book_ids), Reservation.status == "ready")
            .group_by(Reservation.book_id)
        )
    ).all()
    loans_count = {book_id: n for book_id, n in loans_rows}
    holds_count = {book_id: n for book_id, n in holds_rows}
    totals = {
        book_id: total
        for book_id, total in (
            await session.execute(select(Book.id, Book.total_copies).where(Book.id.in_(book_ids)))
        ).all()
    }
    return {
        bid: max(0, totals.get(bid, 0) - loans_count.get(bid, 0) - holds_count.get(bid, 0))
        for bid in book_ids
    }


async def _promote_waiting(session: AsyncSession, book_id: int, base: datetime) -> bool:
    """Give a free copy to the earliest waiting reader (24h hold from ``base``)."""
    book = await session.get(Book, book_id)
    if book is None:
        return False
    if await _available_copies(session, book) <= 0:
        return False
    waiting = (
        await session.execute(
            select(Reservation)
            .where(Reservation.book_id == book_id, Reservation.status == "waiting")
            .order_by(Reservation.id.asc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if waiting is None:
        return False
    waiting.status = "ready"
    waiting.ready_at = iso_z(base)
    waiting.expires_at = hold_expiry(base)
    await session.flush()
    return True


async def _promote_all_waiting(session: AsyncSession, book_id: int, base: datetime) -> None:
    for _ in range(1000):
        if not await _promote_waiting(session, book_id, base):
            break


async def _active_reservations(
    session: AsyncSession, book_id: int | None = None
) -> list[Reservation]:
    stmt = select(Reservation).where(Reservation.status.in_(ACTIVE_RESERVATION))
    if book_id is not None:
        stmt = stmt.where(Reservation.book_id == book_id)
    stmt = stmt.order_by(Reservation.book_id.asc(), Reservation.id.asc())
    return list((await session.execute(stmt)).scalars().all())


def _book_dict(book: Book, available: int) -> dict:
    return {
        "id": book.id,
        "isbn": book.isbn,
        "title": book.title,
        "author": book.author,
        "year": book.year,
        "category": book.category,
        "total_copies": book.total_copies,
        "available_copies": available,
    }


def _reader_dict(reader: Reader) -> dict:
    return {
        "id": reader.id,
        "name": reader.name,
        "email": reader.email,
        "card_no": reader.card_no,
    }


async def _reserved_readers_map(session: AsyncSession) -> dict[int, set[int]]:
    out: dict[int, set[int]] = {}
    for res in await _active_reservations(session):
        out.setdefault(res.book_id, set()).add(res.reader_id)
    return out


def _loan_dict(loan: Loan, today: date, reserved_readers: dict[int, set[int]]) -> dict:
    reserved_by_other = any(
        rid != loan.reader_id for rid in reserved_readers.get(loan.book_id, set())
    )
    reason = rules.renewal_block_reason(
        status=loan.status,
        renew_count=loan.renew_count,
        due=date.fromisoformat(loan.due_date),
        today=today,
        reserved_by_other=reserved_by_other,
    )
    return {
        "id": loan.id,
        "book_id": loan.book_id,
        "reader_id": loan.reader_id,
        "borrowed_on": loan.borrowed_on,
        "due_date": loan.due_date,
        "returned_on": loan.returned_on,
        "status": loan.status,
        "renew_count": loan.renew_count,
        "renewable": reason is None,
        "renew_block_reason": reason,
    }


def _fine_dict(fine: Fine) -> dict:
    return {
        "id": fine.id,
        "loan_id": fine.loan_id,
        "reader_id": fine.reader_id,
        "amount_cents": fine.amount_cents,
        "days_overdue": fine.days_overdue,
        "status": fine.status,
        "created_at": fine.created_at,
        "paid_at": fine.paid_at,
    }


def _active_positions(active: list[Reservation]) -> dict[int, int]:
    """Positions are 1-based within a book's active queue ordered by reservation id."""
    counters: dict[int, int] = {}
    positions: dict[int, int] = {}
    for res in active:
        counters[res.book_id] = counters.get(res.book_id, 0) + 1
        positions[res.id] = counters[res.book_id]
    return positions


def _reservation_dict(res: Reservation, position: int | None) -> dict:
    return {
        "id": res.id,
        "book_id": res.book_id,
        "reader_id": res.reader_id,
        "status": res.status,
        "position": position,
        "created_at": res.created_at,
        "ready_at": res.ready_at,
        "expires_at": res.expires_at,
    }


async def _position_for(session: AsyncSession, res: Reservation) -> int:
    active = await _active_reservations(session, res.book_id)
    return _active_positions(active)[res.id]


# --------------------------------------------------------------------------- #
# Health
# --------------------------------------------------------------------------- #
@app.get("/api/health")
def health():
    return {"status": "ok"}


# --------------------------------------------------------------------------- #
# Books
# --------------------------------------------------------------------------- #
@app.get("/api/books")
async def list_books(
    request: Request,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    q: str | None = None,
    session: AsyncSession = Depends(get_session),
):
    now = now_utc(request)
    await _settle_expired(session, now)
    stmt = select(Book)
    count_stmt = select(func.count()).select_from(Book)
    if q and q.strip():
        needle = f"%{q.strip().lower()}%"
        cond = (
            func.lower(Book.title).like(needle)
            | func.lower(Book.author).like(needle)
            | Book.isbn.like(f"%{q.strip()}%")
        )
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)
    total = (await session.execute(count_stmt)).scalar_one()
    books = list(
        (await session.execute(stmt.order_by(Book.id.asc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    avail = await _availability_map(session, [b.id for b in books])
    await session.commit()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [_book_dict(b, avail.get(b.id, 0)) for b in books],
    }


@app.post("/api/books/import")
async def import_books(
    request: Request,
    payload: ImportRequest,
    session: AsyncSession = Depends(get_session),
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        existing = set((await session.execute(select(Book.isbn))).scalars().all())
        rows, errors = rules.validate_import_csv(
            payload.csv_text, existing, current_year=now.date().year
        )
        if errors:
            await session.commit()
            return JSONResponse(
                status_code=422,
                content={
                    "detail": "Books import validation failed",
                    "imported": 0,
                    "errors": errors,
                },
            )
        next_id = (await session.execute(select(func.coalesce(func.max(Book.id), 0)))).scalar_one() + 1
        created: list[Book] = []
        for offset, row in enumerate(rows):
            book = Book(id=next_id + offset, available_copies=row["total_copies"], **row)
            session.add(book)
            created.append(book)
        await session.flush()
        avail = {b.id: b.total_copies for b in created}
        await session.commit()
        return JSONResponse(
            status_code=201,
            content={
                "imported": len(created),
                "books": [_book_dict(b, avail[b.id]) for b in created],
            },
        )


@app.get("/api/books/{book_id}")
async def get_book(
    book_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    await _settle_expired(session, now)
    book = await session.get(Book, book_id)
    if book is None:
        await session.commit()
        raise HTTPException(status_code=404, detail="Book not found")
    available = await _available_copies(session, book)
    await session.commit()
    return _book_dict(book, available)


@app.get("/api/books/{book_id}/reservations")
async def book_reservations(
    book_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    await _settle_expired(session, now)
    book = await session.get(Book, book_id)
    if book is None:
        await session.commit()
        raise HTTPException(status_code=404, detail="Book not found")
    active = await _active_reservations(session, book_id)
    positions = _active_positions(active)
    items = [_reservation_dict(res, positions[res.id]) for res in active]
    await session.commit()
    return {"book_id": book_id, "total": len(items), "items": items}


@app.post("/api/books/{book_id}/reservations", status_code=201)
async def create_reservation(
    book_id: int,
    request: Request,
    payload: ReservationCreate,
    session: AsyncSession = Depends(get_session),
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        book = await session.get(Book, book_id)
        if book is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Book not found")
        reader = await session.get(Reader, payload.reader_id)
        if reader is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Reader not found")
        if await _available_copies(session, book) > 0:
            await session.commit()
            raise HTTPException(status_code=409, detail="Copies are available")
        duplicate = (
            await session.execute(
                select(Reservation).where(
                    Reservation.book_id == book_id,
                    Reservation.reader_id == payload.reader_id,
                    Reservation.status.in_(ACTIVE_RESERVATION),
                )
            )
        ).scalar_one_or_none()
        if duplicate is not None:
            await session.commit()
            raise HTTPException(
                status_code=409,
                detail="Reader already has an active reservation for this book",
            )
        res = Reservation(
            book_id=book_id,
            reader_id=payload.reader_id,
            status="waiting",
            created_at=iso_z(now),
        )
        session.add(res)
        await session.flush()
        position = await _position_for(session, res)
        await session.commit()
        return _reservation_dict(res, position)


# --------------------------------------------------------------------------- #
# Readers
# --------------------------------------------------------------------------- #
@app.get("/api/readers")
async def list_readers(
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    total = (await session.execute(select(func.count()).select_from(Reader))).scalar_one()
    readers = list(
        (await session.execute(select(Reader).order_by(Reader.id.asc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    return {"total": total, "limit": limit, "offset": offset, "items": [_reader_dict(r) for r in readers]}


@app.get("/api/readers/{reader_id}")
async def get_reader(reader_id: int, session: AsyncSession = Depends(get_session)):
    reader = await session.get(Reader, reader_id)
    if reader is None:
        raise HTTPException(status_code=404, detail="Reader not found")
    return _reader_dict(reader)


@app.get("/api/readers/{reader_id}/reservations")
async def reader_reservations(
    reader_id: int,
    request: Request,
    status: str | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    if status is not None and status not in ALL_RESERVATION_STATES:
        raise HTTPException(status_code=422, detail="Invalid reservation status")
    now = now_utc(request)
    await _settle_expired(session, now)
    reader = await session.get(Reader, reader_id)
    if reader is None:
        await session.commit()
        raise HTTPException(status_code=404, detail="Reader not found")
    stmt = select(Reservation).where(Reservation.reader_id == reader_id)
    count_stmt = select(func.count()).select_from(Reservation).where(Reservation.reader_id == reader_id)
    if status is not None:
        stmt = stmt.where(Reservation.status == status)
        count_stmt = count_stmt.where(Reservation.status == status)
    total = (await session.execute(count_stmt)).scalar_one()
    rows = list(
        (await session.execute(stmt.order_by(Reservation.id.asc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    positions: dict[int, int] = {}
    book_ids = {r.book_id for r in rows if r.status in ACTIVE_RESERVATION}
    for bid in book_ids:
        positions.update(_active_positions(await _active_reservations(session, bid)))
    items = [
        _reservation_dict(r, positions.get(r.id) if r.status in ACTIVE_RESERVATION else None)
        for r in rows
    ]
    await session.commit()
    return {"reader_id": reader_id, "total": total, "limit": limit, "offset": offset, "items": items}


# --------------------------------------------------------------------------- #
# Loans
# --------------------------------------------------------------------------- #
@app.get("/api/loans")
async def list_loans(
    request: Request,
    status: str | None = None,
    reader_id: int | None = None,
    book_id: int | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    if status is not None and status not in ("active", "returned"):
        raise HTTPException(status_code=422, detail="status must be 'active' or 'returned'")
    now = now_utc(request)
    await _settle_expired(session, now)
    clauses = []
    if status is not None:
        clauses.append(Loan.status == status)
    if reader_id is not None:
        clauses.append(Loan.reader_id == reader_id)
    if book_id is not None:
        clauses.append(Loan.book_id == book_id)
    stmt = select(Loan)
    count_stmt = select(func.count()).select_from(Loan)
    for clause in clauses:
        stmt = stmt.where(clause)
        count_stmt = count_stmt.where(clause)
    total = (await session.execute(count_stmt)).scalar_one()
    loans = list(
        (await session.execute(stmt.order_by(Loan.id.asc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    reserved = await _reserved_readers_map(session)
    today = now.date()
    items = [_loan_dict(loan, today, reserved) for loan in loans]
    await session.commit()
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@app.get("/api/loans/{loan_id}")
async def get_loan(
    loan_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    await _settle_expired(session, now)
    loan = await session.get(Loan, loan_id)
    if loan is None:
        await session.commit()
        raise HTTPException(status_code=404, detail="Loan not found")
    reserved = await _reserved_readers_map(session)
    result = _loan_dict(loan, now.date(), reserved)
    await session.commit()
    return result


@app.post("/api/loans", status_code=201)
async def create_loan(
    request: Request,
    payload: LoanCreate,
    session: AsyncSession = Depends(get_session),
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        book = await session.get(Book, payload.book_id)
        if book is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Book not found")
        reader = await session.get(Reader, payload.reader_id)
        if reader is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Reader not found")
        unpaid = (
            await session.execute(
                select(func.count())
                .select_from(Fine)
                .where(Fine.reader_id == reader.id, Fine.status == "unpaid")
            )
        ).scalar_one()
        if unpaid > 0:
            await session.commit()
            raise HTTPException(status_code=409, detail="Reader has unpaid fines")
        ready = (
            await session.execute(
                select(Reservation)
                .where(
                    Reservation.book_id == book.id,
                    Reservation.reader_id == reader.id,
                    Reservation.status == "ready",
                )
                .order_by(Reservation.id.asc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if ready is not None:
            ready.status = "fulfilled"
            await session.flush()
        elif await _available_copies(session, book) <= 0:
            await session.commit()
            raise HTTPException(status_code=409, detail="No copies available")
        today = now.date()
        loan = Loan(
            book_id=book.id,
            reader_id=reader.id,
            borrowed_on=today.isoformat(),
            due_date=rules.borrow_due_date(today).isoformat(),
            returned_on=None,
            status="active",
            renew_count=0,
        )
        session.add(loan)
        await session.flush()
        reserved = await _reserved_readers_map(session)
        result = _loan_dict(loan, today, reserved)
        await session.commit()
        return result


@app.post("/api/loans/{loan_id}/return")
async def return_loan(
    loan_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        loan = await session.get(Loan, loan_id)
        if loan is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Loan not found")
        if loan.status != "active":
            await session.commit()
            raise HTTPException(status_code=409, detail="Loan already returned")
        today = now.date()
        loan.status = "returned"
        loan.returned_on = today.isoformat()
        days = rules.overdue_days(date.fromisoformat(loan.due_date), today)
        fine = None
        if days > 0:
            fine = Fine(
                loan_id=loan.id,
                reader_id=loan.reader_id,
                amount_cents=rules.fine_amount_cents(days),
                days_overdue=days,
                status="unpaid",
                created_at=iso_z(now),
                paid_at=None,
            )
            session.add(fine)
            await session.flush()
        await _promote_all_waiting(session, loan.book_id, now)
        reserved = await _reserved_readers_map(session)
        result = _loan_dict(loan, today, reserved)
        result["fine"] = _fine_dict(fine) if fine is not None else None
        await session.commit()
        return result


@app.post("/api/loans/{loan_id}/renew")
async def renew_loan(
    loan_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        loan = await session.get(Loan, loan_id)
        if loan is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Loan not found")
        today = now.date()
        reserved = await _reserved_readers_map(session)
        reserved_by_other = any(
            rid != loan.reader_id for rid in reserved.get(loan.book_id, set())
        )
        reason = rules.renewal_block_reason(
            status=loan.status,
            renew_count=loan.renew_count,
            due=date.fromisoformat(loan.due_date),
            today=today,
            reserved_by_other=reserved_by_other,
        )
        if reason is not None:
            await session.commit()
            detail = {
                "returned": "Loan already returned",
                "already_renewed": "Loan already renewed",
                "overdue": "Overdue loan cannot be renewed",
                "reserved": "Book is reserved by another reader",
            }[reason]
            raise HTTPException(status_code=409, detail=detail)
        loan.due_date = rules.renew_due_date(date.fromisoformat(loan.due_date)).isoformat()
        loan.renew_count = loan.renew_count + 1
        await session.flush()
        result = _loan_dict(loan, today, reserved)
        await session.commit()
        return result


# --------------------------------------------------------------------------- #
# Reservations (cancel)
# --------------------------------------------------------------------------- #
@app.delete("/api/reservations/{reservation_id}")
async def cancel_reservation(
    reservation_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        res = await session.get(Reservation, reservation_id)
        if res is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Reservation not found")
        if res.status not in ACTIVE_RESERVATION:
            await session.commit()
            raise HTTPException(status_code=409, detail="Reservation is not active")
        was_ready = res.status == "ready"
        res.status = "cancelled"
        await session.flush()
        if was_ready:
            await _promote_all_waiting(session, res.book_id, now)
        result = _reservation_dict(res, None)
        await session.commit()
        return result


# --------------------------------------------------------------------------- #
# Fines
# --------------------------------------------------------------------------- #
@app.get("/api/fines")
async def list_fines(
    request: Request,
    status: str | None = None,
    reader_id: int | None = None,
    loan_id: int | None = None,
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
):
    if status is not None and status not in ("unpaid", "paid"):
        raise HTTPException(status_code=422, detail="status must be 'unpaid' or 'paid'")
    now = now_utc(request)
    await _settle_expired(session, now)
    clauses = []
    if status is not None:
        clauses.append(Fine.status == status)
    if reader_id is not None:
        clauses.append(Fine.reader_id == reader_id)
    if loan_id is not None:
        clauses.append(Fine.loan_id == loan_id)
    stmt = select(Fine)
    count_stmt = select(func.count()).select_from(Fine)
    for clause in clauses:
        stmt = stmt.where(clause)
        count_stmt = count_stmt.where(clause)
    total = (await session.execute(count_stmt)).scalar_one()
    rows = list(
        (await session.execute(stmt.order_by(Fine.id.asc()).limit(limit).offset(offset)))
        .scalars()
        .all()
    )
    await session.commit()
    return {"total": total, "limit": limit, "offset": offset, "items": [_fine_dict(f) for f in rows]}


@app.post("/api/fines/{fine_id}/pay")
async def pay_fine(
    fine_id: int, request: Request, session: AsyncSession = Depends(get_session)
):
    now = now_utc(request)
    async with WRITE_LOCK:
        await _settle_expired(session, now)
        fine = await session.get(Fine, fine_id)
        if fine is None:
            await session.commit()
            raise HTTPException(status_code=404, detail="Fine not found")
        if fine.status == "paid":
            await session.commit()
            raise HTTPException(status_code=409, detail="Fine already paid")
        fine.status = "paid"
        fine.paid_at = iso_z(now)
        await session.flush()
        result = _fine_dict(fine)
        await session.commit()
        return result


# --------------------------------------------------------------------------- #
# Reminders
# --------------------------------------------------------------------------- #
@app.get("/api/reminders")
async def reminders(
    request: Request,
    segment: str | None = None,
    reader_id: int | None = None,
    book_id: int | None = None,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    session: AsyncSession = Depends(get_session),
):
    if segment is not None and segment not in ("due_soon", "overdue"):
        raise HTTPException(status_code=422, detail="segment must be 'due_soon' or 'overdue'")
    now = now_utc(request)
    await _settle_expired(session, now)
    today = now.date()
    clauses = [Loan.status == "active"]
    if reader_id is not None:
        clauses.append(Loan.reader_id == reader_id)
    if book_id is not None:
        clauses.append(Loan.book_id == book_id)
    stmt = select(Loan)
    for clause in clauses:
        stmt = stmt.where(clause)
    loans = list((await session.execute(stmt)).scalars().all())

    book_ids = {loan.book_id for loan in loans}
    reader_ids = {loan.reader_id for loan in loans}
    books = {
        b.id: b
        for b in (await session.execute(select(Book).where(Book.id.in_(book_ids)))).scalars().all()
    } if book_ids else {}
    readers = {
        r.id: r
        for r in (await session.execute(select(Reader).where(Reader.id.in_(reader_ids)))).scalars().all()
    } if reader_ids else {}

    items = []
    for loan in loans:
        due = date.fromisoformat(loan.due_date)
        days_until = (due - today).days
        if days_until < 0:
            seg = "overdue"
        elif days_until <= 3:
            seg = "due_soon"
        else:
            continue
        if segment is not None and seg != segment:
            continue
        items.append(
            {
                "loan_id": loan.id,
                "book_id": loan.book_id,
                "book_title": books[loan.book_id].title if loan.book_id in books else None,
                "reader_id": loan.reader_id,
                "reader_name": readers[loan.reader_id].name if loan.reader_id in readers else None,
                "due_date": loan.due_date,
                "days_until_due": days_until,
                "segment": seg,
                "renew_count": loan.renew_count,
            }
        )
    items.sort(key=lambda item: (item["due_date"], item["loan_id"]))
    total = len(items)
    start = (page - 1) * page_size
    page_items = items[start : start + page_size]
    await session.commit()
    return {"total": total, "page": page, "page_size": page_size, "items": page_items}
