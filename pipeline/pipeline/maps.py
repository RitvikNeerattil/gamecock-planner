"""Extract semester tables and published summary facts from official major maps."""

from __future__ import annotations

import re
from collections.abc import Container, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from io import BytesIO
from itertools import pairwise

import pdfplumber
from bs4 import Tag
from gamecock.domain.base import CourseCode, HourRange, Model
from gamecock.domain.catalog import Course, MapItem, MapTerm, Season, SourceRef
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import CourseFilter, SubjectRange
from pydantic import Field

from pipeline.discover import YEAR, soup, text
from pipeline.facts import (
    COURSE,
    OUTCOMES,
    course_codes,
    hour_range,
    mentioned_courses,
    normalize,
    outcomes_in,
    printed_hours,
    restricted_seasons,
)
from pipeline.fetch import Response

ORDINALS = (
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
)
_TERM = re.compile(rf"^\s*(?:semester|term)\s+(\d+|{'|'.join(ORDINALS)})\b", re.I)
_AREAS = "|".join((*OUTCOMES, "INT"))
_CODES = re.compile(rf"(?:(?:CC-\s*)?(?:{_AREAS})|CC|[CPM]R|[-/,&()\s]|or|and)+")
_GRADE = re.compile(r"[ABCD]\+?(?=\s|$|\d)\d?")
_SEMESTERS = re.compile(rf"emester\s+(?:\d+|{'|'.join(ORDINALS)})\b", re.I)
_SUGGESTED = re.compile(
    r"if needed|recommended|suggested|\be\.g\.|such as|example|\(electives?\)|\bor any\b"
    r"|\bor\b(?:(?!\bor\b).)*(?:\belectives?\b|carolina core)",
    re.I,
)
_KIND = re.compile(r"\belectives?\b|carolina core|\bCC-", re.I)
# "Carolina Core GHS Course: HIST 111 or HIST 112" says which courses to take.
_NAMED = re.compile(r"(?:carolina core|\bCC)[^:()]{0,30}:\s*$", re.I)
_HEADER = re.compile(r"course subject|course title|^(?:critical|credit)\b|^notes$|^hours\b", re.I)


def _is_suggested(raw: str) -> bool:
    """ "Elective (HIST 111)" and "HIST 111 or an elective" name an idea. "JOUR 580 Advanced
    Topics (Directed Elective)" is a course whose title has the word."""
    first = COURSE.search(raw)
    before = raw[: first.start()] if first else raw
    if first and _NAMED.search(before):
        return _SUGGESTED.search(raw[first.start() :]) is not None
    return bool(_KIND.search(before) or _SUGGESTED.search(raw))


_TOGETHER = re.compile(
    r"\b([A-Z]{4}) (\d{3}[A-Z]?)((?:\s*(?:&|\band\b|\+)\s*(?:[A-Z]{4} )?\d{3}[A-Z]?\b)+)(\s+Lab\b)?"
)


def _together(raw: str) -> tuple[tuple[str, ...], ...]:
    """Courses a slot asks for at once: "CHEM 111 & 111L", "CHEM 333 & 331 Lab"."""
    groups: list[tuple[str, ...]] = []
    for match in _TOGETHER.finditer(raw):
        subject, codes = match[1], [f"{match[1]} {match[2]}"]
        for other, number in re.findall(r"([A-Z]{4} )?(\d{3}[A-Z]?)\b", match[3]):
            subject = other.strip() or subject
            codes.append(f"{subject} {number}")
        if match[4] and codes[-1][-1].isdigit():
            codes[-1] += "L"
        groups.append(tuple(dict.fromkeys(codes)))
    held = {code for group in groups for code in group}
    for code in dict.fromkeys(re.findall(r"& ([A-Z]{4} \d{3})L\b", raw)):
        # The title may stand between a lecture and its lab.
        if code not in held and re.search(rf"\b{code}\b(?!L)", raw):
            groups.append((code, f"{code}L"))
    return tuple(groups)


def requirement_codes(cell: str) -> tuple[str, ...]:
    """``CC-CMW/INF`` is short for CC-CMW and CC-INF; ``PR/CC (GFL)`` for PR and CC-GFL."""
    found = re.findall(rf"\b(?:{_AREAS}|[CPM]R|CC)\b", cell)
    areas = [f"CC-{code}" for code in found if len(code) == 3]
    return tuple(
        dict.fromkeys([c for c in found if len(c) == 2 and (c != "CC" or not areas)] + areas)
    )


