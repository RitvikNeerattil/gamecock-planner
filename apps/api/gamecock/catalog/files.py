from pathlib import Path

from pydantic import TypeAdapter

from gamecock.catalog.repository import Catalog
from gamecock.domain.base import CatalogYear
from gamecock.domain.catalog import CarolinaCore, Course, Manifest, Program, Regulations

_year = TypeAdapter(CatalogYear)
_courses = TypeAdapter(tuple[Course, ...])


class FileCatalogRepository:
    def __init__(self, root: Path) -> None:
        self.root = root

    def list_years(self) -> list[str]:
        if not self.root.exists():
            return []
        return sorted(
            _year.validate_python(path.name)
            for path in self.root.iterdir()
            if path.is_dir() and not path.name.startswith(".")
        )

    def get_catalog(self, year: str) -> Catalog | None:
        directory = self.root / _year.validate_python(year)
        if not directory.exists():
            return None

        manifest = Manifest.model_validate_json((directory / "manifest.json").read_bytes())
        core = CarolinaCore.model_validate_json((directory / "carolina-core.json").read_bytes())
        courses = _courses.validate_json((directory / "courses.json").read_bytes())
        programs = tuple(
            Program.model_validate_json(path.read_bytes())
            for path in sorted((directory / "programs").glob("*.json"))
        )
        if manifest.year != year or core.year != year or any(p.year != year for p in programs):
            raise ValueError(f"Catalog year mismatch in {year}")
        if manifest.program_count != len(programs) or manifest.course_count != len(courses):
            raise ValueError(f"Catalog counts do not match the manifest for {year}")
        if len({p.id for p in programs}) != len(programs):
            raise ValueError(f"Duplicate program ID in {year}")
        if len({c.code for c in courses}) != len(courses):
            raise ValueError(f"Duplicate course code in {year}")
        path = directory / "regulations.json"
        regulations = Regulations.model_validate_json(path.read_bytes()) if path.is_file() else None
        if regulations and regulations.year != year:
            raise ValueError(f"Regulations year mismatch in {year}")
        return Catalog(
            manifest,
            tuple(sorted(programs, key=lambda program: program.id)),
            tuple(sorted(courses, key=lambda course: course.code)),
            core,
            regulations,
        )
