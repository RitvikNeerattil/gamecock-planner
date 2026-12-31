"""How one program page becomes a requirement tree. Every page here is made up."""

from dataclasses import replace

import pytest
from helpers import hours, page, shape, table

from pipeline.phrases import Reference
from pipeline.programs import HEADING, named_courses, parse_program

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


def test_a_short_list_that_must_be_repeated_is_for_an_advisor():
    # Seen in Dance: four hours of three performance courses with one hour each.
    rows = "> Select 4 hours from the following: |\n> CHEM 111L\n> MATH 141"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(4h of [CHEM 111L, MATH 141])"]
    rows = "> Select 5 hours from the following: |\n> CHEM 111L\n> MATH 141"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(ask(Course options))"]


def test_techniques_counted_in_semesters_stand_side_by_side():
    # Seen in Dance, where the first technique took in all the rows below it.
    rows = """> Ballet: 1 semester (3 credits) |
    > MATH 141 |
    > Modern: 2 semesters |
    > MATH 142 |
    > Company |
    > MATH 241 |"""
    (major,) = parse(f"## Major Requirements\n{rows}").requirements
    ballet, modern, *after = major.children
    assert [shape(ballet), shape(modern)] == ["all(MATH 141)", "all(MATH 142, ask(More semesters))"]
    assert "MATH 241" in [shape(node) for node in after]


def test_hours_as_follows_introduce_the_courses():
    # Seen in the Russian minor, where the first courses are all required.
    rows = "Eighteen credit hours above Russian 122 as follows: |\nMATH 141 | 3\nMATH 142 | 3"
    assert shapes(f"## Major Requirements\n{rows}") == ["all(MATH 141, MATH 142)"]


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


class TestLimitsOfOneRow:
    """A rule printed beside one course is about that course, and it is never dropped."""

    def test_a_grade_in_a_footnote_stays_with_its_row(self):
        # Seen on seven engineering pages, where only ENGL 101 carries the mark.
        rows = table("## Major Requirements\nMATH 141 | 3\nMATH 142 | 3").replace(
            ">MATH 141</td>", ">MATH 141<sup>1</sup></td>"
        )
        notes = "<dl class='sc_footnotes'><dt>1</dt><dd>Must be passed with a grade of C or higher."
        assert shapes(f"{rows}{notes}</dd></dl>") == ["all(MATH 141>=C, MATH 142)"]

    def test_a_course_or_a_later_one(self):
        rows = table("## Major Requirements\nSTAT 509 | 3").replace(
            "<td>Title</td>", "<td>Statistics (or higher except STAT 511)</td>"
        )
        assert shapes(rows) == ["all(1 of [STAT 509-999, not STAT 511])"]

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Convocation (two semesters are required)", "MATH 141, ask(Condition on MATH 141)"),
            ("Ecology (cannot be used with CHEM 111)", "MATH 141, ask(Condition on MATH 141)"),
            ("Seminar (transfer students are not required to take this course)",
             "1 of (MATH 141 | ask(Transfer student))"),
            ("The Young Child (3-8 years)", "MATH 141"),
        ],
    )  # fmt: skip
    def test_words_beside_a_course(self, title, expected):
        rows = table("## Major Requirements\nMATH 141 | 3").replace("Title", title)
        assert shapes(rows) == [f"all({expected})"]

    def test_a_course_that_a_minor_does_not_accept(self):
        rows = table("## Electives\nSTAT 500 or above | 15")
        body = f"{rows}<p>STAT 509 may not be applied to the minor.</p>"
        assert shapes(body, title="Demo Studies Minor", total="15") == [
            "all(15h of [STAT 500-999, not STAT 509])"
        ]


def test_a_choice_does_not_take_a_rule_with_its_own_hours():
    # Seen in Communication, which asks for two courses in Analytical Reasoning.
    rows = """
        ## Major Requirements
        Select 3 hours of MATH 300 or above | 3
        While any course is accepted, one of the following is recommended: | 3
        > MATH 141
        > MATH 142
    """
    (root,) = parse(rows).requirements
    assert [child.hours for child in root.children] == [hours(3), hours(3)]


