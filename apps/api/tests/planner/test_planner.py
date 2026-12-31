"""The planner's rules on small invented catalogs."""

import pytest
from audit.fixtures import A, B, C, D, course, credits, named, node, program, record, setup

import gamecock.planner as planner
import gamecock.planner.schedule as schedule
from gamecock.audit import audit as run_audit
from gamecock.audit.normalize import normalize, select_programs
from gamecock.domain.student import (
    AuditRequest,
    Placement,
    PlanCheckRequest,
    PlanPreferences,
    PlanRequest,
)
from gamecock.planner import PlanInputError, check_plan, plan
from gamecock.planner.pool import Builder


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


def test_a_course_that_ends_too_late_leaves_the_other_prerequisite_open():
    either = dict(op="any", items=[needs(B), needs(C)])
    late = record(C, status="in_progress", grade=None, term="Spring 2028")
    r = build([in_all(A)], [course(A, prerequisites=either), course(B), course(C)], [late],
              max_terms=2)  # fmt: skip
    assert layout(r) == {"Fall 2027": [B], "Spring 2028": [A]}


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


def test_a_course_near_its_credit_cap_still_fills_its_term():
    # Only 1 of the 3 hours counts for the degree, but the student sits through all 3.
    p = program(credits("c", 4, {"courses": [A]}), named("b", B), total=7)
    courses = [course(A, repeatable=True, max_degree_hours=4), course(B)]
    r = build([p], courses, [record(A)], max_hours=4)
    assert [t.hours for t in r.terms] == [3, 3]
    assert r.outcome == "complete"


def test_a_published_substitution_is_used_only_when_nothing_else_fits():
    choice = node("choice", "any", children=[named("a", A), named("b", B, fallback=True)])
    courses = [course(A, seasons=["fall"]), course(B)]
    r = build([program(choice)], courses, start_term="Spring 2028")
    assert layout(r) == {"Spring 2028": [], "Fall 2028": [A]}
    r = build([program(choice)], courses, start_term="Spring 2028", max_terms=1)
    assert layout(r) == {"Spring 2028": [B]}


def test_a_substitution_is_not_made_to_save_a_term():
    # B is needed anyway and could stand in for A, but A fits one term later.
    choice = node("choice", "any", children=[named("a", A), named("s", B, fallback=True)])
    other = program(named("b", B), pid="second", total=3)
    r = build([program(choice), other], [course(A), course(B)], max_hours=3)
    assert sorted(x for row in layout(r).values() for x in row) == [A, B]


def test_a_required_course_cannot_be_locked_as_an_open_choice():
    lock = Placement(requirement="main/demo-201", term="Fall 2027")
    with pytest.raises(PlanInputError, match="Lock the course"):
        build([in_all(A)], None, locked=[lock])


def test_more_locked_choices_than_a_requirement_holds_are_named():
    p = program(credits("aiu", 3, {"outcomes": ["AIU"]}, component="carolina_core"))
    locks = [Placement(requirement="main/aiu", term=t) for t in ("Fall 2027", "Spring 2028")]
    r = build([p], None, locked=locks)
    assert r.outcome == "infeasible"
    assert set(r.blockers) == {"aiu is locked in Fall 2027", "aiu is locked in Spring 2028"}


def test_a_locked_choice_goes_before_a_course_that_could_fill_its_place():
    p = program(credits("pick", 3, {"ranges": [dict(subject="DEMO")]}), named("a", A), total=6)
    courses = [course(A, prerequisites=needs(B)), course(B)]
    r = build([p], courses, locked=[Placement(requirement="main/pick", term="Fall 2027")])
    assert layout(r) == {"Fall 2027": [B, "pick"], "Spring 2028": [A]}
    assert not any(i.problems for t in r.terms for i in t.items)


def test_the_map_outranks_a_prerequisite_but_not_a_corequisite():
    entry = dict(label=A, hours={"min": 3, "max": 3}, courses=[A])
    p = program(named("a", A), major_map=[dict(index=1, items=[entry])])
    courses = [course(A, prerequisites=needs(B), corequisites=needs(C)), course(B), course(C)]
    r = build([p], courses)
    assert layout(r) == {"Fall 2027": [A, C]}
    assert "official major map" in r.open_items[0]


def test_a_prerequisite_that_names_a_range_adds_a_course_from_it():
    span = dict(op="range", range=dict(subject="DEMO", min_number=202, max_number=204))
    courses = [
        course(A, prerequisites=span),
        course(B, prerequisites=needs("DEMO 300")),
        course(C),
        course(D),
        course("DEMO 300"),
    ]
    r = build([in_all(A)], courses)
    assert layout(r) == {"Fall 2027": [C], "Spring 2028": [A]}
    assert r.terms[0].items[0].options == (B, D)


