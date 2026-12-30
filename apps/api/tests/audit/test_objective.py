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


def test_the_degree_total_comes_before_residency():
    # Both electives together overshoot. The longer transfer course finishes the degree total,
    # the shorter USC course would only close part of the residency gap.
    p = program(
        named("a", A),
        credits("free", 0, fill_to_total=True, component="elective"),
        total=7,
    )
    courses = [course(A), course(B, 3), course(C, 4)]
    records = [record(A), record(B), record(C, credits=4, origin="transfer", grade="TA")]
    regs = {"residency": [dict(total_hours={"min": 0, "max": 200}, minimum_hours=9)]}
    r = audit(*setup([p], records, courses, regs=regs))
    assert filled(r)["free"] == [C]
    assert next(h for h in r.programs[0].hours if h.label == "Degree hours").met


def test_a_group_reaches_its_published_hours():
    # Any two courses fill the count, but only the three-hour ones reach six hours.
    pick = node("two", "count", n=2, filter={"courses": [A, B, C]})
    p = program(
        node("block", "all", children=[pick], hours={"min": 6, "max": 6}),
        credits("free", 0, fill_to_total=True, component="elective"),
        total=7,
    )
    courses = [course(A, 1), course(B), course(C)]
    r = audit(*setup([p], [record(A, credits=1), record(B), record(C)], courses))
    assert filled(r) == {"two": [B, C], "free": [A]}
    assert r.programs[0].status == "complete"


def test_open_elective_hours_in_a_group_are_not_structured_work():
    # The block is short only because its free electives are. A and B are equally far along, so
    # nothing in the block may pull B away from the major's own choice.
    free = credits("free", 3, fill_to_total=True, component="elective")
    block = node("block", "all", children=[free], hours={"min": 3, "max": 9}, component="program")
    p = program(block, credits("own", 3, {"courses": [A, B]}), total=6)
    r = audit(*setup([p], [record(B)]))
    assert filled(r) == {"own": [B]}


def test_a_minor_does_not_undo_a_finished_major():
    # Only A can meet the minor, but the student has already finished the major with it.
    children = [
        node("one", "all", children=[named("a", A), named("b", B)]),
        node("two", "all", children=[named("c", C), named("d", D)]),
    ]
    major = program(node("pick", "any", children=children), total=6)
    rule = dict(
        a={"component": "minor"},
        b={"component": "major", "where": "others"},
        max_courses=0,
        note="Limit",
        source_id="pub",
    )
    minor = program(named("only", A), pid="minor", kind="minor", sharing=[rule])
    r = audit(*setup([major, minor], [record(A), record(B)]))
    assert [p.status for p in r.programs] == ["complete", "not_started"]


def test_finished_work_fills_the_requirement_and_pending_work_the_electives():
    p = program(
        credits("own", 3, {"courses": [A, B]}),
        credits("free", 0, fill_to_total=True, component="elective"),
        total=6,
    )
    r = audit(*setup([p], [record(A, grade=None, status="in_progress"), record(B)]))
    assert filled(r) == {"own": [B], "free": [A]}


def _retake(*records, minimum="C"):
    extra = {"min_grade": minimum} if minimum else {}
    p = program(named("named", A, **extra), total=3)
    r = audit(*setup([p], [*records, record(A, "again", grade=None, status="in_progress")]))
    return r.programs[0].requirements[0].status, any("Being retaken" in w for w in r.warnings)


def test_a_course_being_retaken_counts_as_in_progress():
    assert _retake(record(A, "old", grade="D")) == ("in_progress", True)


def test_a_retake_does_not_replace_a_grade_that_is_good_enough():
    assert _retake(record(A, "old", grade="C")) == ("complete", False)
    assert _retake(record(A, "old", grade="D"), minimum=None) == ("complete", False)
    both = (record(A, "old", grade="D"), record(A, "better", grade="B"))
    assert _retake(*both) == ("complete", False)


def _status(p, records, **kwargs):
    r = audit(*setup([p], records, **kwargs))
    return r.programs[0].status, r


def test_an_undecided_grade_does_not_hide_a_gap_it_cannot_close():
    p = program(credits("x", 9, {"courses": [A, B, C]}, min_grade="C"), total=9)
    assert _status(p, [record(A, grade="S"), record(B)])[0] == "partial"
    assert _status(p, [record(A, grade="S"), record(B), record(C)])[0] == "needs_review"


