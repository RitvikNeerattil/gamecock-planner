"""Audit a plan from scratch. Used on every plan we build and on every plan a student edits.

Nothing here comes from the scheduler: courses, prerequisites, terms and requirements are all
read again from the catalog and the student's record.
"""

from collections import Counter, defaultdict
from collections.abc import Collection, Iterator, Sequence
from dataclasses import replace
from typing import NamedTuple

from gamecock.audit.check import check
from gamecock.audit.evaluate import evaluate as report
from gamecock.audit.guidance import describe, suggestions
from gamecock.audit.normalize import SCALE, Catalog, Ledger, bundle, normalize, ticks
from gamecock.audit.problem import Assignment, Problem, Slot
from gamecock.audit.solve import solve
from gamecock.courses import CourseIndex, term_key
from gamecock.domain.grades import GRADE_POINTS, MinGrade
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqCourse,
    PrereqExpr,
    PrereqRange,
    iter_prereq_nodes,
)
from gamecock.domain.requirements import AnyNode, CountNode, CourseNode, CreditsNode, ManualNode
from gamecock.domain.results import (
    AuditNode,
    AuditResult,
    PlannedItem,
    PlannedTerm,
    PlanResult,
    PrereqStatus,
)
from gamecock.domain.student import AuditRequest, CourseRecord, Placement, PlanPreferences
from gamecock.graph.conditions import describe as describe_prerequisite
from gamecock.planner.pool import (
    PLACEHOLDER_HOURS,
    PlanInputError,
    all_conflicts,
    assumed,
    least_hours,
    may_choose,
    may_retake,
    offered,
    placeholder_unit,
    unsettled,
)
from gamecock.planner.schedule import finished
from gamecock.planner.terms import in_order, limit_for, season_of, term_range
from gamecock.prereq.evaluate import evaluate

DISCLAIMER = (
    "This is an unofficial plan. Confirm it with your advisor. Meeting times and seats are not "
    "checked."
)
_SATISFIED = ("complete", "in_progress")
SECTIONS = {
    "Carolina Core hours": "carolina_core",
    "Major hours in residence": "major",
    "Minor hours in residence": "minor",
}


def open_conditions(
    expr: PrereqExpr, records: Sequence[CourseRecord], term: str, index: CourseIndex, coreq: bool
) -> Iterator[str]:
    """The parts of a prerequisite that only the student or an advisor can settle."""

    if isinstance(expr, PrereqAll):
        for part in expr.items:
            yield from open_conditions(part, records, term, index, coreq)
    elif evaluate(expr, records, term, index=index, corequisite=coreq) in ("unresolved", "unmet"):
        yield describe_prerequisite(expr)


def _names(leaf: PrereqCourse | PrereqRange, codes: Collection[str]) -> bool:
    if isinstance(leaf, PrereqCourse):
        return leaf.course in codes
    return any(leaf.range.matches(c) for c in codes)


class Review(NamedTuple):
    result: PlanResult
    problem: Problem
    hours_only: bool
    """Nothing is wrong except published hours that the plan does not reach."""

    def excused(self) -> PlanResult:
        """For programs whose published hours cannot add up. That is the advisor's question."""
        r = self.result
        return r.model_copy(
            update={
                "outcome": "conditional",
                "open_items": (*r.open_items, *r.unmet),
                "unmet": (),
            }
        )


