"""Small, shared parsers for printed catalog facts."""

from __future__ import annotations

import re
from typing import get_args

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import Season
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import CoreOutcome
from pydantic import TypeAdapter

COURSE_PATTERN = r"[A-Z]{4}\s*[A-Z]?\d{3}[A-Z]{0,2}"
COURSE = re.compile(rf"\b{COURSE_PATTERN}\b")
NUMBER_PATTERN = r"\d+(?:\.\d+)?"
HOUR_PATTERN = rf"({NUMBER_PATTERN})(?:\s*(?:[-\u2013\u2014]|to|or)\s*({NUMBER_PATTERN}))?"
HOURS = re.compile(HOUR_PATTERN, re.I)
OUTCOMES: tuple[CoreOutcome, ...] = get_args(CoreOutcome)
GRADE = TypeAdapter(MinGrade)


def normalize(value: str) -> str:
    return " ".join(value.replace("\u200b", "").replace("\ufeff", "").split())


def code(raw: str) -> str:
    compact = re.sub(r"\s+", "", raw).upper()
    return f"{compact[:4]} {compact[4:]}"


def course_codes(raw: str) -> tuple[str, ...]:
    # CourseLeaf also prints shared-number cross listings as SUBJ/SUBJ 123.
    expanded = re.sub(
        r"\b([A-Z]{4})\s*/\s*([A-Z]{4})\s*([A-Z]?\d{3}[A-Z]{0,2})\b", r"\1 \3 / \2 \3", raw
    )
    return tuple(dict.fromkeys(code(match[0]) for match in COURSE.finditer(expanded)))


def mentioned_courses(raw: str) -> tuple[str, ...]:
    """Every course a text names, with short forms such as ``MATH 111, 115 or 122``."""
    short = re.compile(
        rf"({COURSE_PATTERN})((?:\s*(?:,|/|&|\band\b|\bor\b)+\s*\d{{3}}[A-Z]{{0,2}}\b)+)"
    )
    more = (
        f"{match[1][:4]} {number}"
        for match in short.finditer(raw)
        for number in re.findall(r"\d{3}[A-Z]{0,2}", match[2])
    )
    return tuple(dict.fromkeys((*course_codes(raw), *map(code, more))))


def hour_range(raw: str) -> HourRange | None:
    match = HOURS.fullmatch(normalize(raw))
    if match is None:
        return None
    minimum = float(match[1])
    maximum = float(match[2]) if match[2] is not None else minimum
    if minimum > maximum or maximum > 200:
        return None  # A misprint or a course number, not credit hours.
    return HourRange(min=minimum, max=maximum)


def printed_hours(raw: str) -> HourRange | None:
    match = re.search(rf"\b{HOUR_PATTERN}\s*(?:credit\s*)?(?:hours?|credits?)\b", raw, re.I)
    return hour_range("-".join(part for part in match.groups() if part)) if match else None


def outcomes_in(raw: str) -> tuple[CoreOutcome, ...]:
    return tuple(outcome for outcome in OUTCOMES if re.search(rf"\b{outcome}\b", raw))


def restricted_seasons(raw: str) -> tuple[Season, ...]:
    season = r"(?:fall|spring|summer)"
    group = rf"{season}(?:\s*(?:,\s*(?:and\s+)?|(?:and|or)\s+|[/&])\s*{season})*"
    restriction = re.compile(
        rf"\b(?:only\s+(?:in\s+)?({group})|({group})(?:\s+semesters?)?\s+onl?y)\b", re.I
    )
    seasons: tuple[Season, ...] = ("fall", "spring", "summer")
    specified = " ".join((m[1] or m[2]).lower() for m in restriction.finditer(raw))
    return tuple(option for option in seasons if re.search(rf"\b{option}\b", specified))
