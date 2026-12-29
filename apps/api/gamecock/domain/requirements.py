"""The generic requirement tree. No program, subject or course is special here."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from gamecock.domain.base import CourseCode, HourRange, Hours, Model, Slug, number_of, subject_of
from gamecock.domain.grades import MinGrade

Component = Literal[
    "carolina_core", "college", "program", "major", "minor", "concentration", "elective"
]
CoreOutcome = Literal["AIU", "ARP", "CMS", "CMW", "GFL", "GHS", "GSS", "INF", "SCI", "VSR"]


class SubjectRange(Model):
    """Courses of one subject; ``subject=None`` means any subject."""

    subject: Annotated[str, Field(pattern=r"^[A-Z]{4}$")] | None = None
    min_number: int = Field(default=101, ge=0, le=999)
    max_number: int = Field(default=999, ge=0, le=999)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min_number > self.max_number:
            raise ValueError("min_number exceeds max_number")
        return self

    def matches(self, code: str) -> bool:
        return (self.subject is None or subject_of(code) == self.subject) and (
            self.min_number <= number_of(code) <= self.max_number
        )


class CourseFilter(Model):
    """Selects courses.

    A course is selected when it matches ANY of ``courses``, ``ranges`` or ``outcomes``,
    AND satisfies ``course_hours`` when given, AND is not excluded.
    """

    courses: tuple[CourseCode, ...] = ()
    ranges: tuple[SubjectRange, ...] = ()
    outcomes: tuple[CoreOutcome, ...] = ()
    course_hours: HourRange | None = None
    exclude_courses: tuple[CourseCode, ...] = ()
    exclude_ranges: tuple[SubjectRange, ...] = ()

    @model_validator(mode="after")
    def _selects_something(self) -> Self:
        if not (self.courses or self.ranges or self.outcomes):
            raise ValueError("a filter needs courses, ranges or outcomes")
        return self

    def matches(self, code: str, *, hours: float, outcomes: frozenset[str]) -> bool:
        if code in self.exclude_courses or any(r.matches(code) for r in self.exclude_ranges):
            return False
        limits = self.course_hours
        if limits is not None and not limits.min <= hours <= limits.max:
            return False
        return (
            code in self.courses
            or any(r.matches(code) for r in self.ranges)
            or not outcomes.isdisjoint(self.outcomes)
        )


class NodeBase(Model):
    id: Slug
    label: str = Field(min_length=1, max_length=300)
    component: Component | None = Field(
        default=None, description="Inherited from the nearest ancestor when omitted."
    )
    hours: HourRange | None = Field(default=None, description="Published hours for this block.")
    min_grade: MinGrade | None = Field(
        default=None, description="Inherited by descendants unless they set their own."
    )
    optional: bool = Field(default=False, description="Shown, but not needed to graduate.")
    note: str | None = Field(default=None, max_length=600)


class AllNode(NodeBase):
    type: Literal["all"] = "all"
    children: tuple[RequirementNode, ...] = Field(min_length=1)


class AnyNode(NodeBase):
    type: Literal["any"] = "any"
    n: int = Field(default=1, ge=1)
    children: tuple[RequirementNode, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _enough_children(self) -> Self:
        if self.n > len(self.children):
            raise ValueError(f"{self.id}: needs {self.n} of only {len(self.children)} children")
        return self


class CourseNode(NodeBase):
    type: Literal["course"] = "course"
    course: CourseCode


class CreditsNode(NodeBase):
    type: Literal["credits"] = "credits"
    required_hours: Hours
    filter: CourseFilter


class CountNode(NodeBase):
    type: Literal["count"] = "count"
    n: int = Field(ge=1)
    filter: CourseFilter


class AttestNode(NodeBase):
    """Something only the student can confirm, for example a placement score."""

    type: Literal["attest"] = "attest"
    prompt: str = Field(min_length=1, max_length=400)


class ManualNode(NodeBase):
    """A published rule we could not structure. Never counted as met or unmet."""

    type: Literal["manual"] = "manual"
    reason: str = Field(min_length=1, max_length=400)


type RequirementNode = Annotated[
    AllNode | AnyNode | CourseNode | CreditsNode | CountNode | AttestNode | ManualNode,
    Field(discriminator="type"),
]

AllNode.model_rebuild()
AnyNode.model_rebuild()


def iter_nodes(node: RequirementNode) -> Iterator[RequirementNode]:
    yield node
    if isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from iter_nodes(child)


def referenced_courses(node: RequirementNode) -> Iterator[str]:
    """Every course code named explicitly anywhere in the tree."""
    for item in iter_nodes(node):
        if isinstance(item, CourseNode):
            yield item.course
        elif isinstance(item, CreditsNode | CountNode):
            yield from item.filter.courses
            yield from item.filter.exclude_courses