def test_an_advisor_item_in_an_alternative_does_not_hide_a_gap():
    ask = node("ask", "manual", reason="Approval")
    pair = node("pair", "all", children=[ask, named("b", B)])
    p = program(node("two", "any", n=2, children=[named("a", A), pair]), total=3)
    assert _status(p, [record(A)])[0] == "partial"
    assert _status(p, [record(A), record(B)])[0] == "needs_review"

    # The student chose C, so the advisor item cannot stand in for it.
    children = [named("a", A), ask, named("c", C)]
    p = program(node("two", "any", n=2, children=children), total=3)
    assert _status(p, [record(A)])[0] == "needs_review"
    assert _status(p, [record(A)], choices=["main/c"])[0] == "partial"


def test_a_finished_program_without_graded_courses_needs_review():
    rule = dict(label="Program GPA", minimum=2, scope="nodes", node_ids=["a"])
    p = program(named("a", A), gpa_rules=[rule])
    status, r = _status(p, [record(A, grade="S")])
    assert (status, r.programs[0].review_count) == ("needs_review", 1)
    assert any("No graded courses count toward Program GPA" in w for w in r.warnings)


def test_a_gpa_that_depends_on_left_out_courses_is_for_an_advisor():
    rule = dict(label="Program GPA", minimum=2, scope="nodes", node_ids=["x"])
    p = program(credits("x", 3, {"ranges": [{"subject": "DEMO"}]}), gpa_rules=[rule])
    failed = record(B, grade="F", status="no_credit")
    status, r = _status(p, [record(A, grade="C"), failed])
    assert r.programs[0].gpa[0].met is None
    assert r.programs[0].gpa[0].actual == 2
    assert (status, r.programs[0].review_count) == ("needs_review", 1)
    # An A leaves room for the F, so the answer does not depend on it.
    assert _status(p, [record(A), failed])[0] == "complete"


def test_credit_in_the_prerequisites_alone_is_a_start():
    before = node("before", "all", children=[named("a", A)])
    p = program(named("b", B), prerequisites=before)
    assert _status(p, [record(A)])[0] == "partial"


def test_core_rule_without_hours_of_its_own_uses_an_overlay():
    # As with ENGL 102, which meets the written outcome and information literacy.
    p = program(
        named("written", A, component="carolina_core"),
        named("literacy", A, component="carolina_core", co_satisfy=True),
    )
    r = audit(*setup([p], [record(A)])).programs[0]
    assert (r.overlays_used, r.status) == (1, "complete")
    r = audit(*setup([p], [record(A)], core={"max_overlays": 0})).programs[0]
    assert (r.overlays_used, r.status) == (0, "partial")


def test_a_course_required_by_name_overlays_only_from_its_own_core_area():
    core = [
        dict(outcome="AIU", effective_from="Fall 2020", overlay_with=["SCI"]),
        dict(outcome="SCI", effective_from="Fall 2020"),
    ]

    def run(**written):
        p = program(
            named("written", A, component="carolina_core", **written),
            node("science", "count", n=1, filter={"outcomes": ["SCI"]}, component="carolina_core"),
        )
        r = audit(*setup([p], [record(A)], [course(A, core=core)])).programs[0]
        return r.overlays_used, r.status

    assert run(core_area="AIU") == (1, "complete")
    # One course cannot fill the same area twice, and an unknown area proves nothing.
    assert run(core_area="SCI") == (0, "partial")
    assert run() == (0, "partial")


def test_an_overlay_needs_the_course_and_the_rule_to_agree():
    def run(core, rule, **more):
        p = program(
            node("pick", "count", n=1, filter=rule, component="carolina_core", **more),
            node("science", "count", n=1, filter={"outcomes": ["SCI"]}, component="carolina_core"),
        )
        r = audit(*setup([p], [record(A)], [course(A, core=core)])).programs[0]
        return r.overlays_used, r.status

    both = [
        dict(outcome="AIU", effective_from="Fall 2020", overlay_with=["SCI"]),
        dict(outcome="SCI", effective_from="Fall 2020"),
    ]
    assert run(both, {"outcomes": ["AIU"]}) == (1, "complete")
    # A rule that asks for science is a second science course, whatever block it stands in.
    assert run(both, {"outcomes": ["SCI"]}, core_area="AIU") == (0, "partial")
    # The course may overlay science only if it carries science.
    one = [dict(outcome="AIU", effective_from="Fall 2020", overlay_with=["SCI"])]
    p = program(
        named("written", A, component="carolina_core", core_area="AIU"),
        named("science", A, component="carolina_core", core_area="SCI"),
    )
    r = audit(*setup([p], [record(A)], [course(A, core=one)])).programs[0]
    assert (r.overlays_used, r.status) == (0, "partial")


