"""Read a CourseLeaf requirements page as nested groups of rows."""

from __future__ import annotations

import re
from collections.abc import Iterable, Iterator, Sequence
from copy import copy
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

from bs4 import Tag
from gamecock.domain.base import HourRange

from pipeline.discover import text
from pipeline.facts import (
    COURSE_PATTERN,
    HOUR_PATTERN,
    OUTCOMES,
    course_codes,
    hour_range,
    printed_hours,
)

# Sections that describe the program and do not add a requirement of their own.
BACKGROUND = re.compile(
    r"^(?:founding documents?|program of study|restrictions?|course substitutions?|"
    r"restrictions and course substitutions|other course substitutions|major map|"
    r"learning outcomes|special opportunities|guidelines for|advisement tracks|"
    r"additional courses of interest|admission,? progression|recommended or examples of)\b",
    re.I,
)
_TOGETHER = re.compile(
    rf"({COURSE_PATTERN})\s*(?:&|and)\s*((?:[A-Z]{{4}}\s*)?[A-Z]?\d{{3}}[A-Z]{{0,2}})"
)
# Group levels. A smaller number is an outer group, so table bands nest inside headings.
_HEADING = {"h2": -60, "h3": -50, "h4": -40, "h5": -30}
_PARAGRAPH = -20


@dataclass(frozen=True)
class Row:
    label: str
    detail: str = ""
    codes: tuple[str, ...] = ()
    """Courses printed as alternatives, normally one."""
    also: tuple[str, ...] = ()
    """Courses that must be taken together with the first, as in ``CHEM 111 & 111L``."""
    hours: HourRange | None = None
    level: int | None = None
    alternative: bool = False
    depth: int = 0
    """How far the row is indented, which is how the page marks options of a choice."""
    refs: tuple[str, ...] = ()
    total: bool = False
    link: str = ""
    """Path of the page the row points to, such as a college's approved course list."""
    offers: str = ""
    """What a heading asks to choose, when the parts under it are the choices."""


@dataclass
class Group:
    row: Row
    entries: list[Group | Row] = field(default_factory=list)
    totals: list[Row] = field(default_factory=list)

    def rows(self) -> Iterator[Row]:
        for entry in self.entries:
            if isinstance(entry, Group):
                yield entry.row
                yield from entry.rows()
            else:
                yield entry


def _link(tag: Tag) -> str:
    link = tag.select_one("a[href]:not(.code)")
    return urlsplit(str(link["href"])).path if link else ""


def _bare_text(tag: Tag) -> str:
    for ref in tag.select("sup"):
        ref.decompose()
    return text(tag)


def marks(value: str) -> tuple[str, ...]:
    """``1, 3`` and ``1.`` name footnotes 1 and 3, and 1."""
    return tuple(part.strip(" .") for part in value.split(",") if part.strip(" ."))


def footnotes(container: Tag) -> dict[str, str]:
    """The footnotes by mark.

    A page may restart its numbers under each table, so a mark means the next footnote with
    that number. Marks used for two different notes are renamed in place, as in ``1#2``.
    """
    lists = container.select("dl.sc_footnotes")
    printed = [
        {
            mark: text(body)
            for item in block.select("dt")
            if (body := item.find_next_sibling("dd")) is not None
            for mark in marks(text(item))
        }
        for block in lists
    ]
    names: list[dict[str, str]] = []
    found: dict[str, str] = {}
    for place, notes in enumerate(printed, 1):
        names.append({})
        for mark, note in notes.items():
            name = mark if found.get(mark, note) == note else f"{mark}#{place}"
            names[-1][mark] = name
            found[name] = note
    following: dict[str, str] = {}
    place = len(lists)
    for tag in reversed(container.select("sup, dl.sc_footnotes")):
        if tag.name == "dl":
            place -= 1
            following |= names[place]
        elif tag.find_parent("dl") is None and (used := marks(text(tag))):
            tag.string = ", ".join(following.get(mark, mark) for mark in used)
    return found


