"""Plans on the committed 2026-2027 catalog, finished with real courses and audited again."""

import json
from collections import Counter

import pytest
from audit.test_official_cases import CASES, catalog

from gamecock.audit import audit
from gamecock.domain.requirements import iter_nodes
from gamecock.domain.student import AuditRequest, CourseRecord, PlanPreferences, PlanRequest
from gamecock.planner import plan

CS = "computer-science-bscs"


def ask(audit_request, **prefs):
    prefs = PlanPreferences(**({"start_term": "Fall 2027"} | prefs))
    return PlanRequest(
        audit=AuditRequest.model_validate(audit_request), preferences=prefs
    )  # fmt: skip


def new_student(*program_ids):
    return {"year": "2026-2027", "program_ids": program_ids, "records": []}


def finish(request, result):
    """The student's record once every planned course, and a real pick per choice, is passed."""
    courses = {c.code: c for c in catalog().courses}
    nodes = {
        f"{p.id}/{n.id}": n
        for p in catalog().programs
        for r in p.requirements
        for n in iter_nodes(r)
    }
    blocked = {r.code for r in request.audit.records}
    blocked |= {i.course for t in result.terms for i in t.items if i.course}
    # Leave named courses alone, so a pick never takes a course another requirement needs.
    blocked |= {n.course for n in nodes.values() if n.type == "course"}

    def usable(c):
        names = {c.code, *c.cross_listed, *c.mutually_exclusive_with}
        return not names & blocked and int(c.code[5:8]) > 100

    def pick(node, hours):
        for c in courses.values():
            parts = [c]
            if node.filter.bundle_companions and c.companion in courses:
                parts.append(courses[c.companion])
            total = sum(x.hours.min for x in parts)
            outcomes = frozenset(k.outcome for x in parts for k in x.core)
            if (
                total == hours
                and all(usable(x) for x in parts)
                and node.filter.matches([x.code for x in parts], hours=total, outcomes=outcomes)
            ):
                blocked.update(x.code for x in parts)
                return parts
        raise AssertionError(f"no course fits {node.label}")

    records = []
    for t in result.terms:
        for i in t.items:
            parts = [courses[i.course]] if i.course else pick(nodes[i.requirement], i.hours)
            records += [
                CourseRecord(
                    id=f"p{len(records) + n}",
                    code=c.code,
                    hours=c.hours.min,
                    grade="A",
                    term=t.term,
                    status="completed",
                )
                for n, c in enumerate(parts)
            ]
    return request.audit.model_copy(
        update={
            "records": tuple(
                r.model_copy(update={"status": "completed", "grade": "A"})
                if r.status == "in_progress"
                else r
                for r in request.audit.records
            )
            + tuple(records)
        }
    )


def assert_finishes(request, result):
    assert result.outcome in ("complete", "conditional"), result.blockers
    done = audit(finish(request, result), catalog())
    for p in done.programs:
        unmet = [n.label for n in p.requirements if not n.optional and n.status != "complete"]
        assert unmet == []
        short = [h.label for h in p.hours if h.met is False]
        assert short == []


@pytest.mark.parametrize("path", CASES, ids=lambda p: p.stem)
def test_every_hand_worked_student_can_finish(path):
    request = ask(json.loads(path.read_text(encoding="utf-8"))["request"])
    assert_finishes(request, plan(request, catalog()))


def test_a_new_cs_student_gets_the_official_major_map():
    request = ask(new_student(CS))
    result = plan(request, catalog())
    assert len(result.terms) == 8
    assert sum(t.hours for t in result.terms) == 120
    program = next(p for p in catalog().programs if p.id == CS)
    placed = {i.course: n for n, t in enumerate(result.terms, 1) for i in t.items if i.course}
    for term in program.major_map:
        for entry in term.items:
            if len(entry.courses) == 1:
                assert placed[entry.courses[0]] == term.index, entry.label
    assert any("CSCE 145" in x and "major map" in x for x in result.open_items)


@pytest.mark.parametrize(
    "minors",
    [
        ("data-science-minor",),
        ("cybersecurity-operations-minor",),
        ("data-science-minor", "cybersecurity-operations-minor"),
    ],
)
def test_minors_fit_with_the_degree(minors):
    request = ask(new_student(CS, *minors), max_hours=18)
    result = plan(request, catalog())
    assert len(result.terms) <= 8
    assert_finishes(request, result)
    counted = Counter(i.course for t in result.terms for i in t.items if i.course)
    assert max(counted.values()) == 1


def test_the_same_request_gives_the_same_plan():
    request = ask(new_student(CS))
    assert plan(request, catalog()) == plan(request, catalog())


@pytest.mark.parametrize(
    "major",
    [
        "liberal-studies-ba",  # Major hours that wait for an advisor.
        "management-bsba",  # Concentrations, some of them with advisor rules.
        "music-industry-studies-bs",  # Required courses numbered 100.
        "nursing-generic-bsn",  # Carolina Core hours that wait for an advisor.
        "services-management-bais",
    ],
)
def test_majors_with_unusual_rules_get_a_plan(major):
    result = plan(ask(new_student(major)), catalog())
    assert (result.outcome, result.unmet) == ("conditional", ())
    assert result.terms
