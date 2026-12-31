"""Recognise the few sentence shapes the bulletin uses for rules.

Everything here is all or nothing. A phrase is understood only when every word in it is
accounted for, so an unusual condition stays an advisor item and is never half read.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import SourceRef
from gamecock.domain.requirements import Component, CourseFilter, SubjectRange

from pipeline.facts import COURSE_PATTERN, HOUR_PATTERN, course_codes, printed_hours

WORDS = dict(
    zip(
        ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
        range(11),
        strict=True,
    )
) | {"twelve": 12, "fifteen": 15, "eighteen": 18}
_ONE_NUMBER = rf"(?:\d+|{'|'.join(WORDS)})"
_NUMBER = rf"{_ONE_NUMBER}(?:\s*(?:[-\u2013]|\bto\b)\s*{_ONE_NUMBER})?"
_MEASURE = r"(?:elective\s+)?courses?|(?:credit[- ]|semester )?hours?|credits?"
SELECT = re.compile(
    rf"^(?:students\s+(?:must|may)\s+)?(?:select|choose|take|complete)?\s*(?:any\s+)?({_NUMBER})"
    rf"\s*(?:\(\d+\))?\s*(?:additional\s+|other\s+|more\s+)?({_MEASURE})?"
    r"(?:\s*\(\d+(?:\s*[-\u2013]\s*\d+)?\s*(?:credit\s*)?(?:hours?|credits?)\))?"
    r"(?:\s*(?:from|of)(?:\s+any combination of)?"
    r"(?:\s+(?:among\s+)?(?:the\s+)?(?:following|list below|courses below))?"
    r"(?:\s+(?:courses?|electives?|options?|list|sequences?|groups?))?)?\s*[:.]?$",
    re.I,
)
_LIST = re.compile(r"\bfollowing\b|\bbelow\b", re.I)
_EXCEPT = re.compile(
    rf"[,;(\s]*\b(?:excluding|except(?:\s+for)?|other than|not including|excludes)\s+"
    rf"((?:{COURSE_PATTERN}|[,/&\s]|and|or)+)\)?[\s.]*$",
    re.I,
)
_SPAN = re.compile(r"\b(\d{3})\s*(?:[-\u2013]|to|through)\s*(\d{3})(?:[- ]?levels?)?\b", re.I)
_UPWARD = re.compile(
    r"\b(\d{3})(?:\s?[- ]?levels?)?(?:\s*(?:or|and)\s*(?:higher|above|greater)(?:[- ]levels?)?"
    r"|\s*\+(?:[- ]?levels?)?)",
    re.I,
)
_LEVELS = re.compile(r"\b(\d)00[- ]levels?(?:\s*(?:,|and|or|&)\s*(\d)00[- ]levels?)?\b", re.I)
_FILLER = re.compile(
    r"\b(?:any|additional|other|courses?(?:\(s\))?|class|classes|from|at|the|levels?|numbered|of|in|with|electives?|"
    r"undergraduate|upper|division|a|an|designators?|prefix|subject|offered|designated|or|and|"
    r"be|must|selected|taken|chosen|select|choose|take|complete|major|minor)\b|[.,;:()/&]",
    re.I,
)

_FINE = re.compile(
    r"recommend|encourage|\bwebsite\b|more information|\bcontact\b|designed (?:for|to)|"
    r"\bflexible\b|consultation|should (?:reflect|consult|be aware|note)|\btypically\b|"
    r"additional prerequisites|prerequisites? (?:associated|must|may)|have prerequisites|"
    r"\bpending\b|corequisites?\.?$|^block courses|apply to only one|cross-?listed in other|"
    r"will be posted|will be kept|competenc|is intended to",
    re.I,
)
# Reminders and contact details that use words such as "must" without adding a rule.
_ADVICE = re.compile(
    r"@|\bpre-?requisites?\b(?!.*\b(?:grade|gpa)\b)|both core and elective requirements|"
    r"^[^\d]*\b(?:requires|following|consists of)[^\d]*:$|"
    r"\bas soon as possible\b|should contact|no (?:college-|other )?required courses|"
    r"must complete designated required courses\b[^\d]*$|"
    r"must declare a primary instrument|expected to be present|most appropriate for study abroad",
    re.I,
)
_LIMIT = re.compile(
    r"^no\b|\bnot\b|\bcannot\b|\bmust\b|no more than|\bat least\b|\bmaximum\b|\bminimum\b|\bonly\b|"
    r"\brequired?s?\b|\bup to\b|\bexclud|\bunless\b|\blimit|program-accepted",
    re.I,
)
_ALLOW = re.compile(
    r"\bmay (?:also )?(?:petition|choose|complete|be |count|use|substitute|apply|take|"
    r"replace|elect|satisfy)|"
    r"\bcan (?:also )?(?:be |count|replace|use)|with (?:the )?(?:permission|approval)|"
    r"will be considered|\bas approved\b",
    re.I,
)
_AMOUNT = re.compile(rf"{_NUMBER}\s+(?:{_MEASURE})\b(?!.*\brequired for\b)", re.I)
SHARING = re.compile(
    r"(?=.*(?:may not|cannot|can not|no course))"
    r"(?=.*(?:count|appl|used|satisfy|fulfil))(?=.*(?:minor|program component))",
    re.I,
)


@dataclass(frozen=True)
class Reference:
    """Facts from other official pages that a program page relies on."""

    subjects: Mapping[str, str] = field(default_factory=dict)
    """Subject names, such as ``statistics``, to codes."""
    languages: Mapping[int, tuple[str, ...]] = field(default_factory=dict)
    """Language courses by number, for example all courses numbered 122."""
    lists: Mapping[str, CourseFilter] = field(default_factory=dict)
    """A college's approved course lists, by page path."""
    history: tuple[tuple[str, ...], tuple[str, ...]] = ((), ())
    """The history lists of Arts and Sciences: U.S., and all others."""
    hours: Mapping[str, HourRange] = field(default_factory=dict)
    """Catalog hours by course, for rows that print none."""
    labs: Mapping[str, str] = field(default_factory=dict)
    """The lab that belongs to a lecture."""
    sources: Mapping[str, SourceRef] = field(default_factory=dict)
    """The page each list came from, by path."""


