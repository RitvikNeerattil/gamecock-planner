"""Hand-worked audits of invented students against the committed 2026-2027 catalog.

The expected values were written by another model from the published pages, without seeing the
engine. Do not edit them to make this test pass.
"""

import json
from functools import cache
from pathlib import Path

import pytest

from gamecock.audit import audit
from gamecock.audit.normalize import Catalog
from gamecock.catalog.files import FileCatalogRepository
from gamecock.domain.requirements import AttestNode, iter_nodes
from gamecock.domain.student import AuditRequest
from gamecock.settings import DEFAULT_CATALOG_DIR

CASES = sorted((Path(__file__).parents[1] / "fixtures" / "audits").glob("*.json"))
SECTIONS = {
    "1. Carolina Core": ["carolina-core"],
    "3. Program Requirements": ["program-requirements"],
    "4. Major Requirements": ["major-requirements"],
    "Founding Documents Requirement": ["founding-documents"],
    "Prerequisites": ["prerequisites"],
    "Minor Requirements": ["minor-core-courses", "minor-elective-courses"],
}
# "2. College Requirements" holds no hours and "Degree Requirements" repeats the program totals.
UNMAPPED = {"2. College Requirements", "Degree Requirements"}


@cache
def catalog() -> Catalog:
    snapshot = FileCatalogRepository(DEFAULT_CATALOG_DIR).get_catalog("2026-2027")
    assert snapshot is not None
    return Catalog.from_snapshot(snapshot)


def test_every_case_is_present():
    assert len(CASES) == 15


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_hand_worked_audit(path):
    case = json.loads(path.read_text(encoding="utf-8"))
    request, expected = case["request"], case["expected"]
    if expected.get("assumes_gfl_placement_attested"):
        # The cases know no internal ids, so bind the placement question here.
        request["attested"] = [
            f"{p.id}/{n.id}"
            for p in catalog().programs
            if p.id in request["program_ids"]
            for root in p.requirements
            for n in iter_nodes(root)
            if isinstance(n, AttestNode)
        ]
        assert request["attested"]
    result = audit(AuditRequest.model_validate(request), catalog())
    assert {p.program_id for p in result.programs} == expected["programs"].keys()

    for p in result.programs:
        want = expected["programs"][p.program_id]
        hours = {h.label: h for h in p.hours}
        gpas = {g.label: g.actual for g in p.gpa}
        roots = {n.id: n for n in p.requirements}
        assert p.status == want["status"]
        if p.kind == "major":
            assert hours["Degree hours"].earned == expected["degree_hours"]["earned"]
            assert hours["Degree hours"].in_progress == expected["degree_hours"]["in_progress"]
            assert hours["Degree hours"].required == expected["degree_hours"]["required"]
            assert hours["Carolina Core hours"].earned == want["core_hours"]["earned"]
            for label, value in (
                ("Institutional GPA", expected["institutional_gpa"]),
                ("Program GPA", want["program_gpa"]),
            ):
                assert gpas[label] == (value if value is None else pytest.approx(value, abs=6e-4))
        for key, label in (
            ("total_met", "Hours in residence"),
            ("major_met", "Major hours in residence"),
            ("minor_met", "Minor hours in residence"),
        ):
            if key in want.get("residency", {}):
                assert hours[label].met == want["residency"][key], label
        assert want["sections"].keys() <= SECTIONS.keys() | UNMAPPED
        for title, section in want["sections"].items():
            if title in UNMAPPED:
                continue
            nodes = [roots[i] for i in SECTIONS[title]]
            if len(nodes) == 1:
                assert nodes[0].status == section["status"], title
            # Founding Documents reuses a course, so the engine reports no hours for it.
            if title != "Founding Documents Requirement":
                applied = sum(n.hours_applied for n in nodes)
                assert applied == section["met_hours"] + section["in_progress_hours"], title
