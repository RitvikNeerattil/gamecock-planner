"""Carolina Core catalogs and the Founding Documents requirement."""

from __future__ import annotations

import re
from collections import defaultdict

from bs4 import Tag
from gamecock.domain.base import CourseCode, Model
from gamecock.domain.catalog import (
    CarolinaCore,
    CoreCredit,
    CoreRequirement,
    IntegrativeCourses,
    SourceRef,
)
from gamecock.domain.requirements import CoreOutcome
from pydantic import Field

from pipeline.discover import soup, text, title_id
from pipeline.facts import OUTCOMES, course_codes, outcomes_in, printed_hours
from pipeline.fetch import Response

CORE_RULES = (
    "https://sc.edu/about/offices_and_divisions/provost/our-offices/"
    "undergradstudies/carolinacore/requirements-and-courses/index.php"
)
_TERM = re.compile(r"\b(?:Spring|Summer|Fall) 20\d{2}\b", re.I)


class IntegrativeEntry(Model):
    college: str
    major: str
    courses: tuple[CourseCode, ...]


class FoundationalEntry(Model):
    course: CourseCode
    credit: tuple[CoreCredit, ...] = Field(min_length=1)


class InferredCompanion(Model):
    lecture: CourseCode
    lab: CourseCode
    reason: str = Field(min_length=1, max_length=300)
    source_ids: tuple[str, ...] = Field(min_length=1)


class CoreDetails(Model):
    source: SourceRef
    foundational: tuple[FoundationalEntry, ...] = Field(min_length=1)
    integrative: tuple[IntegrativeEntry, ...] = Field(min_length=1)
    inferred_companions: tuple[InferredCompanion, ...] = ()


def _code_cells(table: Tag) -> tuple[str, ...]:
    cells = (text(cell) for cell in table.select("td.codecol"))
    return tuple(sorted({code for value in cells for code in course_codes(value)}))


def _integrative(container: Tag) -> tuple[IntegrativeEntry, ...]:
    major: str | None = None
    college: str | None = None
    entries: list[IntegrativeEntry] = []
    for item in container.select("h3, h4, table.sc_courselist, p"):
        if item.name == "h3":
            college, major = text(item), None
        elif item.name == "h4":
            major = text(item)
        elif college and major and (item.name == "table" or text(item).casefold() == "none"):
            entries.append(
                IntegrativeEntry(college=college, major=major, courses=_code_cells(item))
            )
            major = None
    return tuple(sorted(entries, key=lambda record: (record.college, record.major)))


def _foundational(tables: list[Tag]) -> dict[str, tuple[CoreCredit, ...]]:
    by_course: dict[str, set[tuple[CoreOutcome, str, bool]]] = defaultdict(set)
    for table in tables:
        for row in table.select("tr"):
            cells = row.find_all("td", recursive=False)
            if len(cells) < 6:
                continue
            codes = course_codes(text(cells[0]))
            outcomes = outcomes_in(text(cells[2]))
            term = _TERM.search(text(cells[5]))
            if not (codes and outcomes and term):
                raise ValueError(f"Unreadable Carolina Core entry for {text(cells[0])}")
            eligible = "overlay eligible" in text(cells[4]).casefold()
            for code in codes:
                by_course[code].update((outcome, term[0].title(), eligible) for outcome in outcomes)
    return {
        code: tuple(
            CoreCredit(
                outcome=outcome,
                effective_from=term,
                overlay_with=tuple(
                    sorted(
                        {
                            other
                            for other, _, overlay in records
                            if eligible and overlay and other != outcome
                        }
                    )
                ),
            )
            for outcome, term, eligible in sorted(records)
        )
        for code, records in sorted(by_course.items())
    }


def _requirements(response: Response) -> tuple[CoreRequirement, ...]:
    content = soup(response)
    found: dict[CoreOutcome, CoreRequirement] = {}
    for tag in content.select("h2, h3, h4, h5, summary, td, button"):
        label = text(tag)
        match = re.search(r"\b([A-Z]{3})\b", label)
        if match is None:
            continue
        outcome = next((option for option in OUTCOMES if option == match[0]), None)
        if outcome is None or len(label) > 220:
            continue
        hours = printed_hours(label)
        if hours is None and tag.name == "h4":
            sibling = tag.find_next(["h4", "h5"])
            hours = printed_hours(text(sibling)) if sibling and sibling.name == "h5" else None
        if hours is None and tag.name == "td":
            sibling = tag.find_next_sibling("td")
            hours = printed_hours(text(sibling)) if sibling else None
        if hours is not None:
            name = re.split(r"\s*[(:-\u2013]\s*(?=\d)", label)[0].rstrip(" (")
            found[outcome] = CoreRequirement(
                outcome=outcome,
                label=name,
                hours=hours.min,
                overlay_allowed=outcome in {"CMS", "INF", "VSR"},
            )
    if found.keys() != set(OUTCOMES):
        raise ValueError(
            f"Carolina Core policy is missing outcomes: {set(OUTCOMES) - found.keys()}"
        )
    return tuple(found[key] for key in sorted(found))


def parse_core(
    bulletin: Response,
    founding: Response,
    policy: Response,
    year: str,
    program_ids: dict[str, str] | None = None,
) -> tuple[CarolinaCore, dict[str, tuple[CoreCredit, ...]], CoreDetails]:
    page = soup(bulletin)
    foundational = _foundational(page.select("table.sc_sccarolinatable"))
    integrative_tab = page.select_one("#integrativecoursestextcontainer")
    if not foundational or integrative_tab is None:
        raise ValueError(f"Missing a Carolina Core course list at {bulletin.url}")
    found = soup(founding).select_one("#textcontainer table.sc_courselist")
    if found is None:
        raise ValueError(f"Missing the Founding Documents course list at {founding.url}")
    source = bulletin.source()
    entries = _integrative(integrative_tab)
    rules = text(soup(policy).select_one("#main-content") or soup(policy))
    minimum = re.search(r"minimum of\s+(\d+)\s+credit hours", rules, re.I)
    overlays = re.search(r"(?:up to|max(?:imum)? of)\s+(two|\d+)\s+overlays?\b", rules, re.I)
    if minimum is None or overlays is None:
        raise ValueError("Missing overall Carolina Core minimum or overlay limit")
    core = CarolinaCore(
        year=year,
        minimum_hours=int(minimum[1]),
        max_overlays=2 if overlays[1].lower() == "two" else int(overlays[1]),
        outcomes=_requirements(policy),
        founding_documents=_code_cells(found),
        integrative=tuple(
            IntegrativeCourses(
                program_id=(program_ids or {}).get(title_id(entry.major), title_id(entry.major)),
                courses=entry.courses,
            )
            for entry in entries
            if entry.courses
        ),
        sources=(source, founding.source(), policy.source(kind="regulation")),
    )
    return (
        core,
        foundational,
        CoreDetails(
            source=source,
            integrative=entries,
            foundational=tuple(
                FoundationalEntry(course=code, credit=credit)
                for code, credit in foundational.items()
            ),
        ),
    )
