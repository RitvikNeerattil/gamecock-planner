"""Major maps: reading the tables, matching them to programs and comparing the sources."""

import pytest
from gamecock.domain.catalog import Program
from helpers import BULLETIN, course, hours, page, response, table

from pipeline.crosscheck import compare_integrative, compare_maps, confirmed_courses, manual_rules
from pipeline.discover import MapLink
from pipeline.maps import (
    _GENERAL,
    NamedMap,
    _languages,
    _listed_courses,
    _note_levels,
    _note_lists,
    parse_bulletin_maps,
    parse_map_tables,
    parse_pdf_map,
    requirement_codes,
    with_labs,
)
from pipeline.matching import match_maps, pair_titles, split_title
from pipeline.programs import named_courses, parse_program

PDF = "https://sc.edu/major_maps/2026-2027/2026_demo.pdf"
HEADER = ["Course Subject and Title", "Hours", "Min. Grade", "Code", "Notes"]


def pdf_map(*rows, title="", url=PDF, summary=None):
    """A map with one term per ``Semester`` row."""
    tables = [[HEADER, *(list(row) + [""] * (5 - len(row)) for row in rows)]]
    if summary:
        tables.append(
            [
                [
                    "Minimum Total",
                    "Minimum Major",
                    "College & Program",
                    "Core",
                    "Institutional GPA",
                ],
                [*summary, "2.00"],
            ]
        )
    source = response(url, title or "map").source(kind="major_map")
    return NamedMap(title=title, evidence=parse_map_tables(tables, source))


class TestTables:
    def test_cells_are_told_apart_by_what_they_hold(self):
        found = pdf_map(
            ["Semester One (7 Credit Hours)"],
            ["!", "MATH 141 - Calculus I", "4", "C", "PR", "Fall only"],
            ["CC-CMS/INF course", "3", "", "CC-CMS/INF"],
        ).evidence
        first, second = found.terms[0].items
        assert (first.courses, first.min_grade, first.critical) == (("MATH 141",), "C", True)
        assert first.seasons == ("fall",)
        assert (second.courses, second.outcome) == ((), None)
        assert found.rows[1].requirement_codes == ("CC-CMS", "CC-INF")
        assert found.rows[1].suggested
        assert found.terms[0].published_hours == hours(7)

    @pytest.mark.parametrize(
        ("cell", "suggested"),
        [
            ("Carolina Core GHS Course: HIST 111 or HIST 112", False),
            ("PSYC 101 Introduction to Psychology or Carolina Core Requirement5", True),
            ("UNIV 101 The Student in the Univ. (Elective)", True),
            ("PHIL 325 Engineering Ethics or any CC-VSR8", True),
            ("JOUR 580 Advanced Topics (Advanced Reporting Directed Elective)", False),
            ("GEOG 103 Foundations of Geography (CC-GSS)", False),
        ],
    )
    def test_a_course_is_an_idea_or_a_requirement(self, cell, suggested):
        found = pdf_map(["Semester One"], [cell, "3", "", "PR"])
        assert found.evidence.rows[0].suggested is suggested

    def test_a_conditional_grade_is_not_a_minimum(self):
        found = pdf_map(["Semester One"], ["PSYC 101", "3", "B (PSYC)", "PR"])
        assert found.evidence.terms[0].items[0].min_grade is None

    def test_what_cannot_be_read_stops_the_map(self):
        with pytest.raises(ValueError, match="Unreadable major map row"):
            pdf_map(["Semester One"], ["MATH 141", "", "C", "PR"])
        with pytest.raises(ValueError, match="printed twice"):
            pdf_map(["Semester One"], ["MATH 141", "4"], ["Semester One"], ["MATH 142", "4"])
        with pytest.raises(ValueError, match="No semester tables"):
            pdf_map(["MATH 141", "4"])
        with pytest.raises(ValueError, match="Expected a major-map PDF"):
            parse_pdf_map(response(PDF, "<html></html>"), year="2026-2027")

    @pytest.mark.parametrize(
        ("cell", "codes"),
        [("CC-CMW/INF", ("CC-CMW", "CC-INF")), ("PR/CC (GFL)", ("PR", "CC-GFL")), ("MR", ("MR",))],
    )
    def test_requirement_codes(self, cell, codes):
        assert requirement_codes(cell) == codes

    def test_the_bulletin_tab_has_one_map_for_each_heading(self):
        def grid(code):
            return (
                '<table class="sc_plangrid"><tbody><tr>'
                f'<td class="codecol">{code} - Title</td><td class="hourscol">3</td>'
                "</tr></tbody></table>"
            )

        tab = f"<h2>Major Map</h2>{grid('ENGL 101')}<h3>Data Concentration</h3>{grid('MATH 141')}"
        found = parse_bulletin_maps(
            response(BULLETIN, f'<div id="majormaptextcontainer">{tab}</div>')
        )
        assert [(m.title, m.evidence.terms[0].items[0].courses) for m in found] == [
            ("", ("ENGL 101",)),
            ("Data Concentration", ("MATH 141",)),
        ]
        assert parse_bulletin_maps(response(BULLETIN, "<p>No map</p>")) == ()


