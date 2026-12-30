from datetime import UTC, datetime

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import (
    CoreCredit,
    Course,
    MapItem,
    MapTerm,
    Program,
    RepeatRule,
    ScopeRef,
    SharingRule,
)
from gamecock.domain.prerequisites import PrereqAll, PrereqAny, PrereqCourse, PrereqOther
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
)
from pydantic import HttpUrl

from pipeline.build import _companion_links
from pipeline.crosscheck import compare_maps
from pipeline.fetch import Response, digest
from pipeline.maps import MapEvidence, NamedMap, parse_bulletin_maps, parse_map_tables
from pipeline.policies import apply_major_policies
from pipeline.prerequisites import parse_prerequisite
from pipeline.programs import ProgramEvidence, parse_program

NOW = datetime(2026, 12, 29, tzinfo=UTC)


def _response(url: str, html: str) -> Response:
    body = html.encode("utf-8")
    return Response(url=url, body=body, retrieved_at=NOW, sha256=digest(body))


def test_item3_cs_sharing_rules_exclude_core_ldc_major_and_electives_from_minor() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/cs-bscs/"
    college_url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/"
    program_resp = _response(
        url,
        """
        <html><body><div class="page_content">
          <p>No Carolina Core, Lower Division Computing, Computer Science Major, or
          Computer Science Elective course may be counted toward a minor or application area.
          All other degree-required courses and electives may be used for a minor.</p>
        </div></body></html>
        """,
    )
    college_resp = _response(
        college_url, "<html><body><div id='textcontainer'></div></body></html>"
    )
    source = program_resp.source()
    hours = HourRange(min=3, max=3)
    program = Program(
        id="computer-science-bscs",
        year="2026-2027",
        kind="major",
        title="Computer Science, B.S.C.S.",
        college="Molinaroli College of Engineering and Computing",
        total_hours=HourRange(min=120, max=120),
        requirements=(
            AllNode(
                id="carolina-core",
                label="Carolina Core",
                component="carolina_core",
                source_ids=(source.id,),
                children=(CourseNode(id="csce-390", label="CSCE 390", course="CSCE 390"),),
            ),
            AllNode(
                id="program-requirements",
                label="Program Requirements",
                component="program",
                source_ids=(source.id,),
                children=(
                    AllNode(
                        id="lower-division-computing",
                        label="Lower Division Computing",
                        children=(CourseNode(id="csce-145", label="CSCE 145", course="CSCE 145"),),
                    ),
                ),
            ),
            AllNode(
                id="major-requirements",
                label="Major Requirements",
                component="major",
                source_ids=(source.id,),
                children=(
                    AllNode(
                        id="major-courses",
                        label="Major Courses",
                        children=(CourseNode(id="csce-311", label="CSCE 311", course="CSCE 311"),),
                    ),
                    AnyNode(
                        id="major-electives-or-concentration",
                        label="Major electives or concentration",
                        children=(
                            CreditsNode(
                                id="subject-electives",
                                label="Subject electives",
                                required_hours=9,
                                filter=CourseFilter(courses=("CSCE 580",)),
                            ),
                            CourseNode(id="conc", label="AI", course="CSCE 580"),
                        ),
                    ),
                ),
            ),
        ),
        sources=(source,),
        trust="ingested",
    )
    updated, _ = apply_major_policies(program, program_resp, college_resp, (), None)
    minor_ref = ScopeRef(component="minor", where="others")
    assert set(updated.sharing) == {
        SharingRule(
            a=ScopeRef(node_id="carolina-core"),
            b=minor_ref,
            max_courses=0,
            note="Bulletin excludes this requirement from minor sharing.",
            source_id=source.id,
        ),
        SharingRule(
            a=ScopeRef(node_id="lower-division-computing"),
            b=minor_ref,
            max_courses=0,
            note="Bulletin excludes this requirement from minor sharing.",
            source_id=source.id,
        ),
        SharingRule(
            a=ScopeRef(node_id="major-courses"),
            b=minor_ref,
            max_courses=0,
            note="Bulletin excludes this requirement from minor sharing.",
            source_id=source.id,
        ),
        SharingRule(
            a=ScopeRef(node_id="major-electives-or-concentration"),
            b=minor_ref,
            max_courses=0,
            note="Bulletin excludes this requirement from minor sharing.",
            source_id=source.id,
        ),
    }
    assert hours.min == 3


