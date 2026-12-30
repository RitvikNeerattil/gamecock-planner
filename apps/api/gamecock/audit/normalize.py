"""Build the credit ledger independently of GPA attempts and requirement assignments."""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from itertools import combinations
from math import isclose

from gamecock.catalog.repository import Catalog as Snapshot
from gamecock.courses import CourseIndex, term_key
from gamecock.domain.base import number_of
from gamecock.domain.catalog import CarolinaCore, Course, Program, Regulations
from gamecock.domain.grades import GRADE_POINTS, earns_credit, normalize_grade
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

    def idle(self, used: set[str]) -> dict[str, str]:
        """The attempts that earn nothing because the other one counts, with the reason."""
        return {
            old if new in used else new: "Being retaken. The attempt in progress is counted instead"
            if new in used
            else "Repeated course already credited"
            for new, old in self.retakes.items()
        }


def _priority(r: CourseRecord) -> tuple[int, float, int, int, str]:
    """Best finished attempt first, then attempts in progress."""
    year, season = term_key(r.term) if r.term else (0, 0)
    grade = normalize_grade(r.grade or "").removeprefix("T")
    rank = 1 if r.status == "in_progress" else 0
    return rank, -GRADE_POINTS.get(grade, 0), -year, -season, r.id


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

    retakes: dict[str, str] = {}
    finished: dict[str, str] = {}
    for r in sorted(records.values(), key=_priority):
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
        elif (number_of(r.code) or 999) <= catalog.regulations.max_remedial_number:
            reason = "Below the degree credit level"
        elif not courses:
            reason = "Unknown catalog course. Check the course mapping"
        elif r.status == "completed" and not earns_credit(r.grade or "", r.origin, r.term):
            reason = "Grade earns no degree credit or needs confirmation"
        elif names & blocked or exclusive.intersection(used):
            reason = "Mutually exclusive course already credited"
        elif key in used and not again and not any(c.repeatable for c in courses):
            reason = "Repeated course already credited"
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
        request,
        catalog,
        programs,
        index,
        records,
        singles,
        _bundle(singles),
        tuple(warnings),
        dict(sorted(retakes.items())),
    )