@dataclass(frozen=True)
class Quantity:
    amount: int
    most: int
    courses: bool


def quantity(value: str, measure: str | None) -> Quantity | None:
    """``measure`` is what the page prints. Without one, a choice counts courses."""
    parts = [
        WORDS[k] if (k := p.casefold()) in WORDS else int(p)
        for p in re.split(r"\s*(?:[-\u2013]|\bto\b)\s*", value, flags=re.I)
    ]
    courses = measure is None or "course" in measure.casefold()
    if not parts[0] and (courses or not parts[-1]):
        return None
    return Quantity(parts[0], parts[-1], courses)


_LOOSE = re.compile(
    rf"(?:^|\b(?:select|choose|take|complete)\s+)(?:an?\s+additional\s+)?"
    rf"({'|'.join(WORDS)}|\d{{1,2}}(?!\d))\b(?:\s*\(\d+\))?(?:\s+[\w/&'\u2019.-]+){{0,8}}?"
    rf"\s+(courses?|hours?|credits?|options?|of)\b",
    re.I,
)
_ONE = re.compile(r"\b(?:select|choose|take|complete)\s+(?:an?|any)\b.*\b(?:course|option)\b", re.I)
_QUALIFIED = re.compile(
    r"\b(?:at least|no more|up to|not|each|both|unless|maximum|minimum|different|separate|"
    r"and/or|only|same|either|if|approved|approval|remaining|in addition)\b",
    re.I,
)


_CLAUSE = re.compile(
    r"(?:,?\s+with\s+(?:at least|no more than|a maximum)\b|,?\s+from at least \w+ different\b|"
    r",\s*(?:one|two|three) of which\b).*$",
    re.I,
)


def without_asides(label: str) -> tuple[str, tuple[str, ...]]:
    """A choice without its remarks in brackets, and the remarks.

    ``Select 12 hours from the following (no more than 3 from BMEN 499)`` is still a choice
    of 12 hours. The remark is a condition of its own.
    """
    remarks = [
        note
        for note in re.findall(r"\(([^)]*)\)", label)
        if re.search(r"[a-z]{3}", note)
        and not re.fullmatch(
            rf"\s*(?:at least\s+|select\s+|choose\s+)?{_NUMBER}\s*(?:credit\s*)?(?:hours?|credits?)"
            r"(?:\s+minimum)?\s*",
            note,
            re.I,
        )
    ]
    clean = " ".join(re.sub(r"\s*\([^)]*\)", "", label).split())
    if clause := _CLAUSE.search(clean):
        remarks.append(clause[0].strip(" ,:."))
        clean = clean[: clause.start()] + (":" if clean.endswith(":") else "")
    return clean, tuple(remarks)


_BARRED = re.compile(
    rf"((?:{COURSE_PATTERN}|[,\s]|\band\b|\bor\b)+)\s*(?:may|can|will) ?not (?:be )?"
    r"(?:applied|apply|counted?|used)(?: for credit)? (?:to|toward|in) the minor\b"
    r"(?: in [\w ]+)?\.?",
    re.I,
)


