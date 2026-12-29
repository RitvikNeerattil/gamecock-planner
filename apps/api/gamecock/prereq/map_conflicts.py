"""Where a program's official map and a printed prerequisite disagree."""

from gamecock.courses import CourseIndex
from gamecock.domain.catalog import Program
from gamecock.domain.student import CourseRecord
from gamecock.prereq.evaluate import evaluate


def map_conflicts(program: Program, index: CourseIndex) -> frozenset[str]:
    """Courses the map schedules although the map's own courses do not meet the prerequisite.

    The University publishes both, so neither proves the student is blocked. Callers treat such
    a prerequisite as unresolved instead of unmet.
    """
    # Any real years work: only the order of the terms matters.
    label = {
        t.index: f"{'Fall' if t.index % 2 else 'Spring'} {2030 + t.index // 2}"
        for t in program.major_map
    }
    records = [
        CourseRecord(
            id=f"map-{t.index}-{i}-{code}",
            code=code,
            hours=item.hours.min,
            term=label[t.index],
            status="in_progress",
        )
        for t in program.major_map
        for i, item in enumerate(t.items)
        for code in item.courses
    ]
    return frozenset(
        r.code
        for r in records
        for c in index.equivalents(r.code)
        if evaluate(c.prerequisites, records, r.term, index=index) == "unmet"
    )