LABS = {c.code: c for c in (course("CHEM 111", 3, companion="CHEM 111L"), course("CHEM 111L", 1))}


class TestLabs:
    def split(self, *rows, named=("CHEM 111", "CHEM 111L")):
        (found,) = with_labs((pdf_map(["Semester One"], *rows),), LABS, frozenset(named))
        return [(i.courses, i.hours.min) for t in found.evidence.terms for i in t.items]

    def test_a_lecture_printed_with_the_hours_of_its_lab(self):
        assert self.split(["CHEM 111", "4", "C"], ["MATH 141", "4"]) == [
            (("CHEM 111",), 3),
            (("MATH 141",), 4),
            (("CHEM 111L",), 1),
        ]

    def test_other_slots_stay_as_printed(self):
        assert self.split(["CHEM 111", "3"]) == [(("CHEM 111",), 3)]
        assert self.split(["CHEM 111", "5"]) == [(("CHEM 111",), 5)]
        assert self.split(["CHEM 111", "4"], named=("CHEM 111",)) == [(("CHEM 111",), 4)]
        assert len(self.split(["CHEM 111", "4"], ["CHEM 111L", "1"])) == 2


class TestMatching:
    @staticmethod
    def links(*titles, degree="B.S."):
        return [
            MapLink("2026-2027", f"{PDF}?{i}", title, degree=degree)
            for i, title in enumerate(titles)
        ]

    def test_the_general_map_comes_first(self):
        links = self.links("Physics: Biomedical Physics", "Physics", "Chemistry")
        found = match_maps(links, "physics-bs")
        assert [m.concentration for m in found] == ["", "Biomedical Physics"]
        assert match_maps(links, "biology-bs") == ()

    def test_two_maps_for_the_same_thing_are_an_error(self):
        with pytest.raises(ValueError, match="Several maps match"):
            match_maps(self.links("Physics", "Physics"), "physics-bs")

    @pytest.mark.parametrize(
        ("title", "expected"),
        [
            ("Statistics: [major with no concentration]", ("Statistics", "")),
            ("Music: Jazz Studies", ("Music", "Jazz Studies")),
            ("History", ("History", "")),
        ],
    )
    def test_titles(self, title, expected):
        assert split_title(title) == expected

    def test_concentrations_pair_by_their_words(self):
        tabs = ("Physics, B.S.", "Physics, B.S. Biomedical Physics Concentration")
        assert pair_titles("Physics, B.S.", tabs, ("", "Biomedical Physics")) == ((0, 0), (1, 1))
        assert pair_titles("Art, B.A.", ("Clay",), ("Ceramics",)) == ((0, 0),)


BODY = """
    ## 1. Carolina Core (3 hours)
    # AIU - Aesthetic and Interpretive Understanding
    CC-AIU course(s) | 3
    ## 4. Major Requirements (7 hours)
    MATH 141 | 4
    MATH 241 | 3
"""
COURSES = {c.code: c for c in (course("MATH 141", 4), course("MATH 241", 3), course("ARTS 101", 3))}