def test_a_pair_that_allows_an_equivalent_comes_first_when_both_are_planned():
    pair = dict(op="all", items=[needs(A), needs(B)])
    rule = dict(op="any", items=[pair, text("equivalent")])
    courses = [course(A), course(B), course(C, prerequisites=rule)]
    lock = Placement(course=C, term="Fall 2027")
    r = build([in_all(A, B, C)], courses, locked=[lock], max_terms=3)
    assert r.outcome == "infeasible"
    r = build([in_all(A, B, C)], courses)
    assert layout(r)["Spring 2028"] == [C]


def test_core_credit_that_starts_later_is_not_relied_on():
    core = [
        dict(outcome="AIU", effective_from="Fall 2020", overlay_with=["GHS"]),
        dict(outcome="GHS", effective_from="Fall 2028", overlay_with=["AIU"]),
    ]
    rules = {"courses": [A], "outcomes": ["AIU"], "match": "any"}
    p = program(
        credits("a", 3, rules, component="carolina_core"),
        credits("ghs", 3, {"outcomes": ["GHS"]}, component="carolina_core"),
    )
    r = build([p], [course(A, core=core)])
    assert sorted(i.label for i in r.terms[0].items) == ["a", "ghs"]
    r = build([p], [course(A, core=core)], locked=[Placement(course=A, term="Fall 2028")])
    assert [i.label for t in r.terms for i in t.items] == [A]


def test_a_plan_can_reach_the_last_year_a_term_can_name():
    assert layout(build([in_all(A)], None, start_term="Fall 2099")) == {"Fall 2099": [A]}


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


@pytest.mark.parametrize("rules", [{}, {"mutually_exclusive_with": [C]}])
def test_a_course_under_way_cannot_be_planned_again(rules):
    now = record(C if rules else A, status="in_progress", grade=None, term=FALL)
    courses = [course(A, **rules), course(B), course(C)]
    r = edited([in_all(A, B)], courses, [(A, SPRING), (B, FALL)], [now])
    assert r.outcome == "needs_changes"
    assert "no new credit" in r.terms[1].items[0].problems[0]


def test_a_corequisite_passes_its_grade_on():
    courses = [course(A, corequisites=needs(B, min_grade="C")), course(B)]
    r = edited([in_all(A, B)], courses, [(A, FALL), (B, FALL)])
    assert r.terms[0].items[1].min_grade == "C"


def checked(programs, courses, *placements):
    request, catalog = ask(programs, courses)
    return check_plan(
        PlanCheckRequest(
            audit=request.audit, preferences=request.preferences, placements=placements
        ),
        catalog,
    )


def test_missing_electives_are_not_excused_by_a_block_that_cannot_add_up():
    short = node("block", "all", children=[named("a", A)], hours={"min": 6, "max": 6})
    free = credits("free", 0, fill_to_total=True, component="elective")
    programs, courses = [program(short, free, total=9)], [course(A), course(B)]
    r = checked(programs, courses, Placement(course=A, term=FALL))
    assert r.outcome == "needs_changes"
    assert any("free" in x for x in r.unmet)


def test_an_advisor_rule_excuses_only_the_block_it_is_in():
    ask_first = node("m", "manual", reason="Portfolio review")
    either = node("either", "any", children=[named("a", A), named("b", B)])
    block = node("block", "all", children=[either], hours={"min": 6, "max": 6})
    programs, courses = [program(block, ask_first, total=6)], [course(A), course(B, 6)]
    r = checked(programs, courses, Placement(course=A, term=FALL))
    assert r.outcome == "needs_changes"
    assert any("block" in x for x in r.unmet)
    r = checked(programs, courses, Placement(course=B, term=FALL))
    assert r.outcome == "conditional"


def test_a_substitution_that_does_not_fit_the_terms_changes_nothing():
    first = node("first", "all", children=[named("a", A)], hours={"min": 6, "max": 6})
    pair = [named("b", B), named("c", C)]
    other = node("other", "all", children=pair, hours={"min": 6, "max": 6}, fallback=True)
    p = program(node("pick", "any", children=[first, other]))
    courses = [course(A), course(B, seasons=["fall"]), course(C)]
    request, catalog = ask([p], courses, start_term=SPRING, max_terms=1)
    assert plan(request, catalog).outcome == "conditional"
    here = Placement(course=A, term=SPRING)
    sent = PlanCheckRequest(audit=request.audit, preferences=request.preferences, placements=[here])
    assert check_plan(sent, catalog).outcome == "conditional"
    # With a fall in reach the substitution fits, so missing the hours is not excused.
    prefs = request.preferences.model_copy(update={"max_terms": 2})
    again = sent.model_copy(update={"preferences": prefs})
    assert check_plan(again, catalog).outcome == "needs_changes"


