"""Programs of an earlier catalog year, read from that year's major maps alone.

The bulletin publishes its current edition only, so an older program has one official source.
A map prints one way through the degree. It names slots, not the whole rule behind each, so
every program here carries an item that an advisor has to confirm.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from math import fsum
from typing import get_args

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import MapItem, Program
from gamecock.domain.grades import GRADE_POINTS, MinGrade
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
from pipeline.maps import MapRow, NamedMap, Substitute
from pipeline.phrases import Reference

_ONE_COURSE = 4
_SAME_TERMS = (
    "The map of this concentration names no course of its own. Its notes say what differs. "
    "Ask your advisor."
)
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
    together: tuple[tuple[str, ...], ...] = ()
    """Courses that the map asks for at once."""
    ideas: tuple[str, ...] = ()
    """Courses that the map only suggests."""
    notes: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class _Option:
    """Courses that fill a slot together. ``lab`` is one that a student may need as well."""

    courses: tuple[str, ...]
    lab: str | None = None


@dataclass(frozen=True)
class _Extra:
    """A part of a map that is not in its terms."""

    label: str
    reason: str
    hours: HourRange | None = None
    component: Component = "program"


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
    r"|(?:^|approved |program )electives?\b|\bor electives?\b",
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


def _slot(item: MapItem, row: MapRow | None) -> _Slot:
    codes = row.requirement_codes if row else ()
    component, notes = map_component(codes), row.footnotes if row else ()
    label, ideas = _label(item.label), tuple[str, ...]()
    if item.courses:
        ideas = tuple(sorted(set(item.courses)))
        if not (row and row.suggested):
            together = row.together if row else ()
            name = " or ".join(ideas)
            return _Slot(component, name, ideas, grade=item.min_grade, together=together)
        # The course is one idea for the slot, so only the kind of slot is certain.
        # A language slot reads "Foreign Language or other Carolina Core Requirement".
        certain = item.outcome not in (None, "GFL") and all(c.startswith("CC") for c in codes)
        area = f" {item.outcome}" if certain else ""
        core = component == "carolina_core"
        label = f"Carolina Core{area} course" if core else "Course of your choice"
    elif _AREA.fullmatch(label):
        areas = [a for a in get_args(CoreOutcome) if re.search(rf"\b{a}\b", label)]
        if outcome := item.outcome or next(iter(areas), None):
            return _Slot("carolina_core", f"Core {outcome}", outcome=outcome)
    if component == "program" and _ELECTIVE.fullmatch(label):
        return _Slot(component, "Electives", elective=True)
    return _Slot(component, label[:80], grade=item.min_grade, ideas=ideas, notes=notes)


def _slots(entry: NamedMap) -> _Slots:
    rows = {(row.term, row.item): row for row in entry.evidence.rows}
    found: _Slots = defaultdict(list)
    for term in entry.evidence.terms:
        for index, item in enumerate(term.items, 1):
            row = rows.get((term.index, index))
            found[_slot(item, row)].append(item.hours)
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
        # The slot that each course fills so far, by its choices. A course fills one slot.
        self.filled: dict[str, tuple[str, ...]] = {}
        self.substitutes: tuple[Substitute, ...] = ()
        self.seen: dict[str, int] = defaultdict(int)
        self.fresh: dict[_Slot, int] = {}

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
            once, again = printed[: self.fresh[slot]], printed[self.fresh[slot] :]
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
                reason=_reason(slot),
            )
        ]

    def _fills(self, choices: tuple[str, ...], asked: set[str]) -> bool:
        """Give a slot a course of its own, moving other slots to another choice if needed."""
        for code in choices:
            if code in asked:
                continue
            asked.add(code)
            if code not in self.filled or self._fills(self.filled[code], asked):
                self.filled[code] = choices
                return True
        return False

    def _place(self, slots: _Slots) -> None:
        """Count the times each slot can have a course no other slot needs. The slots with the
        fewest choices come first, so what repeats is the slot with the most."""
        self.fresh = {}
        placed: list[tuple[int, _Slot, list[HourRange]]] = []
        for slot, printed in slots.items():
            sure = [h for h in printed if h.min or not h.max]
            if slot.courses and sure:
                placed.append((len(self._options(slot, sure[0])), slot, sure))
        for _, slot, sure in sorted(placed, key=lambda one: one[0]):
            options = self._options(slot, sure[0])
            choices = tuple(option.courses[0] for option in options)
            self.fresh[slot] = 0
            for _ in sure:
                before = dict(self.filled)
                if not all(self._fills(choices, set()) for _ in range(self._n(options, sure[0]))):
                    self.filled = before
                    break
                self.fresh[slot] += 1

    def _n(self, options: Sequence[_Option], hours: HourRange) -> int:
        """ "EDEL 440, EDEL 450 or EDEL 460, 6 hours" is two of them when each has 3 hours."""
        known = self.reference.hours
        most = max(sum(known.get(code, hours).max for code in o.courses) for o in options)
        return min(len(options), max(1, int(hours.min // most))) if most else 1

    def _if_needed(self, slot: _Slot, printed: list[HourRange]) -> ManualNode:
        return ManualNode(
            id=self.node_id(f"{slot.label} if needed"),
            label=f"{slot.label[:80]}, if needed",
            hours=_sum(printed),
            min_grade=slot.grade,
            reason="The major map lists this for students who still need it. Ask your advisor.",
        )

    def extras(self, found: Iterable[_Extra], sources: tuple[str, ...]) -> list[ManualNode]:
        return [
            ManualNode(
                id=self.node_id(extra.label),
                label=extra.label,
                hours=extra.hours,
                component=extra.component,
                source_ids=sources,
                reason=extra.reason,
            )
            for extra in found
        ]

    def _options(self, slot: _Slot, hours: HourRange) -> list[_Option]:
        """The choices of a slot. "CHEM 111 & 111L" asks for both. "CHEM 111, 4 hours" was one
        course or a lecture and its lab, depending on the year. A lab is never a choice alone."""
        labs, known = self.reference.labs, self.reference.hours
        groups = {group[0]: group for group in slot.together}
        attached = {code for group in slot.together for code in group[1:]}
        attached |= {labs[code] for code in slot.courses if code in labs}
        options: list[_Option] = []
        for code in slot.courses:
            if code in groups:
                options.append(_Option(groups[code]))
            elif code not in attached:
                lab = labs.get(code)
                both = lab and code in known and lab in known and known[code].min + known[lab].min
                if lab in slot.courses and both and hours.min >= both:
                    options.append(_Option((code, lab)))
                else:
                    options.append(_Option((code,), lab if both and hours.min >= both else None))
        return options

    def _course(self, slot: _Slot, hours: HourRange) -> RequirementNode:
        def course(code: str) -> CourseNode:
            return CourseNode(id=self.node_id(code), course=code, label=code, min_grade=slot.grade)

        def together(codes: tuple[str, ...], lab: str | None = None) -> CourseNode | AllNode:
            if len(codes) == 1 and not lab:
                return course(codes[0])
            nodes = [course(code) for code in codes]
            if lab:
                nodes.append(course(lab).model_copy(update={"optional": True}))
            return AllNode(
                id=self.node_id(f"{codes[0]} with lab"),
                label=" and ".join(codes) + (f", with {lab} if it is separate" if lab else ""),
                hours=hours if lab else None,
                children=tuple(nodes),
            )

        options = self._options(slot, hours)
        choices = [together(option.courses, option.lab) for option in options]
        choices.extend(
            together(swap.courses).model_copy(update={"fallback": True})
            for swap in self.substitutes
            if any(option.courses[0] == swap.instead_of[0] for option in options)
            and swap.courses[0] not in slot.courses
        )
        if len(choices) == 1:
            return choices[0].model_copy(update={"hours": hours})
        n = self._n(options, hours)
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
        self._place(slots)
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


def _reason(slot: _Slot) -> str:
    if slot.ideas:
        listed = " or ".join(slot.ideas[:5]) + (" or others" if len(slot.ideas) > 5 else "")
        text = f"The major map suggests {listed} for this slot."
    else:
        text = "The major map names this slot but not the courses that fill it."
    if slot.notes:
        plural = "s" if len(slot.notes) > 1 else ""
        text += f" See note{plural} {' and '.join(slot.notes[:3])} there."
    return text


def _extras(entry: NamedMap) -> list[_Extra]:
    """What a map asks for outside its terms, or leaves out of them."""
    evidence, found = entry.evidence, list[_Extra]()
    items = [item for term in evidence.terms for item in term.items]
    listed = fsum(item.hours.max for item in items)
    apart = fsum(part.hours.min for part in evidence.parts)
    total = evidence.summary.total.min if evidence.summary.total else 0
    for part in evidence.parts:
        reason = "The major map prints these hours outside its terms."
        if total <= listed:
            reason += f" Its total of {total:g} hours does not include them."
        found.append(_Extra(part.label, f"{reason} Ask your advisor.", part.hours))
    # A course or less is a map that does not add up.
    if (short := total - listed - apart) > _ONE_COURSE:
        reason = (
            "The degree needs more hours than the terms of the major map list. "
            "Ask your advisor what they are."
        )
        found.append(_Extra("Hours not listed", reason, HourRange(min=short, max=short)))
    printed: dict[str, MinGrade | None] = {
        c: item.min_grade for item in items for c in item.courses
    }
    for need in evidence.progress_grades:
        now = printed.get(need.course)
        if need.course in printed and (now is None or GRADE_POINTS[now] < GRADE_POINTS[need.grade]):
            reason = (
                "The notes of the major map ask for this grade before you may go on. "
                "Its table asks for less. Ask your advisor."
            )
            label = f"{need.grade} or better in {need.course}"
            found.append(_Extra(label, reason, component="major"))
    return found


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
    extras = [_extras(entry) for entry in maps]
    # Free electives must not stand in for hours that the map gives to something else.
    build = _Builder(reference or Reference(), fill=not any(x.hours for own in extras for x in own))
    build.substitutes = tuple(
        dict.fromkeys(swap for entry in maps for swap in entry.evidence.substitutes)
    )
    everyone = [extra for extra in extras[0] if all(extra in own for own in extras)]
    shared, rest = _split([_slots(entry) for entry in maps])
    sources = {entry.evidence.source.id: entry.evidence.source for entry in maps}
    roots: list[RequirementNode] = [*build.blocks(shared, tuple(sources))]
    roots.extend(build.extras(everyone, tuple(sources)))
    if len(maps) > 1:
        paths, everywhere = [], dict(build.filled)
        for entry, left, own in zip(maps, rest, extras, strict=True):
            own = [extra for extra in own if extra not in everyone]
            if not left and entry.title:
                own.append(_Extra("Rules of this concentration", _SAME_TERMS, component="major"))
            if not left and not own:
                continue
            build.filled = dict(everywhere)
            cited = (entry.evidence.source.id,)
            paths.append(
                AllNode(
                    id=build.node_id(entry.title or "general-major"),
                    label=entry.title or "General major",
                    children=(*build.blocks(left, cited), *build.extras(own, cited)),
                )
            )
        # A map with nothing of its own is the general major, and the others only add to it.
        roots.append(
            AnyNode(
                id=build.node_id("choose-a-concentration"),
                label="Choose a concentration",
                component="major",
                optional=len(paths) < len(maps),
                children=tuple(paths),
            )
        )
    roots.append(
        ManualNode(
            id=build.node_id("full-rules"),
            label=f"Full rules for {link.year}",
            component="program",
            source_ids=tuple(sources),
            reason=f"This list follows the {link.year} major map alone, without all of its notes. "
            "That year's bulletin is not available. Ask your advisor for the full rules.",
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