def test_a_second_major_does_not_hide_the_courses_after_it():
    # Seen in Management, whose Entrepreneurship concentration requires four courses.
    rows = """
        ## Major Requirements
        # Data Concentration (18-21 hours)
        > Second Major (15-18 hours): |
        > MATH 141 |
    """
    assert shapes(rows) == ["all(all(ask(Second Major), MATH 141))"]


def test_a_heading_core_rule_is_read_once():
    # Seen in the education majors, which explain the language rule above the list.
    body = """
        <h3>1. Carolina Core Requirements (31-43 hours)</h3>
        <h4>GFL - Global Citizenship: Foreign Language (0-6 hours)</h4>
        <p>To meet the GFL requirement, students complete the Carolina Core approved courses in
        Foreign Language (GFL) or achieve a score of 2 on a placement test.</p>
        <ul><li>CC-GFL courses</li></ul>
    """
    reference = replace(REFERENCE, languages={110: ("FREN 110",)})
    program = parse_program(page(body), year="2026-2027", reference=reference)[0]
    assert shape(program.requirements[0]).count("Language placement") == 1


def test_a_range_of_hours_can_fill_the_block():
    rows = "MATH 141 | 3\nSelect 3-6 hours from the following: | 3-6\n> MATH 142\n> MATH 241"
    (found,) = shapes(f"## Major Requirements (9 hours)\n{rows}")
    assert "Hours not listed" not in found


def test_places_for_specializations_are_not_choices():
    heads = "".join(
        f"<h4>{name} (6 hours)</h4>{content}"
        for name, content in (
            ("Specialization A", "<p>Any area below.</p>"),
            ("Specialization B", "<p>Another area below.</p>"),
            ("English Specialization", table("MATH 141 | 3\nMATH 142 | 3")),
            ("Science Specialization", table("MATH 241 | 3\nMATH 300 | 3")),
            ("History Specialization", table("MATH 344 | 3\nSTAT 509 | 3")),
        )
    )
    body = f"<h2>4. Major Requirements (12 hours)</h2><h3>Concentrations (12 hours)</h3>{heads}"
    assert shapes(body) == [
        "all(all(2 of (all(MATH 141, MATH 142) | all(MATH 241, MATH 300) | "
        "all(MATH 344, STAT 509))))"
    ]


def test_accelerated_paths_do_not_replace_a_major_of_ones_own():
    # Seen in the Honors College degree that students design with an advisor.
    body = f"""
        <h3>4. Major Requirements (24-78 hours)</h3>
        <p>Major courses typically show depth in two disciplines.</p>
        <h4>Law Concentration (24-78 hours)</h4>{table("MATH 141 | 3")}
        <h4>Medicine Concentration (24-78 hours)</h4>{table("MATH 142 | 3")}
    """
    (found,) = shapes(body)
    assert found.startswith("all(ask(Major courses), optional all(")


def test_a_minor_grade_beside_a_gpa_rule():
    body = f"""<p>To enroll in the minor, students must have a minimum 2.75 GPA. Students must
        complete courses with a grade of \u2018C\u2019 or higher.</p>
        {table("## Core Courses" + chr(10) + "MATH 141 | 15")}"""
    assert shapes(body, title="Demo Studies Minor", total="15")[0].endswith(">=C")


def test_a_minor_total_without_its_prerequisites():
    # Seen in Mathematical Biology: the main heading counts the prerequisites only.
    body = f"""
        <h3>Prerequisites</h3>{table("MATH 141 | 3")}
        <h3>Courses for the Minor (15 Hours)</h3>{table("STAT 500 or above | 15")}
    """
    response_ = page(body, title="Demo Studies Minor", total="22")
    program, evidence = parse_program(response_, year="2026-2027", reference=REFERENCE)
    assert program.total_hours == hours(15)
    # The heading is kept, so validation can report that the page prints two totals.
    assert [row.hours for row in evidence.published_hours if row.label == HEADING] == [hours(22)]


