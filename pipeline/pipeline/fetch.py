"""Shared disk cache and robots-aware transport for official USC sources."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote, unquote, urldefrag, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from filelock import FileLock
from gamecock.domain.catalog import SourceRef

USER_AGENT = "gamecock-planner-research/0.1"
REPO_ROOT = Path(__file__).resolve().parents[2]
OFFICIAL_HOSTS = {"academicbulletins.sc.edu", "sc.edu", "www.sc.edu"}
EXCLUDED = ("/archives", "/course-search/api", "/search", "/ribbit", "/pdf", "/class-search")
REDIRECT = {301, 302, 303, 307, 308}
MAX_BYTES = 25 * 1024 * 1024


class FetchError(RuntimeError):
    """A source could not be safely retrieved."""


class Disallowed(FetchError):
    """A source is outside the sourcing plan or disallowed by robots.txt."""


def digest(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def _key(value: str) -> str:
    return digest(value.encode())


def _checked_url(url: str) -> str:
    parsed = urlsplit(urldefrag(url)[0])
    path = unquote(parsed.path).lower()
    if (
        parsed.scheme != "https"
        or parsed.netloc not in OFFICIAL_HOSTS
        or any(p in {".", ".."} for p in path.split("/"))
        or any(path == prefix or path.startswith(prefix + "/") for prefix in EXCLUDED)
    ):
        raise Disallowed(f"Excluded source: {url}")
    return parsed.geturl()


def _robots_path(value: str) -> str:
    # Decode percent-encoded unreserved characters and normalize the other octets.
    def normalize(match: re.Match[str]) -> str:
        char = chr(int(match[0][1:], 16))
        if char.isascii() and (char.isalnum() or char in "-._~"):
            return char
        return match[0].upper()

    return re.sub(r"%[\da-fA-F]{2}", normalize, quote(value, safe="/%?&=;:+*,@!~$'()-_"))


@dataclass(frozen=True)
class Robots:
    rules: tuple[tuple[str, bool], ...] = ()
    delay: float = 1.0

    @classmethod
    def parse(cls, content: bytes) -> Robots:
        groups: list[tuple[list[str], list[tuple[str, str]]]] = []
        agents: list[str] = []
        directives: list[tuple[str, str]] = []
        for line in content.decode("utf-8-sig", errors="replace").splitlines():
            field, _, value = line.split("#", 1)[0].partition(":")
            field, value = field.strip().lower(), value.strip()
            if field == "user-agent":
                if directives:
                    groups.append((agents, directives))
                    agents, directives = [], []
                agents.append(value.lower())
            elif agents and field in {"allow", "disallow", "crawl-delay"}:
                directives.append((field, value))
        groups.append((agents, directives))

        product = USER_AGENT.split("/", 1)[0]
        matches = [
            (max(0 if agent == "*" else len(agent) for agent in names), rules)
            for agents, rules in groups
            if (names := [a for a in agents if a == "*" or (a and a in product)])
        ]
        longest = max((score for score, _ in matches), default=-1)
        selected = [entry for score, rules in matches if score == longest for entry in rules]
        delay = max(
            (
                float(value)
                for field, value in selected
                if field == "crawl-delay" and re.fullmatch(r"\d+(?:\.\d+)?", value)
            ),
            default=1.0,
        )
        return cls(
            tuple(
                (_robots_path(value), field == "allow")
                for field, value in selected
                if value.startswith("/") and field != "crawl-delay"
            ),
            max(1.0, delay),
        )

    def allows(self, url: str) -> bool:
        parsed = urlsplit(url)
        path = _robots_path((parsed.path or "/") + ("?" + parsed.query if parsed.query else ""))
        matches: list[tuple[int, bool]] = []
        for rule, allow in self.rules:
            anchor = rule.endswith("$")
            pattern = rule.removesuffix("$") if anchor else rule
            regex = ".*".join(re.escape(part) for part in pattern.split("*"))
            if re.match(regex + (r"\Z" if anchor else ""), path):
                matches.append((len(pattern.replace("*", "")), allow))
        return max(matches, default=(0, True))[1]


@dataclass(frozen=True)
class Response:
    url: str
    body: bytes
    retrieved_at: datetime
    sha256: str
    status: int = 200
    location: str | None = None

    def source(self, *, kind: str = "bulletin") -> SourceRef:
        return SourceRef.model_validate(
            {
                "id": "source-" + _key(self.url),
                "kind": kind,
                "url": self.url,
                "retrieved_at": self.retrieved_at,
                "sha256": self.sha256,
            }
        )


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(
        self, req: Request, fp: object, code: int, msg: str, headers: object, newurl: str
    ) -> None:
        return None


def _atomic_write(path: Path, data: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        out.write(data)
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def _backoff(retry_after: str | None, attempt: int) -> float:
    delay = 2.0**attempt
    if retry_after:
        try:
            requested = (
                float(retry_after)
                if retry_after.isdigit()
                else (parsedate_to_datetime(retry_after) - datetime.now(UTC)).total_seconds()
            )
        except ValueError, TypeError, OverflowError:
            return delay
        return max(delay, requested)
    return delay


class Fetcher:
    def __init__(self, cache_dir: Path | None = None, *, refresh: bool = False) -> None:
        self.cache = cache_dir or Path(os.getenv("GAMECOCK_CACHE_DIR") or REPO_ROOT / ".cache")
        self.cache.mkdir(parents=True, exist_ok=True)
        self.refresh = refresh
        self._robots: dict[str, tuple[str, Robots]] = {}

    def _read(self, url: str) -> Response | None:
        try:
            with (self.cache / (_key(url) + ".response")).open("rb") as cached:
                metadata = json.loads(cached.readline())
                body = cached.read()
        except FileNotFoundError:
            return None
        if metadata["url"] != url or metadata["sha256"] != digest(body):
            raise FetchError(f"Cache integrity failure for {url}; use --refresh")
        return Response(
            url,
            body,
            datetime.fromisoformat(metadata["retrieved_at"]),
            metadata["sha256"],
            metadata["status"],
            metadata["location"],
        )

    def _request(self, url: str, delay: float, *, refresh: bool) -> Response:
        host_file = self.cache / ("host-" + _key(urlsplit(url).hostname or ""))
        with FileLock(str(host_file) + ".lock"):
            if not refresh and (cached := self._read(url)) is not None:
                return cached
            for attempt in range(5):
                if host_file.exists():
                    elapsed = time.monotonic() - float(host_file.read_text())
                    time.sleep(max(0, delay - elapsed) if elapsed >= 0 else delay)
                try:
                    response, retry_after = self._send(url)
                finally:
                    _atomic_write(host_file, str(time.monotonic()).encode())
                if response.status != 429 and not 500 <= response.status < 600:
                    break
                if attempt == 4:
                    raise FetchError(f"HTTP {response.status} after retries: {url}")
                time.sleep(_backoff(retry_after, attempt))
            meta = json.dumps(
                {
                    "url": url,
                    "retrieved_at": response.retrieved_at.isoformat(),
                    "sha256": response.sha256,
                    "status": response.status,
                    "location": response.location,
                }
            ).encode()
            _atomic_write(self.cache / (_key(url) + ".response"), meta + b"\n" + response.body)
            return response

    @staticmethod
    def _send(url: str) -> tuple[Response, str | None]:
        request = Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
        try:
            stream = build_opener(_NoRedirect()).open(request, timeout=30)
        except HTTPError as exc:
            stream = exc
        except (URLError, TimeoutError) as exc:
            raise FetchError(f"Request failed for {url}: {exc}") from exc
        with stream:
            body: bytes = stream.read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise FetchError(f"Response exceeds {MAX_BYTES} bytes: {url}")
            return (
                Response(
                    url,
                    body,
                    datetime.now(UTC),
                    digest(body),
                    stream.status,
                    stream.headers.get("Location"),
                ),
                stream.headers.get("Retry-After"),
            )

    def _policy(self, url: str, *, cached_only: bool) -> Robots:
        parsed = urlsplit(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        robots_url = origin + "/robots.txt"
        prior_sha, policy = self._robots.get(origin, ("", Robots()))
        raw = self._read(robots_url)
        if (self.refresh and not prior_sha) or raw is None:
            if cached_only:
                raise FetchError(f"Cached response has no cached robots policy: {url}")
            raw = self._request(robots_url, 1.0, refresh=self.refresh)
        for _ in range(5):
            if raw.status not in REDIRECT or not raw.location:
                break
            target = _checked_url(urljoin(raw.url, raw.location))
            if urlsplit(target).netloc != parsed.netloc:
                raise FetchError(f"Cross-host robots redirect: {robots_url}")
            target_cache = self._read(target)
            if target_cache is None and cached_only:
                raise FetchError(f"Uncached robots redirect target: {target}")
            raw = target_cache or self._request(target, 1.0, refresh=self.refresh)
        if raw.sha256 == prior_sha:
            return policy
        if raw.status in {401, 403}:
            policy = Robots((("/", False),))
        elif raw.status in {404, 410}:
            policy = Robots()
        elif raw.status == 200:
            policy = Robots.parse(raw.body)
        else:
            raise FetchError(f"Cannot establish robots policy (HTTP {raw.status}): {robots_url}")
        self._robots[origin] = (raw.sha256, policy)
        return policy

    def fetch(self, url: str) -> Response:
        for _ in range(10):
            url = _checked_url(url)
            cached = None if self.refresh else self._read(url)
            policy = self._policy(url, cached_only=cached is not None)
            if not policy.allows(url):
                raise Disallowed(f"Disallowed by robots.txt: {url}")
            response = cached or self._request(url, policy.delay, refresh=self.refresh)
            if response.status in REDIRECT and response.location:
                url = urljoin(url, response.location)
            elif response.status == 200:
                return response
            else:
                raise FetchError(f"HTTP {response.status}: {url}")
        raise FetchError(f"Too many redirects: {url}")