def test_hours_that_only_a_lock_puts_out_of_reach_are_not_excused():
    either = node("either", "any", children=[named("a", A), named("b", B)])
    block = node("block", "all", children=[either], hours={"min": 6, "max": 6})
    courses = [course(A, mutually_exclusive_with=[B]), course(B, 6)]
    lock = Placement(course=A, term=FALL)
    r = build([program(block, total=6)], courses, locked=[lock])
    assert (r.outcome, r.blockers) == ("infeasible", (f"{A} is locked in {FALL}",))


def test_a_lock_that_worsens_an_unavoidable_shortfall_is_named():
    lone = node("lone", "all", children=[named("c", C)], hours={"min": 6, "max": 6})
    either = node("either", "any", children=[named("a", A), named("b", B)])
    block = node("block", "all", children=[either], hours={"min": 6, "max": 6})
    courses = [course(A, mutually_exclusive_with=[B]), course(B, 6), course(C)]
    programs = [program(lone, block, total=6)]
    assert build(programs, courses).outcome == "conditional"
    r = build(programs, courses, locked=[Placement(course=A, term=FALL)])
    assert (r.outcome, r.blockers) == ("infeasible", (f"{A} is locked in {FALL}",))


def test_a_shortfall_is_not_excused_when_the_search_ran_out(monkeypatch):
    first = node("first", "all", children=[named("a", A)], hours={"min": 6, "max": 6})
    pair = [named("b", B), named("c", C)]
    other = node("other", "all", children=pair, hours={"min": 6, "max": 6}, fallback=True)
    p = program(node("pick", "any", children=[first, other]))
    courses = [course(A), course(B, seasons=["fall"]), course(C)]
    request, catalog = ask([p], courses, start_term=SPRING, max_terms=1)
    sent = PlanCheckRequest(
        audit=request.audit,
        preferences=request.preferences,
        placements=[Placement(course=A, term=SPRING)],
    )
    assert check_plan(sent, catalog).outcome == "conditional"
    monkeypatch.setattr(planner, "_find", lambda *_: schedule.Outcome("search_limit"))
    assert check_plan(sent, catalog).outcome == "needs_changes"


def test_a_choice_nobody_needs_is_reported():
    wanted = Placement(requirement="main/aiu", term=FALL)
    p = program(credits("aiu", 3, {"outcomes": ["AIU"]}, component="carolina_core"))
    r = checked([p], None, wanted, wanted)
    assert [i.problems for i in r.terms[0].items].count(()) == 1
    r = checked([in_all(A)], None, Placement(requirement="main/demo-201", term=FALL))
    assert f"Plan {A} itself" in r.terms[0].items[0].problems[0]


def test_an_empty_plan_and_a_term_in_the_past_are_judged():
    r = checked([in_all(A)], None)
    assert (r.outcome, r.terms) == ("needs_changes", ())
    r = checked([in_all(A)], None, Placement(course=A, term="Spring 2027"))
    assert "before the start" in r.terms[0].problems[0]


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


def test_a_prerequisite_that_left_the_catalog_is_for_an_advisor():
    r = build([in_all(A)], [course(A, prerequisites=needs("GONE 101"))])
    assert (layout(r), r.outcome) == ({"Fall 2027": [A]}, "conditional")
    assert r.open_items == (f"{A}: confirm the prerequisite (GONE 101).",)
    # Next to a course that still exists, it is no way around that course.
    rule = dict(op="any", items=[needs(B), needs("GONE 101")])
    courses = [course(A, prerequisites=rule), course(B)]
    assert layout(build([in_all(A)], courses)) == {"Fall 2027": [B], "Spring 2028": [A]}
    had = record("GONE 101", term="Fall 2020")
    assert layout(build([in_all(A)], courses, [had])) == {"Fall 2027": [A]}


def test_a_retired_prerequisite_still_being_taken_has_to_finish_first():
    rule = dict(op="any", items=[needs(B), needs("GONE 101")])
    p = in_all(A)
    for term in ("Fall 2027", "Spring 2028"):
        taking = record("GONE 101", grade=None, status="in_progress", term=term)
        # With the other course still on offer, the plan takes that one or waits.
        r = build([p], [course(A, prerequisites=rule), course(B)], [taking])
        assert A not in layout(r).get("Fall 2027", [])
        # Alone, the plan can only wait.
        r = build([p], [course(A, prerequisites=needs("GONE 101"))], [taking])
        first = next(term for term, codes in layout(r).items() if A in codes)
        assert first == ("Spring 2028" if term == "Fall 2027" else "Fall 2028")


