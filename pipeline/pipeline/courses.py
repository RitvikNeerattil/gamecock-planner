"""Parse structured catalog facts from CourseLeaf course blocks."""

from __future__ import annotations

import re

from gamecock.domain.catalog import Course
from gamecock.domain.prerequisites import PrereqExpr, iter_prereq_courses
from pydantic import HttpUrl

from pipeline.discover import soup, text
from pipeline.facts import code, course_codes, printed_hours, restricted_seasons
from pipeline.fetch import Response
from pipeline.prerequisites import all_of, parse_prerequisite

_PREREQ = re.compile(r"prereq(?:uisite)?s?", re.I)
_COREQ = re.compile(r"coreq(?:uisite)?s?", re.I)
_EITHER = re.compile(r"prereq(?:uisite)?s?\s+or\s+coreq(?:uisite)?s?", re.I)


def parse_courses(response: Response) -> tuple[Course, ...]:
    courses: list[Course] = []
    page = soup(response)
    for block in page.select("div.courseblock[data-coursecode]"):
        identifier = code(str(block["data-coursecode"]))
        title_tag = block.select_one(".detail-title, .courseblocktitle")
        hours_tag = block.select_one(".detail-hours_html, .detail-hours, .courseblockhours")
        hours = printed_hours(text(hours_tag)) if hours_tag else None
        if title_tag is None or hours is None:
            raise ValueError(f"{response.url}: {identifier} has no title or credit range")
        prerequisites: list[PrereqExpr] = []
        corequisites: list[PrereqExpr] = []
        cross_listed: set[str] = set()
        incompatible: set[str] = set()
        repeatable = False
        maximum: float | None = None
        offerings: list[str] = []
        for field in block.select(".section__content, .courseblockextra"):
            label = field.find(["strong", "b"], recursive=False)
            if label is None:
                offerings.extend(re.split(r"[.!?]\s+", text(field)))
                continue
            key = text(label).rstrip(":. ")
            value = text(field)[len(text(label)) :].lstrip(": ")
            if _PREREQ.fullmatch(key) or _EITHER.fullmatch(key):
                expr = parse_prerequisite(value, concurrent=bool(_EITHER.fullmatch(key)))
                if expr is not None:
                    prerequisites.append(expr)
            elif _COREQ.fullmatch(key):
                expr = parse_prerequisite(value, concurrent=True)
                if expr is not None:
                    corequisites.append(expr)
            elif re.match(r"cross[- ]listed", key, re.I):
                cross_listed.update(course_codes(value))
            elif re.search(r"mutually exclusive|duplicate credit|credit will not", key, re.I):
                incompatible.update(course_codes(value))
            elif re.search(r"repeat", key, re.I):
                repeatable |= bool(re.search(r"(?:yes|may be repeated|repeatable)", value, re.I))
                if cap := printed_hours(value):
                    maximum = cap.max
            elif re.search(r"term|semester|offering", key, re.I):
                offerings.append(value)
        # Term facts embedded in a description must explicitly state a restriction.
        seasons = restricted_seasons(" ".join(offerings))
        for item in offerings:
            if re.search(r"may be repeated for (?:degree )?credit", item, re.I):
                repeatable = True
                if cap := printed_hours(item):
                    maximum = cap.max
            if re.search(
                r"(?:credit (?:will|may|can) not be (?:given|earned)|no credit).{0,55}\bboth\b",
                item,
                re.I,
            ):
                incompatible.update(course_codes(item))
        companions = {
            item.course
            for expr in (*prerequisites, *corequisites)
            for item in iter_prereq_courses(expr)
            if item.concurrent
            and (item.course == identifier + "L" or identifier == item.course + "L")
        }
        courses.append(
            Course(
                code=identifier,
                title=text(title_tag).lstrip(" -\u2013\u2014"),
                hours=hours,
                prerequisites=all_of(tuple(prerequisites)) if prerequisites else None,
                corequisites=all_of(tuple(corequisites)) if corequisites else None,
                cross_listed=tuple(sorted(cross_listed - {identifier})),
                mutually_exclusive_with=tuple(sorted(incompatible - {identifier} - cross_listed)),
                companion=next(iter(companions)) if len(companions) == 1 else None,
                repeatable=repeatable,
                max_degree_hours=maximum,
                seasons=seasons,
                url=HttpUrl(response.url),
            )
        )
    if not courses and (
        page.select_one("h1.page-title") is None or page.select_one("#textcontainer") is None
    ):
        raise ValueError(f"No CourseLeaf course blocks at {response.url}")
    return tuple(sorted(courses, key=lambda course: course.code))
