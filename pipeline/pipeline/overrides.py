"""Apply explicit, reviewed changes to known catalog records."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any, Literal

from gamecock.domain.base import CatalogYear, Model
from gamecock.domain.catalog import Course, Program, SourceRef
from pydantic import Field, HttpUrl

from pipeline.fetch import Fetcher


class Target(Model):
    year: CatalogYear
    kind: Literal["course", "program"]
    id: str = Field(min_length=1)


class Override(Model):
    target: Target
    change: dict[str, Any] = Field(min_length=1)
    reason: str = Field(min_length=1, max_length=400)
    source_url: HttpUrl
    reviewer: str = Field(min_length=1, max_length=100)
    date: date


def _patch(original: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    updated = dict(original)
    for key, change in patch.items():
        if key not in original:
            raise ValueError(f"Override targets missing field {key!r}")
        before = original[key]
        updated[key] = (
            _patch(before, change)
            if isinstance(before, dict) and isinstance(change, dict)
            else change
        )
    return updated


def load_overrides(directory: Path) -> tuple[Override, ...]:
    return tuple(
        Override.model_validate_json(path.read_bytes()) for path in sorted(directory.glob("*.json"))
    )


def apply_overrides(
    year: str,
    rules: tuple[Override, ...],
    courses: dict[str, Course],
    programs: dict[str, Program],
    fetcher: Fetcher,
) -> tuple[tuple[Override, ...], tuple[SourceRef, ...]]:
    applied: list[Override] = []
    sources: list[SourceRef] = []
    for rule in rules:
        target = rule.target
        if target.year != year:
            continue
        if (target.kind == "course" and target.id not in courses) or (
            target.kind == "program" and target.id not in programs
        ):
            raise ValueError(
                f"Override target no longer exists: {target.kind} {target.id} ({year})"
            )
        if set(rule.change) & {"code", "id", "year", "url", "trust", "sources"}:
            raise ValueError(f"Override modifies immutable identity or source fields: {target.id}")
        source = fetcher.fetch(str(rule.source_url)).source(kind="regulation")
        if target.kind == "course":
            courses[target.id] = Course.model_validate(
                _patch(courses[target.id].model_dump(), rule.change)
            )
        else:
            raw = _patch(programs[target.id].model_dump(), rule.change)
            if source.id not in {entry.id for entry in programs[target.id].sources}:
                raw["sources"] = (*raw["sources"], source.model_dump())
            programs[target.id] = Program.model_validate(raw)
        applied.append(rule)
        sources.append(source)
    return tuple(applied), tuple(sources)