LAB_CHOICE = "all(1 of [CC-SCI], 1 of [CC-SCI])"


@pytest.mark.parametrize(
    ("rows", "expected"),
    [
        (
            # Seen in Communication: the list is only advice.
            "# ARP - Analytical Reasoning (3 hours)\n"
            "While any two CC-ARP courses fulfill this requirement, at least one course from the "
            "following is recommended: | 3\n> MATH 141\n> STAT 509",
            "all(all(3h of [CC-ARP]))",
        ),
        (
            # Seen in Journalism: hours alone would let four small entries pass for two courses.
            "# SCI - Scientific Literacy (7 hours)\n"
            "Select two of the following, including one laboratory course: | 7\n"
            "> CC-SCI course(s)",
            f"all(all({LAB_CHOICE}))",
        ),
    ],
)
def test_choices_in_a_core_area(rows, expected):
    assert shapes(f"## 1. Carolina Core (31 hours)\n{rows}")[0].startswith(expected[:-1])


def test_a_choice_for_the_core_does_not_fill_the_area_it_is_printed_under():
    # Seen in Anthropology, Geography and Art History.
    area = parse(
        """
        ## 1. Carolina Core (31 hours)
        # VSR - Values, Ethics, and Social Responsibility
        CC-VSR course(s) | 0-3
        Choose 1 of the following to fulfill a Carolina Core Requirement: |
        > ANTH 101
        > ANTH 161
        """
    ).requirements[0]
    values, choice = area.children[0].children[:2]
    assert (shape(values), values.co_satisfy) == ("1 of [CC-VSR]", False)
    assert choice.filter.courses == ("ANTH 101", "ANTH 161")
    assert (choice.type, choice.n, choice.filter.match) == ("count", 1, "all")
    assert "GSS" in choice.filter.outcomes
    assert (choice.co_satisfy, choice.hours, choice.component) == (True, None, "major")


def test_a_course_transfer_students_may_skip():
    course = "<td>Seminar (transfer students are not required to take this course)</td>"
    rows = table("## 2. College Requirements\nUNIV 101 | 0-3").replace("<td>Title</td>", course)
    root = parse(rows).requirements[0]
    assert shape(root) == "all(1 of (UNIV 101 | ask(Transfer student)))"
    assert root.children[0].hours == hours(0, 3)
    assert root.children[0].children[1].type == "attest"


def test_the_two_science_courses_are_a_laboratory_and_another():
    row = "any two CC-SCI courses (one must include a lab) | 7"
    root = parse(f"## 1. Carolina Core (31 hours)\n# SCI - Scientific Literacy (7 hours)\n{row}")
    lab, other = root.requirements[0].children[0].children[0].children
    assert (lab.n, lab.filter.course_hours, lab.filter.bundle_companions) == (1, hours(4), True)
    assert (other.n, other.filter.course_hours, other.co_satisfy) == (1, hours(3, 4), False)


def test_hours_from_a_subject_or_more_semesters_of_one_course():
    # Seen in the Musical Theatre concentration of Music.
    rows = """
        ## Major Requirements (6 hours)
        > MATH 141 | 3
        > Select 3 hours from any combination of the following: |
        > Any STAT or MATH course(s) |
        > Additional semesters of MUSC 130M |
    """
    pool = "3h of [STAT 101-999, MATH 101-999]"
    again = "ask(Additional semesters of MUSC 130M)"
    assert shapes(rows) == [f"all(MATH 141, 1 of ({pool} | {again}))"]


