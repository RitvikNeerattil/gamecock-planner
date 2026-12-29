"""What the audit, graph and planner return."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import Field

from gamecock.domain.base import CatalogYear, HourRange, Hours, Model, Slug
from gamecock.domain.catalog import SourceRef, Trust
from gamecock.domain.requirements import Component, CoreOutcome
from gamecock.domain.student import TermLabel

AuditStatus = Literal["complete", "in_progress", "partial", "not_started", "needs_review"]


class AppliedCourse(Model):
    record_id: str
    code: str
    hours: Hours
    in_progress: bool = False


class AuditNode(Model):
    id: str
    label: str
    type: str
    component: Component
    status: AuditStatus
    optional: bool = False
    applied: tuple[AppliedCourse, ...] = ()
    hours_required: Hours | None = None
    hours_applied: Hours = 0
    remaining: str | None = Field(default=None, description="Plain-language gap.")
    suggestions: tuple[str, ...] = Field(default=(), description="Course codes that would help.")
    note: str | None = None
    children: tuple[AuditNode, ...] = ()


class GpaResult(Model):
    label: str
    minimum: float
    actual: float | None
    met: bool | None = Field(description="None when no graded courses are in scope yet.")


class HoursResult(Model):
    label: str
    required: Hours
    earned: Hours
    in_progress: Hours
    met: bool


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
    review_count: int = Field(ge=0, description="Rules that need an advisor to decide.")
    sources: tuple[SourceRef, ...]


class AuditResult(Model):
    year: CatalogYear
    programs: tuple[ProgramAudit, ...]
    unused: tuple[AppliedCourse, ...] = Field(description="Credit not applied to anything.")
    warnings: tuple[str, ...] = ()
    data_updated_at: datetime
    disclaimer: str


class GraphNode(Model):
    code: str
    title: str
    hours: HourRange | None
    status: Literal["complete", "in_progress", "available", "locked"]
    required: bool
    depth: int = Field(ge=0)
    unparsed: tuple[str, ...] = Field(default=(), description="Conditions we could not structure.")


class GraphEdge(Model):
    source: str
    target: str
    group: str = Field(description="Edges to one target sharing a group are alternatives.")
    min_grade: str | None = None
    concurrent: bool = False


class PrereqGraph(Model):
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]


class PlannedItem(Model):
    label: str
    course: str | None = Field(default=None, description="None for a placeholder choice.")
    outcome: CoreOutcome | None = None
    hours: Hours
    satisfies: tuple[str, ...] = Field(description="Requirement nodes as 'program-id/node-id'.")
    options: tuple[str, ...] = ()
    offering: Literal["matches", "unknown"] = "unknown"


class PlannedTerm(Model):
    term: TermLabel
    hours: Hours
    items: tuple[PlannedItem, ...]


class PlanResult(Model):
    feasible: bool
    terms: tuple[PlannedTerm, ...] = ()
    blockers: tuple[str, ...] = Field(default=(), description="Why no plan exists.")
    warnings: tuple[str, ...] = ()
    checks_meeting_times: Literal[False] = False
    data_updated_at: datetime
    disclaimer: str