class MapRow(Model):
    term: int = Field(ge=1)
    item: int = Field(ge=1)
    requirement_codes: tuple[str, ...] = ()
    program_gpa: bool = False
    suggested: bool = Field(
        default=False, description="The course is one idea for an elective or a Core area."
    )
    footnotes: tuple[str, ...] = ()
    together: tuple[tuple[CourseCode, ...], ...] = Field(
        default=(), description="Courses the slot asks for at once, such as a lecture and its lab."
    )
    approved: bool = Field(
        default=False, description="The slot also takes something that the college approves."
    )


class MapSummary(Model):
    total: HourRange | None = None
    major: HourRange | None = None
    college_program: HourRange | None = None
    carolina_core: HourRange | None = None
    institutional_gpa: float | None = Field(default=None, ge=0, le=4)
    program_gpa: float | None = Field(default=None, ge=0, le=4)


class MapPart(Model):
    """Hours a map prints outside its terms, such as a clinical year."""

    label: str = Field(min_length=1, max_length=80)
    hours: HourRange


class Substitute(Model):
    courses: tuple[CourseCode, ...]
    instead_of: tuple[CourseCode, ...]


class ProgressGrade(Model):
    """A grade that the notes ask for before the student may go on."""

    course: CourseCode
    grade: MinGrade


class NoteList(Model):
    """The courses that a numbered note gives for the slots marked with its number."""

    mark: str
    filter: CourseFilter


class NoteLevel(Model):
    """The lowest level that a numbered note allows for every slot marked with its number."""

    mark: str
    level: int = Field(ge=100, le=999)
    courses: int | None = Field(default=None, ge=1, description="How many courses the note says.")
    hours: int | None = Field(default=None, ge=1, description="How many hours the note says.")


class LanguageNote(Model):
    """Language courses that a note asks for, apart from the slots of the map."""

    courses: int | None = Field(default=None, ge=1)
    hours: int | None = Field(default=None, ge=1)
    level: int = Field(ge=100, le=999)
    one_language: bool = False
    mark: str


class MapEvidence(Model):
    source: SourceRef
    terms: tuple[MapTerm, ...] = Field(min_length=1)
    rows: tuple[MapRow, ...] = ()
    mentioned: tuple[CourseCode, ...] = Field(
        default=(), description="Courses the notes name, beyond those in a slot."
    )
    summary: MapSummary = Field(default_factory=MapSummary)
    parts: tuple[MapPart, ...] = ()
    substitutes: tuple[Substitute, ...] = ()
    progress_grades: tuple[ProgressGrade, ...] = ()
    lists: tuple[NoteList, ...] = ()
    levels: tuple[NoteLevel, ...] = ()
    languages: tuple[LanguageNote, ...] = ()
    general: tuple[str, ...] = Field(
        default=(),
        description="Marks of the notes that only describe the Core or ask for proficiency in a "
        "language. They do not change what fills a slot.",
    )
    required: tuple[str, ...] = Field(
        default=(), description="Marks of the notes that ask something of every student."
    )


def _label(raw: str, codes: tuple[str, ...]) -> str:
    if codes:
        return " or ".join(codes)
    # Labels are table headings only. Never serialize notes or sentences.
    cleaned = normalize(raw)
    cleaned = re.sub(r"(?<=[A-Za-z])\d+\b", "", cleaned)
    if len(cleaned) > 90 or len(cleaned.split()) > 13 or re.search(r"[.!?;]\s", cleaned):
        return "Advising option"
    return cleaned or "Advising option"


def _item(
    raw: str,
    hours: HourRange,
    codes: tuple[str, ...],
    *,
    requirements: str = "",
    grade: str = "",
    notes: str = "",
    critical: bool = False,
) -> MapItem:
    cleaned = re.sub(r"(?<=[A-Za-z])\d+\b", "", normalize(raw))
    outcomes = outcomes_in(re.sub(r"(?<=[A-Z])\d+\b", "", raw + " " + requirements))
    if not outcomes and re.match(r"^laboratory science requirement\b", cleaned, re.I):
        outcomes = ("SCI",)
    match = _GRADE.match(grade)
    return MapItem(
        label=_label(raw, codes),
        hours=hours,
        courses=codes,
        outcome=outcomes[0] if len(outcomes) == 1 else None,
        critical=critical,
        min_grade=match[0].rstrip("0123456789") if match else None,
        seasons=restricted_seasons(raw + " " + notes),
    )


