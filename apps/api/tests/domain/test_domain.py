from datetime import UTC, datetime

import pytest
from pydantic import TypeAdapter, ValidationError

from gamecock.domain.catalog import Discrepancy, Program, SharingRule
from gamecock.domain.grades import counts_in_gpa, earns_credit, is_recognised, meets_minimum
from gamecock.domain.prerequisites import PrereqExpr, iter_prereq_courses, iter_prereq_nodes
from gamecock.domain.requirements import CourseFilter, SubjectRange
from gamecock.domain.student import CourseRecord

SOURCE = {
    "id": "bulletin",
    "kind": "bulletin",
    "url": "https://example.edu/program",
    "retrieved_at": datetime(2026, 12, 29, tzinfo=UTC),
    "sha256": "0" * 64,
}


def program(**changes: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "demo-bs",
        "year": "2026-2027",
        "kind": "major",
        "title": "Demo",
        "college": "Demo College",
        "total_hours": {"min": 120, "max": 120},
        "requirements": [
            {
                "type": "all",
                "id": "major",
                "label": "Major",
                "component": "major",
                "children": [
                    {"type": "course", "id": "c1", "label": "One", "course": "DEMO 101"},
                    {
                        "type": "credits",
                        "id": "electives",
                        "label": "Electives",
                        "required_hours": 9,
                        "filter": {"ranges": [{"subject": "DEMO", "min_number": 500}]},
                    },
                ],
            }
        ],
        "sources": [SOURCE],
        "trust": "ingested",
    }
    return base | changes


@pytest.mark.parametrize(
    ("grade", "minimum", "expected"),
    [
        ("A", "C", True),
        ("C", "C", True),
        ("D+", "C", False),
        ("D", None, True),
        ("F", None, False),
        ("WF", "D", False),
        ("W", None, False),
        ("S", None, True),
        ("S", "C", None),
        ("SC", "C", True),
    ],
)
def test_minimum_grades(grade: str, minimum: str | None, expected: bool | None) -> None:
    assert meets_minimum(grade, minimum) is expected  # type: ignore[arg-type]


def test_wf_counts_in_gpa_but_earns_nothing() -> None:
    assert counts_in_gpa("WF")
    assert not earns_credit("WF")
    assert not counts_in_gpa("W")
    assert not counts_in_gpa("S")


def test_filter_combines_lists_ranges_outcomes_and_exclusions() -> None:
    selector = CourseFilter(
        ranges=(SubjectRange(subject="DEMO", min_number=500),),
        outcomes=("SCI",),
        exclude_courses=("DEMO 599",),
    )
    none = frozenset[str]()
    assert selector.matches(["DEMO 580"], hours=3, outcomes=none)
    assert not selector.matches(["DEMO 599"], hours=3, outcomes=none)
    assert not selector.matches(["DEMO 499"], hours=3, outcomes=none)
    assert selector.matches(["CHEM 111"], hours=3, outcomes=frozenset({"SCI"}))


def test_filter_can_require_course_hours() -> None:
    selector = CourseFilter.model_validate(
        {"outcomes": ["SCI"], "course_hours": {"min": 4, "max": 4}}
    )
    assert selector.matches(["DEMO 101"], hours=4, outcomes=frozenset({"SCI"}))
    assert not selector.matches(["DEMO 101"], hours=3, outcomes=frozenset({"SCI"}))


def test_program_round_trips() -> None:
    parsed = Program.model_validate(program())
    assert Program.model_validate_json(parsed.model_dump_json()) == parsed


def test_verified_needs_two_sources_for_every_rule() -> None:
    second = SOURCE | {"id": "map", "kind": "major_map", "url": "https://example.edu/map"}
    data = program(trust="verified", sources=[SOURCE, second])
    with pytest.raises(ValidationError, match="c1 has fewer than two sources"):
        Program.model_validate(data)
    section = data["requirements"][0]  # type: ignore[index]
    data["requirements"] = [section | {"source_ids": ["bulletin", "map"]}]
    assert Program.model_validate(data).trust == "verified"


def test_nodes_cannot_cite_unknown_sources() -> None:
    node = {
        "type": "course",
        "id": "x",
        "label": "X",
        "component": "major",
        "course": "DEMO 101",
        "source_ids": ["ghost"],
    }
    with pytest.raises(ValidationError, match="unknown source ids: ghost"):
        Program.model_validate(program(requirements=[node]))


def test_resolved_discrepancy_needs_a_reason() -> None:
    data = {
        "id": "d1",
        "program_id": "demo-bs",
        "year": "2026-2027",
        "kind": "hours",
        "detail": "The map shows 3 hours, the bulletin 4.",
        "source_ids": ["bulletin", "map"],
        "status": "resolved",
    }
    with pytest.raises(ValidationError, match="needs a resolution and a reviewer"):
        Discrepancy.model_validate(data)