def test_item4_college_repeat_rules_extracted() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/cs-bscs/"
    college_url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/"
    dept_url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/"
    program_resp = _response(url, "<html><body><div class='page_content'></div></body></html>")
    college_resp = _response(
        college_url,
        """
        <html><body><div id="textcontainer">
          <p>A student cannot repeat courses from the College of Engineering and Computing in
          which they earned a grade of C or better.</p>
          <p>A student that does not satisfactorily complete a degree-required College course
          within two attempts must change major.</p>
          <p>A student can repeat no more than four courses from the College.</p>
        </div></body></html>
        """,
    )
    dept_resp = _response(
        dept_url,
        """
        <html><body><div id="coursestextcontainer">
          <div data-coursecode="CSCE 145"></div>
          <div data-coursecode="ITEC 104"></div>
        </div></body></html>
        """,
    )
    source = program_resp.source()
    program = Program(
        id="computer-science-bscs",
        year="2026-2027",
        kind="major",
        title="Computer Science, B.S.C.S.",
        college="Molinaroli College of Engineering and Computing",
        total_hours=HourRange(min=120, max=120),
        requirements=(
            CourseNode(
                id="csce-145",
                label="CSCE 145",
                component="major",
                course="CSCE 145",
                source_ids=(source.id,),
            ),
        ),
        sources=(source,),
        trust="ingested",
    )
    updated, _ = apply_major_policies(program, program_resp, college_resp, (dept_resp,), None)
    assert updated.repeat_rules == (
        RepeatRule(
            subjects=("CSCE", "ITEC"),
            max_attempts=2,
            max_repeated_courses=4,
            no_repeat_at_or_above="C",
            source_id=college_resp.source().id,
        ),
    )


def test_item5_data_science_minor_or_pairs_are_not_flattened() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cse/ds-minor/"
    resp = _response(
        url,
        """
        <html><body>
          <h1 class="page-title">Data Science Minor</h1>
          <div id="requirementstextcontainer">
            <h2>Degree Requirements (18 Hours)</h2>
            <table class="sc_courselist">
              <tr class="areaheader">
                <td class="codecol">Minor Core Courses</td><td class="hourscol">12</td>
              </tr>
              <tr><td class="codecol">CSCE 106</td><td>Intro</td></tr>
              <tr class="areaheader">
                <td class="codecol">Minor Elective Courses</td><td class="hourscol">6</td>
              </tr>
              <tr><td>Select two courses from:</td><td></td></tr>
              <tr><td>Any of CSCE 567 not taken as a minor core course.</td><td></td></tr>
              <tr><td class="codecol">MATH 344</td><td>Applied Linear Algebra</td></tr>
              <tr class="orclass"><td class="codecol">or MATH 544</td><td>Linear Algebra</td></tr>
              <tr><td class="codecol">MATH 374</td><td>Discrete Structures</td></tr>
              <tr class="orclass"><td class="codecol">or MATH 574</td><td>Discrete Math I</td></tr>
            </table>
          </div>
        </body></html>
        """,
    )
    program, _ = parse_program(resp, year="2026-2027")
    electives_block = next(
        node for node in program.requirements if node.id == "minor-elective-courses"
    )
    assert isinstance(electives_block, AllNode)
    options = electives_block.children[0]
    assert isinstance(options, AnyNode)
    assert options.n == 2
    pair_sets = [
        {c.course for c in child.children if isinstance(c, CourseNode)}
        for child in options.children
        if isinstance(child, AnyNode)
    ]
    assert {"MATH 344", "MATH 544"} in pair_sets
    assert {"MATH 374", "MATH 574"} in pair_sets


