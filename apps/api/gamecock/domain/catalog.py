"""Catalog records: courses, programs, Carolina Core, and where each fact came from."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, HttpUrl, model_validator

from gamecock.domain.base import CatalogYear, CourseCode, HourRange, Hours, Model, Slug
from gamecock.domain.grades import MinGrade
from gamecock.domain.prerequisites import PrereqExpr
from gamecock.domain.requirements import (
    Component,
    CoreOutcome,
    RequirementNode,
    iter_leaf_sources,
    iter_nodes,
)

Trust = Literal["verified", "ingested"]
SummaryTrust = Literal["not_yet", "ingested", "verified"]
ProgramKind = Literal["major", "minor", "certificate"]
Season = Literal["fall", "spring", "summer"]


class ProgramSummary(Model):
    id: Slug
    kind: ProgramKind
    title: str
    college: str
    excluded_with: tuple[Slug, ...] = ()
    trust: SummaryTrust
    bulletin_url: HttpUrl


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
    cross_listed: tuple[CourseCode, ...] = Field(
        default=(), description="Interchangeable: the same course under another code."
    )
    mutually_exclusive_with: tuple[CourseCode, ...] = Field(
        default=(), description="Not interchangeable, but credit is given for only one."
    )
    companion: CourseCode | None = Field(
        default=None, description="Paired lecture or lab, for example CHEM 111 and CHEM 111L."
    )
    repeatable: bool = Field(default=False, description="May be repeated for credit.")
    max_degree_hours: Hours | None = None
    core: tuple[CoreCredit, ...] = ()
    seasons: tuple[Season, ...] = Field(
        default=(), description="Published term restriction. Empty means unknown."
    )
    url: HttpUrl


class GpaRule(Model):
    """A minimum GPA over all USC work, or over the courses that belong to some nodes.

    ``node_ids`` says which courses are in scope: those the nodes name, plus those applied
    to them. Every graded attempt of such a course counts, including repeated ones; forgiven
    attempts are left out only with ``apply_forgiveness``.
    """

    label: str
    minimum: float = Field(ge=0, le=4)
    scope: Literal["institutional", "nodes"]
    node_ids: tuple[Slug, ...] = ()
    extra_courses: tuple[CourseCode, ...] = ()
    apply_forgiveness: bool = Field(
        default=False,
        description="Institutional GPA honours grade forgiveness. Program GPAs do not, unless "
        "the college says so.",
    )

    @model_validator(mode="after")
    def _scoped(self) -> Self:
        if self.scope == "nodes" and not (self.node_ids or self.extra_courses):
            raise ValueError("a node-scoped GPA rule needs node_ids or extra_courses")
        return self


class RepeatRule(Model):
    """A college's limits on repeating its own courses. Breaches are warnings, not failures.

    Withdrawn and audited enrolments are not attempts. Courses marked ``repeatable`` are
    exempt.
    """

    subjects: tuple[Annotated[str, Field(pattern=r"^[A-Z]{4}$")], ...] = Field(min_length=1)
    max_attempts: int = Field(ge=1)
    max_repeated_courses: int | None = Field(default=None, ge=0)
    no_repeat_at_or_above: MinGrade | None = None
    source_id: Slug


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
    min_grade: MinGrade | None = None
    seasons: tuple[Season, ...] = ()


class MapTerm(Model):
    index: int = Field(ge=1, le=12)
    items: tuple[MapItem, ...] = Field(min_length=1)
    published_hours: HourRange | None = None


class ConcentrationMap(Model):
    """The major map of the students who picked these options."""

    node_ids: tuple[str, ...] = Field(min_length=1)
    terms: tuple[MapTerm, ...] = Field(min_length=1)
    total_hours: HourRange | None = Field(
        default=None, description="The degree total for these students, when it is their own."
    )


class Program(Model):
    id: Slug
    year: CatalogYear
    kind: Literal["major", "minor"]
    title: str
    degree: str | None = None
    college: str
    total_hours: HourRange = Field(description="Degree total for a major, minor total for a minor.")
    prerequisites: RequirementNode | None = Field(
        default=None,
        description="Needed to start the program. Outside its hours, sharing rules, exclusive "
        "components and residency shares, so it needs no component.",
    )
    requirements: tuple[RequirementNode, ...] = Field(min_length=1)
    gpa_rules: tuple[GpaRule, ...] = ()
    repeat_rules: tuple[RepeatRule, ...] = ()
    sharing: tuple[SharingRule, ...] = ()
    excluded_with: tuple[Slug, ...] = Field(
        default=(), description="Programs that may not be combined with this one."
    )
    major_map: tuple[MapTerm, ...] = Field(
        default=(), description="The map for the whole major. Empty when there is none."
    )
    concentration_maps: tuple[ConcentrationMap, ...] = ()
    sources: tuple[SourceRef, ...] = Field(min_length=1)
    trust: Trust
    trust_note: str | None = Field(default=None, max_length=600)
    discrepancy_ids: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        roots = (*self.requirements, *((self.prerequisites,) if self.prerequisites else ()))
        nodes = [n for root in roots for n in iter_nodes(root)]
        ids = [n.id for n in nodes]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        if duplicates:
            raise ValueError(f"duplicate node ids: {', '.join(duplicates)}")
        known = set(ids)
        used = {i for rule in self.gpa_rules for i in rule.node_ids}
        used |= {s.node_id for rule in self.sharing for s in (rule.a, rule.b) if s.node_id}
        used |= {i for entry in self.concentration_maps for i in entry.node_ids}
        if missing := sorted(used - known):
            raise ValueError(f"unknown node ids: {', '.join(missing)}")
        source_ids = {s.id for s in self.sources}
        cited = {r.source_id for r in self.sharing} | {r.source_id for r in self.repeat_rules}
        cited |= {s for n in nodes for s in n.source_ids}
        if bad := sorted(cited - source_ids):
            raise ValueError(f"unknown source ids: {', '.join(bad)}")
        if any(root.component is None for root in self.requirements):
            raise ValueError("every top-level requirement needs a component")
        if self.trust == "verified":
            url = {s.id: str(s.url) for s in self.sources}
            for root in roots:
                for leaf, cites in iter_leaf_sources(root):
                    if len({url[c] for c in cites}) < 2:
                        raise ValueError(f"verified, but {leaf.id} has fewer than two sources")
        return self


class CoreRequirement(Model):
    outcome: CoreOutcome
    label: str
    hours: Hours
    overlay_allowed: bool = Field(
        description="An overlay is valid when at least one of its two outcomes allows it."
    )


class IntegrativeCourses(Model):
    """Courses a major accepts for the Carolina Core integrative requirement."""

    program_id: Slug
    courses: tuple[CourseCode, ...] = Field(min_length=1)


class CarolinaCore(Model):
    year: CatalogYear
    minimum_hours: Hours
    max_overlays: int = Field(ge=0)
    outcomes: tuple[CoreRequirement, ...]
    founding_documents: tuple[CourseCode, ...] = Field(min_length=1)
    integrative: tuple[IntegrativeCourses, ...] = ()
    sources: tuple[SourceRef, ...] = Field(min_length=1)


class Manifest(Model):
    year: CatalogYear
    updated_at: datetime
    program_count: int = Field(ge=0)
    course_count: int = Field(ge=0)
    sources: tuple[SourceRef, ...]


class ResidencyBand(Model):
    total_hours: HourRange
    minimum_hours: Hours


class Regulations(Model):
    """University-wide rules that apply to every program of a catalog year."""

    year: CatalogYear
    residency: tuple[ResidencyBand, ...] = Field(min_length=1)
    major_residency_share: float = Field(ge=0, le=1)
    minor_residency_share: float = Field(ge=0, le=1)
    max_remedial_number: int = Field(description="Courses at or below this earn no degree credit.")
    max_forgiven_courses: int = Field(ge=0)
    exclusive_components: tuple[Component, ...] = Field(
        description="Within one program a course may count toward only one of these."
    )
    sources: tuple[SourceRef, ...] = Field(min_length=1)

    def residency_for(self, program: Program) -> float | None:
        """Hours a degree must earn at the University, or None when no band covers it."""
        total = program.total_hours.min
        return next(
            (
                band.minimum_hours
                for band in self.residency
                if band.total_hours.min <= total <= band.total_hours.max
            ),
            None,
        )


class Discrepancy(Model):
    """A difference between official sources. Never resolved without evidence."""

    id: Slug
    program_id: Slug
    year: CatalogYear
    kind: Literal["course", "hours", "grade", "total", "term", "rule"]
    detail: str = Field(min_length=1, max_length=600)
    source_ids: tuple[Slug, ...] = Field(min_length=2)
    status: Literal["open", "resolved"]
    resolution: str | None = Field(default=None, max_length=600)
    reviewed_by: str | None = None

    @model_validator(mode="after")
    def _resolved_has_reason(self) -> Self:
        if self.status == "resolved" and not (self.resolution and self.reviewed_by):
            raise ValueError("a resolved discrepancy needs a resolution and a reviewer")
        return self