def test_a_low_numbered_course_counts_where_a_program_names_it():
    recital, other = "MUSC 100L", "DEMO 100"
    courses = [course(recital, 1), course(other), course(A)]
    p = program(named("recital", recital), credits("free", 3), total=4)
    r = build([p], courses, [record(other), record(A)])
    assert (layout(r), r.outcome) == ({"Fall 2027": [recital]}, "complete")
    r = build([p], courses, [record(other), record(recital, credits=1)])
    assert r.outcome == "conditional"  # Three elective hours are still a choice.


def test_a_low_numbered_course_counts_for_nothing_but_the_rule_that_names_it():
    low = "DEMO 100"
    core = [{"outcome": "AIU", "effective_from": "Fall 2020"}]
    courses = [course(low, core=core), course(A, core=core), course(B)]
    aiu = credits("aiu", 3, {"outcomes": ["AIU"]}, component="carolina_core")
    major, minor = program(aiu), program(named("low", low), pid="minor", kind="minor")
    r = build([major, minor], courses, [record(low, term="Fall 2026")])
    assert r.outcome == "conditional"
    assert [i.label for t in r.terms for i in t.items] == ["aiu"]


def test_a_low_numbered_lab_does_not_count_through_its_lecture():
    lab = "DEMO 100L"
    courses = [course(A, companion=lab), course(lab, 1, companion=A)]
    minor = program(named("lab", lab), pid="minor", kind="minor")
    taken = [record(A), record(lab, credits=1)]

    def status(*codes):
        block = credits("both", 4, {"courses": codes, "bundle_companions": True})
        request, catalog = ask([program(block), minor], courses, taken)
        found = {
            p.program_id: p.requirements[0] for p in run_audit(request.audit, catalog).programs
        }
        return found["main"].status, found["main"].hours_applied

    assert status(A) == ("partial", 3)
    assert status(A, lab) == ("complete", 4)


def test_a_low_numbered_course_can_be_a_published_prerequisite():
    p = program(named("a", A), prerequisites=named("low", "DEMO 100"))
    courses = [course("DEMO 100"), course(A)]
    r = build([p], courses, [record("DEMO 100")])
    assert (layout(r), r.outcome) == ({"Fall 2027": [A]}, "complete")
    assert layout(build([p], courses))["Fall 2027"] == ["DEMO 100", A]


def test_a_summer_course_in_a_plan_without_summers_is_named():
    courses = [course(A, seasons=["summer"])]
    r = build([in_all(A)], courses)
    assert r.blockers == (f"{A} is offered only in summer, and this plan has no summer terms",)
    assert layout(build([in_all(A)], courses, include_summers=True))["Summer 2028"] == [A]
    # With summers on, the plan is only too short to reach one.
    r = build([in_all(A)], courses, include_summers=True, max_terms=1)
    assert r.blockers[0].startswith("Finish in 1 term")


def test_a_plan_keeps_the_option_it_finishes():
    # Both options need an advisor. An audit alone would count the hours nobody knows in option
    # one as more work than the course that is missing in option two.
    review = node("m", "manual", reason="Chosen with an advisor")
    one = node("one", "all", children=[named("a", A), review], hours={"min": 12, "max": 12})
    known = [named("b", B), node("n", "manual", reason="Chosen with an advisor")]
    two = node("two", "all", children=known, hours={"min": 3, "max": 3})
    programs = [program(node("pick", "any", children=[one, two]))]
    r = checked(programs, None, Placement(course=A, term=FALL))
    assert (r.outcome, r.unmet) == ("conditional", ())


def test_residence_hours_inside_an_advisor_rule_are_an_open_question():
    review = node("m", "manual", reason="Chosen with an advisor")
    block = node("block", "all", children=[named("a", A), review], hours={"min": 12, "max": 12})
    regs = dict(major_residency_share=0.5)
    request, catalog = setup([program(block)], [], None, regs=regs)
    prefs = PlanPreferences(start_term=FALL)
    r = plan(PlanRequest(audit=request, preferences=prefs), catalog)
    assert (r.outcome, r.unmet) == ("conditional", ())
    assert any("cover the last 3 hours of major hours in residence" in x for x in r.open_items)


def slot(key, n, **more):
    """A slot of a major map: a number of courses, and no word on which ones count."""
    fits = more.pop("filter", {"ranges": [{}]})
    places = {"n": n, "filter": fits, "assume": more.pop("assume", fits)}
    hours = more.pop("hours", {"min": 3 * n, "max": 3 * n})
    made = node(key, "manual", reason="Ask.", places=places, hours=hours, **more)
    return made | {"label": "Cognate Course"}


def test_a_slot_for_unnamed_courses_gets_room_in_the_plan():
    free = credits("free", 3, fill_to_total=True, component="elective")
    seven = {"min": 7, "max": 8}
    r = build(
        [program(named("a", A), slot("cognate", 2, hours=seven), free, total=16)], [course(A)]
    )
    items = [i for t in r.terms for i in t.items]
    assert sorted(i.hours for i in items if i.requirement == "main/cognate") == [3, 4]
    assert sum(i.hours for i in items) == 16
    assert r.outcome == "conditional"
    assert any("Cognate Course" in line for line in r.open_items)


