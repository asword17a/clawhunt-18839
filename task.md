# LibDesk — requirement change on a FastAPI + React library lending app

## Background

`starter/` contains **LibDesk v1**, a small but working library lending application:

- backend: FastAPI in a single module (`starter/backend/main.py`) over a local SQLite file;
- frontend: React + Vite UI (`starter/frontend`) showing books, readers and loans, with a
  borrow form and a return button.

The product owner now wants **five new capabilities** on top of v1 without breaking anything
that already exists:

| ID | Feature |
|---|---|
| R1 | Renewals (one per loan, blocked when overdue / reserved / already renewed; due date rolls over closed days) |
| R2 | Reservation queue with 24-hour pickup holds and FIFO positions |
| R3 | Overdue fines (per day, capped, settled on return, unpaid fines block borrowing) |
| R4 | Bulk CSV import of books with line-level validation errors and all-or-nothing semantics |
| R5 | Due-soon / overdue reminder list (server) + UI wiring for all of the above (client) |

Your job is to implement the change in `solution/` and keep the v1 contract and the v1 UI
behaviour intact.

## Repository layout (what you are given)

```
starter/
  backend/main.py              legacy v1 single-file FastAPI + sqlite3 service
  backend/data/seed.json       6 books, 4 readers, 4 loans (synthetic seed data)
  backend/requirements.txt
  frontend/                    React + Vite UI (v1) with its own vitest suite
solution/                      put your implementation here (backend/ and frontend/)
verifier/                      black-box acceptance tests (read them, do not modify)
scripts/                       setup.sh, verify.sh, make_mutants.py
alt/                           a second independent implementation (used by verify.sh)
verification/                  evidence logs
```

## Runtime contract

### Entry point and environment

- `solution/backend/main.py` must expose `app`; started as
  `uvicorn main:app --host 127.0.0.1 --port <port>` from `solution/backend`.
- `LIBRARY_DB` (default `solution/backend/data/library.db`): path of the SQLite file.
- `LIBRARY_SEED` (default `solution/backend/data/seed.json`): seed JSON copied into a brand-new
  database (only when the database has no books yet; never duplicate rows on restart).
- `solution/frontend/src/App.jsx` must keep default-exporting the root React component and use
  relative `/api/...` URLs.
- Python 3.11+, Node 20; no network at runtime, no auth, loopback only.

### Injectable UTC clock

Every request may carry the header `X-Library-Now: <ISO-8601 datetime>` (for example
`2026-03-10T09:00:00Z`). When present the service treats that instant as "now"; when absent
it uses the server's current UTC time. A malformed header returns `422` with detail
`Invalid X-Library-Now header`. All business dates are the UTC calendar date of "now".
The v1 starter ignores the header; v2 must honour it on every endpoint.

### Library calendar and constants

- The library is **closed** on Saturdays, Sundays, and on **January 1, May 1 and October 1**
  (every year).
- A **closed day** is never a due date: whenever a rule produces a due date that falls on a
  closed day, roll it forward day by day to the next open day.
- `LOAN_DAYS = 14`, `RENEW_DAYS = 14`, `HOLD_HOURS = 24`,
  `FINE_PER_DAY_CENTS = 50`, `FINE_CAP_CENTS = 1500` (per loan).
- Availability of a book is **derived**, never a stale counter:
  `available_copies = total_copies − active_loans − ready_reservations` (never below 0).

### Error body convention

Errors are JSON with a human-readable `detail` string. Exact `detail` values are part of the
contract where listed below. Request-body validation failures are `422` (FastAPI default).
Resource-missing is `404`, business-rule conflicts are `409`.

## v1 contract to preserve (now with the injectable clock)

All list endpoints: `limit` default 50, `1..100`; `offset` default 0, `>= 0`; out of range →
`422`. List responses: `{"total", "limit", "offset", "items"}`, `items` ordered by `id` asc,
`total` counts all matching rows before pagination.

