import pytest
from audit.fixtures import A, B, C, D, course, credits, hours, named, node, program, record, setup

from gamecock.audit.normalize import AuditInputError
from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.repository import Catalog
from gamecock.domain.catalog import Manifest
from gamecock.domain.student import GraphRequest
from gamecock.graph import build
from gamecock.settings import DEFAULT_CATALOG_DIR

E = "DEMO 205"


def needs(code, **kwargs):
    return {"op": "course", "course": code, **kwargs}


def every(*items):
    return {"op": "all", "items": items}


def some(*items):
    return {"op": "any", "items": items}


def text(words):
    return {"op": "other", "text": words}


def graph(programs, records=(), courses=(), **kwargs):
    request, source = setup(programs, records, courses, **kwargs)
    manifest = Manifest(
        year=request.year,
        updated_at=source.updated_at,
        program_count=len(source.programs),
        course_count=len(source.courses),
        sources=(),
    )
    snapshot = Catalog(manifest, source.programs, source.courses, source.core, source.regulations)
    return build(GraphRequest.model_validate(request.model_dump()), snapshot)


def one(rule, records=(), others=(B, C, D), **kwargs):
    """The graph of a program that needs course A alone."""
    courses = [course(A, prerequisites=rule, **kwargs), *(course(c) for c in others)]
    return graph([program(named("a", A))], records, courses)


def find(result, code):
    return next(n for n in result.nodes if n.code == code)


def edges(result, target=A):
    return {(e.source, e.group) for e in result.edges if e.target == target}


@pytest.mark.parametrize(
    ("rule", "records", "status"),
    [
        (None, [], "available"),
        (needs(B), [], "locked"),
        (needs(B), [record(B)], "available"),
        (needs(B, min_grade="C"), [record(B, grade="D")], "locked"),
        (needs(B, min_grade="C"), [record(B, grade="C")], "available"),
        (needs(B, min_grade="C"), [record(B, grade="S")], "needs_review"),
        (needs(B), [record(B, status="in_progress", grade=None, term="Fall 2026")], "conditional"),
        (needs(B), [record(B, status="in_progress", grade=None)], "conditional"),
        (needs(B), [record(B, status="unresolved", grade="EX")], "needs_review"),
        (needs(B), [record(B, status="withdrawn", grade="W")], "locked"),
        (needs(B), [record(B, superseded=True)], "locked"),
        (some(needs(B), needs(C)), [record(C)], "available"),
        (every(needs(B), needs(C)), [record(C)], "locked"),
        (text("Permission"), [], "needs_review"),
        (some(needs(B), text("Exam")), [], "needs_review"),
        (some(needs(B), text("Exam")), [record(B)], "available"),
        (every(needs(B), text("Audition")), [record(B)], "needs_review"),
        (every(needs(B), text("Audition")), [], "locked"),
        # The student can take B at the same time, unless B itself has to wait.
        (needs(B, concurrent=True), [], "available"),
        (needs(B, concurrent=True, min_grade="C"), [], "available"),
        (needs(B), [record("DEMO 2XX", origin="transfer", grade="T")], "locked"),
    ],
)
def test_status_of_a_course_still_to_take(rule, records, status):
    assert find(one(rule, records), A).status == status


def test_status_of_a_course_on_the_transcript():
    def status(**kwargs):
        return find(one(needs(B), [record(A, **kwargs)]), A)

    assert status().status == "complete"
    assert status(status="in_progress", grade=None).status == "in_progress"
    assert status(status="unresolved", grade="EX").notes == ("Confirm your grade for this course.",)
    assert status(grade=None).status == "needs_review"
    assert status(status="no_credit", grade="F").status == "locked"
    assert status(grade="F").status == "locked"


def test_a_grade_below_the_program_minimum_does_not_finish_a_course():
    courses = [course(A)]
    result = graph([program(named("a", A, min_grade="C"))], [record(A, grade="D")], courses)
    assert find(result, A).status == "available"
    assert "C or better" in find(result, A).notes[0]
    unclear = graph([program(named("a", A, min_grade="C"))], [record(A, grade="S")], courses)
    assert find(unclear, A).status == "needs_review"
    # Only a required use can demand more than the easiest optional one.
    either = node("x", "any", children=[named("a", A, min_grade="C"), named("b", B)])
    assert find(graph([program(either)], [record(A, grade="D")], courses), A).status == "available"
    mixed = program(
        named("a", A), node("y", "any", children=[named("c", A, min_grade="B"), named("d", B)])
    )
    assert find(graph([mixed], [record(A, grade="D")], courses), A).status == "complete"


