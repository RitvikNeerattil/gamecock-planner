"""Evaluate structured conditions in the registration term of the target course."""

import re
from collections.abc import Sequence

from gamecock.courses import CourseIndex, term_key
from gamecock.domain.base import COURSE_CODE_PATTERN
from gamecock.domain.grades import meets_minimum
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    PrereqRange,
)
from gamecock.domain.results import PrereqStatus
from gamecock.domain.student import CourseRecord, TermLabel

_ORDER: tuple[PrereqStatus, ...] = ("confirmed", "conditional", "unresolved", "unmet")


def current(
    items: Sequence[PrereqExpr], records: Sequence[CourseRecord], index: CourseIndex
) -> tuple[PrereqExpr, ...]:
    """The alternatives a student can still use. A course that has left the catalog is one only
    for a student who has passed it, or when nothing else is left."""

    def usable(node: PrereqExpr) -> bool:
        if isinstance(node, PrereqAll):
            return all(usable(i) for i in node.items)
        if isinstance(node, PrereqAny):
            return any(usable(i) for i in node.items)
        if not isinstance(node, PrereqCourse) or not _gone(node, index):
            return True
        return _judge(node, records, None, index, corequisite=False) != "unmet"

    return tuple(i for i in items if usable(i)) or tuple(items)


def _gone(node: PrereqCourse, index: CourseIndex) -> bool:
    return bool(index.courses) and not index.equivalents(node.course)


def _judge(
    node: PrereqCourse | PrereqRange,
    records: Sequence[CourseRecord],
    term: TermLabel | None,
    index: CourseIndex,
    *,
    corequisite: bool,
) -> PrereqStatus:
    """What the student's own courses say about one named condition."""
    results: list[PrereqStatus] = ["unmet"]
    for record in records:
        if record.superseded or record.status in ("withdrawn", "no_credit"):
            continue
        codes = index.aliases(record.code)
        if isinstance(node, PrereqCourse):
            if node.course not in codes:
                continue
        elif not any(node.range.matches(c) for c in codes if re.fullmatch(COURSE_CODE_PATTERN, c)):
            continue
        if term and record.term:
            taken, target = term_key(record.term), term_key(term)
            if taken > target or (taken == target and not (corequisite or node.concurrent)):
                continue
        if record.status == "in_progress":
            results.append("unresolved" if term and not record.term else "conditional")
        elif record.status == "unresolved":
            results.append("unresolved")
        else:
            grade = meets_minimum(record.grade or "", node.min_grade, record.origin, record.term)
            if grade is None or not record.grade:
                results.append("unresolved")
            elif grade:
                return "confirmed"
    return min(results, key=_ORDER.index)


def evaluate(
    expr: PrereqExpr | None,
    records: Sequence[CourseRecord],
    term: TermLabel | None = None,
    *,
    index: CourseIndex | None = None,
    corequisite: bool = False,
) -> PrereqStatus:
    """Pass planned records as in_progress. Corequisites also permit the target term."""
    catalog = index or CourseIndex()

    def visit(node: PrereqExpr) -> PrereqStatus:
        if isinstance(node, PrereqOther):
            return "unresolved"
        if isinstance(node, PrereqAll | PrereqAny):
            if isinstance(node, PrereqAll):
                return max((visit(i) for i in node.items), key=_ORDER.index)
            return min((visit(i) for i in current(node.items, records, catalog)), key=_ORDER.index)

        found = _judge(node, records, term, catalog, corequisite=corequisite)
        if found == "unmet" and isinstance(node, PrereqCourse) and _gone(node, catalog):
            # Nobody can take it any more, so its rule is for an advisor. But a student who is
            # still taking it has to finish it first, like any other course.
            waits = _judge(node, records, None, catalog, corequisite=False) != "unmet"
            return "unmet" if waits else "unresolved"
        return found

    return visit(expr) if expr else "confirmed"
