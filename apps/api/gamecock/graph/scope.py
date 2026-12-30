"""Which courses the selected programs name, and which choices are too long to draw."""

from collections.abc import Iterable
from dataclasses import dataclass, field

from gamecock.audit.guidance import describe
from gamecock.audit.normalize import AuditInputError
from gamecock.courses import CourseIndex
from gamecock.domain.catalog import Program
from gamecock.domain.grades import MinGrade
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CountNode,
    CourseNode,
    CreditsNode,
    RequirementNode,
    iter_nodes,
)
from gamecock.domain.results import GraphList
from gamecock.domain.student import AuditRequest

# A choice with more options than this is a list beside the graph, not nodes in it.
MAX_OPTIONS = 8
MAX_LISTED = 100


@dataclass(frozen=True)
class Mention:
    code: str
    program_id: str
    required: bool
    minimum: MinGrade | None


@dataclass
class Scope:
    index: CourseIndex
    remedial: int
    attested: frozenset[str]
    choices: frozenset[str]
    mentions: list[Mention] = field(default_factory=list)
    lists: list[GraphList] = field(default_factory=list)

    def add(self, program: Program) -> None:
        for root in (program.prerequisites, *program.requirements):
            if root is not None:
                self._visit(program.id, root, True, None)

    def _visit(
        self, pid: str, node: RequirementNode, required: bool, minimum: MinGrade | None
    ) -> None:
        minimum = node.min_grade or minimum
        required = required and not node.optional
        if isinstance(node, CourseNode):
            self.mentions.append(Mention(node.course, pid, required, minimum))
        elif isinstance(node, AllNode):
            for child in node.children:
                self._visit(pid, child, required, minimum)
        elif isinstance(node, AnyNode):
            self._choose(pid, node, required, minimum)
        elif isinstance(node, CountNode | CreditsNode):
            f = node.filter
            # Named courses stay visible even when the bulletin no longer lists them.
            named = (
                () if f.ranges or f.outcomes else tuple(sorted({*f.courses} - {*f.exclude_courses}))
            )
            if 0 < len(named) <= MAX_OPTIONS:
                needed = node.n if isinstance(node, CountNode) else 1
                for code in named:
                    self.mentions.append(
                        Mention(code, pid, required and len(named) <= needed, minimum)
                    )
            else:
                self._list(pid, node, required, _amount(node))

    def _choose(self, pid: str, node: AnyNode, required: bool, minimum: MinGrade | None) -> None:
        """A picked option replaces its siblings, and a confirmed one settles the choice."""
        picked = [c for c in node.children if self._picked(pid, c)]
        if len(picked) > node.n:
            raise AuditInputError("Too many alternatives selected for a requirement.")
        if self._confirmed(pid, node):
            return
        for child in picked:
            self._visit(pid, child, required, minimum)
        settled = [c for c in node.children if c in picked or self._confirmed(pid, c)]
        missing = node.n - len(settled)
        if missing <= 0:
            return
        rest = [c for c in node.children if c not in settled]
        options = sum(not c.optional for c in rest)
        if options > MAX_OPTIONS:
            self._list(pid, node, required, f"Choose {missing} of {options} options.")
            return
        for child in rest:
            self._visit(pid, child, required and options <= missing, minimum)

    def _picked(self, pid: str, node: RequirementNode) -> bool:
        return any(f"{pid}/{n.id}" in self.choices for n in iter_nodes(node))

    def _confirmed(self, pid: str, node: RequirementNode) -> bool:
        if isinstance(node, AttestNode):
            return f"{pid}/{node.id}" in self.attested
        if isinstance(node, AllNode | AnyNode):
            needed = node.n if isinstance(node, AnyNode) else len(node.children)
            return sum(self._confirmed(pid, c) for c in node.children) >= needed
        return False

    def _list(self, pid: str, node: RequirementNode, required: bool, rule: str) -> None:
        # One code for each course, and not a cross-listed one when the rule names another.
        best: dict[str, tuple[bool, str]] = {}
        for n in iter_nodes(node):
            if isinstance(n, CourseNode):
                best[self.index.key(n.course)] = (False, n.course)
            elif isinstance(n, CountNode | CreditsNode):
                for c in self.index.matching(n.filter, self.remedial):
                    outcomes = frozenset(x.outcome for x in c.core)
                    direct = n.filter.matches({c.code}, hours=c.hours.min, outcomes=outcomes)
                    key, option = self.index.key(c.code), (not direct, c.code)
                    best[key] = min(best.get(key, option), option)
        codes = sorted(code for _, code in best.values())
        self.lists.append(
            GraphList(
                program_id=pid,
                node_id=node.id,
                label=node.label,
                required=required,
                rule=rule,
                course_count=len(codes),
                courses=tuple(codes[:MAX_LISTED]),
            )
        )


def _amount(node: CountNode | CreditsNode) -> str:
    if isinstance(node, CountNode):
        amount = f"{node.n} course{'s' if node.n != 1 else ''}"
    else:
        more = " or more" if node.fill_to_total else ""
        amount = f"{node.required_hours:g} hours{more}"
    return f"Take {amount} from {describe(node.filter)}."


def scope(
    programs: Iterable[Program], request: AuditRequest, index: CourseIndex, remedial: int
) -> Scope:
    found = Scope(index, remedial, frozenset(request.attested), frozenset(request.choices))
    attests, options = set(), set()
    for program in programs:
        for root in (program.prerequisites, *program.requirements):
            for node in iter_nodes(root) if root else ():
                if isinstance(node, AttestNode):
                    attests.add(f"{program.id}/{node.id}")
                elif isinstance(node, AnyNode):
                    options |= {f"{program.id}/{c.id}" for c in node.children if not c.optional}
        found.add(program)
    if not found.attested <= attests:
        raise AuditInputError("Confirm only published attestations.")
    if not found.choices <= options:
        raise AuditInputError("Select a published alternative.")
    return found
