"""Rules of real programs that an earlier reading of the bulletin got wrong.

Each test names the published rule. The students are invented.
"""

import pytest

from gamecock.audit import audit
from gamecock.domain.student import AuditRequest

from .test_official_cases import catalog


def record(code, hours=3, term="Fall 2026", grade="B"):
    return {
        "id": code,
        "code": code,
        "title": code,
        "hours": hours,
        "grade": grade,
        "term": term,
        "status": "completed",
    }


def status(program, records):
    """The status of every rule of the program, by its id."""
    return {key: node.status for key, node in rules(program, records).items()}


def rules(program, records):
    request = AuditRequest(year="2026-2027", program_ids=[program], records=records)
    found = {}

    def visit(node):
        found[node.id] = node
        for child in node.children:
            visit(child)

    for root in audit(request, catalog()).programs[0].requirements:
        visit(root)
    return found


def test_two_science_courses_are_not_four_small_ones():
    # Journalism: "Select two of the following, including one laboratory course", 7 hours.
    area = "sci-scientific-literacy"
    astronomy = record("ASTR 101", 4)
    labs = [record(code, 1) for code in ("BIOL 101L", "CHEM 111L", "PHYS 211L")]
    assert status("broadcast-journalism-bajmc", [astronomy, *labs])[area] != "complete"
    pair = [astronomy, record("CHEM 111"), record("CHEM 111L", 1)]
    assert status("broadcast-journalism-bajmc", pair)[area] == "complete"
    lectures = [record("ASTR 101"), record("CHEM 111")]
    assert status("broadcast-journalism-bajmc", lectures)[area] != "complete"


@pytest.mark.parametrize(("term", "met"), [("Fall 2013", False), ("Fall 2026", True)])
def test_a_named_core_course_has_to_carry_core_credit(term, met):
    # Anthropology: "Choose 1 of the following to fulfill a Carolina Core Requirement".
    records = [record("ANTH 101", term=term), record("PSYC 101"), record("AFAM 200")]
    found = status("anthropology-ba", records)
    assert (found["named-core-course"] == "complete") is met


def test_a_named_core_course_has_to_be_applied_to_the_core():
    # Geography: "Choose 1 of the following to fulfill a Carolina Core Requirement". Core
    # courses cannot also be major electives.
    taken = [record(c, 4) for c in ("ASTR 101", "GEOL 101")]
    taken += [record(c) for c in ("GEOG 201", "GEOG 221", "GEOG 223")]
    found = rules("geography-ba", taken)
    named, electives = (
        {x.code for x in found[key].applied} for key in ("named-core-course", "subject-electives")
    )
    assert electives
    assert not named & electives


def test_a_second_art_history_course_is_for_an_advisor():
    # Art History: "If only 1 of the following courses was taken to fulfill a Carolina Core
    # requirement, then a second course below must be taken as a Fine Arts or Humanities".
    records = [record(c) for c in ("ARTH 105", "ARTS 260", "ARTS 498", "ARTS 499")]
    assert status("art-history-ba", records)["fine-arts-humanities"] == "needs_review"


@pytest.mark.parametrize(
    ("code", "expected"),
    [("CRJU 551", "needs_review"), ("CRJU 426", "complete"), ("CRJU 341", "not_started")],
)
def test_an_integrative_course_on_one_of_two_lists(code, expected):
    # The Criminology page lists CRJU 551. The Carolina Core page does not.
    found = status("criminology-criminal-justice-ba", [record(code)])
    assert found["integrative-choice"] == expected