class TestComparison:
    def compare(self, *maps, tabs=(), body=BODY, total="10"):
        response_ = page(body, total=total)
        program, evidence = parse_program(response_, year="2026-2027")
        found = compare_maps(program, evidence, maps, COURSES, tabs, named=named_courses(response_))
        assert all(item.status == "open" and len(set(item.source_ids)) >= 2 for item in found)
        return {item.kind: item.detail for item in found}

    AGREES = (
        ["Semester One"],
        ["MATH 141", "4", "", "MR"],
        ["CC-AIU course", "3", "", "CC-AIU"],
        ["Semester Two"],
        ["MATH 241", "3", "", "MR"],
    )

    def test_sources_that_agree(self):
        entry = pdf_map(*self.AGREES, summary=["10", "7", "0", "3"])
        assert self.compare(entry) == {}
        program = parse_program(page(BODY, total="10"), year="2026-2027")[0]
        assert confirmed_courses(program, (entry,), COURSES) == (2, 2)
        assert manual_rules(program) == 0
        assert self.compare() == {}

    def test_a_course_in_one_source_only(self):
        assert self.compare(pdf_map(*self.AGREES[:3])) == {
            "course": "Required in the bulletin but not named in the major map: MATH 241."
        }
        assert self.compare(pdf_map(*self.AGREES, ["STAT 509", "3"])) == {
            "course": "Named in the major map but not in the bulletin's requirements: STAT 509."
        }

    def test_grades_and_hours(self):
        rows = [list(row) for row in self.AGREES]
        rows[1][2] = "C"
        rows[4][1] = "4"
        assert self.compare(pdf_map(*rows)) == {
            "grade": "Minimum grade none in the bulletin's requirements and C in the major map: "
            "MATH 141.",
            "hours": "Credit hours in the bulletin and in the major map: MATH 241 (3 against 4).",
        }

    def test_a_difference_in_one_of_several_maps_is_not_hidden(self):
        rows = (["Semester One"], ["MATH 141", "3", "C"], ["STAT 509", "3"])
        found = self.compare(pdf_map(*self.AGREES), pdf_map(*rows, title="Data", url=PDF + "?2"))
        assert found == {
            "course": "Named in some of the major maps but not in the bulletin's requirements: "
            "Data (STAT 509).",
            "grade": "Minimum grade none in the bulletin's requirements and C in the major map: "
            "MATH 141 (in 1 of 2 maps).",
            "hours": "Credit hours in the bulletin and in the major map: "
            "MATH 141 (4 against 3 in 1 of 2 maps).",
        }

    def test_each_map_is_judged_by_its_own_terms(self):
        # A map that plans the course in the right term does not excuse one that does not.
        courses = COURSES | {"MATH 241": course("MATH 241", 3, seasons=("spring",))}
        early = pdf_map(
            ["Semester One"], ["MATH 241", "3"], ["Semester Two"], ["MATH 141", "4"],
            title="Data", url=PDF + "?2",
        )  # fmt: skip
        program, evidence = parse_program(page(BODY, total="10"), year="2026-2027")
        good = pdf_map(*self.AGREES)
        assert compare_maps(program, evidence, (good,), courses) == ()
        found = compare_maps(program, evidence, (good, early), courses)
        assert [item.detail for item in found] == [
            "The major map plans a course in a term when the course list does not offer it: "
            "MATH 241 (spring, planned in fall in 1 of 2 maps)."
        ]

    def test_a_grade_for_one_part_is_no_conflict(self):
        program, evidence = parse_program(page(BODY, total="10"), year="2026-2027")
        rows = [list(row) for row in self.AGREES]
        rows[1][2] = "C+"
        entry = pdf_map(*rows)
        assert [f.kind for f in compare_maps(program, evidence, (entry,), COURSES)] == ["grade"]
        known = evidence.model_copy(update={"part_grades": (("teaching", "MATH 141", "C+"),)})
        assert compare_maps(program, known, (entry,), COURSES) == ()

    def test_a_grade_is_compared_within_its_own_concentration(self):
        # Seen in Dance, where one concentration asks for C+ and the other for C.
        body = """
            ## 4. Major Requirements (3 hours)
            # Teaching Concentration (3 hours)
            {} |
            MATH 141 | 3
            # Performance Concentration (3 hours)
            {} |
            MATH 141 | 3
        """.format(
            *(f"All courses must be passed with a grade of {g} or higher" for g in ("C+", "C"))
        )
        program, evidence = parse_program(page(body, total="3"), year="2026-2027")

        def compare(teaching, performance):
            maps = [
                pdf_map(["Semester One"], ["MATH 141", "3", g], title=t, url=f"{PDF}?{t}")
                for t, g in (("Teaching", teaching), ("Performance", performance))
            ]
            courses = {"MATH 141": course("MATH 141", 3)}
            return [f.detail for f in compare_maps(program, evidence, tuple(maps), courses)]

        assert compare("C+", "C") == []
        assert compare("C", "C") == [
            "Minimum grade C+ in the bulletin's requirements and C in the major map: "
            "MATH 141 (in 1 of 2 maps)."
        ]

    def test_a_grade_printed_beside_a_choice_for_the_core(self):
        # Seen in Art History, where the choice stands under an area it does not fill.
        body = """
            ## 1. Carolina Core (3 hours)
            # AIU - Aesthetic and Interpretive Understanding
            CC-AIU course(s) | 3
            Choose 1 of the following to fulfill a Carolina Core Requirement: |
            > ARTS 101 (must be passed with a grade of C or higher)
            > ARTS 103
            ## 4. Major Requirements (4 hours)
            MATH 141 | 4
        """
        program, evidence = parse_program(page(body, total="7"), year="2026-2027")
        assert program.requirements[0].children[0].children[1].id == "named-core-course"
        graded = program.model_dump()
        graded["requirements"][0]["children"][0]["children"][1]["min_grade"] = "C"
        entry = pdf_map(["Semester One"], ["ARTS 101", "3", "C", "CC-AIU"], ["MATH 141", "4"])
        courses = {**COURSES, "ARTS 103": course("ARTS 103", 3)}
        found = compare_maps(Program.model_validate(graded), evidence, (entry,), courses)
        assert [item.kind for item in found] == []

    def test_integrative_courses_the_core_page_leaves_out(self):
        program, evidence = parse_program(page(BODY, total="10"), year="2026-2027")
        core = pdf_map(*self.AGREES).evidence.source
        evidence = evidence.model_copy(update={"integrative": ("ARTS 310", "ARTS 311")})
        assert compare_integrative(program, evidence, {"ARTS 310", "ARTS 311"}, core) == ()
        assert compare_integrative(program, evidence, set(), core) == ()
        (found,) = compare_integrative(program, evidence, {"ARTS 310"}, core)
        assert (found.status, len(found.source_ids)) == ("open", 2)
        assert found.detail.endswith("for this program: ARTS 311.")

    def test_a_required_course_is_missing_only_when_no_map_names_it(self):
        other = pdf_map(["Semester One"], ["MATH 141", "4"], title="Data", url=PDF + "?2")
        assert "course" not in self.compare(pdf_map(*self.AGREES), other)

    @pytest.mark.parametrize(
        ("summary", "kinds"),
        [
            (["120", "7", "0", "3"], set()),
            (["122", "7", "0", "3"], {"total"}),
            (["120", "9", "0", "3"], {"hours"}),
        ],
    )
    def test_a_plan_inside_the_published_range_is_no_conflict(self, summary, kinds):
        entry = pdf_map(*self.AGREES, summary=summary)
        printed = "<table class='tbl_summary'><tr><td>4. Major Requirements</td><td>7</td></tr>"
        body = f"{printed}</table>{table(BODY)}"
        assert set(self.compare(entry, total="120-126", body=body)) == kinds

    def test_the_bulletins_own_copy_of_the_map(self):
        tab = pdf_map(["Semester One"], ["MATH 141", "4"], ["MATH 241", "3"], url=BULLETIN)
        detail = self.compare(pdf_map(*self.AGREES), tabs=(tab,))["term"]
        assert detail.startswith("The bulletin's own map differs from the major map.")
        assert "MATH 241 (1 against 2)" in detail