def test_alternatives_share_a_group():
    result = one(every(some(needs(B, min_grade="C"), needs(C)), needs(D, concurrent=True)))
    groups = find(result, A).groups
    assert [g.text for g in groups] == [f"{B} (C or better) or {C}", f"{D} (same term allowed)"]
    assert edges(result) == {(B, groups[0].id), (C, groups[0].id), (D, groups[1].id)}
    by_source = {e.source: e for e in result.edges}
    assert by_source[B].min_grade == "C"
    assert by_source[D].concurrent
    assert not by_source[C].concurrent


def test_nested_alternatives_become_equivalent_groups():
    result = one(some(every(needs(B), needs(C)), needs(D)), [record(D)])
    first, second = find(result, A).groups
    assert edges(result) == {(B, first.id), (D, first.id), (C, second.id), (D, second.id)}
    assert {first.status, second.status} == {"confirmed"}
    # "B or (B and C)" is only B.
    assert edges(one(some(needs(B), every(needs(B), needs(C))))) == {(B, f"{A}#1")}


def test_a_condition_with_too_many_groups_is_shown_whole():
    rule = some(*(every(needs(B), needs(C), needs(D), text(f"T{n}")) for n in range(4)))
    result = one(rule, [record(B), record(C), record(D)])
    (group,) = find(result, A).groups
    assert not group.drawn
    assert group.text.count(" or ") == 3
    assert group.status == "unresolved"
    assert not edges(result)


def test_unparsed_text_is_kept_beside_the_drawn_alternatives():
    result = one(some(needs(B), text("placement exam")))
    a = find(result, A)
    assert a.unparsed == ("placement exam",)
    assert a.groups[0].text == f"{B} or placement exam"
    assert a.groups[0].drawn
    alone = find(one(text("placement exam")), A)
    assert not alone.groups[0].drawn


def test_ranges_are_described_and_judged_but_not_drawn():
    rule = {"op": "range", "range": {"subject": "DEMO", "min_number": 202}}
    group = find(one(rule), A).groups[0]
    assert group.text == "any DEMO course numbered 202 or higher"
    assert (group.status, group.drawn) == ("unmet", False)
    assert find(one(rule, [record(B)]), A).status == "available"


def test_same_term_courses_wait_for_each_other():
    courses = [
        course(A, prerequisites=needs(B, concurrent=True)),
        course(B, prerequisites=needs(C)),
        course(C),
    ]
    chain = [program(named("a", A))]
    assert find(graph(chain, [], courses), A).status == "locked"
    assert find(graph(chain, [record(C)], courses), A).status == "available"
    taking = [record(C, status="in_progress", grade=None)]
    assert find(graph(chain, taking, courses), A).status == "conditional"
    now = [record(C), record(B, status="in_progress", grade=None)]
    assert find(graph(chain, now, courses), A).status == "conditional"
    note = find(graph(chain, [record(C)], courses), A).notes
    assert note == (f"Take {B} before this course or in the same term.",)


@pytest.mark.parametrize("field", ["prerequisites", "corequisites"])
def test_a_lecture_and_lab_that_need_each_other_are_both_available(field):
    courses = [
        course(A, **{field: needs(B, concurrent=True)}),
        course(B, **{field: needs(A, concurrent=True)}),
    ]
    result = graph([program(named("a", A), named("b", B))], [], courses)
    assert {n.status for n in result.nodes} == {"available"}
    assert {n.depth for n in result.nodes} == {0}
    assert {e.kind for e in result.edges} == {field.removesuffix("s")}
    assert len(result.edges) == 2


def test_an_impossible_cycle_needs_review():
    courses = [
        course(A, prerequisites=needs(B)),
        course(B, prerequisites=needs(C)),
        course(C, prerequisites=needs(A)),
        course(D, prerequisites=needs(A)),
    ]
    result = graph([program(named("d", D))], [], courses)
    for code in (A, B, C):
        assert find(result, code).status == "needs_review"
        assert "depend on each other" in find(result, code).notes[0]
        assert find(result, code).depth == 0
    assert find(result, D).status == "locked"
    assert find(result, D).depth == 1
    assert find(graph([program(named("d", D))], [record(C)], courses), B).status == "available"


def test_a_cycle_with_another_way_in_is_an_ordinary_lock():
    courses = [
        course(A, prerequisites=some(needs(B), needs(C))),
        course(B, prerequisites=needs(A)),
        course(C),
    ]
    result = graph([program(named("a", A))], [], courses)
    assert (find(result, A).status, find(result, C).status) == ("locked", "available")
    itself = one(needs(A), others=())
    assert find(itself, A).status == "needs_review"
    assert not itself.edges


