"""Find where a program's official major map contradicts a printed prerequisite.

The bulletin and the map are both official. When the map schedules a course before anything that
meets its printed prerequisite, we cannot tell which one is wrong. So nobody is told they are
blocked: the graph and the planner treat that prerequisite as ``unresolved``, not ``unmet``.
"""

from gamecock.courses import CourseIndex
from gamecock.domain.catalog import Program
from gamecock.domain.student import CourseRecord, TermLabel
from gamecock.prereq.evaluate import evaluate

MAP_CONFLICT_NOTE = (
    "The official major map schedules this course without its printed prerequisite. "
    "Check with your advisor."
)


def map_conflicts(program: Program, index: CourseIndex) -> frozenset[str]:
    """Courses, with their cross-listed codes, whose printed prerequisite the map does not meet.

    Mapped courses count as passed with a high grade, and same-term courses count only where the
    bulletin allows it. Courses that share a map item are alternatives, so they never meet each
    other's prerequisites. Placeholders name no course and meet nothing.
    """
    placed = [
        (term.index, slot, code)
        for term in program.major_map
        for slot, item in enumerate(term.items)
        for code in item.courses
    ]
    conflicts: set[str] = set()
    for term, slot, code in placed:
        course = index.find(code)
        if course is None or course.prerequisites is None:
            continue
        others = [
            CourseRecord(id=str(n), code=c, hours=0, grade="A", term=_label(t), status="completed")
            for n, (t, s, c) in enumerate(placed)
            if (t, s) != (term, slot)
        ]
        if evaluate(course.prerequisites, others, _label(term), index=index) == "unmet":
            conflicts |= index.aliases(code)
    return frozenset(conflicts)


def _label(map_term: int) -> TermLabel:
    """Any increasing real terms will do, because only their order matters."""
    return f"Fall {2000 + map_term}"