def barred_courses(sentence: str) -> tuple[str, ...]:
    """``SPAN 615 may not be applied to the minor.``"""
    match = _BARRED.fullmatch(sentence.strip())
    return course_codes(match[1]) if match else ()


_ONWARD = re.compile(r"\((?:or|and) (?:equivalent or )?higher(?: except ([^)]+))?\)", re.I)


def onward(detail: str) -> tuple[str, ...] | None:
    """``Thermodynamics (or higher except ENCP 360)`` admits later courses of the subject.
    Returns the exceptions, or nothing when the row is about one course."""
    match = _ONWARD.search(detail)
    return course_codes(match[1] or "") if match else None


_TIMES = re.compile(rf"\b{_NUMBER}\s+(?:semesters?|times)\b", re.I)
_REMARK = re.compile(r"\b(?:cannot|may not|must|only|not required|if needed)\b", re.I)


def row_rule(detail: str) -> Prose:
    """What the words beside a course ask for, such as ``(two semesters are required)``."""
    if _TIMES.search(detail):
        return "rule"
    for remark in re.findall(r"\(([^)]*)\)?", detail):
        if _REMARK.search(remark):
            return "permission" if "not required" in remark else "rule"
    return "nothing"


# "Laboratory courses (select 2 hours):"
_BRACKETED = re.compile(rf"\((?:select|choose) ({_NUMBER})(?:\s+({_MEASURE}))?\)\s*:?$", re.I)


def selection(label: str, hours: HourRange | None = None) -> Quantity | None:
    """``Select two of the following``, which applies to the options below it."""
    if match := _BRACKETED.search(label):
        return quantity(match[1], match[2])
    clean = without_asides(label.strip())[0]
    if not re.search(r"no more", clean, re.I):
        clean = re.sub(r"^((?:select|choose)\s+)?at least\s+", r"\1", clean, flags=re.I)
    match = SELECT.fullmatch(clean)
    if match and (_LIST.search(clean) or re.match(r"select|choose", clean, re.I)):
        return quantity(match[1], match[2])
    if (
        _QUALIFIED.search(clean)
        or len(clean) > 160
        or re.search(r"\d\s*[-\u2013]\s*\d+ courses", clean)
    ):
        return None
    if match := _LOOSE.search(clean):
        hourly = re.match(r"hour|credit", match[2], re.I)
        amount = quantity(match[1], "hours")
        if hourly and hours and amount and not hours.min <= amount.amount <= hours.max:
            # "Two 3 credit lectures with labs": the printed hours are the amount.
            return Quantity(int(hours.min), int(hours.max), courses=False)
        return quantity(match[1], "hours" if hourly else "course")
    if _ONE.search(clean):
        return Quantity(1, 1, courses=True)
    printed = hours or printed_hours(clean)
    if _LIST.search(clean) and printed and printed.min > 0:
        return Quantity(int(printed.min), int(printed.max), courses=False)
    return None


def must_include(raw: str) -> tuple[int, tuple[str, ...]] | None:
    """``must include at least one of the following courses: A, B or C``."""
    match = re.search(
        rf"(one) of the following courses must be taken\b[^:]*"
        rf"\bCarolina Core Integrative course requirement\s*:\s*"
        rf"((?:{COURSE_PATTERN}|[,\s]|\bor\b|\band\b)+)\.?\s*$",
        raw,
        re.I,
    ) or re.search(
        rf"must include at least ({'|'.join(WORDS)})(?:\s+of the following)?"
        rf"(?:\s+Carolina Core Integrative)?(?:\s+courses?)?\s*:\s*"
        rf"((?:{COURSE_PATTERN}|[,\s]|\bor\b|\band\b)+)\.?\s*$",
        raw,
        re.I,
    )
    return (WORDS[match[1].casefold()], course_codes(match[2])) if match else None


def shared_components(sentence: str, kind: str) -> set[Component] | None:
    """The blocks a minor may not share courses with, or nothing when there is more to it."""
    lower = sentence.casefold()
    if course_codes(sentence) or re.search(
        r"\b(?:except|either|if|unless|when|who|language|social science|elective|more than|"
        r"used for credit|advisor|hrsm|each)\b",
        lower,
    ):
        return None
    found: set[Component] = set()
    if re.search(r"carolina core|general education", lower):
        found.add("carolina_core")
    if re.search(r"\bmajor\b", lower):
        found.add("major")
    if kind == "minor" and re.search(r"\b(?:additional|other|another) minor\b", lower):
        found.add("minor")
    return found if found and re.search(r"\bminor\b", lower) else None


