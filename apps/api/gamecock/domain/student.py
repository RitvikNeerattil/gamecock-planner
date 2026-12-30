"""Student inputs. None of these models has a field for a name, ID, birth date or address."""

from __future__ import annotations

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from gamecock.domain.base import CatalogYear, CourseCode, Hours, Model, Slug
from gamecock.domain.grades import CreditOrigin

# `unresolved`: the grade was not recognised. It earns nothing until the student confirms it.
RecordStatus = Literal["completed", "in_progress", "withdrawn", "no_credit", "unresolved"]
NodeRef = Annotated[str, Field(min_length=1, max_length=200, description="'program-id/node-id'")]
TermLabel = Annotated[str, Field(pattern=r"^(Spring|Summer|Fall) (19|20)\d{2}$")]


class CourseRecord(Model):
    """One transcript line. ``code`` is free text: transfer credit may have no USC match."""

    id: str = Field(min_length=1, max_length=40)
    code: str = Field(min_length=1, max_length=20)
    title: str = Field(default="", max_length=200)
    hours: Hours
    grade: str | None = Field(default=None, max_length=8)
    term: TermLabel | None = None
    status: RecordStatus
    origin: CreditOrigin = "usc"
    excluded_from_gpa: bool = Field(default=False, description="Grade forgiveness was applied.")
    superseded: bool = Field(default=False, description="Repeated later; earns no credit here.")


class TranscriptTotals(Model):
    attempted: Hours | None = None
    earned: Hours | None = None
    gpa_hours: Hours | None = None
    quality_points: float | None = Field(default=None, ge=0)
    gpa: float | None = Field(default=None, ge=0, le=4)


class ParseIssue(Model):
    """A problem to show the student. Messages must never quote raw transcript text."""

    severity: Literal["info", "warning", "error"]
    code: Slug
    message: str = Field(max_length=300)
    record_id: str | None = None


class ParsedTranscript(Model):
    records: tuple[CourseRecord, ...]
    printed: TranscriptTotals
    computed: TranscriptTotals
    totals_match: bool | None = Field(description="None when the transcript prints no totals.")
    issues: tuple[ParseIssue, ...] = ()


class AuditRequest(Model):
    year: CatalogYear
    program_ids: tuple[Slug, ...] = Field(min_length=1, max_length=6)
    records: tuple[CourseRecord, ...] = Field(max_length=200)
    attested: tuple[NodeRef, ...] = Field(
        default=(), max_length=50, description="Attest nodes as 'program-id/node-id'."
    )
    choices: tuple[NodeRef, ...] = Field(
        default=(),
        max_length=50,
        description="Children of `any` nodes the student picked, as 'program-id/node-id', "
        "for example a concentration in place of major electives.",
    )


class PlanPreferences(Model):
    start_term: TermLabel
    max_hours: int = Field(default=16, ge=3, le=21)
    include_summers: bool = False
    max_summer_hours: int = Field(
        default=6, ge=1, le=18, description="The student's own limit, not a published rule."
    )
    max_terms: int = Field(default=12, ge=1, le=18)
    locked_terms: tuple[TermLabel, ...] = Field(
        default=(),
        max_length=18,
        description="Terms that hold only their locked placements. Nothing is added to them.",
    )


class Placement(Model):
    """A course, or a choice still to be made for one requirement, in a term."""

    course: CourseCode | None = None
    requirement: str | None = Field(
        default=None, max_length=200, description="Placeholder for 'program-id/node-id'."
    )
    hours: Hours | None = Field(default=None, description="For a placeholder. Defaults to 3.")
    term: TermLabel

    @model_validator(mode="after")
    def _one_target(self) -> Self:
        if (self.course is None) == (self.requirement is None):
            raise ValueError("set exactly one of course or requirement")
        return self


class PlanRequest(Model):
    audit: AuditRequest
    preferences: PlanPreferences
    locked: tuple[Placement, ...] = Field(default=(), max_length=80)


class PlanCheckRequest(Model):
    """A plan the student edited. It is checked as it stands; nothing is moved."""

    audit: AuditRequest
    preferences: PlanPreferences
    placements: tuple[Placement, ...] = Field(max_length=120)


class GraphRequest(AuditRequest):
    """Same inputs as an audit, so both agree on placements and chosen concentrations."""
