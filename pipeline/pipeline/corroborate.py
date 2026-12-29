"""Read configured official corroborating PDFs by table or slide anchors."""

from __future__ import annotations

import re
import tomllib
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path

import pdfplumber
from gamecock.domain.base import CatalogYear, CourseCode, Model, Slug
from gamecock.domain.catalog import Discrepancy, Program, SourceRef
from gamecock.domain.prerequisites import iter_prereq_courses
from gamecock.domain.requirements import AllNode, AnyNode, CourseNode, RequirementNode
from pydantic import Field, HttpUrl, TypeAdapter

from pipeline.crosscheck import discrepancy, explicit_courses
from pipeline.fetch import Fetcher
from pipeline.prerequisites import parse_prerequisite


class CorroborationSpec(Model):
    year: CatalogYear
    program: Slug
    url: HttpUrl
    first_page: int = Field(ge=1)
    last_page: int = Field(ge=1)
    anchor: str
    start: str | None = None
    end: str
    sections: tuple[str, ...] = ()
    prerequisites: bool = False


class Corroboration(Model):
    source: SourceRef
    courses: tuple[CourseCode, ...]


def read_corroborations(path: Path) -> tuple[CorroborationSpec, ...]:
    if not path.exists():
        return ()
    with path.open("rb") as file:
        return TypeAdapter(tuple[CorroborationSpec, ...]).validate_python(
            tomllib.load(file).get("corroboration", [])
        )


def _selected_titles(node: RequirementNode, labels: tuple[str, ...]) -> Iterator[RequirementNode]:
    if not labels or node.label in labels:
        yield node
    elif isinstance(node, AllNode | AnyNode):
        for child in node.children:
            yield from _selected_titles(child, labels)


def corroborate(
    program: Program,
    spec: CorroborationSpec,
    fetcher: Fetcher,
) -> tuple[Program, Corroboration, tuple[Discrepancy, ...]]:
    response = fetcher.fetch(str(spec.url))
    with pdfplumber.open(BytesIO(response.body)) as pdf:
        if not 1 <= spec.first_page <= spec.last_page <= len(pdf.pages):
            raise ValueError(f"Corroboration PDF page range has changed: {response.url}")
        section = "\n".join(
            page.extract_text() or "" for page in pdf.pages[spec.first_page - 1 : spec.last_page]
        )
    _, anchor, section = section.partition(spec.anchor)
    if spec.start:
        _, start, section = section.partition(spec.start)
    else:
        start = anchor
    section, end, _ = section.partition(spec.end)
    if not (anchor and start and end):
        raise ValueError(f"Missing corroboration section markers: {response.url}")
    pdf_courses: set[str] = set()
    for line in section.splitlines():
        # PDF slides use shorthand alternatives; expand shared subjects and numbers.
        line = re.sub(r"\b([A-Z]{4})/([A-Z]{4})\s+(\d{3}[A-Z]*)", r"\1 \3 or \2 \3", line)
        line = re.sub(r"^\s*(?:[•●]|or\b)\s*", "", line)
        numbers = re.match(
            r"^([A-Z]{4}\s+\d{3}[A-Z]{0,2}(?:\s+or\s+(?:[A-Z]{4}\s+)?"
            r"\d{3}[A-Z]{0,2})*)\b",
            line,
        )
        if numbers:
            pdf_courses.update(
                item.course for item in iter_prereq_courses(parse_prerequisite(numbers[1]))
            )
    if not pdf_courses:
        raise ValueError(f"No course codes in the configured corroboration section: {response.url}")
    roots = list(program.requirements)
    candidate_roots = [node for root in roots for node in _selected_titles(root, spec.sections)]
    if spec.prerequisites and program.prerequisites:
        candidate_roots.append(program.prerequisites)
    expected = {code for root in candidate_roots for code, _, _ in explicit_courses(root)}
    source = response.source(kind="department_page")
    evidence = Corroboration(source=source, courses=tuple(sorted(pdf_courses)))
    findings: list[Discrepancy] = []
    for label, difference in (
        ("only in the bulletin", expected - pdf_courses),
        ("only in the corroborating PDF", pdf_courses - expected),
    ):
        if difference:
            findings.append(
                discrepancy(
                    program,
                    "course",
                    "corroboration:" + label,
                    f"Courses {label}: {', '.join(sorted(difference))}.",
                    program.sources[0],
                    source,
                )
            )
    identifiers = {node.id for node in candidate_roots}

    def cite(node: RequirementNode, *, selected: bool = False) -> RequirementNode:
        selected |= node.id in identifiers
        if isinstance(node, AllNode | AnyNode):
            return node.model_copy(
                update={
                    "children": tuple(cite(child, selected=selected) for child in node.children)
                }
            )
        if (
            selected
            and isinstance(node, CourseNode)
            and node.course in pdf_courses
            and not node.fallback
        ):
            return node.model_copy(update={"source_ids": (program.sources[0].id, source.id)})
        return node

    program = program.model_copy(
        update={
            "sources": (*program.sources, source),
            "requirements": tuple(cite(node) for node in roots),
            "prerequisites": cite(program.prerequisites) if program.prerequisites else None,
        }
    )
    return Program.model_validate(program.model_dump()), evidence, tuple(findings)
