"""Validated split-file catalog snapshots and their associated evidence."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from filelock import FileLock
from gamecock.domain.base import Model
from gamecock.domain.catalog import (
    CarolinaCore,
    Course,
    Discrepancy,
    Manifest,
    Program,
    ProgramSummary,
    Regulations,
)
from pydantic import Field, TypeAdapter

from pipeline.core import CoreDetails
from pipeline.corroborate import Corroboration
from pipeline.maps import NamedMap
from pipeline.overrides import Override
from pipeline.programs import ProgramEvidence


class Evidence(Model):
    program_id: str
    bulletin: ProgramEvidence | None = None
    bulletin_maps: tuple[NamedMap, ...] = ()
    advising_maps: tuple[NamedMap, ...] = ()
    corroboration: tuple[Corroboration, ...] = ()


class Skipped(Model):
    """A program of the bulletin that is not in the catalog, and why."""

    program_id: str
    reason: str = Field(min_length=1, max_length=300)


class Finding(Model):
    kind: str
    target: str
    detail: str
    source_ids: tuple[str, ...] = ()


class Catalog(Model):
    manifest: Manifest
    courses: tuple[Course, ...]
    programs: tuple[Program, ...]
    core: CarolinaCore
    core_details: CoreDetails
    regulations: Regulations
    evidence: tuple[Evidence, ...] = ()
    discrepancies: tuple[Discrepancy, ...] = ()
    overrides: tuple[Override, ...] = ()
    findings: tuple[Finding, ...] = ()
    program_index: tuple[ProgramSummary, ...] = ()
    skipped: tuple[Skipped, ...] = ()


def _dump(value: Model | tuple[Model, ...], *, compact: bool = False) -> str:
    def fields(item: Model) -> dict[str, object]:
        return item.model_dump(mode="json", exclude_none=True, exclude_defaults=compact)

    body = [fields(item) for item in value] if isinstance(value, tuple) else fields(value)
    return json.dumps(body, indent=2, ensure_ascii=False) + "\n"


def write_catalog(root: Path, catalog: Catalog) -> None:
    year = catalog.manifest.year
    root.mkdir(parents=True, exist_ok=True)
    target = root / year
    with FileLock(str(root / f".{year}.lock")), tempfile.TemporaryDirectory(dir=root) as directory:
        staging = Path(directory) / "catalog"
        (staging / "programs").mkdir(parents=True)
        (staging / "evidence").mkdir()
        records: dict[str, Model | tuple[Model, ...]] = {
            "manifest.json": catalog.manifest,
            "courses.json": catalog.courses,
            "carolina-core.json": catalog.core,
            "core-evidence.json": catalog.core_details,
            "regulations.json": catalog.regulations,
            "discrepancies.json": catalog.discrepancies,
            "validation.json": catalog.findings,
            "applied-overrides.json": catalog.overrides,
            "program-index.json": catalog.program_index,
            "skipped.json": catalog.skipped,
        }
        for program in catalog.programs:
            records[f"programs/{program.id}.json"] = program
        for evidence in catalog.evidence:
            records[f"evidence/{evidence.program_id}.json"] = evidence
        for name, value in records.items():
            (staging / name).write_text(
                _dump(value, compact=name.startswith("evidence/")), encoding="utf-8", newline="\n"
            )
        old = Path(directory) / "previous"
        if target.exists():
            target.rename(old)
        try:
            staging.rename(target)
        except BaseException:
            if old.exists():
                old.rename(target)
            raise


def read_catalog(directory: Path) -> Catalog:
    def read[T](filename: str, kind: type[T]) -> T:
        return TypeAdapter(kind).validate_json((directory / filename).read_bytes())

    return Catalog(
        manifest=read("manifest.json", Manifest),
        courses=TypeAdapter(tuple[Course, ...]).validate_json(
            (directory / "courses.json").read_bytes()
        ),
        programs=tuple(
            Program.model_validate_json(path.read_bytes())
            for path in sorted((directory / "programs").glob("*.json"))
        ),
        core=read("carolina-core.json", CarolinaCore),
        core_details=read("core-evidence.json", CoreDetails),
        regulations=read("regulations.json", Regulations),
        evidence=tuple(
            Evidence.model_validate_json(path.read_bytes())
            for path in sorted((directory / "evidence").glob("*.json"))
        ),
        discrepancies=TypeAdapter(tuple[Discrepancy, ...]).validate_json(
            (directory / "discrepancies.json").read_bytes()
        ),
        overrides=TypeAdapter(tuple[Override, ...]).validate_json(
            (directory / "applied-overrides.json").read_bytes()
        ),
        findings=TypeAdapter(tuple[Finding, ...]).validate_json(
            (directory / "validation.json").read_bytes()
        ),
        program_index=(
            TypeAdapter(tuple[ProgramSummary, ...]).validate_json(
                (directory / "program-index.json").read_bytes()
            )
            if (directory / "program-index.json").is_file()
            else ()
        ),
        skipped=(
            TypeAdapter(tuple[Skipped, ...]).validate_json(
                (directory / "skipped.json").read_bytes()
            )
            if (directory / "skipped.json").is_file()
            else ()
        ),
    )
