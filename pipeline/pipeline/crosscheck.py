"""Keep disagreements between independent official sources visible and reviewable."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Iterator
from hashlib import sha256
from typing import Literal

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import Course, Discrepancy, MapItem, Program, SourceRef
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    Component,
    CountNode,
    CourseNode,
    CreditsNode,
    RequirementNode,
)

from pipeline.maps import MapEvidence, planned_season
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


def _grouped_codes(values: Iterable[str], *, width: int = 18) -> Iterator[tuple[str, ...]]:
    codes = sorted(set(values))
    for start in range(0, len(codes), width):
        yield tuple(codes[start : start + width])


def _core_leaves(
    node: RequirementNode, inherited: MinGrade | None = None
) -> Iterator[tuple[CountNode | CreditsNode, MinGrade | None]]:
    grade = node.min_grade or inherited
    if isinstance(node, CountNode | CreditsNode):
        yield node, grade
    elif isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from _core_leaves(child, grade)


def compare_maps(
    program: Program,
    evidence: ProgramEvidence,
    advising: MapEvidence,
    courses: dict[str, Course],
    bulletin_map: MapEvidence | None = None,
) -> tuple[Discrepancy, ...]:
    findings: list[Discrepancy] = []
    bulletin = evidence.source
    pdf = advising.source

    def record(kind: Kind, key: str, detail: str) -> None:
        findings.append(discrepancy(program, kind, key, detail, bulletin, pdf))

    required = set().union(*(_required_courses(root) for root in program.requirements))
    facts: dict[str, set[tuple[HourRange | None, MinGrade | None]]] = defaultdict(set)
    for root in program.requirements:
        for code, hours, grade in explicit_courses(root):
            facts[code].add((hours, grade))
    mapped = _items(advising)
    for options in _grouped_codes(required - mapped.keys()):
        record(
            "course",
            "requirement:" + options[0],
            "Named bulletin requirements absent from PDF slots: " + ", ".join(options) + ".",
        )
    for options in _grouped_codes(mapped.keys() - facts.keys()):
        record(
            "course",
            "pdf:" + options[0],
            "PDF slots name courses absent from named bulletin requirements: "
            + ", ".join(options)
            + ". A bulletin filter may still allow these courses.",
        )
    for code in sorted(facts.keys() & mapped.keys()):
        published_hours = {hours for hours, _ in facts[code] if hours is not None}
        grades = {grade for _, grade in facts[code] if grade is not None}
        for term, item in mapped[code]:
            if published_hours and all(
                h.max < item.hours.min or h.min > item.hours.max for h in published_hours
            ):
                record(
                    "hours",
                    f"{code}:{term}",
                    f"{code}: bulletin hours {', '.join(sorted(map(_hours, published_hours)))}; "
                    f"PDF term {term} shows {_hours(item.hours)}.",
                )
            if (grades and item.min_grade not in grades) or (not grades and item.min_grade):
                grade_label = item.min_grade or "unspecified"
                bulletin_grade = ", ".join(sorted(grades)) or "unspecified"
                record(
                    "grade",
                    f"{code}:{term}",
                    f"{code}: bulletin minimum {bulletin_grade}; PDF shows {grade_label}.",
                )
    core_rules = [
        item
        for root in program.requirements
        if root.component == "carolina_core"
        for item in _core_leaves(root)
    ]
    grade_conflicts: dict[tuple[str, MinGrade], list[int]] = defaultdict(list)
    for semester in advising.terms:
        for item in semester.items:
            if item.courses or item.outcome is None or item.min_grade is None:
                continue
            candidates = [
                (rule, grade) for rule, grade in core_rules if item.outcome in rule.filter.outcomes
            ]
            if candidates and all(grade != item.min_grade for _, grade in candidates):
                grade_conflicts[(item.outcome, item.min_grade)].append(semester.index)
    for (outcome, grade), terms in sorted(grade_conflicts.items()):
        record(
            "grade",
            f"core:{outcome}",
            f"Carolina Core {outcome}: bulletin lists no matching "
            f"minimum; PDF shows {grade} in terms {', '.join(map(str, sorted(set(terms))))}.",
        )
    for code, placements in sorted(mapped.items()):
        listing = courses.get(code)
        for term, item in placements:
            if listing and listing.seasons and item.seasons and listing.seasons != item.seasons:
                record(
                    "term",
                    f"restriction:{code}:{term}",
                    f"{code}: course bulletin lists {'/'.join(listing.seasons)}, "
                    f"PDF lists {'/'.join(item.seasons)}.",
                )
            if listing and listing.seasons and planned_season(term) not in listing.seasons:
                record(
                    "term",
                    f"placement:{code}:{term}",
                    f"PDF term {term} places {code} in "
                    f"{planned_season(term)}; course bulletin lists {'/'.join(listing.seasons)}.",
                )
    if advising.summary.total != program.total_hours:
        record(
            "total",
            "degree",
            f"Bulletin degree total {_hours(program.total_hours)}; "
            f"PDF summary minimum {_hours(advising.summary.total)}.",
        )
    published: dict[Component, HourRange] = {
        row.component: row.hours
        for row in evidence.published_hours
        if row.component is not None and not row.subtotal
    }
    college = published.get("college")
    program_hours = published.get("program")
    combined = (
        HourRange(min=college.min + program_hours.min, max=college.max + program_hours.max)
        if college and program_hours
        else None
    )
    for label, first, second in (
        ("Carolina Core", published.get("carolina_core"), advising.summary.carolina_core),
        ("major", published.get("major"), advising.summary.major),
        ("college and program", combined, advising.summary.college_program),
    ):
        if first and second and first != second:
            record(
                "hours",
                "summary:" + label,
                f"Published {label} hours {_hours(first)} "
                f"in the bulletin and {_hours(second)} in the PDF summary.",
            )
    if bulletin_map is not None:
        previous = _items(bulletin_map)
        for code in sorted(previous.keys() ^ mapped.keys()):
            side = "bulletin map tab" if code in previous else "advising PDF"
            record("course", "map:" + code, f"{code} appears only in the {side}.")
        for code in sorted(previous.keys() & mapped.keys()):
            prev, new = previous[code], mapped[code]
            for attr, kind in (("term", "term"), ("hours", "hours"), ("seasons", "term")):
                first_values = {
                    index if attr == "term" else getattr(item, attr) for index, item in prev
                }
                second_values = {
                    index if attr == "term" else getattr(item, attr) for index, item in new
                }
                if first_values != second_values:
                    first_text = ", ".join(
                        sorted(
                            _hours(v) if isinstance(v, HourRange) else str(v) for v in first_values
                        )
                    )
                    second_text = ", ".join(
                        sorted(
                            _hours(v) if isinstance(v, HourRange) else str(v) for v in second_values
                        )
                    )
                    checked_kind: Kind = "hours" if kind == "hours" else "term"
                    record(
                        checked_kind,
                        f"map:{code}:{attr}",
                        f"{code} {attr} in the bulletin map tab ({first_text}) "
                        f"and advising PDF ({second_text}).",
                    )
        first_totals = {term.index: term.published_hours for term in bulletin_map.terms}
        for semester in advising.terms:
            if (
                semester.index in first_totals
                and first_totals[semester.index] != semester.published_hours
            ):
                record(
                    "total",
                    f"map-term:{semester.index}",
                    f"Term {semester.index} total in bulletin map tab "
                    f"{_hours(first_totals[semester.index])}; "
                    f"PDF {_hours(semester.published_hours)}.",
                )
    return tuple(sorted(findings, key=lambda finding: finding.id))
