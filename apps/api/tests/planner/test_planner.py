"""The planner's rules on small invented catalogs."""

import pytest
from audit.fixtures import A, B, C, D, course, credits, named, node, program, record, setup

import gamecock.planner.schedule as schedule
from gamecock.domain.student import (
    AuditRequest,
    Placement,
    PlanCheckRequest,
    PlanPreferences,
    PlanRequest,
)
from gamecock.planner import PlanInputError, check_plan, plan


def needs(code, **kwargs):
    return dict(op="course", course=code, **kwargs)


def text(words):
    return dict(op="other", text=words)


def ask(programs, courses, records=(), locked=(), audit=None, **prefs):
    request, catalog = setup(programs, records, courses, **(audit or {}))
    prefs = PlanPreferences(**({"start_term": "Fall 2027"} | prefs))
    return PlanRequest(audit=request, preferences=prefs, locked=tuple(locked)), catalog


def build(*args, **kwargs):
    return plan(*ask(*args, **kwargs))


def layout(result):
    return {t.term: [i.label for i in t.items] for t in result.terms}


def in_all(*codes, total=None):
    return program(*(named(c.lower().replace(" ", "-"), c) for c in codes), total=total or 3)


def test_prerequisites_come_first():
    courses = [course(A, prerequisites=needs(B)), course(B, prerequisites=needs(C)), course(C)]
    r = build([in_all(A, B, C)], courses)
    assert layout(r) == {"Fall 2027": [C], "Spring 2028": [B], "Fall 2028": [A]}
    assert r.outcome == "complete"
    assert [i.prerequisites for t in r.terms for i in t.items] == [
        "confirmed",
        "conditional",
        "conditional",
    ]


def test_a_prerequisite_outside_the_degree_is_added():
    r = build([in_all(A)], [course(A, prerequisites=needs(B, min_grade="C")), course(B)])
    assert layout(r) == {"Fall 2027": [B], "Spring 2028": [A]}
    assert r.terms[0].items[0].min_grade == "C"
    assert r.terms[0].items[0].satisfies == ()


def test_paired_courses_share_a_term():
    courses = [
        course(A, prerequisites=needs(B, concurrent=True)),
        course(B, corequisites=needs(A, concurrent=True)),
    ]
    assert layout(build([in_all(A, B)], courses)) == {"Fall 2027": [A, B]}


def test_the_alternative_that_fits_the_calendar_is_chosen():
    choice = node("choice", "any", n=1, children=[named("a", A), named("b", B)])
    courses = [course(A, seasons=["fall"]), course(B)]
    r = build([program(choice)], courses, start_term="Spring 2028")
    assert layout(r) == {"Spring 2028": [B]}
    assert r.terms[0].items[0].options == (A,)


def test_published_season_is_respected():
    r = build([in_all(A)], [course(A, seasons=["fall"])], start_term="Spring 2028")
    assert layout(r) == {"Spring 2028": [], "Fall 2028": [A]}
    assert r.terms[1].items[0].offering == "matches"


def test_credit_limits_count_courses_already_in_that_term():
    courses = [course(x) for x in (A, B, C)]
    now = record(C, status="in_progress", grade=None, term="Fall 2027")
    r = build([in_all(A, B, C)], courses, [now], max_hours=6)
    assert [t.hours for t in r.terms] == [3, 3]


def test_summers_are_used_only_when_asked():
    courses = [course(A, prerequisites=needs(B)), course(B, prerequisites=needs(C)), course(C)]
    r = build([in_all(A, B, C)], courses, include_summers=True)
    assert list(layout(r)) == ["Fall 2027", "Spring 2028", "Summer 2028"]
    r = build([in_all(A, B, C)], courses, include_summers=True, max_summer_hours=2)
    assert layout(r)["Summer 2028"] == []


def test_open_choices_stay_with_the_student():
    p = program(
        credits("aiu", 3, {"outcomes": ["AIU"]}, component="carolina_core"), named("a", A), total=6
    )
    courses = [course(A), course(B, core=[dict(outcome="AIU", effective_from="Fall 2020")])]
    r = build([p], courses)
    choice = next(i for i in r.terms[0].items if i.course is None)
    assert (choice.requirement, choice.outcome, choice.options) == ("main/aiu", "AIU", (B,))
    assert r.outcome == "conditional"
    assert r.open_items == ("Choose 3 hours for aiu: AIU.",)


def test_free_electives_fill_the_degree_exactly():
    p = program(
        named("a", A), credits("free", 0, fill_to_total=True, component="elective"), total=10
    )
    r = build([p], [course(A)])
    assert sum(t.hours for t in r.terms) == 10


def test_text_we_cannot_read_never_blocks_a_plan():
    r = build([in_all(A)], [course(A, prerequisites=text("Placement test"))])
    assert r.outcome == "conditional"
    assert r.terms[0].items[0].prerequisites == "unresolved"
    assert r.open_items == (f"{A}: confirm the prerequisite (Placement test).",)


