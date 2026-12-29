"""UofSC grade semantics.

Source: Undergraduate Academic Regulations, "Grading Policies" and "Grade Point Averages",
https://academicbulletins.sc.edu/undergraduate/policies-regulations/undergraduate-academic-regulations/
"""

from __future__ import annotations

from typing import Literal

MinGrade = Literal["A", "B+", "B", "C+", "C", "D+", "D"]
CreditOrigin = Literal["usc", "transfer", "exam"]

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

PASSING_NO_POINTS = frozenset({"S", "SC", "S+"})
NO_CREDIT = frozenset({"F", "FN", "WF", "W", "U", "UN", "I", "AUD", "NR"})

# Transfer and exam sections. The regulations say transfer work below 2.0 "is not
# applicable towards any University of South Carolina academic program or degree".
AWARDED_WITHOUT_LEVEL = frozenset({"T", "TR", "CR"})
_TRANSFER_MINIMUM = 2.0

# Spring 2020 scale: SC (also written S+) replaced C or better, S replaced D or D+.
_SPRING_2020 = "Spring 2020"


def normalize_grade(raw: str) -> str:
    return raw.strip().upper().replace(" ", "")


def _transfer_letter(grade: str) -> str | None:
    """``TB+`` gives ``B+``; plain letters pass through; anything else gives None."""
    letter = grade[1:] if grade.startswith("T") else grade
    return letter if letter in GRADE_POINTS else None


def is_recognised(grade: str, origin: CreditOrigin = "usc") -> bool:
    """False for a token we cannot interpret. Such a record must stay ``unresolved``."""
    key = normalize_grade(grade)
    if key in GRADE_POINTS or key in NO_CREDIT or key in PASSING_NO_POINTS:
        return True
    if origin == "usc":
        return False
    return key in AWARDED_WITHOUT_LEVEL or _transfer_letter(key) is not None


def counts_in_gpa(grade: str, origin: CreditOrigin = "usc") -> bool:
    """True for grades that enter the institutional GPA. Transfer work never does."""
    return origin == "usc" and normalize_grade(grade) in GRADE_POINTS


def _level(grade: str, origin: CreditOrigin, term: str | None) -> tuple[float, float] | None:
    """Lowest and highest grade value this grade can stand for, or None if it earns nothing."""
    key = normalize_grade(grade)
    letter = _transfer_letter(key) if origin != "usc" else key
    if letter in GRADE_POINTS:
        value = GRADE_POINTS[letter]
        floor = _TRANSFER_MINIMUM if origin != "usc" else 1.0
        return (value, value) if value >= floor else None
    if origin == "usc":
        if key in {"SC", "S+"}:
            return (2.0, 4.0)
        if key == "S":
            return (1.0, 1.5) if term == _SPRING_2020 else (1.0, 4.0)
        return None
    if key in AWARDED_WITHOUT_LEVEL or key in PASSING_NO_POINTS:
        # T, TR, CR and another school's S prove credit was awarded, not which grade was earned.
        return (1.0, 4.0)
    return None


def earns_credit(grade: str, origin: CreditOrigin = "usc", term: str | None = None) -> bool:
    """True when the grade earns hours that can apply to a degree."""
    return _level(grade, origin, term) is not None


def meets_minimum(
    grade: str,
    minimum: MinGrade | None,
    origin: CreditOrigin = "usc",
    term: str | None = None,
) -> bool | None:
    """Whether ``grade`` satisfies ``minimum``.

    None means the grade alone cannot decide it: a plain S or CR proves a pass but not a
    C. Callers must surface that as "needs advisor review".
    """
    level = _level(grade, origin, term)
    if level is None:
        return False
    needed = GRADE_POINTS[minimum or "D"]
    lowest, highest = level
    if lowest >= needed:
        return True
    return None if highest >= needed else False
