"""AC9: concurrent borrows never oversubscribe a single-copy book."""
import concurrent.futures

import httpx

from helpers import T0, at

WORKERS = 20


def _borrow_once(base_url: str) -> int:
    with httpx.Client(base_url=base_url, timeout=30.0, trust_env=False) as client:
        resp = client.post("/api/loans", json={"book_id": 5, "reader_id": 1}, headers=at(T0))
        return resp.status_code


def test_concurrent_borrows_never_oversubscribe(client, server):
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        statuses = list(pool.map(lambda _: _borrow_once(server), range(WORKERS)))

    assert statuses.count(201) == 1, statuses
    assert statuses.count(409) == WORKERS - 1, statuses
    assert all(code in (201, 409) for code in statuses), statuses

    assert client.get("/api/books/5", headers=at(T0)).json()["available_copies"] == 0
    loans = client.get("/api/loans", params={"book_id": 5, "status": "active"}, headers=at(T0)).json()
    assert loans["total"] == 1