def _footnotes(tag: Tag) -> tuple[str, ...]:
    return tuple(dict.fromkeys(text(note) for note in tag.select("sup") if text(note).isdigit()))


# "MATH course above MATH 241" asks for a later course, not for MATH 241.
OVER = re.compile(r"\bcourse (?:above|beyond) [A-Z]{4} (\d{3})\b")


def _map_codes(raw: str) -> tuple[str, ...]:
    if OVER.search(raw):
        return ()

    def add_subject(match: re.Match[str]) -> str:
        prefix = list(COURSE.finditer(raw[: match.start()]))
        return f"or {prefix[-1][0][:4]} {match[1]}" if prefix else match[0]

    return course_codes(re.sub(r"\bor\s+(\d{3}[A-Z]{0,2})(?=\s*[-\u2013\u2014])", add_subject, raw))


class NamedMap(Model):
    """A map of a program, or of one concentration when ``title`` names it."""

    title: str = ""
    evidence: MapEvidence


def parse_bulletin_maps(response: Response) -> tuple[NamedMap, ...]:
    """The maps on the bulletin's own tab, by the heading above each."""
    container = soup(response).select_one("#majormaptextcontainer")
    if container is None:
        return ()
    found: list[tuple[str, list[Tag], list[str]]] = [("", [], [])]
    for tag in container.select("h2, h3, table.sc_plangrid, p"):
        printed = text(tag)
        if tag.name == "table":
            found[-1][1].append(tag)
        elif tag.name == "p" or printed.startswith("Total Credit Hours"):
            found[-1][2].append(printed)
        elif "plangrid-heading" not in tag.get_attribute_list("class") and not re.match(
            r"program notes|major map|on this page", printed, re.I
        ):
            found.append((printed, [], []))
    return tuple(
        NamedMap(title=title, evidence=_tab(response, tables, " ".join(prose)))
        for title, tables, prose in found
        if tables
    )


def _tab(response: Response, tables: Sequence[Tag], prose: str) -> MapEvidence:
    terms: list[MapTerm] = []
    metadata: list[MapRow] = []
    for table in tables:
        # A summer has no number of its own, so its courses go with the term before it.
        caption = table.select_one("caption")
        summer = bool(terms) and caption is not None and text(caption).casefold() == "summer"
        index = len(terms) + (not summer)
        items: list[MapItem] = list(terms[-1].items) if summer else []
        for row in table.select("tbody tr"):
            name, credits = row.select_one(".codecol"), row.select_one(".hourscol")
            if name is None or credits is None or not text(credits):
                continue  # Rows without hours are reminders, such as when to apply.
            hours = hour_range(text(credits))
            if hours is None:
                raise ValueError(f"Unrecognized hours in bulletin map {response.url}, term {index}")
            refs = _footnotes(name)
            for sup in name.select("sup"):
                sup.decompose()
            raw = text(name)
            items.append(_item(raw, hours, _map_codes(raw), critical=raw.startswith("!")))
            metadata.append(
                MapRow(
                    term=index,
                    item=len(items),
                    footnotes=refs,
                    suggested=_is_suggested(raw),
                    together=_together(raw),
                )
            )
        printed = table.select_one("tfoot .hourscol, tr.plangridsum .hourscol")
        total = hour_range(text(printed)) if printed else None
        if summer:
            total = _add(terms.pop().published_hours, total)
        terms.append(MapTerm(index=index, items=tuple(items), published_hours=total))
    match = re.search(
        r"Total Credit Hours for All Requirements:\s*([\d.]+(?:\s*[-\u2013]\s*[\d.]+)?)",
        prose,
        re.I,
    )
    summary = MapSummary(total=hour_range(match[1]) if match else None)
    return MapEvidence(
        source=response.source(), terms=tuple(terms), rows=tuple(metadata), summary=summary
    )


def _add(first: HourRange | None, second: HourRange | None) -> HourRange | None:
    if first is None or second is None:
        return None
    return HourRange(min=first.min + second.min, max=first.max + second.max)


@dataclass(frozen=True)
class _Cells:
    """One course row of a map. Cells are told apart by what they hold, because the header
    of a table is often shifted against its rows."""

    name: str
    hours: HourRange | None
    grade: str = ""
    codes: str = ""
    program_gpa: bool = False
    notes: str = ""
    critical: bool = False


