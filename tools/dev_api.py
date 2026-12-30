"""Run the API on the catalog files, for local work on a machine without Postgres.

    python -m uvicorn tools.dev_api:app --port 8000 --no-access-log --no-proxy-headers

Only the catalog comes from files. The routes, limits and error handling are the real ones.
``/healthz`` still asks the database, so it does not answer "ok" here.
"""

from unittest.mock import patch

from sqlalchemy import Engine

from gamecock.catalog.files import FileCatalogRepository
from gamecock.http.app import create_app
from gamecock.settings import DEFAULT_CATALOG_DIR


def _files(_engine: Engine) -> FileCatalogRepository:
    return FileCatalogRepository(DEFAULT_CATALOG_DIR)


# Patched, not set on `app.state`: some routes hold the repository `create_app` built.
with patch("gamecock.http.app.PostgresCatalogRepository", _files):
    app = create_app()
