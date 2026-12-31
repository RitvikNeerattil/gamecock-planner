from pathlib import Path

from gamecock.catalog.files import FileCatalogRepository
from gamecock.domain.requirements import iter_leaf_sources

from pipeline.build import DATA_ROOT
from pipeline.catalog import read_catalog, write_catalog
from pipeline.fetch import REPO_ROOT
from pipeline.reports import coverage_text, discrepancy_text
from pipeline.validate import inspect


def _committed_years() -> tuple[str, ...]:
    return tuple(
        sorted(
            path.name
            for path in DATA_ROOT.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )
    )


def test_committed_catalogs_pass_schema_round_trip_and_determinism(tmp_path: Path) -> None:
    years = _committed_years()
    assert "2026-2027" in years
    file_repo = FileCatalogRepository(DATA_ROOT)
    assert file_repo.list_years() == list(years)

    for year in years:
        year_dir = DATA_ROOT / year
        catalog = read_catalog(year_dir)
        api_catalog = file_repo.get_catalog(year)
        assert api_catalog is not None
        assert api_catalog.manifest == catalog.manifest
        assert api_catalog.programs == catalog.programs
        assert api_catalog.courses == catalog.courses
        assert api_catalog.carolina_core == catalog.core
        assert api_catalog.regulations == catalog.regulations
        assert api_catalog.discrepancies == catalog.discrepancies
        assert api_catalog.program_index == catalog.program_index

        write_catalog(tmp_path, catalog)
        assert read_catalog(tmp_path / year) == catalog
        written_files = sorted(
            p.relative_to(tmp_path / year) for p in (tmp_path / year).rglob("*.json")
        )
        committed_files = sorted(p.relative_to(year_dir) for p in year_dir.rglob("*.json"))
        assert written_files == committed_files
        for rel in committed_files:
            assert (tmp_path / year / rel).read_bytes() == (year_dir / rel).read_bytes()


def test_committed_catalogs_have_no_unrecorded_findings_and_full_provenance() -> None:
    for year in _committed_years():
        catalog = read_catalog(DATA_ROOT / year)
        findings = inspect(catalog)
        assert findings == catalog.findings

        # Blocks add up to the published total. Some older maps do not add up themselves.
        for x in findings:
            if x.detail.startswith("Requirement blocks sum to"):
                assert year != "2026-2027"
                assert {x.target} <= {
                    y.target for y in findings if y.detail.startswith(("Term ", "Map terms "))
                }

        manifest_sources = {source.id: source for source in catalog.manifest.sources}
        manifest_urls = {str(source.url): source for source in catalog.manifest.sources}
        for course in catalog.courses:
            src = manifest_urls.get(str(course.url))
            assert src is not None
            assert src.retrieved_at.utcoffset() is not None

        for program in catalog.programs:
            assert program.sources
            program_sources = {source.id: source for source in program.sources}
            for src in program.sources:
                assert src.retrieved_at.utcoffset() is not None
                assert manifest_sources.get(src.id) == src
            roots = (
                *program.requirements,
                *((program.prerequisites,) if program.prerequisites else ()),
            )
            for root in roots:
                for leaf, cites in iter_leaf_sources(root):
                    assert cites, f"{program.id}/{leaf.id} has no source citation"
                    for cite in cites:
                        assert cite in program_sources
                        assert program_sources[cite].retrieved_at.utcoffset() is not None

        assert catalog.program_index
        assert {p.id: p.trust for p in catalog.programs} == {
            p.id: p.trust for p in catalog.program_index if p.trust != "not_yet"
        }

        assert {item.program_id for item in catalog.skipped} == {
            p.id for p in catalog.program_index if p.trust == "not_yet"
        }
        open_programs = {item.program_id for item in catalog.discrepancies if item.status == "open"}
        assert not any(p.trust == "verified" for p in catalog.programs if p.id in open_programs)

        courses_by_code = {course.code: course for course in catalog.courses}
        assert courses_by_code["BIOL 101"].companion == "BIOL 101L"
        assert courses_by_code["BIOL 101L"].companion == "BIOL 101"
        assert courses_by_code["RUSS 319"].companion is None
        assert courses_by_code["RUSS 319L"].companion is None
        assert any(
            item.lecture == "BIOL 101" and item.lab == "BIOL 101L"
            for item in catalog.core_details.inferred_companions
        )


def test_generated_coverage_and_discrepancy_reports_are_current() -> None:
    catalogs = tuple(read_catalog(DATA_ROOT / year) for year in _committed_years())
    assert (REPO_ROOT / "COVERAGE.md").read_text(encoding="utf-8") == coverage_text(catalogs)
    assert (REPO_ROOT / "docs" / "DATA_DISCREPANCIES.md").read_text(
        encoding="utf-8"
    ) == discrepancy_text(catalogs)
