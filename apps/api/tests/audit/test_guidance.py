import pytest

from gamecock.audit.guidance import describe
from gamecock.domain.requirements import CourseFilter, SubjectRange


def numbered(low: int, high: int, subject: str | None = None) -> SubjectRange:
    return SubjectRange(subject=subject, min_number=low, max_number=high)


@pytest.mark.parametrize(
    ("ranges", "text"),
    [
        ((numbered(121, 121),), "GFL courses numbered 121"),
        ((numbered(121, 122),), "GFL courses numbered 121 to 122"),
        ((numbered(300, 999),), "GFL courses numbered 300 or higher"),
        ((numbered(121, 121, "SPAN"),), "GFL and SPAN 121"),
    ],
)
def test_an_outcome_within_a_number_range_reads_as_one_condition(ranges, text):
    assert describe(CourseFilter(outcomes=("GFL",), ranges=ranges, match="all")) == text


def test_alternatives_stay_separate():
    either = CourseFilter(outcomes=("GFL",), ranges=(numbered(500, 999, "DEMO"),))
    assert describe(either) == "GFL or DEMO 500 or higher"
    assert (
        describe(CourseFilter(ranges=(numbered(101, 999),))) == "any course numbered 101 or higher"
    )
