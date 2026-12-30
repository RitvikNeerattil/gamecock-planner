"""Programs of an earlier year, read from invented major maps."""

from dataclasses import replace

import pytest
from gamecock.domain.requirements import CourseFilter
from helpers import hours, response, shape
from test_maps import pdf_map

from pipeline.discover import MapLink
from pipeline.matching import match_maps
from pipeline.older import older_program
from pipeline.phrases import Reference
from pipeline.validate import iter_leaf_sources

YEAR = "2023-2024"
# The degree total is small because these maps are: most have one semester.
SUMMARY = ["6", "30", "40", "31-44"]


def link(title="Demo Studies", url="https://sc.edu/major_maps/2023-2024/2023_demo_map.pdf"):
    return MapLink(year=YEAR, url=url, title=title, degree="B.A.", college="Demo College")


REFERENCE = Reference(
    subjects={"art history": "ARTH", "demo studies": "DEMO", "history": "HIST"},
    lists={
        "/courses-acceptable-social-science/": CourseFilter(courses=("SOCY 101",)),
        "/courses-acceptable-fine-arts-humanities/": CourseFilter(courses=("PHIL 102",)),
    },
)


def older(*maps):
    return older_program("demo-studies-ba", link(), maps, REFERENCE)


def one(*rows, **options):
    return pdf_map(["Semester One"], *rows, summary=SUMMARY, **options)


def test_a_slot_becomes_what_it_names():
    program = older(
        one(
            ["MATH 141", "4", "C", "CC-ARP"],
            ["Carolina Core AIU Requirement", "3", "", "CC-AIU"],
            ["Laboratory course CC-SCI", "4", "", "CC-SCI"],
            ["Foreign Language or other Carolina Core Requirement", "3", "", "CC-GFL"],
            ["ENGL 462 or ENGL 463", "3", "", "PR"],
            ["Approved Elective", "3", "", "PR"],
            ["Approved Elective", "3", "", "PR"],
            ["DEMO Major Course", "3", "C", "MR"],
            ["DEMO Major Course", "3", "C", "MR"],
        )
    )
    core, block, major, full = program.requirements
    assert shape(core).startswith("all(MATH 141>=C, 3h of [CC-AIU], ")
    assert shape(core).endswith("ask(Foreign Language or other Carolina Core Requirement))")
    assert shape(block) == "all(1 of (ENGL 462 | ENGL 463), 6h of [* 101-999])"
    assert block.children[1].fill_to_total
    assert shape(major) == "all(ask(DEMO Major Course (2 courses))>=C)"
    assert major.children[0].hours == hours(6)
    assert [root.component for root in (core, block, major)] == [
        "carolina_core",
        "program",
        "major",
    ]
    assert (full.type, full.label) == ("manual", "Full rules for 2023-2024")


def test_it_never_claims_more_than_one_source():
    program = older(one(["MATH 141", "4", "", "MR"]))
    assert (program.year, program.title, program.trust) == (YEAR, "Demo Studies, B.A.", "ingested")
    assert "one official source" in program.trust_note
    # Without the manual item an audit could show such a program as complete.
    assert [n for n in program.requirements if n.type == "manual" and not n.optional]
    assert all(sources for root in program.requirements for _, sources in iter_leaf_sources(root))


def test_an_idea_for_a_slot_is_not_a_requirement():
    program = older(one(["Elective (UNIV 101 The Student in the University)", "3", "", "PR"]))
    assert "UNIV 101" not in shape(program.requirements[0])


def test_a_course_printed_twice_is_for_an_advisor():
    program = older(one(*[["DANC 177", "1", "C", "MR"]] * 3))
    assert shape(program.requirements[0]) == "all(DANC 177>=C, ask(DANC 177, 2 more)>=C)"


LABS = replace(
    REFERENCE,
    labs={"CHEM 111": "CHEM 111L", "PHYS 201": "PHYS 201L"},
    hours={
        "CHEM 111": hours(3),
        "CHEM 111L": hours(1),
        "PHYS 201": hours(3),
        "PHYS 201L": hours(1),
    },
)


