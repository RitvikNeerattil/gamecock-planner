"""Schema is enforced on read; these checks inspect relationships and printed totals."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Container, Iterable, Iterator

from gamecock.domain.base import HourRange
from gamecock.domain.catalog import Course, Program, SourceRef
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    iter_prereq_courses,
)
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CountNode,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
    iter_leaf_sources,
    iter_nodes,
    referenced_courses,
)

from pipeline.catalog import Catalog, Finding
from pipeline.maps import MapEvidence
from pipeline.programs import HEADING


def has_unparsed(expr: PrereqExpr | None) -> bool:
    return isinstance(expr, PrereqOther) or (
        isinstance(expr, PrereqAll | PrereqAny) and any(has_unparsed(item) for item in expr.items)
    )


def _unparsed(expr: PrereqExpr | None) -> Iterator[str]:
    if isinstance(expr, PrereqOther):
        yield expr.text
    elif isinstance(expr, PrereqAll | PrereqAny):
        for item in expr.items:
            yield from _unparsed(item)


def _hard_dependencies(expr: PrereqExpr | None) -> set[str]:
    if isinstance(expr, PrereqCourse) and not expr.concurrent:
        return {expr.course}
    if isinstance(expr, PrereqAll):
        return set().union(*map(_hard_dependencies, expr.items))
    if isinstance(expr, PrereqAny):
        first, *rest = map(_hard_dependencies, expr.items)
        return first.intersection(*rest)
    return set()


def prerequisite_cycles(courses: Iterable[Course]) -> tuple[tuple[str, ...], ...]:
    graph = {course.code: sorted(_hard_dependencies(course.prerequisites)) for course in courses}
    done: set[str] = set()
    cycles: list[tuple[str, ...]] = []
    for code in sorted(graph):
        if code in done:
            continue
        active = [code]
        active_positions = {code: 0}
        stack = [iter(graph[code])]
        while stack:
            child = next(stack[-1], None)
            if child is None:
                stack.pop()
                finished = active.pop()
                active_positions.pop(finished)
                done.add(finished)
            elif child in active_positions:
                cycle = (*active[active_positions[child] :], child)
                cycles.append(cycle)
            elif child in graph and child not in done:
                active_positions[child] = len(active)
                active.append(child)
                stack.append(iter(graph[child]))
    return tuple(sorted(cycles))


def _sum(hours: Iterable[HourRange]) -> HourRange:
    pairs = [(value.min, value.max) for value in hours]
    # Alternatives can add up to more than any degree. The model stops at 200 hours.
    low, high = (min(200, sum(side)) for side in zip(*pairs, strict=True)) if pairs else (0, 0)
    return HourRange(min=low, max=high)


def _overlap(a: HourRange, b: HourRange) -> bool:
    return a.min <= b.max and b.min <= a.max


def _format(value: HourRange) -> str:
    return f"{value.min:g}" if value.min == value.max else f"{value.min:g}\u2013{value.max:g}"


def node_hours(
    node: RequirementNode, courses: dict[str, Course], *, use_published: bool = True
) -> HourRange | None:
    if isinstance(node, CourseNode) and node.optional and not node.co_satisfy:
        # A lab that was part of its lecture in some years.
        found = courses.get(node.course)
        return HourRange(min=0, max=found.hours.max if found else 0)
    if node.co_satisfy or node.optional or isinstance(node, AttestNode):
        return HourRange(min=0, max=0)
    if use_published and node.hours is not None:
        return node.hours
    if isinstance(node, CourseNode):
        found = courses.get(node.course)
        return found.hours if found else None
    if isinstance(node, CreditsNode):
        return HourRange(min=node.required_hours, max=node.required_hours)
    if isinstance(node, CountNode) and node.filter.course_hours:
        return HourRange(
            min=node.n * node.filter.course_hours.min, max=node.n * node.filter.course_hours.max
        )
    if isinstance(node, AllNode | AnyNode):
        estimates = [node_hours(child, courses) for child in node.children]
        if any(hours is None for hours in estimates):
            return None
        known = [hours for hours in estimates if hours is not None]
        if isinstance(node, AllNode):
            return _sum(known)
        lower = sorted(h.min for h in known)[: node.n]
        upper = sorted((h.max for h in known), reverse=True)[: node.n]
        return HourRange(min=sum(lower), max=sum(upper))
    return None


def _map_findings(target: str, evidence: MapEvidence) -> Iterator[Finding]:
    published = _sum(term.published_hours for term in evidence.terms if term.published_hours)
    if (
        evidence.summary.total
        and all(term.published_hours for term in evidence.terms)
        and not _overlap(published, evidence.summary.total)
    ):
        yield Finding(
            kind="credit-total",
            target=target,
            source_ids=(evidence.source.id,),
            detail=f"Map terms sum to {_format(published)} credits; "
            f"published total is {_format(evidence.summary.total)}.",
        )
    for term in evidence.terms:
        actual = _sum(item.hours for item in term.items)
        if term.published_hours and not _overlap(actual, term.published_hours):
            yield Finding(
                kind="credit-total",
                target=target,
                source_ids=(evidence.source.id,),
                detail=f"Term {term.index} slots sum to {_format(actual)} credits; "
                f"published subtotal is {_format(term.published_hours)}.",
            )


def _missing_courses(programs: Iterable[Program], known: Container[str]) -> Iterator[Finding]:
    """One finding per course: colleges share approved lists, so programs repeat each other."""
    users: dict[str, list[Program]] = defaultdict(list)
    for program in programs:
        roots = (
            *program.requirements,
            *((program.prerequisites,) if program.prerequisites else ()),
        )
        for code in sorted({code for root in roots for code in referenced_courses(root)}):
            if code not in known:
                users[code].append(program)
    for code, found in sorted(users.items()):
        named = ", ".join(program.id for program in found[:3])
        more = f" and {len(found) - 3} more" if len(found) > 3 else ""
        yield Finding(
            kind="dangling-course",
            target=code,
            detail=f"Listed in the requirements of {named}{more}, "
            "but absent from the current bulletin.",
            source_ids=tuple(sorted({program.sources[0].id for program in found[:3]})),
        )


def _program_findings(program: Program, courses: dict[str, Course]) -> Iterator[Finding]:
    roots = (*program.requirements, *((program.prerequisites,) if program.prerequisites else ()))
    for root in roots:
        for leaf, sources in iter_leaf_sources(root):
            if not sources:
                raise ValueError(f"{program.id}/{leaf.id} has no source citation")
        for node in iter_nodes(root):
            if isinstance(node, ManualNode) and len(node.reason) > 160:
                raise ValueError(f"Long rule prose in {program.id}/{node.id}")
            if node.hours and not node.optional and not node.co_satisfy:
                derived = node_hours(node, courses, use_published=False)
                if derived and not _overlap(derived, node.hours):
                    yield Finding(
                        kind="credit-total",
                        target=f"{program.id}/{node.id}",
                        detail=f"Parsed range {_format(derived)} credits; published "
                        f"range {_format(node.hours)} credits.",
                        source_ids=node.source_ids or (program.sources[0].id,),
                    )
    counts = [
        node_hours(root, courses)
        for root in program.requirements
        if not isinstance(root, ManualNode)
    ]
    if all(count is not None for count in counts):
        hours = _sum(count for count in counts if count is not None)
        if not _overlap(hours, program.total_hours):
            yield Finding(
                kind="credit-total",
                target=program.id,
                detail=f"Requirement blocks sum to {_format(hours)} credits; published "
                f"total is {_format(program.total_hours)}.",
                source_ids=(program.sources[0].id,),
            )


def _sources(records: Iterable[SourceRef], known: dict[str, SourceRef]) -> None:
    for source in records:
        if source.retrieved_at.utcoffset() is None or not source.url.host:
            raise ValueError(f"Source {source.id} has no dated URL")
        if known.get(source.id) != source:
            raise ValueError(f"Source {source.id} is absent from the manifest or differs from it")


def inspect(catalog: Catalog) -> tuple[Finding, ...]:
    findings: list[Finding] = []
    manifest = catalog.manifest
    courses = {course.code: course for course in catalog.courses}
    sources = {source.id: source for source in manifest.sources}
    by_url = {str(source.url): source.id for source in manifest.sources}
    programs = {program.id: program for program in catalog.programs}
    if len(courses) != len(catalog.courses) or len(programs) != len(catalog.programs):
        raise ValueError("Duplicate catalog course or program identifiers")
    if len(sources) != len(manifest.sources) or len(by_url) != len(manifest.sources):
        raise ValueError("Duplicate catalog source identifiers or URLs")
    if (manifest.course_count, manifest.program_count) != (len(courses), len(programs)):
        raise ValueError("Manifest counts do not match catalog records")
    if any(
        year != manifest.year
        for year in (
            catalog.core.year,
            catalog.regulations.year,
            *(p.year for p in programs.values()),
        )
    ):
        raise ValueError("Catalog year mismatch")
    _sources(manifest.sources, sources)
    _sources(
        (*catalog.core.sources, *catalog.regulations.sources, catalog.core_details.source), sources
    )
    for inferred in catalog.core_details.inferred_companions:
        if any(src not in sources for src in inferred.source_ids):
            raise ValueError(
                f"Inferred companion {inferred.lecture}/{inferred.lab} cites unknown source"
            )
    for course in catalog.courses:
        source = by_url.get(str(course.url))
        if source is None:
            raise ValueError(f"{course.code} has no dated source in the manifest")
        exprs = (course.prerequisites, course.corequisites)
        if any(len(fragment) > 140 for expr in exprs for fragment in _unparsed(expr)):
            raise ValueError(f"{course.code} stores a long prerequisite clause")
        references = {*course.cross_listed, *course.mutually_exclusive_with}
        if course.companion:
            references.add(course.companion)
        for expr in exprs:
            references.update(atom.course for atom in iter_prereq_courses(expr))
        for code in sorted(references - courses.keys()):
            findings.append(
                Finding(
                    kind="dangling-course",
                    target=course.code,
                    source_ids=(source,),
                    detail=f"Bulletin references {code}, absent from the current edition.",
                )
            )
    for cycle in prerequisite_cycles(catalog.courses):
        findings.append(
            Finding(
                kind="prerequisite-cycle",
                target=cycle[0],
                detail=" → ".join(cycle),
                source_ids=tuple(sorted({by_url[str(courses[c].url)] for c in cycle})),
            )
        )
    findings.extend(_missing_courses(catalog.programs, courses))
    for program in catalog.programs:
        _sources(program.sources, sources)
        findings.extend(_program_findings(program, courses))
    for record in catalog.evidence:
        if record.program_id not in programs:
            raise ValueError(f"Evidence has no catalog program: {record.program_id}")
        program = programs[record.program_id]
        if record.bulletin:
            _sources((record.bulletin.source,), sources)
            findings.extend(
                Finding(
                    kind="credit-total",
                    target=program.id,
                    source_ids=(record.bulletin.source.id,),
                    detail=f"The page heading says {_format(row.hours)} credits; the minor's own "
                    f"courses ask for {_format(program.total_hours)}, which the audit uses.",
                )
                for row in record.bulletin.published_hours
                if row.label == HEADING
            )
            if program.prerequisites and program.prerequisites.hours:
                requirement = program.prerequisites.hours
                for row in record.bulletin.published_hours:
                    if row.node_id == program.prerequisites.id and row.hours != requirement:
                        findings.append(
                            Finding(
                                kind="credit-total",
                                target=program.id,
                                source_ids=(record.bulletin.source.id,),
                                detail=f"Prerequisite heading says {_format(requirement)} "
                                f"credits; table total says {_format(row.hours)}.",
                            )
                        )
        _sources((item.source for item in record.corroboration), sources)
        for entry in (*record.bulletin_maps, *record.advising_maps):
            major_map = entry.evidence
            _sources((major_map.source,), sources)
            target = f"{program.id}: {entry.title}" if entry.title else program.id
            findings.extend(_map_findings(target, major_map))
            named = {
                code for term in major_map.terms for item in term.items for code in item.courses
            }
            if missing := sorted(named - courses.keys()):
                findings.append(
                    Finding(
                        kind="dangling-course",
                        target=target,
                        detail=f"Map names {', '.join(missing)}, absent from the current bulletin.",
                        source_ids=(major_map.source.id,),
                    )
                )
    core_codes = {entry.course for entry in catalog.core_details.foundational}
    core_codes.update(code for group in catalog.core.integrative for code in group.courses)
    core_codes.update(catalog.core.founding_documents)
    findings.extend(
        Finding(
            kind="dangling-course",
            target="Carolina Core and Founding Documents",
            source_ids=tuple(source.id for source in catalog.core.sources[:2]),
            detail=f"Approved course {code} is absent from the current bulletin.",
        )
        for code in sorted(core_codes - courses.keys())
    )
    discrepancies = {item.id: item for item in catalog.discrepancies}
    if len(discrepancies) != len(catalog.discrepancies):
        raise ValueError("Duplicate source discrepancy identifiers")
    for item in catalog.discrepancies:
        if item.program_id not in programs or item.year != manifest.year:
            raise ValueError(f"Discrepancy {item.id} has no matching program and catalog year")
        if len(set(item.source_ids)) < 2 or not set(item.source_ids) <= sources.keys():
            raise ValueError(f"Discrepancy {item.id} needs two distinct known sources")
    for program in catalog.programs:
        expected = {item.id for item in catalog.discrepancies if item.program_id == program.id}
        if set(program.discrepancy_ids) != expected:
            raise ValueError(f"{program.id} has incorrect discrepancy references")
    index_by_id = {entry.id: entry for entry in catalog.program_index}
    if len(index_by_id) != len(catalog.program_index):
        raise ValueError("Duplicate program index identifiers")
    if catalog.program_index:
        indexed_built = {
            entry.id: entry.trust for entry in catalog.program_index if entry.trust != "not_yet"
        }
        if indexed_built != {p.id: p.trust for p in catalog.programs}:
            raise ValueError("Program index coverage differs from built catalog programs")
        for program in catalog.programs:
            summary = index_by_id[program.id]
            if (summary.kind, summary.title, summary.college, summary.excluded_with) != (
                program.kind,
                program.title,
                program.college,
                program.excluded_with,
            ):
                raise ValueError(f"Program index metadata differs for {program.id}")
    return tuple(
        sorted(
            set(findings), key=lambda item: (item.kind, item.target, item.detail, item.source_ids)
        )
    )