1. `GET /api/health` → `200 {"status": "ok"}`.
2. `GET /api/books?q=&limit=&offset=` → Book page. Optional `q` matches title or author
   (case-insensitive substring) or ISBN substring.
   Book object: `{"id", "isbn", "title", "author", "year", "category", "total_copies",
   "available_copies"}`.
3. `GET /api/books/{book_id}` → Book, or `404 {"detail": "Book not found"}`.
4. `GET /api/readers?limit=&offset=` → Reader page.
   Reader object: `{"id", "name", "email", "card_no"}`.
5. `GET /api/readers/{reader_id}` → Reader, or `404 {"detail": "Reader not found"}`.
6. `GET /api/loans?status=&reader_id=&book_id=&limit=&offset=` → Loan page.
   `status` ∈ `active | returned`, anything else → `422`.
7. `GET /api/loans/{loan_id}` → Loan, or `404 {"detail": "Loan not found"}`.
8. `POST /api/loans` body `{"book_id": int, "reader_id": int}` → `201` Loan.
   - `404 {"detail": "Book not found"}` / `404 {"detail": "Reader not found"}`.
   - `409 {"detail": "Reader has unpaid fines"}` (R3) when the reader has any unpaid fine.
   - If the reader has a **ready** reservation (hold) for that book, the loan consumes it
     (reservation becomes `fulfilled`) even when `available_copies` is 0.
   - Otherwise a free copy is required, else `409 {"detail": "No copies available"}`.
   - `borrowed_on` = UTC date of "now"; `due_date` = `borrowed_on + 14 days`, rolled forward
     over closed days; `status = "active"`, `returned_on = null`, `renew_count = 0`.
9. `POST /api/loans/{loan_id}/return` → `200` Loan (same body as GET, plus `"fine"`).
   - `404 {"detail": "Loan not found"}`; already returned → `409 {"detail": "Loan already returned"}`.
   - Sets `status="returned"`, `returned_on` = today's UTC date.
   - If overdue (today > `due_date`), creates an unpaid fine (R3) and returns it in `"fine"`;
     otherwise `"fine": null`.
   - After the return, if a copy is free and readers are waiting, the earliest waiting
     reservation becomes `ready` (R2), starting from the return instant.

Loan object (v2 fields added; v1 fields unchanged):

```json
{"id": 1, "book_id": 1, "reader_id": 1, "borrowed_on": "2026-02-25", "due_date": "2026-03-11",
 "returned_on": null, "status": "active", "renew_count": 0,
 "renewable": true, "renew_block_reason": null}
```

`renewable` / `renew_block_reason` are derived for the current clock and reservation state:

- `renew_block_reason` is `null` when renewable, otherwise the first matching rule in this
  precedence order:
  1. `returned` — loan is not active;
  2. `already_renewed` — `renew_count >= 1`;
  3. `overdue` — today > `due_date`;
  4. `reserved` — the book has an active reservation (`waiting` or `ready`) held by **another**
     reader.
- `renewable` is `true` iff `renew_block_reason` is `null`.
- These two fields must be present on every Loan representation (list, detail, create, renew,
  return).

## New requirements

### R1 — Renewals

`POST /api/loans/{loan_id}/renew` → `200` updated Loan.

- `404 {"detail": "Loan not found"}`.
- Business-rule conflicts (`409`) with detail:
  - `"Loan already returned"` (not active),
  - `"Loan already renewed"` (`renew_count >= 1`; a loan may be renewed **at most once**),
  - `"Overdue loan cannot be renewed"` (today > `due_date`; the due date itself is still
    renewable),
  - `"Book is reserved by another reader"` (any `waiting`/`ready` reservation of that book
    belongs to another reader).
- On success: `due_date` = `current due_date + 14 days`, rolled forward over closed days;
  `renew_count += 1`; `renewable=false`, `renew_block_reason="already_renewed"`.
- A later return/fine uses the **new** due date as its base.

### R2 — Reservation queue and pickup holds

Reservation object:
`{"id", "book_id", "reader_id", "status", "position", "created_at", "ready_at", "expires_at"}`
- `status` ∈ `waiting | ready | expired | cancelled | fulfilled` (`fulfilled` when the reader
  borrowed the held copy; `expired` when the 24h hold was missed).
