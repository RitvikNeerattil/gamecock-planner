"""Catalog equivalence and chronological order used by audit and prerequisites."""

from collections.abc import Iterable
from functools import cached_property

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

    @cached_property
    def companions(self) -> dict[str, frozenset[str]]:
        """Paired lecture or lab codes, in both directions."""
        pairs: dict[str, frozenset[str]] = {}
        for c in self.courses.values():
            if c.companion:
                for a, b in ((c.code, c.companion), (c.companion, c.code)):
                    for code in self.aliases(a):
                        pairs[code] = pairs.get(code, frozenset()) | self.aliases(b)
        return pairs

    def exclusions(self, code: str) -> frozenset[str]:
        """Courses that cannot also earn credit, not counting the course itself."""
        return frozenset(
            alias
            for c in self.equivalents(code)
            for name in c.mutually_exclusive_with
            for alias in self.aliases(name)
        )

    def aliases(self, code: str) -> frozenset[str]:
        return self.groups.get(code, frozenset({code}))

    def equivalents(self, code: str) -> tuple[Course, ...]:
        return tuple(self.courses[k] for k in sorted(self.aliases(code)) if k in self.courses)
