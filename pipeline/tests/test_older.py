"""Programs of an earlier year, read from invented major maps."""

import pytest
from helpers import hours, response, shape
from test_maps import pdf_map

from pipeline.discover import MapLink
from pipeline.matching import match_maps
from pipeline.older import older_program
from pipeline.validate import iter_leaf_sources

YEAR = "2023-2024"
SUMMARY = ["120", "30", "40", "31-44"]


def link(title="Demo Studies", url="https://sc.edu/major_maps/2023-2024/2023_demo_map.pdf"):
    return MapLink(year=YEAR, url=url, title=title, degree="B.A.", college="Demo College")


def older(*maps):
    return older_program("demo-studies-ba", link(), maps)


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
