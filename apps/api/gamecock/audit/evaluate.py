"""Turn an assignment into student-facing requirements and separate policy results."""

from collections import Counter

from gamecock.audit.academic import gpa, repeat_warnings
from gamecock.audit.guidance import gap, suggestions
from gamecock.audit.normalize import SCALE, Ledger, ticks
from gamecock.audit.problem import Assignment, Problem, Slot
from gamecock.domain.catalog import Program
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CountNode,
    CourseNode,
    CreditsNode,
    ManualNode,
    referenced_courses,
)
from gamecock.domain.results import (
    AppliedCourse,
    AuditNode,
    AuditResult,
    AuditStatus,
    HoursResult,
    ProgramAudit,
)

_SATISFIED = {"complete", "in_progress"}


def _course(data: Ledger, rid: str, counts: bool) -> AppliedCourse:
    r = data.records[rid]
    return AppliedCourse(
        record_id=rid,
        code=r.code,
        hours=data.singles[rid].hours / SCALE,
        in_progress=r.status == "in_progress",
        counts_for_hours=counts,
    )


def _uses(n: AuditNode) -> bool:
    return bool(n.applied) or any(map(_uses, n.children))


def _met(p: ProgramAudit) -> bool:
    """Whether finished and current work covers every requirement and every hours rule."""
    return all(n.status in _SATISFIED for n in p.requirements if not n.optional) and all(
        h.met is not False or round(h.earned + h.in_progress, 3) >= h.required for h in p.hours
    )


def _keys(pid: str, nodes: tuple[AuditNode, ...]) -> set[str]:
    done = {f"{pid}/{n.id}" for n in nodes if n.status in _SATISFIED}
    return done.union(*(_keys(pid, n.children) for n in nodes))


