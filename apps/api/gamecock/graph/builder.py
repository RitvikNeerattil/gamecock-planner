"""Choose the courses to draw, connect them, and explain what is left out.

The size rules are written down in docs/ARCHITECTURE.md, "Prerequisite graph".
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Literal

from gamecock.audit.normalize import select_programs
from gamecock.catalog.repository import Catalog
from gamecock.courses import CourseIndex
from gamecock.domain.catalog import Course
from gamecock.domain.grades import GRADE_POINTS, MinGrade
from gamecock.domain.prerequisites import (
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    iter_prereq_nodes,
)
from gamecock.domain.results import GraphEdge, GraphGroup, GraphNode, PrereqGraph, PrereqStatus
from gamecock.domain.student import GraphRequest
from gamecock.graph.conditions import clauses, describe
from gamecock.graph.scope import Mention, scope
from gamecock.graph.status import Eligibility, counted
from gamecock.prereq.map_conflicts import MAP_CONFLICT_NOTE, map_conflicts

type Links = dict[str, set[str]]

_STATUS: Mapping[PrereqStatus, Literal["available", "conditional", "needs_review", "locked"]] = {
    "confirmed": "available",
    "conditional": "conditional",
    "unresolved": "needs_review",
    "unmet": "locked",
}


@dataclass(frozen=True)
class Group:
    kind: Literal["prerequisite", "corequisite"]
    expr: PrereqExpr
    alternatives: int
    courses: tuple[PrereqCourse, ...]


def build(request: GraphRequest, catalog: Catalog) -> PrereqGraph:
    programs = select_programs(request, catalog.programs)
    index = CourseIndex(catalog.courses)
    remedial = catalog.regulations.max_remedial_number if catalog.regulations else 0
    found = scope(programs, request, index, remedial)
    student = Eligibility(index, counted(request.records))

    mentions: dict[str, list[Mention]] = {}
    for m in sorted(found.mentions, key=lambda m: (not m.required, m.code, m.program_id)):
        mentions.setdefault(index.key(m.code), []).append(m)
    minimums = {key: _minimum(rows) for key, rows in mentions.items()}
    # A cross-listed course is shown under the code a program uses, then the student's code.
    names = {key: rows[0].code for key, rows in mentions.items()}
    for key, records in sorted(student.taken.items()):
        names.setdefault(key, min(r.code for r in records))
    done = {k for k in names if student.standing(k, minimums.get(k)) == "confirmed"}
    groups = _expand(index, names, done)

    circular = _circular(index, groups)
    conflicts = {index.key(code) for p in programs for code in map_conflicts(p, index)}
    courses = {key: index.find(code) for key, code in names.items()}
    student.solve(courses, conflicts | circular.keys())

    edges: list[GraphEdge] = []
    nodes: dict[str, GraphNode] = {}
    for key, code in names.items():
        course, rows = courses[key], mentions.get(key, [])
        reason = None
        if key in conflicts:
            reason = MAP_CONFLICT_NOTE
        elif key in circular:
            others = ", ".join(sorted(names[k] for k in circular[key]))
            reason = (
                f"The printed rules for this course and {others} depend on each other. "
                "Check with your advisor."
            )
        shown, notes = _explain(index, student, names, key, groups[key], reason)
        edges += _connect(index, names, code, groups[key], shown)

        standing = student.standing(key, minimums.get(key))
        records = student.taken.get(key, [])
        status: Literal[
            "complete", "in_progress", "available", "conditional", "locked", "needs_review"
        ]
        if standing == "unmet":
            status = _STATUS[student.levels[key]]
            if records:
                notes.append(
                    f"You have credit for this course, but it needs {minimums[key]} or better here."
                )
        else:
            # Prerequisites no longer matter once the student has the course.
            notes = []
            if standing == "unresolved":
                status = "needs_review"
                known = minimums.get(key) and any(r.status == "completed" for r in records)
                notes.append(
                    f"Confirm that your grade counts as {minimums[key]} or better."
                    if known
                    else "Confirm your grade for this course."
                )
            else:
                status = "complete" if standing == "confirmed" else "in_progress"
        if course is None:
            notes.append(
                "This course is not in this year's catalog, so its prerequisites are unknown."
            )
        title = course.title if course else next((r.title for r in records if r.title), code)
        nodes[key] = GraphNode(
            code=code,
            title=title,
            hours=course.hours if course else None,
            status=status,
            required=any(m.required for m in rows),
            depth=0,
            aliases=tuple(sorted(index.aliases(code) - {code})),
            program_ids=tuple(sorted({m.program_id for m in rows})),
            groups=tuple(shown),
            unparsed=_unparsed(course),
            notes=tuple(dict.fromkeys(notes)),
        )

    links: Links = {key: set() for key in names}
    for e in edges:
        if e.kind == "prerequisite":
            links[index.key(e.target)].add(index.key(e.source))
    depths = _depths(links)
    placed = [node.model_copy(update={"depth": depths[key]}) for key, node in nodes.items()]
    return PrereqGraph(
        nodes=tuple(sorted(placed, key=lambda n: (n.depth, n.code))),
        edges=tuple(sorted(edges, key=lambda e: (e.target, e.group, e.source))),
        lists=tuple(sorted(found.lists, key=lambda x: (x.program_id, not x.required, x.node_id))),
    )


def _explain(
    index: CourseIndex,
    student: Eligibility,
    names: Mapping[str, str],
    key: str,
    groups: Iterable[Group],
    dispute: str | None,
) -> tuple[list[GraphGroup], list[str]]:
    """Each group in words with its status, and notes on what the status alone cannot say."""
    shown: list[GraphGroup] = []
    notes: list[str] = []
    level = student.levels[key]
    for n, group in enumerate(groups, 1):
        sources = {index.key(c.course) for c in group.courses}
        status = student.own(group.expr, group.kind == "corequisite")
        if status == "unmet" and level != "unmet":
            if dispute and level == "unresolved" and group.kind == "prerequisite":
                status = "unresolved"
                notes.append(dispute)
            elif together := {
                names.get(index.key(c.course), c.course)
                for c in group.courses
                if (c.concurrent or group.kind == "corequisite")
                and student.levels[index.key(c.course)] != "unmet"
            }:
                options = " or ".join(sorted(together))
                notes.append(f"Take {options} before this course or in the same term.")
        shown.append(
            GraphGroup(
                id=f"{names[key]}#{n}",
                kind=group.kind,
                text=describe(group.expr),
                status=status,
                drawn=bool(sources) and key not in sources and sources <= names.keys(),
            )
        )
    return shown, notes


def _connect(
    index: CourseIndex,
    names: Mapping[str, str],
    target: str,
    groups: Iterable[Group],
    shown: Iterable[GraphGroup],
) -> Iterator[GraphEdge]:
    for group, row in zip(groups, shown, strict=True):
        # Two cross-listed alternatives are one course, so they give one edge.
        sources = {index.key(c.course): c for c in reversed(group.courses)}
        for source, condition in sources.items() if row.drawn else ():
            yield GraphEdge(
                source=names[source],
                target=target,
                group=row.id,
                min_grade=condition.min_grade,
                concurrent=condition.concurrent,
                kind=group.kind,
            )


def _minimum(rows: Iterable[Mention]) -> MinGrade | None:
    """The strictest grade a requirement asks for, or the easiest when all are optional."""
    ordered = sorted(rows, key=lambda m: GRADE_POINTS[m.minimum] if m.minimum else 0)
    required = [m for m in ordered if m.required]
    return required[-1].minimum if required else ordered[0].minimum


def _groups(course: Course | None) -> list[Group]:
    found: list[Group] = []
    if course is None:
        return found
    kinds: tuple[Literal["prerequisite", "corequisite"], ...] = ("prerequisite", "corequisite")
    for kind, expr in zip(kinds, (course.prerequisites, course.corequisites), strict=True):
        parts = clauses(expr)
        if expr is not None and parts is None:
            # Too tangled to draw. The whole condition is still shown and evaluated.
            found.append(Group(kind, expr, 0, ()))
        for part in parts or ():
            named = tuple(c for c in part if isinstance(c, PrereqCourse))
            found.append(Group(kind, PrereqAny(items=part), len(part), named))
    return found


def _expand(index: CourseIndex, names: dict[str, str], done: set[str]) -> dict[str, list[Group]]:
    """Add prerequisites to ``names`` and return the printed groups of every course.

    A group with an alternative the student has, or a program names, already has a path. Its other
    alternatives are drawn, but their own prerequisites are not followed.
    """
    roots = frozenset(names)
    queue, followed = sorted(roots), set[str]()
    for key in queue:
        if key in followed or key in done:
            continue
        followed.add(key)
        for group in _groups(index.find(names[key])):
            options = [(index.key(c.course), c.course) for c in group.courses]
            for option, code in options:
                names.setdefault(option, code)
            if not roots.intersection(option for option, _ in options):
                queue += [option for option, _ in options]
    return {key: _groups(index.find(code)) for key, code in names.items()}


def _circular(index: CourseIndex, groups: Mapping[str, list[Group]]) -> dict[str, frozenset[str]]:
    """Courses that need each other with no alternative, and not in the same term."""
    links: Links = {key: set() for key in groups}
    strict: set[tuple[str, str]] = set()
    for key, rows in groups.items():
        for group in rows:
            if group.alternatives == 1 and group.courses:
                source = index.key(group.courses[0].course)
                links[key].add(source)
                if group.kind == "prerequisite" and not group.courses[0].concurrent:
                    strict.add((key, source))
    rings = _rings(links)
    return {
        key: ring - {key} or ring
        for key, ring in rings.items()
        if any(a in ring and b in ring for a, b in strict)
    }


def _rings(links: Links) -> dict[str, frozenset[str]]:
    """Each course with every course it is in a cycle with, including itself."""
    before: Links = {}
    for key in links:
        seen: set[str] = set()
        waiting = list(links[key])
        while waiting:
            source = waiting.pop()
            if source not in seen:
                seen.add(source)
                waiting += links.get(source, ())
        before[key] = seen
    return {
        key: frozenset({key} | {k for k in seen if key in before.get(k, ())})
        for key, seen in before.items()
    }


def _depths(links: Links) -> dict[str, int]:
    rings = _rings(links)
    depths: dict[str, int] = {}

    def depth(key: str) -> int:
        if key not in depths:
            ring = rings[key]
            outside = {source for member in ring for source in links[member]} - ring
            value = max((depth(source) + 1 for source in outside), default=0)
            depths.update(dict.fromkeys(ring, value))
        return depths[key]

    for key in links:
        depth(key)
    return depths


def _unparsed(course: Course | None) -> tuple[str, ...]:
    if course is None:
        return ()
    return tuple(
        c.text
        for expr in (course.prerequisites, course.corequisites)
        for c in iter_prereq_nodes(expr)
        if isinstance(c, PrereqOther)
    )