def test_item6_bulletin_map_short_or_form_avoids_false_discrepancy() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/cs-bscs/"
    pdf_url = "https://sc.edu/about/offices_and_divisions/advising/documents/major_maps/2026-2027/2026_cs_map.pdf"
    bulletin_resp = _response(
        url,
        """
        <html><body><div id="majormaptextcontainer">
          <table class="sc_plangrid">
            <tbody>
              <tr>
                <td class="codecol">ENGL 462 - Technical Writing or 463 - Business Writing</td>
                <td class="hourscol">3</td>
              </tr>
            </tbody>
            <tfoot><tr><td>Total</td><td class="hourscol">3</td></tr></tfoot>
          </table>
        </div></body></html>
        """,
    )
    tabs = parse_bulletin_maps(bulletin_resp)
    assert len(tabs) == 1
    assert tabs[0].evidence.terms[0].items[0].courses == ("ENGL 462", "ENGL 463")

    bulletin_src = bulletin_resp.source()
    pdf_src = _response(pdf_url, "pdf").source(kind="major_map")
    advising = MapEvidence(
        source=pdf_src,
        terms=(
            MapTerm(
                index=1,
                items=(
                    MapItem(
                        label="ENGL 462 or ENGL 463",
                        hours=HourRange(min=3, max=3),
                        courses=("ENGL 462", "ENGL 463"),
                    ),
                ),
                published_hours=HourRange(min=3, max=3),
            ),
        ),
    )
    program = Program(
        id="cs",
        year="2026-2027",
        kind="major",
        title="CS",
        college="MCEC",
        total_hours=HourRange(min=3, max=3),
        requirements=(
            AnyNode(
                id="writing",
                label="Writing",
                component="program",
                source_ids=(bulletin_src.id,),
                children=(
                    CourseNode(id="e462", label="ENGL 462", course="ENGL 462"),
                    CourseNode(id="e463", label="ENGL 463", course="ENGL 463"),
                ),
            ),
        ),
        sources=(bulletin_src, pdf_src),
        trust="ingested",
    )
    courses = {
        code: Course(code=code, title=code, hours=HourRange(min=3, max=3), url=HttpUrl(url))
        for code in ("ENGL 462", "ENGL 463")
    }
    findings = compare_maps(
        program,
        ProgramEvidence(source=bulletin_src),
        (NamedMap(evidence=advising),),
        courses,
        tabs,
    )
    assert not any("ENGL 463" in item.detail for item in findings)


def test_item7_compare_maps_flags_pdf_min_grade_when_bulletin_unspecified() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/cs-bscs/"
    pdf_url = "https://sc.edu/about/offices_and_divisions/advising/documents/major_maps/2026-2027/2026_cs_map.pdf"
    bulletin_src = _response(url, "b").source()
    pdf_src = _response(pdf_url, "p").source(kind="major_map")
    program = Program(
        id="cs",
        year="2026-2027",
        kind="major",
        title="CS",
        college="MCEC",
        total_hours=HourRange(min=7, max=7),
        requirements=(
            AllNode(
                id="core",
                label="Carolina Core",
                component="carolina_core",
                source_ids=(bulletin_src.id,),
                children=(
                    CountNode(
                        id="sci",
                        label="SCI",
                        n=1,
                        filter=CourseFilter(outcomes=("SCI",)),
                    ),
                ),
            ),
            CourseNode(
                id="math-374",
                label="MATH 374",
                component="program",
                course="MATH 374",
                source_ids=(bulletin_src.id,),
            ),
        ),
        sources=(bulletin_src, pdf_src),
        trust="ingested",
    )
    advising = MapEvidence(
        source=pdf_src,
        terms=(
            MapTerm(
                index=2,
                items=(
                    MapItem(
                        label="Carolina Core SCI",
                        hours=HourRange(min=4, max=4),
                        outcome="SCI",
                        min_grade="C",
                    ),
                ),
            ),
            MapTerm(
                index=3,
                items=(
                    MapItem(
                        label="MATH 374",
                        hours=HourRange(min=3, max=3),
                        courses=("MATH 374",),
                        min_grade="C",
                    ),
                ),
            ),
        ),
    )
    courses = {
        "MATH 374": Course(
            code="MATH 374",
            title="Discrete Structures",
            hours=HourRange(min=3, max=3),
            url=HttpUrl(url),
        )
    }
    findings = compare_maps(
        program, ProgramEvidence(source=bulletin_src), (NamedMap(evidence=advising),), courses
    )
    details = [item.detail for item in findings if item.kind == "grade"]
    assert details == [
        "Minimum grade none in the bulletin's requirements and C in the major map: "
        "Carolina Core SCI, MATH 374."
    ]


