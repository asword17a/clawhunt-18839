"""AC10: candidate frontend passes the verifier-owned React Testing Library
suites (v1 regression + new requirement-change features).

The verifier copies its own test files into ``<candidate frontend>/src/__verifier__``
so candidates cannot weaken the checks by editing tests. Requires npm and
node_modules; degrades to an explicit pytest.skip when they are unavailable
(documented in VERIFIER_DESIGN.md).
"""
import shutil
import subprocess
from pathlib import Path

import pytest

from conftest import TARGET_BACKEND, VERIFIER_DIR

FRONTEND_DIR = TARGET_BACKEND.parent / "frontend"
SOURCE_TESTS = VERIFIER_DIR / "frontend_tests"
TARGET_TESTS = FRONTEND_DIR / "src" / "__verifier__"


def test_frontend_component_suites_pass():
    npm = shutil.which("npm")
    if npm is None:
        pytest.skip("npm not found on PATH; frontend interaction checks skipped (degraded)")
    if not (FRONTEND_DIR / "node_modules").exists():
        pytest.skip(
            "frontend/node_modules missing; run `npm ci` inside frontend/ to enable the "
            "component suites (degraded)"
        )
    if not (FRONTEND_DIR / "src" / "App.jsx").exists():
        pytest.fail(f"{FRONTEND_DIR / 'src' / 'App.jsx'} is missing")

    if TARGET_TESTS.exists():
        shutil.rmtree(TARGET_TESTS)
    TARGET_TESTS.mkdir(parents=True)
    try:
        for file in sorted(SOURCE_TESTS.glob("*.test.jsx")):
            shutil.copyfile(file, TARGET_TESTS / file.name)
        result = subprocess.run(
            [npm, "test", "--", "src/__verifier__"],
            cwd=str(FRONTEND_DIR),
            capture_output=True,
            text=True,
            timeout=300,
        )
        output = (result.stdout or "") + "\n" + (result.stderr or "")
        assert result.returncode == 0, output[-4000:]
        assert "passed" in output
    finally:
        shutil.rmtree(TARGET_TESTS, ignore_errors=True)
