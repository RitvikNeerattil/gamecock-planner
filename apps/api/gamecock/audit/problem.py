"""Inherited tree attributes and the candidate relation, without solver dependencies."""

from dataclasses import dataclass, field

from gamecock.audit.normalize import SCALE, AuditInputError, Ledger, Unit, ticks
from gamecock.domain.grades import MinGrade, meets_minimum
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    Component,
    CoreOutcome,
    CountNode,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
)


@dataclass
class Slot:
    key: str
    program: str
    node: RequirementNode
    component: Component | None
    minimum: MinGrade | None
    ancestors: tuple[str, ...]
    prerequisite: bool
    reuse: bool
    optional: bool
    obligation: bool
    core_area: CoreOutcome | None = None
    children: tuple[str, ...] = ()
    demand: int = 0
    candidates: list[Unit] = field(default_factory=list)
    undecided: list[Unit] = field(default_factory=list)

    places: int = 0
    """Courses a plan sets aside here, though only an advisor can say which ones count."""
    assumable: int = 0
    """How many of the places real credit may take. The others hold a choice still to be made."""

    @property
    def contributes(self) -> bool:
        return not (self.reuse or self.prerequisite)

    @property
    def outcomes(self) -> tuple[CoreOutcome, ...]:
        """The Core areas this leaf is for, printed on it or on the block around it."""
        own = self.node.filter.outcomes if isinstance(self.node, CountNode | CreditsNode) else ()
        return own or ((self.core_area,) if self.core_area else ())

    @property
    def block_minimum(self) -> int:
        """Published hours of a group, which its own rules may not add up to."""
        n = self.node
        if isinstance(n, AllNode | AnyNode) and n.hours and not self.reuse:
            return ticks(n.hours.min)
        return 0

    @property
    def specificity(self) -> int:
        if isinstance(self.node, CourseNode):
            return 3
        if isinstance(self.node, CountNode | CreditsNode):
            f = self.node.filter
            if f.courses and not (f.ranges or f.outcomes):
                return 2
            if f.outcomes or any(
                r.subject or r.min_number > 101 or r.max_number < 999 for r in f.ranges
            ):
                return 1
        return 0