def test_a_named_course_still_comes_before_one_that_allows_an_equivalent():
    rule = dict(op="any", items=[needs(B), text("equivalent")])
    r = build([in_all(A, B)], [course(A, prerequisites=rule), course(B)])
    assert layout(r) == {"Fall 2027": [B], "Spring 2028": [A]}
    # On its own, the equivalent is left for the student to confirm. B is not added.
    r = build([in_all(A)], [course(A, prerequisites=rule), course(B)])
    assert layout(r) == {"Fall 2027": [A]}
    assert r.outcome == "conditional"


def test_courses_named_in_unreadable_text_come_first_when_there_is_room():
    courses = [course(A, prerequisites=text(f"C or better in {B} or so")), course(B), course(C)]
    r = build([in_all(A, B, C)], courses, max_hours=6)
    assert A in layout(r)["Spring 2028"]
    assert B in layout(r)["Fall 2027"]


def test_only_one_of_two_exclusive_courses_is_planned():
    choice = node(
        "choice", "any", n=2, children=[named("a", A), named("b", B), named("c", C)]
    )  # fmt: skip
    courses = [course(A, mutually_exclusive_with=[B]), course(B), course(C)]
    labels = layout(build([program(choice, total=6)], courses))["Fall 2027"]
    assert C in labels
    assert len(labels) == 2


def test_a_low_grade_is_retaken():
    p = program(named("a", A, min_grade="C"))
    r = build([p], [course(A)], [record(A, grade="D")])
    assert layout(r) == {"Fall 2027": [A]}
    assert r.outcome == "complete"
    assert build([p], [course(A)], [record(A, grade="C")]).terms == ()


def test_a_retake_for_a_prerequisite_keeps_the_finished_credit():
    # A counts with a D, but B needs a C in it. The plan retakes A and adds no hours for it.
    p = program(named("a", A), named("b", B), total=6)
    courses = [course(A), course(B, prerequisites=needs(A, min_grade="C"))]
    r = build([p], courses, [record(A, grade="D")])
    assert layout(r) == {"Fall 2027": [A], "Spring 2028": [B]}
    assert not r.unmet
    assert not any(i.problems for t in r.terms for i in t.items)


def test_an_alternative_that_rests_on_an_undecided_grade_is_left_open():
    pick = node("pick", "any", children=[named("a", A, min_grade="C"), named("b", B)])
    r = build([program(pick)], [course(A), course(B)], [record(A, grade="S")])
    assert r.terms == ()
    assert any("Confirm that your grade" in x for x in r.open_items)


def test_the_official_map_outranks_a_prerequisite_it_does_not_meet():
    entry = dict(label=A, hours={"min": 3, "max": 3}, courses=[A])
    p = program(named("a", A), major_map=[dict(index=1, items=[entry])])
    r = build([p], [course(A, prerequisites=needs(B)), course(B)])
    assert layout(r) == {"Fall 2027": [A]}
    assert r.outcome == "conditional"
    assert "official major map" in r.open_items[0]


def test_the_plan_follows_the_order_of_the_map():
    def entry(code):
        return dict(label=code, hours={"min": 3, "max": 3}, courses=[code])

    p = program(
        *(named(c.lower().replace(" ", "-"), c) for c in (A, B, C, D)),
        total=12,
        major_map=[
            dict(index=1, items=[entry(D), entry(B)]),
            dict(index=2, items=[entry(C), entry(A)]),
        ],
    )
    r = build([p], None, max_hours=6)
    assert layout(r) == {"Fall 2027": [B, D], "Spring 2028": [A, C]}


def test_locks_and_locked_terms_hold():
    lock = Placement(course=A, term="Spring 2028")
    r = build(
        [in_all(A, B)], None, locked=[lock], locked_terms=("Fall 2027",), max_hours=3
    )  # fmt: skip
    assert layout(r) == {"Fall 2027": [], "Spring 2028": [A], "Fall 2028": [B]}
    assert r.terms[1].items[0].locked
    assert not r.terms[2].items[0].locked


def test_a_locked_choice_keeps_its_term_and_hours():
    p = program(credits("free", 6, component="elective"), total=6)
    lock = Placement(requirement="main/free", hours=4, term="Spring 2028")
    r = build([p], None, locked=[lock], max_hours=4)
    spring = next(t for t in r.terms if t.term == "Spring 2028")
    assert [(i.requirement, i.hours, i.locked) for i in spring.items] == [("main/free", 4, True)]


def test_an_impossible_plan_names_the_settings_in_conflict():
    courses = [course(A, prerequisites=needs(B)), course(B), course(C)]
    r = build(
        [in_all(A, B, C)], courses, locked=[Placement(course=A, term="Fall 2027")], max_terms=4
    )
    assert r.outcome == "infeasible"
    assert r.terms == ()
    assert r.blockers == (
        "Finish in 4 terms, from Fall 2027 to Spring 2029",
        f"{A} is locked in Fall 2027",
    )
    r = build([in_all(A, B, C)], None, max_hours=3, max_terms=2)
    assert "At most 3 hours in a fall or spring term" in r.blockers


