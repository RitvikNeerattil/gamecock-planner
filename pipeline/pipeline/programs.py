"""Read a bulletin program page into a program record."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Literal

from bs4 import Tag
from gamecock.domain.base import HourRange, Model, number_of, subject_of
from gamecock.domain.catalog import Program, ScopeRef, SharingRule, SourceRef
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    Component,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    RequirementNode,
    referenced_courses,
)

from pipeline.discover import page_id, slug, soup, text
from pipeline.facts import hour_range, mentioned_courses, printed_hours
from pipeline.fetch import Response
from pipeline.pages import BACKGROUND, Group, Row, footnotes, read_sections
from pipeline.phrases import Placement, Reference, sentences
from pipeline.tree import (
    HISTORY_PATH,
    FootnoteReference,
    Notes,
    PublishedHours,
    Tree,
    component_of,
    grade_rule,
    short_label,
    strictest,
)

_PREREQUISITE = re.compile(r"^(?:required\s+)?prerequisites?\b", re.I)


class ProgramEvidence(Model):
    source: SourceRef
    footnotes: tuple[FootnoteReference, ...] = ()
    published_hours: tuple[PublishedHours, ...] = ()
    advice_set_aside: int = 0
    """Printed sentences read as advice or background, which add no requirement."""
    integrative: tuple[str, ...] = ()
    """Courses the page itself lists for the Carolina Core integrative requirement."""
    part_grades: tuple[tuple[str, str, MinGrade], ...] = ()
    """A part of the program with a higher grade in a footnote, its courses and that grade."""


def _excluded_with(paragraphs: list[str]) -> tuple[str, ...]:
    excluded: set[str] = set()
    for paragraph in paragraphs:
        if match := re.search(
            r"may not be taken by a student completing the (.+)", paragraph, re.I
        ):
            for name in re.split(r"\s+or\s+", match[1]):
                normalized = re.sub(r"\b(?:[A-Z]\.){2,}", lambda m: m[0].replace(".", ""), name)
                excluded.add(slug(normalized.removeprefix("the ")))
    return tuple(sorted(excluded))


def _sharing(
    components: set[Component], kind: Literal["major", "minor"], source: SourceRef
) -> tuple[SharingRule, ...]:
    """A minor page names the other blocks, and a major page names its own."""
    minor = ScopeRef(component="minor", where="this" if kind == "minor" else "others")
    rules = []
    for component in sorted(components):
        other = ScopeRef(component=component, where="others" if kind == "minor" else "this")
        first, second = (minor, other) if kind == "minor" else (other, minor)
        rules.append(
            SharingRule(
                a=first,
                b=second,
                note="Published minor course-sharing restriction.",
                source_id=source.id,
            )
        )
    return tuple(rules)


def _without(node: RequirementNode, codes: tuple[str, ...]) -> RequirementNode:
    """The same rule, but its ranges no longer accept these courses."""
    if isinstance(node, AllNode | AnyNode):
        children = tuple(_without(child, codes) for child in node.children)
        return node.model_copy(update={"children": children})
    if isinstance(node, CountNode | CreditsNode) and node.filter.ranges:
        left_out = tuple(sorted({*node.filter.exclude_courses, *codes}))
        limited = node.filter.model_copy(update={"exclude_courses": left_out})
        return node.model_copy(update={"filter": limited})
    return node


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


def _after_placement(tree: Tree, nodes: tuple[RequirementNode, ...]) -> tuple[RequirementNode, ...]:
    """Offer the published replacement beside the courses a student may have placed out of.
    It stands in the block whose note prints it. Where that block does not list the courses
    one by one, the note stays an item for an advisor."""
    nodes = tuple(
        node.model_copy(update={"children": _after_placement(tree, node.children)})
        if isinstance(node, AllNode | AnyNode)
        else node
        for node in nodes
    )
    for note in nodes:
        if swap := tree.placements.get(note.id):
            others = tuple(node for node in nodes if node is not note)
            nodes = _replace_placed(tree, others, swap) or nodes
    return nodes


def _replace_placed(
    tree: Tree, nodes: tuple[RequirementNode, ...], swap: Placement
) -> tuple[RequirementNode, ...] | None:
    courses = tuple(
        node
        for node in nodes
        if isinstance(node, CourseNode)
        and subject_of(node.course) == swap.subject
        and swap.numbers[0] <= (number_of(node.course) or 0) <= swap.numbers[1]
    )
    if not courses:
        for index, node in enumerate(nodes):
            if isinstance(node, AllNode) and (inside := _replace_placed(tree, node.children, swap)):
                changed = node.model_copy(update={"children": inside})
                return (*nodes[:index], changed, *nodes[index + 1 :])
        return None
    known = [tree.reference.hours.get(node.course) for node in courses]
    if swap.hours and swap.hours != sum(hours.min if hours else 0 for hours in known):
        return None
    names = " and ".join(node.label for node in courses)
    label = "Higher courses after placement"
    identifier = tree.node_id("after-placement")
    higher: RequirementNode = CountNode(
        id=identifier, label=label, n=len(courses), filter=swap.instead
    )
    if swap.hours:
        higher = CreditsNode(
            id=identifier,
            label=label,
            required_hours=swap.hours,
            filter=swap.instead,
        )
    # Only the student knows the result of the test, so the courses alone are not enough.
    placed = AttestNode(
        id=tree.node_id("placed-out"),
        label=f"Placed out of {names}",
        prompt=f"Did you place out of {names}? Then you take other {swap.subject} courses instead.",
    )
    confirm = [placed]
    if not swap.hours:
        # The level is a result of the test too, and the list of higher courses starts below it
        # for some students.
        confirm.append(
            AttestNode(
                id=tree.node_id("at-placement-level"),
                label="Course at your placement level",
                prompt=f"Is the {swap.subject} course you take instead at the level you placed "
                "into, or above it?",
            )
        )
    choice = AnyNode(
        id=tree.node_id("placement"),
        label=names,
        children=(
            AllNode(id=tree.node_id(f"take {names}"), label=names, children=courses),
            AllNode(
                id=tree.node_id("after-placement-path"),
                label=label,
                note=f"For students who placed out of {names}.",
                fallback=True,
                children=(*confirm, higher),
            ),
        ),
    )
    return tuple(
        choice if node is courses[0] else node for node in nodes if node not in courses[1:]
    )


def _requirements(page: Tag) -> Tag | None:
    """The tab with the requirements, which a few pages file under another name."""
    for name in ("requirements", "degreerequirements"):
        if tab := page.select_one(f"#{name}textcontainer"):
            return tab
    first = page.select_one("#textcontainer")
    if first is not None and first.select_one("table.sc_courselist"):
        return first
    for tab in page.select("[id$=textcontainer]"):
        listed = tab.select_one("table.sc_courselist")
        heading = tab.select_one("h2, h3")
        if listed and heading and "requirements" in text(heading).casefold():
            return tab
    return first


def _is_wrapper(group: Group, kind: str) -> bool:
    """A heading such as ``Degree Requirements (120 hours)`` that only holds other blocks."""
    if any(isinstance(e, Row) and (e.codes or e.hours) for e in group.entries):
        return False
    if group.totals and not any(isinstance(e, Group) for e in group.entries):
        return False
    named = r"^(?:(?:degree|minor|program)\s+)?requirements\b"
    if kind == "minor" and any(isinstance(e, Group) for e in group.entries):
        named += r"|\bminor\b|^program courses"
    return re.search(named, group.row.label, re.I) is not None


def _blocks(
    group: Group, kind: str, grade: MinGrade | None = None
) -> Iterator[tuple[Group, MinGrade | None]]:
    """The top blocks of a page, with a minimum grade printed above all of them."""
    for entry in group.entries:
        if not isinstance(entry, Group) or BACKGROUND.match(entry.row.label):
            continue
        if _is_wrapper(entry, kind):
            printed = [grade_rule(e.label) for e in entry.entries if isinstance(e, Row)]
            yield from _blocks(entry, kind, next((g for g in printed if g), grade))
        else:
            yield entry, grade


def _integrative(
    tree: Tree, listed: tuple[str, ...], other: tuple[str, ...], source: SourceRef
) -> RequirementNode:
    """The integrative course. One that only the program page lists is for an advisor."""
    course = CountNode(
        id=tree.node_id("integrative-course"),
        label="Integrative course",
        component="major",
        n=1,
        co_satisfy=True,
        source_ids=(source.id,),
        filter=CourseFilter(courses=listed),
    )
    if not other:
        return course
    names = ", ".join(other)
    return AnyNode(
        id=tree.node_id("integrative-choice"),
        label="Integrative course",
        component="major",
        co_satisfy=True,
        children=(
            course,
            AllNode(
                id=tree.node_id("integrative-program-page"),
                label=f"{names}, which only the program page lists",
                co_satisfy=True,
                children=(
                    CountNode(
                        id=tree.node_id("integrative-other"),
                        label=names,
                        n=1,
                        co_satisfy=True,
                        filter=CourseFilter(courses=other),
                    ),
                    tree.manual(
                        "Integrative list",
                        "The program page and the Carolina Core page list different courses. "
                        "Ask your advisor whether yours counts.",
                    ),
                ),
            ),
        ),
    )


def _loose_notes(group: Group, kind: str) -> Iterator[str]:
    """Paragraphs that stand above the blocks rather than inside one."""
    for entry in group.entries:
        if isinstance(entry, Row):
            yield entry.label
        elif re.match(r"restrictions?\b|.*\bsubstitutions?\b", entry.row.label, re.I):
            yield from (row.label for row in entry.rows())
        elif _is_wrapper(entry, kind) and not BACKGROUND.match(entry.row.label):
            yield from _loose_notes(entry, kind)


HEADING = "Page heading"


def _heading_total(headings: list[str]) -> HourRange | None:
    named = (h for h in headings if "requirements" in h.casefold())
    return next(filter(None, map(printed_hours, named)), None)


def _published_total(headings: list[str], notes: list[str], kind: str) -> HourRange | None:
    """The total a page prints. Minors that print none are summed from their parts later."""
    # "Minor Requirements (22 Hours)" can be the sum of the prerequisites, which do not count
    # toward the minor. The heading of the minor's own courses is then the one to follow.
    own = (printed_hours(h) for h in headings if re.match(r"courses for the minor\b", h, re.I))
    if kind == "minor" and (found := next(filter(None, own), None)):
        return found
    if found := _heading_total(headings):
        return found
    if kind != "minor":
        return None
    for heading in headings:
        if re.search(r"\bminor\b", heading, re.I) and (found := printed_hours(heading)):
            return found
    for note in notes:
        if (
            re.search(
                r"\bminor\b.*\b(?:requires?|consists? of|total|complete)|"
                r"^students must take \d+ credit hours",
                note,
                re.I,
            )
            and (found := printed_hours(note))
            and found.min >= 15
        ):
            return found
    return None


def _summed_total(tree: Tree, roots: list[RequirementNode]) -> HourRange | None:
    """The hours printed beside each part, when together they cover a whole minor."""
    parts = [tree.demand(node) for node in roots]
    if not all(known for _, known in parts):
        return None
    hours = sum(amount for amount, _ in parts)
    return HourRange(min=hours, max=hours) if 15 <= hours <= 30 else None


def named_courses(response: Response) -> frozenset[str]:
    """Every course the requirements print, also in rules that need an advisor."""
    container = _requirements(soup(response))
    return frozenset(mentioned_courses(text(container))) if container else frozenset()


def parse_program(
    response: Response,
    *,
    year: str,
    founding: tuple[str, ...] = (),
    founding_source: SourceRef | None = None,
    integrative: tuple[str, ...] = (),
    integrative_source: SourceRef | None = None,
    reference: Reference | None = None,
) -> tuple[Program, ProgramEvidence]:
    page = soup(response)
    title_tag = page.select_one("h1.page-title, main h1")
    container = _requirements(page)
    if title_tag is None or container is None:
        raise ValueError(f"Missing program heading or requirements: {response.url}")
    title = text(title_tag)
    if re.search(r"\bcertificate\b", title, re.I):
        raise ValueError(f"Certificates are not degree programs or minors: {response.url}")
    kind: Literal["major", "minor"] = "minor" if re.search(r"\bminor\b", title, re.I) else "major"
    component: Component = kind
    degree = title.rsplit(",", 1)[-1].strip() if kind == "major" and "," in title else None
    crumbs = page.select("#breadcrumb a, .breadcrumbs a")
    college = text(crumbs[2]) if len(crumbs) > 2 else "University of South Carolina"
    source = response.source()
    sources = [source]
    headings = [text(h) for h in container.select("h2, h3, h4")]
    paragraphs = [text(p) for p in container.find_all("p", recursive=False)]
    marks = footnotes(container)
    outline = read_sections(container)
    blocks = list(_blocks(outline, kind))
    whole = not blocks
    if whole:
        # Prose only, under one heading or none: the page itself is the block.
        blocks = [
            (e, None)
            for e in outline.entries
            if isinstance(e, Group) and not BACKGROUND.match(e.row.label)
        ] or [(Group(Row("Requirements", level=-1), list(outline.entries)), None)]
    total = _published_total(headings, paragraphs, kind)
    tree = Tree(marks, kind=component, reference=reference, total=total)
    about = r"\bminor\b" if kind == "minor" else r"^all degree requirements\b"
    said = [
        sentence
        for printed in (*paragraphs, *_loose_notes(outline, kind), *marks.values())
        if re.search(about, printed, re.I)
        for sentence in sentences(printed)
    ]
    if kind == "minor":
        # The same rule may stand inside one block and still speak of the whole minor.
        said.extend(
            sentence
            for row in outline.rows()
            for sentence in sentences(row.label)
            if re.search(r"\ball\b.*\bminor\b", sentence, re.I)
        )
    everywhere = next((grade for sentence in said if (grade := grade_rule(sentence))), None)
    required: list[RequirementNode] = []
    roots: list[RequirementNode] = []
    for block, grade in blocks:
        node = tree.group(block, component, grade=grade)
        if node is None:
            continue
        before = _PREREQUISITE.match(block.row.label) is not None
        if before:
            required.append(node)
        else:
            lowest = node.min_grade or everywhere
            roots.append(node.model_copy(update={"min_grade": lowest}))
        tree.totals.extend(
            PublishedHours(
                label="Prerequisite subtotal" if before else "Requirement subtotal",
                hours=row.hours,
                node_id=node.id if before else None,
                subtotal=True,
            )
            for part in (block, *_inner(block))
            for row in part.totals
            if row.hours is not None
        )
    total = total or (_summed_total(tree, roots) if kind == "minor" else None)
    if total is None:
        raise ValueError(f"Missing published program total: {response.url}")
    tree.notes = Notes()
    for note in _loose_notes(outline, kind) if not whole else ():
        for sentence in sentences(note):
            if not grade_rule(sentence):
                tree.read_prose(sentence)
            elif not all(
                strictest(r.min_grade, grade_rule(sentence)) == r.min_grade for r in roots
            ):
                tree.notes.rules.append("Minimum grade")
    roots.extend(note.model_copy(update={"component": component}) for note in tree.flush(Notes()))
    prerequisites: RequirementNode | None = None
    if required:
        first = required[0]
        if len(required) > 1:
            first = AllNode(
                id=tree.node_id("prerequisites"), label="Prerequisites", children=tuple(required)
            )
        prerequisites = first.model_copy(update={"source_ids": (source.id,), "component": None})
    if tree.placements:
        roots = list(_after_placement(tree, tuple(roots)))
    if tree.barred:
        barred = tuple(sorted(tree.barred))
        roots = [_without(node, barred) for node in roots]
    if any("minor elective course may be substituted" in p.casefold() for p in paragraphs):
        roots = [_replace_minor_core(tree, node) for node in roots]
    if any(re.search(r"may petition\b.*substitut", row.label, re.I) for row in outline.rows()):
        roots.append(
            tree.manual(
                "Petition for substitution", "An advisor must approve substitutions."
            ).model_copy(update={"component": component, "optional": True})
        )
    tree.totals.extend(_summary(container, component))
    heading = _heading_total([text(h) for h in container.select("h2")])
    if kind == "minor" and heading and heading != total:
        tree.totals.append(PublishedHours(label=HEADING, hours=heading))
    if (
        founding
        and founding_source
        and any("founding documents" in heading.casefold() for heading in headings)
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
        other = tuple(sorted(tree.integrative - set(integrative)))
        roots.append(_integrative(tree, integrative, other, integrative_source))
    if not roots:
        roots.append(
            tree.manual("Program rules", "This program has no structured course table.").model_copy(
                update={"component": component}
            )
        )
    if reference:
        sources.extend(reference.sources[path] for path in sorted(tree.cited))
        roots = [_cite(node, source, reference) for node in roots]
    program = Program(
        id=slug(page_id(response.url)),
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
        sharing=_sharing(tree.sharing, kind, source),
        excluded_with=_excluded_with(paragraphs) if kind == "minor" else (),
        sources=tuple({entry.id: entry for entry in sources}.values()),
        trust="ingested",
    )
    return program, ProgramEvidence(
        source=source,
        footnotes=tuple(tree.references),
        published_hours=tuple(tree.totals),
        advice_set_aside=tree.set_aside,
        integrative=tuple(sorted(tree.integrative)),
        part_grades=tuple(sorted(tree.part_courses)),
    )


def _inner(group: Group) -> Iterator[Group]:
    for entry in group.entries:
        if isinstance(entry, Group):
            yield entry
            yield from _inner(entry)


def _summary(container: Tag, component: Component) -> Iterator[PublishedHours]:
    for row in container.select("table.tbl_summary tr"):
        cells = row.find_all("td", recursive=False)
        if len(cells) == 2 and (hours := hour_range(text(cells[1]))) is not None:
            label = short_label(text(cells[0]))
            yield PublishedHours(label=label, hours=hours, component=component_of(label, component))


def _cite(node: RequirementNode, source: SourceRef, reference: Reference) -> RequirementNode:
    """Name the list page as a source of each requirement that uses the list."""
    if isinstance(node, AllNode | AnyNode):
        children = tuple(_cite(child, source, reference) for child in node.children)
        return node.model_copy(update={"children": children})
    if not isinstance(node, CreditsNode):
        return node
    history = tuple(sorted({c for codes in reference.history for c in codes}))
    paths = [path for path, listed in reference.lists.items() if node.filter == listed]
    if history and node.filter.courses == history:
        paths.append(HISTORY_PATH)
    if not paths:
        return node
    cites = (source.id, *(reference.sources[path].id for path in paths))
    return node.model_copy(update={"source_ids": cites})