def test_a_retake_never_takes_away_finished_credit():
    # Neither requirement below can use the new attempt, so the D keeps its elective hours.
    free = credits("free", 0, fill_to_total=True, component="elective")
    records = [
        record(B),
        record(A, "old", grade="D", term="Fall 2025"),
        record(A, "again", grade=None, status="in_progress", term="Spring 2026"),
    ]
    late = [dict(outcome="AIU", effective_from="Fall 2027")]
    early = [dict(outcome="AIU", effective_from="Fall 2020")]
    core = credits("aiu", 3, {"outcomes": ["AIU"]}, min_grade="C", component="carolina_core")
    p = program(core, free, total=6)
    courses = [course(A, core=late), course(B, core=early)]
    assert _status(p, records, courses=courses)[0] == "complete"

    pick = node("pick", "any", children=[named("done", B), named("other", A, min_grade="C")])
    p = program(pick, free, total=6)
    assert _status(p, records, choices=["main/done"])[0] == "complete"
    assert _status(p, records)[0] == "complete"


def test_free_electives_fill_the_group_around_them():
    free = credits("free", 0, fill_to_total=True, component="elective")
    block = node("block", "all", children=[named("a", A), free], hours={"min": 6, "max": 6})
    status, r = _status(program(block | {"component": "program"}), [record(A), record(B)])
    assert status == "complete"
    assert filled(r) == {"a": [A], "free": [B]}


def test_an_undecided_lecture_and_lab_fill_one_place():
    courses = [
        course(A, 3, companion=B, core=[dict(outcome="SCI", effective_from="Fall 2020")]),
        course(B, 1, companion=A, core=[dict(outcome="SCI", effective_from="Fall 2020")]),
        course(C, 8),
    ]
    selector = {
        "outcomes": ["SCI"],
        "bundle_companions": True,
        "course_hours": {"min": 4, "max": 4},
    }
    records = [record(A, grade="S"), record(B, credits=1), record(C, credits=8)]
    for n, status in ((1, "needs_review"), (2, "partial")):
        labs = node("labs", "count", n=n, filter=selector, min_grade="C")
        p = program(labs, credits("rest", 8, {"courses": [C]}), total=8)
        assert _status(p, records, courses=courses)[0] == status


def test_an_approval_that_leaves_a_group_short_is_not_enough():
    children = [named("a", A, min_grade="C"), named("b", B)]
    records = [record(A, grade="S"), record(C, credits=6)]
    for goal, status in ((3, "needs_review"), (6, "partial")):
        pick = node("pick", "any", children=children, hours={"min": goal, "max": 6})
        p = program(pick, credits("rest", 6, {"courses": [C]}), total=6)
        courses = [course(A), course(B), course(C, 6)]
        assert _status(p, records, courses=courses)[0] == status


def test_every_open_question_is_counted():
    rule = dict(label="Program GPA", minimum=2, scope="nodes", node_ids=["a"])
    p = program(named("a", A), named("b", B), total=6, gpa_rules=[rule])
    status, r = _status(p, [record(A, grade="TA", origin="transfer"), record(B)])
    assert (status, r.programs[0].review_count) == ("needs_review", 2)
    assert any("No graded courses count toward Program GPA" in w for w in r.warnings)


def _outcome(p, records, **kwargs):
    status, r = _status(p, records, **kwargs)
    return status, r.programs[0].review_count


def test_an_ungraded_gpa_waits_while_a_gap_hides_behind_a_grade():
    group = node("grp", "all", children=[named("a", A, min_grade="C"), named("b", B)])
    rule = dict(label="Track GPA", minimum=2, scope="nodes", extra_courses=[C])
    p = program(named("d", D), group, total=3, gpa_rules=[rule])
    status, r = _status(p, [record(D), record(A, grade="S")])
    assert (status, r.programs[0].review_count) == ("partial", 1)
    assert not any("Track GPA" in w for w in r.warnings)

    # Here the grade is the last question but one, so the GPA is asked about as well.
    p = program(named("d", D), named("a", A, min_grade="C"), total=6, gpa_rules=[rule])
    assert _outcome(p, [record(D), record(A, grade="S")]) == ("needs_review", 2)


