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
from math import fsum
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
from pipeline.phrases import Reference

_ONE_COURSE = 4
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


_OPEN = re.compile(
    r"cognate|minor\b|second major|directed coursework|of your choice|advising option"
    r"|(?:^|approved |liberal arts |program )electives?\b|\bor electives?\b",
    re.I,
)
_LISTED = {
    "courses-acceptable-social-science": r"social science|behavioral science",
    "courses-acceptable-fine-arts-humanities": r"humanities|fine arts",
}


def _fillers(slot: _Slot, reference: Reference) -> CourseFilter | None:
    """The courses that could fill a slot, as far as its name tells."""
    if slot.courses:
        return CourseFilter(courses=slot.courses)
    label = slot.label
    if _OPEN.search(label):
        return CourseFilter(ranges=(SubjectRange(),))
    areas = get_args(CoreOutcome)
    if re.search(r"carolina core|\bcc\b", label, re.I):
        named = tuple(area for area in areas if re.search(rf"\b{area}\b", label))
        return CourseFilter(outcomes=named or areas)
    known = frozenset(reference.subjects.values())
    subjects = [code for code in re.findall(r"\b[A-Z]{4}\b", label) if code in known]
    lists = [
        found
        for path, found in reference.lists.items()
        if any(name in path and re.search(words, label, re.I) for name, words in _LISTED.items())
    ]
    rest = label.casefold()
    for name, code in () if lists else reference.subjects.items():  # Longest names first.
        if re.search(rf"\b{re.escape(name)}\b", rest):
            subjects.append(code)
            rest = rest.replace(name, " ")
    if len(lists) == 1 and not subjects:
        return lists[0]
    if subjects:
        named_subjects = tuple(SubjectRange(subject=s) for s in dict.fromkeys(subjects))
        return CourseFilter(ranges=named_subjects)
    if re.search(r"\blanguage", label, re.I):
        return CourseFilter(outcomes=("GFL",))
    return CourseFilter(outcomes=areas) if slot.component == "carolina_core" else None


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
    def __init__(self, reference: Reference, *, fill: bool = True) -> None:
        self.reference = reference
        self.fill = fill
        self.required: set[str] = set()
        self.seen: dict[str, int] = defaultdict(int)

    def node_id(self, label: str) -> str:
        base = slug(label)[:60].strip("-") or "rule"
        self.seen[base] += 1
        return base if self.seen[base] == 1 else f"{base}.{self.seen[base]}"

    def nodes(self, slot: _Slot, printed: list[HourRange]) -> list[RequirementNode]:
        # "0-3" hours is a course only some students need. "0" is a course without credit.
        extra = [] if slot.elective else [h for h in printed if h.max and not h.min]
        if extra:
            sure = [h for h in printed if h.min or not h.max]
            return [*(self.nodes(slot, sure) if sure else ()), self._if_needed(slot, extra)]
        if slot.courses:
            # Credit for one course usually counts once, so more slots than courses is a rule
            # about repeating it, which the map does not explain. A map may print the same
            # course under two components.
            options = self._options(slot, printed[0])
            new = 0 if all(option[0] in self.required for option in options) else len(options)
            once, again = printed[:new], printed[new:]
            if len(options) == 1:
                self.required.update(options[0])
            nodes = [self._course(slot, hours) for hours in once]
            if again:
                nodes.append(
                    ManualNode(
                        id=self.node_id(f"{slot.label} again"),
                        label=f"{slot.label[:80]}, {len(again)} more",
                        hours=_sum(again),
                        min_grade=slot.grade,
                        places=Places(n=len(again), filter=_fillers(slot, self.reference)),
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
                    fill_to_total=self.fill,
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
                places=Places(n=len(printed), filter=_fillers(slot, self.reference))
                if hours.min
                else None,
                reason="The major map names this slot but not the courses that fill it.",
            )
        ]

    def _if_needed(self, slot: _Slot, printed: list[HourRange]) -> ManualNode:
        return ManualNode(
            id=self.node_id(f"{slot.label} if needed"),
            label=f"{slot.label[:80]}, if needed",
            hours=_sum(printed),
            min_grade=slot.grade,
            reason="The major map lists this for students who still need it. Ask your advisor.",
        )

    def not_listed(self, hours: float, sources: tuple[str, ...]) -> tuple[ManualNode, ...]:
        if not hours:
            return ()
        return (
            ManualNode(
                id=self.node_id("hours-not-listed"),
                label="Hours not listed",
                hours=HourRange(min=hours, max=hours),
                component="program",
                source_ids=sources,
                reason="The degree needs more hours than the terms of the major map list. "
                "Ask your advisor what they are.",
            ),
        )

    def _options(self, slot: _Slot, hours: HourRange) -> list[tuple[str, ...]]:
        """The courses of a slot, each with its lab when the hours are for both. "CHEM 111,
        4 hours" and "CHEM 111 & CHEM 111L" are one choice, and a lab is never one alone."""
        labs, known = self.reference.labs, self.reference.hours
        attached = {labs[code] for code in slot.courses if code in labs}
        options: list[tuple[str, ...]] = []
        for code in slot.courses:
            if code in attached:
                continue
            lab = labs.get(code)
            both = lab and code in known and lab in known and known[code].min + known[lab].min
            options.append((code, lab) if lab and both and hours.min >= both else (code,))
        return options

    def _course(self, slot: _Slot, hours: HourRange) -> RequirementNode:
        def course(code: str) -> CourseNode:
            return CourseNode(id=self.node_id(code), course=code, label=code, min_grade=slot.grade)

        options = self._options(slot, hours)
        choices: list[CourseNode | AllNode] = [
            course(option[0])
            if len(option) == 1
            else AllNode(
                id=self.node_id(f"{option[0]} with lab"),
                label=" and ".join(option),
                children=tuple(course(code) for code in option),
            )
            for option in options
        ]
        if len(choices) == 1:
            return choices[0].model_copy(update={"hours": hours})
        # "EDEL 440, EDEL 450 or EDEL 460, 6 hours" is two of them when each has 3 hours.
        known = self.reference.hours
        most = max(sum(known.get(code, hours).max for code in option) for option in options)
        n = min(len(choices), max(1, int(hours.min // most))) if most else 1
        return AnyNode(
            id=self.node_id("choose-a-course"),
            label=f"Choose {n} courses" if n > 1 else "Choose a course",
            n=n,
            hours=hours,
            children=tuple(choices),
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


def _missing(entry: NamedMap) -> float:
    """Hours of the degree that the terms of a map leave out, such as a year of clinical training
    that it only describes. A course or less is a map that does not add up."""
    evidence = entry.evidence
    if evidence.summary.total is None:
        return 0
    items = [item for term in evidence.terms for item in term.items]
    listed = fsum(item.hours.max for item in items if item.hours)
    short = evidence.summary.total.min - listed
    return short if short > _ONE_COURSE else 0


def older_program(
    identifier: str,
    link: MapLink,
    maps: tuple[NamedMap, ...],
    reference: Reference | None = None,
) -> Program:
    """A major as its maps print it. Several maps mean one path for each concentration.
    The ``reference`` tells what the names of subjects and slots mean in the current bulletin."""
    if not maps:
        raise ValueError("No major map of this year can be read.")
    totals = [entry.evidence.summary.total for entry in maps]
    known = [total for total in totals if total is not None]
    if len(known) != len(totals):
        raise ValueError(f"Missing official degree total for {link.year}/{identifier}")
    missing = [_missing(entry) for entry in maps]
    build = _Builder(reference or Reference(), fill=not any(missing))
    shared, rest = _split([_slots(entry) for entry in maps])
    sources = {entry.evidence.source.id: entry.evidence.source for entry in maps}
    roots: list[RequirementNode] = [*build.blocks(shared, tuple(sources))]
    if any(rest):
        paths, everywhere = [], frozenset(build.required)
        for entry, left, short in zip(maps, rest, missing, strict=True):
            if not left:
                continue
            build.required = set(everywhere)
            cited = (entry.evidence.source.id,)
            paths.append(
                AllNode(
                    id=build.node_id(entry.title or "general-major"),
                    label=entry.title or "General major",
                    children=(*build.blocks(left, cited), *build.not_listed(short, cited)),
                )
            )
        # A map with nothing of its own is the general major, and the others only add to it.
        roots.append(
            AnyNode(
                id=build.node_id("choose-a-concentration"),
                label="Choose a concentration",
                component="major",
                optional=not all(rest),
                children=tuple(paths),
            )
        )
    else:
        roots.extend(build.not_listed(missing[0], tuple(sources)))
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
