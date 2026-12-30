"""Official lists that many program pages point to instead of repeating."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Mapping
from urllib.parse import urlsplit

from gamecock.domain.base import number_of, subject_of
from gamecock.domain.catalog import Course, SourceRef
from gamecock.domain.requirements import CourseFilter, SubjectRange

from pipeline.discover import UNDERGRAD, soup, text
from pipeline.facts import COURSE_PATTERN, course_codes
from pipeline.fetch import Fetcher, Response
from pipeline.phrases import Reference

_ARTS = UNDERGRAD + "arts-sciences/"
HISTORY = _ARTS + "history-requirement/"
LISTS = (
    _ARTS + "courses-acceptable-social-science/",
    _ARTS + "courses-acceptable-fine-arts-humanities/",
)


def approved_list(items: Iterable[str], courses: Mapping[str, Course]) -> CourseFilter:
    """Lines such as ``CRJU (excluding CRJU 202)`` and ``GLST (GLST 220, GLST 308 only)``."""
    listed: set[str] = set()
    without: set[str] = set()
    whole: set[str] = set()
    levels: set[tuple[str, int]] = set()
    for item in items:
        # "Pending content" means only some sections count, so nobody can promise it.
        item = re.sub(rf"(?:{COURSE_PATTERN}|\band\b|[,\s])+\(pending[^)]*\)", " ", item).strip()
        if not item:
            continue
        if item.count("(") > item.count(")"):
            item += ")"
        plain = re.sub(r"\([^)]*\)", " ", item)
        named = course_codes(plain)
        subjects = re.findall(r"\b[A-Z]{4}\b(?!\s*\d)", plain)
        left = re.sub(r"\b[A-Z]{4}\b(?:\s*\d{3}[A-Z]?)?|\band\b|[,\s]", "", plain)
        if left or not (named or subjects):
            raise ValueError(f"Unreadable line in an approved course list: {item!r}")
        listed.update(named)
        # Named courses in brackets are the only ones that count, unless they are excluded.
        only = [
            note
            for note in re.findall(r"\(([^)]*)\)", item)
            if course_codes(note) and not re.match(r"\s*excluding\b", note, re.I)
        ]
        if only:
            listed.update(code for note in only for code in course_codes(note))
            continue
        whole.update(subjects)
        for note in re.findall(r"\(([^)]*)\)", item):
            if not re.match(r"\s*excluding\b", note, re.I):
                raise ValueError(f"Unreadable note in an approved course list: {note!r}")
            without.update(course_codes(note))
            for level in re.findall(r"\b(\d)00-levels?", note):
                levels.update((s, int(level) * 100) for s in subjects)
            bare = re.sub(r"[A-Z]{4}\s*\d{3}|\d00-levels?", " ", note)
            without.update(f"{s} {n}" for s in subjects for n in re.findall(r"\b\d{3}\b", bare))
            small = 3 if "one or two-credit" in note else 2 if "one-hour" in note else 0
            without.update(
                c.code
                for c in courses.values()
                if subject_of(c.code) in subjects and c.hours.max < small
            )
    # A course listed by name counts even when its subject excludes others.
    return CourseFilter(
        courses=tuple(sorted(listed)),
        ranges=tuple(SubjectRange(subject=s) for s in sorted(whole)),
        exclude_courses=tuple(sorted(without - listed)),
        exclude_ranges=tuple(
            SubjectRange(subject=s, min_number=n, max_number=n + 99) for s, n in sorted(levels)
        ),
    )


def _history(page: Response) -> tuple[tuple[str, ...], tuple[str, ...]]:
    found: dict[bool, set[str]] = {True: set(), False: set()}
    for table in soup(page).select("#textcontainer table.sc_courselist"):
        heading = table.find_previous("h2")
        title = text(heading) if heading else ""
        if "History GHS Courses" not in title:
            raise ValueError(f"Unexpected history list {title!r} at {page.url}")
        found[not title.startswith("Non")].update(
            code for cell in table.select("td.codecol") for code in course_codes(text(cell))
        )
    if not all(found.values()):
        raise ValueError(f"Missing a history list at {page.url}")
    return tuple(sorted(found[True])), tuple(sorted(found[False]))


def load_reference(
    fetcher: Fetcher, course_pages: Iterable[str], courses: Mapping[str, Course]
) -> Reference:
    subjects: dict[str, str] = {}
    for url in course_pages:
        heading = soup(fetcher.fetch(url)).select_one("h1.page-title, main h1")
        if heading and (match := re.fullmatch(r"(.+?)\s*\(([A-Z]{4})\)", text(heading))):
            subjects[match[1].casefold()] = match[2]
    spoken = {
        subject_of(c.code)
        for c in courses.values()
        if any(x.outcome == "GFL" for x in c.core) and subject_of(c.code) != "ASLG"
    }
    languages: dict[int, list[str]] = defaultdict(list)
    for code in sorted(courses):
        number = number_of(code)
        if subject_of(code) in spoken and number in (110, 121, 122):
            languages[number].append(code)
    lists: dict[str, CourseFilter] = {}
    sources: dict[str, SourceRef] = {}
    for url in LISTS:
        page = fetcher.fetch(url)
        items = [text(li) for li in soup(page).select("#textcontainer li")]
        lists[urlsplit(url).path] = approved_list(items, courses)
        sources[urlsplit(url).path] = page.source()
    page = fetcher.fetch(HISTORY)
    sources[urlsplit(HISTORY).path] = page.source()
    return Reference(
        subjects=dict(sorted(subjects.items(), key=lambda x: (-len(x[0]), x[0]))),
        languages={n: tuple(codes) for n, codes in sorted(languages.items())},
        lists=lists,
        history=_history(page),
        hours={code: course.hours for code, course in courses.items()},
        labs={
            code: course.companion
            for code, course in courses.items()
            if course.companion and not code.endswith("L")
        },
        sources=sources,
    )