def test_a_course_and_its_retake_count_once_toward_what_is_possible():
    old, new = record(A, "old", grade="S"), record(A, "new", grade=None, status="in_progress")
    only_a = named("a", A, min_grade="C")
    assert _outcome(program(only_a, total=6), [old, new]) == ("partial", 0)

    usc = {"major_residency_share": 1.0}
    away = record(B, grade="TA", origin="transfer")
    assert _status(program(named("b", B), only_a, total=6), [away, old, new], regs=usc)[0] == (
        "partial"
    )
    hours = credits("x", 6, {"courses": [A]}, min_grade="C")
    assert _outcome(program(hours, total=6), [old, new]) == ("partial", 0)
    two = node("x", "count", n=2, filter={"courses": [A, B]}, min_grade="C")
    assert _outcome(program(two, total=6), [old, new]) == ("partial", 0)
    children = [named("d", D, min_grade="C"), credits("x", 3, {"courses": [A, B]}, min_grade="C")]
    block = node("block", "all", children=children, hours={"min": 9, "max": 9})
    assert _outcome(program(block, total=9), [record(D, grade="S"), old, new]) == ("partial", 1)


def test_approving_every_alternative_does_not_fill_one_place_twice():
    either = [named("a", A, min_grade="C"), named("b", B, min_grade="C")]
    pick = node("pick", "any", children=either, hours={"min": 6, "max": 6})
    free = credits("free", 3, fill_to_total=True, component="elective")
    both = [record(A, grade="S"), record(B, grade="S")]
    assert _status(program(pick, free, total=6), both)[0] == "partial"


def test_an_alternative_the_student_ruled_out_cannot_finish_a_group():
    ask = node("ask", "manual", reason="Approval")
    pick = node("pick", "any", children=[named("b", B, min_grade="C"), ask])
    block = node("block", "all", children=[named("a", A), pick], hours={"min": 9, "max": 9})
    p = program(block, credits("free", 3, fill_to_total=True), total=9)
    records = [record(A), record(B, grade="S"), record(C)]
    assert _status(p, records)[0] == "needs_review"
    assert _status(p, records, choices=["main/b"])[0] == "partial"


def test_a_lab_already_used_cannot_complete_a_second_lecture():
    lab = "DEMO 201L"
    courses = [course(A, companion=lab), course(C, companion=lab), course(lab, 1), course(D, 4)]
    selector = {"courses": [A, C], "bundle_companions": True, "course_hours": {"min": 4, "max": 4}}
    labs = node("labs", "count", n=2, filter=selector, min_grade="C")
    records = [
        record(A),
        record(C, grade="S"),
        record(lab, "lab", credits=1),
        record(D, credits=4),
    ]
    assert _outcome(program(labs, named("d", D), total=8), records, courses=courses) == (
        "partial",
        0,
    )


def test_an_approval_that_undoes_another_program_is_not_enough():
    # The approval would finish the second major only with a course the first one needs.
    ask = node("ask", "manual", reason="Approval")
    both = {"courses": [B, D]}
    either = node("either", "any", children=[node("two", "count", n=2, filter=both), ask])
    limit = dict(
        a={"component": "major", "where": "this"},
        b={"component": "major", "where": "others"},
        max_courses=1,
        note="Limit",
        source_id="pub",
    )
    pair = node("pair", "count", n=2, filter=both)
    programs = [
        program(either, credits("free", 3, fill_to_total=True, component="elective"), total=9),
        program(pair, pid="second", total=3, sharing=[limit]),
    ]
    share = {"major_residency_share": 0.5}
    records = [record(B, grade=None, status="in_progress"), record(C), record(D, credits=4)]
    r = audit(*setup(programs, records, [course(B, 4), course(C), course(D, 4)], regs=share))
    assert [p.status for p in r.programs] == ["in_progress", "partial"]


def test_transfer_credit_replaced_by_a_retake_raises_no_residency_question():
    old = record(A, "old", grade="T", origin="transfer")
    new = record(A, "new", grade=None, status="in_progress")
    status, r = _status(program(named("a", A, min_grade="C")), [old, new])
    assert status == "in_progress"
    assert not any("last 25%" in w for w in r.warnings)
    assert filled(r)["a"] == [A]


