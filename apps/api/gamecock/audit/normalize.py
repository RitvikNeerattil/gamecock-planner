"""Build the credit ledger independently of GPA attempts and requirement assignments."""

from collections.abc import Collection, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from math import isclose

from gamecock.catalog.repository import Catalog as Snapshot
from gamecock.courses import CourseIndex, term_key
from gamecock.domain.base import HourRange, number_of
from gamecock.domain.catalog import CarolinaCore, Course, Program, Regulations
from gamecock.domain.grades import GRADE_POINTS, earns_credit, normalize_grade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    CountNode,
    CourseNode,
    CreditsNode,
    RequirementNode,
    iter_nodes,
)
from gamecock.domain.student import AuditRequest, CourseRecord

SCALE = 1000
UNAVAILABLE = "Choose distinct programs available in this catalog year."


class AuditInputError(ValueError):
    """Safe to display. Do not interpolate student input."""


def ticks(hours: float) -> int:
    value = round(hours * SCALE)
    if not isclose(value / SCALE, hours, abs_tol=1e-9):
        raise AuditInputError("Use no more than three decimal places for credit hours.")
    return value


@dataclass(frozen=True)
class Catalog:
    courses: tuple[Course, ...]
    programs: tuple[Program, ...]
    core: CarolinaCore
    regulations: Regulations
    updated_at: datetime

    @classmethod
    def from_snapshot(cls, snapshot: Snapshot) -> Catalog:
        if snapshot.regulations is None:
            raise ValueError("The catalog has no published regulations.")
        return cls(
            snapshot.courses,
            snapshot.programs,
            snapshot.carolina_core,
            snapshot.regulations,
            snapshot.manifest.updated_at,
        )


@dataclass(frozen=True)
class Unit:
    ids: tuple[str, ...]
    codes: frozenset[str]
    hours: int
    outcomes: frozenset[str]
    overlays: frozenset[tuple[str, str]]
    companions: frozenset[str]


@dataclass(frozen=True)
class Ledger:
    request: AuditRequest
    catalog: Catalog
    programs: tuple[Program, ...]
    index: CourseIndex
    records: dict[str, CourseRecord]
    singles: dict[str, Unit]
    bundled: tuple[Unit, ...]
    warnings: tuple[str, ...]
    # Attempts in progress at a course already passed, with that finished attempt. Credit is
    # given once, so an assignment may use one of the two.
    retakes: dict[str, str] = field(default_factory=dict)

    def fits_level(self, unit: Unit, node: RequirementNode) -> bool:
        """A course below the degree credit level counts only for a rule that names it. Its
        companion being named, such as the lecture of a lab, is not enough."""
        lowest = self.catalog.regulations.max_remedial_number
        codes = [self.records[i].code for i in unit.ids]
        return all(
            (number_of(code) or 999) > lowest
            or not self.index.aliases(code).isdisjoint(names(node))
            for code in codes
        )

    def idle(self, used: set[str]) -> dict[str, str]:
        """The attempts that earn nothing because the other one counts, with the reason."""
        return {
            old if new in used else new: "Being retaken. The attempt in progress is counted instead"
            if new in used
            else "Repeated course already counted"
            for new, old in self.retakes.items()
        }


def make_unit(index: CourseIndex, rid: str, code: str, hours: int, term: str | None) -> Unit:
    """Credit for one course. Without a term, every published Core outcome is in effect."""
    core = [
        credit
        for c in index.equivalents(code)
        for credit in c.core
        if not term or term_key(term) >= term_key(credit.effective_from)
    ]
    return Unit(
        (rid,),
        index.aliases(code),
        hours,
        frozenset(x.outcome for x in core),
        frozenset((x.outcome, y) for x in core for y in x.overlay_with),
        index.companions.get(code, frozenset()),
    )


def _priority(r: CourseRecord, planned: Collection[str]) -> tuple[int, float, int, int, str]:
    """Best finished attempt first, then attempts in progress, then a plan's own courses."""
    year, season = term_key(r.term) if r.term else (0, 0)
    grade = normalize_grade(r.grade or "").removeprefix("T")
    rank = 2 if r.id in planned else 1 if r.status == "in_progress" else 0
    return rank, -GRADE_POINTS.get(grade, 0), -year, -season, r.id


