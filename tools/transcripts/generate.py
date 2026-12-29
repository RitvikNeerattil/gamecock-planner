"""Synthetic Banner-like fixtures. No input data or network access required."""

import argparse
import random
from collections.abc import Iterable
from io import BytesIO
from pathlib import Path
from textwrap import wrap

from reportlab.pdfgen.canvas import Canvas

from gamecock.domain.student import CourseRecord, ParsedTranscript, ParseIssue, TranscriptTotals

type Line = str | dict[int, str] | None


def draw(lines: Iterable[Line], font: str = "Helvetica", spacing: int = 14) -> bytes:
    """Render headings, {x: text} rows and explicit page breaks (None)."""
    out = BytesIO()
    pdf = Canvas(out, pagesize=(612, 792), invariant=1)
    y = 754
    for line in lines:
        if line is None or y < 36:
            pdf.showPage()
            y = 754
        if line is None:
            continue
        pdf.setFont(font, 9)
        for x, value in ({28: line} if isinstance(line, str) else line).items():
            pdf.drawString(x, y, value)
        y -= spacing
    pdf.save()
    return out.getvalue()


IDENTITY = ("Example McFictional", "FAKE000000", "02/31/2002", "000 Imaginary Lane")
HEADER = [
    "Unofficial Transcript - Not Official",
    f"Name: {IDENTITY[0]}   Student ID: {IDENTITY[1]}",
    f"Birth Date: {IDENTITY[2]}   Address: {IDENTITY[3]}",
    "Program: Sample BS    College: Fiction    Major: Imaginary Sciences",
]
SCENARIOS = (
    "plain",
    "ap",
    "transfer",
    "progress",
    "repeats",
    "grades",
    "spring2020",
    "wrapped",
    "many",
    "summer",
    "schools",
    "zero",
    "titles",
    "placeholders",
    "topics",
)
FACTORS = {
    "A": 4,
    "B+": 3.5,
    "B": 3,
    "C+": 2.5,
    "C": 2,
    "D+": 1.5,
    "D": 1,
    "F": 0,
    "WF": 0,
}


def totals(rows: list[CourseRecord]) -> TranscriptTotals:
    attempted = earned = gpa_hours = points = 0.0
    for row in rows:
        if row.grade is None:
            continue
        if row.grade not in {"AUD", "W", "I", "NR"}:
            attempted += row.hours
        if row.status == "completed" and not row.superseded:
            earned += row.hours
        if row.grade in FACTORS and not row.excluded_from_gpa:
            gpa_hours += row.hours
            points += row.hours * FACTORS[row.grade]
    return TranscriptTotals(
        attempted=attempted,
        earned=earned,
        gpa_hours=gpa_hours,
        quality_points=points,
        gpa=round(points / gpa_hours, 2) if gpa_hours else None,
    )


def summary(label: str, rows: list[CourseRecord]) -> Line:
    t = totals(rows)
    return {
        28: label,
        160: f"{t.attempted:.2f}",
        230: f"{t.earned:.2f}",
        295: f"{t.earned:.2f}",
        360: f"{t.gpa_hours:.2f}",
        435: f"{t.quality_points:.2f}",
        525: f"{t.gpa or 0:.2f}",
    }


SUMMARY = {
    160: "Attempt Hours",
    230: "Passed Hrs",
    295: "Earned Hrs",
    360: "GPA Hours",
    435: "Quality Points",
    525: "GPA",
}