def test_a_question_about_one_program_survives_a_conflict_between_two_others():
    ask = node("ask", "manual", reason="Approval")
    both = {"courses": [B, D]}
    either = node("either", "any", children=[node("two", "count", n=2, filter=both), ask])
    limit = dict(
        a={"component": "major", "where": "this"},
        b={"component": "minor", "where": "others"},
        max_courses=0,
        note="Limit",
        source_id="pub",
    )
    pair = node("pair", "count", n=2, filter=both)
    programs = [
        program(either, total=6, sharing=[limit]),
        program(pair, pid="second", kind="minor", total=6),
        program(named("c", C, min_grade="C"), pid="third", kind="minor", total=3),
    ]
    r = audit(*setup(programs, [record(B), record(D), record(C, grade="S")]))
    assert [(p.status, p.review_count) for p in r.programs] == [
        ("complete", 0),
        ("not_started", 0),
        ("needs_review", 1),
    ]


def test_free_electives_that_add_no_hours_ignore_the_group_around_them():
    free = credits("free", 3, fill_to_total=True, co_satisfy=True)
    block = node("block", "all", children=[named("a", A), free], hours={"min": 9, "max": 9})
    assert _status(program(block), [record(A), record(B)])[0] == "partial"


def test_fractions_of_an_hour_add_up_exactly():
    p = program(named("a", A), named("b", B), total=2.6)
    records = [record(A, credits=1.4), record(B, credits=1.2, grade=None, status="in_progress")]
    courses = [course(A, 1.4), course(B, 1.2)]
    assert _status(p, records, courses=courses)[0] == "in_progress"


def test_an_ungraded_gpa_is_asked_about_when_an_approval_is_the_first_credit():
    rule = dict(label="Major GPA", minimum=2, scope="nodes", node_ids=["a"])
    p = program(named("a", A, min_grade="C"), gpa_rules=[rule])
    assert _outcome(p, [record(A, grade="S")]) == ("needs_review", 2)


LARGE = dict(
    residency=[dict(total_hours={"min": 120, "max": 200}, minimum_hours=30)],
)


def test_the_last_quarter_in_residence_is_kept_when_a_finished_attempt_could_replace_it():
    records = [
        record(A, "exam", grade="S", origin="exam", credits=4),
        record(A, "again", grade=None, status="in_progress", credits=4),
        record(C, credits=30),
        record(B, origin="exam", credits=94),
    ]
    p = program(named("a", A, min_grade="C"), named("c", C), named("b", B), total=128)
    courses = [course(A, 4), course(B, 94), course(C, 30)]
    r = audit(*setup([p], records, courses, regs=LARGE))
    assert r.programs[0].status == "in_progress"
    assert next(h for h in r.programs[0].hours if "Last 25%" in h.label).in_progress == 4


def test_a_grade_to_confirm_can_settle_the_last_quarter_in_residence():
    records = [
        record(A, "exam", origin="exam", credits=4),
        record(D, "usc", grade="S", credits=4),
        record(C, credits=30),
        record(B, origin="exam", credits=94),
    ]
    pick = node("pick", "any", children=[named("a", A), named("d", D, min_grade="C")])
    p = program(pick, named("c", C), named("b", B), total=128)
    courses = [course(A, 4), course(B, 94), course(C, 30), course(D, 4)]
    r = audit(*setup([p], records, courses, regs=LARGE))
    assert (r.programs[0].status, r.programs[0].review_count) == ("needs_review", 1)


def test_a_transfer_retake_does_not_replace_finished_credit_to_avoid_the_residency_rule():
    records = [
        record(B, origin="exam", credits=16),
        record(A, "old", credits=4),
        record(A, "new", grade=None, origin="transfer", status="in_progress", credits=4),
    ]
    p = program(named("b", B), named("a", A), total=20)
    r = audit(*setup([p], records, [course(A, 4), course(B, 16)]))
    assert r.programs[0].status == "partial"
    assert [x.record_id for x in r.programs[0].requirements[1].applied] == ["old"]


def test_transfer_credit_turns_the_last_quarter_into_a_question_only_with_enough_hours():
    p = program(named("a", A), named("b", B), total=16)
    courses = [course(A, 4), course(B, 12)]
    moved = record(B, origin="transfer", credits=12)
    assert _status(p, [record(A, credits=4), moved], courses=courses)[0] == "needs_review"
    courses[0] = course(A, 3)
    p = program(named("a", A), named("b", B), total=15)
    assert _status(p, [record(A), moved], courses=courses)[0] == "partial"