def bundle(singles: dict[str, Unit]) -> tuple[Unit, ...]:
    # Standalone courses remain options when they meet the filter by themselves.
    paired: list[Unit] = []
    for a, b in combinations(singles.values(), 2):
        if not (a.companions & b.codes or b.companions & a.codes):
            continue
        paired.append(
            Unit(
                a.ids + b.ids,
                a.codes | b.codes,
                a.hours + b.hours,
                a.outcomes | b.outcomes,
                a.overlays | b.overlays,
                frozenset(),
            )
        )
    paired.extend(singles.values())
    return tuple(paired)


def select_programs(request: AuditRequest, available: Iterable[Program]) -> tuple[Program, ...]:
    """The chosen programs, once the request is consistent. The graph uses this too."""
    ids = set(request.program_ids)
    programs = tuple(sorted((p for p in available if p.id in ids), key=lambda p: p.id))
    if (
        len(ids) != len(request.program_ids)
        or [p.id for p in programs] != sorted(ids)
        or any(p.year != request.year for p in programs)
    ):
        raise AuditInputError(UNAVAILABLE)
    if any(ids.intersection(p.excluded_with) for p in programs):
        raise AuditInputError("These programs cannot be combined. Choose another combination.")
    if len({r.id for r in request.records}) != len(request.records):
        raise AuditInputError("Each transcript record needs a unique ID.")
    picked = frozenset(request.choices)
    return tuple(_with_choices(p, _implied(p, picked)) for p in programs)


def _implied(program: Program, choices: frozenset[str]) -> frozenset[str]:
    """The choices of a program with the options around them. An instrument is picked together
    with the emphasis and the concentration that it belongs to."""
    found = set(choices)

    def read(node: RequirementNode) -> bool:
        key = f"{program.id}/{node.id}"
        inside = [read(c) for c in node.children] if isinstance(node, AllNode | AnyNode) else []
        if any(inside):
            found.add(key)
        return key in found

    for root in program.requirements:
        read(root)
    return frozenset(found)


def _with_choices(program: Program, choices: frozenset[str]) -> Program:
    return _with_picks(_with_own_map(program, choices), choices)


def _with_picks(program: Program, choices: frozenset[str]) -> Program:
    """A concentration that a major only offers has to be finished once the student picks it."""

    def read(node: RequirementNode) -> RequirementNode:
        if not isinstance(node, AllNode | AnyNode):
            return node
        children = tuple(map(read, node.children))
        wanted = isinstance(node, AnyNode) and any(
            f"{program.id}/{child.id}" in choices for child in children
        )
        update = {"children": children, "optional": node.optional and not wanted}
        return node.model_copy(update=update)

    return program.model_copy(update={"requirements": tuple(map(read, program.requirements))})


def _with_own_map(program: Program, choices: frozenset[str]) -> Program:
    """The program with the map and total of the concentration the student picked, if any."""
    own = [
        entry
        for entry in program.concentration_maps
        if all(f"{program.id}/{node}" in choices for node in entry.node_ids)
    ]
    if not own:
        total = _shared_total(program, choices)
        return program.model_copy(update={"total_hours": total}) if total else program
    closest = max(own, key=lambda entry: len(entry.node_ids))
    own_map = {
        "major_map": closest.terms,
        "total_hours": closest.total_hours or program.total_hours,
    }
    return program.model_copy(update=own_map)


def _shared_total(program: Program, choices: frozenset[str]) -> HourRange | None:
    """The hours of every map that the student's choices still allow. None when one of the
    options left has no map."""
    known = {
        entry.node_ids[0]: entry.total_hours or program.total_hours
        for entry in program.concentration_maps
        if len(entry.node_ids) == 1
    }

    def read(node: RequirementNode) -> list[HourRange]:
        if isinstance(node, AnyNode) and not node.optional:
            picked = [c for c in node.children if f"{program.id}/{c.id}" in choices]
            parts = [read(child) for child in picked or node.children]
            if all(parts):
                return [total for part in parts for total in part]
        elif isinstance(node, AllNode):
            for child in node.children:
                if found := read(child):
                    return found
        return [known[node.id]] if node.id in known else []

    totals = next(filter(None, map(read, program.requirements)), None)
    if not totals:
        return None
    return HourRange(min=min(t.min for t in totals), max=max(t.max for t in totals))


