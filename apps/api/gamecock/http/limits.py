"""Keep one client, or a crowd, from using up the server.

Counts live in this process only. An address is never logged or stored. It is dropped when a
limited request comes in more than REFILL_SECONDS after its last one.
"""

import asyncio
import re
from collections import OrderedDict
from collections.abc import Callable
from ipaddress import IPv6Address, ip_address, ip_network
from math import ceil
from time import monotonic
from typing import cast

from fastapi import Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from gamecock.http.errors import error_response

# Requests a client may make at once. The allowance refills evenly over REFILL_SECONDS.
# Generous, because students on one campus network can share an address.
ALLOWANCE = {"parse": 30, "compute": 120}
REFILL_SECONDS = 60.0
MAX_CLIENTS = 10_000

# How long a request waits for a free solver, and how many may wait.
SOLVER_WAIT_SECONDS = 10.0
MAX_WAITING = 32


class Refused(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int) -> None:
        super().__init__(code)
        self.status, self.code, self.message = status, code, message
        self.retry_after = retry_after

    def response(self) -> JSONResponse:
        return error_response(
            self.status, self.code, self.message, {"Retry-After": str(self.retry_after)}
        )


class Limits:
    """Shared by all requests of one app. Used on the event loop only, so it needs no lock."""

    def __init__(self, forwarded_hops: int, solvers: int) -> None:
        self.forwarded_hops = forwarded_hops
        self.solvers = asyncio.Semaphore(solvers)
        self.waiting = 0
        # Least recently seen first.
        self._left: OrderedDict[tuple[str, str], tuple[float, float]] = OrderedDict()

    def take(self, group: str, client: str) -> None:
        now = monotonic()
        while self._left and next(iter(self._left.values()))[1] <= now - REFILL_SECONDS:
            self._left.popitem(last=False)
        size = ALLOWANCE[group]
        rate = size / REFILL_SECONDS
        left, seen = self._left.pop((group, client), (float(size), now))
        left = min(size, left + (now - seen) * rate)
        allowed = left >= 1
        self._left[group, client] = (left - 1 if allowed else left, now)
        if len(self._left) > MAX_CLIENTS:
            self._left.popitem(last=False)
        if not allowed:
            raise Refused(
                429,
                "too-many-requests",
                "Too many requests from your network. Wait a moment and try again.",
                ceil((1 - left) / rate),
            )


def _network(address: str) -> str | None:
    """One client's address, or its network for IPv6, where one client has a whole /64."""
    # Some proxies add the port: 203.0.113.5:443 or [2001:db8::1]:443.
    if match := re.fullmatch(r"\[([^\]]+)\](?::\d+)?|([\d.]+):\d+", address):
        address = match[1] or match[2]
    try:
        parsed = ip_address(address)
    except ValueError:
        return None
    if isinstance(parsed, IPv6Address):
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(ip_network((int(parsed), 64), strict=False))
    return str(parsed)


def client_of(request: Request, hops: int) -> str:
    """A client can send any X-Forwarded-For, so only the entries our own proxies added count. A
    header with fewer entries did not pass through all of them, and the socket address counts."""
    peer = request.client.host if request.client else ""
    sent = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
    address = sent[-hops].strip() if 0 < hops <= len(sent) else peer
    return _network(address) or _network(peer) or peer


def _limits(request: Request) -> Limits:
    return cast(Limits, request.app.state.limits)


def charge(request: Request, group: str) -> None:
    limits = _limits(request)
    limits.take(group, client_of(request, limits.forwarded_hops))


async def _left(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _place(request: Request, limits: Limits) -> None:
    """Take a solver place, unless the wait is too long or the client leaves first."""
    if not limits.solvers.locked():
        await limits.solvers.acquire()
        return
    busy = Refused(503, "planner-busy", "The planner is busy. Try again in a moment.", 5)
    if limits.waiting >= MAX_WAITING:
        raise busy
    limits.waiting += 1
    place = asyncio.create_task(limits.solvers.acquire())
    left = asyncio.create_task(_left(request))
    taken = False
    try:
        await asyncio.wait(
            {place, left}, timeout=SOLVER_WAIT_SECONDS, return_when=asyncio.FIRST_COMPLETED
        )
        taken = place.done() and not place.exception() and not left.done()
        if not taken:
            raise busy
    finally:
        limits.waiting -= 1
        left.cancel()
        if not taken and not place.cancel() and not place.exception():
            limits.solvers.release()


async def in_turn[T](request: Request, work: Callable[[], T]) -> T:
    """Run ``work`` in a thread, in one of the solver places. The place is free again when the
    thread is done, also when the request was cancelled before that."""
    limits = _limits(request)
    await _place(request, limits)
    job = asyncio.ensure_future(run_in_threadpool(work))

    def done(job: asyncio.Future[T]) -> None:
        limits.solvers.release()
        if not job.cancelled():
            job.exception()  # Marked as seen. Otherwise asyncio logs it, with student data.

    job.add_done_callback(done)
    await asyncio.wait({job})  # Unlike awaiting the job, this leaves it running if cancelled.
    return job.result()
