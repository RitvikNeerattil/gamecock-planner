import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from gamecock.catalog.database import make_engine
from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.postgres import PostgresCatalogRepository
from gamecock.catalog.seed import main as seed
from gamecock.http.app import create_app
from gamecock.settings import Settings

YEAR = "2098-2099"
CODE = "TEST 999"
SOURCE = {
    "id": "test",
    "kind": "bulletin",
    "url": "https://catalog.example/",
    "retrieved_at": "2098-01-01T00:00:00Z",
    "sha256": "0" * 64,
}


def write_json(path: Path, document: object) -> None:
    path.write_text(json.dumps(document), encoding="utf-8")


@pytest.fixture
def catalog_dir(tmp_path: Path) -> Path:
    year = tmp_path / YEAR
    programs = year / "programs"
    programs.mkdir(parents=True)
    write_json(
        year / "manifest.json",
        {
            "year": YEAR,
            "updated_at": "2098-01-01T00:00:00Z",
            "course_count": 1,
            "program_count": 1,
            "sources": [SOURCE],
        },
    )
    write_json(
        year / "carolina-core.json",
        {
            "year": YEAR,
            "minimum_hours": 3,
            "max_overlays": 0,
            "outcomes": [],
            "founding_documents": [CODE],
            "sources": [SOURCE],
        },
    )
    write_json(
        year / "courses.json",
        [
            {
                "code": CODE,
                "title": "Synthetic course",
                "hours": {"min": 3, "max": 3},
                "url": SOURCE["url"],
            }
        ],
    )
    write_json(
        programs / "sample.json",
        {
            "id": "sample",
            "year": YEAR,
            "kind": "minor",
            "title": "Synthetic program",
            "college": "Synthetic college",
            "total_hours": {"min": 3, "max": 3},
            "requirements": [
                {
                    "id": "sample-course",
                    "type": "course",
                    "label": "Synthetic requirement",
                    "component": "minor",
                    "course": CODE,
                },
            ],
            "sources": [SOURCE],
            "trust": "ingested",
        },
    )
    return tmp_path


def test_file_repository_reads_typed_catalog(catalog_dir: Path) -> None:
    repository = FileCatalogRepository(catalog_dir)
    assert repository.list_years() == [YEAR]
    assert repository.get_catalog("2097-2098") is None
    catalog = repository.get_catalog(YEAR)
    assert catalog is not None
    assert catalog.manifest.year == YEAR
    assert catalog.carolina_core.year == YEAR
    assert catalog.courses[0].code == CODE
    assert catalog.programs[0].id == "sample"


def test_empty_file_repository(tmp_path: Path) -> None:
    assert FileCatalogRepository(tmp_path / "missing").list_years() == []


def test_migrated_database_and_idempotent_seed(
    catalog_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required for the Postgres integration test")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CATALOG_DIR", str(catalog_dir))
    migrations = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.upgrade(migrations, "head")

    engine = make_engine(Settings.from_env())
    repository = PostgresCatalogRepository(engine)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/healthz").json() == {"status": "ok", "database": "ok"}
            assert client.get("/api/v1/meta").json() == {"catalog_years": []}
            seed()
            seed()
            assert client.get("/api/v1/meta").json() == {"catalog_years": [YEAR]}
        assert repository.get_catalog(YEAR) == FileCatalogRepository(catalog_dir).get_catalog(YEAR)

        course_path = catalog_dir / YEAR / "courses.json"
        manifest_path = catalog_dir / YEAR / "manifest.json"
        manifest = json.loads(manifest_path.read_bytes())
        manifest["course_count"] = 0
        write_json(manifest_path, manifest)
        write_json(course_path, [])
        seed()
        stored = repository.get_catalog(YEAR)
        assert stored is not None
        assert stored.courses == ()
    finally:
        engine.dispose()
        command.downgrade(migrations, "base")
