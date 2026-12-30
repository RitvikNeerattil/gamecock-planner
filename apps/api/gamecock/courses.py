"""Catalog equivalence and chronological order used by audit and prerequisites."""

from collections.abc import Iterable, Iterator
from functools import cached_property

from gamecock.domain.base import number_of
from gamecock.domain.catalog import Course
from gamecock.domain.requirements import CourseFilter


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

    def key(self, code: str) -> str:
        """One name for a course and all of its cross-listed codes."""
        return min(self.aliases(code))

    def equivalents(self, code: str) -> tuple[Course, ...]:
        return tuple(self.courses[k] for k in sorted(self.aliases(code)) if k in self.courses)

    def find(self, code: str) -> Course | None:
        """The course printed under this code, or else a cross-listed equivalent."""
        return self.courses.get(code) or next(iter(self.equivalents(code)), None)

    def matching(self, f: CourseFilter, above: int) -> Iterator[Course]:
        """Catalog courses the filter accepts, skipping numbers that earn no degree credit."""
        for c in self.courses.values():
            if (number_of(c.code) or 0) <= above:
                continue
            codes = self.aliases(c.code)
            low, high = c.hours.min, c.hours.max
            if f.bundle_companions and c.companion and c.companion in self.courses:
                other = self.courses[c.companion]
                low += other.hours.min
                high += other.hours.max
                codes = codes | self.aliases(other.code)
            outcomes = frozenset(
                x.outcome for code in codes if code in self.courses for x in self.courses[code].core
            )
            hours = max(low, f.course_hours.min) if f.course_hours else low
            if hours <= high and f.matches(codes, hours=hours, outcomes=outcomes):
                yield c