def generate(
    seed: int, scenario: str | None = None, layout: int | None = None
) -> tuple[bytes, ParsedTranscript]:
    scenario = scenario or SCENARIOS[seed % len(SCENARIOS)]
    if scenario not in SCENARIOS:
        raise ValueError("Unknown scenario")
    variant = seed // len(SCENARIOS) % 8 if layout is None else layout
    rng = random.Random(seed)  # noqa: S311 - reproducible fixtures
    lines: list[Line] = list(HEADER)
    rows: list[CourseRecord] = []
    institution: list[CourseRecord] = []
    transfers: list[CourseRecord] = []

    def new_page() -> None:
        lines.extend(["End of Page", None])
        if variant & 2:
            lines.extend(HEADER)

    def block(term: str, courses: list[tuple[str, str, str]], school: str = "") -> None:
        progress = not courses[0][2]
        lines.append(f"{term}: {school}" if school else f"Term: {term}")
        if not school and not progress:
            lines.append("Academic Standing: Good")
        fields = {"Subject": 28, "Course": 78, "Title": 212, "Credit Hours": 414}
        if not school:
            fields.update(Campus=119, Level=165)
        if not progress:
            fields.update({"Grade": 375, "Quality Points": 479, "R": 576})
            if variant & 1:
                fields.update({"Grade": 479, "Quality Points": 347, "Credit Hours": 418})
        if variant & 4:
            fields.update(Subject=78, Course=28)
        header = {x: k for k, x in fields.items()}
        lines.append(header)
        current = []
        for i, (code, title, grade) in enumerate(courses):
            if variant & 4 and i == len(courses) // 2 and i:
                new_page()
                lines.append(header)
            hours = 1 if code.endswith("L") else 3
            repeated = scenario == "repeats" and term == "Fall 2023"
            forgiven = repeated and i == 0
            status = "completed"
            if progress:
                status = "in_progress"
            elif grade == "W":
                status = "withdrawn"
            elif grade in {"WF", "F", "U", "I", "AUD", "NR"}:
                status = "no_credit"
            row = CourseRecord(
                id=f"r{len(rows) + 1}",
                code=code,
                title=title,
                grade=grade or None,
                hours=hours,
                term=term,
                status=status,
                origin="exam"
                if school == "Advanced Placement"
                else "transfer"
                if school
                else "usc",
                superseded=repeated,
                excluded_from_gpa=forgiven,
            )
            rows.append(row)
            current.append(row)
            parts = wrap(title, 23)
            subject, number = code.split()
            values = {
                "Subject": subject,
                "Course": number,
                "Campus": "Main",
                "Level": "UG",
                "Title": parts[0],
                "Grade": grade,
                "Credit Hours": f"{hours:.3f}",
                "Quality Points": f"{hours * FACTORS.get(grade, 0):.2f}",
                "R": "E" if forgiven else "A" if repeated else "I" if scenario == "repeats" else "",
            }
            lines.append({x: values[k] for k, x in fields.items()})
            lines.extend({fields["Title"]: s} for s in parts[1:])
        if progress:
            return
        (transfers if school else institution).extend(current)
        lines.extend(["Term Totals", SUMMARY, summary("Current Term", current)])
        if not school:
            lines.append(summary("Cumulative", institution))

    if scenario == "placeholders":
        lines.append("TRANSFER CREDIT ACCEPTED BY INSTITUTION")
        block(
            "Fall 2022",
            [("CHEM 1XXL", "Lab Elective", "T"), ("HIST 2--", "History Elective", "TR")],
            "Imaginary College",
        )
    if scenario in {"ap", "transfer", "schools", "zero"}:
        lines.append("TRANSFER CREDIT ACCEPTED BY INSTITUTION")
        block(
            "Spring 2019",
            [
                ("MATH 141", "Calculus", "T"),
                ("MATH 1XX", "Math Topics", "CR"),
                ("ELEC TRN", "Elective", "TR"),
            ],
            "Advanced Placement" if scenario == "ap" else "Imaginary College",
        )
        if scenario == "schools":
            block(
                "Summer 2019",
                [("BIOL 101", "Biology", "TA"), ("ENGL 101", "Writing", "TB+")],
                "Example University",
            )
    if scenario != "zero":
        lines.append("INSTITUTION CREDIT")
        if scenario == "repeats":
            block(
                "Fall 2023",
                [("CSCE 145", "Programming", "D"), ("ENGL 102", "Composition", "C")],
            )
            block(
                "Spring 2024",
                [("CSCE 145", "Programming", "A"), ("ENGL 102", "Composition", "B")],
            )
        elif scenario == "titles":
            block(
                "Fall 2024",
                [
                    ("ARTS 210", "Web Page Design", "A"),
                    ("HIST 310", "Unofficial Histories", "B"),
                    ("CSCE 220", "Advanced Methods for Program Design", "B+"),
                    ("EDUC 410", "Field Experience in Student Teaching", "A"),
                ],
            )
        elif scenario == "topics":
            block("Fall 2023", [("HIST 490", "Topics in Architecture", "A")])
            block("Spring 2024", [("HIST 490", "Topics in Music", "B")])
        elif scenario == "spring2020":
            block(
                "Spring 2020",
                [("STAT 201", "Statistics", "SC"), ("ARTS 101", "Drawing", "S+")],
            )
        elif scenario == "grades":
            block(
                "Fall 2024",
                [
                    (f"HIST {201 + i}", "History", g)
                    for i, g in enumerate(("W", "WF", "F", "I", "S", "U", "AUD", "NR"))
                ],
            )
        else:
            for n in range(8 if scenario == "many" else 1):
                if n:
                    new_page()
                title = (
                    "Introduction to Chemical Analysis and Experimental Laboratory Methods"
                    if scenario == "wrapped"
                    else "Chemistry Lab"
                )
                block(
                    f"{'Summer' if scenario == 'summer' else 'Fall'} {2024 + n}",
                    [
                        (f"CHEM {111 + n}L", title, rng.choice(list(FACTORS))),
                        (
                            f"CSCE {145 + n}",
                            "Algorithmic Design",
                            rng.choice(list(FACTORS)),
                        ),
                        (f"STAT {201 + n}", "Statistics", "B+"),
                    ],
                )
    lines.extend(
        [
            "TRANSCRIPT TOTALS",
            SUMMARY,
            summary("Total Institution", institution),
            summary("Total Transfer", transfers),
            summary("Overall", rows),
        ]
    )
    if scenario == "progress":
        lines.append("COURSES IN PROGRESS")
        block(
            "Spring 2025",
            [("CSCE 146", "Algorithms", ""), ("MATH 142", "Calculus II", "")],
        )
    expected = totals(rows)
    return draw(
        lines, ("Helvetica", "Times-Roman")[variant % 2], 12 + variant % 4
    ), ParsedTranscript(
        records=tuple(rows),
        printed=expected.model_copy(update={"gpa": expected.gpa or 0.0}),
        computed=expected,
        totals_match=True,
        issues=(
            ParseIssue(
                code="possible-repeat",
                severity="info",
                record_id="r1",
                message="Check whether both attempts can earn credit.",
            ),
        )
        if scenario == "topics"
        else (),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("prefix", type=Path)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--scenario", choices=SCENARIOS)
    parser.add_argument("--layout", type=int, choices=range(8))
    args = parser.parse_args()
    data, truth = generate(args.seed, args.scenario, args.layout)
    args.prefix.with_suffix(".pdf").write_bytes(data)
    args.prefix.with_suffix(".json").write_text(truth.model_dump_json(indent=2), encoding="utf8")
