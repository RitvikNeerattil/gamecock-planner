"""What the audit, graph and planner return."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from gamecock.domain.base import CatalogYear, HourRange, Hours, Model, Slug
from gamecock.domain.catalog import SourceRef, Trust
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import Component, CoreOutcome
from gamecock.domain.student import TermLabel

AuditStatus = Literal[
    "complete", "in_progress", "partial", "not_started", "needs_review", "placeholder"
]
PrereqStatus = Literal["confirmed", "conditional", "unresolved", "unmet"]


class AppliedCourse(Model):
    record_id: str
    code: str
    hours: Hours
    in_progress: bool = False
    counts_for_hours: bool = Field(
        default=True,
        description="False when this use adds no hours to this program's total, as with the "
        "second half of an overlay. Decided separately for each program.",
    )


class AuditNode(Model):
    id: str
    label: str
    type: str
    component: Component | None = Field(description="None for program prerequisites.")
    status: AuditStatus
    optional: bool = False
    applied: tuple[AppliedCourse, ...] = ()
    hours_required: Hours | None = None
    hours_applied: Hours = 0
    remaining: str | None = Field(default=None, description="Plain-language gap.")
    suggestions: tuple[str, ...] = Field(default=(), description="Course codes that would help.")
    note: str | None = None
    used_fallback: bool = False
    children: tuple[AuditNode, ...] = ()


class GpaResult(Model):
    label: str
    minimum: float
    actual: float | None
    met: bool | None = Field(
        description="None when no graded courses are in scope yet, or when it depends on "
        "courses an advisor must place."
    )


class HoursResult(Model):
    label: str
    required: Hours
    earned: Hours
    in_progress: Hours
    met: bool | None = Field(description="None when only an advisor can decide.")


class ProgramAudit(Model):
    program_id: Slug
    title: str
    kind: Literal["major", "minor"]
    status: AuditStatus
    trust: Trust
    trust_note: str | None = None
    requirements: tuple[AuditNode, ...]
    gpa: tuple[GpaResult, ...] = ()
    hours: tuple[HoursResult, ...] = ()
    overlays_used: int = Field(default=0, ge=0)
    review_count: int = Field(ge=0, description="Rules that need an advisor to decide.")
    sources: tuple[SourceRef, ...]


class AuditResult(Model):
    year: CatalogYear
    programs: tuple[ProgramAudit, ...]
    unused: tuple[AppliedCourse, ...] = Field(description="Credit not applied to anything.")
    warnings: tuple[str, ...] = ()
    data_updated_at: datetime
    disclaimer: str


class GraphGroup(Model):
    """One printed condition of a course. Every group must be met; one alternative meets it."""

    id: str = Field(description="The same value as `GraphEdge.group`.")
    kind: Literal["prerequisite", "corequisite"]
    text: str = Field(description="Every alternative, including text we could not structure.")
    status: PrereqStatus = Field(description="From the student's own records.")
    drawn: bool = Field(
        description="True when the group has edges, one for each course in it. False when it has "
        "none, because it names no course or one of its courses is left out of the graph."
    )


class GraphNode(Model):
    """One course. Cross-listed codes share a node."""

    code: str
    title: str
    hours: HourRange | None = Field(description="None when the course is not in this catalog.")
    status: Literal["complete", "in_progress", "available", "conditional", "locked", "needs_review"]
    required: bool = Field(description="False for an alternative, a prerequisite or an elective.")
    depth: int = Field(
        ge=0,
        description="Longest chain of drawn prerequisites before this course. Courses that are "
        "prerequisites of each other share a depth.",
    )
    aliases: tuple[str, ...] = Field(default=(), description="Cross-listed codes, same course.")
    program_ids: tuple[Slug, ...] = Field(
        default=(), description="Selected programs that name this course."
    )
    groups: tuple[GraphGroup, ...] = Field(
        default=(), description="All printed prerequisites and corequisites, drawn or not."
    )
    unparsed: tuple[str, ...] = Field(default=(), description="Conditions we could not structure.")
    notes: tuple[str, ...] = Field(default=(), description="Plain-language warnings to show.")


class GraphEdge(Model):
    source: str
    target: str
    group: str = Field(description="Edges to one target sharing a group are alternatives.")
    min_grade: MinGrade | None = None
    concurrent: bool = False
    kind: Literal["prerequisite", "corequisite"] = "prerequisite"


class GraphList(Model):
    """A choice too long to draw, such as any course of a subject above a level."""

    program_id: Slug
    node_id: Slug
    label: str
    required: bool
    rule: str = Field(description="What to choose, in plain language.")
    course_count: int = Field(ge=0, description="Catalog courses that match.")
    courses: tuple[str, ...] = Field(description="Matching codes, at most the first 100.")


class PrereqGraph(Model):
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    lists: tuple[GraphList, ...] = Field(
        default=(),
        description="Choices left out of `nodes`. The student's own courses are always nodes.",
    )


class PlannedItem(Model):
    """One course or placeholder. A lecture and its lab are two items in the plan."""

    label: str
    course: str | None = Field(default=None, description="None for a placeholder choice.")
    outcome: CoreOutcome | None = None
    requirement: str | None = Field(
        default=None, description="The node a placeholder stands for. None for a course."
    )
    hours: Hours
    satisfies: tuple[str, ...] = Field(description="Requirement nodes as 'program-id/node-id'.")
    options: tuple[str, ...] = Field(
        default=(), description="Other courses that would fill the same place."
    )
    min_grade: MinGrade | None = Field(
        default=None, description="Grade needed for the requirements and later courses it serves."
    )
    offering: Literal["matches", "conflict", "unknown"] = "unknown"
    prerequisites: PrereqStatus = "confirmed"
    locked: bool = False
    problems: tuple[str, ...] = ()


class PlannedTerm(Model):
    term: TermLabel
    hours: Hours
    items: tuple[PlannedItem, ...]
    problems: tuple[str, ...] = ()


class PlanResult(Model):
    outcome: Literal["complete", "conditional", "needs_changes", "infeasible", "search_limit"] = (
        Field(description="needs_changes is only returned for a plan the student edited.")
    )
    terms: tuple[PlannedTerm, ...] = ()
    blockers: tuple[str, ...] = Field(
        default=(), description="Conflicting inputs, when infeasible."
    )
    open_items: tuple[str, ...] = Field(
        default=(), description="Placeholders, unknown prerequisites and advisor items."
    )
    unmet: tuple[str, ...] = Field(
        default=(), description="Requirements the edited plan leaves unmet."
    )
    warnings: tuple[str, ...] = ()
    checks_meeting_times: Literal[False] = False
    data_updated_at: datetime
    disclaimer: str