def names(node: RequirementNode) -> tuple[str, ...]:
    """The courses a rule names one by one."""
    if isinstance(node, CourseNode):
        return (node.course,)
    return node.filter.courses if isinstance(node, CountNode | CreditsNode) else ()


def named_low(programs: Iterable[Program], index: CourseIndex, highest: int) -> frozenset[str]:
    """Courses at the remedial level that a program names, such as MUSC 100L. The published
    program is more specific than the general rule, so they count, but only for that rule."""
    return frozenset(
        alias
        for p in programs
        for root in (*p.requirements, *((p.prerequisites,) if p.prerequisites else ()))
        for n in iter_nodes(root)
        for code in names(n)
        if (number_of(code) or 0) <= highest
        for alias in index.aliases(code)
    )


def normalize(request: AuditRequest, catalog: Catalog, *, planned: Collection[str] = ()) -> Ledger:
    """``planned`` names the records that are only a plan. They never displace a real one."""
    programs = select_programs(request, catalog.programs)
    if catalog.regulations.year != request.year or catalog.core.year != request.year:
        raise AuditInputError(UNAVAILABLE)
    records = {r.id: r for r in sorted(request.records, key=lambda r: r.id)}

    index = CourseIndex(catalog.courses)
    lowest = catalog.regulations.max_remedial_number
    low = named_low(programs, index, lowest)
    warnings: list[str] = []
    singles: dict[str, Unit] = {}
    used: dict[str, int] = {}
    blocked: set[str] = set()

    retakes: dict[str, str] = {}
    finished: dict[str, str] = {}
    for r in sorted(records.values(), key=lambda r: _priority(r, planned)):
        courses = index.equivalents(r.code)
        aliases = index.aliases(r.code)
        key = min(aliases)
        exclusive = index.exclusions(r.code)
        reason = ""
        again = (
            r.status == "in_progress"
            and key in finished
            and finished[key] not in retakes.values()
            and not any(c.repeatable for c in courses)
        )
        if r.superseded:
            reason = "Superseded attempt"
        elif r.status not in ("completed", "in_progress"):
            reason = r.status.replace("_", " ").capitalize()
        elif (number_of(r.code) or 999) <= lowest and r.code not in low:
            reason = "Below the degree credit level"
        elif not courses:
            reason = "Unknown catalog course. Check the course mapping"
        elif r.status == "completed" and not earns_credit(r.grade or "", r.origin, r.term):
            reason = "Grade earns no degree credit or needs confirmation"
        elif aliases & blocked or exclusive.intersection(used):
            reason = "Mutually exclusive course already credited"
        elif key in used and not again and not any(c.repeatable for c in courses):
            reason = "Repeated course already counted"
        if reason:
            warnings.append(f"Record {r.id}: {reason}. No degree credit applied.")
            continue

        hours = ticks(r.hours)
        caps = [ticks(c.max_degree_hours) for c in courses if c.max_degree_hours is not None]
        if caps:
            available = min(caps) - (0 if again else used.get(key, 0))
            if hours > available:
                warnings.append(
                    f"Record {r.id}: Degree credit capped at {min(caps) / SCALE:g} hours."
                )
                if available <= 0:
                    continue
                hours = available
        if again:
            retakes[r.id] = finished[key]
        else:
            used[key] = used.get(key, 0) + hours
            if r.status == "completed":
                finished.setdefault(key, r.id)
        blocked.update(exclusive)
        unit = make_unit(index, r.id, r.code, hours, r.term)
        if unit.outcomes and not r.term:
            warnings.append(
                f"Record {r.id}: Core credit accepted without a term. Verify eligibility."
            )
        singles[r.id] = unit
    singles = dict(sorted(singles.items()))
    return Ledger(
        request,
        catalog,
        programs,
        index,
        records,
        singles,
        bundle(singles),
        tuple(warnings),
        dict(sorted(retakes.items())),
    )