def _cells(row: Sequence[str]) -> _Cells | None:
    filled = [cell for cell in row if cell]
    if not any(row[:3]):
        return None  # The rest of a note that did not fit on its own row.
    critical = filled[0] == "!"
    filled = filled[critical:]
    if not filled or hour_range(filled[0]) is not None:
        return None
    name, *rest = filled
    hours = hour_range(rest[0]) if rest else None
    grade = codes = ""
    marked = False
    notes: list[str] = []
    for cell in rest[hours is not None :]:
        if not grade and _GRADE.fullmatch(cell):
            grade = cell
        elif not codes and _CODES.fullmatch(cell):
            codes = cell
        elif re.fullmatch(r"[*\u2713\u00d7]+|yes|x", cell, re.I):
            marked = True
        else:
            notes.append(cell)
    return _Cells(
        name, hours, grade, codes, marked, " ".join(notes), critical or name.startswith("!")
    )


def _summary(table: Sequence[Sequence[str]]) -> MapSummary | None:
    if not table:
        return None
    heading = " ".join(cell for row in table[:-1] for cell in row).lower()
    if "minimum total" not in heading or "institutional gpa" not in heading:
        return None
    values = [cell for cell in table[-1] if cell]
    if len(values) != 5:
        raise ValueError(f"Expected five published map summary values, found {len(values)}")
    ranges = [hour_range(value) for value in values[:4]]
    if any(hours is None for hours in ranges):
        raise ValueError("Unreadable published map summary credit hours")
    return MapSummary(
        total=ranges[0],
        major=ranges[1],
        college_program=ranges[2],
        carolina_core=ranges[3],
        institutional_gpa=float(values[4]),
    )


def _plans(table: Sequence[Sequence[str]]) -> bool:
    """Whether a table holds terms or their rows, and not a list of courses to choose from."""
    if any(_TERM.match(next(filter(None, row), "")) for row in table):
        return True
    return any((found := _cells(row)) and found.hours is not None for row in table)


# A mark after a word, as in "Elective5", "Principles of Chemistry I4" or "Ensemble3 & 10".
_MARKS = re.compile(
    r"(?:(?<=[A-Za-z.)])|(?<=\b[A-Z]{4} \d{3}))"
    r"(\d{1,2}(?:\s*[&,]\s*\d{1,2}(?!\d))*)(?=$|[\s,&/)]|or\b)"
)
_CODE_MARK = re.compile(r"\b([A-Z]{4} \d{3})\d{1,2}(?=$|[\s,&/)])")
_APPROVED = re.compile(r"\bpre-?approved\b", re.I)


_NOT_A_PART = re.compile(
    r"semester|summer|maymester|winter|\bterm\b|\byear\b|progression|admission", re.I
)


def _part(printed: str, hours: HourRange) -> MapPart | None:
    name, colon, _ = printed.partition(":")
    if not colon or _NOT_A_PART.search(name):
        return None
    return MapPart(label=name.strip()[:80], hours=hours)


_COURSES = r"([A-Z]{4} \d{3}[A-Z]?(?:\s*(?:and|&)\s*(?:[A-Z]{4} )?\d{3}[A-Z]?)*)"
_INSTEAD = re.compile(rf"{_COURSES} may be taken in place of {_COURSES}")
_PROGRESS = re.compile(
    r"grades? of ([ABC]\+?) or (?:better|higher) in (?:either )?([A-Z]{4} \d{3}[A-Z]?)\b"
)


def _substitutes(notes: str) -> tuple[Substitute, ...]:
    # Both lists begin with a course code, so "CHEM 111 and 111L" gives two.
    return tuple(
        Substitute(courses=mentioned_courses(match[1]), instead_of=mentioned_courses(match[2]))
        for match in _INSTEAD.finditer(notes)
    )


_LIST = re.compile(r"[^:.]{3,70}?\s*\(\d+(?:\s*-\s*\d+)? (?:credit )?hours?\):\s*(.+)")
_ENTRY = re.compile(
    r"(?:any\s+)?(?:(?P<subject>[A-Z]{4})\s+)?(?:courses?,?\s+)?(?:numbered\s+)?"
    r"(?P<first>\d{3})(?:\s*[-\u2013]\s*(?P<last>\d{3})|(?P<up>\s+(?:and|or)\s+(?:higher|above))"
    r"|(?P<suffix>[A-Z]?))(?![\w-])"
)
_BETWEEN = re.compile(r"(?:\s*(?:[,;&]|\band\b|\bor\b)\s*)+")


