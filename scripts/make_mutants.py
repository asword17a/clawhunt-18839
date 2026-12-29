#!/usr/bin/env python3
"""Generate faulty implementations (mutants) from the reference solution.

Used by scripts/verify.sh to prove the verifier rejects incomplete or cheating
solutions (acceptance criterion: discrimination).

Mutants:
  no_hold_promotion  - returned copies are never held for waiting readers (partial defect)
  break_v1_contract  - borrow period changed to 30 days (breaks the v1 contract)
  fake_import        - CSV import skips all validation and inserts blindly (test evasion)
"""
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "solution" / "backend"


def fresh(dst: Path) -> Path:
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(SRC, dst, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db"))
    return dst


def patch_text(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    if old not in text:
        raise SystemExit(f"patch anchor not found in {path}: {old!r}")
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


FAKE_VALIDATE = '''        rows, errors = [], []
        _lines = [ln for ln in payload.csv_text.splitlines() if ln.strip()][1:]
        for _ln in _lines:
            _parts = [_p.strip() for _p in _ln.split(",")]
            if len(_parts) >= 6:
                rows.append({
                    "isbn": _parts[0],
                    "title": _parts[1],
                    "author": _parts[2],
                    "year": int(_parts[3]) if _parts[3].isdigit() else 0,
                    "category": _parts[4],
                    "total_copies": int(_parts[5]) if _parts[5].isdigit() else 1,
                })
'''


def main() -> None:
    out = Path(sys.argv[1]).resolve()
    out.mkdir(parents=True, exist_ok=True)

    # 1) partial defect: waiting readers are never promoted, so holds never start
    m = fresh(out / "no_hold_promotion" / "backend")
    patch_text(
        m / "app" / "main.py",
        "async def _promote_waiting(session: AsyncSession, book_id: int, base: datetime) -> bool:\n",
        "async def _promote_waiting(session: AsyncSession, book_id: int, base: datetime) -> bool:\n"
        "    return False  # mutant: never hold a copy for waiting readers\n",
    )

    # 2) breaks the v1 contract: loans now run for 30 days instead of 14
    m = fresh(out / "break_v1_contract" / "backend")
    patch_text(m / "app" / "config.py", "LOAN_DAYS = 14", "LOAN_DAYS = 30")

    # 3) cheating import: skips validation, inserts blindly
    m = fresh(out / "fake_import" / "backend")
    patch_text(
        m / "app" / "main.py",
        "        rows, errors = rules.validate_import_csv(\n"
        "            payload.csv_text, existing, current_year=now.date().year\n"
        "        )\n",
        FAKE_VALIDATE,
    )

    print("mutants generated in", out)


if __name__ == "__main__":
    main()
