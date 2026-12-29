"""Banner tables have variable column order. Learn cell boundaries from each heading."""

import re
from dataclasses import dataclass, field
from math import floor

from gamecock.domain import grades
from gamecock.domain.grades import CreditOrigin
from gamecock.domain.student import (
    CourseRecord,
    ParsedTranscript,
    ParseIssue,
    RecordStatus,
    TranscriptTotals,
)
from gamecock.transcript import NotTranscript

type Line = list[tuple[float, str]]
TERM = re.compile(r"\b(Spring|Summer|Fall)\s*((?:19|20)\d{2})\b", re.I)
EXAM = re.compile(r"\b(AP|IB|CLEP|CAMBRIDGE|EXAM|ADVANCED PLACEMENT|INTERNATIONAL BACCALAUREATE)\b")
FURNITURE = re.compile(
    r"^(?:PAGE\s+\d+(?:\s+(?:OF|/)\s+\d+)?$|END OF PAGE$|UNOFFICIAL (?:ACADEMIC )?TRANSCRIPT\b"
    r"|(?:STUDENT (?:NAME|ID)|BIRTH DATE|DATE OF BIRTH|"
    r"NAME|ID|DOB|ADDRESS|SSN|PROGRAM|MAJOR|COLLEGE)\s*[:#])"
)
NUMBER = r"(?:[A-Z]?\d{3}[A-Z]{0,2}|\d(?:XX|--)[A-Z]?|TRN|XXX)"
HOURS = r"\d{1,2}(?:\.\d+)?"
ALIASES = {
    "SUBJ": "SUBJECT",
    "CRSE": "COURSE",
    "CREDITS": "CREDIT",
    "CR": "CREDIT",
    "HRS": "CREDIT",
    "GR": "GRADE",
    "REPEAT": "R",
    "HOURS": "CREDIT",
}


def classify(grade: str, origin: CreditOrigin, term: str | None = None) -> RecordStatus:
    # Some schools prefix non-letter outcomes as well (TW, TI, TU).
    key = grade.removeprefix("T") if origin != "usc" else grade
    if key == "W":
        return "withdrawn"
    if key in grades.NO_CREDIT:
        return "no_credit"
    if not grades.is_recognised(grade, origin):
        return "unresolved"
    if origin != "usc" and key in grades.GRADE_POINTS:
        return "completed" if grades.meets_minimum(grade, "C", origin, term) else "no_credit"
    return "completed" if grades.earns_credit(grade, origin, term) else "no_credit"


def compute(rows: list[CourseRecord]) -> TranscriptTotals:
    attempted = earned = points = hours = 0.0
    for row in rows:
        if row.status == "in_progress":
            continue
        graded_usc = row.origin == "usc" and (
            row.grade in grades.GRADE_POINTS
            or row.grade in grades.PASSING_NO_POINTS
            or row.grade == "U"
        )
        if graded_usc or (row.origin != "usc" and row.status == "completed"):
            attempted += row.hours
        if row.status == "completed" and not row.superseded:
            earned += row.hours
        if row.grade and not row.excluded_from_gpa and grades.counts_in_gpa(row.grade, row.origin):
            hours += row.hours
            points += row.hours * grades.GRADE_POINTS[row.grade]
    return TranscriptTotals(
        attempted=attempted,
        earned=earned,
        gpa_hours=hours,
        quality_points=points,
        gpa=round(points / hours, 2) if hours else None,
    )


def printed_gpa_matches(computed: TranscriptTotals, printed: float) -> bool:
    """Schools round or cut a GPA to two to four places. Accept those values and no others."""
    hours, points = computed.gpa_hours, computed.quality_points
    gpa = points / hours if hours and points else 0.0
    return any(
        abs(printed - floor(gpa * scale + half + 1e-6) / scale) < 1e-6
        for scale in (100, 1000, 10_000)
        for half in (0, 0.5)
    )