def _listed_courses(body: str) -> CourseFilter | None:
    """``CSCE 317 or any CSCE course 500 or higher``. None when anything else is said.
    In a list with ``BIOL 101 & 101L``, a lecture and its lab count as one entry."""
    body = re.sub(r"\s*\((or \d{3}[A-Z]?)\)", r" \1", body.strip(" ."))
    courses: list[str] = []
    ranges: list[SubjectRange] = []
    subject, at = None, 0
    while entry := _ENTRY.match(body, at):
        subject = entry["subject"] or subject
        if subject is None:
            return None
        first = int(entry["first"])
        if entry["up"]:
            ranges.append(SubjectRange(subject=subject, min_number=first))
        elif entry["last"]:
            if int(entry["last"]) < first:
                return None
            last = int(entry["last"])
            ranges.append(SubjectRange(subject=subject, min_number=first, max_number=last))
        else:
            courses.append(f"{subject} {entry['first']}{entry['suffix'] or ''}")
        at = entry.end()
        if at == len(body):
            pairs = any(after == f"{before}L" for before, after in pairwise(courses))
            return CourseFilter(
                courses=tuple(dict.fromkeys(courses)),
                ranges=tuple(ranges),
                bundle_companions=pairs,
            )
        if (gap := _BETWEEN.match(body, at)) is None:
            return None
        at = gap.end()
    return None


_UP = r"(\d00)-level or (?:higher|above)"
# "300-level or higher course in Social or Behavioral Sciences (3 hours): any course from AFAM
# (African American Studies); ... or any one of the following JOUR courses: JOUR 243, 285".
_FROM_SUBJECTS = re.compile(
    rf"(?:Three hours of a |Business Electives must be )?(?:{_UP} )?"
    r"(?:business courses? |course )?(?:in ?)?(?:Social or Behavioral Sciences? )?"
    r"(?:\(3 hours\): any course )?(?:from:? )?"
    r"(?P<subjects>[A-Z]{4}(?: \([^)]*\))?(?:[;,]? (?:or )?[A-Z]{4}(?: \([^)]*\))?(?= |[;,.]|$))+)"
    r"(?: or any one of the following [A-Z]{4} courses: (?P<courses>[^.:;]+))?"
    r"\.?(?: Students must meet prerequisites to take the business elective of their "
    r"choosing\.)?"
)
_SUBJECT = re.compile(r"([A-Z]{4})(?: \(([^)]*)\))?(?:[;,]? (?:or )?|$)")
# "(Geography, with approval only)" is more than a name.
_NAME = re.compile(r"(?:[A-Z][\w'\u2019]*|of|and|&| )*(?: \u2013 except (.+))?")


def _subject_list(note: str) -> CourseFilter | None:
    """A note that names whole subjects, often from one level up."""
    if (match := _FROM_SUBJECTS.fullmatch(note)) is None:
        return None
    lowest = int(match[1]) if match[1] else SubjectRange().min_number
    ranges: list[SubjectRange] = []
    without: list[str] = []
    for subject, name in _SUBJECT.findall(match["subjects"]):
        ranges.append(SubjectRange(subject=subject, min_number=lowest))
        if (known := _NAME.fullmatch(name)) is None:
            return None
        if known[1]:
            listed = _listed_courses(known[1])
            if listed is None or listed.ranges:
                return None
            without.extend(listed.courses)
    named = _listed_courses(match["courses"]) if match["courses"] else None
    if match["courses"] and named is None:
        return None
    return CourseFilter(
        courses=named.courses if named else (),
        ranges=(*ranges, *(named.ranges if named else ())),
        exclude_courses=tuple(without),
    )


# Only sentences about every course of the slot. "At least 2 courses from the major must be from
# the 500-level" is a rule about some of them, and stays with an advisor.
_LEVELS = re.compile(
    rf"(?:^|[.:] )(?:Courses must be {_UP}"
    rf"|Select (?P<n>\w+) courses (?:at the {_UP}|from [A-Z]{{4}} (\d00) or above))"
    rf"|\bmust select (?P<hours>\d+) hours of [A-Z][\w ]+ courses {_UP}"
)
_ANY_LEVEL = re.compile(r"\b(\d00)[ -]level\b", re.I)


