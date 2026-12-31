"""Programs of an earlier year, read from invented major maps."""

from dataclasses import replace

import pytest
from gamecock.domain.requirements import AllNode, AnyNode, CourseFilter, CourseNode
from helpers import hours, response, shape
from test_maps import pdf_map

from pipeline.crosscheck import concentration_maps
from pipeline.discover import MapLink, slug
from pipeline.maps import LanguageNote, NoteLevel, NoteList, ProgressGrade, Substitute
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
        ("CHEM 111", "4", "all(CHEM 111>=C, optional CHEM 111L>=C)"),
        ("CHEM 111", "3", "CHEM 111>=C"),
        ("CHEM 111 & CHEM 111L", "4", "all(CHEM 111>=C, CHEM 111L>=C)"),
        (
            "CHEM 111 or PHYS 201",
            "4",
            "1 of (all(CHEM 111>=C, optional CHEM 111L>=C) | "
            "all(PHYS 201>=C, optional PHYS 201L>=C))",
        ),
        ("CHEM 111 & 111L General Chemistry", "4", "all(CHEM 111>=C, CHEM 111L>=C)"),
        ("DEMO 340 & 340P The Young Child", "4", "all(DEMO 340>=C, DEMO 340P>=C)"),
        ("CHEM 333 & 331 Lab", "4", "all(CHEM 333>=C, CHEM 331L>=C)"),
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
    assert shape(major) == "all(ask(DEMO 201), DEMO 100)"
    # Three weeks in the field may carry no credit and still be a must.
    assert "do not skip it" in major.children[0].reason
    assert "for students who still need it" in core.children[1].reason


def test_a_course_under_two_components_is_required_once():
    program = older(one(["DANC 177", "1", "", "PR"], *[["DANC 177", "1", "C", "MR"]] * 2))
    program_block, major = program.requirements[:2]
    assert shape(program_block) == "all(DANC 177)"
    assert shape(major) == "all(ask(DANC 177, 2 more)>=C)"


def test_slots_that_share_choices_do_not_need_the_same_course():
    # Seen in Music Education, with four slots for three ensembles.
    either = ["MATH 142 or MATH 241", "4", "", "MR"]
    third = ["MATH 141, MATH 142 or MATH 241", "4", "", "MR"]
    nodes = older(one(either, either, third, ["MATH 141", "4", "", "MR"])).requirements[0].children
    assert [node.type for node in nodes] == ["any", "any", "manual", "course"]
    assert nodes[2].label.endswith("1 more")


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


def test_a_course_above_another_is_not_that_course():
    row = ["DEMO course above DEMO 2417 (242 recommended)", "3", "", "PR"]
    slot = older(one(row)).requirements[0].children[0]
    assert slot.label == "DEMO course above DEMO 241"
    ((only,), courses) = slot.places.filter.ranges, slot.places.filter.courses
    assert (only.subject, only.min_number, courses) == ("DEMO", 242, ())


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


def test_a_lecture_that_may_include_its_lab_needs_the_printed_hours():
    program = older_program("demo-studies-ba", link(), (one(["CHEM 111", "4", "", "MR"]),), LABS)
    assert program.requirements[0].children[0].hours == hours(4)


def test_a_title_with_the_word_elective_is_still_a_course():
    program = older(one(["JOUR 580 Advanced Topics (Directed Elective)", "3", "C", "MR"]))
    assert shape(program.requirements[0]) == "all(JOUR 580>=C)"


def test_a_suggested_course_keeps_its_area_and_is_named():
    row = ["Carolina Core Requirement (HIST 111)", "3", "", "CC-GHS"]
    slot = older(one(row)).requirements[0].children[0]
    assert slot.label == "Carolina Core GHS course"
    assert slot.places.filter == CourseFilter(outcomes=("GHS",))
    assert "HIST 111" in slot.reason


def test_courses_named_after_an_area_are_the_choices():
    row = ["Carolina Core GHS Course: HIST 111 or HIST 112", "3", "", "CC-GHS"]
    assert shape(older(one(row)).requirements[0]) == "all(1 of (HIST 111 | HIST 112))"


def test_a_slot_names_the_note_that_explains_it():
    slot = older(one(["Liberal Arts Elective8", "3", "", "PR"])).requirements[0].children[0]
    assert slot.places.filter is None
    assert "See note 8 there." in slot.reason


