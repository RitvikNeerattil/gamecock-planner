import asyncio
import gc
import json
import threading

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.repository import CachedCatalogRepository
from gamecock.http import limits
from gamecock.http.app import create_app
from gamecock.http.limits import ALLOWANCE, Limits, Refused, client_of
from gamecock.settings import DEFAULT_CATALOG_DIR, Settings

AUDIT = {"year": "2098-2099", "program_ids": ["computer-science-bscs"], "records": []}
READY = {**AUDIT, "year": "2026-2027"}
PLAN = {"audit": AUDIT, "preferences": {"start_term": "Fall 2027"}}


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(limits, "monotonic", lambda: now[0])
    return now


# Read once, as in the real app.
CATALOG = CachedCatalogRepository(FileCatalogRepository(DEFAULT_CATALOG_DIR))


def make_app(**settings):
    base = Settings.from_env()
    app = create_app(Settings(base.database_url, base.catalog_dir, **settings))
    app.state.catalog = CATALOG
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
        (2, "10.0.0.1", ["203.0.113.5"], "10.0.0.1"),
        (1, "2001:db8:1:2::9", [""], "2001:db8:1:2::/64"),
        (1, "10.0.0.1", ["1.1.1.1, "], "10.0.0.1"),
        (1, "10.0.0.1", ["203.0.113.5:443"], "203.0.113.5"),
        (1, "10.0.0.1", ["[2001:db8:1:2::9]:443"], "2001:db8:1:2::/64"),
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
        ("/api/v1/plan/check", {**PLAN, "placements": []}, "compute"),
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


def test_a_refused_request_is_not_read(monkeypatch):
    monkeypatch.setitem(ALLOWANCE, "compute", 1)
    with TestClient(make_app()) as client:
        codes = [client.post("/api/v1/audit", content=b"{").status_code for _ in range(2)]
    assert codes == [422, 429]


class Solver:
    """Stands in for the audit and the planner, and works until it is told to stop."""

    def __init__(self, monkeypatch):
        self.stop, self.lock = threading.Event(), threading.Lock()
        self.active = self.most = self.runs = 0
        self.error = None
        for name in ("audit.audit", "plan.plan", "plan.check_plan"):
            monkeypatch.setattr(f"gamecock.http.{name}", self)
        self.app = make_app(solvers=1)
        self.limits = self.app.state.limits

    def __call__(self, *_):
        with self.lock:
            self.runs += 1
            self.active += 1
            self.most = max(self.most, self.active)
        self.stop.wait(20)
        with self.lock:
            self.active -= 1
        if self.error:
            raise self.error
        raise Refused(418, "done", "Done.", 1)

    async def post(self, path="/api/v1/audit", body=None, left=None, may_send=None):
        """Status and body. The client leaves at ``left`` and reads nothing until ``may_send``."""
        data = json.dumps(READY if body is None else body).encode()
        sent, answer = [{"type": "http.request", "body": data}], []

        async def receive():
            if sent:
                return sent.pop()
            await (left or asyncio.Event()).wait()
            return {"type": "http.disconnect"}

        async def send(message):
            if may_send:
                await may_send.wait()
            answer.append(message)

        headers = [(b"content-type", b"application/json")]
        await self.app(
            {"type": "http", "method": "POST", "path": path, "raw_path": path.encode()}
            | {"query_string": b"", "headers": headers, "client": ("10.0.0.1", 1)},
            receive,
            send,
        )
        return answer[0]["status"], json.loads(answer[1]["body"])["detail"]["code"]

    async def until(self, condition):
        async with asyncio.timeout(15):
            while not condition():
                await asyncio.sleep(0.01)

    async def hold(self):
        first = asyncio.create_task(self.post())
        await self.until(lambda: self.active == 1)
        return first


@pytest.fixture
def solver(monkeypatch):
    solver = Solver(monkeypatch)
    yield solver
    solver.stop.set()
    assert solver.most == 1
    assert solver.limits.waiting == 0
    assert not solver.limits.solvers.locked()


def test_audits_and_plans_share_the_solver_places(solver):
    async def run():
        first = await solver.hold()
        paths = ("/api/v1/audit", "/api/v1/plan", "/api/v1/plan/check")
        bodies = (READY, {**PLAN, "audit": READY}, {**PLAN, "audit": READY, "placements": []})
        others = [
            asyncio.create_task(solver.post(*each)) for each in zip(paths, bodies, strict=True)
        ]
        await solver.until(lambda: solver.limits.waiting == 3)
        assert solver.runs == 1
        solver.stop.set()
        assert await asyncio.gather(first, *others) == [(418, "done")] * 4

    asyncio.run(run())


def test_the_wait_and_the_queue_have_an_end(solver, monkeypatch):
    async def run():
        first = await solver.hold()
        waiting = [asyncio.create_task(solver.post()) for _ in range(limits.MAX_WAITING)]
        await solver.until(lambda: solver.limits.waiting == limits.MAX_WAITING)
        async with asyncio.timeout(2):
            assert await solver.post() == (503, "planner-busy")
            # A request that is wrong does not queue.
            assert await solver.post(body={}) == (422, "invalid-request")
        solver.stop.set()
        assert set(await asyncio.gather(first, *waiting)) == {(418, "done")}

        solver.stop.clear()
        first = await solver.hold()
        monkeypatch.setattr(limits, "SOLVER_WAIT_SECONDS", 0.05)
        assert await solver.post() == (503, "planner-busy")
        solver.stop.set()
        await first

    asyncio.run(run())


def test_a_client_that_leaves_gives_up_its_turn(solver):
    async def run():
        first = await solver.hold()
        for place_comes_free in (False, True):
            left = asyncio.Event()
            second = asyncio.create_task(solver.post(left=left))
            await solver.until(lambda: solver.limits.waiting == 1)
            left.set()
            if place_comes_free:
                solver.limits.solvers.release()
            async with asyncio.timeout(2):
                assert (await second)[0] == 503
        async with asyncio.timeout(2):
            await solver.limits.solvers.acquire()
        solver.stop.set()
        await first
        assert solver.runs == 1

    asyncio.run(run())


def test_a_place_is_held_until_the_work_ends_and_no_longer(solver):
    async def run():
        first = await solver.hold()
        first.cancel()
        await asyncio.wait({first})
        second = asyncio.create_task(solver.post())
        await solver.until(lambda: solver.limits.waiting == 1)
        assert solver.runs == 1
        second.cancel()
        await asyncio.wait({second})
        assert solver.limits.waiting == 0
        solver.stop.set()
        await solver.until(lambda: not solver.limits.solvers.locked())
        # A client that does not read its answer does not keep the place.
        may_send = asyncio.Event()
        slow = asyncio.create_task(solver.post(may_send=may_send))
        await solver.until(lambda: solver.runs == 2 and not solver.limits.solvers.locked())
        assert await solver.post() == (418, "done")
        assert not slow.done()
        may_send.set()
        await slow

    asyncio.run(run())


def test_a_late_error_of_a_cancelled_request_is_not_logged(solver, caplog):
    solver.error = RuntimeError("private-record")

    async def run():
        first = await solver.hold()
        first.cancel()
        await asyncio.wait({first})
        solver.stop.set()
        await solver.until(lambda: not solver.limits.solvers.locked())
        assert await solver.post() == (500, "internal-error")

    asyncio.run(run())
    gc.collect()
    assert "private-record" not in caplog.text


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
