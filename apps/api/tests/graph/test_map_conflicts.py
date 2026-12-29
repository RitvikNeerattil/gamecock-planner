import pytest
from audit.fixtures import A, B, C, D, course, hours, named, program

from gamecock.catalog.files import FileCatalogRepository
from gamecock.courses import CourseIndex
from gamecock.prereq.map_conflicts import map_conflicts
from gamecock.settings import DEFAULT_CATALOG_DIR


def needs(code, **kwargs):
    return {"op": "course", "course": code, **kwargs}


def mapped(*terms):
    """Each term is a list of map items, and each item is a list of alternative courses."""
    return program(
        named("x", A),
        major_map=[
            {
                "index": n,
                "items": [
                    {"label": " or ".join(codes) or "Elective", "hours": hours(3), "courses": codes}
                    for codes in items
                ],
            }
            for n, items in enumerate(terms, 1)
        ],
    )


@pytest.mark.parametrize(
    ("terms", "prerequisite", "expected"),
    [
        ([[[B]], [[A]]], needs(B), set()),
        ([[[B]], [[A]]], needs(B, min_grade="C"), set()),
        ([[[A]], [[B]]], needs(B), {A}),
        ([[[A], [B]]], needs(B), {A}),
        ([[[A], [B]]], needs(B, concurrent=True), set()),
        ([[[A, B]]], needs(B, concurrent=True), {A}),
        ([[[]], [[A]]], needs(B), {A}),
        ([[[B]]], needs(C), set()),
        ([[[A]]], {"op": "any", "items": [needs(B), needs(C)]}, {A}),
        ([[[C]], [[A]]], {"op": "any", "items": [needs(B), needs(C)]}, set()),
        ([[[C]], [[A]]], {"op": "all", "items": [needs(B), needs(C)]}, {A}),
        ([[[A]]], {"op": "other", "text": "Placement"}, set()),
        ([[[A]]], {"op": "any", "items": [needs(B), {"op": "other", "text": "Exam"}]}, set()),
    ],
)
def test_map_order(terms, prerequisite, expected):
    index = CourseIndex([course(A, prerequisites=prerequisite), course(B), course(C)])
    assert map_conflicts(mapped(*terms), index) == expected


def test_cross_listings_missing_courses_and_programs_without_a_map():
    index = CourseIndex(
        [course(A, prerequisites=needs(B), cross_listed=[D]), course(C, cross_listed=[B])]
    )
    assert map_conflicts(mapped([[A]]), index) == {A, D}
    assert map_conflicts(mapped([[D]]), index) == {A, D}
    assert map_conflicts(mapped([[C]], [[A]]), index) == set()
    assert map_conflicts(mapped([["DEMO 999"]]), index) == set()
    assert map_conflicts(program(named("x", A)), index) == set()


def test_committed_computer_science_map():
    catalog = FileCatalogRepository(DEFAULT_CATALOG_DIR).get_catalog("2026-2027")
    index = CourseIndex(catalog.courses)
    found = {p.id: map_conflicts(p, index) for p in catalog.programs}
    assert found["computer-science-bscs"] == {"CSCE 145"}
    assert not any(codes for pid, codes in found.items() if pid != "computer-science-bscs")
