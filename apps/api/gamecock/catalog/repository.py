from dataclasses import dataclass
from threading import Lock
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

__all__ = ["CachedCatalogRepository", "Catalog", "CatalogRepository", "ProgramSummary"]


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

    def get_manifest(self, year: str) -> Manifest | None: ...

    def get_catalog(self, year: str) -> Catalog | None: ...


class CachedCatalogRepository:
    """Keep each loaded year in memory until its manifest changes.

    Every audit needs the whole catalog, and reading it takes longer than the audit itself.
    """

    def __init__(self, source: CatalogRepository) -> None:
        self.source = source
        self._lock = Lock()
        self._loaded: dict[str, Catalog] = {}

    def list_years(self) -> list[str]:
        return self.source.list_years()

    def get_manifest(self, year: str) -> Manifest | None:
        return self.source.get_manifest(year)

    def get_catalog(self, year: str) -> Catalog | None:
        manifest = self.source.get_manifest(year)
        with self._lock:
            cached = self._loaded.get(year)
            if cached is None or cached.manifest != manifest:
                self._loaded.pop(year, None)
                cached = self.source.get_catalog(year) if manifest else None
                if cached is not None:
                    self._loaded[year] = cached
            return cached
