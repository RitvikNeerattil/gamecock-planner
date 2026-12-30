"""Keep one client, or a crowd, from using up the server.

Counts live in this process only. An address is never logged or stored, and it is forgotten once
its allowance is full again.
"""

from asyncio import Semaphore, timeout
from collections import OrderedDict
from collections.abc import AsyncGenerator, Awaitable, Callable
from ipaddress import IPv6Address, ip_address, ip_network
from math import ceil
from time import monotonic
from typing import Literal, cast

from fastapi import Request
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
        self.solvers = Semaphore(solvers)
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


def client_of(request: Request, hops: int) -> str:
    """The address of the client, or its network for IPv6, where one client has a whole /64.

    A client can send any X-Forwarded-For, so only the entries our own proxies added count.
    """
    peer = request.client.host if request.client else ""
    address = peer
    if hops:
        sent = ",".join(request.headers.getlist("x-forwarded-for")).split(",")
        address = sent[-hops:][0].strip() or peer
    try:
        parsed = ip_address(address)
    except ValueError:
        return peer
    if isinstance(parsed, IPv6Address):
        if parsed.ipv4_mapped:
            return str(parsed.ipv4_mapped)
        return str(ip_network((int(parsed), 64), strict=False))
    return str(parsed)


def limits_of(request: Request) -> Limits:
    return cast(Limits, request.app.state.limits)


def limited(group: Literal["parse", "compute"]) -> Callable[[Request], Awaitable[None]]:
    async def take(request: Request) -> None:
        limits = limits_of(request)
        limits.take(group, client_of(request, limits.forwarded_hops))

    return take


async def solver(request: Request) -> AsyncGenerator[None]:
    """Hold one of the solver places. Depend on it with scope="function", so that a slow reader
    of the answer does not keep the place."""
    limits = limits_of(request)
    busy = Refused(503, "planner-busy", "The planner is busy. Try again in a moment.", 5)
    if limits.waiting >= MAX_WAITING:
        raise busy
    limits.waiting += 1
    try:
        async with timeout(SOLVER_WAIT_SECONDS):
            await limits.solvers.acquire()
    except TimeoutError:
        raise busy from None
    finally:
        limits.waiting -= 1
    try:
        yield
    finally:
        limits.solvers.release()