def test_items8_12_13_program_gpa_concentration_forgiveness_and_discrepancy() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/cs/cs-bscs/"
    college_url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/"
    program_resp = _response(
        url,
        """
        <html><body><div class="page_content">
          <p>For the purpose of these policies, the following courses are used to determine
          the Program GPA for the Computer Science B.S.C.S. program: all Lower Division
          Computing, Computer Science Major, and Computer Science Elective courses, and
          CSCE 390.</p>
        </div></body></html>
        """,
    )
    college_resp = _response(
        college_url,
        """
        <html><body><div id="textcontainer">
          <p>The Molinaroli College of Engineering and Computing requires that students have a
          Program GPA of 2.00 or better. The Program GPA computation will include all repeated
          grades, with the exception of those for which the university approved grade forgiveness
          has been applied.</p>
        </div></body></html>
        """,
    )
    source = program_resp.source()
    program = Program(
        id="computer-science-bscs",
        year="2026-2027",
        kind="major",
        title="Computer Science, B.S.C.S.",
        college="Molinaroli College of Engineering and Computing",
        total_hours=HourRange(min=120, max=120),
        requirements=(
            AllNode(
                id="lower-division-computing",
                label="Lower Division Computing",
                component="program",
                source_ids=(source.id,),
                children=(CourseNode(id="csce-145", label="CSCE 145", course="CSCE 145"),),
            ),
            AllNode(
                id="major-requirements",
                label="Major Requirements",
                component="major",
                source_ids=(source.id,),
                children=(
                    AllNode(
                        id="major-courses",
                        label="Major Courses",
                        children=(CourseNode(id="csce-311", label="CSCE 311", course="CSCE 311"),),
                    ),
                    AnyNode(
                        id="major-electives-or-concentration",
                        label="Major electives or concentration",
                        children=(
                            CreditsNode(
                                id="subject-electives",
                                label="Subject electives",
                                required_hours=9,
                                filter=CourseFilter(courses=("CSCE 580",)),
                            ),
                            CourseNode(id="conc", label="AI", course="CSCE 580"),
                        ),
                    ),
                ),
            ),
        ),
        sources=(source,),
        trust="ingested",
    )
    updated, findings = apply_major_policies(program, program_resp, college_resp, (), None)
    assert len(updated.gpa_rules) == 1
    rule = updated.gpa_rules[0]
    assert rule.scope == "nodes"
    assert rule.node_ids == (
        "lower-division-computing",
        "major-courses",
        "major-electives-or-concentration",
    )
    assert rule.extra_courses == ("CSCE 390",)
    assert rule.apply_forgiveness is True
    assert college_resp.source() in updated.sources
    assert len(findings) == 1
    assert findings[0].kind == "rule"


def test_item9_prerequisite_groupings_and_ambiguity() -> None:
    assert parse_prerequisite("ECON 221 and ECON 222, or ECON 224") == PrereqAny(
        items=(
            PrereqAll(
                items=(
                    PrereqCourse(course="ECON 221"),
                    PrereqCourse(course="ECON 222"),
                )
            ),
            PrereqCourse(course="ECON 224"),
        )
    )
    assert parse_prerequisite(
        "D or better in CSCE 211 and D or better in either CSCE 145 or CSCE 106"
    ) == PrereqAll(
        items=(
            PrereqCourse(course="CSCE 211", min_grade="D"),
            PrereqAny(
                items=(
                    PrereqCourse(course="CSCE 145", min_grade="D"),
                    PrereqCourse(course="CSCE 106", min_grade="D"),
                )
            ),
        )
    )
    assert parse_prerequisite(
        "C or better in CSCE 145 or MATH 241, and at least one of CSCE 355, MATH 300 or MATH 374"
    ) == PrereqAll(
        items=(
            PrereqAny(
                items=(
                    PrereqCourse(course="CSCE 145", min_grade="C"),
                    PrereqCourse(course="MATH 241", min_grade="C"),
                )
            ),
            PrereqAny(
                items=(
                    PrereqCourse(course="CSCE 355", min_grade="C"),
                    PrereqCourse(course="MATH 300", min_grade="C"),
                    PrereqCourse(course="MATH 374", min_grade="C"),
                )
            ),
        )
    )
    assert parse_prerequisite(
        "C or better in MATH 241 and one of MATH 344 or MATH 544"
    ) == PrereqAll(
        items=(
            PrereqCourse(course="MATH 241", min_grade="C"),
            PrereqAny(
                items=(
                    PrereqCourse(course="MATH 344", min_grade="C"),
                    PrereqCourse(course="MATH 544", min_grade="C"),
                )
            ),
        )
    )
    assert parse_prerequisite(
        "C or better in both MATH 142 and either CSCE 106 or CSCE 146"
    ) == PrereqAll(
        items=(
            PrereqCourse(course="MATH 142", min_grade="C"),
            PrereqAny(
                items=(
                    PrereqCourse(course="CSCE 106", min_grade="C"),
                    PrereqCourse(course="CSCE 146", min_grade="C"),
                )
            ),
        )
    )
    # Truly ambiguous unparenthesized mixed operators stay unresolved.
    assert isinstance(parse_prerequisite("CSCE 145 and CSCE 146 or CSCE 215"), PrereqOther)
    # Trailing comma clause must not be folded into the OR branch.
    assert isinstance(
        parse_prerequisite("ECON 221 and ECON 222, or ECON 224, MATH 122 or MATH 141"),
        PrereqOther,
    )
    # Oxford-comma list after "and" must not turn the final item into an OR of the whole rule.
    assert isinstance(
        parse_prerequisite(
            "C or better in MATH 241 and two 500-level classes: MATH 525, MATH 531, or MATH 580"
        ),
        PrereqOther,
    )


