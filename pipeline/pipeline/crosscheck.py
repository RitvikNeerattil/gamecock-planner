"""Keep disagreements between independent official sources visible and reviewable."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from hashlib import sha256
from typing import Literal

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import (
    ConcentrationMap,
    Course,
    Discrepancy,
    MapItem,
    Program,
    SourceRef,
)
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    Component,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    RequirementNode,
    iter_nodes,
    referenced_courses,
)

from pipeline.maps import MapEvidence, NamedMap, planned_season, with_labs
from pipeline.matching import pair_titles, title_words
from pipeline.programs import ProgramEvidence

Kind = Literal["course", "hours", "grade", "total", "term", "rule"]


def discrepancy(
    program: Program, kind: Kind, key: str, detail: str, *sources: SourceRef
) -> Discrepancy:
    identity = sha256(key.encode()).hexdigest()[:14]
    return Discrepancy(
        id=f"{program.id}-{kind}-{identity}",
        program_id=program.id,
        year=program.year,
        kind=kind,
        detail=detail,
        status="open",
        source_ids=tuple(dict.fromkeys(source.id for source in sources)),
    )


def compare_integrative(
    program: Program, evidence: ProgramEvidence, listed: Collection[str], core: SourceRef
) -> tuple[Discrepancy, ...]:
    """Integrative courses on the program page that the Carolina Core page leaves out."""
    other = sorted(set(evidence.integrative).difference(listed)) if listed else []
    if not other:
        return ()
    return (
        discrepancy(
            program,
            "course",
            "integrative",
            "The program page lists a course for the Carolina Core integrative requirement "
            f"that the Carolina Core page does not list for this program: {', '.join(other)}.",
            evidence.source,
            core,
        ),
    )


def explicit_courses(
    node: RequirementNode, inherited: MinGrade | None = None
) -> Iterator[tuple[str, HourRange | None, MinGrade | None]]:
    grade = node.min_grade or inherited
    if isinstance(node, CourseNode) and not node.co_satisfy:
        yield node.course, node.hours, grade
    if isinstance(node, AllNode | AnyNode) and not node.co_satisfy:
        for child in node.children:
            yield from explicit_courses(child, grade)


def _required_courses(node: RequirementNode) -> set[str]:
    if node.optional or node.co_satisfy:
        return set()
    if isinstance(node, CourseNode):
        return {node.course}
    if isinstance(node, AllNode) or (isinstance(node, AnyNode) and node.n == len(node.children)):
        return set().union(*(_required_courses(child) for child in node.children))
    return set()


def _hours(value: HourRange | None) -> str:
    if value is None:
        return "unspecified"
    return f"{value.min:g}" if value.min == value.max else f"{value.min:g}\u2013{value.max:g}"


def _items(evidence: MapEvidence) -> dict[str, list[tuple[int, MapItem]]]:
    result: dict[str, list[tuple[int, MapItem]]] = defaultdict(list)
    for term in evidence.terms:
        for item in term.items:
            for course in item.courses:
                result[course].append((term.index, item))
    return result


def _listing(values: Iterable[str], *, room: int = 380) -> str:
    """Names separated by commas, cut before a report entry gets too long."""
    names = list(dict.fromkeys(values))
    shown: list[str] = []
    for name in names:
        if sum(map(len, shown)) + 2 * len(shown) + len(name) > room:
            return f"{', '.join(shown)} and {len(names) - len(shown)} more"
        shown.append(name)
    return ", ".join(shown)


def _open_choices(
    node: RequirementNode, inherited: MinGrade | None = None
) -> Iterator[tuple[CourseFilter, MinGrade | None]]:
    grade = node.min_grade or inherited
    if isinstance(node, CountNode | CreditsNode) and not node.co_satisfy:
        # Free electives take every course, so they say nothing about this one.
        if not (isinstance(node, CreditsNode) and node.fill_to_total):
            yield node.filter, grade
    elif isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from _open_choices(child, grade)


def _condition_grades(
    node: RequirementNode, inherited: MinGrade | None = None
) -> Iterator[tuple[str, MinGrade]]:
    """Grades that a condition on other blocks prints for the courses it names."""
    grade = node.min_grade or inherited
    if isinstance(node, CountNode | CreditsNode) and node.co_satisfy and grade:
        yield from ((code, grade) for code in node.filter.courses)
    elif isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from _condition_grades(child, grade)


class _Bulletin:
    """What the bulletin's requirements say about a course or a Core area."""

    def __init__(
        self,
        program: Program,
        courses: Mapping[str, Course],
        part_grades: Collection[tuple[str, MinGrade]] = (),
    ) -> None:
        self.part_grades = part_grades
        roots = (
            *program.requirements,
            *((program.prerequisites,) if program.prerequisites else ()),
        )
        self.courses = courses
        self.required = set().union(*(_required_courses(root) for root in roots))
        self.facts: dict[str, set[tuple[HourRange | None, MinGrade | None]]] = defaultdict(set)
        for root in roots:
            for code, hours, grade in explicit_courses(root):
                self.facts[code].add((hours, grade))
            for code, grade in _condition_grades(root):
                self.facts[code].add((None, grade))
        self.named = {code for root in roots for code in referenced_courses(root)}
        self.choices = [choice for root in roots for choice in _open_choices(root)]

    def same(self, code: str) -> set[str]:
        """The course and the codes it is cross-listed under."""
        listing = self.courses.get(code)
        return {code, *(listing.cross_listed if listing else ())}

    def accepts(self, code: str) -> bool:
        if self.same(code) & self.named:
            return True
        return any(True for _ in self._open_grades(code))

    def _open_grades(self, code: str) -> Iterator[MinGrade | None]:
        listing = self.courses.get(code)
        if listing is None:
            return
        outcomes = frozenset(credit.outcome for credit in listing.core)
        for selected, grade in self.choices:
            if selected.matches(self.same(code), hours=listing.hours.max, outcomes=outcomes):
                yield grade

    def grades(self, code: str) -> set[MinGrade | None]:
        """Minimum grades of every place the course can go. Empty when it has none."""
        named = {grade for same in self.same(code) for _, grade in self.facts.get(same, ())}
        named |= {grade for same, grade in self.part_grades if same in self.same(code)}
        return named or set(self._open_grades(code))

    def core_grades(self, outcome: str) -> set[MinGrade | None]:
        return {grade for selected, grade in self.choices if outcome in selected.outcomes}


