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


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ([], "unmet"),
        ([record(C, grade="F", status="no_credit")], "unmet"),
        ([record(C, grade="W", status="withdrawn")], "unmet"),
        ([record(C, grade="D")], "unmet"),
        ([record(C, grade="B")], "confirmed"),
    ],
)
@pytest.mark.parametrize("nested", [False, True])
def test_a_course_that_left_the_catalog_is_no_way_around_one_that_exists(records, expected, nested):
    index = CourseIndex([course(A), course(B)])
    old = PrereqCourse(course=C, min_grade="C")
    records = [*records, record(A)] if nested else records
    way = PrereqAll(items=(old, PrereqCourse(course=A))) if nested else old
    rule = PrereqAny(items=(PrereqCourse(course=B), way))
    assert evaluate(rule, records, index=index) == expected
    # With no other course to take, an advisor has to say what replaces it.
    assert evaluate(old, [], index=index) == "unresolved"


def test_range_and_corequisite():
    expr = PrereqRange(range=SubjectRange(subject="DEMO", min_number=201))
    records = [record("DEMO 1XX"), record(A, term="Fall 2026")]
    assert evaluate(expr, records, "Fall 2026") == "unmet"
    assert evaluate(expr, records, "Fall 2026", corequisite=True) == "confirmed"