class TestGrades:
    @pytest.mark.parametrize(
        "sentence",
        [
            "All courses for a minor must be completed with a C or better.",
            "All minor courses must be passed with a grade of C or better.",
        ],
    )
    @pytest.mark.parametrize("before", ["", "An additional 3 hours must be completed. "])
    def test_one_note_for_the_whole_minor(self, sentence, before):
        # Seen in Mathematics and Marine Science, below or inside the last block.
        body = f"## Required\nMATH 141 | 15\n## Additional\nMATH 142 | 3\n> {before}{sentence} |"
        found = parse(body, title="Demo Minor", total="18").requirements
        assert [root.min_grade for root in found] == ["C", "C"]
        assert [shape(root).startswith("all(MATH 14") for root in found] == [True, True]

    def test_the_text_beside_a_grade_is_kept(self):
        rule = "No more than one of these courses may count. A grade of C or better is required."
        assert shapes(f"## Major Requirements\n{rule} |\nMATH 141 | 3") == [
            "all(MATH 141, ask(Limit on the selection))>=C"
        ]

    def test_a_language_exam_is_not_a_minimum_grade(self):
        rule = "Proficiency means a minimum grade of C on the exit examination."
        assert shapes(f"## Major Requirements\n{rule} |\nMATH 141 | 3")[0].endswith(")")

    def test_a_higher_grade_for_one_concentration(self):
        # Seen in Dance: "C or higher. (C+ or higher for ... Certification major courses)".
        block = table(
            """
            ## Major Requirements (6 hours)
            MATH 141 | 3
            # General Concentration (3 hours)
            MATH 142 | 3
            # Teaching Certification Concentration (3 hours)
            MATH 241 | 3
            """
        ).replace("Major Requirements (6 hours)", "Major Requirements (6 hours)<sup>1</sup>")
        note = (
            '<dl class="sc_footnotes"><dt><sup>1</sup></dt><dd><p>Must be passed with a grade of C '
            "or higher. (C+ or higher for Teaching Certification major courses)</p></dd></dl>"
        )
        program, evidence = parse_program(page(block + note), year="2026-2027")
        choice = next(n for n in program.requirements[0].children if n.type == "any")
        assert program.requirements[0].min_grade == "C"
        assert [path.min_grade for path in choice.children] == [None, "C+"]
        assert evidence.part_grades == (("teaching certification", "MATH 241", "C+"),)

    def test_a_condition_with_a_grade_is_not_a_grade_for_the_block(self):
        # Seen in Art History.
        rule = (
            "If only 1 of these courses was taken for the Core, then a second course must be "
            "taken here: (must be passed with a grade of C or higher)"
        )
        found = shapes(f"## Major Requirements\n{rule} |\nMATH 141 | 3")
        assert found == ["all(MATH 141, ask(Limit on the selection))"]


class TestPathsOfUnequalHours:
    def body(self, block, *sizes):
        codes = ("MATH 141", "MATH 142", "MATH 241", "MATH 300")
        rows = [
            f"# {name} Concentration ({size} hours)\n{code} | {size}"
            for name, size, code in zip(
                ("Data", "Theory", "Space", "Time"), sizes, codes, strict=False
            )
        ]
        return f"## Major Requirements ({block} hours)\n" + "\n".join(rows)

    @pytest.mark.parametrize(
        ("block", "sizes", "needed"),
        [
            ("10-14", (5, 6, 7), 2),
            ("12", (12, 4, 4), None),
            ("18", (8, 11, 15), None),
            ("9-10", (9, 10, 9), 1),
        ],
    )
    def test_how_many_are_needed(self, block, sizes, needed):
        root = parse(self.body(block, *sizes)).requirements[0]
        first = root.children[0]
        if needed:
            assert (first.type, first.n, len(first.children)) == ("any", needed, len(sizes))
        else:
            assert (first.type, first.label) == ("manual", "Concentrations")
            assert all(path.optional for path in root.children[1:])