_HOURS = re.compile(rf"\b(\d+|{'|'.join(ORDINALS)}) (?:credit )?hours?\b", re.I)
_SOME = re.compile(r"\b(?:remaining|others?|rest|at least|some|half)\b", re.I)


def _count(word: str) -> int | None:
    if word.isdigit():
        return int(word)
    return ORDINALS.index(word) + 1 if word in ORDINALS else None


def _note_levels(notes: str) -> tuple[NoteLevel, ...]:
    found: list[NoteLevel] = []
    for mark, note in _numbered(notes):
        if (match := _LEVELS.search(note)) is None:
            continue
        level = min(int(x) for x in (match[1], match[3], match[4], match[6]) if x)
        # "The remaining courses may be at the 300 level" makes the rule one about some courses.
        if any(int(other) < level for other in _ANY_LEVEL.findall(note)):
            continue
        n, hours = match["n"], match["hours"]
        courses = _count(n) if n else None
        if n and courses is None:
            continue
        if not n and not hours:
            said = _HOURS.findall(note)
            if len(said) != 1 or not said[0].isdigit() or _SOME.search(note):
                continue
            hours = said[0]
        found.append(
            NoteLevel(mark=mark, level=level, courses=courses, hours=int(hours) if hours else None)
        )
    return tuple(found)


_TONGUES = (
    "Arabic|Chinese|French|German|Greek|Italian|Japanese|Korean|Latin|Portuguese|Russian|Spanish"
    "|Turkish"
)
# The words that make it a rule about languages have to be in the same sentence. One map says it
# in the next one.
_LANGUAGE = re.compile(
    rf"\bcomplete (?:a minimum of |at least )?(?:(?P<n>{'|'.join(ORDINALS)}) "
    r"(?P<level>\d00)-level or higher "
    rf"(?:(?P<named>{_TONGUES}) language courses"
    rf"|(?:{_TONGUES}) or (?:{_TONGUES}) language courses"
    rf"|courses in (?P<one>an? (?:(?:modern|spoken|specific|foreign|single) )*language"
    rf"|either (?:{_TONGUES})(?:,? (?:or )?(?:{_TONGUES}))*)"
    r"|courses\. Specific languages may be required)"
    r"|(?P<hours>\d+) hours of (?P<same>a )?foreign language at the (?P<from>\d00)-level or higher)"
    r"\b"
)


def _languages(notes: str) -> tuple[LanguageNote, ...]:
    return tuple(
        LanguageNote(
            mark=mark,
            courses=_count(match["n"]) if match["n"] else None,
            hours=int(match["hours"]) if match["hours"] else None,
            level=int(match["level"] or match["from"]),
            one_language=bool(match["named"] or match["one"] or match["same"]),
        )
        for mark, note in _numbered(notes)
        if (match := _LANGUAGE.search(note))
    )


# Sentences that take no course away from a slot, word for word. With any other word in them, the
# note is for the student to read.
_PLACED = r"on the foreign language placement test"
_GENERAL = re.compile(
    r"(?:(?:The Carolina Core provides the common core of knowledge, skill and academic "
    r"experience for all Carolina undergraduate students"
    r"|(?:Students in|College of) [\w&, -]{3,90}? (?:are required to|must) demonstrate proficiency "
    r"in (?:one|a) foreign language (?:"
    r"equivalent to the \d{3} course through course credit or the corresponding foreign language "
    r"placement score"
    rf"|by (?:achieving )?a score of (?:2|two) or higher {_PLACED}, or credit equivalent to USC "
    r"109 and 110 courses, or credit equivalent to the USC 121 course"
    rf"|equivalent to the 121 course by 1\) a score of two or better {_PLACED}; or 2\) completion "
    r"of the 109 (?:and|&) 110 courses in FREN, GERM, LATN, or SPAN or completion of the 121 "
    r"course in another foreign language)"
    r"|Students who do not start at the 121-level may need to take an additional course to meet "
    r"this requirement"
    r"|Students who do not place out of the GFL requirement may need to take additional hours to "
    r"meet this requirement"
    r")\.(?: |$))+",
    re.I,
)


_EVERYONE = re.compile(
    r"(?:all|every|each) (?:[\w&]+ ){0,4}?(?:majors?|students?) (?:are|is|must)\b", re.I
)