def test_notes_give_substitutes_and_grades_to_progress():
    told = one(["CHEM 141", "4", "C", "PR"], ["EDEC 443", "4", "C", "MR"])
    notes = {
        "substitutes": (Substitute(courses=("CHEM 111", "CHEM 111L"), instead_of=("CHEM 141",)),),
        "progress_grades": (
            ProgressGrade(course="EDEC 443", grade="B"),
            ProgressGrade(course="CHEM 141", grade="C"),
        ),
    }
    evidence = told.evidence.model_copy(update=notes)
    program = older(told.model_copy(update={"evidence": evidence}))
    chemistry, major, grade, _ = program.requirements
    assert shape(chemistry) == "all(1 of (CHEM 141>=C | all(CHEM 111>=C, CHEM 111L>=C)))"
    assert [x.fallback for x in chemistry.children[0].children] == [False, True]
    assert shape(major) == "all(EDEC 443>=C)"
    assert shape(grade) == "ask(B or better in EDEC 443)"


def test_a_clinical_year_outside_the_terms_is_for_an_advisor():
    rows = (["ENGL 101", "3", "C", "CC-CMW"], ["Approved Elective", "3", "", "PR"])
    clinic = ["Clinical Training: 18 months at an approved site (28 Credit Hours)"]
    program = older(one(*rows, clinic))
    _, block, clinical, _ = program.requirements
    assert (clinical.label, clinical.hours) == ("Clinical Training", hours(28))
    assert "does not include them" in clinical.reason
    assert not block.children[0].fill_to_total


def test_a_deadline_in_hours_is_not_a_part_of_the_degree():
    apply = ["Progression: Apply for the Professional Program (60 Credit Hours)"]
    program = older(one(["ENGL 101", "3", "C", "CC-CMW"], apply))
    assert [root.id for root in program.requirements] == ["carolina-core", "full-rules"]


def test_a_concentration_with_the_same_terms_is_kept():
    math = ["MATH 141", "4", "", "MR"]
    program = older(one(math), one(math, title="Writing", url=PAINT))
    choice = program.requirements[1]
    assert shape(choice) == "optional 1 of (all(ask(Rules of this concentration)))"
    assert choice.children[0].label == "Writing"


def test_a_picked_concentration_has_its_own_map_and_total():
    maps = tuple(
        pdf_map(["Semester One"], row, summary=[total, "30", "40", "31-44"], title=title, url=url)
        for row, total, title, url in (
            (["DEMO 201", "3", "", "MR"], "6", "Clay", link().url),
            (["DEMO 301", "3", "", "MR"], "9", "Paint", PAINT),
        )
    )
    program = older_program("demo-studies-ba", link(), maps, REFERENCE)
    assert [m.total_hours for m in concentration_maps(program, maps)] == [hours(6), hours(9)]
    # A map does not change a total that the bulletin prints. It can only narrow a range.
    fixed = program.model_copy(update={"total_hours": hours(8)})
    assert [m.total_hours for m in concentration_maps(fixed, maps)] == [None, None]


def test_several_maps_for_one_option_give_it_none():
    options = older(
        one(["DEMO 301", "3", "", "MR"], title="Clay Teaching"),
        one(["DEMO 302", "3", "", "MR"], title="Paint", url=PAINT),
    )
    maps = tuple(
        one(["DEMO 201", "3", "", "MR"], title=name, url=f"{link().url}?{i}")
        for i, name in enumerate(("Clay Teaching - Wheel", "Clay Teaching - Hand", "Paint"))
    )
    assert [m.node_ids for m in concentration_maps(options, maps)] == [("paint",)]


def test_a_map_belongs_to_the_emphasis_its_title_names():
    # Seen in Music, B.M.: concentration, then emphasis, then instrument.
    def path(label, *children):
        return AllNode(id=slug(label), label=label, children=children)

    def pick(label, *children):
        return AnyNode(id=slug(label), label=label, children=children)

    def leaf(code):
        return CourseNode(id=slug(code), label=code, course=code)

    sections = pick(
        "Choose an instrument", path("Winds", leaf("DEMO 201")), path("Strings", leaf("DEMO 202"))
    )
    emphasis = pick("Choose an emphasis", path("Choral", leaf("DEMO 203")), path("Band", sections))
    clay = path("Paint Concentration", leaf("DEMO 204"))
    teaching = path("Teaching Concentrations-Choral and Band", emphasis)
    root = pick("Choose a concentration", teaching, clay)
    program = older(one(["DEMO 101", "3", "", "PR"])).model_copy(update={"requirements": (root,)})
    names = ("Teaching - Choral", "Teaching - Band (Winds)", "Teaching - Band (Strings)", "Paint")
    maps = tuple(
        one(["DEMO 201", "3", "", "MR"], title=name, url=f"{link().url}?{i}")
        for i, name in enumerate(names)
    )
    assert {m.node_ids for m in concentration_maps(program, maps)} == {
        ("choral",),
        ("winds",),
        ("strings",),
        ("paint-concentration",),
    }


