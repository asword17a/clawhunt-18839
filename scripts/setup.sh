#!/usr/bin/env bash
# One-time setup: Python 3.11+ venv with backend + verifier deps, npm deps for both frontends.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

if [ -n "${PYTHON_BIN:-}" ]; then
  PY="$PYTHON_BIN"
elif command -v python3.11 >/dev/null 2>&1; then
  PY="python3.11"
elif [ -x /opt/python3.11/bin/python3.11 ]; then
  PY="/opt/python3.11/bin/python3.11"
else
  PY="python3"
fi
echo "Using Python: $($PY --version)"

if [ ! -x "$ROOT/.venv/bin/python" ]; then
  "$PY" -m venv "$ROOT/.venv"
fi
"$ROOT/.venv/bin/python" -m pip install --quiet --upgrade pip
"$ROOT/.venv/bin/python" -m pip install --quiet \
  -r "$ROOT/solution/backend/requirements.txt" \
  -r "$ROOT/verifier/requirements.txt"

if command -v npm >/dev/null 2>&1; then
  for fdir in "$ROOT/starter/frontend" "$ROOT/solution/frontend"; do
    if [ -f "$fdir/package-lock.json" ]; then
      (cd "$fdir" && npm ci --no-audit --no-fund)
    else
      (cd "$fdir" && npm install --no-audit --no-fund)
    fi
  done
else
  echo "npm not found; frontend component suites will be skipped (degraded mode)"
fi

echo "setup done."
