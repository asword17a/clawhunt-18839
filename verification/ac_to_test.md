# Acceptance criteria → evidence map (ClawHunt #18839)

All results below were produced on the target VM (Linux, Python 3.11.9, Node 20.18.1) on
2026-12-29. Logs live next to this file. Clock pinned with `X-Library-Now: 2026-03-10T09:00:00Z`
unless a test states otherwise.

## A. Platform acceptance criteria

| AC | Requirement | Evidence |
|---|---|---|
| AC1 | A complete **FastAPI + React · requirement change** task: task statement, initial workspace, reference solution, verifier | `task.md` (10 checkable acceptance points); `starter/` (runnable v1 backend + React UI + seed); `solution/` (v2 backend + extended UI); `verifier/` + `verifier/VERIFIER_DESIGN.md`; `PROVENANCE.md`, `LICENSE`, `THIRD_PARTY_LICENSES.md`, this file |
| AC2 | Environment boots standalone and reproduces stably | `scripts/setup.sh` (pinned deps + `package-lock.json` + `requirements.lock`); `scripts/verify.sh` one command; no network at runtime; reference run twice with identical per-test outcomes: `results_run1.txt` == `results_run2.txt` (sha256 `e9f62b3b84ae79b3325a60578f3975aa924ecc0fc9b355e7607baf6bafac2ea2`), `ref_run1.txt` == `ref_run2.txt` (sha256 `9b2ce1ec4cffea399b5ed3a8be635ba7d0062b5287c6797de0fbc75bb089723e`); raw outputs `reference_pytest_run1.txt`, `reference_pytest_run2.txt`, `junit_run1.xml`, `junit_run2.xml` |
| AC3 | Verifier independently designed and reviewed, covers function + regression + correctness + interaction | `verifier/VERIFIER_DESIGN.md`; 29 black-box backend tests (HTTP only) + 12 verifier-owned RTL specs via `test_frontend.py`; review record in `independent_review.md`; alt implementation built from `task.md` only passes 29/29 |
| AC4 | Incomplete / test-evading solutions fail; different correct implementations pass | 6-way matrix below: reference 30 passed, alt 29 passed, starter 23 failed / 6 passed, three mutants rejected |
| AC5 | Provenance and licence statement | `PROVENANCE.md` (original work, synthetic data, no secrets, licence split), `LICENSE` (MIT), `THIRD_PARTY_LICENSES.md` (per-dependency licences) |

## B. `task.md` acceptance points → tests (30 tests)

| # | Acceptance point | Tests |
|---|---|---|
| 1 | v1 contract | `test_v1_contract.py::test_health_books_listing_and_pagination`, `test_book_reader_loan_detail_and_404s`, `test_loans_listing_filters_and_validation`, `test_borrow_and_return_round_trip`, `test_borrow_conflicts_and_validation` |
| 2 | Clock & due dates | `test_clock_rules.py::test_borrow_due_date_rolls_over_weekends_and_holidays`, `test_clock_header_validation_and_default_clock` |
| 3 | R1 renewals | `test_renewals.py::test_renew_extends_due_date_and_marks_loan`, `test_renew_due_date_rolls_over_holiday`, `test_renew_rejects_second_attempt_returned_and_missing`, `test_renew_rejects_overdue_and_reserved_loans`, `test_renew_still_allowed_on_the_due_date` |
| 4 | R2 reservations | `test_reservations.py::test_reservation_requires_no_copies_and_no_duplicates`, `test_queue_positions_follow_fifo_and_cancel_releases`, `test_return_holds_copy_for_queue_head`, `test_hold_expiry_cascades_to_next_reader`, `test_ready_reader_borrows_and_cancel_releases_hold` |
| 5 | R3 fines | `test_fines.py::test_return_overdue_creates_fine_settled_at_return`, `test_fine_is_capped_per_loan`, `test_unpaid_fine_blocks_borrowing_until_paid`, `test_later_fine_uses_renewed_due_date_as_base` |
| 6 | R4 import | `test_import.py::test_import_valid_csv_inserts_all_rows`, `test_import_reports_all_row_errors_and_inserts_nothing`, `test_import_header_errors_and_recovery_after_failures` |
| 7 | R5 reminders | `test_reminders.py::test_reminders_segments_and_sorting`, `test_reminders_filters_pagination_and_bounds` |
| 8 | Legacy compatibility & idempotency | `test_legacy_migration.py::test_v1_database_upgrades_in_place_without_losing_data`, `test_restarts_are_idempotent_and_seed_is_not_duplicated` |
| 9 | Concurrency | `test_concurrency.py::test_concurrent_borrows_never_oversubscribe` |
| 10 | Frontend | `test_frontend.py::test_frontend_component_suites_pass` → `ui_v1_regression.test.jsx` (4 specs) + `ui_v2_features.test.jsx` (8 specs) |

Every test maps to at least one acceptance point; there is no test without a requirement.

## C. Discrimination matrix (`bash scripts/verify.sh`, 2026-12-29)

| Variant | What it is | Result | Log |
|---|---|---|---|
| `verify_reference` | `solution/` (async SQLAlchemy + rules module + React UI) | **30 passed** | `verify_reference.txt` |
| `verify_alt` | `alt/backend` (raw aiosqlite, own tables, single module), backend suite | **29 passed** | `verify_alt.txt` |
| `verify_starter` | untouched v1 starter baseline | 23 failed, 6 passed | `verify_starter.txt` |
| `verify_mutant_no_hold_promotion` | returned copies are never held for waiting readers | 3 failed, 26 passed | `verify_mutant_no_hold_promotion.txt` |
| `verify_mutant_break_v1_contract` | borrow period changed 14 → 30 days | 9 failed, 20 passed | `verify_mutant_break_v1_contract.txt` |
| `verify_mutant_fake_import` | import skips validation, inserts blindly | 3 failed, 26 passed | `verify_mutant_fake_import.txt` |

## D. Third-party reproduction commands

```bash
bash scripts/setup.sh
cd verifier && TARGET_PYTHON="$(cd .. && pwd)/.venv/bin/python" ../.venv/bin/python -m pytest -q
#   -> 30 passed (exit 0); backend only: --ignore=test_frontend.py -> 29 passed
cd .. && bash scripts/verify.sh
#   -> 6 case lines, then "ALL_PASS" (exit 0)
sha256sum verification/results_run1.txt verification/results_run2.txt verification/ref_run1.txt verification/ref_run2.txt
#   -> results pair e9f62b3b…, ref pair 9b2ce1ec… (both pairs identical)
sha256sum -c verification/package_manifest.txt
#   -> every tracked file "OK"
```
