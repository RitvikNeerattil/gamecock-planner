"""Extract semester tables and published summary facts from official major maps."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from io import BytesIO

import pdfplumber
from bs4 import Tag
from gamecock.domain.base import HourRange, Model
from gamecock.domain.catalog import MapItem, MapTerm, Season, SourceRef
from pydantic import Field

from pipeline.discover import YEAR, soup, text
from pipeline.facts import (
    COURSE,
    course_codes,
    hour_range,
    normalize,
    outcomes_in,
    printed_hours,
    restricted_seasons,
)
from pipeline.fetch import Response

_ORDINALS = (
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
_TERM = re.compile(rf"^\s*(?:semester|term)\s+(\d+|{'|'.join(_ORDINALS)})\b", re.I)
_CODE = re.compile(r"\b(?:CC-[A-Z]{2,4}|CC|[CPM]R)\b")
_GRADE = re.compile(r"[ABCD]\+?(?=\s|$|\d)")


class MapRow(Model):
    term: int = Field(ge=1)
    item: int = Field(ge=1)
    requirement_codes: tuple[str, ...] = ()
    program_gpa: bool = False
    footnotes: tuple[str, ...] = ()


class MapSummary(Model):
    total: HourRange | None = None
    major: HourRange | None = None
    college_program: HourRange | None = None
    carolina_core: HourRange | None = None
    institutional_gpa: float | None = Field(default=None, ge=0, le=4)
    program_gpa: float | None = Field(default=None, ge=0, le=4)


class MapEvidence(Model):
    source: SourceRef
    terms: tuple[MapTerm, ...] = Field(min_length=1)
    rows: tuple[MapRow, ...] = ()
    summary: MapSummary = Field(default_factory=MapSummary)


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
        min_grade=match[0] if match else None,
        seasons=restricted_seasons(raw + " " + notes),
    )


def _footnotes(tag: Tag) -> tuple[str, ...]:
    return tuple(dict.fromkeys(text(note) for note in tag.select("sup") if text(note).isdigit()))


def _map_codes(raw: str) -> tuple[str, ...]:
    def add_subject(match: re.Match[str]) -> str:
        prefix = list(COURSE.finditer(raw[: match.start()]))
        return f"or {prefix[-1][0][:4]} {match[1]}" if prefix else match[0]

    return course_codes(re.sub(r"\bor\s+(\d{3}[A-Z]{0,2})(?=\s*[-\u2013\u2014])", add_subject, raw))


def parse_bulletin_map(response: Response) -> MapEvidence | None:
    container = soup(response).select_one("#majormaptextcontainer")
    if container is None:
        return None
    terms: list[MapTerm] = []
    metadata: list[MapRow] = []
    for index, table in enumerate(container.select("table.sc_plangrid"), 1):
        items: list[MapItem] = []
        total = table.select_one("tfoot .hourscol, tr.plangridsum .hourscol")
        for row in table.select("tbody tr"):
            name, credits = row.select_one(".codecol"), row.select_one(".hourscol")
            if name is None or credits is None:
                continue
            hours = hour_range(text(credits))
            raw = text(name)
            if hours is None:
                raise ValueError(f"Unrecognized hours in bulletin map {response.url}, term {index}")
            refs = _footnotes(name)
            for sup in name.select("sup"):
                sup.decompose()
            raw = text(name)
            items.append(_item(raw, hours, _map_codes(raw), critical=raw.startswith("!")))
            metadata.append(MapRow(term=index, item=len(items), footnotes=refs))
        terms.append(
            MapTerm(
                index=index,
                items=tuple(items),
                published_hours=hour_range(text(total)) if total else None,
            )
        )
    if not terms:
        raise ValueError(f"Missing semester tables in bulletin major map: {response.url}")
    match = re.search(
        r"Total Credit Hours for All Requirements:\s*([\d.]+(?:\s*[-\u2013]\s*[\d.]+)?)",
        text(container),
        re.I,
    )
    summary = MapSummary(total=hour_range(match[1]) if match else None)
    return MapEvidence(
        source=response.source(), terms=tuple(terms), rows=tuple(metadata), summary=summary
    )


def _columns(table: Sequence[Sequence[str]]) -> dict[str, int]:
    cells = [
        " ".join(row[i] for row in table[:2] if i < len(row)).lower()
        for i in range(max(map(len, table), default=0))
    ]
    labels = {
        "title": r"(?:course.*(?:title|subject)|description)",
        "hours": r"hours|credits",
        "grade": r"grade",
        "gpa": r"gpa",
        "code": r"\bcode\b",
        "notes": r"notes",
        "critical": r"!|critical",
    }
    return {
        name: i
        for name, pattern in labels.items()
        for i, cell in enumerate(cells)
        if re.search(pattern, cell)
    }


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


def parse_map_tables(
    tables: Iterable[Sequence[Sequence[str | None]]],
    source: SourceRef,
) -> MapEvidence:
    """Parse extracted tables. A continuation page can omit the column headers."""
    columns: dict[str, int] = {}
    terms: dict[int, list[MapItem]] = {}
    totals: dict[int, HourRange] = {}
    metadata: list[MapRow] = []
    current: int | None = None
    summary = MapSummary()
    for table in tables:
        clean = [[normalize(value or "") for value in row] for row in table]
        if parsed_summary := _summary(clean):
            summary = parsed_summary
            continue
        if not clean or clean[0][0].lower().startswith("codes:"):
            continue
        candidate = _columns(clean)
        if "title" in candidate and "hours" in candidate:
            columns = candidate
        for row in clean:
            term = next((match for cell in row if (match := _TERM.match(cell))), None)
            if term is not None:
                name = term[1].lower()
                current = int(name) if name.isdigit() else _ORDINALS.index(name) + 1
                terms.setdefault(current, [])
                if hours := printed_hours(term.string):
                    totals[current] = hours
                continue
            if current is None or not columns or not any(row):
                continue

            def cell(key: str, row: list[str] = row, columns: dict[str, int] = columns) -> str:
                index = columns.get(key)
                return row[index] if index is not None and index < len(row) else ""

            name = cell("title")
            hours = hour_range(cell("hours"))
            if not name or hours is None:
                if (name or cell("hours")) and not re.search(
                    r"course subject|course title|^hours?$|^credits?$|^credit$",
                    name or cell("hours"),
                    re.I,
                ):
                    raise ValueError(f"Unreadable major map row in term {current}: {source.url}")
                continue
            codes = _map_codes(name)
            requirements = tuple(dict.fromkeys(_CODE.findall(cell("code"))))
            marked = bool(re.search(r"[*\u2713\u00d7]|\b(?:yes|x)\b", cell("gpa"), re.I))
            critical = "!" in cell("critical") or name.startswith("!")
            terms[current].append(
                _item(
                    name,
                    hours,
                    codes,
                    requirements=" ".join(requirements),
                    grade=cell("grade"),
                    notes=cell("notes"),
                    critical=critical,
                )
            )
            metadata.append(
                MapRow(
                    term=current,
                    item=len(terms[current]),
                    requirement_codes=requirements,
                    program_gpa=marked,
                )
            )
    if not terms:
        raise ValueError(f"No semester tables found: {source.url}")
    return MapEvidence(
        source=source,
        rows=tuple(metadata),
        summary=summary,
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
        return evidence


def planned_season(index: int) -> Season:
    return "fall" if index % 2 else "spring"