_CONCENTRATIONS = re.compile(r"choose (?:an? |one )?(?:concentrations?|area|version)\b", re.I)


def _concentrations(program: Program, *, several: bool = False) -> list[AnyNode]:
    """The choices of one concentration, or of ``several`` at once."""
    return [
        node
        for root in program.requirements
        for node in iter_nodes(root)
        if isinstance(node, AnyNode)
        and (node.n > 1) == several
        and _CONCENTRATIONS.match(node.label)
    ]


def map_paths(program: Program, maps: tuple[NamedMap, ...]) -> list[dict[str, str]]:
    """For each map, the option it is for in each choice of a concentration."""
    titles = tuple(entry.title for entry in maps)
    taken: list[dict[str, str]] = [{} for _ in maps]
    for choice in _concentrations(program) if len(maps) > 1 else ():
        labels = tuple(child.label for child in choice.children)
        for path, index in pair_titles(program.title, labels, titles):
            taken[index][choice.id] = choice.children[path].id
        for index, title in enumerate(titles):
            if inner := _emphasis(program, choice, title):
                taken[index] = inner
    return taken


def _emphasis(program: Program, choice: AnyNode, title: str) -> dict[str, str]:
    """The options inside options that a title names. "Music Education - Instrumental (Winds)"
    is a concentration, an emphasis in it and an instrument in that. Empty when it names none,
    or when the words of the title fit two of them."""
    wanted = title_words(title, program.title)

    def paths(node: RequirementNode, taken: dict[str, str]) -> Iterator[dict[str, str]]:
        if isinstance(node, AnyNode) and node.n == 1:
            for child in node.children:
                words = title_words(child.label, program.title)
                if isinstance(child, AllNode) and words and words <= wanted:
                    inner = {**taken, node.id: child.id}
                    yield inner
                    yield from paths(child, inner)
        elif isinstance(node, AllNode | AnyNode):
            for child in node.children:
                yield from paths(child, taken)

    found = [
        {choice.id: option.id, **path}
        for option in choice.children
        if (words := title_words(option.label, program.title)) & wanted
        for path in paths(option, {})
        if wanted <= words | title_words(_names(option, path), program.title)
    ]
    longest = max(map(len, found), default=0)
    best = [path for path in found if len(path) == longest]
    return best[0] if len(best) == 1 else {}