def course_range(raw: str, subjects: Mapping[str, str]) -> CourseFilter | None:
    """``BIOL 300 or higher``, ``300-500 level ENGL courses``, ``any PHIL course``."""
    label = raw
    excluded: tuple[str, ...] = ()
    if match := _EXCEPT.search(label):
        excluded = course_codes(match[1])
        label = label[: match.start()]
    for name, code in subjects.items():
        name = re.escape(name)
        label = re.sub(
            rf"(?:(?<=\bin )|(?<=\bor )|(?<=\band )){name}\b|"
            rf"\b{name}\b(?=.*\b(?:courses?|electives?)\b|\s+\d{{3}}\b)",
            code,
            label,
            flags=re.I,
        )
    label = re.sub(r"\(\s*([A-Z]{4})\s*\)", r"\1", label)
    label = re.sub(r"\b(course|elective)\(s\)", r"\1s", label, flags=re.I)
    low, high = 101, 999
    # "MUSC 130A - MUSC 130Z" is every section letter of one number.
    label = re.sub(r"\b([A-Z]{4}) (\d{3})A\s*-\s*\1 \2Z\b", r"\1 \2-\2", label)
    label = re.sub(r"\b([A-Z]{4}) (\d{3})\s*[-\u2013]\s*\1 (\d{3})\b", r"\1 \2-\3", label)
    if match := _SPAN.search(label):
        low, high = int(match[1]), int(match[2])
        high += 99 * (high % 100 == 0 and high != low)
    elif match := _UPWARD.search(label):
        low = int(match[1])
    elif match := _LEVELS.search(label):
        low = int(match[1]) * 100
        high = int(match[2] or match[1]) * 100 + 99
    if match:
        label = label[: match.start()] + " " + label[match.end() :]
    found = tuple(dict.fromkeys(re.findall(r"\b[A-Z]{4}\b", label)))
    rest = _FILLER.sub(" ", re.sub(r"\b[A-Z]{4}\b", " ", label)).strip()
    if rest or not found or low > high:
        return None
    return CourseFilter(
        ranges=tuple(SubjectRange(subject=s, min_number=low, max_number=high) for s in found),
        exclude_courses=excluded,
    )


_COUNTED = re.compile(
    rf"^(?:(?:select|choose|take|complete)\s+)?({_NUMBER})"
    rf"\s*(?:or more\s+)?(?:additional\s+|other\s+|more\s+)?({_MEASURE})?(?=\W|$)",
    re.I,
)


def counted_range(
    raw: str, subjects: Mapping[str, str]
) -> tuple[Quantity | None, CourseFilter] | None:
    """A range with an amount: ``One additional course from AFAM 300 or higher``."""
    raw = re.sub(r"\s*\(courses? may be taught in English\)", "", raw, flags=re.I)
    hours = printed_hours(raw)
    label = re.sub(
        rf"\(\s*(?:at least\s+)?{HOUR_PATTERN}\s*(?:credit\s*)?(?:hours?|credits?)\s*\)",
        " ",
        raw,
        flags=re.I,
    ).strip()
    amount = None
    label = re.sub(r"\(select \d+ hours\)\s*$", "", label, flags=re.I)
    if match := re.search(
        rf"\((?:select\s+)?({'|'.join(WORDS)}|\d)(?:\s+courses?)?\)\s*$", label, re.I
    ):
        label = f"{match[1]} courses {label[: match.start()]}"
    label = re.sub(
        r"^((?:select|choose|take|complete)\s+)?an additional ", r"\1", label, flags=re.I
    )
    # A bare number, as in "300-500 level", is a level and not an amount.
    if (match := _COUNTED.match(label)) and not re.match(r"\d{3}\b", match[1]):
        amount = quantity(match[1], match[2] or "course")
        label = label[match.end() :]
    elif hours:
        amount = Quantity(int(hours.min), int(hours.max), courses=False)
    selector = course_range(label, subjects)
    return (amount, selector) if selector else None


def sentences(raw: str) -> list[str]:
    clean = re.sub(r"\b(e\.g|i\.e|etc|vs|St|Dr|B\.A|B\.S)\.", r"\1", raw)
    clean = re.sub(r"^\s*(?:please )?notes?:\s*", "", clean, flags=re.I)
    return [s.strip() for s in re.split(r"(?<=[.!?;])\s+", clean) if s.strip()]


@dataclass(frozen=True)
class Placement:
    """Courses a student may have placed out of, and what then stands in for them."""

    subject: str
    numbers: tuple[int, int]
    instead: CourseFilter
    hours: int | None = None
    """Credits to replace. Without them, one course replaces one course, and it has to be at the
    student's placement level or above."""