def test_a_course_the_student_has_is_assumed_to_fill_a_slot():
    demo = {"ranges": [{"subject": "DEMO", "min_number": 202}]}
    p = program(named("a", A), slot("cognate", 2, filter=demo, min_grade="C"), total=9)
    done = [record(B), record(C, grade="D")]
    request, catalog = ask([p], [course(x) for x in (A, B, C, D)], done)
    r = plan(request, catalog)
    choices = [i for t in r.terms for i in t.items if i.requirement]
    assert len(choices) == 1
    assumed = f"This plan assumes that {B} counts for Cognate Course. Ask your advisor."
    assert assumed in r.open_items
    # The student swaps the choice for a course. It fills the same slot.
    sent = PlanCheckRequest(
        audit=request.audit,
        preferences=request.preferences,
        placements=[Placement(course=i.course or D, term=t.term) for t in r.terms for i in t.items],
    )
    checked = check_plan(sent, catalog)
    assert checked.outcome == "conditional"
    assert not checked.unmet
    assert assumed.replace(B, D) in checked.open_items
    # An audit assumes nothing.
    audited = run_audit(request.audit, catalog)
    assert {x.code for x in audited.unused} == {B, C}


def test_a_rule_that_is_not_a_slot_cannot_be_planned():
    rule = node("rule", "manual", reason="Ask.", hours={"min": 3, "max": 3})
    lock = Placement(requirement="main/rule", term="Fall 2027")
    with pytest.raises(PlanInputError):
        build([program(named("a", A), rule)], [course(A)], locked=[lock])


def test_a_rule_about_an_unconfirmed_course_waits_with_it():
    core = named("core", A, component="carolina_core", min_grade="C")
    rule = node("rule", "count", n=1, filter={"courses": [A]}, applied_in="carolina_core",
                co_satisfy=True)  # fmt: skip
    request, catalog = ask([program(core, rule)], [course(A)], [record(A, grade="S")])
    built = plan(request, catalog)
    assert built.outcome == "conditional"
    assert any(line.startswith(f"Confirm that your grade in {A}") for line in built.open_items)
    sent = PlanCheckRequest(audit=request.audit, preferences=request.preferences, placements=[])
    assert check_plan(sent, catalog).open_items == built.open_items


def test_a_longer_course_does_not_take_the_place_of_a_choice():
    # B is there for A. It has more hours than the choice, but the choice was made for the slot.
    courses = [course(A, prerequisites=needs(B)), course(B, 4)]
    r = build([program(named("a", A), slot("cognate", 1), total=12)], courses)
    assert not [p for t in r.terms for i in t.items for p in i.problems]
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/cognate"]


def test_a_slot_without_a_hint_takes_only_what_the_student_plans():
    p = program(named("a", A), slot("theory", 1, filter=None), total=6)
    request, catalog = ask([p], [course(x) for x in (A, B, D)], [record(B)])
    r = plan(request, catalog)
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/theory"]
    assert not any("assumes" in line for line in r.open_items)
    placed = [Placement(course=x, term="Fall 2027") for x in (A, D)]
    sent = PlanCheckRequest(
        audit=request.audit, preferences=request.preferences, placements=placed
    )  # fmt: skip
    checked = check_plan(sent, catalog)
    assert (checked.outcome, checked.unmet) == ("conditional", ())
    assert any(f"assumes that {D} counts" in line for line in checked.open_items)


def test_a_course_planned_for_another_one_does_not_fill_a_slot_without_a_hint():
    # Seen in Elementary Education: the seminar beside an internship is no science course.
    p = program(named("a", A), slot("theory", 1, filter=None), total=6)
    request, catalog = ask([p], [course(A, corequisites=needs(B)), course(B)])
    placed = [Placement(course=x, term="Fall 2027") for x in (A, B)]
    sent = PlanCheckRequest(
        audit=request.audit, preferences=request.preferences, placements=placed
    )  # fmt: skip
    checked = check_plan(sent, catalog)
    assert checked.outcome == "needs_changes"
    assert any("Cognate Course: 1 more course needed." in line for line in checked.unmet)


def test_a_lecture_and_its_lab_fill_a_slot_together():
    lab = f"{B}L"
    pairs = {"courses": [B, lab], "bundle_companions": True}
    four = {"min": 4, "max": 4}
    p = program(named("a", A), slot("science", 1, filter=pairs, hours=four), total=7)
    courses = [course(A), course(B, companion=lab), course(lab, 1, companion=B)]
    r = build([p], courses, [record(B), record(lab, credits=1)])
    assert layout(r) == {"Fall 2027": [A]}
    assert any(f"assumes that {B} and {lab} count" in line for line in r.open_items)
    # The lecture alone is an hour short.
    alone = build([p], courses, [record(B)])
    assert [i.hours for t in alone.terms for i in t.items if i.requirement] == [4]


