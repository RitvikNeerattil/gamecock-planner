"""Turn CourseLeaf requirement tables into domain requirement trees."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Literal

from bs4 import Tag
from gamecock.domain.base import HourRange, Model
from gamecock.domain.catalog import Program, ScopeRef, SharingRule, SourceRef
from gamecock.domain.grades import GRADE_POINTS, MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    Component,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
    SubjectRange,
    iter_nodes,
    referenced_courses,
)

from pipeline.discover import page_id, slug, soup, text
from pipeline.facts import GRADE, course_codes, hour_range, outcomes_in, printed_hours
from pipeline.fetch import Response

_WORDS = dict(
    zip(
        ["one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"],
        range(1, 11),
        strict=True,
    )
)
_SELECT = re.compile(
    r"^(?:select|choose|take|complete)\s+(\d+|[a-z]+)\s*(courses?|(?:credit )?hours?|credits?)?"
    r"(?:\s+from(?:\s+the following)?)?\s*:?$",
    re.I,
)
_MIN_GRADE = re.compile(
    r"(?:grade of\s+([ABCD]\+?)\s+or\s+(?:better|higher)|"
    r"([ABCD]\+?)\s+or\s+(?:better|higher)\s+(?:grade|required))",
    re.I,
)
_RANGE = re.compile(
    r"^any\s+([A-Z]{4})\s+courses?\s+(\d{3})\s+(?:or|and)\s+(?:higher|above)\b", re.I
)


class FootnoteReference(Model):
    node_id: str
    marks: tuple[str, ...]


class PublishedHours(Model):
    label: str
    hours: HourRange
    node_id: str | None = None
    component: Component | None = None
    subtotal: bool = False


class ProgramEvidence(Model):
    source: SourceRef
    footnotes: tuple[FootnoteReference, ...] = ()
    published_hours: tuple[PublishedHours, ...] = ()


@dataclass(frozen=True)
class Row:
    label: str
    detail: str = ""
    codes: tuple[str, ...] = ()
    hours: HourRange | None = None
    level: int | None = None
    alternative: bool = False
    refs: tuple[str, ...] = ()
    total: bool = False


@dataclass
class Group:
    row: Row
    entries: list[Group | Row] = field(default_factory=list)


def _label(value: str, default: str = "Published requirement") -> str:
    clean = re.sub(r"^\d+\.\s*", "", value).rstrip(" :")
    clean = re.sub(r"\s*\([^)]*(?:hours?|credits?)\)\s*", " ", clean, flags=re.I).strip()
    if len(clean) > 95 or len(clean.split()) > 14 or re.search(r"[.!?;]\s", clean):
        return default
    return clean or default


def _grade(raw: str) -> MinGrade | None:
    match = _MIN_GRADE.search(raw)
    return GRADE.validate_python((match[1] or match[2]).upper()) if match else None


def _bare_text(tag: Tag) -> str:
    for ref in tag.select("sup"):
        ref.decompose()
    return text(tag)


def _rows(table: Tag) -> Iterable[Row]:
    for tr in table.select("tr"):
        cells = tr.find_all("td", recursive=False)
        if not cells:
            continue
        classes = tr.get_attribute_list("class")
        first = cells[0]
        marked = tuple(dict.fromkeys(text(sup) for sup in tr.select("sup") if text(sup)))
        label = _bare_text(first)
        code_cell = "codecol" in first.get_attribute_list("class")
        credit = tr.select_one("td.hourscol")
        hours = hour_range(text(credit)) if credit else None
        codes = course_codes(label) if code_cell else ()
        detail = _bare_text(cells[1]) if len(cells) > 1 and cells[1] is not credit else ""
        level = None
        if "areaheader" in classes:
            level = 0
        elif "areasubheader" in classes:
            level = 1
        elif label.endswith(":") and printed_hours(label) and not codes:
            level = 2
        yield Row(
            label=label,
            detail=detail,
            codes=codes,
            hours=hours,
            level=level,
            alternative="orclass" in classes or label.casefold().startswith("or "),
            refs=marked,
            total="listsum" in classes or label.lower() == "total credit hours",
        )


def _component(label: str, default: Component) -> Component:
    lower = label.casefold()
    for needle, component in (
        ("carolina core", "carolina_core"),
        ("college requirement", "college"),
        ("program requirement", "program"),
        ("major", "major"),
        ("minor", "minor"),
        ("concentration", "major"),
    ):
        if needle in lower:
            return component  # type: ignore[return-value]
    return default


def _sections(table: Tag, title: str) -> tuple[Group, tuple[Row, ...]]:
    root = Group(Row(title, level=-1))
    stack = [root]
    totals: list[Row] = []
    for row in _rows(table):
        if row.total:
            totals.append(row)
        elif row.level is None:
            stack[-1].entries.append(row)
        else:
            while len(stack) > 1 and (stack[-1].row.level or 0) >= row.level:
                stack.pop()
            section = Group(row)
            stack[-1].entries.append(section)
            stack.append(section)
    return root, tuple(totals)


class Tree:
    def __init__(self, footnotes: dict[str, str]) -> None:
        self.footnotes = footnotes
        self.references: list[FootnoteReference] = []
        self.totals: list[PublishedHours] = []
        self.ids: dict[str, int] = {}
        self.substitution_filter: CourseFilter | None = None

    def node_id(self, label: str) -> str:
        identifier = slug(label) or "requirement"
        count = self.ids.get(identifier, 0) + 1
        self.ids[identifier] = count
        return identifier if count == 1 else f"{identifier}.{count}"

    def grade(self, row: Row) -> MinGrade | None:
        grades = [_grade(self.footnotes.get(ref, "")) for ref in row.refs]
        direct = _grade(row.detail)
        return max(
            (grade for grade in (direct, *grades) if grade),
            key=GRADE_POINTS.__getitem__,
            default=None,
        )

    def manual(self, label: str, reason: str, *, hours: HourRange | None = None) -> ManualNode:
        return ManualNode(id=self.node_id(label), label=label, reason=reason, hours=hours)

    def footnote_rules(self, row: Row, identifier: str) -> list[ManualNode]:
        if row.refs:
            self.references.append(FootnoteReference(node_id=identifier, marks=row.refs))
        return [
            self.manual("Footnote " + slug(mark), "Published footnote requires advisor review.")
            for mark in row.refs
            if not _grade(self.footnotes.get(mark, ""))
            and "overlay" not in self.footnotes.get(mark, "").casefold()
        ]

    def course_row(self, row: Row) -> RequirementNode:
        choices = tuple(
            CourseNode(
                id=self.node_id(code),
                label=code,
                course=code,
                min_grade=self.grade(row),
                co_satisfy="overlay with" in row.detail.casefold(),
            )
            for code in row.codes
        )
        label = " or ".join(row.codes)
        body: RequirementNode = (
            choices[0]
            if len(choices) == 1
            else AnyNode(
                id=self.node_id(label),
                label=label,
                children=choices,
            )
        )
        body = body.model_copy(update={"hours": row.hours})
        notes = self.footnote_rules(row, body.id)
        if notes:
            return AllNode(id=self.node_id(label), label=label, children=(body, *notes))
        return body

    def language_paths(self, raw: str, hours: HourRange | None) -> AnyNode | None:
        match = re.search(
            r"score (\w+) or better on (?:the )?foreign language placement test;? or "
            r"complete the (\d{3}) and (\d{3}) courses in (.+?);? or complete the "
            r"(\d{3}) course in another foreign language",
            raw,
            re.I,
        )
        if match is None:
            return None
        subjects = tuple(re.findall(r"\b[A-Z]{4}\b", match[4]))
        if not subjects:
            return None
        paths: list[RequirementNode] = [
            AttestNode(
                id=self.node_id("language-placement"),
                label="Language placement",
                prompt=f"Did you score at least {match[1]} on the foreign language placement test?",
            )
        ]
        for subject in subjects:
            courses = tuple(
                CourseNode(
                    id=self.node_id(f"{subject} {number}"),
                    label=f"{subject} {number}",
                    course=f"{subject} {number}",
                )
                for number in match.group(2, 3)
            )
            paths.append(
                AllNode(
                    id=self.node_id(f"{subject} sequence"),
                    label=f"{subject} sequence",
                    children=courses,
                )
            )
        level = int(match[5])
        paths.append(
            CountNode(
                id=self.node_id("other-language"),
                label="Another language",
                n=1,
                filter=CourseFilter(
                    ranges=(SubjectRange(min_number=level, max_number=level),),
                    outcomes=("GFL",),
                    match="all",
                    exclude_ranges=tuple(
                        SubjectRange(
                            subject=s,
                            min_number=level,
                            max_number=level,
                        )
                        for s in subjects
                    ),
                ),
            )
        )
        return AnyNode(
            id=self.node_id("foreign-language-path"),
            label="Foreign language pathway",
            hours=hours,
            children=tuple(paths),
        )

    def note_row(self, row: Row, component: Component) -> RequirementNode | None:
        label, hours = row.label, row.hours
        lower = label.casefold()
        outcome = outcomes_in(label)
        if not label or re.fullmatch(
            r"take all of the following:?|no college-required courses.+|"
            r"some of these options may have additional prerequisites\.?",
            lower,
        ):
            return None
        if (selected := _RANGE.match(label)) and hours is not None:
            return CreditsNode(
                id=self.node_id("subject-electives"),
                label="Subject electives",
                hours=hours,
                required_hours=hours.min,
                filter=CourseFilter(
                    ranges=(
                        SubjectRange(
                            subject=selected[1].upper(),
                            min_number=int(selected[2]),
                        ),
                    )
                ),
            )
        if outcome and hours is not None and hours.min > 0:
            course_hours = re.search(r"\b(\d+)[- ]credit", label, re.I)
            if course_hours and ("laboratory" in lower or "cc-sci" in lower):
                credits = int(course_hours[1])
                if hours.min == hours.max and hours.min % credits == 0:
                    return CountNode(
                        id=self.node_id("lab-science"),
                        label="Laboratory science",
                        n=int(hours.min / credits),
                        hours=hours,
                        filter=CourseFilter(
                            outcomes=outcome,
                            bundle_companions=True,
                            course_hours=HourRange(min=credits, max=credits),
                        ),
                    )
            return CreditsNode(
                id=self.node_id("core-" + outcome[0]),
                label="Core " + outcome[0],
                hours=hours,
                required_hours=hours.min,
                filter=CourseFilter(outcomes=outcome),
            )
        if hours is not None and "any course in the university" in lower:
            return CreditsNode(
                id=self.node_id("free-electives"),
                label="Free electives",
                hours=hours,
                required_hours=hours.min,
                component="elective",
                fill_to_total=True,
                filter=CourseFilter(ranges=(SubjectRange(),)),
            )
        if component == "carolina_core" and outcome == ("GFL",) and hours and hours.min == 0:
            reason = "Placement-dependent language credit requires advisor review."
        else:
            reason = "Published selection or condition requires advisor review."
        return self.manual("Catalog rule", reason, hours=hours)

    def selection(
        self, parent: Row, row: Row, nodes: list[RequirementNode], instructions: list[Row]
    ) -> RequirementNode:
        match = _SELECT.fullmatch(row.label)
        if match is None:
            raise ValueError(f"Expected selection row, got {row.label!r}")
        quantity = int(match[1]) if match[1].isdigit() else _WORDS.get(match[1].lower(), 0)
        measure = (match[2] or "courses").casefold()
        conditioned = [r for r in instructions if "not taken as" in r.label.casefold()]
        choices = {code for child in nodes for code in referenced_courses(child)}
        choices.update(code for item in conditioned for code in course_codes(item.label))
        title = "Elective options" if "elective" in parent.label.casefold() else "Course options"
        hours = row.hours or parent.hours or printed_hours(parent.label)
        simple = all(
            isinstance(node, CourseNode | AnyNode)
            and all(
                isinstance(leaf, AllNode | AnyNode | CourseNode)
                and leaf.min_grade is None
                and not leaf.co_satisfy
                for leaf in iter_nodes(node)
            )
            for node in nodes
        )
        if quantity and choices and simple and not measure.startswith("course"):
            selector = CourseFilter(courses=tuple(sorted(choices)))
            return CreditsNode(
                id=self.node_id(title),
                label=title,
                required_hours=quantity,
                hours=hours,
                filter=selector,
            )
        if conditioned and simple:
            self.substitution_filter = CourseFilter(courses=tuple(sorted(choices)))
            for rule in conditioned:
                for option in re.split(r"\s*(?:,|\bor\b)\s*", rule.label, flags=re.I):
                    codes = course_codes(option)
                    if codes:
                        nodes.append(self.course_row(Row(label=" or ".join(codes), codes=codes)))
            by_options: dict[frozenset[str], RequirementNode] = {}
            for node in nodes:
                by_options.setdefault(frozenset(referenced_courses(node)), node)
            nodes = list(by_options.values())
        if (
            measure.startswith("course")
            and 0 < quantity <= len(nodes)
            and (not instructions or simple)
        ):
            return AnyNode(
                id=self.node_id(title),
                label=title,
                n=quantity,
                hours=hours,
                children=tuple(nodes),
                note="Count only courses unused in the core." if conditioned else None,
            )
        return self.manual(title, "Choice count or filters require advisor review.", hours=hours)

    def children(self, group: Group, component: Component) -> list[RequirementNode]:
        children: list[RequirementNode] = []
        selection: Row | None = None
        choices: list[RequirementNode] = []
        instructions: list[Row] = []
        language: AnyNode | None = None
        for entry in group.entries:
            if isinstance(entry, Group):
                if selection:
                    children.append(self.selection(group.row, selection, choices, instructions))
                    selection, choices, instructions = None, [], []
                if child := self.group(entry, component):
                    children.append(child)
                continue
            if _SELECT.fullmatch(entry.label):
                if selection:
                    children.append(self.selection(group.row, selection, choices, instructions))
                selection, choices, instructions = entry, [], []
                continue
            target = choices if selection else children
            if entry.codes:
                child = self.course_row(entry)
                if entry.alternative:
                    if not target:
                        target.append(
                            self.manual("Course alternative", "Alternative has no base row.")
                        )
                    if target:
                        base = target.pop()
                        if isinstance(base, AnyNode) and base.id.startswith("choose-course"):
                            child = base.model_copy(update={"children": (*base.children, child)})
                        else:
                            child = AnyNode(
                                id=self.node_id("choose-course"),
                                label="Choose a course",
                                children=(base, child),
                            )
                target.append(child)
            elif selection and "not taken as" in entry.label.casefold():
                instructions.append(entry)
            elif component == "carolina_core" and (path := self.language_paths(entry.label, None)):
                language = path
            elif language and outcomes_in(entry.label) == ("GFL",):
                target.append(language.model_copy(update={"hours": entry.hours}))
                language = None
            elif parsed := self.note_row(entry, component):
                target.append(parsed)
        if selection:
            children.append(self.selection(group.row, selection, choices, instructions))
        if language:
            children.append(language)
        return children

    def group(self, group: Group, default: Component) -> RequirementNode | None:
        row = group.row
        component = _component(row.label, default) if (row.level or 0) <= 0 else default
        hours = row.hours or printed_hours(row.label)
        label = _label(row.label)
        children = self.children(group, component)
        if not children and hours is not None and hours.max == 0:
            return None
        identifier = self.node_id(label)
        children.extend(self.footnote_rules(row, identifier))
        children = self.concentrations(group, children)
        if not children:
            children.append(self.manual("Catalog rule", "Empty published requirement block."))
        return AllNode(
            id=identifier,
            label=label,
            children=tuple(children),
            hours=hours,
            component=component,
            min_grade=self.grade(row),
            optional="optional" in row.label.casefold(),
        )

    def concentrations(
        self, group: Group, children: list[RequirementNode]
    ) -> list[RequirementNode]:
        options = [node for node in children if "concentration" in node.label.casefold()]
        electives = [node for node in children if "major elective" in node.label.casefold()]
        if not options or len(electives) != 1:
            return children
        elective = electives[0]
        explicit_swap = any(
            "in place of" in row.label.casefold()
            for block in group.entries
            if isinstance(block, Group) and "major elective" in block.row.label.casefold()
            for row in block.entries
            if isinstance(row, Row)
        )
        if not explicit_swap:
            return children
        choice = AnyNode(
            id=self.node_id("major-electives-or-concentration"),
            label="Major electives or concentration",
            children=(elective, *(node.model_copy(update={"optional": False}) for node in options)),
        )
        return [choice if node is elective else node for node in children if node not in options]


def _policies(
    paragraphs: list[str], source: SourceRef
) -> tuple[tuple[SharingRule, ...], tuple[str, ...]]:
    sharing: set[Component] = set()
    excluded: set[str] = set()
    for paragraph in paragraphs:
        lower = paragraph.casefold()
        if lower.startswith(("no course may be applied to both", "no course used to satisfy")):
            if "carolina core" in lower:
                sharing.add("carolina_core")
            if re.search(r"\bmajor\b", lower):
                sharing.add("major")
            if "additional minor" in lower or "other minor" in lower:
                sharing.add("minor")
        if match := re.search(
            r"may not be taken by a student completing the (.+)", paragraph, re.I
        ):
            for name in re.split(r"\s+or\s+", match[1]):
                normalized = re.sub(r"\b(?:[A-Z]\.){2,}", lambda m: m[0].replace(".", ""), name)
                excluded.add(slug(normalized.removeprefix("the ")))
    rules = tuple(
        SharingRule(
            a=ScopeRef(component="minor"),
            b=ScopeRef(component=component, where="others"),
            note="Published minor course-sharing restriction.",
            source_id=source.id,
        )
        for component in sorted(sharing)
    )
    return rules, tuple(sorted(excluded))


def _replace_minor_core(tree: Tree, root: RequirementNode) -> RequirementNode:
    if not isinstance(root, AllNode) or "minor core" not in root.label.casefold():
        return root
    selector = tree.substitution_filter
    if selector is None:
        return root
    alternatives: list[RequirementNode] = []
    for child in root.children:
        if not tuple(referenced_courses(child)):
            alternatives.append(child)
            continue
        substitutes = CountNode(
            id=tree.node_id("minor-core-substitution"),
            label="Minor elective substitution",
            n=1,
            filter=selector,
            fallback=True,
            note="Available when the minor core course conflicts.",
        )
        alternatives.append(
            AnyNode(
                id=tree.node_id("minor-core-choice"),
                label="Minor core course",
                children=(child, substitutes),
            )
        )
    return root.model_copy(update={"children": tuple(alternatives)})


def parse_program(
    response: Response,
    *,
    year: str,
    founding: tuple[str, ...] = (),
    founding_source: SourceRef | None = None,
    integrative: tuple[str, ...] = (),
    integrative_source: SourceRef | None = None,
) -> tuple[Program, ProgramEvidence]:
    page = soup(response)
    title_tag = page.select_one("h1.page-title, main h1")
    container = page.select_one("#requirementstextcontainer") or page.select_one("#textcontainer")
    if title_tag is None or container is None:
        raise ValueError(f"Missing program heading or requirements: {response.url}")
    title = text(title_tag)
    kind: Literal["major", "minor"] = "minor" if re.search(r"\bminor\b", title, re.I) else "major"
    component: Component = kind
    degree = title.rsplit(",", 1)[-1].strip() if kind == "major" and "," in title else None
    crumbs = page.select("#breadcrumb a, .breadcrumbs a")
    college = text(crumbs[2]) if len(crumbs) > 2 else "University of South Carolina"
    source = response.source()
    sources = [source]
    headings = container.select("h2, h3, h4")
    total = next(
        (
            hours
            for heading in headings
            if "requirements" in text(heading).casefold()
            and (hours := printed_hours(text(heading)))
        ),
        None,
    )
    if total is None:
        raise ValueError(f"Missing published program total: {response.url}")
    footnotes = {
        text(mark): text(body)
        for mark in container.select("dl.sc_footnotes dt")
        if (body := mark.find_next_sibling("dd")) is not None
    }
    tree = Tree(footnotes)
    prerequisites: RequirementNode | None = None
    roots: list[RequirementNode] = []
    paragraphs = [text(p) for p in container.find_all("p", recursive=False)]
    sharing, excluded = _policies(paragraphs, source) if kind == "minor" else ((), ())
    grade = next(
        (grade for paragraph in paragraphs if (grade := _grade(paragraph)) is not None), None
    )
    for table in container.select("table.sc_courselist"):
        heading = table.find_previous(["h2", "h3", "h4"])
        name = text(heading) if heading else "Requirements"
        root, totals = _sections(table, name)
        if re.match(r"^prerequisites?\b", name, re.I):
            node = tree.group(root, component)
            if node:
                prerequisites = node.model_copy(
                    update={"source_ids": (source.id,), "component": None}
                )
            tree.totals.extend(
                PublishedHours(
                    label="Prerequisite subtotal",
                    hours=row.hours,
                    node_id=node.id if node else None,
                    subtotal=True,
                )
                for row in totals
                if row.hours is not None
            )
            continue
        nodes: list[RequirementNode] = []
        if all(isinstance(entry, Group) for entry in root.entries):
            nodes.extend(
                node
                for entry in root.entries
                if isinstance(entry, Group) and (node := tree.group(entry, component)) is not None
            )
        elif node := tree.group(root, component):
            nodes.append(node)
        if kind == "minor" and grade is not None:
            nodes = [
                node.model_copy(update={"min_grade": node.min_grade or grade}) for node in nodes
            ]
        roots.extend(nodes)
        tree.totals.extend(
            PublishedHours(label="Requirement subtotal", hours=row.hours, subtotal=True)
            for row in totals
            if row.hours is not None
        )
    if any(
        "minor elective course may be substituted" in paragraph.casefold()
        for paragraph in paragraphs
    ):
        roots = [_replace_minor_core(tree, node) for node in roots]
    if any(
        "may petition" in paragraph.casefold() and "substitute" in paragraph.casefold()
        for paragraph in paragraphs
    ):
        roots.append(
            tree.manual(
                "Petition for substitution", "An advisor must approve substitutions."
            ).model_copy(update={"component": component, "optional": True})
        )
    for table_row in container.select("table.tbl_summary tr"):
        cells = table_row.find_all("td", recursive=False)
        if len(cells) == 2 and (hours := hour_range(text(cells[1]))) is not None:
            label = _label(text(cells[0]))
            tree.totals.append(
                PublishedHours(label=label, hours=hours, component=_component(label, component))
            )
    if (
        founding
        and founding_source
        and any("founding documents" in text(h).casefold() for h in headings)
    ):
        sources.append(founding_source)
        roots.append(
            CreditsNode(
                id=tree.node_id("founding-documents"),
                label="Founding Documents",
                component="program",
                required_hours=3,
                co_satisfy=True,
                source_ids=(source.id, founding_source.id),
                filter=CourseFilter(courses=founding),
            )
        )
    if integrative and integrative_source and kind == "major":
        sources.append(integrative_source)
        roots.append(
            CountNode(
                id=tree.node_id("integrative-course"),
                label="Integrative course",
                component="major",
                n=1,
                co_satisfy=True,
                source_ids=(integrative_source.id,),
                filter=CourseFilter(courses=integrative),
            )
        )
    if not roots:
        roots.append(
            tree.manual("Program rules", "This program has no structured course table.").model_copy(
                update={"component": component}
            )
        )
    program = Program(
        id=page_id(response.url),
        year=year,
        kind=kind,
        title=title,
        degree=degree,
        college=college,
        total_hours=total,
        prerequisites=prerequisites,
        requirements=tuple(
            node if node.source_ids else node.model_copy(update={"source_ids": (source.id,)})
            for node in roots
        ),
        sharing=sharing,
        excluded_with=excluded,
        sources=tuple({entry.id: entry for entry in sources}.values()),
        trust="ingested",
    )
    return program, ProgramEvidence(
        source=source, footnotes=tuple(tree.references), published_hours=tuple(tree.totals)
    )
