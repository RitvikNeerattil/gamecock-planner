import asyncio
import threading

import httpx2
import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from gamecock.catalog.files import FileCatalogRepository
from gamecock.http import limits
from gamecock.http.app import create_app
from gamecock.http.limits import ALLOWANCE, Limits, Refused, client_of
from gamecock.settings import DEFAULT_CATALOG_DIR, Settings

AUDIT = {"year": "2098-2099", "program_ids": ["computer-science-bscs"], "records": []}
PLAN = {"audit": AUDIT, "preferences": {"start_term": "Fall 2027"}}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits, "monotonic", lambda: now[0])
    return now


def make_app(**settings):
    base = Settings.from_env()
    app = create_app(Settings(base.database_url, base.catalog_dir, **settings))
    app.state.catalog = FileCatalogRepository(DEFAULT_CATALOG_DIR)
    return app


def request(peer="10.0.0.1", *forwarded):
    headers = [(b"x-forwarded-for", value.encode()) for value in forwarded]
    return Request({"type": "http", "client": (peer, 1), "headers": headers})


def take(book, times, client="a", group="parse"):
    allowed = 0
    for _ in range(times):
        try:
            book.take(group, client)
            allowed += 1
        except Refused:
            continue
    return allowed


def test_an_allowance_is_used_up_and_refills_evenly(clock):
    book = Limits(0, 1)
    assert take(book, 40) == ALLOWANCE["parse"] == 30
    assert take(book, 40, client="b") == 30
    assert take(book, 5, group="compute") == 5
    with pytest.raises(Refused) as refused:
        book.take("parse", "a")
    assert refused.value.retry_after == 2
    clock[0] += refused.value.retry_after
    assert take(book, 5) == 1
    clock[0] += 3600
    assert take(book, 40) == 30


def test_addresses_are_forgotten_and_never_pile_up(clock, monkeypatch):
    book = Limits(0, 1)
    take(book, 1, client="a")
    clock[0] += limits.REFILL_SECONDS
    take(book, 1, client="b")
    assert [client for _, client in book._left] == ["b"]
    monkeypatch.setattr(limits, "MAX_CLIENTS", 3)
    for number in range(10):
        take(book, 1, client=str(number))
    assert [client for _, client in book._left] == ["7", "8", "9"]


@pytest.mark.parametrize(
    ("hops", "peer", "forwarded", "expected"),
    [
        (0, "10.0.0.1", ["203.0.113.5"], "10.0.0.1"),
        (1, "10.0.0.1", ["203.0.113.5"], "203.0.113.5"),
        (1, "10.0.0.1", ["1.1.1.1, 203.0.113.5"], "203.0.113.5"),
        (1, "10.0.0.1", ["1.1.1.1", "203.0.113.5"], "203.0.113.5"),
        (2, "10.0.0.1", ["1.1.1.1, 203.0.113.5, 10.0.0.9"], "203.0.113.5"),
        (1, "10.0.0.1", [], "10.0.0.1"),
        (1, "10.0.0.1", ["not an address"], "10.0.0.1"),
        (1, "10.0.0.1", ["::ffff:203.0.113.5"], "203.0.113.5"),
        (1, "10.0.0.1", ["2001:db8:1:2:3:4:5:6"], "2001:db8:1:2::/64"),
    ],
)
def test_only_our_own_proxies_name_the_client(hops, peer, forwarded, expected):
    assert client_of(request(peer, *forwarded), hops) == expected


@pytest.mark.parametrize(
    ("path", "body", "group"),
    [
        ("/api/v1/transcripts/parse", None, "parse"),
        ("/api/v1/audit", AUDIT, "compute"),
        ("/api/v1/plan", PLAN, "compute"),
        ("/api/v1/plan/check", {**PLAN, "terms": []}, "compute"),
        ("/api/v1/graph", AUDIT, "compute"),
    ],
)
def test_every_costly_route_is_limited(monkeypatch, caplog, path, body, group):
    monkeypatch.setitem(ALLOWANCE, group, 2)
    with TestClient(make_app(forwarded_hops=1)) as client, caplog.at_level("INFO"):
        send = lambda address: client.post(  # noqa: E731
            path, json=body, headers={"X-Forwarded-For": address}
        )
        assert [send("203.0.113.5").status_code for _ in range(2)].count(429) == 0
        refused = send("203.0.113.5")
        other = send("203.0.113.6")
        assert client.get("/api/v1/programs?year=2026-2027").status_code == 200
    assert refused.status_code == 429
    assert refused.json()["detail"]["code"] == "too-many-requests"
    assert int(refused.headers["retry-after"]) == 30
    assert refused.headers["cache-control"] == "no-store"
    assert other.status_code != 429
    assert "203.0.113" not in caplog.text


def test_a_solver_place_is_shared_waited_for_and_given_back(monkeypatch):
    release, started, active, most = threading.Event(), threading.Event(), [0], [0]
    lock = threading.Lock()

    def slow(*_):
        with lock:
            active[0] += 1
            most[0] = max(most[0], active[0])
        started.set()
        release.wait(20)
        with lock:
            active[0] -= 1
        raise limits.Refused(418, "done", "Done.", 1)

    monkeypatch.setattr("gamecock.http.audit.audit", slow)
    app = make_app(solvers=1)
    body = {**AUDIT, "year": "2026-2027"}

    async def run():
        transport = httpx2.ASGITransport(app=app)
        async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
            first = asyncio.create_task(client.post("/api/v1/audit", json=body))
            await asyncio.to_thread(started.wait, 20)
            # Nobody waits longer than the limit, and no more than MAX_WAITING wait.
            monkeypatch.setattr(limits, "SOLVER_WAIT_SECONDS", 0.05)
            late = await client.post("/api/v1/audit", json=body)
            monkeypatch.setattr(limits, "MAX_WAITING", 0)
            crowd = await client.post("/api/v1/audit", json=body)
            monkeypatch.setattr(limits, "MAX_WAITING", 32)
            monkeypatch.setattr(limits, "SOLVER_WAIT_SECONDS", 20)
            queued = asyncio.create_task(client.post("/api/v1/audit", json=body))
            await asyncio.sleep(0.1)
            assert not queued.done()
            release.set()
            return late, crowd, await first, await queued

    late, crowd, first, queued = asyncio.run(run())
    for refused in (late, crowd):
        assert refused.status_code == 503
        assert refused.json()["detail"]["code"] == "planner-busy"
        assert refused.headers["retry-after"] == "5"
    assert [first.status_code, queued.status_code] == [418, 418]
    assert most[0] == 1
    assert app.state.limits.waiting == 0
    assert not app.state.limits.solvers.locked()


def test_settings_are_checked(monkeypatch):
    monkeypatch.setenv("FORWARDED_HOPS", "2")
    monkeypatch.setenv("SOLVERS", "")
    settings = Settings.from_env()
    assert settings.forwarded_hops == 2
    assert settings.solvers >= 1
    for name, value in (("FORWARDED_HOPS", "-1"), ("SOLVERS", "0"), ("SOLVERS", "many")):
        with monkeypatch.context() as patch:
            patch.setenv(name, value)
            with pytest.raises(ValueError, match=name):
                Settings.from_env()