def test_a_listed_lab_says_nothing_about_the_lab_of_another_course():
    # The note reads "D & its lab, or B", and C is the lab of B.
    pairs = {"courses": [B, D], "bundle_companions": True}
    four = {"min": 4, "max": 4}
    p = program(named("a", A), slot("science", 1, filter=pairs, hours=four), total=7)
    courses = [course(A), course(B, companion=C), course(C, 1, companion=B), course(D)]
    r = build([p], courses, [record(B), record(C, credits=1)])
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/science"]


def test_a_listed_lab_belongs_to_the_lecture_it_is_printed_with():
    # The note reads "B & BL or D & DL". The catalog of today pairs B with DL.
    pairs = {"courses": [B, f"{B}L", D, f"{D}L"], "bundle_companions": True}
    four = {"min": 4, "max": 4}
    p = program(named("a", A), slot("science", 1, filter=pairs, hours=four), total=7)
    courses = [course(A), course(B, companion=f"{D}L"), course(f"{D}L", 1, companion=B), course(D)]
    r = build([p], courses, [record(B), record(f"{D}L", credits=1)])
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/science"]


def test_a_way_into_a_course_that_is_not_needed_can_fill_a_slot():
    # A needs B or C. The student has C, so B is there for the slot.
    either = {"op": "any", "items": [needs(B), needs(C)]}
    p = program(named("a", A), slot("theory", 1, filter=None), total=6)
    courses = [course(A, prerequisites=either), course(B), course(C)]
    request, catalog = ask([p], courses, [record(C)])
    placed = [Placement(course=B, term="Fall 2027"), Placement(course=A, term="Spring 2028")]
    sent = PlanCheckRequest(
        audit=request.audit, preferences=request.preferences, placements=placed
    )  # fmt: skip
    checked = check_plan(sent, catalog)
    assert (checked.outcome, checked.unmet) == ("conditional", ())


def test_a_lab_alone_does_not_fill_a_slot():
    p = program(named("a", A), slot("cognate", 1), total=6)
    r = build([p], [course(A), course(B, 1)], [record(B, credits=1)])
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/cognate"]


def test_too_many_concentrations_are_planned_one_at_a_time(monkeypatch):
    paths = [node(f"path-{x[-3:]}", "all", children=[named(f"c-{x[-3:]}", x)]) for x in (A, B, C)]
    p = program(node("pick", "any", n=1, children=paths), named("d", D), total=6)
    real, asked = planner._find, []

    def find(request, catalog):
        asked.append(request.audit.choices)
        return schedule.Outcome("search_limit") if len(asked) == 1 else real(request, catalog)

    monkeypatch.setattr(planner, "_find", find)
    # The student already has B, so its path is the shortest.
    r = build([p], [course(x) for x in (A, B, C, D)], [record(B)])
    assert asked == [(), (f"main/path-{B[-3:]}",)]
    assert layout(r) == {"Fall 2027": [D]}
    assert r.warnings[0].startswith(f"This plan follows path-{B[-3:]}.")


def test_one_impossible_concentration_does_not_make_the_major_impossible(monkeypatch):
    paths = [node(f"path-{x[-3:]}", "all", children=[named(f"c-{x[-3:]}", x)]) for x in (A, B)]
    p = program(node("pick", "any", n=1, children=paths), named("d", D), total=6)

    def find(request, catalog):
        return schedule.Outcome("infeasible" if request.audit.choices else "search_limit")

    monkeypatch.setattr(planner, "_find", find)
    r = build([p], [course(x) for x in (A, B, D)], [record(B)])
    assert r.outcome == "search_limit"


def test_nothing_is_offered_for_an_option_the_student_did_not_pick():
    paths = [node(f"path-{x[-3:]}", "all", children=[named(f"c-{x[-3:]}", x)]) for x in (A, B)]
    p = program(node("pick", "any", n=1, children=paths), named("d", D), total=6)
    picked = {"choices": (f"main/path-{B[-3:]}",)}
    request, catalog = ask([p], [course(x) for x in (A, B, D)], audit=picked)
    base = normalize(request.audit, catalog)
    assert {i.course for i in Builder(base, request).build().items.values()} == {B, D}