def test_the_model_is_strict_about_programs():
    program = parse_program(page(BODY, total="10"), year="2026-2027")[0]
    assert Program.model_validate(program.model_dump()) == program


@pytest.mark.parametrize(
    ("body", "courses", "ranges"),
    [
        ("CSCE 317 or any CSCE course 500 or higher.", ["CSCE 317"], [("CSCE", 500, 999)]),
        ("MUSC 312, 316; MUSC 520-529", ["MUSC 312", "MUSC 316"], [("MUSC", 520, 529)]),
        ("LING 300 or approved courses", None, None),
        ("only one of LING 300 and LING 301", None, None),
        ("300, 301", None, None),
    ],
)
def test_a_note_is_a_list_only_when_it_says_nothing_else(body, courses, ranges):
    found = _listed_courses(body)
    if courses is None:
        assert found is None
    else:
        assert list(found.courses) == courses
        assert [(r.subject, r.min_number, r.max_number) for r in found.ranges] == ranges


def test_a_lecture_and_its_lab_are_one_entry_of_a_list():
    # Seen in Computer Science, where the slot has four hours.
    paired = _listed_courses("ASTR 101; BIOL 101 & 101L, 110; ENVR 101 &101L, 200")
    assert paired.bundle_companions
    assert paired.courses[:4] == ("ASTR 101", "BIOL 101", "BIOL 101L", "BIOL 110")
    assert not _listed_courses("BIOL 101, 110").bundle_companions


