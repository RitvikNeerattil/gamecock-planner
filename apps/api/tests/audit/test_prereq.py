import pytest

from gamecock.courses import CourseIndex
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqOther,
    PrereqRange,
)
from gamecock.domain.requirements import SubjectRange
from gamecock.prereq.evaluate import evaluate

from .fixtures import A, B, C, course, record


@pytest.mark.parametrize(
    ("term", "concurrent", "expected"),
    [
        ("Fall 2025", False, "conditional"),
        ("Spring 2026", False, "unmet"),
        ("Spring 2026", True, "conditional"),
        ("Summer 2026", True, "unmet"),
        (None, False, "unresolved"),
    ],
)
def test_temporal_order(term, concurrent, expected):
    records = [record(A, status="in_progress", grade=None, term=term)]
    assert (
        evaluate(PrereqCourse(course=A, concurrent=concurrent), records, "Spring 2026") == expected
    )


def test_structured_and_unstructured():
    one = PrereqCourse(course=B, min_grade="C")
    either = PrereqAny(items=(one, PrereqOther(text="Permission")))
    both = PrereqAll(items=(one, PrereqOther(text="Permission")))
    index = CourseIndex([course(A, cross_listed=[B]), course(B, cross_listed=[C])])
    assert evaluate(either, [record(C)], index=index) == "confirmed"
    assert evaluate(either, []) == "unresolved"
    assert evaluate(both, []) == "unmet"
    assert evaluate(both, [record(B)]) == "unresolved"
    assert evaluate(one, [record(B, grade="S")]) == "unresolved"
    assert evaluate(one, [record(B, grade="D")]) == "unmet"
    assert evaluate(None, []) == "confirmed"


def test_range_and_corequisite():
    expr = PrereqRange(range=SubjectRange(subject="DEMO", min_number=201))
    records = [record("DEMO 1XX"), record(A, term="Fall 2026")]
    assert evaluate(expr, records, "Fall 2026") == "unmet"
    assert evaluate(expr, records, "Fall 2026", corequisite=True) == "confirmed"