def _numbered(notes: str) -> Iterator[tuple[str, str]]:
    """The notes under a map with their marks."""
    marks: list[re.Match[str]] = []
    # Notes count up from 1, which tells them from other numbers in the text.
    while found := re.compile(rf"(?:^|\s)({len(marks) + 1})\. (?=[A-Z]|\d00-level )").search(
        notes, marks[-1].end() if marks else 0
    ):
        marks.append(found)
    ends = [*(mark.start() for mark in marks[1:]), len(notes)]
    for mark, end in zip(marks, ends, strict=False):
        yield mark[1], notes[mark.end() : end].partition("Program Notes")[0].strip()


def _note_lists(notes: str) -> tuple[NoteList, ...]:
    """Notes that hold a list of courses and nothing else. A note with a condition, such as
    "only one of LING 300 and LING 301", stays with an advisor."""
    return tuple(
        NoteList(mark=mark, filter=courses)
        for mark, note in _numbered(notes)
        if (courses := _subject_list(note))
        or ((body := _LIST.fullmatch(note)) and (courses := _listed_courses(body[1])))
    )


def parse_map_tables(
    tables: Iterable[Sequence[Sequence[str | None]]],
    source: SourceRef,
) -> MapEvidence:
    """Parse extracted tables. A continuation page goes on with the term before it."""
    terms: dict[int, list[MapItem]] = {}
    totals: dict[int, HourRange | None] = {}
    metadata: list[MapRow] = []
    parts: list[MapPart] = []
    current: int | None = None
    summary = MapSummary()
    for table in tables:
        clean = [[normalize(value or "") for value in row] for row in table]
        if parsed_summary := _summary(clean):
            summary = parsed_summary
            continue
        if not clean or clean[0][0].lower().startswith("codes:"):
            continue
        if any(len(_SEMESTERS.findall(" ".join(row))) > 1 for row in clean):
            continue  # A second, shorter table for students who start in another course.
        if terms and not _plans(clean):
            continue
        for row in clean:
            filled = [cell for cell in row if cell]
            if not filled or _HEADER.search(" ".join(filled)):
                continue
            term = _TERM.match(filled[0]) if len(filled) == 1 else None
            if term is not None:
                name = term[1].lower()
                current = int(name) if name.isdigit() else ORDINALS.index(name) + 1
                if current in terms:
                    raise ValueError(f"Term {current} is printed twice: {source.url}")
                terms[current] = []
                totals[current] = printed_hours(term.string)
                continue
            if current is None:
                continue
            if len(filled) == 1 and (extra := printed_hours(filled[0])):
                if part := _part(filled[0], extra):
                    parts.append(part)
                    continue
                # A summer, or courses that fit either of two terms, go with the term before.
                totals[current] = _add(totals[current], extra)
                continue
            found = _cells(row)
            if found is None or found.hours is None:
                if found is not None and (found.grade or found.codes or course_codes(found.name)):
                    raise ValueError(f"Unreadable major map row in term {current}: {source.url}")
                continue
            requirements = requirement_codes(found.codes)
            name = _CODE_MARK.sub(r"\1", found.name)
            terms[current].append(
                _item(
                    name,
                    found.hours,
                    _map_codes(name),
                    requirements=" ".join(requirements),
                    grade=found.grade,
                    notes=found.notes,
                    critical=found.critical,
                )
            )
            metadata.append(
                MapRow(
                    term=current,
                    item=len(terms[current]),
                    requirement_codes=requirements,
                    program_gpa=found.program_gpa,
                    suggested=_is_suggested(name),
                    together=_together(name),
                    approved=_APPROVED.search(name) is not None,
                    footnotes=tuple(
                        mark
                        for marks in _MARKS.findall(found.name)
                        for mark in re.findall(r"\d+", marks)
                    ),
                )
            )
    if not any(terms.values()):
        raise ValueError(f"No semester tables found: {source.url}")
    return MapEvidence(
        source=source,
        rows=tuple(metadata),
        summary=summary,
        parts=tuple(parts),
        terms=tuple(
            MapTerm(index=index, items=tuple(items), published_hours=totals.get(index))
            for index, items in sorted(terms.items())
        ),
    )


