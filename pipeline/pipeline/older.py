"""Programs of an earlier catalog year, read from that year's major maps alone.

The bulletin publishes its current edition only, so an older program has one official source.
A map prints one way through the degree. It names slots, not the whole rule behind each, so
every program here carries an item that an advisor has to confirm.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import get_args

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import MapItem, Program
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    Component,
    CoreOutcome,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
    Places,
    RequirementNode,
    SubjectRange,
)

from pipeline.discover import MapLink, slug
from pipeline.maps import NamedMap

_ORDER: tuple[Component, ...] = ("carolina_core", "college", "program", "major")
_TITLES: dict[Component, str] = {
    "carolina_core": "Carolina Core",
    "college": "College Requirements",
    "program": "Program Requirements",
    "major": "Major Requirements",
}
_ELECTIVE = re.compile(r"(?:approved |free |general |unrestricted )?electives?", re.I)
# "Carolina Core AIU Requirement", but not "Foreign Language or other Carolina Core Requirement".
_AREA = re.compile(r"(?:carolina core|cc)[ -]+[A-Z]{3}(?: (?:requirement|course))?\d*", re.I)


def map_component(codes: tuple[str, ...]) -> Component:
    if any(code == "CC" or code.startswith("CC-") for code in codes):
        return "carolina_core"
    if "MR" in codes:
        return "major"
    if "CR" in codes:
        return "college"
    return "program"


@dataclass(frozen=True)
class _Slot:
    """What a slot of a map asks for. Equal slots of two maps are one requirement."""

    component: Component
    label: str
    courses: tuple[str, ...] = ()
    outcome: CoreOutcome | None = None
    elective: bool = False
    grade: MinGrade | None = None


_Slots = dict[_Slot, list[HourRange]]


# The marks of the notes under the map: "Requirement 3", "Req.4 or Elective", "Ensemble3 & 9".
_NOTES = re.compile(
    r"(?:(?<=[a-z.])|(?<=requirement) |(?<=req\.) |(?<=course) |(?<=elective) )"
    r"\d{1,2}(?:\s*[&,]\s*\d{1,2})*(?=$|[\s/])",
    re.I,
)


def _label(printed: str) -> str:
    text = re.sub(r"\s*\([^)]*\)?|\s*\ufffd.*", "", printed).strip(" :-")
    text = re.sub(r"\breq\.", "Requirement", _NOTES.sub("", text), flags=re.I)
    return text.strip(" :-") or printed


def _fillers(slot: _Slot) -> CourseFilter:
    """The courses that could fill a slot, as far as its name tells."""
    if slot.courses:
        return CourseFilter(courses=slot.courses)
    if found := re.fullmatch(
        r"([A-Z]{4})(?: [Mm]ajor)?(?: (?:[Cc]ourse|[Ee]lective))+", slot.label
    ):
        return CourseFilter(ranges=(SubjectRange(subject=found[1]),))
    if slot.component == "carolina_core" and not re.search(r"elective", slot.label, re.I):
        areas = get_args(CoreOutcome)
        named = tuple(area for area in areas if re.search(rf"\b{area}\b", slot.label))
        return CourseFilter(outcomes=named or areas)
    return CourseFilter(ranges=(SubjectRange(),))


def _slot(item: MapItem, component: Component, suggested: bool) -> _Slot:
    label = _label(item.label)
    if item.courses and not suggested:
        courses = tuple(sorted(set(item.courses)))
        return _Slot(component, " or ".join(courses), courses, grade=item.min_grade)
    if item.courses:
        # The course is one idea for the slot, so only the kind of slot is certain.
        label = "Carolina Core course" if component == "carolina_core" else "Course of your choice"
    if _AREA.fullmatch(label):
        areas = [a for a in get_args(CoreOutcome) if re.search(rf"\b{a}\b", label)]
        if outcome := item.outcome or next(iter(areas), None):
            return _Slot("carolina_core", f"Core {outcome}", outcome=outcome)
    if component == "program" and _ELECTIVE.fullmatch(label):
        return _Slot(component, "Electives", elective=True)
    return _Slot(component, label[:80], grade=item.min_grade)


def _slots(entry: NamedMap) -> _Slots:
    rows = {(row.term, row.item): row for row in entry.evidence.rows}
    found: _Slots = defaultdict(list)
    for term in entry.evidence.terms:
        for index, item in enumerate(term.items, 1):
            row = rows.get((term.index, index))
            component = map_component(row.requirement_codes if row else ())
            found[_slot(item, component, bool(row and row.suggested))].append(item.hours)
    return found


def _sum(hours: Sequence[HourRange]) -> HourRange:
    return HourRange(min=sum(h.min for h in hours), max=sum(h.max for h in hours))


def _split(maps: Sequence[_Slots]) -> tuple[_Slots, list[_Slots]]:
    """The slots that every map has, and what each map adds to them."""
    shared: _Slots = defaultdict(list)
    rest: list[_Slots] = [defaultdict(list, {k: list(v) for k, v in m.items()}) for m in maps]
    for slot in maps[0]:
        for hours in maps[0][slot]:
            if all(hours in left.get(slot, ()) for left in rest):
                shared[slot].append(hours)
                for left in rest:
                    left[slot].remove(hours)
    return shared, [{slot: hours for slot, hours in left.items() if hours} for left in rest]


class _Builder:
    def __init__(self) -> None:
        self.seen: dict[str, int] = defaultdict(int)

    def node_id(self, label: str) -> str:
        base = slug(label)[:60].strip("-") or "rule"
        self.seen[base] += 1
        return base if self.seen[base] == 1 else f"{base}.{self.seen[base]}"

    def nodes(self, slot: _Slot, printed: list[HourRange]) -> list[RequirementNode]:
        if slot.courses:
            # Credit for one course usually counts once, so more slots than courses is a rule
            # about repeating it, which the map does not explain.
            once, again = printed[: len(slot.courses)], printed[len(slot.courses) :]
            nodes = [self._course(slot, hours) for hours in once]
            if again:
                nodes.append(
                    ManualNode(
                        id=self.node_id(f"{slot.label} again"),
                        label=f"{slot.label[:80]}, {len(again)} more",
                        hours=_sum(again),
                        min_grade=slot.grade,
                        places=Places(n=len(again), filter=_fillers(slot)),
                        reason="The major map lists this course more than once. Ask your advisor "
                        "how repeated semesters count.",
                    )
                )
            return nodes
        hours = _sum(printed)
        if slot.elective:
            return [
                CreditsNode(
                    id=self.node_id("free-electives"),
                    label="Free electives",
                    component="elective",
                    required_hours=hours.min,
                    hours=hours,
                    fill_to_total=True,
                    filter=CourseFilter(ranges=(SubjectRange(),)),
                    note="Your college decides which electives it accepts.",
                )
            ]
        if slot.outcome:
            return [self._core(slot.outcome, hours, len(printed))]
        many = f" ({len(printed)} courses)" if len(printed) > 1 else ""
        return [
            ManualNode(
                id=self.node_id(slot.label),
                label=slot.label + many,
                hours=hours,
                min_grade=slot.grade,
                places=Places(n=len(printed), filter=_fillers(slot)) if hours.min else None,
                reason="The major map names this slot but not the courses that fill it.",
            )
        ]

    def _course(self, slot: _Slot, hours: HourRange) -> RequirementNode:
        choices = tuple(
            CourseNode(id=self.node_id(code), course=code, label=code, min_grade=slot.grade)
            for code in slot.courses
        )
        if len(choices) == 1:
            return choices[0].model_copy(update={"hours": hours})
        return AnyNode(
            id=self.node_id("choose-a-course"),
            label="Choose a course",
            hours=hours,
            children=choices,
        )

    def _core(self, outcome: CoreOutcome, hours: HourRange, slots: int) -> RequirementNode:
        accepted = CourseFilter(outcomes=(outcome,))
        if outcome == "SCI" and hours.min == hours.max == 4 * slots:
            size = HourRange(min=4, max=4)
            return CountNode(
                id=self.node_id("laboratory-science"),
                label="Laboratory science",
                n=slots,
                hours=hours,
                filter=accepted.model_copy(
                    update={"bundle_companions": True, "course_hours": size}
                ),
            )
        return CreditsNode(
            id=self.node_id(f"core-{outcome}"),
            label=f"Core {outcome}",
            required_hours=hours.min,
            hours=hours,
            filter=accepted,
        )

    def blocks(self, slots: _Slots, sources: tuple[str, ...]) -> list[AllNode]:
        found: list[AllNode] = []
        for component in _ORDER:
            nodes = [
                node
                for slot, hours in slots.items()
                if slot.component == component
                for node in self.nodes(slot, hours)
            ]
            if nodes:
                found.append(
                    AllNode(
                        id=self.node_id(component),
                        label=_TITLES[component],
                        component=component,
                        source_ids=sources,
                        children=tuple(nodes),
                    )
                )
        return found


def older_program(identifier: str, link: MapLink, maps: tuple[NamedMap, ...]) -> Program:
    """A major as its maps print it. Several maps mean one path for each concentration."""
    if not maps:
        raise ValueError("No major map of this year can be read.")
    totals = [entry.evidence.summary.total for entry in maps]
    known = [total for total in totals if total is not None]
    if len(known) != len(totals):
        raise ValueError(f"Missing official degree total for {link.year}/{identifier}")
    build = _Builder()
    shared, rest = _split([_slots(entry) for entry in maps])
    sources = {entry.evidence.source.id: entry.evidence.source for entry in maps}
    roots: list[RequirementNode] = [*build.blocks(shared, tuple(sources))]
    if any(rest):
        paths = tuple(
            AllNode(
                id=build.node_id(entry.title or "general-major"),
                label=entry.title or "General major",
                children=tuple(build.blocks(left, (entry.evidence.source.id,))),
            )
            for entry, left in zip(maps, rest, strict=True)
            if left
        )
        # A map with nothing of its own is the general major, and the others only add to it.
        roots.append(
            AnyNode(
                id=build.node_id("choose-a-concentration"),
                label="Choose a concentration",
                component="major",
                optional=not all(rest),
                children=paths,
            )
        )
    roots.append(
        ManualNode(
            id=build.node_id("full-rules"),
            label=f"Full rules for {link.year}",
            component="program",
            source_ids=tuple(sources),
            reason=f"The {link.year} bulletin is not available to this app. This list follows one "
            "source, the major map of that year, so ask your advisor for the full rules.",
        )
    )
    return Program(
        id=identifier,
        year=link.year,
        kind="major",
        title=f"{link.title.partition(':')[0].partition('[')[0].strip()}, {link.degree}"
        if link.degree
        else link.title,
        degree=link.degree,
        college=link.college or "University of South Carolina",
        total_hours=HourRange(min=min(t.min for t in known), max=max(t.max for t in known)),
        requirements=tuple(roots),
        sources=tuple(sources.values()),
        trust="ingested",
        trust_note=f"Read from one official source, the {link.year} major map. Course details, "
        "prerequisites and Carolina Core lists come from the current bulletin.",
    )
