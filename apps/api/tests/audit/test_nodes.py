import pytest

from gamecock.audit import audit
from gamecock.audit.normalize import AuditInputError, normalize
from gamecock.audit.problem import Problem
from gamecock.audit.solve import SearchLimit, solve

from .fixtures import A, B, C, D, course, credits, hours, named, node, program, record, setup


def test_finished_short_branch_beats_unfinished_long_one():
    short = named("short", A)
    long = node("long", "all", children=[named("b", B), named("c", C), named("d", D)])
    p = program(node("pick", "any", children=[long, short]))
    result = audit(*setup([p], [record(A), record(B), record(C)]))
    group = result.programs[0].requirements[0]
    assert group.status == "complete"
    assert group.children[1].status == "complete"
    assert group.hours_applied == 3
    assert [c.code for c in result.unused] == [B, C]


def test_global_assignment_beats_greedy():
    p = program(credits("broad", 3, {"courses": [A, B]}), named("specific", A))
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.status == "complete"
    assert [n.applied[0].code for n in r.requirements] == [B, A]


def test_student_choices_propagate_inside_nested_any():
    p = program(
        node(
            "top",
            "any",
            children=[named("a", A), node("inner", "any", children=[named("b", B), named("c", C)])],
        )
    )
    records = [record(A), record(B)]
    r = audit(*setup([p], records, choices=["main/c"]))
    assert r.programs[0].requirements[0].status == "not_started"
    assert len(r.unused) == 2
    for choices in (["main/a", "main/b"], ["main/top"], ["bad/choice"]):
        with pytest.raises(AuditInputError):
            audit(*setup([p], records, choices=choices))


@pytest.mark.parametrize(
    ("grade", "status"), [("D", "not_started"), ("S", "needs_review"), ("B", "complete")]
)
def test_grade_inheritance_and_undecidable_any(grade, status):
    p = program(node("pick", "any", min_grade="C", children=[named("a", A), named("b", B)]))
    r = audit(*setup([p], [record(A, grade=grade)])).programs[0]
    assert r.requirements[0].status == status
    assert r.requirements[0].children[0].status == status
    assert r.review_count == int(grade == "S")


def test_manual_attested_and_optional():
    p = program(
        node(
            "top",
            "all",
            children=[
                node("opt", "manual", reason="Approval", optional=True),
                node("attest", "attest", prompt="Confirm placement."),
                named("a", A),
            ],
        )
    )
    before = audit(*setup([p], [record(A)])).programs[0]
    assert before.status == "partial"
    after = audit(*setup([p], [record(A)], attested=["main/attest"])).programs[0]
    assert after.status == "complete"
    p = program(
        node(
            "pick",
            "any",
            n=2,
            children=[named("a", A), named("b", B), node("manual", "manual", reason="Approval")],
        )
    )
    result = audit(*setup([p], [record(A)])).programs[0]
    assert result.status == "needs_review"
    assert result.requirements[0].children[-1].remaining.startswith("Needs advisor review")
    assert result.requirements[0].hours_required == 6


def test_count_uses_bundles_and_standalone_courses():
    selector = {"outcomes": ["SCI"], "bundle_companions": True, "course_hours": hours(4)}
    p = program(node("labs", "count", n=2, filter=selector, min_grade="C"), total=8)
    core = [{"outcome": "SCI", "effective_from": "Fall 2024"}]
    courses = [course(A, companion=B), course(B, 1, core=core), course(C, 4, core=core)]
    for grade, status in [("D", "partial"), ("S", "needs_review"), ("B", "complete")]:
        records = [record(A, grade=grade), record(B, credits=1), record(C, credits=4)]
        n = audit(*setup([p], records, courses)).programs[0].requirements[0]
        assert n.status == status
        assert n.hours_applied == (8 if grade == "B" else 4)


def test_named_prerequisite_outside_hours_and_sharing():
    p = program(
        named("degree", A),
        prerequisites=node("start", "all", children=[named("one", A), named("two", B)]),
    )
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.status == "complete"
    assert r.requirements[0].component is None
    assert r.hours[0].earned == 3
    assert not r.requirements[0].children[0].applied[0].counts_for_hours


def test_partial_gap_and_suggestions():
    courses = [course("DEMO 500"), course("DEMO 501"), course(A)]
    p = program(credits("upper", 9, {"ranges": [{"subject": "DEMO", "min_number": 500}]}))
    n = audit(*setup([p], [record("DEMO 500")], courses)).programs[0].requirements[0]
    assert n.status == "partial"
    assert n.remaining == "Take 6 more hours from DEMO 500 or higher."
    assert n.suggestions == ("DEMO 501",)


def test_atomic_overshoot_and_unused():
    p = program(credits("partial", 2), credits("other", 2))
    r = audit(*setup([p], [record(A, credits=4)])).programs[0]
    assert sum(n.hours_applied for n in r.requirements) == 2
    assert r.hours[0].earned == 4
    assert sum(len(n.applied) for n in r.requirements) == 1


def test_fill_to_total_respects_floor():
    p = program(
        named("a", A), credits("fill", 3, component="elective", fill_to_total=True), total=9
    )
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.requirements[1].hours_required == 6
    assert r.requirements[1].status == "partial"
    r = audit(*setup([p], [record(A, credits=8), record(B)])).programs[0]
    assert r.requirements[1].hours_required == 3
    assert r.requirements[1].status == "complete"


def test_progress_prefers_finished_and_specific():
    p = program(credits("a"), named("z", A))
    pending = record(B, status="in_progress", grade=None)
    r = audit(*setup([p], [record(A)])).programs[0]
    assert r.requirements[1].status == "complete"
    r = audit(*setup([p], [record(A), pending])).programs[0]
    assert r.status == "in_progress"
    assert r.hours[0].in_progress == 3
    r = audit(*setup([program(credits("a"))], [record(C), pending]))
    assert r.unused[0].in_progress


def test_fallback_substitution_is_last_resort_and_visible():
    p = program(node("pick", "any", children=[named("a", A, fallback=True), named("b", B)]))
    result = audit(*setup([p], [record(A), record(B)]))
    assert result.unused[0].code == A
    result = audit(*setup([p], [record(A)]))
    assert result.programs[0].requirements[0].children[0].used_fallback
    assert any("substitution" in w for w in result.warnings)


def test_refuse_unproved_solution():
    problem = Problem(normalize(*setup([program(credits("a"))], [record(A)])))
    with pytest.raises(SearchLimit):
        solve(problem, work_limit=0)
