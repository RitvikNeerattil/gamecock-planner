"""The generic requirement tree. No program, subject or course is special here."""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from gamecock.domain.base import CourseCode, HourRange, Hours, Model, Slug, number_of, subject_of
from gamecock.domain.grades import MinGrade

# A concentration inside a major is `major`: sharing rules must not be able to miss it.
Component = Literal["carolina_core", "college", "program", "major", "minor", "elective"]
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
        """False for codes without a course number; no range can vouch for those."""
        number = number_of(code)
        if number is None or not self.min_number <= number <= self.max_number:
            return False
        return self.subject is None or subject_of(code) == self.subject


class CourseFilter(Model):
    """Selects courses.

    ``courses``, ``ranges`` and ``outcomes`` are selectors. With ``match="any"`` one hit is
    enough; with ``match="all"`` every selector that is set must hit, for example "course
    121 that carries GFL". Then ``course_hours`` must hold and no exclusion may apply.

    With ``bundle_companions`` a course and its companion, such as a 3-hour lecture and its
    1-hour lab, are judged and applied as one unit: hours are added, outcomes are the union
    of both, and each course must meet the minimum grade. A single course that satisfies
    ``course_hours`` alone still matches.
    """

    courses: tuple[CourseCode, ...] = ()
    ranges: tuple[SubjectRange, ...] = ()
    outcomes: tuple[CoreOutcome, ...] = ()
    match: Literal["any", "all"] = "any"
    course_hours: HourRange | None = None
    bundle_companions: bool = False
    exclude_courses: tuple[CourseCode, ...] = ()
    exclude_ranges: tuple[SubjectRange, ...] = ()

    @model_validator(mode="after")
    def _selects_something(self) -> Self:
        if not (self.courses or self.ranges or self.outcomes):
            raise ValueError("a filter needs courses, ranges or outcomes")
        return self

    def matches(self, codes: Iterable[str], *, hours: float, outcomes: frozenset[str]) -> bool:
        """``codes`` is the course and its cross-listed equivalents.

        ``outcomes`` holds only outcomes in effect when the course was taken.
        """
        names = frozenset(codes)
        if names & set(self.exclude_courses):
            return False
        if any(r.matches(c) for r in self.exclude_ranges for c in names):
            return False
        limits = self.course_hours
        if limits is not None and not limits.min <= hours <= limits.max:
            return False
        hits = []
        if self.courses:
            hits.append(bool(names & set(self.courses)))
        if self.ranges:
            hits.append(any(r.matches(c) for r in self.ranges for c in names))
        if self.outcomes:
            hits.append(bool(outcomes & set(self.outcomes)))
        return all(hits) if self.match == "all" else any(hits)

    def names(self, codes: Iterable[str]) -> bool:
        """Whether the course itself is listed, whatever its hours and outcomes."""
        known = frozenset(codes)
        return bool(known & set(self.courses)) or any(
            r.matches(c) for r in self.ranges for c in known
        )


class NodeBase(Model):
    id: Slug
    label: str = Field(min_length=1, max_length=300)
    component: Component | None = Field(
        default=None, description="Inherited from the nearest ancestor when omitted."
    )
    core_area: CoreOutcome | None = Field(
        default=None,
        description="The Carolina Core area this block stands for, inherited like `component`. "
        "It lets a course that is required by name take part in an overlay.",
    )
    hours: HourRange | None = Field(default=None, description="Published hours for this block.")
    min_grade: MinGrade | None = Field(
        default=None, description="Inherited by descendants unless they set their own."
    )
    optional: bool = Field(default=False, description="Shown, but not needed to graduate.")
    co_satisfy: bool = Field(
        default=False,
        description="May reuse a course applied anywhere else, in any program, regardless of "
        "sharing rules and exclusive components. Adds no hours itself: a course used only here "
        "still counts toward the degree total as elective credit.",
    )
    fallback: bool = Field(
        default=False,
        description="Permitted substitution inside an `any` node. Siblings are preferred, and "
        "using it is reported to the student for confirmation.",
    )
    source_ids: tuple[Slug, ...] = Field(
        default=(), description="Sources supporting this rule. Inherited when omitted."
    )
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
    fill_to_total: bool = Field(
        default=False,
        description="Free electives: at least `required_hours`, then whatever is still needed "
        "to reach the program's total hours.",
    )
    filter: CourseFilter


class CountNode(NodeBase):
    type: Literal["count"] = "count"
    n: int = Field(ge=1)
    filter: CourseFilter
    applied_in: Component | None = Field(
        default=None,
        description="Counts only courses that this program also applies to that component. For a "
        "rule about another choice, such as one of its courses having to fulfill the Core.",
    )


class AttestNode(NodeBase):
    """Something only the student can confirm, for example a placement score."""

    type: Literal["attest"] = "attest"
    prompt: str = Field(min_length=1, max_length=400)


class Places(Model):
    """Room for courses that a source counts but does not name."""

    n: int = Field(ge=1)
    filter: CourseFilter | None = Field(
        default=None,
        description="Courses that could fill a place. None when the source gives no hint.",
    )
    assume: CourseFilter | None = Field(
        default=None,
        description="Credit that a plan may assume to fill a place. None when only the student "
        "or an advisor can say what fills it.",
    )


class ManualNode(NodeBase):
    """A published rule we could not structure. Never counted as met or unmet."""

    type: Literal["manual"] = "manual"
    reason: str = Field(min_length=1, max_length=400)
    places: Places | None = Field(
        default=None,
        description="Set when the rule is a slot for courses. An audit leaves it to an advisor. "
        "A plan keeps room for it, or assumes that a course the student has fills it, and says so.",
    )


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


def iter_leaf_sources(
    node: RequirementNode, inherited: tuple[str, ...] = ()
) -> Iterator[tuple[RequirementNode, tuple[str, ...]]]:
    """Each leaf with the source ids that support it, after inheritance."""
    cites = node.source_ids or inherited
    if isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from iter_leaf_sources(child, cites)
    else:
        yield node, cites