def test_item10_pdf_map_laboratory_science_requirement_sets_sci_outcome() -> None:
    src = _response("https://sc.edu/major_maps/2026_cs_map.pdf", "pdf").source(kind="major_map")
    evidence = parse_map_tables(
        [
            [
                ["Course Subject and Title", "Hours", "Code"],
                ["Semester Four (4 Credit Hours)", "", ""],
                ["Laboratory Science Requirement5", "4", "PR"],
            ]
        ],
        src,
    )
    item = evidence.terms[0].items[0]
    assert item.label == "Laboratory Science Requirement"
    assert item.outcome == "SCI"


def test_cybersecurity_petition_node_is_optional() -> None:
    url = "https://academicbulletins.sc.edu/undergraduate/engineering-computing/iit/cyber-minor/"
    resp = _response(
        url,
        """
        <html><body>
          <h1 class="page-title">Cybersecurity Operations Minor</h1>
          <div id="requirementstextcontainer">
            <h2>Degree Requirements (3 Hours)</h2>
            <table class="sc_courselist">
              <tr>
                <td class="codecol">ITEC 245</td><td>Networking</td><td class="hourscol">3</td>
              </tr>
            </table>
            <p>In the event of conflict, students may petition the Department to substitute a
            different cybersecurity-related course for a required course in this minor.</p>
          </div>
        </body></html>
        """,
    )
    program, _ = parse_program(resp, year="2026-2027")
    petition = next(node for node in program.requirements if node.id == "petition-for-substitution")
    assert isinstance(petition, ManualNode)
    assert petition.optional is True


def test_item14_infers_core_sci_lecture_lab_companion_and_leaves_others_unlinked() -> None:
    biol_url = "https://academicbulletins.sc.edu/undergraduate/course-descriptions/biol/"
    russ_url = "https://academicbulletins.sc.edu/undergraduate/course-descriptions/russ/"
    biol_src = _response(biol_url, "biol").source()
    sci = (CoreCredit(outcome="SCI", effective_from="Fall 2013"),)
    courses = {
        "BIOL 101": Course(
            code="BIOL 101",
            title="Biological Principles I",
            hours=HourRange(min=3, max=3),
            core=sci,
            url=HttpUrl(biol_url),
        ),
        "BIOL 101L": Course(
            code="BIOL 101L",
            title="Biological Principles I Laboratory",
            hours=HourRange(min=1, max=1),
            core=sci,
            url=HttpUrl(biol_url),
        ),
        "RUSS 319": Course(
            code="RUSS 319",
            title="Nineteenth-Century Russian Literature in Translation",
            hours=HourRange(min=3, max=3),
            url=HttpUrl(russ_url),
        ),
        "RUSS 319L": Course(
            code="RUSS 319L",
            title="Nineteenth-Century Russian Literature in Russian",
            hours=HourRange(min=1, max=1),
            url=HttpUrl(russ_url),
        ),
    }
    inferred = _companion_links(
        courses,
        core_source_id="core-src",
        source_ids_by_url={biol_url: biol_src.id},
    )
    assert courses["BIOL 101"].companion == "BIOL 101L"
    assert courses["BIOL 101L"].companion == "BIOL 101"
    assert courses["BIOL 101"].corequisites is None
    assert courses["BIOL 101L"].corequisites is None
    assert courses["RUSS 319"].companion is None
    assert courses["RUSS 319L"].companion is None
    assert len(inferred) == 1
    assert inferred[0].lecture == "BIOL 101"
    assert inferred[0].lab == "BIOL 101L"
    assert inferred[0].source_ids == ("core-src", biol_src.id)