- `position`: 1-based position among the book's active reservations (`waiting` + `ready`)
  ordered by reservation `id` ascending; `null` for non-active reservations.
- `created_at` / `ready_at` / `expires_at`: UTC ISO-8601 seconds with trailing `Z`, e.g.
  `2026-03-10T09:00:00Z`; `ready_at`/`expires_at` are `null` unless the hold is/was ready.

Endpoints:

1. `POST /api/books/{book_id}/reservations` body `{"reader_id": int}` → `201` Reservation.
   - `404 "Book not found"` / `404 "Reader not found"`.
   - `409 {"detail": "Copies are available"}` when `available_copies > 0` (reservations are only
     allowed when no copy is free).
   - `409 {"detail": "Reader already has an active reservation for this book"}` when the same
     reader already has a `waiting`/`ready` reservation for that book.
   - New reservations start as `waiting`, `created_at` = now, `ready_at`/`expires_at` null,
     `position` = its place at the end of the active queue.
2. `GET /api/books/{book_id}/reservations` → `200 {"book_id", "total", "items"}` listing the
   book's **active** reservations (`waiting` then `ready` in queue order) with positions;
   `404 "Book not found"`.
3. `GET /api/readers/{reader_id}/reservations?status=&limit=&offset=` → `200 {"reader_id",
   "total", "limit", "offset", "items"}` for one reader (all statuses unless `status` is given;
   unknown status → `422`; `404 "Reader not found"`); ordered by `id` asc.
4. `DELETE /api/reservations/{reservation_id}` → `200` cancelled Reservation (`position: null`).
   - `404 {"detail": "Reservation not found"}`;
   - `409 {"detail": "Reservation is not active"}` if it is not `waiting`/`ready`;
   - cancelling a `ready` reservation releases the held copy immediately to the queue.

Queue / hold rules (evaluated against the request clock, lazily on every request):

- A reservation becomes `ready` — starting a 24-hour hold — only when a copy is free **and**
  the reader is the earliest `waiting` reservation of that book.
- Hold start time: the moment the copy became free — i.e. the return instant, the cancel
  instant, or (when a hold expires) the **expiry instant** of the previous hold.
  `ready_at` = that instant, `expires_at` = `ready_at + 24h`.
- A `ready` reservation whose `expires_at <= now` becomes `expired`; the freed copy goes to the
  next waiting reader with `ready_at` = that `expires_at` and `expires_at` = +24h (this cascade
  repeats for as long as holds keep expiring in the past). If nobody is waiting, the copy is
  simply available again.
- A held copy is not available to anybody else: other readers get
  `409 "No copies available"` until the hold is fulfilled, cancelled or expired.
- A `ready` reader borrowing the book (`POST /api/loans`) consumes the hold (`fulfilled`) and
  starts a normal loan.

### R3 — Overdue fines

Fine object: `{"id", "loan_id", "reader_id", "amount_cents", "days_overdue", "status",
"created_at", "paid_at"}` with `status` ∈ `unpaid | paid`.

- On `POST /api/loans/{id}/return`: `days_overdue = max(0, today − due_date)` in days;
  if `days_overdue > 0`, `amount_cents = min(days_overdue × 50, 1500)` and one `unpaid` fine
  is created (`created_at` = now, `paid_at` null) and returned in the loan response's `"fine"`.
  Non-overdue returns create nothing (`"fine": null`). A loan can have at most one fine.
- `POST /api/loans` for a reader with any `unpaid` fine → `409 {"detail": "Reader has unpaid fines"}`.
- `GET /api/fines?status=&reader_id=&loan_id=&limit=&offset=` → Fine page
  `{"total", "limit", "offset", "items"}`, ordered by `id` asc; `status` ∈ `unpaid | paid`,
  anything else → `422`.
- `POST /api/fines/{fine_id}/pay` → `200` Fine with `status="paid"`, `paid_at` = now.
  - `404 {"detail": "Fine not found"}`; already paid → `409 {"detail": "Fine already paid"}`.
