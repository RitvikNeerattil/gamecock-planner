"""What the wording of a slot says about the courses for it. The wordings are from real maps."""

import pytest
from gamecock.domain.requirements import CourseFilter

from pipeline.phrases import Reference
from pipeline.slots import hint

REFERENCE = Reference(
    subjects={
        "english language and literature": "ENGL",
        "african american studies": "AFAM",
        "art history": "ARTH",
        "neuroscience": "NSCI",
        "management": "MGMT",
        "education": "EDUC",
        "biology": "BIOL",
        "finance": "FINA",
        "history": "HIST",
        "french": "FREN",
        "music": "MUSC",
    },
    lists={"/courses-acceptable-fine-arts-humanities/": CourseFilter(courses=("PHIL 102",))},
)


def said(found):
    if found is None:
        return None
    ranges = [f"{r.subject or 'any'} {r.min_number}" for r in found.ranges]
    return ", ".join(
        [*ranges, *found.courses, *(found.outcomes if len(found.outcomes) < 5 else ())]
    )


@pytest.mark.parametrize(
    ("label", "takes", "assumed"),
    [
        # Nothing is left to explain.
        ("Finance Elective", "FINA 101", "FINA 300"),
        ("Biology or History course", "BIOL 101, HIST 101", "BIOL 300, HIST 300"),
        ("MUSC Major Elective / Concentration Course", "MUSC 101", "MUSC 300"),
        ("Humanities or Fine Arts", "PHIL 102", "PHIL 102"),
        ("Second Foreign Language or Approved Elective", "any 101", "any 101"),
        ("Cognate or Minor Course", "any 101", "any 101"),
        ("Foreign Language", "GFL", "GFL"),
        ("French language", "FREN 101", "FREN 300"),
        # One more word is a condition that nobody here can check.
        ("Music Technology Elective", "MUSC 101", None),
        ("AFAM Arts and Culture course", "AFAM 101", None),
        ("Modern Art History Course", "ARTH 101", None),
        ("Natural Science Cognate", "any 101", None),
        ("Chinese Studies Program Elective", "any 101", None),
        ("Fine Arts Elective", "PHIL 102", None),
        # A name inside another name is no subject.
        ("Risk Management Elective", None, None),
        ("Music History and Literature Elective", "MUSC 101", None),
        ("Foreign Language Education Course", None, None),
        ("Education Course", None, None),
        # The other way to fill the slot is unknown.
        ("Business/Finance/Management Course", None, None),
        ("AFAM or Approved discipline-based course", None, None),
        # Beginner courses are not at this level.
        ("300-Level Foreign Language", None, None),
        ("Second Foreign Language", None, None),
        ("Literature course in first Foreign Language", None, None),
        # The courses of a major can be in other subjects.
        ("Neuroscience Major Elective", None, "NSCI 300"),
        ("Advising option", None, None),
    ],
)
def test_a_wording_with_an_open_question_assumes_nothing(label, takes, assumed):
    found, credit = hint(label, REFERENCE)
    assert (said(found), said(credit)) == (takes, assumed)


def test_a_core_area_beside_a_subject_narrows_it():
    found, credit = hint("History", REFERENCE, component="carolina_core", area="GHS")
    assert (said(found), found.match, credit) == ("HIST 101, GHS", "all", found)


def test_a_printed_level_is_the_lowest_number():
    found, credit = hint("MUSC Elective 400-level or above", REFERENCE, level=400)
    assert (said(found), said(credit)) == ("MUSC 400", "MUSC 400")