def _innermost(program: Program, options: Collection[str]) -> tuple[str, ...]:
    """The options without those that hold another one. Picking that one picks them too."""
    holders = {
        node.id
        for root in program.requirements
        for node in iter_nodes(root)
        if node.id in options
        and any(inner.id in options for inner in iter_nodes(node) if inner is not node)
    }
    return tuple(option for option in options if option not in holders)


def _names(node: RequirementNode, path: dict[str, str]) -> str:
    return " ".join(inner.label for inner in iter_nodes(node) if inner.id in path.values())


def _maps_by_option(
    program: Program, maps: tuple[NamedMap, ...]
) -> dict[tuple[str, ...], list[NamedMap]]:
    """The maps with a title, under the options of the program that each is for."""
    found: dict[tuple[str, ...], list[NamedMap]] = defaultdict(list)
    for entry, path in zip(maps, map_paths(program, maps), strict=True):
        if not entry.title:
            continue
        if path:
            found[_innermost(program, path.values())].append(entry)
            continue
        for choice in _concentrations(program):
            labels = tuple(child.label for child in choice.children)
            for option, _ in pair_titles(program.title, labels, (entry.title,)):
                found[(choice.children[option].id,)].append(entry)
        # "Mathematics and English" is for the students who pick both.
        for choice in _concentrations(program, several=True):
            both = tuple(
                child.id
                for child in choice.children
                if (name := title_words(child.label, program.title))
                and name <= title_words(entry.title, program.title)
            )
            if len(both) == choice.n:
                found[both].append(entry)
    return found


def concentration_maps(
    program: Program, maps: tuple[NamedMap, ...]
) -> tuple[ConcentrationMap, ...]:
    """The map of each option. Several maps that fit one option are left out, since nothing
    tells which of them a student follows."""
    published = program.total_hours

    def total(entry: NamedMap) -> HourRange | None:
        """A map says which part of a printed range is its own. It does not change a total."""
        printed = entry.evidence.summary.total
        inside = printed and published.min <= printed.min <= printed.max <= published.max
        return printed if inside and printed != published else None

    return tuple(
        ConcentrationMap(
            node_ids=nodes, terms=entries[0].evidence.terms, total_hours=total(entries[0])
        )
        for nodes, entries in _maps_by_option(program, maps).items()
        if len(entries) == 1
    )


def _views(
    program: Program,
    evidence: ProgramEvidence,
    maps: tuple[NamedMap, ...],
    courses: Mapping[str, Course],
) -> list[_Bulletin]:
    """What the bulletin asks of the students each map is for. A map of one concentration is
    not compared with the rules of another. One we cannot place is compared with all."""
    choices = _concentrations(program)
    views: list[_Bulletin] = []
    for own in map_paths(program, maps):
        path_names = [
            child.label.casefold()
            for choice in choices
            if choice.id in own
            for child in choice.children
            if child.id == own[choice.id]
        ]
        parts = {
            (code, grade)
            for part, code, grade in evidence.part_grades
            if not path_names or any(part in name for name in path_names)
        }
        roots = tuple(_only(root, own) for root in program.requirements)
        view = program.model_copy(update={"requirements": roots})
        views.append(_Bulletin(view, courses, parts))
    return views


def _only(node: RequirementNode, own: Mapping[str, str]) -> RequirementNode:
    """The tree without the paths that a student of this map does not take."""
    if not isinstance(node, AllNode | AnyNode):
        return node
    kept = [c for c in node.children if node.id not in own or c.id == own[node.id]]
    return node.model_copy(update={"children": tuple(_only(c, own) for c in kept)})


