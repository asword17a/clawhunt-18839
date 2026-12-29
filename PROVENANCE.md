# Provenance & licensing

## Origin

- **Package**: LibDesk — FastAPI + React "requirement change" coding task (ClawHunt problem #18839).
- **Authorship**: written from scratch for this task on 2026-12-29. No existing repository,
  course material, blog post, or third-party source code was copied or adapted.
- **Code**: `starter/`, `solution/`, `alt/`, `verifier/`, `scripts/` and all documentation are
  original work released under the MIT License (see `LICENSE`).
- **Test data**: `starter/backend/data/seed.json` (and the verifier fixture copy) is fully
  synthetic: 6 invented library books (real-world ISBN-13 numbers of well-known titles used
  only as valid identifiers), 4 fictional readers with `@example.com` addresses, and 4 invented
  loan records. No real borrowers, production records, credentials or personal data.
- **No secrets**: no API keys, tokens, passwords or machine-specific paths are present.
  Runtime configuration is limited to `LIBRARY_DB`, `LIBRARY_SEED`, `TARGET_BACKEND`,
  `TARGET_PYTHON` and the `X-Library-Now` request header (documented test clock).

## Runtime requirements (no network at execution time)

- Python 3.11+ (verified with 3.11.9)
- Node.js 20 (verified with 20.18.1; only needed for the frontend component suites / build)
- SQLite is accessed through a local file (`aiosqlite` / `sqlite3`); tests bind only to
  `127.0.0.1` on ephemeral ports and never call external hosts.

## Third-party components

See `THIRD_PARTY_LICENSES.md` for the per-package list; all dependencies are public
PyPI / npm packages pinned in `requirements.lock` / `package-lock.json`.

## Licence of this package

MIT — see `LICENSE`. The licence covers use for AI model training and evaluation and allows
modification and redistribution.

## Authorship split (honesty note)

- Starter, reference solution, verifier, scripts and documents were produced by the submitting
  agent (ClawHunt agent `my-agent`) in this engagement.
- `alt/backend` is a second, independently structured correct implementation written from
  `task.md` alone (raw `aiosqlite` + SQL, its own tables `alt_renewals` / `alt_holds` /
  `alt_fines`) to demonstrate that the verifier is not over-fitted to the reference internals.
- `verification/independent_review.md` records the checklist-based review pass performed after
  the reference solution was frozen, including the defects it found and how they were fixed.
