"""What the student can take next, using the shared prerequisite evaluator."""

from collections.abc import Container, Iterable, Mapping, Sequence

from gamecock.courses import CourseIndex
from gamecock.domain.catalog import Course
from gamecock.domain.grades import MinGrade, earns_credit, meets_minimum
from gamecock.domain.prerequisites import (
    PrereqCourse,
    PrereqExpr,
    PrereqRange,
    iter_prereq_courses,
    iter_prereq_nodes,
)
from gamecock.domain.results import PrereqStatus
from gamecock.domain.student import CourseRecord
from gamecock.prereq.evaluate import evaluate

# The graph asks about one term after everything on the transcript.
_NOW, _NEXT = "Spring 2099", "Fall 2099"


def counted(records: Iterable[CourseRecord]) -> list[CourseRecord]:
    """Records that show the student has, is taking or may have the course."""
    return [
        r
        for r in records
        if not r.superseded
        and r.status not in ("withdrawn", "no_credit")
        and not (
            r.status == "completed" and r.grade and not earns_credit(r.grade, r.origin, r.term)
        )
    ]


class Eligibility:
    """Courses are identified by ``index.key``, so cross-listed codes are one course."""

    def __init__(self, index: CourseIndex, records: Iterable[CourseRecord]) -> None:
        self.index = index
        self.records = [
            r.model_copy(update={"term": _NOW}) if r.status == "in_progress" else r for r in records
        ]
        self.taken: dict[str, list[CourseRecord]] = {}
        for r in self.records:
            self.taken.setdefault(index.key(r.code), []).append(r)
        self.levels: dict[str, PrereqStatus] = {}

    def standing(self, key: str, minimum: MinGrade | None) -> PrereqStatus:
        """Whether the student already has this course. ``unmet`` means it is still to take."""
        found = self.taken.get(key, ())
        grades = [
            meets_minimum(r.grade, minimum, r.origin, r.term) if r.grade else None
            for r in found
            if r.status == "completed"
        ]
        if True in grades:
            return "confirmed"
        if any(r.status == "in_progress" for r in found):
            return "conditional"
        if None in grades or any(r.status == "unresolved" for r in found):
            return "unresolved"
        return "unmet"

    def own(self, expr: PrereqExpr | None, corequisite: bool = False) -> PrereqStatus:
        """A condition judged on the student's records alone."""
        return self._evaluate(expr, corequisite, ())

    def solve(self, courses: Mapping[str, Course | None], disputed: Container[str]) -> None:
        """Set a level for every course, as if it were still to take.

        ``disputed`` holds courses whose printed prerequisite cannot be trusted to block anyone.

        A course may count for another in the same term where the bulletin allows it, but never
        at a better level than its own. So every course starts as eligible and is lowered until
        nothing changes. A lecture and lab that need each other therefore stay eligible.
        """
        printed = dict(courses)
        partners: dict[str, list[str]] = {}
        waiting = sorted(printed)
        while waiting:
            key = waiting.pop()
            if key in partners:
                continue
            partners[key] = _same_term(self.index, printed.setdefault(key, self.index.find(key)))
            waiting += partners[key]
        self.levels = dict.fromkeys(sorted(printed), "confirmed")
        changed = True
        while changed:
            changed = False
            for key, course in printed.items():
                level: PrereqStatus = "unresolved"
                if course is not None:
                    planned = self._planned(partners[key])
                    before = self._evaluate(course.prerequisites, False, planned)
                    if before == "unmet" and key in disputed:
                        before = "unresolved"
                    level = worst(before, self._evaluate(course.corequisites, True, planned))
                changed |= level != self.levels[key]
                self.levels[key] = level

    def _planned(self, keys: Iterable[str]) -> list[CourseRecord]:
        shapes = {
            "confirmed": {"status": "completed", "grade": "A"},
            "conditional": {"status": "in_progress"},
            "unresolved": {"status": "unresolved"},
        }
        return [
            CourseRecord.model_validate(
                {"id": f"planned-{key}", "code": key, "hours": 0, "term": _NEXT}
                | shapes[self.levels[key]]
            )
            for key in keys
            if self.levels[key] != "unmet"
            # A course in progress has its own record, and planning it again would hide the risk.
            and self.standing(key, None) in ("confirmed", "unmet")
        ]

    def _evaluate(
        self, expr: PrereqExpr | None, corequisite: bool, planned: Sequence[CourseRecord]
    ) -> PrereqStatus:
        conditions = tuple(iter_prereq_nodes(expr))
        if any(isinstance(c, PrereqRange) for c in conditions):
            relevant = self.records
        else:
            keys = {self.index.key(c.course) for c in conditions if isinstance(c, PrereqCourse)}
            relevant = [r for k in sorted(keys) for r in self.taken.get(k, ())]
        return evaluate(
            expr, [*relevant, *planned], _NEXT, index=self.index, corequisite=corequisite
        )


def _same_term(index: CourseIndex, course: Course | None) -> list[str]:
    """Courses the bulletin lets the student take together with this one."""
    if course is None:
        return []
    found = [c for c in iter_prereq_courses(course.prerequisites) if c.concurrent]
    found += iter_prereq_courses(course.corequisites)
    return sorted({index.key(c.course) for c in found})


def worst(*levels: PrereqStatus) -> PrereqStatus:
    order: tuple[PrereqStatus, ...] = ("confirmed", "conditional", "unresolved", "unmet")
    return max(levels, key=order.index)