def test_a_mark_after_a_course_number_is_not_part_of_it():
    row = pdf_map(["Semester One"], ["Preapproved Field Experience or MSCI 4605", "0-2", "", "MR"])
    ((item,), (found,)) = row.evidence.terms[0].items, row.evidence.rows
    assert item.courses == ("MSCI 460",)
    assert (found.footnotes, found.approved) == (("5",), True)


SUBJECTS = (
    "AFAM (African American Studies); GEOG (Geography \u2013 except GEOG 545 & 546); PSYC (Mind)"
)


@pytest.mark.parametrize(
    ("note", "lowest", "courses"),
    [
        (
            f"Three hours of a 300-level or higher course in Social or Behavioral Sciences from: "
            f"{SUBJECTS}.",
            300,
            (),
        ),
        (
            f"300-level or higher course inSocial or Behavioral Sciences (3 hours): any course "
            f"from {SUBJECTS} or any one of the following JOUR courses: JOUR 243, 285.",
            300,
            ("JOUR 243", "JOUR 285"),
        ),
        (
            f"Social or Behavioral Sciences (3 hours): any course from {SUBJECTS}.",
            101,
            (),
        ),
    ],
)
def test_a_note_can_name_whole_subjects(note, lowest, courses):
    # The number of the note stands before a digit in one map.
    (found,) = _note_lists(f"1. See your advisor. 2. {note}")
    assert found.mark == "2"
    assert [(r.subject, r.min_number) for r in found.filter.ranges] == [
        ("AFAM", lowest),
        ("GEOG", lowest),
        ("PSYC", lowest),
    ]
    assert found.filter.courses == courses
    assert found.filter.exclude_courses == ("GEOG 545", "GEOG 546")


@pytest.mark.parametrize(
    "note",
    [
        "Business Electives must be 300-level or higher business courses in ACCT, FINA, or MGMT "
        "with approval.",
        "Any course from AFAM (African American Studies; except those of the first year); ANTH.",
        "Three courses from POLI, SOCY or a related subject.",
        "Three hours of a 300-level or higher course in Social or Behavioral Sciences from: AFAM "
        "(African American Studies); GEOG (Geography, with prior advisor approval only).",
        "Any course from AFAM (African American Studies); GEOG (Geography with approval).",
        "Business Electives must be 300-level or higher business courses in ACCT, or MGMT. "
        "Students must meet prerequisites and ask the department.",
    ],
)
def test_a_note_with_one_more_condition_is_no_list(note):
    assert _note_lists(f"1. {note}") == ()


