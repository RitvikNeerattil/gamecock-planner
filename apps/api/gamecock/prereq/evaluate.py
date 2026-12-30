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
)
from gamecock.domain.results import PrereqStatus
from gamecock.domain.student import CourseRecord, TermLabel

_ORDER: tuple[PrereqStatus, ...] = ("confirmed", "conditional", "unresolved", "unmet")


def current(
    items: Sequence[PrereqExpr], records: Sequence[CourseRecord], index: CourseIndex
) -> tuple[PrereqExpr, ...]:
    """The alternatives a student can still use. A course that has left the catalog is one only
    for a student who has it, or when the bulletin names nothing else."""
    left = tuple(i for i in items if not (isinstance(i, PrereqCourse) and _gone(i, index)))
    had = {c for r in records for c in index.aliases(r.code)}
    kept = tuple(i for i in items if i in left or (isinstance(i, PrereqCourse) and i.course in had))
    return kept if left else tuple(items)


def _gone(node: PrereqCourse, index: CourseIndex) -> bool:
    return bool(index.courses) and not index.equivalents(node.course)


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

        # Nobody can take a course that has left the catalog, so its rule is for an advisor.
        gone = isinstance(node, PrereqCourse) and _gone(node, catalog)
        results: list[PrereqStatus] = ["unresolved" if gone else "unmet"]
        for record in records:
            if record.superseded or record.status in ("withdrawn", "no_credit"):
                continue
            codes = catalog.aliases(record.code)
            if isinstance(node, PrereqCourse):
                if node.course not in codes:
                    continue
            elif not any(
                node.range.matches(c) for c in codes if re.fullmatch(COURSE_CODE_PATTERN, c)
            ):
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
                grade = meets_minimum(
                    record.grade or "", node.min_grade, record.origin, record.term
                )
                if grade is None or not record.grade:
                    results.append("unresolved")
                elif grade:
                    return "confirmed"
        return min(results, key=_ORDER.index)

    return visit(expr) if expr else "confirmed"
