"""The cases docs/ARCHITECTURE.md lists for the assignment objective."""

from gamecock.audit import audit

from .fixtures import A, B, C, D, course, credits, named, node, program, record, setup


def filled(result):
    return {
        n.id: sorted(c.code for c in n.applied)
        for p in result.programs
        for root in p.requirements
        for n in (root, *root.children)
        if n.applied
    }


def test_named_course_is_not_moved_to_finish_a_larger_block():
    # Using A in the block completes six hours but strands the requirement only A can fill.
    p = program(named("named", A), credits("block", 6, {"courses": [A, B]}), total=9)
    r = audit(*setup([p], [record(A), record(B)]))
    assert filled(r) == {"named": [A], "block": [B]}


def test_core_minimum_competes_with_an_overlay():
    # A overlays both outcomes. B and C add Core hours toward the minimum instead.
    courses = [
        course(
            A,
            core=[
                dict(outcome="AIU", effective_from="Fall 2020", overlay_with=["SCI"]),
                dict(outcome="SCI", effective_from="Fall 2020"),
            ],
        ),
        course(B, core=[dict(outcome="SCI", effective_from="Fall 2020")]),
    ]
    p = program(
        credits("aiu", 3, {"outcomes": ["AIU"]}, component="carolina_core"),
        credits("sci", 3, {"outcomes": ["SCI"]}, component="carolina_core"),
        total=6,
    )
    r = audit(*setup([p], [record(A), record(B)], courses, core={"minimum_hours": 6}))
    assert filled(r) == {"aiu": [A], "sci": [B]}
    assert r.programs[0].status == "complete"
    r = audit(*setup([p], [record(A)], courses, core={"minimum_hours": 6})).programs[0]
    assert r.overlays_used == 1
    assert next(h for h in r.hours if h.label == "Carolina Core hours").earned == 3
    assert r.status == "partial"


def test_transfer_credit_does_not_break_the_residency_share():
    # Six transfer hours need six USC hours under a one-half share, not three. Applying one
    # course leaves three hours of work. Applying both would leave six.
    p = program(credits("major", 6, {"courses": [A, B]}), total=6)
    records = [record(c, origin="transfer", grade="TA") for c in (A, B)]
    r = audit(*setup([p], records, regs={"major_residency_share": 0.5}))
    assert len(r.programs[0].requirements[0].applied) == 1
    assert len(r.unused) == 1


def test_free_electives_come_after_an_any_group():
    p = program(
        node("pick", "any", children=[named("a", A), named("b", B)]),
        credits("free", 0, component="elective", fill_to_total=True),
        total=6,
    )
    r = audit(*setup([p], [record(B)]))
    assert filled(r) == {"b": [B]}


def test_any_group_does_not_take_a_named_course():
    group = node(
        "pick",
        "any",
        children=[
            node("pair", "all", children=[named("pa", A), named("pb", B)]),
            node("other", "all", children=[named("oc", C), named("od", D)]),
        ],
    )
    p = program(named("named", A), group, total=9)
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.requirements[0].applied[0].code == A
    pair = r.requirements[1].children[1]
    assert [c.status for c in pair.children] == ["not_started", "complete"]


def test_a_filled_place_leaves_no_work():
    # The one-hour course fills a place, so finished work wins over the longer pending course.
    courses = [course(A, 1), course(B, 3), course(C, 3)]
    p = program(node("two", "count", n=2, filter={"courses": [A, B, C]}), total=4)
    pending = record(C, status="in_progress", grade=None)
    r = audit(*setup([p], [record(A, credits=1), record(B), pending], courses))
    assert filled(r) == {"two": [A, B]}
    assert r.programs[0].status == "complete"


def test_input_order_does_not_change_the_result():
    p = program(credits("x", 3), credits("y", 3), total=6)
    q = program(credits("z", 6), pid="second", total=6)
    records = [record(c) for c in (A, B, C, D)]
    request, catalog = setup([p, q], records)
    swapped = request.model_copy(
        update={
            "records": tuple(reversed(request.records)),
            "program_ids": tuple(reversed(request.program_ids)),
        }
    )
    assert audit(request, catalog) == audit(swapped, catalog)


def test_a_known_gap_is_not_hidden_by_an_advisor_item():
    p = program(named("a", A), node("ask", "manual", reason="Approval"), named("b", B), total=6)
    r = audit(*setup([p], [record(A)])).programs[0]
    assert r.status == "partial"
    assert r.review_count == 1
    r = audit(*setup([p], [record(A), record(B)])).programs[0]
    assert r.status == "needs_review"


def test_section_hours_stop_at_the_top_of_the_published_range():
    children = [named("a", A), named("b", B), named("c", C)]
    p = program(
        node("block", "all", children=children, hours={"min": 6, "max": 8}),
        total=9,
    )
    block = audit(*setup([p], [record(c) for c in (A, B, C)])).programs[0].requirements[0]
    assert (block.hours_required, block.hours_applied) == (6, 8)
    assert block.status == "complete"


def test_each_substitution_is_reported_once_by_name():
    group = node("lang", "any", children=[named("a", A), named("b", B, fallback=True)])
    r = audit(*setup([program(group)], [record(B)]))
    assert [w for w in r.warnings if "substitution" in w] == [
        f"main: Confirm the substitution of {B} for {A} with your advisor."
    ]


def test_electives_use_enough_usc_credit_to_show_residency():
    # Either pair fills the degree. Only a pair with B meets the three-hour minimum.
    p = program(credits("free", 0, fill_to_total=True, component="elective"), total=6)
    records = [
        record(A, origin="transfer", grade="TA"),
        record(B),
        record(C, origin="transfer", grade="TA"),
    ]
    regs = {"residency": [dict(total_hours={"min": 0, "max": 200}, minimum_hours=3)]}
    r = audit(*setup([p], records, regs=regs)).programs[0]
    assert B in filled(audit(*setup([p], records, regs=regs)))["free"]
    assert next(h for h in r.hours if h.label == "Hours in residence").met


def test_a_course_being_retaken_counts_as_in_progress():
    p = program(named("named", A, min_grade="C"), total=3)
    old = record(A, "old", grade="D")
    again = record(A, "again", grade=None, status="in_progress")
    r = audit(*setup([p], [old, again]))
    assert r.programs[0].requirements[0].status == "in_progress"
    assert any("Being retaken" in w for w in r.warnings)
    # A C already meets the rule, so the finished attempt keeps its credit.
    r = audit(*setup([p], [record(A, "old", grade="C"), again]))
    assert r.programs[0].requirements[0].status == "complete"
