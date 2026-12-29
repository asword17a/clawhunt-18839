"""Runtime configuration (environment variables with local defaults)."""
from __future__ import annotations

import os
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent

# SQLite file used by the service. A v1 database created by the starter is
# accepted as-is: the schema is upgraded in place, idempotently, at startup.
DB_PATH = Path(os.environ.get("LIBRARY_DB") or (BACKEND_DIR / "data" / "library.db"))

# Seed data used only when the database has no books yet.
SEED_PATH = Path(os.environ.get("LIBRARY_SEED") or (BACKEND_DIR / "data" / "seed.json"))

# Business rules (single source of truth; see task.md).
LOAN_DAYS = 14
RENEW_DAYS = 14
HOLD_HOURS = 24
FINE_PER_DAY_CENTS = 50
FINE_CAP_CENTS = 1500

# Public holidays on which the library is closed (every year).
CLOSED_MONTH_DAYS = frozenset({(1, 1), (5, 1), (10, 1)})

DATABASE_URL = f"sqlite+aiosqlite:///{DB_PATH.as_posix()}"
