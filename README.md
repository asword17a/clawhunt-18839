# LibDesk — requirement change on a FastAPI + React library lending app (task package)

A self-contained coding-task package for **FastAPI + React · requirement change**: an existing
"LibDesk" library lending app (v1) must gain five changes — renewals, a reservation queue with
24-hour pickup holds, overdue fines, bulk CSV book import and due/overdue reminders — without
breaking the existing HTTP contract or UI. A black-box verifier and a discrimination matrix
are included.

## Package layout

```
task.md                       full problem statement + 10 checkable acceptance points
starter/
  backend/                    legacy v1 app (FastAPI + sqlite3, single main.py)
  backend/data/seed.json      6 books, 4 readers, 4 loans (synthetic)
  frontend/                   React + Vite UI (v1) with its own vitest suite (4 specs)
solution/
  backend/                    reference v2 implementation (FastAPI + async SQLAlchemy/aiosqlite)
  frontend/                   UI with the new features + vitest suite (7 specs)
alt/backend/                  second independent implementation (raw aiosqlite, own tables)
verifier/                     black-box acceptance tests (pytest + httpx + RTL)
  frontend_tests/             verifier-owned React Testing Library suites (v1 + v2, 12 specs)
  fixtures/seed.json          copy of the seed used by tests
  VERIFIER_DESIGN.md          test design, anti-cheat notes, limits
scripts/
  setup.sh                    create .venv, install Python deps, npm ci both frontends
  make_mutants.py             generate three faulty implementations from solution/
  verify.sh                   run the full 6-way discrimination matrix
verification/                 evidence: reference twice (hashes), starter baseline, mutants, AC map
PROVENANCE.md, LICENSE, THIRD_PARTY_LICENSES.md, requirements.lock
```

## Quickstart (Linux, Python 3.11+, Node 20)

```bash
bash scripts/setup.sh

# run the verifier against the reference solution (30 passed)
cd verifier
TARGET_PYTHON="$(cd .. && pwd)/.venv/bin/python" ../.venv/bin/python -m pytest -q

# full discrimination matrix (reference + alt pass; starter + 3 mutants fail) -> ALL_PASS
bash ../scripts/verify.sh

# run only the backend suite (skip the npm/vitest step)
TARGET_PYTHON="$(cd .. && pwd)/.venv/bin/python" ../.venv/bin/python -m pytest -q --ignore=test_frontend.py

# run against another implementation
TARGET_BACKEND="$(cd .. && pwd)/starter/backend" \
TARGET_PYTHON="$(cd .. && pwd)/.venv/bin/python" ../.venv/bin/python -m pytest -q --ignore=test_frontend.py
```

## Environment variables

| Variable | Default | Meaning |
|---|---|---|
| `LIBRARY_DB` | `<backend>/data/library.db` | SQLite file (a v1 file is upgraded in place) |
| `LIBRARY_SEED` | `<backend>/data/seed.json` | seed JSON used only when the DB has no books |
| `TARGET_BACKEND` | `solution/backend` | implementation under test |
| `TARGET_PYTHON` | current interpreter | interpreter used to spawn `uvicorn` |

Clock injection for tests and reproduction: request header
`X-Library-Now: 2026-03-10T09:00:00Z` (falls back to the server's UTC clock when absent).

## Reference results (Linux, Python 3.11.9, Node 20.18.1, 4 vCPU)

| Variant | Result |
|---|---|
| reference solution (`solution/backend` + `solution/frontend`) | **30 passed** (29 backend + 1 frontend harness running 12 RTL specs) |
| alt implementation (`alt/backend`, backend suite) | **29 passed** |
| starter baseline (backend suite) | 23 failed, 6 passed |
| mutant `no_hold_promotion` | 3 failed, 26 passed |
| mutant `break_v1_contract` | 9 failed, 20 passed |
| mutant `fake_import` | 3 failed, 26 passed |
| two consecutive reference runs | identical per-test outcomes (`verification/results_run1.txt` == `results_run2.txt`, sha256 in `verification/ac_to_test.md`) |