def test_a_note_can_list_the_courses_of_its_slots():
    upper = CourseFilter(courses=("DEMO 317",), ranges=({"subject": "DEMO", "min_number": 500},))
    told = one(["DEMO Major Elective7", "3", "C", "MR"], ["DEMO Major Course", "3", "", "MR"])
    lists = (NoteList(mark="7", filter=upper),)
    evidence = told.evidence.model_copy(update={"lists": lists})
    major = older(told.model_copy(update={"evidence": evidence})).requirements[0]
    listed, plain = major.children
    assert (listed.places.filter, listed.places.assume) == (upper, upper)
    assert "See note 7 there." in listed.reason
    # Without a list, a first-year course is allowed but never assumed.
    assert plain.places.filter.ranges[0].min_number < 300
    assert plain.places.assume.ranges[0].min_number == 300


def noted(rows, **notes):
    told = one(*rows)
    return told.model_copy(update={"evidence": told.evidence.model_copy(update=notes)})


def test_a_note_that_is_not_understood_leaves_every_slot_open():
    def places(label, **notes):
        return older(noted([[label, "3", "", "MR"]], **notes)).requirements[0].children[0].places

    # Seen in Experimental Psychology: a cognate has 12 hours at the advanced level.
    assert places("Cognate or Minor Course8").assume is None
    core = "Foreign Language or other Carolina Core Requirement3"
    assert places(core).assume is None
    # The two courses for beginners that this note asks for are what the slot is for.
    assert places(core, general=("3",)).assume is not None
    # One of its two notes gives the courses, and the other one may take some away.
    lists = (NoteList(mark="7", filter=CourseFilter(courses=("DEMO 317",))),)
    assert places("DEMO Elective7", lists=lists).assume is not None
    both = places("DEMO Elective7 & 9", lists=lists)
    assert (both.filter.courses, both.assume) == (("DEMO 317",), None)


def test_a_note_can_raise_the_level_of_its_slots():
    rows = [["Social or Behavioral Science10", "3", "", "MR"], ["DEMO Elective4", "3", "", "MR"]]
    levels = (NoteLevel(mark="10", level=101), NoteLevel(mark="4", level=300))
    science, demo = older(noted(rows, levels=levels)).requirements[0].children
    assert science.places.filter.courses == ("SOCY 101",)
    assert demo.places.filter.ranges[0].min_number == 300


def test_a_note_about_some_of_its_slots_does_not_raise_them_all():
    # Three of the twelve hours are at the 500 level.
    rows = [["DEMO Elective4", "3", "", "MR"]] * 4

    def lowest(**counts):
        levels = (NoteLevel(mark="4", level=500, **counts),)
        slot = older(noted(rows, levels=levels)).requirements[0].children[0]
        assert slot.places.assume is None
        return slot.places.filter.ranges[0].min_number

    assert (lowest(hours=3), lowest(courses=1)) == (101, 101)
    assert (lowest(hours=12), lowest(courses=4), lowest()) == (500, 500, 500)


def test_slots_with_one_name_share_what_one_of_them_leaves_open():
    # Seen in Global Studies: the first slot has no note, and the other two have one.
    plain, marked = ["Humanities or Fine Arts", "3", "", "CR"], "Humanities or Fine Arts8"
    for rows in ([plain, [marked, *plain[1:]]], [[marked, *plain[1:]], plain]):
        (slot,) = older(one(*rows)).requirements[0].children
        assert (slot.places.n, slot.places.assume) == (2, None)
        assert "See note 8 there." in slot.reason
    # They keep the place of the first one.
    row = ["DEMO Elective", "3", "", "CR"]
    children = older(one(plain, row, [marked, *plain[1:]])).requirements[0].children
    assert [n.label for n in children] == ["Humanities or Fine Arts (2 courses)", "DEMO Elective"]
    (slot,) = older(one(plain, plain)).requirements[0].children
    assert slot.places.assume is not None


def test_a_note_can_ask_for_any_number_of_courses():
    note = LanguageNote(mark="5", courses=11, level=300)
    program = older(noted([["DEMO Elective", "3", "", "MR"]], languages=(note,)))
    assert program.requirements[1].label == "Language, eleven courses at the 300 level or higher"