class TestPlacement:
    """Language minors say what replaces the courses that a student placed out of."""

    REFERENCE = Reference(hours={f"RUSS {n}": hours(3) for n in (201, 202, 280)})
    CREDITS = (
        "Students who place out of RUSS 201-202 can replace those 6 credits with 6 RUSS credits "
        "at the 300-500 level."
    )
    COURSE = (
        "Students who place out of the RUSS 280 requirement should replace it with another RUSS "
        "course equal to or above their level of placement."
    )

    def major(self, rows, note):
        body = page(f"## Major Requirements\n{rows}\n{note} |")
        return parse_program(body, year="2026-2027", reference=self.REFERENCE)[0].requirements[0]

    def test_credits_are_replaced_together(self):
        major = self.major("RUSS 201 | 3\nRUSS 202 | 3\nRUSS 280 | 3", self.CREDITS)
        assert shape(major) == (
            "all(1 of (all(RUSS 201, RUSS 202) | "
            "all(ask(Placed out of RUSS 201 and RUSS 202), 6h of [RUSS 300-599])), RUSS 280)"
        )
        assert [n.fallback for n in major.children[0].children] == [False, True]
        instead = major.children[0].children[1]
        assert "placed out of RUSS 201 and RUSS 202" in instead.note
        # Higher courses alone do not show that the student placed out.
        assert instead.children[0].type == "attest"
        # This rule names the courses itself and asks for no placement level.
        assert "level" not in instead.children[0].prompt

    def test_a_course_is_replaced_by_a_higher_one(self):
        major = self.major("RUSS 201 | 3\nRUSS 280 | 3", self.COURSE)
        assert shape(major) == (
            "all(RUSS 201, 1 of (all(RUSS 280) | "
            "all(ask(Placed out of RUSS 280), ask(Course at your placement level), "
            "1 of [RUSS 281-999])))"
        )
        level = major.children[1].children[1].children[1]
        assert "at the level you placed into, or above it" in level.prompt

    @pytest.mark.parametrize("rows", ["MATH 141 | 3", "RUSS 201 | 3\nRUSS 280 | 3"])
    def test_a_rule_that_does_not_fit_the_courses_stays_with_the_advisor(self, rows):
        assert shape(self.major(rows, self.CREDITS)).endswith("ask(Course substitution))")


class TestNamedParts:
    """A heading that names its parts, which follow it at the same level."""

    ROWS = """
        ## Major Requirements
        # Teaching Concentration (12 hours)
        > Shared Courses (3 hours): |
        > MATH 141
        > Emphasis (9 hours, select either Choral or Instrumental): |
        > Choral: |
        > MATH 142
        > Second Instrument (3 hours): |
        > Students must complete the lessons of one area from either Voice First or Keys First. |
        > Voice First: |
        > MATH 241
        > Keys First: |
        > MATH 300
        > Ensembles (3 hours): |
        > MATH 344
        > Instrumental: |
        > MATH 300
        > Instrument (select one from Winds, Strings, or Drums): |
        > Winds: |
        > MATH 142
        > Strings: |
        > MATH 241
        > Drums: |
        > MATH 344
    """

    def test_every_part_keeps_its_own_courses(self):
        teaching = parse(self.ROWS).requirements[0].children[0]
        shared, emphasis = teaching.children
        assert shape(shared) == "all(MATH 141)"
        (choice,) = emphasis.children
        choral, instrumental = choice.children
        assert choice.label == "Choose an emphasis"
        assert shape(choral) == (
            "all(MATH 142, all(all(1 of (all(MATH 241) | all(MATH 300)))), all(MATH 344))"
        )
        # The hours of the choice are those of each part, so the shorter one shows a gap.
        assert shape(instrumental) == (
            "all(MATH 300, all(1 of (all(MATH 142) | all(MATH 241) | all(MATH 344))), "
            "ask(Hours not listed))"
        )
        assert instrumental.children[1].children[0].label == "Choose an instrument"

    def test_a_part_that_does_not_follow_leaves_the_page_as_it_is(self):
        flat = self.ROWS.replace("Instrumental: |", "Something else: |")
        assert "Choose an emphasis" not in str(parse(flat).requirements)