class _Report:
    def __init__(
        self,
        problem: Problem,
        assignment: Assignment,
        p: Program,
        warnings: list[str],
        best: ProgramAudit | None,
    ) -> None:
        self.problem = problem
        self.data = problem.ledger
        self.assignment = assignment
        self.p = p
        self.warnings = warnings
        self.slots = {k: s for k, s in problem.slots.items() if s.program == p.id}
        self.ids = {k: {i for u in assignment.selected[k] for i in u.ids} for k in self.slots}
        self.owner: dict[str, str] = {}
        self.best = best
        # Rules that advisor decisions alone would settle.
        self.settled = _keys(p.id, best.requirements) if best else set[str]()
        self.degree: set[str] = set()
        for k, s in self.slots.items():
            if not s.prerequisite:
                self.degree.update(self.ids[k])
            if s.contributes:
                for i in self.ids[k]:
                    self.owner.setdefault(i, k)

    def total(self, ids: set[str]) -> int:
        return sum(self.data.singles[i].hours for i in ids)

    def demand(self, s: Slot) -> int:
        if not (isinstance(s.node, CreditsNode) and s.node.fill_to_total):
            return s.demand
        others = {
            i
            for k, t in self.slots.items()
            if not t.prerequisite and k != s.key
            for i in self.ids[k]
        }
        needs = [s.demand, ticks(self.p.total_hours.min) - self.total(others)]
        for a in () if s.reuse else s.ancestors:
            inside = {i for k in self.inside(a) if k != s.key for i in self.ids[k]}
            needs.append(self.block_minimum(self.slots[a]) - self.total(inside))
        return max(needs)

    def block_minimum(self, s: Slot) -> int:
        unread = self.assignment.active.intersection(self.problem.unread(s.key))
        return 0 if unread else s.block_minimum

    def inside(self, key: str) -> list[str]:
        return [k for k, t in self.slots.items() if key in t.ancestors and not t.reuse]

    def node(self, k: str) -> AuditNode:
        s = self.slots[k]
        n = s.node
        children = tuple(self.node(c) for c in s.children)
        active = k in self.assignment.active
        courses = tuple(_course(self.data, i, self.owner.get(i) == k) for i in sorted(self.ids[k]))
        count = len(self.assignment.selected[k])
        hours = self.total(self.ids[k])
        demand = self.demand(s)
        pending = any(c.in_progress for c in courses)
        progress = bool(count)
        missing = 0
        if isinstance(n, AllNode | AnyNode):
            hours = self.total({i for j in self.inside(k) for i in self.ids[j]})
            needed = n.n if isinstance(n, AnyNode) else sum(not c.optional for c in children)
            relevant = [
                c
                for key, c in zip(s.children, children, strict=True)
                if key in self.assignment.active and (isinstance(n, AnyNode) or not c.optional)
            ]
            missing = needed - sum(c.status in _SATISFIED for c in relevant)
            pending = any(c.status == "in_progress" for c in relevant)
            progress = any(
                c.status in _SATISFIED or c.status == "partial" or c.hours_applied for c in relevant
            )
        elif isinstance(n, ManualNode):
            missing = int(not self.problem.approved)
        elif isinstance(n, AttestNode):
            missing = int(k not in self.data.request.attested)
        elif isinstance(n, CreditsNode):
            missing = max(0, demand - hours)
        else:
            missing = (n.n if isinstance(n, CountNode) else 1) - count

        below_minimum = hours < self.block_minimum(s)
        status: AuditStatus
        if active and not missing and not below_minimum:
            status = "in_progress" if pending else "complete"
        elif isinstance(n, ManualNode) or k in self.settled:
            status = "needs_review"
        elif progress:
            status = "partial"
        else:
            status = "not_started"
        fallback = active and n.fallback and (progress or status in _SATISFIED)
        if fallback:
            parent = self.slots[s.ancestors[-1]] if s.ancestors else s
            replaced = sorted(
                {
                    code
                    for c in parent.children
                    if not self.slots[c].node.fallback
                    for code in referenced_courses(self.slots[c].node)
                }
            )
            target = " or ".join(replaced) or parent.node.label
            used = sorted(
                {
                    self.data.records[i].code
                    for j, t in self.slots.items()
                    if j == k or k in t.ancestors
                    for i in self.ids[j]
                }
            )
            replacement = ", ".join(used) or n.label
            self.warnings.append(
                f"{self.p.title}: Confirm the substitution of {replacement} "
                f"for {target} with your advisor."
            )
        if s.reuse:
            hours = 0
        elif isinstance(n, AllNode | AnyNode) and n.hours:
            hours = min(hours, ticks(n.hours.max))
        elif isinstance(n, CreditsNode | CourseNode | CountNode):
            hours = min(hours, demand)
        remaining = gap(s, status, missing)
        if below_minimum and not missing and status != "needs_review":
            remaining = f"Take {(demand - hours) / SCALE:g} more hours in {n.label}."
        return AuditNode(
            id=n.id,
            label=n.label,
            type=n.type,
            component=s.component,
            status=status,
            optional=n.optional,
            applied=courses,
            hours_required=demand / SCALE if demand or isinstance(n, CreditsNode) else None,
            hours_applied=hours / SCALE,
            remaining=remaining,
            suggestions=suggestions(self.data, s) if status in ("partial", "not_started") else (),
            note=n.note,
            used_fallback=fallback,
            children=children,
        )

    def summary(self) -> tuple[list[HoursResult], int]:
        results = []
        p = self.p
        regs = self.data.catalog.regulations
        resident = {i for i in self.degree if self.data.records[i].origin == "usc"}

        def add(label: str, goal: float, ids: set[str], *, unknown: bool = False) -> None:
            earned = (
                self.total({i for i in ids if self.data.records[i].status == "completed"}) / SCALE
            )
            pending = round(self.total(ids) / SCALE - earned, 3)
            # Too few hours is too few, whatever an advisor could still confirm.
            unknown = unknown and round(earned + pending, 3) >= goal
            results.append(
                HoursResult(
                    label=label,
                    required=goal,
                    earned=earned,
                    in_progress=pending,
                    met=None if unknown else earned >= goal,
                )
            )

        add("Degree hours" if p.kind == "major" else "Minor hours", p.total_hours.min, self.degree)
        core = [
            k for k, s in self.slots.items() if s.contributes and s.component == "carolina_core"
        ]
        if core:
            used = {i for k in core for i in self.ids[k]}
            add("Carolina Core hours", self.data.catalog.core.minimum_hours, used)
        # A rule that adds no hours, such as INF met by ENGL 102, still makes an overlay.
        uses = Counter(
            i
            for k, s in self.slots.items()
            if s.component == "carolina_core" and not s.prerequisite
            for i in self.ids[k]
        )
        if p.kind == "major":
            minimum = regs.residency_for(p)
            if minimum is None:
                self.warnings.append(f"{p.title}: Ask an advisor to confirm the residency minimum.")
            add("Hours in residence", minimum or 0, resident, unknown=minimum is None)
            used = set().union(*(u.ids for us in self.assignment.selected.values() for u in us))
            credit = self.data.singles.keys() - self.data.idle(used).keys()
            transfer = any(self.data.records[i].origin == "transfer" for i in credit)
            if transfer:
                self.warnings.append(
                    f"{p.title}: Transfer credit is present. Ask an advisor to verify "
                    "that the last 25% of degree hours will be in residence."
                )
            add("Last 25% in residence", p.total_hours.min / 4, resident, unknown=transfer)

        section = [k for k, s in self.slots.items() if s.contributes and s.component == p.kind]
        if section:
            part = {i for k in section for i in self.ids[k]}
            demand = sum(
                self.slots[k].demand
                for k in section
                if not self.slots[k].ancestors and not self.slots[k].optional
            )
            fraction = (
                regs.major_residency_share if p.kind == "major" else regs.minor_residency_share
            )
            base = max(
                demand / SCALE,
                self.total(part) / SCALE,
                p.total_hours.min if p.kind == "minor" else 0,
            )
            add(f"{p.kind.title()} hours in residence", fraction * base, resident & part)
        return results, sum(n > 1 for n in uses.values())

    def build(self) -> ProgramAudit:
        p = self.p
        roots = tuple(
            self.node(f"{p.id}/{n.id}")
            for n in (*((p.prerequisites,) if p.prerequisites else ()), *p.requirements)
        )
        grades = []
        for rule in p.gpa_rules:
            grade, left_out = gpa(self.problem, self.assignment, p.id, rule)
            grades.append(grade)
            if left_out:
                self.warnings.append(
                    f"{p.title}: {rule.label} does not include {', '.join(left_out)}. "
                    "Ask an advisor whether it should."
                )
        hours, overlays = self.summary()

        def reviews(n: AuditNode) -> int:
            if n.optional or n.status in _SATISFIED:
                return 0
            if not n.children:
                return int(n.status == "needs_review")
            return max(
                int(n.status == "needs_review"),
                sum(reviews(c) for c in n.children if f"{p.id}/{c.id}" in self.assignment.active),
            )

        count = (
            sum(reviews(r) for r in roots)
            + sum(h.met is None for h in hours)
            + sum(g.met is None and g.actual is not None for g in grades)
        )
        result = ProgramAudit(
            program_id=p.id,
            title=p.title,
            kind=p.kind,
            status="partial",
            trust=p.trust,
            trust_note=p.trust_note,
            requirements=roots,
            gpa=tuple(grades),
            hours=tuple(hours),
            overlays_used=overlays,
            review_count=count,
            sources=p.sources,
        )
        started = any(self.ids.values())
        # The audit in which nothing is left to take: this one, or this one once approved.
        done = next((r for r in (result, self.best) if r and _met(r)), None)
        if done is self.best is not None:
            count = max(count, 1)
        status: AuditStatus
        if done is None or any(g.met is False for g in grades):
            status = "partial" if started else "not_started"
        else:
            pending = any(n.status == "in_progress" for n in done.requirements if not n.optional)
            pending = pending or any(h.met is False for h in done.hours)
            # With no grades to come, a GPA without graded courses is a question too.
            ungraded = [g.label for g in grades if g.met is None and g.actual is None]
            taken = started or any(map(_uses, done.requirements))
            if ungraded and taken and not pending:
                count += len(ungraded)
                self.warnings.append(
                    f"{p.title}: No graded courses count toward {' or '.join(ungraded)}. "
                    "Ask an advisor to confirm the minimum is met."
                )
            if count:
                status = "needs_review"
            elif ungraded and not taken:
                status = "not_started"
            else:
                status = "in_progress" if pending else "complete"
        return result.model_copy(update={"status": status, "review_count": count})


