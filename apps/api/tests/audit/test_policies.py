from dataclasses import replace

import pytest

from gamecock.audit import audit
from gamecock.audit.check import AuditViolation, check
from gamecock.audit.evaluate import evaluate
from gamecock.audit.normalize import AuditInputError, normalize
from gamecock.audit.problem import Problem
from gamecock.audit.solve import solve

from .fixtures import A, B, C, D, course, credits, named, node, program, record, setup


def test_rejected_records_are_reported():
    records = [
        record(A, str(i), grade=g, status=s)
        for i, (g, s) in enumerate(
            [
                ("W", "withdrawn"),
                ("I", "no_credit"),
                ("?", "unresolved"),
                ("WF", "no_credit"),
                ("F", "completed"),
                (None, "completed"),
            ]
        )
    ]
    records.extend(
        [
            record(A, superseded=True),
            record("DEMO 100"),
            record("????"),
            record(B, grade="TD+", origin="transfer"),
        ]
    )
    catalog = [course(A), course(B), course("DEMO 100")]
    r = audit(*setup([program(credits("all"))], records, catalog))
    assert r.programs[0].hours[0].earned == 0
    assert len(r.warnings) == len(records)
    assert not r.unused


def test_alias_closure_mutual_exclusion_and_repeat_cap():
    courses = [
        course(A, cross_listed=[B]),
        course(B, cross_listed=[C]),
        course(D, mutually_exclusive_with=[A]),
        course("DEMO 250", repeatable=True, max_degree_hours=5),
    ]
    p = program(named("a", A), credits("r", 6))
    records = [
        record(B, grade="B"),
        record(C),
        record(D, grade="C"),
        record("DEMO 250", "1"),
        record("DEMO 250", "2"),
    ]
    r = audit(*setup([p], records, courses))
    assert r.programs[0].requirements[0].applied[0].code == C
    assert r.programs[0].hours[0].earned == 8
    assert len(r.warnings) == 3


def core_course(code, x, y, allowed=True):
    return course(
        code,
        core=[
            dict(outcome=x, effective_from="Summer 2025", overlay_with=[y] if allowed else []),
            dict(outcome=y, effective_from="Spring 2025"),
        ],
    )


def outcome(x):
    return credits(x.lower(), 3, {"outcomes": [x]}, component="carolina_core")


@pytest.mark.parametrize(
    ("term", "allowed", "overlays", "completed"),
    [
        ("Summer 2025", True, 1, 2),
        ("Spring 2025", True, 0, 1),
        ("Fall 2024", True, 0, 0),
        ("Fall 2025", False, 0, 1),
        (None, True, 1, 2),
    ],
)
def test_core_effective_term_and_one_sided_overlay(term, allowed, overlays, completed):
    p = program(outcome("AIU"), outcome("SCI"))
    result = audit(
        *setup(
            [p],
            [record(A, term=term)],
            [core_course(A, "AIU", "SCI", allowed)],
            core={"minimum_hours": 31},
        )
    )
    r = result.programs[0]
    assert bool(result.warnings) == (term is None)
    assert sum(n.status == "complete" for n in r.requirements) == completed
    assert r.overlays_used == overlays
    assert r.hours[0].earned == r.hours[1].earned == (3 if completed else 0)
    assert sum(c.counts_for_hours for n in r.requirements for c in n.applied) == int(
        bool(completed)
    )
    assert r.hours[1].required == 31
    assert not r.hours[1].met


def test_overlay_limit_counts_distinct_courses():
    pairs = [("AIU", "SCI"), ("GHS", "ARP"), ("GSS", "INF")]
    p = program(*(outcome(x) for pair in pairs for x in pair))
    courses = [core_course(c, *pair) for c, pair in zip([A, B, C], pairs, strict=True)]
    r = audit(*setup([p], [record(A), record(B), record(C)], courses)).programs[0]
    assert r.overlays_used == 2
    assert sum(n.status == "complete" for n in r.requirements) == 5
    assert r.hours[0].earned == 9