@pytest.mark.parametrize(
    ("note", "level"),
    [
        ("A cognate of 12 hours. Courses must be 300-level or above and may be spread.", 300),
        ("Electives (6 credit hours): Select 2 courses at the 200-level or above.", 200),
        ("Select seven courses from POLI 300 or above. Note: One of them is POLI 315.", 300),
        ("Majors must select 13 hours of Biological Sciences courses 300-level or higher.", 300),
        # These are about some of the courses only.
        ("At least 2 courses from the major must be from the 500-level.", None),
        ("Select 27 hours, with at least 15 hours at the 400-level or above.", None),
        ("Must select 3 hours of Demo Studies courses 500-level or higher. The remaining courses "
         "may be at the 300 level.", None),
        ("Select a cognate. Courses must be 500-level or above. The other nine hours are free.",
         None),
        ("Three hours of 12 credit hours in all. Courses must be 500-level or above.", None),
        ("Students intending to take any other 500-level STAT courses should take STAT 515.", None),
    ],
)  # fmt: skip
def test_a_level_is_read_only_when_it_holds_for_every_course(note, level):
    assert [x.level for x in _note_levels(f"1. {note}")] == ([level] if level else [])


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("majors are required to complete four 300-level or higher courses in a foreign language.",
         (4, None, 300, True)),
        ("majors must complete a minimum of four 300-level or higher Arabic language courses.",
         (4, None, 300, True)),
        ("majors must complete four 300-level or higher Portuguese or Spanish language courses.",
         (4, None, 300, False)),
        ("majors complete four 300-level or higher courses in either French, German, or Italian. "
         "The language placement test decides where they begin.", (4, None, 300, True)),
        ("majors must complete four 300-level or higher courses. Specific languages may be "
         "required.", (4, None, 300, False)),
        ("students are required to complete 6 hours of a foreign language at the 300-level or "
         "higher.", (None, 6, 300, True)),
        ("majors must complete eleven 300-level or higher courses in a foreign language.",
         (11, None, 300, True)),
        ("majors must complete four 300-level or higher courses in chemistry.", None),
        ("majors must complete four 300-level or higher courses in finance. A foreign language is "
         "optional.", None),
        ("majors must complete four 300-level or higher courses in either finance or accounting. "
         "A foreign language is optional.", None),
    ],
)  # fmt: skip
def test_a_note_can_ask_for_courses_in_a_language(note, expected):
    found = [(x.courses, x.hours, x.level, x.one_language) for x in _languages(f"1. All {note}")]
    assert found == ([expected] if expected else [])


CORE_NOTE = (
    "The Carolina Core provides the common core of knowledge, skill and academic experience for "
    "all Carolina undergraduate students."
)


@pytest.mark.parametrize(
    ("note", "general"),
    [
        (CORE_NOTE, True),
        (f"{CORE_NOTE} Students in the College of Demos are required to demonstrate proficiency "
         "in one foreign language equivalent to the 121 course by 1) a score of two or "
         "better on the foreign language placement test; or 2) completion of the 109 and 110 "
         "courses in FREN, GERM, LATN, or SPAN or completion of the 121 course in another foreign "
         "language.", True),
        (f"{CORE_NOTE[:-1]}; only approved PSYC courses fill this slot.", False),
        ("Students in the College of Demos must demonstrate proficiency in one foreign language "
         "equivalent to the 122 course and take no DEMO course here.", False),
        (f"{CORE_NOTE} The Carolina Core AIU course must not be an MUSC course.", False),
        (f"{CORE_NOTE} A minor must have 18 hours.", False),
    ],
)  # fmt: skip
def test_a_general_note_leaves_its_slots_as_they_are(note, general):
    assert bool(_GENERAL.fullmatch(note)) == general


def test_lists_keep_the_number_of_their_note():
    notes = (
        "1. See your advisor. 2. Major Electives (6 hours): DEMO 317 or DEMO 500 or higher. "
        "3. Theory (3 hours): one approved course."
    )
    (found,) = _note_lists(notes)
    assert (found.mark, found.filter.courses) == ("2", ("DEMO 317",))