@dataclass
class Problem:
    ledger: Ledger
    reserved: dict[str, str] = field(default_factory=dict)
    """Records that stand for a choice still to be made, and the one leaf each may fill."""
    approved: bool = False
    """The best case: an advisor accepts every open grade and every rule we cannot read."""
    slots: dict[str, Slot] = field(default_factory=dict)
    choices: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        for p in self.ledger.programs:
            for root in p.requirements:
                self._visit(p.id, root, False, None)
            if p.prerequisites:
                self._visit(p.id, p.prerequisites, True, None)
        self.slots = dict(sorted(self.slots.items()))
        for key in self.ledger.request.attested:
            if key not in self.slots or not isinstance(self.slots[key].node, AttestNode):
                raise AuditInputError("Confirm only published attestations.")
        for key in self.ledger.request.choices:
            if (
                key not in self.slots
                or not self._alternative(self.slots[key])
                or self.slots[key].node.optional
            ):
                raise AuditInputError("Select a published alternative.")
            for k in (*self.slots[key].ancestors, key):
                if self._alternative(self.slots[k]):
                    self.choices.add(k)
        for slot in self.slots.values():
            if isinstance(slot.node, AnyNode) and (
                len(self.choices.intersection(slot.children)) > slot.node.n
                or sum(not self.slots[k].node.optional for k in slot.children) < slot.node.n
            ):
                raise AuditInputError("Too many alternatives selected for a requirement.")

    @property
    def questions(self) -> bool:
        """Whether an advisor's answer could change anything a student needs."""
        return not self.approved and any(
            s.undecided or (isinstance(s.node, ManualNode) and not s.optional)
            for s in self.slots.values()
        )

    def best_case(self) -> Problem:
        return Problem(self.ledger, self.reserved, approved=True)

    def unread(self, key: str) -> list[str]:
        """Rules inside a group whose hours are unknown, once an advisor has accepted them."""
        if not self.approved:
            return []
        return [
            k
            for k, s in self.slots.items()
            if key in s.ancestors and isinstance(s.node, ManualNode) and not (s.optional or s.reuse)
        ]

    def undecidable(self, key: str) -> bool:
        slot = self.slots[key]
        n = slot.node
        if isinstance(n, ManualNode):
            return not self.approved
        if isinstance(n, AttestNode):
            return key not in self.ledger.request.attested
        if isinstance(n, AllNode | AnyNode):
            required = [k for k in slot.children if not self.slots[k].node.optional]
            needed = n.n if isinstance(n, AnyNode) else len(required)
            return sum(not self.undecidable(c) for c in required) < needed
        if not slot.undecided:
            return False
        if isinstance(n, CreditsNode):
            return sum(u.hours for u in slot.candidates) < slot.demand
        return len(slot.candidates) < (n.n if isinstance(n, CountNode) else 1)

    def _alternative(self, slot: Slot) -> bool:
        return bool(slot.ancestors and isinstance(self.slots[slot.ancestors[-1]].node, AnyNode))

    def _visit(self, pid: str, node: RequirementNode, prereq: bool, parent: Slot | None) -> str:
        key = f"{pid}/{node.id}"
        component = node.component or (parent.component if parent else None)
        if prereq:
            component = None
        s = Slot(
            key,
            pid,
            node,
            component,
            node.min_grade or (parent.minimum if parent else None),
            (*parent.ancestors, parent.key) if parent else (),
            prereq,
            node.co_satisfy or bool(parent and parent.reuse),
            node.optional or bool(parent and parent.optional),
            parent is None or (parent.obligation and not isinstance(parent.node, AnyNode)),
            node.core_area or (parent.core_area if parent else None),
        )
        self.slots[key] = s
        if isinstance(node, AllNode | AnyNode):
            s.children = tuple(
                self._visit(pid, c, prereq, s) for c in sorted(node.children, key=lambda c: c.id)
            )
            demands = sorted(
                self.slots[k].demand
                for k in s.children
                if not self.slots[k].optional
                and not self.slots[k].reuse
                and not isinstance(self.slots[k].node, ManualNode)
            )
            s.demand = sum(demands[: node.n] if isinstance(node, AnyNode) else demands)
        elif isinstance(node, CourseNode | CountNode | CreditsNode):
            if isinstance(node, CourseNode):
                courses = self.ledger.index.equivalents(node.course)
                s.demand = ticks(courses[0].hours.min) if courses else 3 * SCALE
            elif isinstance(node, CreditsNode):
                s.demand = ticks(node.required_hours)
            else:
                s.demand = node.n * ticks(
                    node.filter.course_hours.min if node.filter.course_hours else 3
                )
            self._candidates(s, node)
        if node.hours and not isinstance(node, CreditsNode):
            s.demand = ticks(node.hours.min)
        return key

    def _candidates(self, s: Slot, node: CourseNode | CountNode | CreditsNode) -> None:
        ledger = self.ledger
        bundle = not isinstance(node, CourseNode) and node.filter.bundle_companions
        for unit in ledger.bundled if bundle else ledger.singles.values():
            if held := self.reserved.keys() & set(unit.ids):
                if len(unit.ids) == 1 and self.reserved[next(iter(held))] == s.key:
                    s.candidates.append(unit)
                continue
            if isinstance(node, CourseNode):
                if node.course not in unit.codes:
                    continue
            elif not node.filter.matches(
                unit.codes, hours=unit.hours / SCALE, outcomes=unit.outcomes
            ):
                continue
            if not unit.hours and isinstance(node, CreditsNode):
                continue
            if not ledger.fits_level(unit, node):
                continue
            grades = [
                meets_minimum(r.grade or "", s.minimum, r.origin, r.term)
                for i in unit.ids
                if (r := ledger.records[i]).status != "in_progress"
            ]
            if False not in grades:
                open_grade = None in grades and not self.approved
                (s.undecided if open_grade else s.candidates).append(unit)


@dataclass(frozen=True)
class Assignment:
    active: frozenset[str]
    selected: dict[str, tuple[Unit, ...]]
    best: Assignment | None = None
    """The same student after every advisor decision went their way, if any is open."""
