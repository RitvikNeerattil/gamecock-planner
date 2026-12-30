from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import URL, make_url

DEFAULT_CATALOG_DIR = Path(__file__).resolve().parents[3] / "data" / "catalog"


def _count(name: str, default: int, *, least: int) -> int:
    text = os.environ.get(name, "").strip()
    if not text:
        return default
    if not text.isdecimal() or int(text) < least:
        raise ValueError(f"{name} must be a whole number of at least {least}")
    return int(text)


@dataclass(frozen=True)
class Settings:
    database_url: URL
    catalog_dir: Path = DEFAULT_CATALOG_DIR
    cors_origins: tuple[str, ...] = ()
    # How many entries at the end of X-Forwarded-For our own proxies added. 0: use the socket.
    forwarded_hops: int = 0
    # Audits and plans computed at the same time. Each uses one processor.
    solvers: int = 2

    @classmethod
    def from_env(cls) -> Settings:
        url = make_url(
            os.environ.get(
                "DATABASE_URL",
                "postgresql+psycopg://gamecock:gamecock-dev@localhost:5432/gamecock",
            )
        )
        if url.drivername != "postgresql+psycopg":
            raise ValueError("DATABASE_URL must use the postgresql+psycopg driver")

        origins = tuple(
            origin.strip()
            for origin in os.environ.get("CORS_ORIGINS", "").split(",")
            if origin.strip()
        )
        for origin in origins:
            parsed = urlsplit(origin)
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or "*" in origin
                or origin != f"{parsed.scheme}://{parsed.netloc}"
                or parsed.username is not None
            ):
                raise ValueError("CORS_ORIGINS must contain exact HTTP(S) origins")

        return cls(
            url,
            Path(os.environ.get("CATALOG_DIR", DEFAULT_CATALOG_DIR)),
            origins,
            _count("FORWARDED_HOPS", 0, least=0),
            _count("SOLVERS", os.process_cpu_count() or 1, least=1),
        )
