# Verifier design — LibDesk requirement change

## 1. Goal

Decide from the outside whether a candidate under `solution/` (or any implementation pointed to
by `TARGET_BACKEND`) satisfies `task.md`, with two symmetric properties:

- **no false negatives** — any correct implementation passes, regardless of internal structure,
  table names, ORM or sync/async choice;
- **no false positives** — the v1 starter, partial implementations and test-gaming variants fail.

## 2. Black-box principle

- Tests never import application code. They launch the candidate with
  `<python> -m uvicorn main:app --host 127.0.0.1 --port <free>` and speak HTTP only
  (`httpx`, `trust_env=False` so host proxies cannot break loopback calls).
- Expected values (due dates, closed-day roll-forward, fine amounts, queue positions, reminder
  segments, import error triples) are derived by independent pure functions in `helpers.py`
  from the rules written in `task.md` — never from the reference implementation's output.
- Every test gets its own temp directory, fresh SQLite file and seed copy through
  `LIBRARY_DB` / `LIBRARY_SEED`; the checked-in seed is never mutated and tests never share
  state. `X-Library-Now` pins the business clock so no test depends on the wall clock.
- The v1 seed is the only fixed data; ids 1..6 (books), 1..4 (readers), 1..4 (loans) are part
  of the fixture contract.

## 3. Harness (`conftest.py`)

- `make_env_for(db_path, workdir)` copies `fixtures/seed.json` and exports `LIBRARY_DB`,
  `LIBRARY_SEED`, `PYTHONDONTWRITEBYTECODE=1`.
- `running_server(env, backend=None)` picks a free port, starts uvicorn, waits for **TCP
  readiness first** and only then polls `GET /api/health` (two-phase wait avoids flaky
  startup), and always terminates the child process. It accepts an explicit `backend` so the
  legacy-upgrade test can boot the shipped starter and the candidate against the same DB file.
- `TARGET_BACKEND` selects the candidate; `TARGET_PYTHON` selects the interpreter.

## 4. Test suites (29 backend tests + 1 frontend harness test)

| File | Tests | What it verifies |
|---|---|---|
| `test_v1_contract.py` | 5 | AC1: health, books pagination/`q`/bounds, detail 404s, readers, loans filters/pagination, borrow + return round trip, borrow conflicts |
| `test_clock_rules.py` | 2 | AC2: `X-Library-Now` drives borrowed_on/due_date; weekend and holiday roll-forward; invalid header 422; default clock |
| `test_renewals.py` | 5 | AC3: +14 due date, holiday roll-forward, single-renewal limit, conflict precedence (returned → already_renewed → overdue → reserved), due-date boundary, missing loan 404 |
| `test_reservations.py` | 5 | AC4: reservation only when no copy free, duplicate 409, FIFO positions, return → 24h hold for queue head, exact expiry boundary and cascade, cancel releases hold, held reader borrows and consumes hold, waiting reader cannot jump queue |
| `test_fines.py` | 4 | AC5: 50 cents/day from return date, 1500 cap, fine list/pay, unpaid blocks borrow, fine base follows renewed due date |
| `test_import.py` | 3 | AC6: valid CSV (hyphenated ISBN normalized, ids continue, immediately borrowable), full error report across rows with all-or-nothing rollback (checksum, year, copies, required, column count, in-file and in-library duplicates), header/empty errors + successful recovery |
| `test_reminders.py` | 2 | AC7: due_soon (0..3 days) vs overdue segments, sorting, filters, pagination, bounds |
| `test_legacy_migration.py` | 2 | AC8: genuine v1 DB upgraded in place (no re-seed, new features work, state survives restart), fresh-DB restarts never duplicate seed rows |
| `test_concurrency.py` | 1 | AC9: 20 parallel borrows of a one-copy book → exactly one 201, nineteen 409 |
| `test_frontend.py` | 1 | AC10: runs the verifier-owned vitest suites and asserts they pass |

## 5. Frontend checks (anti-cheat)

`test_frontend.py` copies `verifier/frontend_tests/*.test.jsx` into the candidate's
`frontend/src/__verifier__/` and runs `npm test -- src/__verifier__`; the directory is removed
afterwards. Because the tests live in the verifier and are copied at run time, a candidate
cannot pass by weakening or deleting its own test files. The specs interact with the UI only
through the documented hooks (labels, button names, `data-testid` attributes) and mock
`fetch` at the `/api/...` boundary:

- `ui_v1_regression.test.jsx` (4 specs): books/readers/loans render, status filter request,
  borrow form POST, return POST.
- `ui_v2_features.test.jsx` (8 specs): renew button disabled state + `data-reason`
  (`already_renewed`, `overdue`), renew POST, fine notice amount after returning a late loan,
  reservation queue positions + cancel DELETE, reminder segments, fine payment POST, import
  error table (line/field/code), import success count.

When `npm` or `node_modules` is unavailable the test degrades to an explicit pytest skip and
the degradation is reported in the pytest summary (documented limit, see §7).

## 6. Discrimination matrix (`scripts/verify.sh`)

| Variant | What it is | Expected |
|---|---|---|
| `verify_reference` | `solution/` (async SQLAlchemy + layered rules + React) | all pass |
| `verify_alt` | `alt/backend` (raw aiosqlite, own tables `alt_renewals`/`alt_holds`/`alt_fines`, single module), backend suite | all pass |
| `verify_starter` | untouched v1 starter | fails |
| `verify_mutant_no_hold_promotion` | `_promote_waiting` returns False (no holds ever start) | fails |
| `verify_mutant_break_v1_contract` | `LOAN_DAYS = 30` (v1 borrow period changed) | fails |
| `verify_mutant_fake_import` | import skips validation and inserts blindly (test evasion) | fails |

Each run writes `verification/verify_<case>.txt`; the script prints `ALL_PASS` and exits 0
only if the matrix is exactly as expected.

## 7. Limits

- SQLite + single uvicorn process: the concurrency test targets logical races (availability
  check + insert) under 20 threads; it is not a throughput or latency benchmark.
- The clock is injected through `X-Library-Now`; tests never assert wall-clock behaviour beyond
  "a request without the header still works".
- Frontend specs rely on the UI hooks defined in `task.md` (labels, `data-testid`s). A correct
  implementation must expose those hooks; styling, layout and extra features are unconstrained.
- The frontend suites are not run against `alt/backend` (it has no frontend); `verify.sh` runs
  the alt case with `--ignore=test_frontend.py`.
