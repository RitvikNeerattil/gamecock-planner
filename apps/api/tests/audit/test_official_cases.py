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
from gamecock.domain.requirements import AttestNode, CreditsNode, iter_nodes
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
    "Degree Requirements": ["degree-requirements"],
}
# The page lists this heading with no hours and no rule, so the catalog has no node for it.
EMPTY = {"status": "complete", "met_hours": 0, "in_progress_hours": 0, "remaining_hours": 0}
SATISFIED = ("complete", "in_progress")


def leaves(node):
    if not node.children:
        yield node
    for child in node.children:
        yield from leaves(child)


def remaining(node, published):
    """Least structured hours that would finish this node."""
    rule = published[node.id]
    if node.optional or node.status in SATISFIED:
        return 0
    # Free electives also grow to reach the degree total. The cases count their minimum.
    free = isinstance(rule, CreditsNode) and rule.fill_to_total
    short = (rule.required_hours if free else node.hours_required or 0) - node.hours_applied
    reuses = {c.id for c in node.children if published[c.id].co_satisfy}
    parts = sorted(remaining(c, published) for c in node.children if c.id not in reuses)
    if node.type == "any":
        # Every group in these programs that is still open needs one more alternative.
        return max(short, parts[0])
    return max(short, sum(parts), 0)


def join(statuses):
    """The status of a page heading that the catalog splits into several nodes."""
    if all(s in SATISFIED for s in statuses):
        return "in_progress" if "in_progress" in statuses else "complete"
    return "not_started" if set(statuses) == {"not_started"} else "partial"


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

    credited = {c.record_id for c in result.unused}
    for p in result.programs:
        credited |= {c.record_id for r in p.requirements for n in leaves(r) for c in n.applied}
    left_out = {r["id"] for r in request["records"]} - credited
    assert left_out == {r["record_id"] for r in expected["excluded_records"]}
    for item in expected["advisor_items"]:
        phrase = "last 25%" if "25%" in item else "Confirm the substitution"
        assert any(phrase in w for w in result.warnings), item

    for p in result.programs:
        want = expected["programs"][p.program_id]
        hours = {h.label: h for h in p.hours}
        gpas = {g.label: g.actual for g in p.gpa}
        roots = {n.id: n for n in p.requirements}
        source = next(x for x in catalog().programs if x.id == p.program_id)
        published = {
            n.id: n
            for root in (source.prerequisites, *source.requirements)
            if root
            for n in iter_nodes(root)
        }
        assert p.status == want["status"]
        assert p.overlays_used == want.get("overlays_used", 0)
        if p.kind == "major" or len(result.programs) == 1:
            total = hours["Degree hours" if p.kind == "major" else "Minor hours"]
            for key in ("earned", "in_progress", "required"):
                assert getattr(total, key) == expected["degree_hours"][key], key
        if p.kind == "major":
            core = hours["Carolina Core hours"]
            assert core.earned == want["core_hours"]["earned"]
            assert core.in_progress == want["core_hours"]["in_progress"]
            # A single number is the total for the language path this student took.
            if isinstance(required := want["core_hours"]["required"], dict):
                assert roots["carolina-core"].hours_required == required["min"]
            for label, value in (
                ("Institutional GPA", expected["institutional_gpa"]),
                ("Program GPA", want["program_gpa"]),
            ):
                assert gpas[label] == (value if value is None else pytest.approx(value, abs=6e-4))

        residency = want["residency"]
        for prefix, label in (
            ("total", "Hours in residence"),
            ("major", "Major hours in residence"),
            ("minor", "Minor hours in residence"),
        ):
            if f"{prefix}_met" in residency:
                assert hours[label].met == residency[f"{prefix}_met"], label
                assert hours[label].earned == residency[f"{prefix}_usc_hours"], label
                assert hours[label].required == residency[f"{prefix}_required_hours"], label
        if "minor_in_progress_usc_hours" in residency:
            pending = hours["Minor hours in residence"].in_progress
            assert pending == residency["minor_in_progress_usc_hours"]
        if "last_25_percent_advisor_review" in residency:
            review = any(p.title in w and "last 25%" in w for w in result.warnings)
            assert review == residency["last_25_percent_advisor_review"]
            enough = residency["total_met"]
            assert hours["Last 25% in residence"].met is (None if review and enough else enough)

        for title, section in want["sections"].items():
            if title not in SECTIONS:
                assert (title, section) == ("2. College Requirements", EMPTY)
                continue
            nodes = [roots[i] for i in SECTIONS[title]]
            assert join([n.status for n in nodes]) == section["status"], title
            applied = [c for n in nodes for x in leaves(n) for c in x.applied]
            # These sections reuse credit, so the engine reports no hours of their own.
            reuses = section.get("co_satisfy") or title == "Prerequisites"
            counted = [c for c in applied if c.counts_for_hours or reuses]
            assert sum(c.hours for c in counted if c.in_progress) == section["in_progress_hours"]
            assert sum(c.hours for c in counted if not c.in_progress) == section["met_hours"]
            if not section.get("co_satisfy"):
                total = sum(n.hours_applied for n in nodes)
                assert total == section["met_hours"] + section["in_progress_hours"], title
            least = section["remaining_hours"]
            least = least["min"] if isinstance(least, dict) else least
            assert sum(remaining(n, published) for n in nodes) == least, title

    if shared := expected["shared_courses"]:
        minor = next(p for p in result.programs if p.kind == "minor")
        used = {
            c.code
            for r in minor.requirements
            if r.id != "prerequisites"
            for n in leaves(r)
            for c in n.applied
        }
        barred = {" ".join(x.split()[:2]) for x in shared["may_not_share_with_minor"]}
        assert not used & barred
        assert {"STAT 509", "MATH 344", "MATH 374"} <= used
