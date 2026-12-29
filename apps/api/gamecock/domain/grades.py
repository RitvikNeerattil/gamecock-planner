"""UofSC grade semantics.

Source: Undergraduate Academic Regulations, "Grading Policies" and "Grade Point Averages",
https://academicbulletins.sc.edu/undergraduate/policies-regulations/undergraduate-academic-regulations/
"""

from __future__ import annotations

from typing import Literal

MinGrade = Literal["A", "B+", "B", "C+", "C", "D+", "D"]

GRADE_POINTS: dict[str, float] = {
    "A": 4.0,
    "B+": 3.5,
    "B": 3.0,
    "C+": 2.5,
    "C": 2.0,
    "D+": 1.5,
    "D": 1.0,
    "F": 0.0,
    "WF": 0.0,
    # The bulletin says FN is "displayed and calculated as F".
    "FN": 0.0,
}

# Spring 2020 scale: SC (also written S+) stands for C or better, S for D or D+.
_SPRING_2020_EQUIVALENT: dict[str, float] = {"SC": 2.0, "S+": 2.0}

PASSING_NO_POINTS = frozenset({"S", "SC", "S+"})
NO_CREDIT = frozenset({"F", "FN", "WF", "W", "U", "UN", "I", "AUD", "NR"})


def normalize_grade(raw: str) -> str:
    return raw.strip().upper().replace(" ", "")


def counts_in_gpa(grade: str) -> bool:
    """True for grades that enter the institutional GPA."""
    return normalize_grade(grade) in GRADE_POINTS


def grade_value(grade: str) -> float | None:
    """Comparable value of a grade, or None when the grade carries no level."""
    key = normalize_grade(grade)
    return GRADE_POINTS.get(key, _SPRING_2020_EQUIVALENT.get(key))


def earns_credit(grade: str) -> bool:
    """True when a USC grade earns credit hours."""
    key = normalize_grade(grade)
    return key in PASSING_NO_POINTS or GRADE_POINTS.get(key, 0.0) > 0


def meets_minimum(grade: str, minimum: MinGrade | None) -> bool | None:
    """Whether ``grade`` satisfies ``minimum``.

    Returns None when it cannot be decided from the grade alone: a plain S proves a
    pass but not a C. Callers must surface that as "needs advisor review".
    """
    if not earns_credit(grade):
        return False
    if minimum is None or minimum == "D":
        return True
    value = grade_value(grade)
    if value is None:
        return None
    return value >= GRADE_POINTS[minimum]