_PLACED_CREDITS = re.compile(
    r"students who place out of (?P<subject>[A-Z]{4}) (?P<low>\d{3})\s*[-\u2013]\s*(?P<high>\d{3}) "
    r"can replace (?:those|these) (?P<hours>\d+) credits with (?P=hours) (?P=subject) credits "
    r"at the (?P<first>\d)00\s*[-\u2013]\s*(?P<last>\d)00 level"
)
_PLACED_COURSE = re.compile(
    r"students who place out of the (?P<subject>[A-Z]{4}) (?P<low>\d{3}) requirement should "
    r"replace it with another (?P=subject) course equal to or above their level of placement"
)


def placement(sentence: str) -> Placement | None:
    """What replaces a language course for students whose placement is above it."""
    sentence = re.sub(r"\s+", " ", sentence)
    sentence = re.sub(r"^students\b", "students", sentence, flags=re.I)
    if match := _PLACED_CREDITS.match(sentence):
        first, last = int(match["first"]) * 100, int(match["last"]) * 100 + 99
        hours = int(match["hours"])
        numbers = (int(match["low"]), int(match["high"]))
    elif match := _PLACED_COURSE.match(sentence):
        first, last, hours = int(match["low"]) + 1, 999, None
        numbers = (first - 1, first - 1)
    else:
        return None
    subject = match["subject"]
    instead = SubjectRange(subject=subject, min_number=first, max_number=last)
    return Placement(subject, numbers, CourseFilter(ranges=(instead,)), hours)


Prose = Literal["nothing", "permission", "rule"]


def prose(raw: str, total: float | None = None) -> Prose:
    """What a sentence we cannot structure asks of the student, judged with care.

    Advice adds no rule, and a permission can only make things easier. The rest needs an
    advisor.
    """
    found: Prose = "nothing"
    for sentence in sentences(raw):
        # The grade is read elsewhere, and what stands around it may still be a rule.
        sentence = re.sub(r"\([^()]*\bgrade of\b[^()]*\)", " ", sentence).strip()
        if re.search(
            r"\bgrade of\b.*\b(?:or|and) (?:higher|better|above)", sentence, re.I
        ) and not (course_codes(sentence) or re.search(r"\bgpa\b|\beither\b", sentence, re.I)):
            continue
        if re.search(r"\boverlay", sentence, re.I) or SHARING.search(sentence):
            continue
        hours = printed_hours(sentence)
        others = re.findall(r"\d{3}|\d+ (?:courses|hours)", sentence)
        if _ADVICE.search(sentence):
            continue
        if total is not None and hours and hours.min == total and len(others) <= 1:
            continue
        capped = re.search(r"\bmaximum of\b|\bno more than\b|\bat most\b", sentence, re.I)
        if re.search(r"recommend|encourage", sentence, re.I) and not capped:
            continue
        if _LIMIT.search(sentence) or _AMOUNT.match(sentence):
            return "rule"
        if _ALLOW.search(sentence):
            found = "permission"
        elif not _FINE.search(sentence) and re.search(r"\d", sentence):
            return "rule"
    return found


# Sentences that a later step turns into exclusions, substitutions or GPA rules.
HANDLED = re.compile(
    r"may not be taken by a student completing|may petition\b.*substitut|"
    r"minor elective course may be substituted|^No .+ course may be counted toward a minor|"
    r"used to determine the Program GPA",
    re.I,
)


def topic(raw: str) -> str:
    """A short name for a rule we link to instead of quoting."""
    lower = raw.casefold()
    for pattern, name in (
        (r"not (?:open|available)|available only", "Eligibility"),
        (r"grade point|\bgpa\b", "GPA minimum"),
        (r"cognate", "Cognate or minor"),
        (r"\bboth\b|duplicate|receive credit", "Limit on duplicate credit"),
        (r"substitut|in place of|replace", "Course substitution"),
        (r"approv|permission|advis|petition|consult", "Approval needed"),
        (r"no more than|at least|maximum|minimum|up to|only", "Limit on the selection"),
        (r"progress|admission|admitted|prior to|before", "Progression rule"),
    ):
        if re.search(pattern, lower):
            return name
    return "Published condition"


def language_levels(raw: str) -> tuple[int, ...]:
    """Course numbers that prove proficiency, or nothing when the page names none."""
    if not re.search(r"language|proficiency", raw, re.I):
        return ()
    return tuple(sorted({int(n) for n in re.findall(r"\b(1[0-2]\d)\b", raw)} - {109}))
