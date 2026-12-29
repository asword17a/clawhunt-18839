# Independent review record (ClawHunt #18839)

- **Date**: 2026-12-29
- **Scope**: the frozen package (`task.md`, `starter/`, `solution/`, `alt/`, `verifier/`, `scripts/`)
- **Reviewer role**: review pass carried out after the reference solution was frozen, using only
  `task.md`, the public HTTP/UI contract and the verifier output as inputs (not the reference
  implementation internals). This is an AI-run review pass, not a human engineer's sign-off.

## Review checklist and conclusions

| # | Check | Conclusion |
|---|---|---|
| 1 | Every requirement in `task.md` has at least one verifiable acceptance point and at least one test | Pass — see `ac_to_test.md` §B (10 points, 30 tests) |
| 2 | Every test traces back to a requirement (no test without a spec clause) | Pass |
| 3 | Verifier is black-box (no imports of candidate code, HTTP only) | Pass — only subprocess launch + `httpx`; frontend via `npm test` on verifier-owned specs |
| 4 | Expectations derived independently of the reference implementation | Pass — `verifier/helpers.py` recomputes dates/fines from rules |
| 5 | A second implementation written from `task.md` alone passes | Pass — `alt/backend` (raw aiosqlite, own tables) passes 29/29 backend tests |
| 6 | Incomplete solutions fail | Pass — starter 23 failed; `no_hold_promotion` 3 failed; `fake_import` 3 failed |
| 7 | Breaking an existing (v1) behaviour fails | Pass — `break_v1_contract` (LOAN_DAYS=30) 9 failed |
| 8 | Boundary values covered | Pass — renew on the due date vs one second later; hold checked at 08:59:59 vs 09:00:01; fine cap at 53 days; year range bounds; pagination bounds |
| 9 | Test isolation and determinism | Pass — temp DB per test, pinned `X-Library-Now`, two full runs byte-identical results (`results_run1/2.txt`) |
| 10 | Legacy data compatibility is tested against a real v1 database | Pass — starter is booted to build the DB, candidate then upgrades it in place |
| 11 | Frontend checks cannot be neutralised by the candidate | Pass — specs are copied from `verifier/frontend_tests/` at run time and removed afterwards |
| 12 | Provenance / licence / no real data or secrets | Pass — synthetic seed with `@example.com`; MIT; dependency licences listed; no credentials |
| 13 | Honest reporting of limits | Pass — `VERIFIER_DESIGN.md` §7 (single-process race test, no latency gate, frontend needs npm, alt has no frontend) |

## Findings and fixes made during the review

1. **alt renew response** — after a successful renewal the alt implementation still returned
   `renewable: true` (the post-update block reason was not recomputed). Fixed in
   `alt/backend/main.py`; alt now passes 29/29.
2. **Verifier UI expectation vs contract** — `ui_v2_features.test.jsx` expected
   `data-reason="already-renewed"` while `task.md` and both implementations use the
   underscore form `already_renewed`. Fixed the spec to the documented contract.
3. **Starter frontend test ambiguity** — the starter's own vitest spec queried a title that
   appears in three places (table row, select option, loans table) with `getByText`; changed
   to `findAllByText` / `getAllByText` so the v1 baseline suite passes deterministically.
4. **Weak mutant** — the first `no_hold_expiry` mutant was rejected by only one test.
   Replaced with `no_hold_promotion` (queue promotion disabled), which fails 3 tests and is a
   more realistic partial implementation.
5. **Frontend harness assertion** — removed a brittle string check on vitest output and kept
   exit-code + `passed` assertion; the temporary `src/__verifier__` directory is always cleaned.

## Residual limits (not defects)

- The package ships no performance/latency gate (SQLite on loopback makes such a gate noisy and
  not part of the acceptance criteria); concurrency coverage is the 20-thread oversubscription
  test.
- Frontend suites require Node 20 + installed `node_modules`; without them the single frontend
  test degrades to a pytest skip (visible in the summary, not silently passing).