def _suggested(evidence: MapEvidence) -> set[tuple[int, int]]:
    return {(row.term, row.item) for row in evidence.rows if row.suggested}


def _slots(evidence: MapEvidence) -> Iterator[tuple[int, MapItem]]:
    """Slots that name courses the student has to take, not ideas for an elective."""
    suggested = _suggested(evidence)
    for term in evidence.terms:
        for index, item in enumerate(term.items, 1):
            if (term.index, index) not in suggested:
                yield term.index, item


def compare_maps(
    program: Program,
    evidence: ProgramEvidence,
    maps: tuple[NamedMap, ...],
    courses: Mapping[str, Course],
    tabs: tuple[NamedMap, ...] = (),
    *,
    named: frozenset[str] = frozenset(),
) -> tuple[Discrepancy, ...]:
    """Differences between a program page and its major maps.

    A program with concentrations has one map for each, and the bulletin's own page covers
    all of them. So each map is compared by itself, and a course that the bulletin requires
    is missing only when no map names it. ``named`` holds every course the requirements page
    prints, also those in rules an advisor has to check.
    """
    if not maps:
        return ()
    findings: list[Discrepancy] = []
    pdfs = [entry.evidence for entry in maps]
    sources = (evidence.source, *(pdf.source for pdf in pdfs))
    bulletin = _Bulletin(program, courses)
    views = _views(program, evidence, maps, courses)

    def record(kind: Kind, key: str, detail: str) -> None:
        findings.append(discrepancy(program, kind, key, detail, *sources))

    mapped = [_items(pdf) for pdf in pdfs]
    printed = set().union(
        *(set(pdf.mentioned) for pdf in pdfs), *(items.keys() for items in mapped)
    )
    absent = sorted(code for code in bulletin.required if not bulletin.same(code) & printed)
    if absent:
        record(
            "course",
            "bulletin-only",
            f"Required in the bulletin but not named in the major map: {_listing(absent)}.",
        )
    unknown = [
        {
            code
            for _, item in _slots(pdf)
            for code in item.courses
            if not bulletin.same(code) & named and not bulletin.accepts(code)
        }
        for pdf in pdfs
    ]
    everywhere = set.intersection(*unknown)
    if everywhere:
        record(
            "course",
            "map-only",
            "Named in the major map but not in the bulletin's requirements: "
            f"{_listing(sorted(everywhere))}.",
        )
    alone = [
        f"{entry.title or 'general map'} ({_listing(sorted(codes - everywhere), room=110)})"
        for entry, codes in zip(maps, unknown, strict=True)
        if codes - everywhere
    ]
    if alone:
        record(
            "course",
            "one-map-only",
            "Named in some of the major maps but not in the bulletin's requirements: "
            f"{_listing(alone, room=900)}.",
        )
    _compare_hours(views, mapped, record)
    _compare_grades(views, pdfs, record)
    _compare_seasons(courses, mapped, record)
    _compare_totals(program, evidence, pdfs, record)
    pairs = pair_titles(
        program.title, tuple(tab.title for tab in tabs), tuple(entry.title for entry in maps)
    )
    for first, second in pairs:
        if detail := _compare_plans(tabs[first].evidence, pdfs[second]):
            title = maps[second].title
            where = f" for {title}" if title else ""
            findings.append(
                discrepancy(
                    program,
                    "term",
                    f"tab:{title}",
                    f"The bulletin's own map{where} differs from the major map. {detail}",
                    evidence.source,
                    pdfs[second].source,
                )
            )
    return tuple(sorted(findings, key=lambda finding: finding.id))


Record = Callable[[Kind, str, str], None]
_Placed = list[dict[str, list[tuple[int, MapItem]]]]


