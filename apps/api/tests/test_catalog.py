import json
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect as sa_inspect
from sqlalchemy import text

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
SECOND_SOURCE = {
    "id": "test-map",
    "kind": "major_map",
    "url": "https://catalog.example/map.pdf",
    "retrieved_at": "2098-01-01T00:00:00Z",
    "sha256": "1" * 64,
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
            "sources": [SOURCE, SECOND_SOURCE],
            "trust": "ingested",
            "discrepancy_ids": ["sample-grade-1"],
        },
    )
    write_json(
        year / "regulations.json",
        {
            "year": YEAR,
            "residency": [{"total_hours": {"min": 120, "max": 120}, "minimum_hours": 30}],
            "major_residency_share": 0.5,
            "minor_residency_share": 0.5,
            "max_remedial_number": 100,
            "max_forgiven_courses": 2,
            "exclusive_components": ["carolina_core", "college", "program", "major"],
            "sources": [SOURCE],
        },
    )
    write_json(
        year / "discrepancies.json",
        [
            {
                "id": "sample-grade-1",
                "program_id": "sample",
                "year": YEAR,
                "kind": "grade",
                "detail": "Synthetic discrepancy for testing.",
                "source_ids": ["test", "test-map"],
                "status": "open",
            }
        ],
    )
    write_json(
        year / "program-index.json",
        [
            {
                "id": "other-major",
                "kind": "major",
                "title": "Other, B.S.",
                "college": "Synthetic college",
                "excluded_with": [],
                "trust": "not_yet",
                "bulletin_url": "https://catalog.example/other/",
            },
            {
                "id": "sample",
                "kind": "minor",
                "title": "Synthetic program",
                "college": "Synthetic college",
                "excluded_with": [],
                "trust": "ingested",
                "bulletin_url": "https://catalog.example/sample/",
            },
        ],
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
    assert catalog.regulations is not None
    assert catalog.regulations.max_remedial_number == 100
    assert len(catalog.discrepancies) == 1
    assert catalog.discrepancies[0].id == "sample-grade-1"
    assert [row.id for row in catalog.program_index] == ["other-major", "sample"]
    assert catalog.program_index[0].trust == "not_yet"
    assert catalog.program_index[1].trust == "ingested"


def test_file_repository_rejects_mismatched_program_index(catalog_dir: Path) -> None:
    index_path = catalog_dir / YEAR / "program-index.json"
    entries = json.loads(index_path.read_bytes())
    entries[1]["trust"] = "not_yet"
    write_json(index_path, entries)
    with pytest.raises(ValueError, match="Program index coverage differs"):
        FileCatalogRepository(catalog_dir).get_catalog(YEAR)

    entries.append(entries[0])
    write_json(index_path, entries)
    with pytest.raises(ValueError, match="Duplicate program index ID"):
        FileCatalogRepository(catalog_dir).get_catalog(YEAR)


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
    command.downgrade(migrations, "base")
    command.upgrade(migrations, "head")

    engine = make_engine(Settings.from_env())
    repository = PostgresCatalogRepository(engine)
    try:
        with TestClient(create_app()) as client:
            assert client.get("/healthz").json() == {"status": "ok", "database": "ok"}
            assert client.get("/api/v1/meta").json() == {"catalog_years": [], "years": []}
            seed()
            seed()
            assert client.get("/api/v1/meta").json()["catalog_years"] == [YEAR]
        loaded = repository.get_catalog(YEAR)
        expected = FileCatalogRepository(catalog_dir).get_catalog(YEAR)
        assert loaded == expected
        assert loaded is not None
        assert loaded.regulations is not None
        assert len(loaded.discrepancies) == 1
        assert [row.id for row in loaded.program_index] == ["other-major", "sample"]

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


def test_upgrade_from_0001_catalog_preserves_existing_data(
    catalog_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.skip("TEST_DATABASE_URL is required for the Postgres integration test")
    monkeypatch.setenv("DATABASE_URL", database_url)
    monkeypatch.setenv("CATALOG_DIR", str(catalog_dir))
    migrations = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    command.downgrade(migrations, "base")
    command.upgrade(migrations, "0001_catalog")

    engine = make_engine(Settings.from_env())
    try:
        manifest_raw = (catalog_dir / YEAR / "manifest.json").read_text(encoding="utf-8")
        core_raw = (catalog_dir / YEAR / "carolina-core.json").read_text(encoding="utf-8")
        course_raw = json.dumps(json.loads((catalog_dir / YEAR / "courses.json").read_bytes())[0])
        program_raw = (catalog_dir / YEAR / "programs" / "sample.json").read_text(encoding="utf-8")
        with engine.begin() as conn:
            conn.execute(
                text("INSERT INTO catalog_years (year, manifest) VALUES (:y, CAST(:d AS jsonb))"),
                {"y": YEAR, "d": manifest_raw},
            )
            conn.execute(
                text("INSERT INTO carolina_core (year, document) VALUES (:y, CAST(:d AS jsonb))"),
                {"y": YEAR, "d": core_raw},
            )
            conn.execute(
                text(
                    "INSERT INTO courses (year, code, subject, title, document) "
                    "VALUES (:y, :c, 'TEST', 'Synthetic course', CAST(:d AS jsonb))"
                ),
                {"y": YEAR, "c": CODE, "d": course_raw},
            )
            conn.execute(
                text(
                    "INSERT INTO programs (year, id, kind, title, college, trust, document) "
                    "VALUES (:y, 'sample', 'minor', 'Synthetic program', 'Synthetic college', "
                    "'ingested', CAST(:d AS jsonb))"
                ),
                {"y": YEAR, "d": program_raw},
            )

        command.upgrade(migrations, "head")
        tables = set(sa_inspect(engine).get_table_names())
        assert {"regulations", "discrepancies", "program_index"} <= tables

        repository = PostgresCatalogRepository(engine)
        before_seed = repository.get_catalog(YEAR)
        assert before_seed is not None
        assert before_seed.programs[0].id == "sample"
        assert before_seed.regulations is None
        assert before_seed.program_index == ()

        seed()
        after_seed = repository.get_catalog(YEAR)
        assert after_seed == FileCatalogRepository(catalog_dir).get_catalog(YEAR)

        command.downgrade(migrations, "0001_catalog")
        tables_after_downgrade = set(sa_inspect(engine).get_table_names())
        assert not ({"regulations", "discrepancies", "program_index"} & tables_after_downgrade)
        assert {"catalog_years", "programs", "courses", "carolina_core"} <= tables_after_downgrade
    finally:
        engine.dispose()
        command.downgrade(migrations, "base")