def test_co_satisfy_overrides_other_rules_and_lone_use_counts_as_elective():
    p = program(
        named("one", A),
        named("two", A, component="college", co_satisfy=True),
        named("lone", B, co_satisfy=True),
        total=6,
        sharing=[
            dict(a={"node_id": "one"}, b={"node_id": "two"}, source_id="pub", note="No overlap")
        ],
    )
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.status == "complete"
    assert r.hours[0].earned == 6
    assert [n.hours_applied for n in r.requirements] == [3, 0, 0]
    assert not r.requirements[1].applied[0].counts_for_hours


def test_exclusive_within_degree_and_shared_across_double_major():
    ps = [
        program(named("major", A), named("other", A, component="college")),
        program(named("major", A), pid="second"),
    ]
    result = audit(*setup(ps, [record(A)]))
    assert [p.hours[0].earned for p in result.programs] == [3, 3]
    assert sum(len(r.applied) for p in result.programs for r in p.requirements) == 2
    assert all(
        c.counts_for_hours for p in result.programs for r in p.requirements for c in r.applied
    )


@pytest.mark.parametrize("limit", [0, 1, 2])
def test_minor_limits_sharing_with_major(limit):
    major = program(named("a", A), named("b", B))
    minor = program(
        named("a", A),
        named("b", B),
        pid="minor",
        kind="minor",
        sharing=[
            dict(
                a={"component": "minor"},
                b={"component": "major", "where": "others"},
                max_courses=limit,
                note="Limit",
                source_id="pub",
            )
        ],
    )
    r = audit(*setup([major, minor], [record(A), record(B)]))
    assert sum(p.hours[0].earned for p in r.programs) == 6 + 3 * limit


def test_excluded_and_duplicate_inputs():
    p = program(named("a", A), excluded_with=["other"])
    with pytest.raises(AuditInputError):
        audit(*setup([p, program(named("b", B), pid="other")], []))
    with pytest.raises(AuditInputError):
        audit(*setup([p], [record(A), record(A)]))


@pytest.mark.parametrize("kind", ["major", "minor"])
def test_residency_changes_assignment(kind):
    p = program(
        credits("first", 3, {"courses": [A, B]}),
        credits("second", 3, {"courses": [C]}),
        total=6,
        kind=kind,
    )
    records = [record(A, origin="transfer"), record(B), record(C, origin="transfer")]
    r = audit(*setup([p], records, regs={f"{kind}_residency_share": 0.5}))
    program_result = r.programs[0]
    assert program_result.requirements[0].applied[0].code == B
    assert program_result.hours[-1].met
    assert program_result.hours[-1].required == 3
    if kind == "major":
        assert program_result.hours[-2].met is None
        assert any("last 25%" in w for w in r.warnings)
    r = audit(*setup([p], records[::2], regs={f"{kind}_residency_share": 0.5}))
    assert not r.programs[0].hours[-1].met
    # Six transfer hours would require six new resident hours. Using three leaves only three.
    assert r.programs[0].hours[0].earned == 3
    assert len(r.unused) == 1


def test_gpa_all_attempts_and_extra_courses():
    rules = [
        dict(label="All", scope="institutional", minimum=2),
        dict(label="Section", scope="nodes", node_ids=["a", "b"], extra_courses=[C], minimum=2),
        dict(label="Adjusted", scope="nodes", node_ids=["a"], apply_forgiveness=True, minimum=4),
    ]
    p = program(named("a", A), named("b", B), gpa_rules=rules)
    records = [
        record(A, "old", grade="F", status="no_credit", excluded_from_gpa=True, superseded=True),
        record(A),
        record(B, grade="WF", status="no_credit"),
        record(C, grade="B"),
        record(D, grade="TA", origin="transfer"),
    ]
    r = audit(*setup([p], records)).programs[0]
    assert [g.actual for g in r.gpa] == pytest.approx([7 / 3, 7 / 4, 4])
    assert [g.met for g in r.gpa] == [True, False, True]
    assert audit(*setup([p], [])).programs[0].gpa[0].met is None


