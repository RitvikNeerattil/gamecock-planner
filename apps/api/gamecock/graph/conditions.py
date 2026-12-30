"""Printed conditions as groups of alternatives: every group must be met, by any one member."""

from collections.abc import Sequence

from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    PrereqRange,
)

type Condition = PrereqCourse | PrereqRange | PrereqOther
type Clause = tuple[Condition, ...]

# The largest printed condition gives 8 groups. "(A and B) or (C and D)" multiplies them.
MAX_CLAUSES = 32


def clauses(expr: PrereqExpr | None) -> tuple[Clause, ...] | None:
    """Rewrite as an "and" of "or" groups, or None when that takes too many groups."""
    if expr is None:
        return ()
    if isinstance(expr, PrereqAll):
        found: list[Clause] = []
        for item in expr.items:
            part = clauses(item)
            if part is None:
                return None
            found += part
    elif isinstance(expr, PrereqAny):
        found = [()]
        for item in expr.items:
            part = clauses(item)
            if part is None or len(found) * len(part) > MAX_CLAUSES:
                return None
            found = [tuple(dict.fromkeys(a + b)) for a in found for b in part]
    else:
        return ((expr,),)
    # Meeting a group also meets every group that contains it.
    sets = [frozenset(c) for c in found]
    kept = {s: c for s, c in zip(sets, found, strict=True) if not any(other < s for other in sets)}
    return tuple(kept.values()) if len(kept) <= MAX_CLAUSES else None


def describe(expr: PrereqExpr) -> str:
    match expr:
        case PrereqCourse(course=course):
            return course + _limits(expr)
        case PrereqRange(range=span):
            subject = f"{span.subject} " if span.subject else ""
            end = " or higher" if span.max_number == 999 else f" to {span.max_number}"
            return f"any {subject}course numbered {span.min_number}{end}{_limits(expr)}"
        case PrereqOther(text=text):
            return text
        case PrereqAll(items=items):
            return _join(items, " and ", PrereqAny)
        case PrereqAny(items=items):
            return _join(items, " or ", PrereqAll)


def _limits(condition: PrereqCourse | PrereqRange) -> str:
    limits = [f"{condition.min_grade} or better"] if condition.min_grade else []
    limits += ["same term allowed"] if condition.concurrent else []
    return f" ({', '.join(limits)})" if limits else ""


def _join(items: Sequence[PrereqExpr], word: str, other: type[PrereqAll] | type[PrereqAny]) -> str:
    return word.join(
        f"({describe(i)})" if isinstance(i, other) and len(i.items) > 1 else describe(i)
        for i in items
    )