- Fines are always computed from the loan's **current** `due_date` (so a renewal moves the base
  for any later overdue period).

### R4 — Bulk CSV book import

`POST /api/books/import` body `{"csv_text": "<entire CSV file content>"}`.

- Header line (line 1, exact column names and order):
  `isbn,title,author,year,category,total_copies`. Anything else → `422` report containing
  `(line=1, field="header", code="invalid_header")`; empty/whitespace-only text →
  `(line=1, field="csv", code="empty_csv")`.
- One record per line; blank lines are ignored; CSV quoting is supported. Physical line numbers
  are 1-based and include the header (first data line is line 2).
- Row validation — collect **all** errors for **all** rows, sorted by `(line, field, code)`:

| Field | Rule | `code` |
|---|---|---|
| `row` | exactly 6 columns | `column_count` |
| `isbn` | required | `required` |
| `isbn` | 13 digits after removing `-` and spaces | `isbn_format` |
| `isbn` | valid ISBN-13 check digit | `isbn_checksum` |
| `isbn` | not already in the library and not earlier in the same file | `duplicate_isbn` |
| `title` | required, ≤ 200 chars | `required` / `too_long` |
| `author` | required, ≤ 120 chars | `required` / `too_long` |
| `year` | integer, `1900 <= year <= current UTC year` | `not_integer` / `year_range` |
| `category` | required, ≤ 50 chars | `required` / `too_long` |
| `total_copies` | integer, `1..100` | `not_integer` / `copies_range` |

- **All-or-nothing**: if there is at least one error → `422` with body
  `{"detail": "Books import validation failed", "imported": 0, "errors": [{"line": 2,
  "field": "isbn", "code": "isbn_checksum", "message": "..."}]}` and **no book is inserted**.
- If everything is valid → `201 {"imported": n, "books": [Book, ...]}`; books are inserted in
  file order with consecutive ids after the current maximum, ISBN stored normalized (digits
  only), `available_copies = total_copies`.

### R5 — Reminders and UI

`GET /api/reminders?segment=&reader_id=&book_id=&page=&page_size=` → `200
{"total", "page", "page_size", "items"}`.

- `page` default 1, `>= 1`; `page_size` default 20, `1..100`; out of range → `422`.
- `segment` optional ∈ `due_soon | overdue`; anything else → `422`.
- Considers **active** loans only. `days_until_due = (due_date − today)` in days:
  - `days_until_due < 0` → segment `overdue`;
  - `0 <= days_until_due <= 3` → segment `due_soon`;
  - larger values are not reminders.
- Optional filters `reader_id`, `book_id` combine with `segment`; `total` counts all matches
  before pagination.
- Sorted by `due_date` ascending, then `loan_id` ascending.
- Item: `{"loan_id", "book_id", "book_title", "reader_id", "reader_name", "due_date",
  "days_until_due", "segment", "renew_count"}`.

#### Frontend (`solution/frontend/src/App.jsx`)

Extend the v1 UI. On mount it must load and render books, readers, loans, unpaid fines and
reminders (all with `/api/...`). Required elements (stable hooks, because component tests
address them):