def parse_pdf_map(response: Response, *, year: str) -> MapEvidence:
    if not response.body.startswith(b"%PDF-"):
        raise ValueError(f"Expected a major-map PDF: {response.url}")
    with pdfplumber.open(BytesIO(response.body)) as pdf:
        if not 1 <= len(pdf.pages) <= 20:
            raise ValueError(f"Unexpected major-map page count: {response.url}")
        heading = pdf.pages[0].extract_text() or ""
        edition = re.search(r"Bulletin\s+Year:?\s*" + YEAR.pattern, heading, re.I)
        if edition and "-".join(edition.groups()) != year:
            raise ValueError(f"Major map bulletin year differs from {year}: {response.url}")
        tables = (table.extract() for page in pdf.pages for table in page.find_tables())
        evidence = parse_map_tables(tables, response.source(kind="major_map"))
        appendix = " ".join(page.extract_text() or "" for page in pdf.pages)
        match = re.search(r"program\s+GPA\s+of\s+(\d\.\d+)\b", appendix, re.I)
        if match is not None:
            summary = evidence.summary.model_copy(update={"program_gpa": float(match[1])})
            evidence = evidence.model_copy(update={"summary": summary})
        slots = {code for term in evidence.terms for item in term.items for code in item.courses}
        others = tuple(sorted(set(mentioned_courses(appendix)) - slots))
        notes = normalize(appendix.partition("Graduation Requirements Summary")[2])
        grades = dict.fromkeys(_PROGRESS.findall(notes))
        return evidence.model_copy(
            update={
                "mentioned": others,
                "substitutes": _substitutes(notes),
                "lists": _note_lists(notes),
                "levels": _note_levels(notes),
                "languages": _languages(notes),
                "general": tuple(
                    mark for mark, note in _numbered(notes) if _GENERAL.fullmatch(note)
                ),
                "required": tuple(mark for mark, note in _numbered(notes) if _EVERYONE.match(note)),
                "progress_grades": tuple(
                    ProgressGrade.model_validate({"course": code, "grade": grade})
                    for grade, code in grades
                ),
            }
        )


def planned_season(index: int) -> Season:
    return "fall" if index % 2 else "spring"


def _split_lab(
    term: MapTerm, courses: Mapping[str, Course], named: Container[str], elsewhere: set[str]
) -> MapTerm:
    items: list[MapItem] = []
    labs: list[MapItem] = []
    for item in term.items:
        lecture = courses.get(item.courses[0]) if len(item.courses) == 1 else None
        lab = courses.get(lecture.companion) if lecture and lecture.companion else None
        if (
            lecture
            and lab
            and lab.code in named
            and lab.code not in elsewhere
            and item.hours.min == item.hours.max == lecture.hours.min + lab.hours.min
        ):
            items.append(item.model_copy(update={"hours": lecture.hours}))
            both = {"label": lab.code, "courses": (lab.code,), "hours": lab.hours}
            labs.append(item.model_copy(update=both))
        else:
            items.append(item)
    # Labs go last, since rows refer to the slots by number.
    return term.model_copy(update={"items": (*items, *labs)}) if labs else term


def with_labs(
    maps: tuple[NamedMap, ...], courses: Mapping[str, Course], named: Container[str]
) -> tuple[NamedMap, ...]:
    """Maps with the lab as a slot of its own.

    Many maps print ``CHEM 111, 4 hours`` for the three-hour lecture and its one-hour lab.
    A slot is split only when the hours add up exactly, the bulletin's requirements name the
    lab, and the map does not list the lab itself.
    """
    result: list[NamedMap] = []
    for entry in maps:
        evidence = entry.evidence
        printed = {code for term in evidence.terms for item in term.items for code in item.courses}
        terms = tuple(_split_lab(term, courses, named, printed) for term in evidence.terms)
        rows = list(evidence.rows)
        for before, after in zip(evidence.terms, terms, strict=True):
            # A lab that came out of an idea for an elective is part of that idea.
            for number, lab in enumerate(after.items[len(before.items) :], len(before.items) + 1):
                lectures = [
                    i
                    for i, item in enumerate(before.items, 1)
                    if len(item.courses) == 1
                    and (listing := courses.get(item.courses[0]))
                    and listing.companion in lab.courses
                ]
                rows += [
                    row.model_copy(update={"item": number})
                    for row in evidence.rows
                    if row.term == before.index and row.item in lectures[:1]
                ]
        evidence = evidence.model_copy(update={"terms": terms, "rows": tuple(rows)})
        result.append(entry.model_copy(update={"evidence": evidence}))
    return tuple(result)