def test_an_edited_plan_must_fill_every_slot_of_the_map():
    free = credits("free", 3, fill_to_total=True, component="elective")
    four = {"min": 4, "max": 4}
    named_only = {"courses": [B]}
    programs = [program(slot("cognate", 1, hours=four, filter=named_only), free, total=8)]
    courses = [course(B, 4), course(C, 4)]
    elective = Placement(requirement="main/free", hours=4, term=FALL)

    def outcome(*placements):
        return checked(programs, courses, *placements)

    good = outcome(Placement(requirement="main/cognate", hours=4, term=FALL), elective)
    assert good.outcome == "conditional"
    assert outcome(Placement(course=B, term=FALL), elective).outcome == "conditional"

    # A course outside the published list, or no choice at all, leaves the slot open.
    for others in (Placement(course=C, term=FALL), elective):
        left = outcome(others, elective)
        assert left.outcome == "needs_changes"
        assert any("Cognate Course: 1 more course needed" in x for x in left.unmet)

    # Other electives cannot make up for a choice that is too short.
    short = outcome(
        Placement(requirement="main/cognate", hours=1, term=FALL),
        Placement(requirement="main/free", hours=7, term=FALL),
    )
    assert short.outcome == "needs_changes"
    problems = [x for t in short.terms for i in t.items for x in i.problems]
    assert problems == ["This choice needs at least 4 hours."]


def test_a_locked_choice_that_is_too_short_is_refused():
    p = program(slot("cognate", 1, hours={"min": 4, "max": 4}), total=4)
    lock = Placement(requirement="main/cognate", hours=1, term="Fall 2027")
    with pytest.raises(PlanInputError, match="at least 4 hours"):
        build([p], None, locked=[lock])


def test_a_plan_is_reviewed_for_the_concentration_it_names(monkeypatch):
    paths = [
        node("path-a", "all", children=[slot("seminar", 1, filter={"courses": [C]})]),
        node("path-b", "all", children=[named("b", B)]),
    ]
    p = program(node("pick", "any", n=1, children=paths), named("d", D), total=6)
    real, seen, tries = planner.review, [], []

    def find(request, catalog):
        tries.append(request)
        return schedule.Outcome("search_limit") if len(tries) == 1 else found(request, catalog)

    found = planner._find
    monkeypatch.setattr(planner, "_find", find)
    monkeypatch.setattr(planner, "review", lambda a, *rest: seen.append(a) or real(a, *rest))
    r = build([p], [course(x) for x in (B, C, D)], [record(B)])
    assert r.warnings[0].startswith("This plan follows path-b.")
    assert seen[0].choices == ("main/path-b",)


def test_the_plan_follows_the_map_and_total_of_the_picked_concentration():
    def term(index, *codes):
        size = {"min": 3, "max": 3}
        items = [dict(label=c, hours=size, courses=[c]) for c in codes]
        return dict(index=index, items=items)

    paths = [
        node("clay", "all", children=[named("b", B)]),
        node("paint", "all", children=[named("c", C)]),
    ]
    p = program(
        named("a", A),
        node("pick", "any", n=1, children=paths),
        credits("free", 0, fill_to_total=True, component="elective"),
        total=6,
        major_map=[term(1, A), term(2, B, C)],
        concentration_maps=[
            dict(
                node_ids=["paint"],
                terms=[term(1, C), term(2, A)],
                total_hours={"min": 9, "max": 9},
            )
        ],
    )
    clay = build([p], None, max_hours=3, audit={"choices": ("main/clay",)})
    assert layout(clay) == {"Fall 2027": [A], "Spring 2028": [B]}
    paint = build([p], None, max_hours=3, audit={"choices": ("main/paint",)})
    assert [layout(paint)[t] for t in ("Fall 2027", "Spring 2028")] == [[C], [A]]
    assert sum(t.hours for t in paint.terms) == 9


def test_an_option_inside_a_concentration_brings_the_map_of_the_concentration():
    size = {"min": 3, "max": 3}
    parts = [node(key, "all", children=[named(f"{key}-x", c)]) for key, c in (("k", C), ("v", D))]
    paint = node("paint", "all", children=[node("instrument", "any", n=1, children=parts)])
    paths = [node("clay", "all", children=[named("b", B)]), paint]
    own = dict(index=1, items=[dict(label=C, hours=size, courses=[C])])
    p = program(
        node("pick", "any", n=1, children=paths),
        credits("free", 0, fill_to_total=True, component="elective"),
        total=6,
        concentration_maps=[
            dict(node_ids=["paint"], terms=[own], total_hours={"min": 9, "max": 9})
        ],
    )
    for choices in (("main/k",), ("main/paint", "main/k")):
        request, catalog = ask([p], [course(x) for x in (B, C, D)], audit={"choices": choices})
        (chosen,) = select_programs(request.audit, catalog.programs)
        assert (chosen.total_hours.min, len(chosen.major_map)) == (9, 1)


