from dataclasses import dataclass
from typing import Literal, Protocol

from pydantic import HttpUrl

from gamecock.domain.base import Model, Slug
from gamecock.domain.catalog import CarolinaCore, Course, Discrepancy, Manifest, Program, Regulations


class ProgramSummary(Model):
    id: Slug
    kind: Literal["major", "minor", "certificate"]
    title: str
    college: str
    excluded_with: tuple[Slug, ...] = ()
    trust: Literal["not_yet", "ingested", "verified"]
    bulletin_url: HttpUrl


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
