"""Catalog equivalence and chronological order used by audit and prerequisites."""

from collections.abc import Iterable

from gamecock.domain.catalog import Course


def term_key(term: str) -> tuple[int, int]:
    season, year = term.split()
    return int(year), ("Spring", "Summer", "Fall").index(season)


class CourseIndex:
    """Cross-listings are symmetric and transitive, even in a one-sided catalog."""

    def __init__(self, courses: Iterable[Course] = ()) -> None:
        self.courses = {c.code: c for c in sorted(courses, key=lambda c: c.code)}
        groups: dict[str, frozenset[str]] = {}
        for c in self.courses.values():
            names = {c.code, *c.cross_listed}
            group = frozenset(names).union(*(groups.get(k, ()) for k in names))
            for name in group:
                groups[name] = group
        self.groups = groups

    def aliases(self, code: str) -> frozenset[str]:
        return self.groups.get(code, frozenset({code}))

    def equivalents(self, code: str) -> tuple[Course, ...]:
        return tuple(self.courses[k] for k in sorted(self.aliases(code)) if k in self.courses)

    def find(self, code: str) -> Course | None:
        """The course printed under this code, or else a cross-listed equivalent."""
        return self.courses.get(code) or next(iter(self.equivalents(code)), None)