def test_duplicate_node_ids_are_rejected() -> None:
    node = {"type": "course", "id": "x", "label": "X", "component": "major", "course": "DEMO 101"}
    with pytest.raises(ValidationError, match="duplicate node ids: x"):
        Program.model_validate(program(requirements=[node, node]))


def test_rules_must_point_at_real_nodes() -> None:
    rule = {"label": "GPA", "minimum": 2, "scope": "nodes", "node_ids": ["nope"]}
    with pytest.raises(ValidationError, match="unknown node ids: nope"):
        Program.model_validate(program(gpa_rules=[rule]))


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match="student_name"):
        CourseRecord.model_validate(
            {"id": "1", "code": "DEMO 101", "hours": 3, "status": "completed", "student_name": "x"}
        )


def test_sharing_scope_is_unambiguous() -> None:
    with pytest.raises(ValidationError, match="exactly one"):
        SharingRule.model_validate(
            {"a": {}, "b": {"component": "minor"}, "note": "n", "source_id": "bulletin"}
        )


def test_prerequisite_tree() -> None:
    expr = TypeAdapter(PrereqExpr).validate_python(
        {
            "op": "all",
            "items": [
                {"op": "course", "course": "CSCE 215"},
                {
                    "op": "any",
                    "items": [
                        {"op": "course", "course": "CSCE 146", "min_grade": "C"},
                        {"op": "other", "text": "placement"},
                    ],
                },
            ],
        }
    )
    assert [c.course for c in iter_prereq_courses(expr)] == ["CSCE 215", "CSCE 146"]


@pytest.mark.parametrize(
    ("grade", "minimum", "expected"),
    [
        ("TB+", "C", True),
        ("TC", "C", True),
        ("TC", "B", False),
        ("TD+", None, False),
        ("TF", None, False),
        ("D", None, False),
        ("CR", None, True),
        ("CR", "C", None),
        ("TR", "C", None),
        ("W", None, False),
    ],
)
def test_transfer_grades(grade: str, minimum: str | None, expected: bool | None) -> None:
    assert meets_minimum(grade, minimum, origin="transfer") is expected  # type: ignore[arg-type]


def test_transfer_work_never_enters_the_gpa() -> None:
    assert not counts_in_gpa("TA", origin="transfer")
    assert not counts_in_gpa("A", origin="transfer")


def test_unknown_tokens_are_not_recognised() -> None:
    assert is_recognised("CR", origin="exam")
    assert not is_recognised("CR")
    assert not is_recognised("QX", origin="transfer")
    assert not earns_credit("QX", origin="transfer")


def test_spring_2020_s_means_d() -> None:
    assert meets_minimum("S", "C", term="Spring 2020") is False
    assert meets_minimum("S", "C", term="Fall 2024") is None
    assert meets_minimum("S+", "C", term="Spring 2020") is True


def test_match_all_intersects_selectors() -> None:
    selector = CourseFilter(
        ranges=(SubjectRange(min_number=121, max_number=121),), outcomes=("GFL",), match="all"
    )
    gfl = frozenset({"GFL"})
    assert selector.matches(["DEMO 121"], hours=3, outcomes=gfl)
    assert not selector.matches(["DEMO 122"], hours=3, outcomes=gfl)
    assert not selector.matches(["DEMO 121"], hours=3, outcomes=frozenset())


def test_cross_listed_codes_match_and_exclude() -> None:
    selector = CourseFilter(courses=("DEMO 587",), exclude_courses=("STAT 588",))
    none = frozenset[str]()
    assert selector.matches(["STAT 587", "DEMO 587"], hours=3, outcomes=none)
    assert not selector.matches(["DEMO 587", "STAT 588"], hours=3, outcomes=none)


def test_codes_without_a_number_match_no_range() -> None:
    anything = SubjectRange()
    assert not anything.matches("MATH 1XX")
    assert not anything.matches("GEN ELEC")
    assert anything.matches("MATH 141")


def test_spring_2020_scale_is_usc_only() -> None:
    assert meets_minimum("S", "C", origin="transfer", term="Spring 2020") is None
    assert meets_minimum("SC", "C", origin="transfer", term="Spring 2020") is None


def test_program_prerequisites_need_no_component() -> None:
    entry = {"type": "course", "id": "entry", "label": "Entry", "course": "DEMO 100"}
    assert Program.model_validate(program(prerequisites=entry)).prerequisites is not None


def test_prerequisite_ranges_are_visited() -> None:
    expr = TypeAdapter(PrereqExpr).validate_python(
        {"op": "any", "items": [{"op": "range", "range": {"subject": "MATH", "min_number": 111}}]}
    )
    assert not list(iter_prereq_courses(expr))
    assert [n.op for n in iter_prereq_nodes(expr)] == ["range"]
