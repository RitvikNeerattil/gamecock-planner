from dataclasses import dataclass
from typing import Protocol

from gamecock.domain.catalog import CarolinaCore, Course, Manifest, Program, Regulations


@dataclass(frozen=True)
class Catalog:
    manifest: Manifest
    programs: tuple[Program, ...]
    courses: tuple[Course, ...]
    carolina_core: CarolinaCore
    regulations: Regulations | None = None


class CatalogRepository(Protocol):
    def list_years(self) -> list[str]: ...

    def get_catalog(self, year: str) -> Catalog | None: ...
