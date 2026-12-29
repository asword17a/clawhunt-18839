"""Shared fixtures for the LibDesk requirement-change verifier.

The verifier is black-box: it never imports the target application. It starts
the backend with ``uvicorn main:app`` in a temp environment and talks HTTP
only. Set TARGET_BACKEND to switch between starter/solution/alt/mutants.
"""
from __future__ import annotations

import os
import shutil
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import pytest

VERIFIER_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = VERIFIER_DIR.parent
TARGET_BACKEND = Path(
    os.environ.get("TARGET_BACKEND") or (PROJECT_ROOT / "solution" / "backend")
).resolve()
SEED_FIXTURE = VERIFIER_DIR / "fixtures" / "seed.json"
PYTHON = os.environ.get("TARGET_PYTHON") or sys.executable


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_env_for(db_path: Path, workdir: Path) -> dict:
    workdir.mkdir(parents=True, exist_ok=True)
    seed_path = workdir / "seed.json"
    if not seed_path.exists():
        shutil.copyfile(SEED_FIXTURE, seed_path)
    env = os.environ.copy()
    env.update(
        {
            "LIBRARY_DB": str(db_path),
            "LIBRARY_SEED": str(seed_path),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
    )
    return env


def make_env(tmp_path: Path) -> dict:
    workdir = tmp_path / "run"
    db_path = workdir / "library_test.db"
    return {"env": make_env_for(db_path, workdir), "db_path": db_path, "workdir": workdir}


def wait_health(base_url: str, proc: subprocess.Popen | None = None, timeout: float = 45.0) -> None:
    deadline = time.time() + timeout
    last_error = None
    parsed = urlsplit(base_url)
    host, port = parsed.hostname or "127.0.0.1", parsed.port or 80

    # Phase 1: wait for the TCP listener without HTTP requests.
    tcp_ready = False
    while time.time() < deadline and not tcp_ready:
        if proc is not None and proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"server exited early rc={proc.returncode}:\n{output[-2000:]}")
        try:
            with socket.create_connection((host, port), timeout=0.5):
                tcp_ready = True
        except OSError as exc:
            last_error = repr(exc)
            time.sleep(0.25)

    # Phase 2: listener is up; poll the health endpoint.
    while time.time() < deadline:
        if proc is not None and proc.poll() is not None:
            output = proc.stdout.read() if proc.stdout else ""
            raise RuntimeError(f"server exited early rc={proc.returncode}:\n{output[-2000:]}")
        try:
            response = httpx.get(base_url + "/api/health", timeout=3.0, trust_env=False)
            if response.status_code == 200:
                return
            last_error = f"HTTP {response.status_code}"
        except Exception as exc:  # noqa: BLE001
            last_error = repr(exc)
        time.sleep(0.25)

    tail = ""
    if proc is not None:
        try:
            proc.kill()
            tail = (proc.stdout.read() if proc.stdout else "")[-1500:]
        except Exception:  # noqa: BLE001
            pass
    raise RuntimeError(f"server at {base_url} not healthy in {timeout}s: {last_error}\n{tail}")


@contextmanager
def running_server(env: dict, backend: Path | None = None, timeout: float = 45.0):
    target = Path(backend) if backend else TARGET_BACKEND
    port = free_port()
    proc = subprocess.Popen(
        [
            PYTHON,
            "-m",
            "uvicorn",
            "main:app",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=str(target),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        wait_health(base_url, proc=proc, timeout=timeout)
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture
def env_info(tmp_path):
    return make_env(tmp_path)


@pytest.fixture
def server(env_info):
    with running_server(env_info["env"]) as base_url:
        yield base_url


@pytest.fixture
def client(server):
    with httpx.Client(base_url=server, timeout=20.0, trust_env=False) as http:
        yield http