def _compare_hours(views: list[_Bulletin], mapped: _Placed, record: Record) -> None:
    different: list[str] = []
    for code in sorted(set().union(*mapped)):
        shown: list[tuple[set[HourRange], set[HourRange]]] = []
        for bulletin, items in zip(views, mapped, strict=True):
            published = {hours for hours, _ in bulletin.facts.get(code, ()) if hours is not None}
            # A slot for a lecture and its lab together prints the hours of both.
            pair = {bulletin.courses[code].companion} if code in bulletin.courses else set()
            printed = {
                item.hours for _, item in items.get(code, ()) if not pair.intersection(item.courses)
            }
            if published and printed:
                shown.append((published, printed))
        other = [
            (published, printed)
            for published, printed in shown
            if not any(a.max >= b.min and a.min <= b.max for a in published for b in printed)
        ]
        if other:
            first, second = (set().union(*side) for side in zip(*other, strict=True))
            different.append(
                f"{code} ({'/'.join(sorted(map(_hours, first)))} "
                f"against {'/'.join(sorted(map(_hours, second)))}"
                f"{_share(len(other), len(shown))})"
            )
    if different:
        record(
            "hours",
            "course-hours",
            f"Credit hours in the bulletin and in the major map: {_listing(different)}.",
        )


def _share(different: int, total: int) -> str:
    return "" if different == total else f" in {different} of {total} maps"


def _compare_grades(views: list[_Bulletin], pdfs: list[MapEvidence], record: Record) -> None:
    """Group the differences, because one rule usually explains many courses."""
    shown: dict[str, list[tuple[set[MinGrade | None], set[MinGrade | None]]]] = defaultdict(list)
    for bulletin, pdf in zip(views, pdfs, strict=True):
        here: dict[str, set[MinGrade | None]] = defaultdict(set)
        expected: dict[str, set[MinGrade | None]] = {}
        for _, item in _slots(pdf):
            for code in item.courses:
                here[code].add(item.min_grade)
                expected[code] = bulletin.grades(code)
            if not item.courses and item.outcome:
                key = f"Carolina Core {item.outcome}"
                here[key].add(item.min_grade)
                expected[key] = bulletin.core_grades(item.outcome)
        for name, grades in here.items():
            shown[name].append((expected[name], grades))
    grouped: dict[tuple[str, str], list[str]] = defaultdict(list)
    for name in sorted(shown):
        other = [pair for pair in shown[name] if pair[0] and not pair[0] & pair[1]]
        for published in sorted({_grades(pair[0]) for pair in other}):
            same = [printed for wanted, printed in other if _grades(wanted) == published]
            share = _share(len(same), len(shown[name]))
            grouped[(published, _grades(set().union(*same)))].append(
                f"{name} ({share.strip()})" if share else name
            )
    for (first, second), names in sorted(grouped.items()):
        record(
            "grade",
            f"grade:{first}:{second}",
            f"Minimum grade {first} in the bulletin's requirements and {second} "
            f"in the major map: {_listing(names)}.",
        )


def _grades(values: Collection[MinGrade | None]) -> str:
    return "/".join(sorted(grade or "none" for grade in values))


def _compare_seasons(courses: Mapping[str, Course], mapped: _Placed, record: Record) -> None:
    offered: list[str] = []
    placed: list[str] = []
    for code in sorted(set().union(*mapped)):
        listing = courses.get(code)
        if listing is None or not listing.seasons:
            continue
        # Each map is a plan of its own, so one that fits does not excuse another.
        plans = [items[code] for items in mapped if items.get(code)]
        slots = [slot for plan in plans for slot in plan]
        seasons = "/".join(listing.seasons)
        for printed in sorted({item.seasons for _, item in slots if item.seasons}):
            if printed != listing.seasons:
                offered.append(f"{code} ({seasons} against {'/'.join(printed)})")
        misplaced = [
            plan
            for plan in plans
            if all(planned_season(term) not in listing.seasons for term, _ in plan)
        ]
        if misplaced:
            when = "/".join(sorted({planned_season(plan[0][0]) for plan in misplaced}))
            placed.append(
                f"{code} ({seasons}, planned in {when}{_share(len(misplaced), len(plans))})"
            )
    if offered:
        record(
            "term",
            "seasons",
            f"Terms offered in the course list and in the major map: {_listing(offered)}.",
        )
    if placed:
        record(
            "term",
            "placement",
            "The major map plans a course in a term when the course list does not offer it: "
            f"{_listing(placed)}.",
        )