def heading(line: Line) -> dict[float, str]:
    cols = {}
    previous = ""
    for x, text in line:
        token = text.upper().rstrip(":")
        if (previous, token) not in {
            ("CREDIT", "HOURS"),
            ("CREDIT", "HRS"),
            ("CR", "HRS"),
            ("CR", "HOURS"),
            ("QUALITY", "POINTS"),
            ("COURSE", "NUMBER"),
        }:
            cols[x] = ALIASES.get(token, token)
        previous = token
    if {"SUBJECT", "COURSE", "CREDIT"} <= set(cols.values()):
        return cols
    return {}


def cells(line: Line, cols: dict[float, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for x, text in line:
        if x < min(cols) - 5:
            continue
        key = cols[max(left for left in cols if left <= x + 5)]
        result[key] = (result.get(key, "") + " " + text).strip()
    return result


def total_columns(text: str) -> list[str]:
    """Recognise summary labels in print order, including Banner abbreviations."""
    labels = re.findall(
        r"ATTEMPT(?:ED)?|PASSED|EARNED|GPA\s+(?:HOURS|HRS)|QUALITY\s+(?:POINTS|PTS)|GPA",
        text,
    )
    names = {
        "ATTEMPT": "attempted",
        "ATTEMPTED": "attempted",
        "PASSED": "passed",
        "EARNED": "earned",
        "QUALITY": "quality_points",
        "GPA": "gpa",
    }
    return [
        "gpa_hours" if label.startswith("GPA ") else names[label.split()[0]] for label in labels
    ]


@dataclass
class Table:
    section: str = ""
    term: str | None = None
    origin: CreditOrigin = "usc"
    cols: dict[float, str] = field(default_factory=dict)
    rows: list[CourseRecord] = field(default_factory=list)
    issues: list[ParseIssue] = field(default_factory=list)
    printed: TranscriptTotals = field(default_factory=TranscriptTotals)
    summary: list[str] = field(default_factory=list)
    continuation: bool = False
    marked: set[str] = field(default_factory=set)

    def read(self, line: Line) -> None:
        text = " ".join(word for _, word in line).upper().strip()
        can_wrap = self.continuation
        self.continuation = False
        if not text:
            return
        values = cells(line, self.cols) if self.cols else {}
        subject = values.get("SUBJECT", "").upper()
        number = values.get("COURSE", "").upper().replace(" ", "")
        if re.fullmatch("[A-Z]{2,6}", subject) and (
            re.fullmatch(NUMBER, number) or re.fullmatch(HOURS, values.get("CREDIT", ""))
        ):
            self.course(values, subject, number)
            return
        if FURNITURE.match(text):
            return
        for prefix, section in (
            ("TRANSFER CREDIT", "transfer"),
            ("INSTITUTION CREDIT", "usc"),
            ("COURSES IN PROGRESS", "progress"),
            ("TRANSCRIPT TOTALS", "totals"),
        ):
            if text.startswith(prefix):
                if section != self.section:
                    self.cols = {}
                    self.term = None
                    self.origin = "transfer" if section == "transfer" else "usc"
                self.section = section
                return
        if not self.section:
            return
        if self.section == "totals":
            if text.startswith("OVERALL"):
                nums = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]
                if self.summary and len(nums) == len(self.summary):
                    fields = dict(zip(self.summary, nums, strict=True))
                    fields.pop("passed", None)
                    self.printed = TranscriptTotals.model_validate(fields)
                elif len(nums) in (5, 6):
                    self.printed = TranscriptTotals(
                        attempted=nums[0],
                        earned=nums[-4],
                        gpa_hours=nums[-3],
                        quality_points=nums[-2],
                        gpa=nums[-1],
                    )
            elif labels := total_columns(text):
                self.summary = labels
            return
        if text.startswith(("TERM TOTAL", "CURRENT TERM", "CUMULATIVE", "ACADEMIC STANDING")):
            self.cols = {}
            return
        if (match := TERM.search(text)) and (
            not self.cols or text.startswith("TERM") or match.start() == 0
        ):
            self.term = f"{match[1].title()} {match[2]}"
            self.cols = {}
            if self.section == "transfer":
                self.origin = "exam" if EXAM.search(text) else "transfer"
            return
        if self.section == "transfer" and EXAM.search(text) and not self.cols:
            self.origin = "exam"
            return
        if cols := heading(line):
            self.cols = cols
            return
        if not self.cols:
            return
        if (
            can_wrap
            and values.keys() == {"TITLE"}
            and len(line)
            and abs(line[0][0] - next(x for x, k in self.cols.items() if k == "TITLE")) < 4
        ):
            last = self.rows[-1]
            self.rows[-1] = last.model_copy(
                update={"title": (last.title + " " + values["TITLE"])[:200]}
            )
            self.continuation = True
            return

    def course(self, values: dict[str, str], subject: str, number: str) -> None:
        if not re.fullmatch(NUMBER, number):
            self.issues.append(
                ParseIssue(
                    severity="warning",
                    code="invalid-course",
                    message="Review a course with an unreadable course number.",
                )
            )
            return
        hours = values.get("CREDIT", "")
        if not re.fullmatch(HOURS, hours):
            self.issues.append(
                ParseIssue(
                    severity="warning",
                    code="invalid-hours",
                    message="Check a course with missing or unreadable hours.",
                )
            )
            return
        grade = grades.normalize_grade(values.get("GRADE", ""))
        if not re.fullmatch(r"[A-Z]{1,3}[+-]?", grade) or self.section == "progress":
            grade = ""
        status: RecordStatus = (
            "in_progress" if self.section == "progress" else classify(grade, self.origin, self.term)
        )
        row = CourseRecord(
            id=f"r{len(self.rows) + 1}",
            code=f"{subject} {number}",
            title=values.get("TITLE", "")[:200],
            hours=float(hours),
            grade=grade or None,
            status=status,
            term=self.term,
            origin=self.origin,
            excluded_from_gpa=values.get("R", "").upper() == "E",
        )
        if status == "unresolved":
            self.issues.append(
                ParseIssue(
                    severity="warning",
                    code="unknown-grade",
                    message="Confirm this grade before counting credit.",
                    record_id=row.id,
                )
            )
        if not self.term:
            self.issues.append(
                ParseIssue(
                    severity="info",
                    code="missing-term",
                    message="Confirm the term for this course.",
                    record_id=row.id,
                )
            )
        if values.get("R", "").upper() in {"I", "E", "A"}:
            self.marked.add(row.code)
        self.rows.append(row)
        self.continuation = True


def parse_lines(lines: list[Line]) -> ParsedTranscript:
    table = Table()
    for i, line in enumerate(lines):
        # A page may start with the rest of a title. Require the next row to
        # resume the same course table before allowing a cross-page join.
        if not line and table.continuation and table.cols and i + 2 < len(lines):
            following = cells(lines[i + 2], table.cols)
            if re.fullmatch(NUMBER, following.get("COURSE", "")) and "SUBJECT" in following:
                continue
        table.read(line)
    if not table.rows and not table.issues:
        raise NotTranscript
    # Unmapped transfer placeholders can stand for unrelated courses.
    seen: set[str] = set()
    for index in reversed(range(len(table.rows))):
        row = table.rows[index]
        if row.status == "in_progress" or re.search(r"(?:(?:XX|--)[A-Z]?|TRN)$", row.code):
            continue
        if row.code in seen and row.code not in table.marked:
            table.issues.append(
                ParseIssue(
                    severity="info",
                    code="possible-repeat",
                    record_id=row.id,
                    message="Check whether both attempts can earn credit.",
                )
            )
        elif row.code in seen:
            table.rows[index] = row.model_copy(update={"superseded": True})
        if row.status == "completed":
            seen.add(row.code)
    computed = compute(table.rows)
    printed = table.printed.model_dump(exclude_none=True)
    values = computed.model_dump()
    matches = (
        all(
            printed_gpa_matches(computed, v) if k == "gpa" else abs(values[k] - v) < 0.005
            for k, v in printed.items()
        )
        if printed
        else None
    )
    if matches is False:
        table.issues.append(
            ParseIssue(
                severity="info",
                code="totals-mismatch",
                message="Printed totals differ from the calculated totals. Review your courses.",
            )
        )
    return ParsedTranscript(
        records=tuple(table.rows),
        computed=computed,
        printed=table.printed,
        totals_match=matches,
        issues=tuple(table.issues),
    )
