"""AC8: legacy v1 databases stay readable; schema upgrade and seeding are idempotent."""
import httpx

from conftest import PROJECT_ROOT, make_env_for, running_server
from helpers import T0, at

STARTER_BACKEND = PROJECT_ROOT / "starter" / "backend"


def _client(base_url: str) -> httpx.Client:
    return httpx.Client(base_url=base_url, timeout=20.0, trust_env=False)


def test_v1_database_upgrades_in_place_without_losing_data(tmp_path):
    run_dir = tmp_path / "run"
    db_path = run_dir / "legacy.db"
    env = make_env_for(db_path, run_dir)

    # 1) Build a genuine v1 database by running the untouched starter.
    with running_server(env, backend=STARTER_BACKEND) as starter_url:
        with _client(starter_url) as c:
            assert c.get("/api/books").json()["total"] == 6
            assert c.get("/api/loans").json()["total"] == 4
    assert db_path.exists()

    # 2) Start the candidate implementation on the same file; no re-seeding, v2 works.
    with running_server(env) as url:
        with _client(url) as c:
            books = c.get("/api/books", headers=at(T0)).json()
            assert books["total"] == 6
            assert [(b["id"], b["available_copies"]) for b in books["items"]][:3] == [
                (1, 2), (2, 2), (3, 0),
            ]
            loans = c.get("/api/loans", headers=at(T0)).json()
            assert loans["total"] == 4
            legacy = c.get("/api/loans/1", headers=at(T0)).json()
            assert legacy["due_date"] == "2026-03-11"
            assert legacy["renew_count"] == 0 and legacy["renewable"] is True

            renewed = c.post("/api/loans/1/renew", headers=at(T0))
            assert renewed.status_code == 200, renewed.text
            assert renewed.json()["due_date"] == "2026-03-25"

            res = c.post("/api/books/3/reservations", json={"reader_id": 1}, headers=at(T0))
            assert res.status_code == 201, res.text

            returned = c.post("/api/loans/2/return", headers=at(T0))
            assert returned.status_code == 200, returned.text
            assert returned.json()["fine"]["amount_cents"] == 200

    # 3) Restart again: data written by v2 persists and nothing is duplicated.
    with running_server(env) as url:
        with _client(url) as c:
            assert c.get("/api/books", headers=at(T0)).json()["total"] == 6
            assert c.get("/api/readers", headers=at(T0)).json()["total"] == 4
            assert c.get("/api/loans", headers=at(T0)).json()["total"] == 4
            queue = c.get("/api/books/3/reservations", headers=at(T0)).json()
            assert queue["total"] == 1 and queue["items"][0]["reader_id"] == 1
            assert c.get("/api/fines", headers=at(T0)).json()["total"] == 1
            assert c.get("/api/loans/1", headers=at(T0)).json()["renew_count"] == 1


def test_restarts_are_idempotent_and_seed_is_not_duplicated(env_info):
    env = env_info["env"]

    with running_server(env) as url:
        with _client(url) as c:
            assert c.get("/api/books", headers=at(T0)).json()["total"] == 6
            assert c.get("/api/readers", headers=at(T0)).json()["total"] == 4
            assert c.get("/api/loans", headers=at(T0)).json()["total"] == 4
            created = c.post("/api/loans", json={"book_id": 2, "reader_id": 1}, headers=at(T0))
            assert created.status_code == 201, created.text
            assert c.get("/api/books/2", headers=at(T0)).json()["available_copies"] == 1

    with running_server(env) as url:
        with _client(url) as c:
            books = c.get("/api/books", headers=at(T0)).json()
            assert books["total"] == 6
            assert len({b["id"] for b in books["items"]}) == 6
            loans = c.get("/api/loans", headers=at(T0)).json()
            assert loans["total"] == 5
            assert len({l["id"] for l in loans["items"]}) == 5
            assert c.get("/api/books/2", headers=at(T0)).json()["available_copies"] == 1