def test_gpa_leaves_out_unused_alternatives_and_says_so():
    rule = dict(label="Program GPA", scope="nodes", node_ids=["pick"], minimum=2)
    group = node(
        "pick",
        "any",
        children=[
            credits("electives", 3, {"ranges": [{"subject": "DEMO", "min_number": 202}]}),
            node("track", "all", children=[named("t1", A), named("t2", B)]),
        ],
    )
    records = [
        record(C, grade="B"),
        record(A, grade="A"),
        record(D, grade="F", status="no_credit"),
        record(B, grade="W", status="withdrawn"),
    ]
    result = audit(*setup([program(group, gpa_rules=[rule])], records))
    assert result.programs[0].gpa[0].actual == 3
    assert (
        f"main: Program GPA does not include {A}, {D}. Ask an advisor whether it should."
        in result.warnings
    )


def test_repeat_warnings_are_advisory():
    rule = dict(
        subjects=["DEMO"],
        max_attempts=1,
        max_repeated_courses=0,
        no_repeat_at_or_above="C",
        source_id="pub",
    )
    p = program(named("a", A), repeat_rules=[rule])
    records = [
        record(A, "1", grade="C", term="Fall 2024"),
        record(A, "2", term="Fall 2025"),
        record(B, "3", grade="W", status="withdrawn"),
        record(B, "4", grade="AUD", status="no_credit"),
        record(B, "5"),
        record(C, "6"),
        record(C, "7"),
    ]
    r = audit(*setup([p], records, [course(A), course(B), course(C, repeatable=True)]))
    assert r.programs[0].status == "complete"
    assert len([w for w in r.warnings if "main" in w]) == 3


def test_checker_rejects_tampering():
    problem = Problem(
        normalize(*setup([program(named("a", A), named("b", B))], [record(A), record(B)]))
    )
    solution = solve(problem)
    result = evaluate(problem, solution)
    p = result.programs[0]
    bad = p.model_copy(
        update={"hours": (p.hours[0].model_copy(update={"earned": 0}), *p.hours[1:])}
    )
    with pytest.raises(AuditViolation, match="hours or residency"):
        check(problem, solution, result.model_copy(update={"programs": (bad,)}))
    bad_assignment = replace(
        solution, selected=solution.selected | {"main/a": solution.selected["main/b"]}
    )
    with pytest.raises(AuditViolation, match="named course"):
        check(problem, bad_assignment, evaluate(problem, bad_assignment))


@pytest.mark.parametrize(
    ("grades", "changes", "rule"),
    [
        ("AA", {"status": "partial"}, "complete program"),
        ("AA", {"review_count": 1}, "review count"),
        ("A-", {"status": "in_progress"}, "open program"),
        ("A-", {"status": "needs_review"}, "open program"),
        ("AP", {"status": "complete"}, "complete program"),
        ("AP", {"status": "not_started"}, "program not started"),
        ("AP", {"status": "needs_review"}, "needless review"),
        ("AP", {"status": "partial"}, "partial program"),
        ("AS", {"status": "in_progress"}, "program in progress"),
    ],
)
def test_checker_rejects_a_wrong_program_status(grades, changes, rule):
    p = program(named("a", A), named("b", B, min_grade="C"), total=6)
    records = [
        record(c, grade=None, status="in_progress") if g == "P" else record(c, grade=g)
        for c, g in zip((A, B), grades, strict=True)
        if g != "-"
    ]
    problem = Problem(normalize(*setup([p], records)))
    solution = solve(problem)
    result = evaluate(problem, solution)
    check(problem, solution, result)
    bad = result.programs[0].model_copy(update=changes)
    with pytest.raises(AuditViolation, match=rule):
        check(problem, solution, result.model_copy(update={"programs": (bad,)}))


def test_checker_wants_a_reason_for_every_excluded_record():
    problem = Problem(normalize(*setup([program(named("a", A))], [record("NOPE 101")])))
    solution = solve(problem)
    result = evaluate(problem, solution)
    with pytest.raises(AuditViolation, match="silent exclusion"):
        check(problem, solution, result.model_copy(update={"warnings": ()}))