def test_running_out_of_work_claims_nothing(monkeypatch):
    monkeypatch.setattr(schedule, "SEARCH_LIMIT", 0.0)
    r = build([in_all(A, B)], None)
    assert (r.outcome, r.terms, r.blockers) == ("search_limit", (), ())


def test_rules_we_could_not_structure_are_listed_not_met():
    p = program(named("a", A), node("m", "manual", reason="Portfolio review"), total=6)
    r = build([p], [course(A)])
    assert r.outcome == "conditional"
    assert any("Portfolio review" in x for x in r.open_items)
    assert any("3 more hours needed for degree hours" in x for x in r.open_items)


@pytest.mark.parametrize(
    "lock",
    [
        Placement(course="NONE 101", term="Fall 2027"),
        Placement(course=A, term="Fall 2050"),
        Placement(requirement="main/nothing", term="Fall 2027"),
    ],
)
def test_locks_that_make_no_sense_are_refused(lock):
    with pytest.raises(PlanInputError):
        build([in_all(A)], None, locked=[lock])


# Checking an edited plan


def edited(programs, courses, moves, records=(), **prefs):
    request, catalog = ask(programs, courses, records, **prefs)
    return check_plan(
        PlanCheckRequest(
            audit=request.audit,
            preferences=request.preferences,
            placements=tuple(Placement(course=c, term=t) for c, t in moves),
        ),
        catalog,
    )


FALL, SPRING = "Fall 2027", "Spring 2028"


@pytest.mark.parametrize(
    ("course_rules", "moves", "records", "message"),
    [
        ({A: {"prerequisites": needs(B)}}, [(A, FALL), (B, FALL)], [], "Missing prerequisite"),
        ({A: {"corequisites": needs(B)}}, [(A, FALL), (B, SPRING)], [], "Missing corequisite"),
        ({A: {"seasons": ["spring"]}}, [(A, FALL), (B, FALL)], [], "offered in spring only"),
        ({}, [(A, FALL), (A, SPRING), (B, FALL)], [], "more than once"),
        ({A: {"cross_listed": [C]}}, [(A, FALL), (B, FALL)], [record(C)], "no new credit"),
        ({A: {"mutually_exclusive_with": [C]}}, [(A, FALL), (B, FALL)], [record(C)], "no new"),
        ({}, [("NONE 101", FALL), (A, FALL), (B, FALL)], [], "not in this catalog"),
    ],
)
def test_each_conflict_is_shown_on_its_course(course_rules, moves, records, message):
    courses = [course(c, **course_rules.get(c, {})) for c in (A, B, C)]
    r = edited([in_all(A, B)], courses, moves, records)
    assert r.outcome == "needs_changes"
    found = [x for t in r.terms for i in t.items for x in i.problems]
    assert any(message in x for x in found)


def test_an_edited_plan_reports_overload_and_missing_requirements():
    r = edited([in_all(A, B, C)], None, [(A, FALL), (B, FALL)], max_hours=5)
    assert r.terms[0].problems == ("6 hours is over your limit of 5.",)
    assert any("Take DEMO 203" in x for x in r.unmet)


def test_a_built_plan_passes_the_check_unchanged():
    courses = [course(A, prerequisites=needs(B)), course(B)]
    request, catalog = ask([in_all(A, B)], courses)
    first = plan(request, catalog)
    again = check_plan(
        PlanCheckRequest(
            audit=AuditRequest.model_validate(request.audit.model_dump()),
            preferences=request.preferences,
            placements=tuple(
                Placement(course=i.course, requirement=i.requirement, hours=i.hours, term=t.term)
                for t in first.terms
                for i in t.items
            ),
        ),
        catalog,
    )
    assert again == first


def test_hours_no_plan_can_reach_are_excused_when_building_and_when_checking():
    short = node("block", "all", children=[named("a", A)], hours={"min": 6, "max": 6})
    request, catalog = ask([program(short, named("b", B), total=6)], [course(A), course(B)])
    built = plan(request, catalog)
    assert built.outcome == "conditional"
    assert any("3 more hours" in x for x in built.open_items)

    def check(*codes):
        rows = [Placement(course=c, term="Fall 2027") for c in codes]
        prefs = request.preferences
        return check_plan(
            PlanCheckRequest(audit=request.audit, preferences=prefs, placements=rows), catalog
        )

    assert (check(A, B).outcome, check(A, B).open_items) == ("conditional", built.open_items)
    assert check(A).outcome == "needs_changes"

    # When electives could reach the hours, the student still has something to add.
    free = credits("free", 0, fill_to_total=True, component="elective")
    request, catalog = ask([program(named("a", A), free, total=6)], [course(A), course(B)])
    assert check(A).outcome == "needs_changes"
