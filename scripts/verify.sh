#!/usr/bin/env bash
# Full discrimination matrix:
#   - reference solution: every test must PASS
#   - second independent implementation (alt/backend): backend suite must PASS
#   - legacy starter baseline: must FAIL (unfinished work)
#   - three mutants: each must FAIL (verifier rejects them)
# Logs go to verification/verify_*.txt; exit code 0 iff the matrix is as expected.
set -uo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PY="${PYTHON:-$ROOT/.venv/bin/python}"
if [ ! -x "$PY" ]; then
  echo "venv not found at $PY - run scripts/setup.sh first" >&2
  exit 2
fi
export TARGET_PYTHON="$PY"
LOG_DIR="$ROOT/verification"
mkdir -p "$LOG_DIR"
PYTEST_FLAGS=(-q -p no:cacheprovider)

LAST_RC=0
run_case() {
  local name="$1"; shift
  ( cd "$ROOT/verifier" && "$@" ) > "$LOG_DIR/$name.txt" 2>&1
  LAST_RC=$?
  printf '%-36s exit=%d  %s\n' "$name" "$LAST_RC" "$(tail -1 "$LOG_DIR/$name.txt")"
}

echo "== positive controls (must pass) =="
run_case verify_reference "$PY" -m pytest "${PYTEST_FLAGS[@]}"
REF_RC=$LAST_RC
run_case verify_alt env TARGET_BACKEND="$ROOT/alt/backend" "$PY" -m pytest "${PYTEST_FLAGS[@]}" --ignore=test_frontend.py
ALT_RC=$LAST_RC

echo "== negative controls (must fail) =="
run_case verify_starter env TARGET_BACKEND="$ROOT/starter/backend" "$PY" -m pytest "${PYTEST_FLAGS[@]}" --ignore=test_frontend.py
STARTER_RC=$LAST_RC

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
"$PY" "$ROOT/scripts/make_mutants.py" "$TMP/mutants" >/dev/null
declare -A MUT_RC=()
for m in no_hold_promotion break_v1_contract fake_import; do
  run_case "verify_mutant_$m" env TARGET_BACKEND="$TMP/mutants/$m/backend" "$PY" -m pytest "${PYTEST_FLAGS[@]}" --ignore=test_frontend.py
  MUT_RC[$m]=$LAST_RC
done

echo
echo "== summary =="
OK=1
if [ "$REF_RC" -ne 0 ]; then echo "FAIL: reference solution did not pass"; OK=0; else echo "OK: reference solution passed"; fi
if [ "$ALT_RC" -ne 0 ]; then echo "FAIL: alternative implementation did not pass"; OK=0; else echo "OK: alternative implementation passed"; fi
if [ "$STARTER_RC" -eq 0 ]; then echo "FAIL: starter baseline unexpectedly passed"; OK=0; else echo "OK: starter baseline failed as expected"; fi
for m in no_hold_promotion break_v1_contract fake_import; do
  if [ "${MUT_RC[$m]}" -eq 0 ]; then echo "FAIL: mutant $m unexpectedly passed"; OK=0; else echo "OK: mutant $m rejected"; fi
done
if [ "$OK" -eq 1 ]; then echo "ALL_PASS"; else echo "MATRIX_FAILED"; fi
exit $((1 - OK))