def _refs(tag: Tag) -> tuple[str, ...]:
    return tuple(dict.fromkeys(m for sup in tag.select("sup") for m in marks(text(sup))))


def _codes(label: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    codes = course_codes(label)
    first = _TOGETHER.search(label)
    if first is None or "/" in label:
        return codes, ()
    named = [first[1]]
    for part in re.split(r"\s*(?:&|\band\b)\s*", label[first.start() :])[1:]:
        raw = part if re.match(r"[A-Z]{4}", part) else f"{named[-1][:4]} {part}"
        found = course_codes(raw)
        if len(found) != 1:
            return codes, ()
        named.append(found[0])
    lead = course_codes(first[1])
    return lead, tuple(c for c in named[1:] if c not in lead)


def rows(table: Tag) -> Iterable[Row]:
    for tr in table.select("tr"):
        cells = tr.find_all("td", recursive=False)
        if not cells:
            continue
        classes = tr.get_attribute_list("class")
        first = cells[0]
        marked = _refs(tr)
        label = _bare_text(first)
        code_cell = "codecol" in first.get_attribute_list("class")
        credit = tr.select_one("td.hourscol")
        hours = hour_range(text(credit)) if credit else None
        codes, also = _codes(label) if code_cell else _listed(label)[1:]
        detail = _bare_text(cells[1]) if len(cells) > 1 and cells[1] is not credit else ""
        level = None
        if _CORE_HEADING.match(label) and hours is None and not codes:
            level = 1  # A few pages forget to mark these rows as headings.
        elif "areaheader" in classes:
            level = 0
        elif "areasubheader" in classes:
            level = 1
        elif (
            hours is None
            and _BRACKETED.search(label)
            and not re.search(r"\d{3}", label)
            and not _CHOICE.search(label)
        ):
            if re.match(r"second major\b", label, re.I):
                hours = printed_hours(label)  # A requirement of its own, not a heading.
            else:
                level = 2
        elif hours is None and SEMESTERS.match(label):
            level = 2
        yield Row(
            label=label,
            detail=detail,
            codes=codes,
            also=also,
            hours=hours,
            level=level,
            alternative="orclass" in classes or label.casefold().startswith("or "),
            depth=int(first.select_one("div.blockindent") is not None),
            refs=marked,
            total="listsum" in classes or label.lower() == "total credit hours",
            link=_link(first),
        )


_CORE_HEADING = re.compile(rf"(?:{'|'.join(OUTCOMES)})\s*[-\u2013]\s*[A-Z][a-z]")
_BRACKETED = re.compile(
    rf"\((?:at least\s+|minimum \d+ semesters? & )?{HOUR_PATTERN}\s*(?:credit\s*)?"
    r"(?:hours?|credits?)\)?\s*[:.]?$",
    re.I,
)
# "Emphasis (33 hours, select either Choral or Instrumental):" and, inside another band,
# "Students must complete ... from either Voice Principal or Keyboard Principal."
_PARTS = re.compile(
    r"(?P<name>[^()]+?)\s*\((?:[^()]*, )?select (?:either|one from) (?P<parts>[^()]+)\)\s*:?|"
    r"students must .*\bfrom either (?P<named>[A-Z][^.]*? or [A-Z][^.]*)\.?",
    re.I,
)
# "Ballet: 6 semesters (6-12 credits)" stands above the courses to take that often.
SEMESTERS = re.compile(r"[A-Z][A-Za-z /]*: (\d+) semesters?(?: \([^()]*\))?$")
_CHOICE = re.compile(
    r"\b(?:select|choose|following|from|of the|courses? (?:at|in|numbered))\b", re.I
)
_LISTED = re.compile(
    rf"^(?P<alternative>or\s+)?(?P<codes>{COURSE_PATTERN}(?:\s*(?:/|&|\bor\b|\band\b)\s*"
    rf"(?:[A-Z]{{4}}\s*)?[A-Z]?\d{{3}}[A-Z]{{0,2}})*)(?P<rest>.*)$",
    re.I,
)
_GRADED = re.compile(
    r"\s*(?:[-\u2013,(]\s*)?(?:must be )?passed with (?:a )?(?:minimum )?(?:grade of )?"
    r"[A-D]\+? or (?:better|higher)\)?\s*\.?$",
    re.I,
)
_CONDITION = re.compile(
    r"\b(?:or|and|any|additional|levels?|if|must|may|not|only|except|excluding|above|higher|"
    r"required|unless|following|select|choose)\b|\d{3}",
    re.I,
)


def _own_text(tag: Tag) -> str:
    clone = copy(tag)
    for part in clone.select("ul, ol, sup"):
        part.decompose()
    return text(clone).strip(" *")


def _listed(label: str) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
    """Codes of a list item that names courses and says nothing else about them."""
    label = _GRADED.sub("", label)
    match = _LISTED.match(label)
    # Titles may follow a code, but not words that could change the rule.
    if match is None or _CONDITION.search(_BRACKETED.sub("", match["rest"])):
        return False, (), ()
    if "/" not in match["codes"] and re.search(r"\bor\b", match["codes"]):
        if re.search(r"&|\band\b", match["codes"]):
            return False, (), ()  # "A and B or C" can be read in two ways.
        return bool(match["alternative"]), course_codes(match["codes"]), ()
    return bool(match["alternative"]), *_codes(match["codes"])


def _text_row(tag: Tag, depth: int) -> Row:
    label = _own_text(tag)
    alternative, codes, also = _listed(re.sub(r"\s*\*", "", label))
    hours = _BRACKETED.search(label)
    graded = _GRADED.search(label)
    return Row(
        label=label,
        detail=graded[0].strip() if graded and codes else "",
        codes=codes,
        also=also,
        hours=printed_hours(hours[0]) if hours else None,
        alternative=alternative,
        depth=depth,
        refs=_refs(tag) if not tag.select("ul, ol") else (),
        link=_link(tag),
    )


def _nested(printed: Sequence[Row]) -> Iterator[Row]:
    """Give the parts that a heading names, such as ``Choral:``, their place below it. The page
    prints them all at one level. A heading counts only when each part it names follows."""
    titles = [row.label.casefold() for row in printed]
    # The heading, its level, the parts it names, and if it is a band.
    choices: list[tuple[Row, int, frozenset[str], bool]] = []
    for index, row in enumerate(printed):
        title = titles[index]
        depth = next((d for d, choice in enumerate(choices, 1) if title in choice[2]), 0)
        if depth and not row.codes:
            del choices[depth:]
            above, level, *_ = choices[-1]
            # Each part fills the hours of the choice.
            hours = row.hours or printed_hours(above.label)
            yield replace(row, label=row.label.rstrip(" :"), level=level + 1, hours=hours)
            continue
        if row.level is not None and row.level < 2:
            choices.clear()
        if row.level == 2:
            while choices and not choices[-1][3]:
                choices.pop()
        inside = choices[-1][1] + 2 if choices else 2
        if (match := _PARTS.fullmatch(row.label)) and not row.codes:
            band = match["name"] is not None
            listed = match["parts"] or match["named"]
            names = [n for n in re.split(r",\s*(?:or\s+)?|\s+or\s+", listed) if n]
            parts = frozenset(f"{name.casefold()}:" for name in names)
            if len(parts) > 1 and parts <= set(titles[index + 1 :]):
                level = inside if band else inside + 1
                choices.append((row, level, parts, band))
                label = row.label if band else " or ".join(names)
                offers = match["name"].casefold() if band else "area"
                yield replace(row, label=label, level=level, offers=offers)
                continue
        yield replace(row, level=inside) if row.level == 2 else row


class _Outline:
    def __init__(self) -> None:
        self.root = Group(Row("", level=-100))
        self.stack = [self.root]

    def close(self, level: int) -> None:
        while len(self.stack) > 1 and (self.stack[-1].row.level or 0) >= level:
            self.stack.pop()

    def open(self, row: Row) -> None:
        self.close(row.level or 0)
        section = Group(row)
        self.stack[-1].entries.append(section)
        self.stack.append(section)

    def continues(self, row: Row) -> bool:
        """``Select one of the following:`` printed as a band right below an empty band."""
        above = self.stack[-1]
        same = above.row.level == row.level and not above.entries
        return same and above.row.hours is not None and _CHOICE.search(row.label) is not None

    def filled(self) -> bool:
        """Whether the rows of the open small band already make up the hours it prints."""
        band = self.stack[-1]
        printed = printed_hours(band.row.label) if (band.row.level or 0) >= 2 else None
        amounts = [
            e.hours.min
            for e in band.entries
            if isinstance(e, Row) and e.hours and not e.alternative
        ]
        return printed is not None and sum(amounts) >= printed.max

    def table(self, table: Tag) -> None:
        self.close(0)
        owner = self.stack[-1]
        for row in _nested(tuple(rows(table))):
            inner = self.stack[-1].row.level or 0
            if row.total:
                owner.totals.append(row)
            elif row.level is None:
                if row.hours and not row.alternative and row.depth == 0 and self.filled():
                    self.close(inner)  # Nothing marks the end of such a band but its hours.
                elif not row.codes and SEMESTERS.match(self.stack[-1].row.label):
                    self.close(inner)  # Such a band holds courses only.
                self.stack[-1].entries.append(row)
            elif self.continues(row):
                # The band's hours are those of the choice, not of everything after it.
                above = self.stack[-1]
                above.entries.append(replace(row, level=None, hours=row.hours or above.row.hours))
                above.row = replace(above.row, hours=None)
            else:
                self.open(row)
        self.close(0)

    def paragraph(self, tag: Tag) -> None:
        self.close(_PARAGRAPH + 1)
        row = _text_row(tag, 0)
        if not row.label:
            return
        titled = _BRACKETED.search(row.label) and len(row.label) < 100
        if titled and not row.codes and not _CHOICE.search(row.label):
            # A bold line used as a heading: under an empty heading it opens a part of it,
            # and after a filled one it starts the next.
            above = self.stack[-1].row.level or 0
            nested = above in (_PARAGRAPH, _HEADING["h2"]) or not self.stack[-1].entries
            level = _PARAGRAPH if nested else above
            self.open(Row(row.label, level=level, refs=row.refs))
        else:
            self.stack[-1].entries.append(row)

    def item(self, tag: Tag) -> None:
        depth = len([p for p in tag.parents if p.name in ("ul", "ol")])
        level = _PARAGRAPH + depth
        self.close(level)
        row = _text_row(tag, depth)
        nested = tag.select_one("ul, ol") is not None
        if nested and row.hours and not row.codes and not _CHOICE.search(row.label):
            self.open(Row(row.label, level=level, refs=row.refs))
        elif row.label:
            self.stack[-1].entries.append(row)


def read_sections(container: Tag) -> Group:
    """The page as an outline: headings, table bands, paragraphs and list items in order."""
    outline = _Outline()
    for tag in container.find_all([*_HEADING, "table", "p", "li"]):
        if tag.find_parent(["table", "dl"]) or (tag.name == "p" and tag.find_parent("li")):
            continue
        if tag.name in _HEADING:
            label = _bare_text(copy(tag))
            if label:
                outline.open(Row(label, level=_HEADING[tag.name], refs=_refs(tag)))
        elif tag.name == "table":
            if "sc_courselist" in tag.get_attribute_list("class"):
                outline.table(tag)
        elif tag.name == "p":
            outline.paragraph(tag)
        else:
            outline.item(tag)
    return outline.root
