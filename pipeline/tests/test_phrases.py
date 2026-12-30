import pytest
from helpers import course, hours

from pipeline.phrases import (
    Quantity,
    counted_range,
    course_range,
    language_levels,
    must_include,
    prose,
    selection,
    shared_components,
    without_asides,
)
from pipeline.reference import approved_list

SUBJECTS = {"statistics": "STAT", "computer science": "CSCE"}


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Select two of the following:", Quantity(2, 2, True)),
        ("Select one of the following", Quantity(1, 1, True)),
        ("Choose 6-9 hours from the following:", Quantity(6, 9, False)),
        (
            "Select 12 hours from the following (no more than 3 from BMEN 499):",
            Quantity(12, 12, False),
        ),
        ("Select at least three courses from the following:", Quantity(3, 3, True)),
        ("Science Elective (select one):", Quantity(1, 1, True)),
        ("Laboratory Courses (select 2 hours):", Quantity(2, 2, False)),
        ("Select up to two of the following:", None),
        ("Select two courses, each from a different area:", None),
        ("Introduction to selection theory", None),
    ],
)
def test_selection(label, expected):
    assert selection(label) == expected


def test_printed_hours_win_over_a_count_of_lectures():
    assert selection("Select two 3 credit lectures with labs", hours(8)) == Quantity(8, 8, False)


def test_remarks_leave_the_choice_but_are_not_lost():
    clean, remarks = without_asides("Select 12 hours from the following (no more than 3 from X):")
    assert clean == "Select 12 hours from the following:"
    assert remarks == ("no more than 3 from X",)
    assert without_asides("Electives (select 6 hours):")[1] == ()


def span(found):
    return [(r.subject, r.min_number, r.max_number) for r in found.ranges]


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("BIOL 300 or higher", [("BIOL", 300, 999)]),
        ("300-500 level ENGL courses", [("ENGL", 300, 599)]),
        ("MATH 500-level courses", [("MATH", 500, 599)]),
        ("any PHIL course", [("PHIL", 101, 999)]),
        ("statistics courses numbered 500 or above", [("STAT", 500, 999)]),
    ],
)
def test_course_ranges(label, expected):
    assert span(course_range(label, SUBJECTS)) == expected


def test_a_range_is_read_whole_or_not_at_all():
    assert course_range("BIOL 300 or higher excluding BIOL 399", {}).exclude_courses == (
        "BIOL 399",
    )
    assert course_range("BIOL 300 or higher with a laboratory", {}) is None
    assert course_range("300 level or higher", {}) is None


def test_a_range_with_an_amount():
    label = "Select four courses (at least 12 hours) from EMCH 300 and above"
    amount, found = counted_range(label, {})
    assert (amount, span(found)) == (Quantity(4, 4, True), [("EMCH", 300, 999)])
    amount, found = counted_range("One additional course from AFAM 300 or higher", {})
    assert (amount, span(found)) == (Quantity(1, 1, True), [("AFAM", 300, 999)])
    # 300 is a level here, and not an amount.
    assert counted_range("300-500 level ENGL courses", {})[0] is None


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        ("We recommend that students take MATH 141.", "nothing"),
        ("Contact the department for more information.", "nothing"),
        ("Students may substitute another course with permission.", "permission"),
        ("No more than 6 hours may be taken at the 300 level.", "rule"),
        ("Students must complete 9 hours at the 500 level.", "rule"),
        ("Something about 12 credits nobody planned for.", "rule"),
    ],
)
def test_prose_keeps_every_rule(sentence, expected):
    assert prose(sentence) == expected


def test_sharing_sentences():
    no_core = "Courses used for the Carolina Core may not be applied to the minor."
    assert shared_components(no_core, "minor") == {"carolina_core"}
    both = "No course may satisfy both the major and the minor."
    assert shared_components(both, "minor") == {"major"}
    assert (
        shared_components(
            "Courses in the major may not count for the minor unless approved.", "minor"
        )
        is None
    )


def test_a_limit_beside_a_recommendation_is_still_a_limit():
    # Seen in Psychology.
    assert prose("A maximum of 6 hours of research may apply and is recommended.") == "rule"
    assert prose("Two semesters of research are recommended.") == "nothing"


def test_small_phrases():
    listed = "Students must include at least one of the following courses: ARTS 310, ARTS 311."
    assert must_include(listed) == (1, ("ARTS 310", "ARTS 311"))
    # Seen in Criminology and Criminal Justice.
    listed = (
        "One of the following courses must be taken as part of the major in order to fulfill the "
        "Carolina Core Integrative course requirement: CRJU 426, CRJU 430, or CRJU 551."
    )
    assert must_include(listed) == (1, ("CRJU 426", "CRJU 430", "CRJU 551"))
    assert language_levels("Proficiency in one foreign language at the 121 or 122 level") == (
        121,
        122,
    )
    assert language_levels("MATH 122") == ()


GEOGRAPHY = {c.code: c for c in (course("GEOG 201", 1), course("GEOG 210", 3))}


class TestApprovedLists:
    def test_lines(self):
        found = approved_list(
            ["CRJU (excluding CRJU 202)", "GLST (GLST 220, GLST 308 only)", "ANTH 101", "HIST"],
            GEOGRAPHY,
        )
        assert found.courses == ("ANTH 101", "GLST 220", "GLST 308")
        assert [r.subject for r in found.ranges] == ["CRJU", "HIST"]
        assert found.exclude_courses == ("CRJU 202",)

    def test_levels_and_small_courses_can_be_excluded(self):
        found = approved_list(["GEOG (excluding one-hour courses and 500-level)"], GEOGRAPHY)
        assert found.exclude_courses == ("GEOG 201",)
        assert [(r.subject, r.min_number, r.max_number) for r in found.exclude_ranges] == [
            ("GEOG", 500, 599)
        ]

    def test_pending_courses_are_not_promised(self):
        assert approved_list(["ANTH 101", "ANTH 102 (pending content)"], {}).courses == (
            "ANTH 101",
        )

    @pytest.mark.parametrize("line", ["GLST (with approval)", "Any suitable course"])
    def test_an_unknown_line_stops_the_build(self, line):
        with pytest.raises(ValueError, match="Unreadable"):
            approved_list([line], {})