def test_the_two_cycles_in_the_bulletin():
    courses = FileCatalogRepository(DEFAULT_CATALOG_DIR).get_catalog("2026-2027").courses
    # Each of these allows the other in the same term, so both only wait for earlier courses.
    pair = [program(named("a", "ECHE 466"), named("b", "ECHE 567"))]
    before = [record(c) for c in ("ECHE 430", "ECHE 440", "ECHE 465", "ECHE 322")]
    both = graph(pair, before, courses)
    assert {find(both, c).status for c in ("ECHE 466", "ECHE 567")} == {"available"}
    assert find(graph(pair, before[1:], courses), "ECHE 466").status == "locked"
    # These do not, so the printed rules cannot be met by anyone.
    impossible = find(graph([program(named("a", "LANU 106"))], [], courses), "LANU 106")
    assert impossible.status == "needs_review"
    assert any("depend on each other" in n for n in impossible.notes)


def test_cross_listed_codes_are_one_node_under_the_program_code():
    courses = [
        course(A, prerequisites=needs(D)),
        course(B, cross_listed=[D]),
        course(D, cross_listed=[B]),
    ]
    result = graph([program(named("a", A), named("b", B))], [record(D)], courses)
    assert [n.code for n in result.nodes] == [B, A]
    assert find(result, B).status == "complete"
    assert find(result, B).aliases == (D,)
    assert edges(result) == {(B, f"{A}#1")}
    assert find(result, A).status == "available"


def test_missing_courses_do_not_fail():
    result = one(needs("GONE 101"), [record("OLD 1XX", title="Old course")], others=())
    gone, old = find(result, "GONE 101"), find(result, "OLD 1XX")
    assert (gone.status, gone.hours, gone.title) == ("needs_review", None, "GONE 101")
    assert "not in this year's catalog" in gone.notes[0]
    assert (old.status, old.title) == ("complete", "Old course")
    # Nobody can take GONE 101 any more, so its rule asks for an advisor instead of blocking.
    assert find(result, A).status == "needs_review"
    assert find(graph([program(named("x", "GONE 101"))], [], []), "GONE 101").required


def test_a_map_conflict_needs_review_instead_of_blocking():
    def result(records=(), **kwargs):
        terms = [{"index": 1, "items": [{"label": A, "hours": hours(3), "courses": [A]}]}]
        courses = [course(A, prerequisites=needs(B)), course(B), course(C, prerequisites=needs(A))]
        return graph([program(named("a", A), named("c", C), major_map=terms)], records, courses)

    a = find(result(), A)
    assert a.status == "needs_review"
    assert "major map" in a.notes[0]
    assert a.groups[0].status == "unresolved"
    assert find(result(), C).status == "locked"
    assert find(result([record(B)]), A).status == "available"
    assert find(result([record(B)]), A).notes == ()
    assert find(result([record(A)]), A).notes == ()


def test_long_choices_become_lists():
    codes = [f"DEMO {n}" for n in range(301, 311)]
    many = [course(c) for c in codes]
    options = [named(c.lower().replace(" ", "-"), c) for c in codes]
    p = program(
        node("pick", "any", n=2, children=options),
        credits("level", 6, {"ranges": [{"subject": "DEMO", "min_number": 305}]}),
        credits("listed", 3, {"courses": codes[:9]}),
        credits("short", 3, {"courses": codes[:2]}),
        node("only", "count", n=1, filter={"courses": [A]}),
    )
    result = graph([p], [record(codes[9])], [course(A), *many])
    lists = {x.node_id: x for x in result.lists}
    assert lists.keys() == {"pick", "level", "listed"}
    assert lists["pick"].rule == "Choose 2 of 10 options."
    assert (lists["pick"].course_count, lists["pick"].courses) == (10, tuple(codes))
    assert lists["level"].rule == "Take 6 hours from DEMO 305 or higher."
    assert lists["level"].courses == tuple(codes[4:])
    assert {n.code: n.required for n in result.nodes} == {
        A: True,
        codes[0]: False,
        codes[1]: False,
        codes[9]: False,
    }
    assert find(result, codes[9]).status == "complete"


def test_a_list_counts_cross_listed_codes_once_and_stops_at_100():
    courses = [course(f"DEMO {n}", cross_listed=[f"ALSO {n}"]) for n in range(301, 421)]
    courses += [course(f"ALSO {n}", cross_listed=[f"DEMO {n}"]) for n in range(301, 421)]
    p = program(credits("level", 6, {"ranges": [{"subject": "DEMO", "min_number": 300}]}))
    (row,) = graph([p], [], courses).lists
    assert row.course_count == 120
    assert row.courses == tuple(f"DEMO {n}" for n in range(301, 401))