def _compare_totals(
    program: Program, evidence: ProgramEvidence, pdfs: list[MapEvidence], record: Record
) -> None:
    published: dict[Component, HourRange] = {
        row.component: row.hours
        for row in evidence.published_hours
        if row.component is not None and not row.subtotal
    }
    college, program_hours = published.get("college"), published.get("program")
    combined = (
        HourRange(min=college.min + program_hours.min, max=college.max + program_hours.max)
        if college and program_hours
        else None
    )
    core, major = published.get("carolina_core"), published.get("major")
    summaries = [pdf.summary for pdf in pdfs]
    checks: tuple[tuple[Kind, str, HourRange | None, list[HourRange | None]], ...] = (
        ("total", "degree", program.total_hours, [s.total for s in summaries]),
        ("hours", "Carolina Core", core, [s.carolina_core for s in summaries]),
        ("hours", "major", major, [s.major for s in summaries]),
        ("hours", "college and program", combined, [s.college_program for s in summaries]),
    )
    for kind, label, first, values in checks:
        known = {value for value in values if value is not None}
        if not first or not known:
            continue
        # A map prints one plan, so its hours may be any part of the bulletin's range.
        outside = any(value.min < first.min or value.max > first.max for value in known)
        if outside or (kind == "total" and min(value.min for value in known) != first.min):
            record(
                kind,
                "summary:" + label,
                f"Published {label} hours: {_hours(first)} in the bulletin, "
                f"{' or '.join(sorted(map(_hours, known)))} in the major map.",
            )


def _compare_plans(tab: MapEvidence, pdf: MapEvidence) -> str:
    """The bulletin prints its own copy of the map. Name where the two copies differ."""
    first, second = _items(tab), _items(pdf)
    parts: list[str] = []

    def add(label: str, names: list[str]) -> None:
        if names:
            parts.append(f"{label}: {_listing(names, room=110)}.")

    add("Only in the bulletin's map", sorted(first.keys() - second.keys()))
    add("Only in the major map", sorted(second.keys() - first.keys()))
    both = sorted(first.keys() & second.keys())

    def terms(slots: list[tuple[int, MapItem]]) -> str:
        return "/".join(map(str, sorted({term for term, _ in slots})))

    add(
        "In another term",
        [
            f"{code} ({terms(first[code])} against {terms(second[code])})"
            for code in both
            if terms(first[code]) != terms(second[code])
        ],
    )
    totals = {term.index: term.published_hours for term in tab.terms}
    add(
        "Other term totals",
        [
            f"term {term.index} ({_hours(totals[term.index])} against "
            f"{_hours(term.published_hours)})"
            for term in pdf.terms
            if totals.get(term.index, term.published_hours) != term.published_hours
        ],
    )
    return " ".join(parts)


def confirmed_courses(
    program: Program, maps: tuple[NamedMap, ...], courses: Mapping[str, Course]
) -> tuple[int, int]:
    """How many courses the requirements name, and how many a major map names with the
    same minimum grade."""
    facts: dict[str, set[MinGrade | None]] = defaultdict(set)
    for root in program.requirements:
        for code, _, grade in explicit_courses(root):
            facts[code].add(grade)
    shown: dict[str, set[MinGrade | None]] = defaultdict(set)
    for entry in with_labs(maps, courses, facts):
        for code, slots in _items(entry.evidence).items():
            shown[code].update(item.min_grade for _, item in slots)
    return sum(bool(shown.get(code, set()) & grades) for code, grades in facts.items()), len(facts)


def manual_rules(program: Program) -> int:
    """Required rules that only an advisor can check."""

    def count(node: RequirementNode) -> int:
        if node.optional:
            return 0
        if node.type == "manual":
            return 1
        if isinstance(node, AllNode | AnyNode):
            return sum(map(count, node.children))
        return 0

    return sum(map(count, program.requirements))
