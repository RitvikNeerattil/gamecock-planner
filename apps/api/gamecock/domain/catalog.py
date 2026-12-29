"""Catalog records: courses, programs, Carolina Core, and where each fact came from."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, HttpUrl, model_validator

from gamecock.domain.base import CatalogYear, CourseCode, HourRange, Hours, Model, Slug
from gamecock.domain.prerequisites import PrereqExpr
from gamecock.domain.requirements import (
    Component,
    CoreOutcome,
    RequirementNode,
    iter_nodes,
)

Trust = Literal["verified", "ingested"]
Season = Literal["fall", "spring", "summer"]


class SourceRef(Model):
    id: Slug
    kind: Literal["bulletin", "major_map", "department_page", "regulation"]
    url: HttpUrl
    retrieved_at: datetime
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class CoreCredit(Model):
    outcome: CoreOutcome
    effective_from: str = Field(pattern=r"^(Spring|Summer|Fall) 20\d{2}$")
    overlay_with: tuple[CoreOutcome, ...] = ()


class Course(Model):
    code: CourseCode
    title: str = Field(min_length=1, max_length=200)
    hours: HourRange
    prerequisites: PrereqExpr | None = None
    corequisites: PrereqExpr | None = None
    cross_listed: tuple[CourseCode, ...] = ()
    core: tuple[CoreCredit, ...] = ()
    seasons: tuple[Season, ...] = Field(
        default=(), description="Published term restriction. Empty means unknown."
    )
    url: HttpUrl


class GpaRule(Model):
    label: str
    minimum: float = Field(ge=0, le=4)
    scope: Literal["institutional", "nodes"]
    node_ids: tuple[Slug, ...] = ()
    extra_courses: tuple[CourseCode, ...] = ()

    @model_validator(mode="after")
    def _scoped(self) -> Self:
        if self.scope == "nodes" and not (self.node_ids or self.extra_courses):
            raise ValueError("a node-scoped GPA rule needs node_ids or extra_courses")
        return self


class ScopeRef(Model):
    """Part of a student's combined requirements: a component, or one node of this program."""

    component: Component | None = None
    node_id: Slug | None = None
    where: Literal["this", "others", "anywhere"] = "this"

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.component is None) == (self.node_id is None):
            raise ValueError("set exactly one of component or node_id")
        if self.node_id is not None and self.where != "this":
            raise ValueError("node_id can only refer to this program")
        return self


class SharingRule(Model):
    """Limits courses counted in both ``a`` and ``b``. ``max_courses=0`` forbids sharing."""

    a: ScopeRef
    b: ScopeRef
    max_courses: int = Field(default=0, ge=0)
    note: str = Field(min_length=1, max_length=400)
    source_id: Slug


class MapItem(Model):
    label: str = Field(min_length=1, max_length=200)
    hours: HourRange
    courses: tuple[CourseCode, ...] = Field(default=(), description="Any one of these.")
    outcome: CoreOutcome | None = None
    critical: bool = False
    min_grade: str | None = None
    seasons: tuple[Season, ...] = ()


class MapTerm(Model):
    index: int = Field(ge=1, le=12)
    items: tuple[MapItem, ...] = Field(min_length=1)
    published_hours: HourRange | None = None


class Program(Model):
    id: Slug
    year: CatalogYear
    kind: Literal["major", "minor"]
    title: str
    degree: str | None = None
    college: str
    total_hours: HourRange = Field(description="Degree total for a major, minor total for a minor.")
    requirements: tuple[RequirementNode, ...] = Field(min_length=1)
    gpa_rules: tuple[GpaRule, ...] = ()
    sharing: tuple[SharingRule, ...] = ()
    excluded_with: tuple[Slug, ...] = Field(
        default=(), description="Programs that may not be combined with this one."
    )
    major_map: tuple[MapTerm, ...] = ()
    sources: tuple[SourceRef, ...] = Field(min_length=1)
    trust: Trust
    trust_note: str | None = Field(default=None, max_length=600)
    discrepancy_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [n.id for root in self.requirements for n in iter_nodes(root)]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate node ids: {', '.join(duplicates)}")
        known = set(ids)
        used = {i for rule in self.gpa_rules for i in rule.node_ids}
        used |= {s.node_id for rule in self.sharing for s in (rule.a, rule.b) if s.node_id}
        if missing := sorted(used - known):
            raise ValueError(f"unknown node ids: {', '.join(missing)}")
        source_ids = {s.id for s in self.sources}
        if bad := sorted({r.source_id for r in self.sharing} - source_ids):
            raise ValueError(f"unknown source ids: {', '.join(bad)}")
        if any(root.component is None for root in self.requirements):
            raise ValueError("every top-level requirement needs a component")
        if self.trust == "verified" and len({str(s.url) for s in self.sources}) < 2:
            raise ValueError("a verified program needs at least two sources")
        return self


class CoreRequirement(Model):
    outcome: CoreOutcome
    label: str
    hours: Hours
    overlay_allowed: bool


class CarolinaCore(Model):
    year: CatalogYear
    minimum_hours: Hours
    max_overlays: int = Field(ge=0)
    outcomes: tuple[CoreRequirement, ...]
    founding_documents: tuple[CourseCode, ...] = Field(min_length=1)
    sources: tuple[SourceRef, ...] = Field(min_length=1)


class Manifest(Model):
    year: CatalogYear
    updated_at: datetime
    program_count: int = Field(ge=0)
    course_count: int = Field(ge=0)
    sources: tuple[SourceRef, ...]
