"""Programs of an earlier catalog year, read from that year's major maps alone.

The bulletin publishes its current edition only, so an older program has one official source.
A map prints one way through the degree. It names slots, not the whole rule behind each, so
every program here carries an item that an advisor has to confirm.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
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
from ortools.sat.python import cp_model

from pipeline.discover import MapLink, slug
from pipeline.maps import OVER, MapRow, NamedMap, Substitute
from pipeline.phrases import Reference

_ONE_COURSE = 4
_ORDER: tuple[Component, ...] = ("carolina_core", "college", "program", "major")
_TITLES: dict[Component, str] = {
    "carolina_core": "Carolina Core",
    "college": "College Requirements",
    "program": "Program Requirements",
    "major": "Major Requirements",
}
_CORE = re.compile(r"carolina core|\bcc\b", re.I)
_UPPER = 300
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
    listed: CourseFilter | None = None
    """The courses that a note of the map gives for this slot."""
    area: CoreOutcome | None = None
    level: int | None = None
    spare: bool = False
    """Only for students who still need the hours."""
    required: bool = False
    """A note asks this of every student."""
    approved: bool = False
    """The college can approve something else instead."""
    notes: tuple[str, ...] = field(default=(), compare=False)


@dataclass(frozen=True)
class _Option:
    """Courses that fill a slot together. ``lab`` is one that a student may need as well."""

    courses: tuple[str, ...]
    lab: str | None = None
    printed: bool = False
    """The map prints the lab, but its hours do not show whether everyone takes it."""


@dataclass(frozen=True)
class _Extra:
    """A part of a map that is not in its terms."""

    label: str
    reason: str
    hours: HourRange | None = None
    component: Component = "program"


_Slots = dict[_Slot, list[HourRange]]


@dataclass(frozen=True)
class _Row:
    """One printed slot with named courses: it takes ``n`` of its options."""

    slot: _Slot
    index: int
    options: tuple[tuple[str, ...], ...]
    n: int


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
_SCIENCE = re.compile(r"\b(?:life|physical|earth|laboratory) science", re.I)
_LISTED = {
    "courses-acceptable-social-science": r"social science|behavioral science",
    "courses-acceptable-fine-arts-humanities": r"humanities|fine arts",
}


def _places(slot: _Slot, n: int, reference: Reference) -> Places:
    """Room for ``n`` courses, with what could fill it as far as the map tells. A plan may
    assume that credit fills a slot only when the kind of course is beyond doubt."""
    label, sure = slot.label, True
    fillers = slot.listed or _fillers(slot, reference)
    assume = fillers
    if slot.listed or slot.courses or _OPEN.search(label) or _CORE.search(label):
        pass
    elif fillers and fillers.ranges and all(r.subject for r in fillers.ranges):
        # "CSCE Major Elective" is not for the first courses of the subject.
        if slot.component == "major" or re.search(r"\belectives?\b", label, re.I):
            upper = tuple(
                r.model_copy(update={"min_number": max(r.min_number, _UPPER)})
                for r in fillers.ranges
            )
            assume = CourseFilter(ranges=upper)
    elif slot.component == "carolina_core" or _SCIENCE.search(label):
        # "Life/Physical/Earth Science", with a note that asks for one of each.
        sure = slot.area is not None and not slot.notes
    return Places(n=n, filter=fillers, assume=assume if sure else None)


def _fillers(slot: _Slot, reference: Reference) -> CourseFilter | None:
    if slot.courses:
        return CourseFilter(courses=slot.courses)
    label = slot.label
    if _OPEN.search(label):
        return CourseFilter(ranges=(SubjectRange(),))
    areas = get_args(CoreOutcome)
    if _CORE.search(label):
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
        low = slot.level or SubjectRange().min_number
        named_subjects = tuple(
            SubjectRange(subject=s, min_number=low) for s in dict.fromkeys(subjects)
        )
        return CourseFilter(ranges=named_subjects)
    if re.search(r"\blanguage", label, re.I):
        return CourseFilter(outcomes=("GFL",))
    if _SCIENCE.search(label):
        return CourseFilter(outcomes=("SCI",))
    if slot.component != "carolina_core":
        return None
    return CourseFilter(outcomes=(slot.area,) if slot.area else areas)


def _slot(
    item: MapItem,
    row: MapRow | None,
    lists: Mapping[str, CourseFilter],
    required: Collection[str] = (),
) -> _Slot:
    codes = row.requirement_codes if row else ()
    component, notes = map_component(codes), row.footnotes if row else ()
    label, ideas = _label(item.label), tuple[str, ...]()
    found = [lists[mark] for mark in notes if mark in lists]
    level = re.search(r"\b(\d00)-level (?:and|or) (?:above|higher)", item.label, re.I)
    over = OVER.search(item.label)
    spare = (
        re.search(r"if needed", item.label, re.I) is not None
        or _CORE.search(label) is not None
        or re.search(r"language|elective", label, re.I) is not None
    )
    if item.courses:
        ideas = tuple(sorted(set(item.courses)))
        if not (row and row.suggested):
            together = row.together if row else ()
            name = " or ".join(ideas)
            return _Slot(
                component,
                name,
                ideas,
                grade=item.min_grade,
                together=together,
                required=not set(notes).isdisjoint(required),
                approved=row is not None and row.approved,
                notes=notes,
            )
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
    return _Slot(
        component,
        label[:80],
        grade=item.min_grade,
        ideas=ideas,
        listed=found[0] if len(found) == 1 else None,
        area=item.outcome if component == "carolina_core" else None,
        level=int(level[1]) if level else int(over[1]) + 1 if over else None,
        spare=spare,
        notes=notes,
    )


def _slots(entry: NamedMap) -> _Slots:
    rows = {(row.term, row.item): row for row in entry.evidence.rows}
    lists = {note.mark: note.filter for note in entry.evidence.lists}
    found: _Slots = defaultdict(list)
    for term in entry.evidence.terms:
        for index, item in enumerate(term.items, 1):
            row = rows.get((term.index, index))
            found[_slot(item, row, lists, entry.evidence.required)].append(item.hours)
    return found


def _sum(hours: Sequence[HourRange]) -> HourRange:
    return HourRange(min=sum(h.min for h in hours), max=sum(h.max for h in hours))


def _split(maps: Sequence[_Slots]) -> tuple[_Slots, list[_Slots]]:
    """The slots that every map has, and what each map adds to them."""
    shared: _Slots = defaultdict(list)
    rest: list[_Slots] = [defaultdict(list, {k: list(v) for k, v in m.items()}) for m in maps]
    marks = [{slot: slot.notes for slot in m} for m in maps]
    for slot in maps[0]:
        # The same note can have another number under each map.
        same = all(found.get(slot, slot.notes) == slot.notes for found in marks)
        common = slot if same else replace(slot, notes=("",))
        for hours in maps[0][slot]:
            if all(hours in left.get(slot, ()) for left in rest):
                shared[common].append(hours)
                for left in rest:
                    left[slot].remove(hours)
    return shared, [{slot: hours for slot, hours in left.items() if hours} for left in rest]


class _Builder:
    def __init__(self, reference: Reference, *, fill: bool = True) -> None:
        self.reference = reference
        self.fill = fill
        self.placed: list[_Row] = []
        self.substitutes: tuple[Substitute, ...] = ()
        self.seen: dict[str, int] = defaultdict(int)
        self.fresh: dict[_Slot, set[int]] = {}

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
            fresh = self.fresh[slot]
            once = [hours for i, hours in enumerate(printed) if i in fresh]
            again = [hours for i, hours in enumerate(printed) if i not in fresh]
            nodes = [self._course(slot, hours) for hours in once]
            if again:
                more = sum(self._n(self._options(slot, hours), hours) for hours in again)
                nodes.append(
                    ManualNode(
                        id=self.node_id(f"{slot.label} again"),
                        label=f"{slot.label[:80]}, {more} more",
                        hours=_sum(again),
                        min_grade=slot.grade,
                        places=_places(slot, more, self.reference),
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
                places=_places(slot, len(printed), self.reference) if hours.min else None,
                reason=_reason(slot),
            )
        ]

    def _place(self, slots: _Slots) -> None:
        """Find the printed slots that can each have courses of their own. The rest repeat a
        course, which only an advisor can explain. Slots with few choices come first."""
        rows: list[_Row] = []
        for slot, printed in slots.items():
            sure = [h for h in printed if h.min or not h.max] if slot.courses else []
            for index, hours in enumerate(sure):
                options = self._options(slot, hours)
                courses = tuple(option.courses for option in options)
                rows.append(_Row(slot, index, courses, self._n(options, hours)))
        rows.sort(key=lambda row: len(row.options))
        model = cp_model.CpModel()
        users: dict[str, list[cp_model.IntVar]] = defaultdict(list)
        kept: list[cp_model.IntVar] = []
        for row in (*self.placed, *rows):
            keep = model.new_bool_var("")
            taken = [model.new_bool_var("") for _ in row.options]
            for option, var in zip(row.options, taken, strict=True):
                for code in option:
                    users[code].append(var)
            model.add(sum(taken) == row.n * keep)
            kept.append(keep)
        for sharing in users.values():
            model.add_at_most_one(sharing)
        for keep in kept[: len(self.placed)]:
            model.add(keep == 1)
        most = len(kept)
        model.maximize(sum((most + 1) * most * k - i * k for i, k in enumerate(kept)))
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 1
        if kept and solver.solve(model) != cp_model.OPTIMAL:
            raise ValueError("The courses of a major map cannot be placed.")
        self.fresh = {row.slot: set() for row in rows}
        for row, keep in zip(rows, kept[len(self.placed) :], strict=True):
            if solver.boolean_value(keep):
                self.fresh[row.slot].add(row.index)
                self.placed.append(row)

    def _n(self, options: Sequence[_Option], hours: HourRange) -> int:
        """ "EDEL 440, EDEL 450 or EDEL 460, 6 hours" is two of them when each has 3 hours."""
        known = self.reference.hours
        most = max(sum(known.get(code, hours).max for code in o.courses) for o in options)
        return min(len(options), max(1, int(hours.min // most))) if most else 1

    def _if_needed(self, slot: _Slot, printed: list[HourRange]) -> ManualNode:
        reason = "The major map lists this for students who still need it."
        if slot.required:
            reason = "A note of the major map asks this of every student, with or without credit."
        elif not slot.spare:
            # Three weeks in the field are a must, with or without credit.
            reason = (
                "The major map prints this with as few as 0 hours. "
                "It may still be required, so do not skip it."
            )
        label = slot.label[:80] + (" or an approved alternative" if slot.approved else "")
        return ManualNode(
            id=self.node_id(f"{slot.label} if needed"),
            label=f"{label}, if needed" if slot.spare else label,
            hours=_sum(printed),
            min_grade=slot.grade,
            reason=f"{reason}{_see(slot)} Ask your advisor.",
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
                pair = groups[code]
                full = sum(known[c].min for c in pair if c in known)
                if len(pair) == 2 and labs.get(code, f"{code}L") == pair[1] and full > hours.min:
                    # "BIOL 301 & BIOL 301L, 3-4 hours" leaves the lab open.
                    options.append(_Option((code,), pair[1], printed=True))
                else:
                    options.append(_Option(pair))
            elif code not in attached:
                lab = labs.get(code)
                both = lab and code in known and lab in known and known[code].min + known[lab].min
                if lab in slot.courses and both and hours.min >= both:
                    options.append(_Option((code, lab)))
                else:
                    whole, printed = both and hours.min >= both, lab in slot.courses
                    options.append(
                        _Option((code,), lab if printed or whole else None, printed and not whole)
                    )
        return options

    def _course(self, slot: _Slot, hours: HourRange) -> RequirementNode:
        def course(code: str) -> CourseNode:
            return CourseNode(id=self.node_id(code), course=code, label=code, min_grade=slot.grade)

        def open_lab(lab: str) -> AnyNode:
            size = self.reference.hours.get(lab) or HourRange(min=1, max=1)
            ask = ManualNode(
                id=self.node_id(f"{lab} open"),
                label=f"Without {lab}",
                hours=HourRange(min=0, max=0),
                reason=f"The major map prints {lab} here, but its hours do not show whether "
                "everyone takes it. Ask your advisor.",
            )
            return AnyNode(
                id=self.node_id(f"{lab} if separate"),
                label=f"{lab}, if it is separate",
                hours=HourRange(min=0, max=size.max),
                children=(course(lab), ask),
            )

        def together(option: _Option) -> CourseNode | AllNode:
            codes, lab = option.courses, option.lab
            if len(codes) == 1 and not lab:
                return course(codes[0])
            nodes: list[RequirementNode] = [course(code) for code in codes]
            if lab and option.printed:
                nodes.append(open_lab(lab))
            elif lab:
                nodes.append(course(lab).model_copy(update={"optional": True}))
            return AllNode(
                id=self.node_id(f"{codes[0]} with lab"),
                label=" and ".join(codes) + (f", with {lab} if it is separate" if lab else ""),
                hours=hours if lab else None,
                children=tuple(nodes),
            )

        options = self._options(slot, hours)
        choices = [together(option) for option in options]
        choices.extend(
            together(_Option(swap.courses)).model_copy(update={"fallback": True})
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
    elif slot.listed:
        text = "The notes of the major map list the courses that fill this slot."
    else:
        text = "The major map names this slot but not the courses that fill it."
    return text + _see(slot)


def _see(slot: _Slot) -> str:
    if not slot.notes:
        return ""
    if slot.notes == ("",):
        return " See its note on your own map."
    return f" See note{'s' if len(slot.notes) > 1 else ''} {' and '.join(slot.notes[:3])} there."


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


def _same_terms(entry: NamedMap, maps: Sequence[NamedMap]) -> _Extra:
    others = {c for other in maps if other is not entry for c in other.evidence.mentioned}
    own = [c for c in entry.evidence.mentioned if c not in others]
    reason = "The terms of this map name no course of their own. Its notes say what differs"
    if own:
        reason += f", such as {', '.join(own[:4])}"
    return _Extra("Rules of this concentration", f"{reason}. Ask your advisor.", component="major")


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
        paths, everywhere = [], list(build.placed)
        for entry, left, own in zip(maps, rest, extras, strict=True):
            own = [extra for extra in own if extra not in everyone]
            if not left and entry.title:
                own.append(_same_terms(entry, maps))
            if not left and not own:
                continue
            build.placed = list(everywhere)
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
