"""How one program page becomes a requirement tree. Every page here is made up."""

import pytest
from helpers import hours, page, shape, table

from pipeline.phrases import Reference
from pipeline.programs import named_courses, parse_program

REFERENCE = Reference(
    subjects={"statistics": "STAT"},
    hours={
        code: hours(3)
        for code in ("MATH 141", "MATH 142", "MATH 241", "MATH 300", "MATH 344", "STAT 509")
    }
    | {"CHEM 111": hours(3), "CHEM 111L": hours(1)},
)


def parse(body, **options):
    return parse_program(page(body, **options), year="2026-2027", reference=REFERENCE)[0]


def shapes(body, **options):
    return [shape(root) for root in parse(body, **options).requirements]


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        ("MATH 141 | 3\nSTAT 509 | 3\nor STAT 511 |", "MATH 141, 1 of (STAT 509 | STAT 511)"),
        ("CHEM 111 & 111L | 4", "all(CHEM 111, CHEM 111L)"),
        (
            "Select two of the following: | 6\n> MATH 141\n> MATH 142\n> MATH 241",
            "2 of (MATH 141 | MATH 142 | MATH 241)",
        ),
        (
            "Laboratory courses (select 2 hours): | 2\n> CHEM 111L\n> CHEM 112L\n> CHEM 333L",
            "2h of [CHEM 111L, CHEM 112L, CHEM 333L]",
        ),
        (
            "MATH 141 | 3\nMATH 142 | 3\nor |\nMATH 241 | 3\nMATH 300 | 3",
            "1 of (all(MATH 141, MATH 142) | all(MATH 241, MATH 300))",
        ),
        (
            "MATH 141 | 3\nA course arranged with the department | 3",
            "MATH 141, ask(A course arranged with the department)",
        ),
    ],
)
def test_rows(rows, expected):
    assert shapes(f"## Major Requirements\n{rows}") == [f"all({expected})"]


def test_a_choice_with_its_own_range_does_not_take_the_rows_after_it():
    # Seen in the Latin and French concentrations, which require the course printed below.
    rows = "> Select 6 hours from MATH 300 or above |\n> MATH 141 |"
    assert shapes(f"## Major Requirements (9 hours)\n{rows}") == [
        "all(6h of [MATH 300-999], MATH 141)"
    ]


def test_an_opening_sentence_is_not_a_choice():
    rows = "> In order to select this path a student needs a GPA of 2.5 |\n> MATH 141 |"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(MATH 141, ask(GPA minimum))"]


def test_a_small_band_ends_when_its_hours_are_filled():
    # Seen in Civil Engineering, where nothing else marks the end of the band.
    body = """
        ## 3. Program Requirements (9 hours)
        Math Elective (3 hours): |
        MATH 141 | 3
        or MATH 142 |
        Science Elective (select one): | 3
        > MATH 241
        > MATH 300
    """
    band, choice = "all(1 of (MATH 141 | MATH 142))", "1 of (MATH 241 | MATH 300)"
    assert shapes(body) == [f"all({band}, {choice})"]


def test_a_list_longer_than_its_printed_hours_is_a_choice():
    rows = "Research course | 3\n> MATH 241\n> MATH 300"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(3h of [MATH 241, MATH 300])"]


def test_a_list_of_courses_that_do_not_count_is_never_a_choice():
    rows = (
        "Any course. Courses that cannot be used include: | 6\n> MATH 141\n> MATH 142\n> MATH 241"
    )
    (found,) = shapes(f"## Major Requirements\n{rows}")
    assert found.startswith("all(ask(")
    assert "MATH" not in found


class TestPublishedHours:
    def test_a_long_list_becomes_a_pool(self):
        rows = "\n".join(f"{code} | 3" for code in ("MATH 141", "MATH 142", "MATH 241", "MATH 300"))
        assert shapes(f"## Major Requirements (6 hours)\n{rows}") == [
            "all(6h of [MATH 141, MATH 142, MATH 241, MATH 300])"
        ]

    def test_a_course_too_many_is_shown_with_a_warning(self):
        rows = "MATH 141 | 3\nMATH 142 | 3\nMATH 241 | 3"
        assert shapes(f"## Major Requirements (6 hours)\n{rows}") == [
            "all(MATH 141, MATH 142, MATH 241, ask(Hours do not add up))"
        ]

    def test_missing_hours_are_named(self):
        root = parse("## Major Requirements (9 hours)\nMATH 141 | 3\nMATH 142 | 3").requirements[0]
        assert shape(root) == "all(MATH 141, MATH 142, ask(Hours not listed))"
        assert root.children[-1].hours == hours(3)


class TestConcentrations:
    BASE = "## Major Requirements ({}) \nMATH 141 | 3\nMATH 142 | 3\n"

    def test_one_that_fills_the_whole_major_replaces_it(self):
        # Seen in Physics and Theatre. The page says "optional", but both do not fit.
        body = self.BASE.format("6-12 hours") + (
            "# Data Concentration (12 hours) Optional\n"
            "> MATH 141\n> MATH 241\n> MATH 300\n> MATH 344"
        )
        general, data = "MATH 141, MATH 142", "MATH 141, MATH 241, MATH 300, MATH 344"
        assert shapes(body) == [f"all(1 of (all({general}) | all({data})))"]
        choice = parse(body).requirements[0].children[0]
        assert [c.label for c in choice.children] == ["General major", "Data Concentration"]

    def test_one_that_fits_beside_the_major_stays_optional(self):
        body = self.BASE.format("6-12 hours") + (
            "# Data Concentration (6 hours) Optional\n> MATH 241\n> MATH 300"
        )
        assert shapes(body) == ["all(MATH 141, MATH 142, optional all(MATH 241, MATH 300))"]

    def test_the_hours_show_that_one_of_several_is_needed(self):
        body = """
            ## Major Requirements (6 hours)
            MATH 141 | 3
            # Data Concentration (3 hours)
            MATH 142 | 3
            # Theory Concentration (3 hours)
            MATH 241 | 3
        """
        assert shapes(body) == ["all(MATH 141, 1 of (all(MATH 142) | all(MATH 241)))"]


def test_core_areas_keep_their_name_for_overlays():
    root = parse(
        """
        ## 1. Carolina Core (9 hours)
        # CMW - Effective, Engaged, and Persuasive Communication: Written
        ENGL 101 | 3
        ENGL 102 | 3
        # INF - Information Literacy
        CC-INF course(s) | 0-3
        """
    ).requirements[0]
    assert root.component == "carolina_core"
    assert [area.core_area for area in root.children] == ["CMW", "INF"]
    assert shape(root) == "all(all(ENGL 101, ENGL 102), all(1 of [CC-INF]))"


def test_grades_for_a_block_and_for_a_whole_minor():
    rows = "All courses must be passed with a grade of C or better |\nMATH 141 | 3"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(MATH 141)>=C"]
    body = "<p>All courses in the minor must be passed with a grade of C or better.</p>"
    found = parse(body + table("## Required\nMATH 141 | 18"), title="Demo Minor", total="18")
    assert (found.kind, found.requirements[0].min_grade) == ("minor", "C")


def test_the_page_must_be_a_program_with_a_total():
    with pytest.raises(ValueError, match="Certificates"):
        parse("## Requirements\nMATH 141 | 3", title="Demo, Certificate")
    with pytest.raises(ValueError, match="Missing published program total"):
        parse("## Requirements\nMATH 141 | 3", total="some")


def test_named_courses_include_those_in_unread_rules():
    found = named_courses(page("## Major Requirements\nMATH 141 or 142 with approval | 3"))
    assert found == {"MATH 141", "MATH 142"}