@pytest.mark.parametrize(
    ("printed", "credit", "expected"),
    [
        ("CHEM 111", "4", "all(CHEM 111>=C, CHEM 111L>=C)"),
        ("CHEM 111", "3", "CHEM 111>=C"),
        ("CHEM 111 & CHEM 111L", "4", "all(CHEM 111>=C, CHEM 111L>=C)"),
        (
            "CHEM 111 or PHYS 201",
            "4",
            "1 of (all(CHEM 111>=C, CHEM 111L>=C) | all(PHYS 201>=C, PHYS 201L>=C))",
        ),
        ("CHEM 111 or PHYS 201", "3", "1 of (CHEM 111>=C | PHYS 201>=C)"),
    ],
)
def test_a_lab_comes_with_its_lecture(printed, credit, expected):
    maps = (one([printed, credit, "C", "MR"]),)
    program = older_program("demo-studies-ba", link(), maps, LABS)
    assert shape(program.requirements[0]) == f"all({expected})"


def test_a_slot_that_may_need_no_hours_is_kept_apart():
    program = older(
        one(
            ["Carolina Core Requirement", "3", "", "CC"],
            ["Carolina Core Requirement", "0-3", "", "CC"],
            ["DEMO 201", "0-3", "", "MR"],
            ["DEMO 100", "0", "", "MR"],
        )
    )
    core, major = program.requirements[:2]
    assert shape(core) == (
        "all(ask(Carolina Core Requirement), ask(Carolina Core Requirement, if needed))"
    )
    assert [(x.hours, bool(x.places)) for x in core.children] == [
        (hours(3), True),
        (hours(0, 3), False),
    ]
    assert shape(major) == "all(ask(DEMO 201, if needed), DEMO 100)"


def test_a_course_under_two_components_is_required_once():
    program = older(one(["DANC 177", "1", "", "PR"], *[["DANC 177", "1", "C", "MR"]] * 2))
    program_block, major = program.requirements[:2]
    assert shape(program_block) == "all(DANC 177)"
    assert shape(major) == "all(ask(DANC 177, 2 more)>=C)"


def test_a_concentration_may_print_a_shared_course_again():
    math, again = ["MATH 141", "4", "", "MR"], ["MATH 141", "4", "C", "MR"]
    program = older(
        one(math, again, title="Clay"),
        one(math, ["DEMO 301", "3", "", "MR"], title="Paint", url=PAINT),
        one(math, ["DEMO 301", "3", "", "MR"], ["DEMO 201", "3", "", "MR"], title="Wood"),
    )
    assert shape(program.requirements[1]) == (
        "1 of (all(all(ask(MATH 141, 1 more)>=C)) | all(all(DEMO 301)) | "
        "all(all(DEMO 301, DEMO 201)))"
    )


def test_concentrations_share_what_every_map_prints():
    program = older(
        one(["MATH 141", "4", "", "MR"], ["DEMO 201", "3", "", "MR"], title="Clay"),
        one(["MATH 141", "4", "", "MR"], ["DEMO 301", "3", "", "MR"], title="Paint", url=PAINT),
    )
    shared, choice = program.requirements[:2]
    assert shape(shared) == "all(MATH 141)"
    assert shape(choice) == "1 of (all(all(DEMO 201)) | all(all(DEMO 301)))"
    assert [path.label for path in choice.children] == ["Clay", "Paint"]
    assert not choice.optional
    # Each path cites its own map.
    cited = [path.children[0].source_ids for path in choice.children]
    assert len(set(cited)) == 2


PAINT = "https://sc.edu/major_maps/2023-2024/2023_paint_map.pdf"


def test_a_concentration_that_only_adds_to_the_general_map_is_optional():
    program = older(
        one(["MATH 141", "4", "", "MR"]),
        one(["MATH 141", "4", "", "MR"], ["DEMO 301", "3", "", "MR"], title="Paint", url=PAINT),
    )
    assert shape(program.requirements[1]) == "optional 1 of (all(all(DEMO 301)))"


def test_what_is_missing_stops_the_program():
    with pytest.raises(ValueError, match="No major map"):
        older()
    with pytest.raises(ValueError, match="degree total"):
        older(pdf_map(["Semester One"], ["MATH 141", "4", "", "MR"]))


def test_three_year_plans_do_not_stand_beside_the_major_map():
    normal = link()
    fast = [
        link(url=normal.url.replace("demo_map", name))
        for name in ("demo_asp_map", "demo_3yrplan", "demo_accelerated_study_plan")
    ]
    assert [m.link for m in match_maps([*fast, normal], "demo-studies-ba")] == [normal]


def test_a_list_of_options_after_the_last_term_is_not_part_of_it():
    from pipeline.maps import parse_map_tables

    source = response(PAINT, "<html></html>").source(kind="major_map")
    terms = [["Semester One"], ["MATH 141", "4", "C8", "MR"]]
    options = [["ACCT 504 - Legal Issues (3)", "", "ACCT 590 - Topics (3)"], ["Required:", ""]]
    found = parse_map_tables([terms, options], source)
    assert [item.courses for item in found.terms[0].items] == [("MATH 141",)]
    # "C8" is a grade with the number of a footnote.
    assert found.terms[0].items[0].min_grade == "C"