| Feature | Requirement |
|---|---|
| v1 regression | keep Borrow form (`Reader`, `Book` selects, `Borrow book` button), `Loan status` filter, `Return` buttons, books table |
| Renew button | per loan: `<button data-testid="renew-btn-{loan_id}" disabled={!loan.renewable} data-reason="{loan.renew_block_reason or empty}">`; click → `POST /api/loans/{id}/renew` then refresh |
| Fine notice | after a return whose response has a non-null `fine`: render `data-testid="fine-notice"` with `data-amount-cents="{fine.amount_cents}"` and text containing the amount, e.g. `3.00` |
| Reservation queue | per book a `Queue` button `data-testid="queue-btn-{book_id}"` loading `GET /api/books/{id}/reservations`; container `data-testid="reservation-queue"`; each row `data-testid="reservation-row-{res_id}"` containing `data-testid="reservation-position-{res_id}"` with `data-position="{position}"`; cancel button `data-testid="cancel-reservation-{res_id}"` → `DELETE /api/reservations/{res_id}` |
| Reserve | per book a `Reserve` button `data-testid="reserve-btn-{book_id}"` using the selected reader (`POST /api/books/{id}/reservations`) |
| Unpaid fines panel | rows `data-testid="fine-row-{fine_id}"` with `data-amount-cents="{amount_cents}"`; pay button `data-testid="pay-fine-btn-{fine_id}"` → `POST /api/fines/{id}/pay` |
| Reminders panel | list `data-testid="reminders-list"`; rows `data-testid="reminder-row-{loan_id}"` with `data-segment="{segment}"` (no element when there are no reminders) |
| Import panel | textarea labelled `Books CSV`, button `Import books` → `POST /api/books/import`; on success `data-testid="import-success"` with `data-imported="{n}"`; on 422 error body render `data-testid="import-errors"` table with rows `data-testid="import-error-row-{i}"` carrying `data-line`, `data-field`, `data-code` |

## Data compatibility and idempotent upgrade

- A database file created by the v1 starter (tables `books`, `readers`, `loans`, with the v1
  columns) must be accepted **in place** by v2: all v1 rows stay readable, and the new features
  work on top of them. The upgrade must run automatically at startup, be idempotent, and must
  never duplicate seed rows. (Where the new state lives — extra columns or new tables — is up
  to you; the verifier only uses the HTTP API and restarts the server.)
- Restarting the server any number of times on the same database must keep exactly the data
  that was there (no duplicated books/readers/loans).
- Concurrent `POST /api/loans` requests must not oversubscribe: 20 parallel borrow requests for
  a one-copy book yield exactly one `201` and nineteen `409` responses.

## Constraints / non-goals

- No authentication, no external services, no network at runtime, no real personal data.
- Extra response fields are allowed but must not replace required ones.
- Do not modify the verifier or its fixtures.

## How to run

```bash
bash scripts/setup.sh
cd verifier
TARGET_PYTHON="$(cd .. && pwd)/.venv/bin/python" ../.venv/bin/python -m pytest -q   # reference: 30 passed
bash ../scripts/verify.sh                                                           # 6-way matrix -> ALL_PASS
```

## Acceptance points (all are checkable)

1. **v1 contract** — health, books (pagination/`q`/bounds), readers, loans (filters, pagination,
   404s) and borrow/return behaviour unchanged.
2. **Clock & due dates** — `X-Library-Now` controls every date; borrow due date = +14 days with
   weekend/holiday roll-forward; invalid header → 422; default clock works without the header.
3. **R1 renewals** — due date +14 with roll-over; exactly one renewal; conflicts (returned,
   already renewed, overdue, reserved) return 409 with the specified details; due date itself
   is still renewable.
4. **R2 reservations** — reservation only when no copy is free; duplicate prevention; FIFO
   positions; return holds the copy for the queue head for exactly 24h; expiry cascades to the
   next reader and finally frees the copy; cancel releases a hold; held reader borrowing
   consumes the hold; waiting readers cannot jump the queue.
5. **R3 fines** — settled on return at 50 cents/day capped at 1500; fine list/pay endpoints;
   unpaid fine blocks borrowing until paid; later fines use the renewed due date.
6. **R4 import** — valid CSV inserts all rows (hyphenated ISBN normalized) and returns the new
   books; any invalid row yields a 422 report with every `(line, field, code)` and inserts
   nothing; header/empty/duplicate-ISBN errors covered; a later valid file still succeeds.
7. **R5 reminders** — three-day window, overdue segment, sorting, filters, pagination, bounds.
8. **Legacy compatibility & idempotency** — a v1 database is upgraded in place with no data
   loss; restarts never duplicate rows; new state persists across restarts.
9. **Concurrency** — 20 parallel borrows of a one-copy book: exactly one success.
10. **Frontend** — React component tests cover the v1 regression plus renew disabled state and
    reason, renew action, fine notice, reservation queue positions/cancel, reminders, fine
    payment and the import error table.
