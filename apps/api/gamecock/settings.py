from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import URL, make_url

DEFAULT_CATALOG_DIR = Path(__file__).resolve().parents[3] / "data" / "catalog"


@dataclass(frozen=True)
class Settings:
    database_url: URL
    catalog_dir: Path = DEFAULT_CATALOG_DIR
    cors_origins: tuple[str, ...] = ()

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

        return cls(url, Path(os.environ.get("CATALOG_DIR", DEFAULT_CATALOG_DIR)), origins)