def test_a_slot_says_how_many_courses_it_holds_and_what_could_fill_them():
    program = older(
        one(
            ["Carolina Core Req.4", "3", "", "CC"],
            ["Carolina Core Requirement 3", "4", "", "CC"],
            ["Carolina Core CMS/VSR Requirement", "3", "", "CC"],
            ["Carolina Core Requirement6 or Approved Elective", "3", "", "CC"],
            ["Carolina Core GSS Req.4", "3", "", "CC"],
            ["DEMO Major Elective8", "3", "C", "MR"],
            ["Cognate or Minor Course", "3", "", "MR"],
            *[["DANC 177", "1", "C", "MR"]] * 3,
        )
    )
    core, major = (block.children for block in program.requirements[:2])
    assert [n.label for n in core] == [
        "Carolina Core Requirement (2 courses)",
        "Carolina Core CMS/VSR Requirement",
        "Carolina Core Requirement or Approved Elective",
        "Core GSS",
    ]
    assert (core[0].places.n, core[0].hours) == (2, hours(7))
    assert len(core[0].places.filter.outcomes) > 8
    assert core[1].places.filter.outcomes == ("CMS", "VSR")
    # An elective can be any course.
    assert core[2].places.filter.ranges[0].subject is None
    found = {n.label: n.places for n in major if n.type == "manual"}
    assert found["DEMO Major Elective"].filter.ranges[0].subject == "DEMO"
    assert found["Cognate or Minor Course"].filter.ranges[0].subject is None
    assert (found["DANC 177, 2 more"].n, found["DANC 177, 2 more"].filter.courses) == (
        2,
        ("DANC 177",),
    )
    assert program.requirements[-1].places is None


def test_a_choice_worth_two_courses_asks_for_two():
    rows = (
        ["DEMO 440, DEMO 450 or DEMO 460", "6", "C", "MR"],
        ["DEMO 440 or DEMO 450", "3", "", "MR"],
    )
    known = Reference(hours={f"DEMO {n}": hours(3) for n in (440, 450, 460)})
    block = older_program("demo-studies-ba", link(), (one(*rows),), known).requirements[0]
    assert [n.n for n in block.children] == [2, 1]
    # Without the hours of a course, nothing says that one is not enough.
    assert [n.n for n in older(one(*rows)).requirements[0].children] == [1, 1]


def test_a_core_slot_named_after_a_subject_is_for_that_subject():
    block = older(one(["DEMO Major Course", "3", "", "CC,MR"])).requirements[0]
    assert block.component == "carolina_core"
    assert block.children[0].places.filter.ranges[0].subject == "DEMO"


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("History", "HIST"),
        ("Modern Art History Course", "ARTH"),
        ("DEMO Major Course / Concentration Course", "DEMO"),
        ("Social or Behavioral Science", "SOCY 101"),
        ("Humanities or Fine Arts", "PHIL 102"),
        ("Humanities or Fine Arts or Approved Elective", "any"),
        ("Cognate or Minor Course", "any"),
        ("Foreign language", "GFL"),
        ("Theory Elective", None),
        ("Business Elective", None),
    ],
)
def test_the_name_of_a_slot_says_what_could_fill_it(label, expected):
    found = older(one([label, "3", "", "MR"])).requirements[0].children[0].places.filter
    names = found and [
        *(r.subject or "any" for r in found.ranges), *found.courses, *found.outcomes
    ]  # fmt: skip
    assert names == (expected and [expected])


def test_hours_the_terms_leave_out_are_not_free_electives():
    rows = (["ENGL 101", "3", "C", "CC-CMW"], ["Approved Elective", "3", "", "PR"])

    def total(hours):
        return older(pdf_map(["Semester One"], *rows, summary=[hours, "30", "40", "31-44"]))

    # A map that is a course short does not add up. Free electives fill the rest.
    _, block, full = total("10").requirements
    assert block.children[0].fill_to_total
    assert full.id == "full-rules"

    # A year of clinical training that the map only describes is a question for the advisor.
    _, block, rest, _ = total("34").requirements
    assert not block.children[0].fill_to_total
    assert (rest.label, rest.hours) == ("Hours not listed", hours(28))
    assert not rest.places