def evaluate(problem: Problem, assignment: Assignment) -> AuditResult:
    data = problem.ledger
    best: dict[str, ProgramAudit] = {}
    if assignment.best:
        ideal = evaluate(problem.best_case(), assignment.best)
        best = {p.program_id: p for p in ideal.programs}
    warnings = list(data.warnings)
    forgiven = {
        min(data.index.aliases(r.code)) for r in data.records.values() if r.excluded_from_gpa
    }
    if len(forgiven) > data.catalog.regulations.max_forgiven_courses:
        warnings.append("More courses marked forgiven than allowed. Check with your advisor.")
    programs = []
    for p in data.programs:
        warnings.extend(repeat_warnings(data, p))
        programs.append(_Report(problem, assignment, p, warnings, best.get(p.id)).build())
    used = {i for units in assignment.selected.values() for unit in units for i in unit.ids}
    idle = data.idle(used)
    warnings.extend(
        f"Record {rid}: {reason}. No degree credit applied." for rid, reason in idle.items()
    )
    return AuditResult(
        year=data.request.year,
        programs=tuple(programs),
        unused=tuple(_course(data, i, False) for i in data.singles if i not in used | idle.keys()),
        warnings=tuple(dict.fromkeys(warnings)),
        data_updated_at=data.catalog.updated_at,
        disclaimer="This is an unofficial audit. Confirm requirements with your advisor. "
        "A bulletin is valid for eight years.",
    )