@pytest.mark.parametrize(("slots", "level"), [(3, 300), (4, 101)])
def test_courses_in_one_language_stay_a_rule_of_their_own(slots, level):
    # Seen in International Business.
    known = replace(REFERENCE, languages={122: ("FREN 122", "SPAN 122")})
    rows = [["Foreign Language5", "3", "C", "MR"]] * slots + [
        ["Foreign Language or Elective5", "3", "", "PR"]
    ]
    note = LanguageNote(mark="5", courses=4, level=300, one_language=True)
    program = older_program("demo-studies-ba", link(), (noted(rows, languages=(note,)),), known)
    free, major, rule, _ = program.requirements
    places = major.children[0].places
    assert (free.children[0].places.assume, places.assume) == (None, None)
    # With five slots for the four courses, the first one can be for beginners.
    found = {(r.subject, r.min_number) for r in places.filter.ranges}
    assert found == {("FREN", level), ("SPAN", level)}
    assert (rule.type, rule.optional, rule.places) == ("manual", False, None)
    assert rule.label == "Language, four courses at the 300 level or higher"
    assert "all in one language" in rule.reason


def test_nothing_is_assumed_for_a_core_slot_that_a_note_narrows():
    def places(label):
        row = [label, "3", "", "CC-SCI"]
        return older(one(row)).requirements[0].children[0].places

    # Seen in Elementary Education: one course each in life, physical and earth science.
    noted, plain = places("Life/Physical/Earth Science4"), places("Life/Physical/Earth Science")
    assert noted.filter.outcomes == plain.filter.outcomes == ("SCI",)
    assert (noted.assume, plain.assume) == (None, plain.filter)


def test_a_core_slot_that_names_a_subject_takes_no_other_courses():
    def places(label):
        return older(one([label, "4", "", "CC"])).requirements[0].children[0].places

    lab = places("Carolina Core DEMO course and lab")
    assert ([r.subject for r in lab.filter.ranges], lab.filter.match) == (["DEMO"], "all")
    assert (lab.filter.bundle_companions, lab.assume) == (True, lab.filter)
    named = places("Any approved CC-GSS course from History or Demo Studies").filter
    assert {r.subject for r in named.ranges} == {"HIST", "DEMO"}
    assert (named.outcomes, named.match) == (("GSS",), "all")
    # An area with one more word is a hint, but not a sure one.
    assert places("CC-AIU Requirement: Literature").assume is None
    # The subject is only one way to fill this one.
    either = places("DEMO Language or Carolina Core Requirement")
    assert (either.filter.ranges, either.assume) == ((), either.filter)


def test_a_science_slot_outside_the_core_has_a_hint_too():
    row = ["Life/Physical/Earth Science4", "3-4", "", "PR"]
    places = older(one(row)).requirements[0].children[0].places
    assert (places.filter.outcomes, places.assume) == (("SCI",), None)


def test_a_note_for_everyone_makes_a_slot_without_credit_required():
    # Seen in Marine Science, whose concentrations number the same note differently.
    def field(mark, title, url):
        row = [f"MSCI 460 or other preapproved field exp.{mark}", "0-4", "", "MR"]
        own = one(["DEMO 101", "3", "", "PR"], row, title=title, url=url)
        evidence = own.evidence.model_copy(update={"required": (mark,)})
        return own.model_copy(update={"evidence": evidence})

    both = older(field("10", "Clay", link().url), field("11", "Paint", PAINT))
    (shared,) = both.requirements[1].children
    assert shared.label == "MSCI 460 or an approved alternative"
    assert "asks this of every student, with or without credit" in shared.reason
    assert "See its note on your own map." in shared.reason
    single = older(field("11", "", link().url)).requirements[1].children[0]
    assert "See note 11 there." in single.reason


def test_the_printed_lab_stays_when_the_hours_leave_it_open():
    rows = ["PHYS 201 Motion & PHYS 201L", "3-4", "C", "MR"]
    program = older_program("demo-studies-ba", link(), (one(rows),), LABS)
    # An advisor says whether a student without the lab needs it.
    assert shape(program.requirements[0]) == (
        "all(all(PHYS 201>=C, 1 of (PHYS 201L>=C | ask(Without PHYS 201L))))"
    )


def test_slots_of_different_size_share_a_list():
    known = Reference(hours={f"DEMO {n}": hours(3) for n in (440, 450, 460, 470)})

    def major(*rows):
        return older_program("demo-studies-ba", link(), (one(*rows),), known).requirements[0]

    pool = "DEMO 440, DEMO 450, DEMO 460 or DEMO 470"
    # Two courses, then one: three of the four.
    assert [n.n for n in major([pool, "6", "", "MR"], [pool, "3", "", "MR"]).children] == [2, 1]
    # Five courses do not fit in a list of four. The advisor explains the last slot.
    kept = major([pool, "6", "", "MR"], [pool, "3", "", "MR"], [pool, "6", "", "MR"]).children
    assert [n.type for n in kept].count("manual") == 1
    # The lab of a pair is taken too.
    twice = major(["DEMO 440 & DEMO 450", "6", "", "MR"], ["DEMO 450", "3", "", "MR"]).children
    assert [n.type for n in twice].count("manual") == 1