class _Review:
    def __init__(
        self,
        request: AuditRequest,
        catalog: Catalog,
        prefs: PlanPreferences,
        placements: Sequence[Placement],
        locked: frozenset[int],
    ) -> None:
        self.prefs = prefs
        self.placements = placements
        self.locked = locked
        self.base = normalize(request, catalog)
        self.index = self.base.index
        self.conflicts = all_conflicts(self.base)
        self.map_items = [i for p in self.base.programs for t in p.major_map for i in t.items]
        self.ids = [f"plan-{i:03}" for i in range(len(placements))]
        self.problems: dict[int, list[str]] = defaultdict(list)
        self.open: list[str] = []
        self.unmet: list[str] = []
        self.hours_only = True  # Every unmet line is a published hours total, not a course.
        self.warnings: list[str] = []
        self.planned = {
            i: CourseRecord(
                id=self.ids[i],
                code=p.course,
                hours=self.course_hours(p.course),
                term=p.term,
                status="in_progress",
            )
            for i, p in enumerate(placements)
            if p.course
        }
        self._audit(request, catalog)

    def course_hours(self, code: str) -> float:
        found = self.index.equivalents(code)
        course = self.index.courses.get(code) or (found[0] if found else None)
        return course.hours.min if course else 0

    def _audit(self, request: AuditRequest, catalog: Catalog) -> None:
        plain = normalize(
            request.model_copy(update={"records": (*request.records, *self.planned.values())}),
            catalog,
            planned=self.ids,
        )
        reserved = {
            self.ids[i]: p.requirement for i, p in enumerate(self.placements) if p.requirement
        }
        problem = Problem(self._with_choices(plain), reserved)
        for key in reserved.values():
            if key not in problem.slots or not may_choose(problem.slots[key].node):
                raise PlanInputError("A planned choice does not belong to these programs.")
        certain = {(k, u) for k, s in problem.slots.items() for u in s.candidates}
        explained = {self.ids[i] for i in self.planned if self._relied_on(i)}
        assumed(problem, {self.ids[i] for i in self.planned}, explained=explained)
        unsure = {(k, u) for k, s in problem.slots.items() for u in s.candidates} - certain
        self.problem = problem
        self.assignment = finished(problem) or solve(problem, work_only=True)
        self.result = report(problem, self.assignment)

        # The audit's independent checker accepts only real credit, so it checks the plan
        # without its placeholders and unconfirmed grades.
        kept = {
            k: tuple(u for u in units if (k, u) not in unsure and not reserved.keys() & u.ids)
            for k, units in self.assignment.selected.items()
        }
        for k, s in problem.slots.items():
            if isinstance(s.node, CountNode) and s.node.applied_in:
                # A rule about another choice goes when the course there does.
                there = {
                    i
                    for j, t in problem.slots.items()
                    if t.contributes
                    and t.program == s.program
                    and t.component == s.node.applied_in
                    and j != k
                    for u in kept[j]
                    for i in u.ids
                }
                kept[k] = tuple(u for u in kept[k] if there.issuperset(u.ids))
        real = Assignment(self.assignment.active, kept)
        bare = Problem(plain)
        # The plan has settled every alternative, some of them on a grade still to be confirmed.
        for s in bare.slots.values():
            if isinstance(s.node, AnyNode):
                bare.choices.update(self.assignment.active.intersection(s.children))
        check(bare, real, report(bare, real))

        for k, units in self.assignment.selected.items():
            for u in units:
                if (k, u) in unsure:
                    slot = problem.slots[k]
                    codes = " and ".join(problem.ledger.records[i].code for i in u.ids)
                    if isinstance(slot.node, ManualNode):
                        if not reserved.keys() & u.ids:
                            self.open.append(
                                f"This plan assumes that {codes} count{'s' * (len(u.ids) == 1)} "
                                f"for {slot.node.label}. "
                                "Ask your advisor."
                            )
                        continue
                    self.open.append(
                        f"Confirm that your grade in {codes} meets the {slot.minimum} minimum "
                        f"for {slot.node.label}."
                    )

    def _with_choices(self, ledger: Ledger) -> Ledger:
        records, singles = dict(ledger.records), dict(ledger.singles)
        for i, p in enumerate(self.placements):
            if p.requirement:
                rid, hours = self.ids[i], p.hours if p.hours is not None else PLACEHOLDER_HOURS
                records[rid] = CourseRecord(
                    id=rid, code="Your choice", hours=hours, term=p.term, status="in_progress"
                )
                singles[rid] = placeholder_unit(rid, ticks(hours))
        return replace(ledger, records=records, singles=singles, bundled=bundle(singles))

    # One planned course

    def credit(self, i: int, code: str) -> None:
        ledger = self.problem.ledger
        names = self.index.aliases(code)
        if not self.index.equivalents(code):
            self.problems[i].append(f"{code} is not in this catalog.")
        elif self.ids[i] not in ledger.singles or (
            (old := ledger.retakes.get(self.ids[i])) and not may_retake(ledger.records[old])
        ):
            twice = any(j != i and r.code in names for j, r in self.planned.items())
            self.problems[i].append(
                f"{code} is planned more than once."
                if twice
                else f"{code} earns no new credit. You have it, are taking it, or have a course "
                "that cannot be combined with it."
            )

    def readiness(self, i: int, code: str, term: str) -> PrereqStatus:
        order: tuple[PrereqStatus, ...] = ("confirmed", "conditional", "unresolved", "unmet")
        records = [
            *self.base.records.values(),
            *(r for j, r in self.planned.items() if j != i),
        ]
        worst: PrereqStatus = "confirmed"
        for c in self.index.equivalents(code):
            for expr, coreq in ((c.prerequisites, False), (c.corequisites, True)):
                if expr is None:
                    continue
                status = evaluate(expr, records, term, index=self.index, corequisite=coreq)
                if status in ("confirmed", "conditional"):
                    worst = max(worst, status, key=order.index)
                    continue
                kind = "corequisite" if coreq else "prerequisite"
                parts = "; ".join(
                    dict.fromkeys(open_conditions(expr, records, term, self.index, coreq))
                )
                if status == "unmet" and not coreq and code in self.conflicts:
                    status = "unresolved"
                    self.open.append(
                        f"{code}: the bulletin asks for {parts}, but the official major map "
                        "schedules it without that. Ask your advisor."
                    )
                elif status == "unmet":
                    self.problems[i].append(f"Missing {kind}: {parts}.")
                else:
                    self.open.append(f"{code}: confirm the {kind} ({parts}).")
                worst = max(worst, status, key=order.index)
        return worst

    def _relied_on(self, i: int) -> bool:
        """Whether another planned course could not be taken without this one."""
        rest = [r for j, r in self.planned.items() if j != i]
        records = [*self.base.records.values(), *rest]
        for other in rest:
            for c in self.index.equivalents(other.code):
                before = None if other.code in self.conflicts else c.prerequisites
                for expr, coreq in ((before, False), (c.corequisites, True)):
                    if expr is None:
                        continue
                    with_it, without = (
                        evaluate(expr, found, other.term or "", index=self.index, corequisite=coreq)
                        for found in ([*records, self.planned[i]], records)
                    )
                    if with_it != without:
                        return True
        return False

    def _needed_by_others(self, i: int) -> Iterator[PrereqCourse | PrereqRange]:
        """The conditions of other planned courses that this one can meet."""
        r = self.planned[i]
        names = self.index.aliases(r.code)
        for other in self.planned.values():
            for c in self.index.equivalents(other.code) if other is not r else ():
                before = None if other.code in self.conflicts else c.prerequisites
                for expr in (before, c.corequisites):
                    for leaf in iter_prereq_nodes(expr):
                        if isinstance(leaf, PrereqCourse | PrereqRange) and _names(leaf, names):
                            yield leaf

    def grade_needed(self, i: int, used: Sequence[Slot]) -> MinGrade | None:
        grades = [s.minimum for s in used if s.minimum]
        grades.extend(leaf.min_grade for leaf in self._needed_by_others(i) if leaf.min_grade)
        return max(grades, key=lambda g: GRADE_POINTS[g], default=None)

    def alternatives(self, i: int, used: Sequence[Slot]) -> tuple[str, ...]:
        """Other named courses for the same place, when the published rule gives a choice."""
        taken = {c for u in self.problem.ledger.singles.values() for c in u.codes}
        found: set[str] = set()
        if not used:
            # Planned for a later course that accepts any course in a range.
            names = self.index.aliases(self.planned[i].code)
            for other in self.planned.values():
                rules = [
                    rule
                    for c in self.index.equivalents(other.code)
                    for rule in (c.prerequisites, c.corequisites)
                ]
                for rule in rules:
                    for leaf in iter_prereq_nodes(rule):
                        if isinstance(leaf, PrereqRange) and _names(leaf, names):
                            found.update(filter(leaf.range.matches, self.index.courses))
        for s in used:
            if isinstance(s.node, CourseNode):
                for k in reversed(s.ancestors):
                    if isinstance(self.problem.slots[k].node, AnyNode):
                        found.update(
                            t.node.course
                            for t in self.problem.slots.values()
                            if k in t.ancestors and isinstance(t.node, CourseNode)
                        )
                        break
            elif isinstance(s.node, CreditsNode | CountNode):
                found.update(s.node.filter.courses)
        return tuple(sorted(found - taken))[:40]

    def item(self, i: int, p: Placement) -> PlannedItem:
        slots = self.problem.slots
        used = [
            slots[k]
            for k, units in self.assignment.selected.items()
            if any(self.ids[i] in u.ids for u in units)
        ]
        satisfies = tuple(s.key for s in used)
        if p.requirement:
            slot = slots[p.requirement]
            node = slot.node
            hours = p.hours if p.hours is not None else PLACEHOLDER_HOURS
            if not used:
                self.problems[i].append("This requirement does not need another course.")
            if isinstance(node, CourseNode) and self.index.equivalents(node.course):
                self.problems[i].append(f"This is not a choice. Plan {node.course} itself.")
            if hours < least_hours(node):
                self.problems[i].append(f"This choice needs at least {least_hours(node)} hours.")
            wanted = describe(node.filter) if isinstance(node, CountNode | CreditsNode) else ""
            label = node.label if not wanted or wanted in node.label else f"{node.label}: {wanted}"
            self.open.append(f"Choose {hours:g} hour{'s' if hours != 1 else ''} for {label}.")
            outcomes = node.filter.outcomes if isinstance(node, CountNode | CreditsNode) else ()
            return PlannedItem(
                label=node.label,
                requirement=p.requirement,
                outcome=outcomes[0] if len(outcomes) == 1 else None,
                hours=hours,
                satisfies=satisfies,
                options=suggestions(self.problem.ledger, slot),
                min_grade=slot.minimum,
                locked=i in self.locked,
                problems=tuple(self.problems[i]),
            )
        code = p.course or ""
        self.credit(i, code)
        status = self.readiness(i, code, p.term)
        seasons = offered(self.index, code, self.map_items)
        fits = season_of(p.term) in seasons
        if seasons and not fits:
            self.problems[i].append(
                f"{code} is published as offered in {' and '.join(sorted(seasons))} only."
            )
        return PlannedItem(
            label=code,
            course=code,
            hours=self.course_hours(code),
            satisfies=satisfies,
            options=self.alternatives(i, used),
            min_grade=self.grade_needed(i, used),
            offering="unknown" if not seasons else "matches" if fits else "conflict",
            prerequisites=status,
            locked=i in self.locked,
            problems=tuple(self.problems[i]),
        )

    # The whole degree

    def advised_hours(self, program: str, component: str) -> int:
        """Published hours of a section that its courses leave to rules only an advisor or the
        student can settle. Those rules are listed by themselves."""
        slots, used = self.problem.slots, self.assignment
        section = [k for k, s in slots.items() if s.program == program and s.component == component]
        waiting: dict[str, int] = {}
        for k in sorted(section, key=lambda k: -len(slots[k].ancestors)):
            s = slots[k]
            if s.optional or not s.block_minimum or k not in used.active:
                continue
            if used.active.isdisjoint(unsettled(self.problem, k)):
                continue
            inside = [j for j, t in slots.items() if k in t.ancestors and not t.reuse]
            taken = {i for j in inside for u in used.selected[j] for i in u.ids}
            waiting[k] = max(
                0,
                s.block_minimum
                - sum(self.problem.ledger.singles[i].hours for i in taken)
                - sum(waiting.get(j, 0) for j in inside),
            )
        return sum(waiting.values())

    def empty_places(self) -> None:
        """Slots of the official map that the plan leaves open."""
        titles = {p.id: p.title for p in self.base.programs}
        for k in sorted(self.assignment.active):
            s = self.problem.slots[k]
            if not s.places or s.optional:
                continue
            chosen = self.assignment.selected.get(k, ())
            left = s.places - len(chosen)
            short = s.demand - sum(unit.hours for unit in chosen)
            if left > 0:
                more = "1 more course" if left == 1 else f"{left} more courses"
            elif short > 0:
                hours = f"{short / SCALE:g} more hour{'s' if short != SCALE else ''}"
                more = f"{hours} in its {s.places} courses" if s.places > 1 else hours
            else:
                continue
            self.unmet.append(f"{titles[s.program]}, {s.node.label}: {more} needed.")
            self.hours_only = False

    def gaps(self, result: AuditResult) -> None:
        self.empty_places()
        for p in result.programs:

            def visit(n: AuditNode, p_id: str, title: str) -> bool:
                """Report what is open under a node. True when there was something."""
                if n.optional or n.status in _SATISFIED:
                    return False
                if n.children:
                    active = [c for c in n.children if f"{p_id}/{c.id}" in self.assignment.active]
                    if any([visit(c, p_id, title) for c in active]):
                        return True
                line = f"{title}, {n.label}: {n.remaining or 'Not met.'}"
                undecided = n.type in ("manual", "attest") or not self.assignment.active.isdisjoint(
                    unsettled(self.problem, f"{p_id}/{n.id}")
                )
                (self.open if undecided else self.unmet).append(line)
                self.hours_only = self.hours_only and (undecided or bool(n.children))
                return True

            for root in p.requirements:
                visit(root, p.program_id, p.title)
            for h in p.hours:
                short = round(h.required - h.earned - h.in_progress, 3)
                if h.met is None:
                    self.open.append(f"{p.title}: ask your advisor to confirm {h.label.lower()}.")
                elif short > 0 and ticks(short) <= self.advised_hours(
                    p.program_id, SECTIONS.get(h.label, "")
                ):
                    self.open.append(
                        f"{p.title}: ask your advisor which courses cover the last {short:g} "
                        f"hours of {h.label.lower()}. This plan has no courses for them yet."
                    )
                elif short > 0:
                    self.unmet.append(
                        f"{p.title}: {short:g} more hours needed for {h.label.lower()}."
                    )
            for g in p.gpa:
                if g.met is False:
                    self.open.append(
                        f"{p.title}: raise your {g.label} to {g.minimum:g}. "
                        "A plan cannot predict grades."
                    )
                elif g.met is None and g.actual is not None:
                    self.open.append(f"{p.title}: ask your advisor to confirm your {g.label}.")

    def terms(self) -> tuple[PlannedTerm, ...]:
        by_term: dict[str, list[PlannedItem]] = defaultdict(list)
        for i, p in enumerate(self.placements):
            by_term[p.term].append(self.item(i, p))
        if not by_term:
            return ()
        last = max(by_term, key=term_key)
        shown = {t for t in term_range(self.prefs) if term_key(t) <= term_key(last)}
        out = []
        for term in in_order(shown | set(by_term)):
            items = sorted(by_term.get(term, ()), key=lambda x: (x.course is None, x.label))
            hours = sum(ticks(x.hours) for x in items)
            load = hours + sum(
                ticks(r.hours)
                for r in self.base.records.values()
                if r.status == "in_progress" and r.term == term
            )
            limit = limit_for(term, self.prefs)
            problems = []
            if items and load > limit * SCALE:
                problems.append(f"{load / SCALE:g} hours is over your limit of {limit}.")
            if term_key(term) < term_key(self.prefs.start_term):
                problems.append("This term is before the start of the plan.")
            out.append(
                PlannedTerm(
                    term=term, hours=hours / SCALE, items=tuple(items), problems=tuple(problems)
                )
            )
        return tuple(out)

    def build(self) -> Review:
        terms = self.terms()
        self.gaps(self.result)
        courses = [x for t in terms for x in t.items if x.course]
        if any(x.offering == "unknown" for x in courses):
            self.warnings.append(
                "The bulletin does not say when most courses are offered. Check the schedule of "
                "classes before you rely on a term."
            )
        if any(t.hours > 18 for t in terms):
            self.warnings.append(
                "A term over 18 hours may need permission. Ask your advisor about the limit in "
                "your college."
            )
        repeated = Counter(self.open)
        open_items = tuple(f"{t} ({n} times)" if n > 1 else t for t, n in repeated.items())
        broken = any(t.problems or any(x.problems for x in t.items) for t in terms)
        result = PlanResult(
            outcome="needs_changes"
            if broken or self.unmet
            else "conditional"
            if open_items or any(x.prerequisites == "unresolved" for x in courses)
            else "complete",
            terms=terms,
            open_items=open_items,
            unmet=tuple(dict.fromkeys(self.unmet)),
            warnings=tuple(self.warnings),
            data_updated_at=self.base.catalog.updated_at,
            disclaimer=DISCLAIMER,
        )
        return Review(result, self.problem, bool(self.unmet) and self.hours_only and not broken)


def review(
    request: AuditRequest,
    catalog: Catalog,
    prefs: PlanPreferences,
    placements: Sequence[Placement],
    locked: frozenset[int] = frozenset(),
) -> Review:
    return _Review(request, catalog, prefs, placements, locked).build()
