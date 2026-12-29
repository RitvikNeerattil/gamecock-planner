from dataclasses import dataclass
from typing import Protocol

from gamecock.domain.catalog import (
    CarolinaCore,
    Course,
    Discrepancy,
    Manifest,
    Program,
    ProgramSummary,
    Regulations,
)

__all__ = ["Catalog", "CatalogRepository", "ProgramSummary"]


@dataclass(frozen=True)
class Catalog:
    manifest: Manifest
    programs: tuple[Program, ...]
    courses: tuple[Course, ...]
    carolina_core: CarolinaCore
    regulations: Regulations | None = None
    discrepancies: tuple[Discrepancy, ...] = ()
    program_index: tuple[ProgramSummary, ...] = ()


class CatalogRepository(Protocol):
    def list_years(self) -> list[str]: ...

    def get_catalog(self, year: str) -> Catalog | None: ...
