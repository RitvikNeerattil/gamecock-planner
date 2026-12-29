from dataclasses import dataclass
from typing import Protocol

from gamecock.domain.catalog import CarolinaCore, Course, Manifest, Program


@dataclass(frozen=True)
class Catalog:
    manifest: Manifest
    programs: tuple[Program, ...]
    courses: tuple[Course, ...]
    carolina_core: CarolinaCore


class CatalogRepository(Protocol):
    def list_years(self) -> list[str]: ...

    def get_catalog(self, year: str) -> Catalog | None: ...
