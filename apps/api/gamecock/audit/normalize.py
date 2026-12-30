"""Build the credit ledger independently of GPA attempts and requirement assignments."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime
from itertools import combinations
from math import isclose

from gamecock.catalog.repository import Catalog as Snapshot
from gamecock.courses import CourseIndex, term_key
from gamecock.domain.base import number_of
from gamecock.domain.catalog import CarolinaCore, Course, Program, Regulations
from gamecock.domain.grades import (
    GRADE_POINTS,
    MinGrade,
    earns_credit,
    meets_minimum,
    normalize_grade,
)
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    CountNode,
    CourseNode,
    CreditsNode,
    RequirementNode,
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


def _priority(r: CourseRecord, retaking: set[str]) -> tuple[int, float, int, int, str]:
    """Best finished attempt first, unless the student is retaking it for a better grade."""
    year, season = term_key(r.term) if r.term else (0, 0)
    grade = normalize_grade(r.grade or "").removeprefix("T")
    rank = 1 if r.status == "in_progress" else 0
    if not rank and r.id in retaking:
        rank = 2
    return rank, -GRADE_POINTS.get(grade, 0), -year, -season, r.id


def _leaves(
    node: RequirementNode, minimum: MinGrade | None = None
) -> Iterator[tuple[RequirementNode, MinGrade | None]]:
    minimum = node.min_grade or minimum
    if isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from _leaves(child, minimum)
    else:
        yield node, minimum


def _retaking(
    records: list[CourseRecord], programs: tuple[Program, ...], index: CourseIndex
) -> set[str]:
    """Finished attempts that an attempt in progress stands in for.

    Only when some requirement could use the course and the best grade so far is too low for it.
    Otherwise the finished attempt already does everything the new one could.
    """
    leaves = [
        leaf
        for p in programs
        for root in (*((p.prerequisites,) if p.prerequisites else ()), *p.requirements)
        for leaf in _leaves(root)
    ]

    def falls_short(r: CourseRecord) -> bool:
        names = index.aliases(r.code)
        outcomes = frozenset(c.outcome for x in index.equivalents(r.code) for c in x.core)
        return any(
            meets_minimum(r.grade or "", minimum, r.origin, r.term) is False
            and (
                (isinstance(n, CourseNode) and n.course in names)
                or (
                    isinstance(n, CountNode | CreditsNode)
                    and n.filter.matches(names, hours=r.hours, outcomes=outcomes)
                )
            )
            for n, minimum in leaves
        )

    current = {a for r in records if r.status == "in_progress" for a in index.aliases(r.code)}
    attempts: dict[str, list[CourseRecord]] = {}
    for r in records:
        names = index.aliases(r.code)
        if (
            r.status == "completed"
            and not r.superseded
            and names & current
            and not any(c.repeatable for c in index.equivalents(r.code))
        ):
            attempts.setdefault(min(names), []).append(r)
    return {
        r.id
        for rows in attempts.values()
        if falls_short(min(rows, key=lambda r: _priority(r, set())))
        for r in rows
    }


def _bundle(singles: dict[str, Unit]) -> tuple[Unit, ...]:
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
    return programs


def normalize(request: AuditRequest, catalog: Catalog) -> Ledger:
    programs = select_programs(request, catalog.programs)
    if catalog.regulations.year != request.year or catalog.core.year != request.year:
        raise AuditInputError(UNAVAILABLE)
    records = {r.id: r for r in sorted(request.records, key=lambda r: r.id)}

    index = CourseIndex(catalog.courses)
    warnings: list[str] = []
    singles: dict[str, Unit] = {}
    used: dict[str, int] = {}
    blocked: set[str] = set()
    companions: dict[str, set[str]] = {}
    for course in index.courses.values():
        if course.companion:
            for a, b in ((course.code, course.companion), (course.companion, course.code)):
                for code in index.aliases(a):
                    companions.setdefault(code, set()).update(index.aliases(b))

    retaking = _retaking(list(records.values()), programs, index)
    for r in sorted(records.values(), key=lambda r: _priority(r, retaking)):
        courses = index.equivalents(r.code)
        names = index.aliases(r.code)
        key = min(names)
        exclusive = {
            alias
            for c in courses
            for name in c.mutually_exclusive_with
            for alias in index.aliases(name)
        }
        reason = ""
        if r.superseded:
            reason = "Superseded attempt"
        elif r.status not in ("completed", "in_progress"):
            reason = r.status.replace("_", " ").capitalize()
        elif (number_of(r.code) or 999) <= catalog.regulations.max_remedial_number:
            reason = "Below the degree credit level"
        elif not courses:
            reason = "Unknown catalog course. Check the course mapping"
        elif r.status == "completed" and not earns_credit(r.grade or "", r.origin, r.term):
            reason = "Grade earns no degree credit or needs confirmation"
        elif names & blocked or exclusive.intersection(used):
            reason = "Mutually exclusive course already credited"
        elif key in used and not any(c.repeatable for c in courses):
            reason = (
                "Being retaken. The attempt in progress is counted instead"
                if r.id in retaking
                else "Repeated course already credited"
            )
        if reason:
            warnings.append(f"Record {r.id}: {reason}. No degree credit applied.")
            continue

        hours = ticks(r.hours)
        caps = [ticks(c.max_degree_hours) for c in courses if c.max_degree_hours is not None]
        if caps:
            available = min(caps) - used.get(key, 0)
            if hours > available:
                warnings.append(
                    f"Record {r.id}: Degree credit capped at {min(caps) / SCALE:g} hours."
                )
                if available <= 0:
                    continue
                hours = available
        used[key] = used.get(key, 0) + hours
        blocked.update(exclusive)
        core = [
            credit
            for c in courses
            for credit in c.core
            if not r.term or term_key(r.term) >= term_key(credit.effective_from)
        ]
        if core and not r.term:
            warnings.append(
                f"Record {r.id}: Core credit accepted without a term. Verify eligibility."
            )
        singles[r.id] = Unit(
            (r.id,),
            names,
            hours,
            frozenset(x.outcome for x in core),
            frozenset((x.outcome, y) for x in core for y in x.overlay_with),
            frozenset(companions.get(r.code, ())),
        )
    singles = dict(sorted(singles.items()))
    return Ledger(
        request, catalog, programs, index, records, singles, _bundle(singles), tuple(warnings)
    )