@pytest.mark.parametrize(
    ("choices", "without", "expected"),
    [
        # Every instrument has a map with 9 or 12 hours, whichever the student picks.
        (("main/paint",), None, (9, 12)),
        (("main/paint", "main/k"), None, (9, 9)),
        # One of them has no map, so its total is unknown.
        (("main/paint",), "k", (6, 6)),
        # The other concentration may still be picked.
        ((), None, (6, 6)),
    ],
)
def test_a_total_that_every_open_option_shares_is_used(choices, without, expected):
    size = {"min": 3, "max": 3}
    parts = [node(key, "all", children=[named(f"{key}-x", c)]) for key, c in (("k", C), ("v", D))]
    paint = node("paint", "all", children=[node("instrument", "any", n=1, children=parts)])
    paths = [node("clay", "all", children=[named("b", B)]), paint]
    maps = [
        dict(
            node_ids=[key],
            terms=[dict(index=1, items=[dict(label=c, hours=size, courses=[c])])],
            total_hours={"min": total, "max": total},
        )
        for key, c, total in (("k", C, 9), ("v", D, 12))
        if key != without
    ]
    p = program(node("pick", "any", n=1, children=paths), total=6, concentration_maps=maps)
    request, catalog = ask([p], [course(x) for x in (B, C, D)], audit={"choices": choices})
    (chosen,) = select_programs(request.audit, catalog.programs)
    assert (chosen.total_hours.min, chosen.total_hours.max) == expected


def test_an_optional_lab_is_planned_when_the_block_needs_its_hours():
    lab = named("lab", B) | {"optional": True}
    size = {"min": 4, "max": 4}
    p = program(node("both", "all", children=[named("a", A), lab], hours=size), total=4)
    courses = [course(A), course(B, 1)]
    r = build([p], courses)
    assert layout(r) == {"Fall 2027": [A, B]}
    assert r.outcome == "complete"
    # In a year when the lecture had four hours, the lab was part of it.
    assert build([p], courses, [record(A).model_copy(update={"hours": 4})]).terms == ()
    assert layout(build([p], courses, [record(A)])) == {"Fall 2027": [B]}


def test_a_lab_the_map_does_not_print_goes_with_its_lecture():
    def term(index, code):
        return dict(
            index=index, items=[dict(label=code, hours={"min": 3, "max": 3}, courses=[code])]
        )

    p = program(
        *(named(c.lower().replace(" ", "-"), c) for c in (A, B, C, D)),
        total=12,
        major_map=[term(1, C), term(2, A), term(3, D)],
    )
    courses = [course(A, companion=B), course(B, companion=A), course(C), course(D)]
    r = build([p], courses, max_hours=9)
    assert [t for t, codes in layout(r).items() if B in codes] == [
        t for t, codes in layout(r).items() if A in codes
    ]


def test_the_courses_of_a_slot_need_its_hours_together():
    # Two courses of three hours fill both places of a slot with seven hours, one hour short.
    p = program(named("a", A), slot("cognate", 2, hours={"min": 7, "max": 8}), total=10)
    request, catalog = ask([p], [course(A), course(B), course(C), course(D, 4)])

    def checked(*codes):
        chosen = [Placement(course=code, term="Fall 2027") for code in (A, *codes)]
        prefs = request.preferences
        sent = PlanCheckRequest(audit=request.audit, preferences=prefs, placements=chosen)
        return check_plan(sent, catalog)

    short = checked(B, C)
    assert short.outcome == "needs_changes"
    assert any("Cognate Course: 1 more hour in its 2 courses needed." in x for x in short.unmet)
    assert (checked(B, D).outcome, checked(B, D).unmet) == ("conditional", ())


def test_a_plan_makes_up_for_a_short_course_in_a_slot():
    p = program(named("a", A), slot("cognate", 2, hours={"min": 7, "max": 8}), total=10)
    r = build([p], [course(A), course(B)], [record(B)])
    assert [i.hours for t in r.terms for i in t.items if i.requirement] == [4]
    assert (r.outcome, r.unmet) == ("conditional", ())


def test_credit_is_not_assumed_where_the_map_leaves_the_kind_open():
    p = program(named("a", A), slot("science", 1, assume=None), total=6)
    request, catalog = ask([p], [course(A), course(B)], [record(B)])
    r = plan(request, catalog)
    assert [i.requirement for t in r.terms for i in t.items if i.requirement] == ["main/science"]
    assert not any("assumes" in line for line in r.open_items)


def test_a_picked_concentration_stays_in_the_plan_when_the_major_only_offers_it():
    rule = node("rules", "manual", reason="Ask.")
    writing = node("writing", "all", children=[rule | {"label": "Rules of this concentration"}])
    pick = node("pick", "any", n=1, children=[writing], optional=True)
    p = program(named("a", A), pick)

    def rules(**audit):
        lines = build([p], [course(A)], audit=audit).open_items
        return [line for line in lines if "Rules of this concentration" in line]

    assert not rules()
    assert rules(choices=("main/writing",))