def test_choices_and_confirmations_replace_their_alternatives():
    tracks = node(
        "track",
        "any",
        children=[
            node("one", "all", children=[named("a", A), named("b", B)]),
            node("two", "all", children=[named("c", C)]),
        ],
    )
    language = node(
        "language",
        "any",
        children=[node("placed", "attest", prompt="Placed?"), named("d", D)],
    )
    p, courses = program(tracks, language), [course(c) for c in (A, B, C, D)]

    def required(**kwargs):
        return {n.code: n.required for n in graph([p], [], courses, **kwargs).nodes}

    assert required() == dict.fromkeys((A, B, C, D), False)
    assert required(choices=["main/one"]) == {A: True, B: True, D: False}
    assert required(attested=["main/placed"]) == {A: False, B: False, C: False}
    for bad in (
        {"choices": ["main/a"]},
        {"attested": ["main/one"]},
        {"choices": ["x/one"]},
        {"choices": ["main/one", "main/two"]},
    ):
        with pytest.raises(AuditInputError):
            required(**bad)


def test_optional_nodes_are_not_required():
    p = program(named("a", A), named("b", B, optional=True))
    result = graph([p], [], [course(A), course(B)])
    assert {n.code: n.required for n in result.nodes} == {A: True, B: False}


def test_alternatives_nobody_needs_are_not_followed():
    courses = [
        course(A, prerequisites=some(needs(B), needs(C))),
        course(B),
        course(C, prerequisites=needs(D)),
        course(D),
    ]
    named_too = graph([program(named("a", A), named("b", B))], [], courses)
    assert {n.code for n in named_too.nodes} == {A, B, C}
    c = find(named_too, C)
    assert (c.status, c.groups[0].text, c.groups[0].drawn) == ("locked", D, False)
    open_ = graph([program(named("a", A))], [], courses)
    assert {n.code for n in open_.nodes} == {A, B, C, D}
    # A finished course needs no more prerequisites, but the ones already drawn stay connected.
    finished = graph([program(named("a", A))], [record(A), record(E)], [*courses, course(E)])
    assert {n.code for n in finished.nodes} == {A, E}


def test_program_prerequisites_and_several_programs():
    first = program(named("a", A), pid="first", prerequisites=named("b", B))
    second = program(named("a", A), pid="second")
    result = graph([first, second], [], [course(A), course(B)])
    assert find(result, A).program_ids == ("first", "second")
    assert find(result, B).required


def test_depth_is_the_longest_chain_and_output_is_stable():
    courses = [
        course(A),
        course(B, prerequisites=needs(A)),
        course(C, prerequisites=some(needs(A), needs(B))),
    ]
    p = program(named("a", A), named("b", B), named("c", C))
    result = graph([p], [], courses)
    assert {n.code: n.depth for n in result.nodes} == {A: 0, B: 1, C: 2}
    assert graph([p], [], courses[::-1]) == result


def test_bad_requests_are_rejected():
    p = program(named("a", A), excluded_with=["other"])
    with pytest.raises(AuditInputError):
        graph([p, program(named("a", A), pid="other")])
    with pytest.raises(AuditInputError):
        graph([p], [record(A, rid="1"), record(B, rid="1")])


@pytest.mark.parametrize(
    ("grade", "origin", "expected"),
    [("D", "usc", "locked"), ("S", "usc", "needs_review"), ("CR", "transfer", "needs_review")],
)
@pytest.mark.parametrize("field", ["prerequisites", "corequisites"])
def test_a_finished_partner_is_judged_by_its_own_grade(field, grade, origin, expected):
    rule = needs(B, concurrent=field == "prerequisites", min_grade="C")
    courses = [course(A, **{field: rule}), course(B)]
    finished = record(B, grade=grade, origin=origin)
    result = graph([program(named("a", A))], [finished], courses)
    assert find(result, A).status == expected

    retake = record(B, "again", grade=None, status="in_progress")
    if grade == "D":
        result = graph([program(named("a", A))], [finished, retake], courses)
        assert find(result, A).status == "conditional"


def test_a_confirmed_statement_takes_one_place_of_a_choice():
    test = node("test", "attest", prompt="Placed?")
    many = [named(f"c{i}", f"DEMO {300 + i}") for i in range(10)]
    p = program(node("two", "any", n=2, children=[test, *many]))
    result = graph([p], attested=["main/test"])
    assert [x.rule for x in result.lists] == ["Choose 1 of 10 options."]
    with pytest.raises(AuditInputError, match="Too many"):
        graph([p], attested=["main/test"], choices=["main/c1", "main/c2", "main/c3"])


def test_an_unclear_grade_is_asked_about_against_its_minimum():
    p = program(named("a", A, min_grade="C"))
    result = graph([p], [record(A, grade="S")], [course(A)])
    assert find(result, A).notes == ("Confirm that your grade counts as C or better.",)
