"""Independent postconditions on a reported audit. No CP-SAT/model helpers."""

from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator
from math import isclose

from gamecock.audit.evaluate import evaluate
from gamecock.audit.normalize import SCALE, Ledger
from gamecock.audit.problem import Assignment, Problem, Slot
from gamecock.courses import term_key
from gamecock.domain.base import number_of
from gamecock.domain.catalog import Program, ScopeRef
from gamecock.domain.grades import (
    GRADE_POINTS,
    counts_in_gpa,
    earns_credit,
    meets_minimum,
    normalize_grade,
)
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CoreOutcome,
    CountNode,
    CourseNode,
    CreditsNode,
    ManualNode,
    iter_nodes,
)
from gamecock.domain.results import AuditNode, AuditResult, ProgramAudit


class AuditViolation(RuntimeError):
    """A failed invariant is an internal failure, never a student-facing diagnosis."""


def _require(condition: bool, rule: str) -> None:
    if not condition:
        raise AuditViolation(rule)


def _flat(nodes: Iterable[AuditNode]) -> Iterator[AuditNode]:
    for n in nodes:
        yield n
        yield from _flat(n.children)


def _short(p: ProgramAudit) -> bool:
    """Whether finished and current work leaves a requirement or an hours rule open."""
    return any(
        n.status not in ("complete", "in_progress") for n in p.requirements if not n.optional
    ) or any(h.met is False and round(h.earned + h.in_progress, 3) < h.required for h in p.hours)


def _ledger(data: Ledger) -> None:
    credited: Counter[str] = Counter()
    for rid, u in data.singles.items():
        r = data.records[rid]
        courses = data.index.equivalents(r.code)
        _require(
            bool(courses)
            and not r.superseded
            and (
                r.status == "in_progress"
                or (r.status == "completed" and earns_credit(r.grade or "", r.origin, r.term))
            ),
            "unearned credit",
        )
        _require(
            (number_of(r.code) or 0) > data.catalog.regulations.max_remedial_number
            or any(
                u.codes.intersection((n.course,))
                if isinstance(n, CourseNode)
                else isinstance(n, CountNode | CreditsNode)
                and u.codes.intersection(n.filter.courses)
                for p in data.programs
                for root in (*p.requirements, *filter(None, (p.prerequisites,)))
                for n in iter_nodes(root)
            ),
            "level",
        )
        _require(
            u.hours / SCALE <= r.hours and data.index.aliases(r.code) == u.codes, "credit amount"
        )
        equivalent = min(u.codes)
        if rid in data.retakes:
            old = data.singles[data.retakes[rid]]
            _require(r.status == "in_progress" and u.codes == old.codes, "retake")
            continue
        _require(equivalent not in credited or any(c.repeatable for c in courses), "repeat")
        credited[equivalent] += u.hours
        for c in courses:
            if c.max_degree_hours is not None:
                _require(credited[equivalent] / SCALE <= c.max_degree_hours, "repeat cap")
            for name in c.mutually_exclusive_with:
                _require(not any(name in v.codes for v in data.singles.values()), "exclusion")
        core = [
            x
            for c in courses
            for x in c.core
            if not r.term or term_key(x.effective_from) <= term_key(r.term)
        ]
        _require(
            {x.outcome for x in core} == u.outcomes
            and {(x.outcome, t) for x in core for t in x.overlay_with} == u.overlays,
            "effective term",
        )


class _Verifier:
    def __init__(self, problem: Problem, assignment: Assignment, result: AuditResult) -> None:
        self.problem = problem
        self.data = problem.ledger
        self.slots = problem.slots
        self.a = assignment
        self.warnings = result.warnings
        self.ids: dict[str, set[str]] = {}
        # What advisor decisions alone would settle, shown by a second, equally checked audit.
        self.best: dict[str, ProgramAudit] = {}
        if assignment.best:
            easier = problem.best_case()
            ideal = evaluate(easier, assignment.best)
            check(easier, assignment.best, ideal)
            for now, then in zip(result.programs, ideal.programs, strict=True):
                _require(_short(now) or not _short(then), "best case undoes a program")
                self.best[then.program_id] = then
        self.nodes: dict[str, AuditNode] = {}

        def register(pid: str, n: AuditNode) -> None:
            key = f"{pid}/{n.id}"
            _require(key not in self.nodes, "duplicate node")
            self.nodes[key] = n
            self.ids[key] = {x.record_id for x in n.applied}
            for child in n.children:
                register(pid, child)

        for p in result.programs:
            for root in p.requirements:
                register(p.program_id, root)
        _require(
            self.nodes.keys() == self.slots.keys() == assignment.selected.keys(), "missing node"
        )
        _require(problem.choices <= assignment.active <= self.nodes.keys(), "student choices")
        unused = set(self.data.singles).difference(*self.ids.values())
        idle = set()
        for new, old in self.data.retakes.items():
            _require(bool({new, old} & unused), "credit for two attempts")
            idle.add(new if new in unused else old)
        unused -= idle
        self.credit = self.data.singles.keys() - idle
        _require([x.record_id for x in result.unused] == sorted(unused), "unused records")
        for rid in self.data.records.keys() - self.data.singles.keys() | idle:
            _require(
                any(w.startswith(f"Record {rid}: ") for w in result.warnings), "silent exclusion"
            )
        for x in result.unused:
            r = self.data.records[x.record_id]
            _require(
                x.code == r.code
                and x.hours == self.data.singles[r.id].hours / SCALE
                and x.in_progress == (r.status == "in_progress"),
                "unused credit",
            )

    def hours(self, ids: set[str]) -> float:
        return sum(self.data.singles[i].hours for i in ids) / SCALE

    def minimum(self, s: Slot) -> float:
        """A group's published hours, unless a rule accepted unread hides some of them."""
        n = s.node
        if s.reuse or not isinstance(n, AllNode | AnyNode) or not n.hours:
            return 0
        unread = any(
            s.key in self.slots[k].ancestors
            and isinstance(self.slots[k].node, ManualNode)
            and not (self.slots[k].optional or self.slots[k].reuse)
            for k in self.a.active
        )
        return 0 if unread and self.problem.approved else n.hours.min

    def settled(self, pid: str) -> set[str]:
        found = set[str]()
        waiting = list(self.best[pid].requirements) if pid in self.best else []
        while waiting:
            n = waiting.pop()
            waiting.extend(n.children)
            if n.status in ("complete", "in_progress"):
                found.add(f"{pid}/{n.id}")
        return found

    def node(self, p: Program, s: Slot) -> None:
        key, n = s.key, s.node
        out = self.nodes[key]
        units = self.a.selected[key]
        active = key in self.a.active
        _require(
            out.component == s.component and out.type == n.type and out.optional == n.optional,
            "requirement identity",
        )
        _require(
            [c.id for c in out.children] == [self.slots[k].node.id for k in s.children],
            "requirement tree",
        )
        _require(active or not units, "inactive assignment")
        _require(active or bool(s.ancestors), "inactive root")
        ids = [i for u in units for i in u.ids]
        _require(
            len(ids) == len(set(ids)) and sorted(ids) == sorted(x.record_id for x in out.applied),
            "assignment mismatch",
        )
        for x in out.applied:
            _require(x.record_id in self.data.singles, "missing credit")
            r = self.data.records[x.record_id]
            _require(
                x.code == r.code
                and x.hours == self.data.singles[r.id].hours / SCALE
                and x.in_progress == (r.status == "in_progress"),
                "applied credit",
            )
            _require(
                r.status == "in_progress"
                or meets_minimum(r.grade or "", s.minimum, r.origin, r.term)
                in ((True, None) if self.problem.approved else (True,)),
                "minimum grade",
            )
            _require(not x.counts_for_hours or not (s.reuse or s.prerequisite), "non-credit use")
        for u in units:
            singles = [self.data.singles[i] for i in u.ids]
            codes = frozenset().union(*(v.codes for v in singles))
            outcomes = frozenset().union(*(v.outcomes for v in singles))
            _require(u.hours == sum(v.hours for v in singles), "unit hours")
            listed = {n.course} if isinstance(n, CourseNode) else set[str]()
            if isinstance(n, CreditsNode | CountNode):
                listed.update(n.filter.courses)
            for i in u.ids:
                level = number_of(self.data.records[i].code) or 999
                if level <= self.data.catalog.regulations.max_remedial_number:
                    _require(bool(self.data.singles[i].codes & listed), "level")
            if isinstance(n, CourseNode):
                _require(len(singles) == 1 and n.course in codes, "named course")
            elif isinstance(n, CreditsNode | CountNode):
                if len(singles) != 1:
                    _require(
                        n.filter.bundle_companions
                        and len(singles) == 2
                        and bool(singles[0].companions & singles[1].codes),
                        "bundle",
                    )
                _require(
                    n.filter.matches(codes, hours=u.hours / SCALE, outcomes=outcomes), "filter"
                )
            else:
                raise AuditViolation("credit on a non-course rule")

        pending = any(x.in_progress for x in out.applied)
        demand = s.demand / SCALE
        hours = self.hours(set(ids))
        if isinstance(n, AllNode | AnyNode):
            on = set(s.children) & self.a.active
            _require(active or not on, "inactive subtree")
            if isinstance(n, AllNode):
                _require(len(on) == len(s.children) * active, "all activation")
                on = {c for c in on if not self.nodes[c].optional}
                required = len(on)
            else:
                _require(
                    len(on) == n.n * active and all(not self.nodes[c].optional for c in on),
                    "any limit",
                )
                required = n.n
                free = {c for c in s.children if not self.nodes[c].optional}
                free -= self.problem.choices
                known = {c for c in free if not self.problem.undecidable(c)}
                _require(on & free <= known or known <= on, "undecidable alternative")
            complete = (
                sum(self.nodes[k].status in ("complete", "in_progress") for k in on) >= required
            )
            pending = any(self.nodes[k].status == "in_progress" for k in on)
            hours = self.hours(
                {
                    i
                    for k, t in self.slots.items()
                    if key in t.ancestors and not t.reuse
                    for i in self.ids[k]
                }
            )
            complete = complete and hours >= self.minimum(s)
        elif isinstance(n, CreditsNode):
            if n.fill_to_total:
                others = {
                    i
                    for k, t in self.slots.items()
                    if t.program == p.id and k != key and not t.prerequisite
                    for i in self.ids[k]
                }
                demand = max(n.required_hours, round(p.total_hours.min - self.hours(others), 3))
                for a in s.ancestors:
                    if not s.reuse:
                        inside = {
                            i
                            for k, t in self.slots.items()
                            if a in t.ancestors and k != key and not t.reuse
                            for i in self.ids[k]
                        }
                        demand = max(
                            demand, round(self.minimum(self.slots[a]) - self.hours(inside), 3)
                        )
            complete = hours >= demand
            _require(
                all(round(hours - u.hours / SCALE, 3) < demand for u in units), "surplus credit"
            )
        elif isinstance(n, ManualNode):
            complete = self.problem.approved
        elif isinstance(n, AttestNode):
            complete = key in self.data.request.attested
        else:
            limit = n.n if isinstance(n, CountNode) else 1
            _require(len(units) <= limit, "course count")
            if isinstance(n, CountNode) and n.applied_in:
                others = {
                    i
                    for k, t in self.slots.items()
                    if k != key
                    and t.program == p.id
                    and t.component == n.applied_in
                    and not (t.reuse or t.prerequisite)
                    for i in self.ids[k]
                }
                _require(set(ids) <= others, "applied elsewhere")
            complete = len(units) == limit
        if s.reuse:
            hours = 0
        elif n.hours and isinstance(n, AllNode | AnyNode):
            hours = min(hours, n.hours.max)
        elif isinstance(n, CourseNode | CountNode | CreditsNode):
            hours = min(hours, demand)
        _require(
            (out.hours_required or 0) == demand and out.hours_applied == hours, "capped progress"
        )
        _require(
            (out.status == "complete") == bool(active and complete and not pending)
            and (out.status == "in_progress") == bool(active and complete and pending),
            "completion",
        )
        decision = isinstance(n, ManualNode) or key in self.settled(p.id)
        _require(
            (out.status == "needs_review") == (decision and not (active and complete)),
            "advisor decision",
        )
        _require(
            out.used_fallback
            == bool(
                n.fallback
                and active
                and (
                    complete
                    or out.hours_applied
                    or ids
                    or any(
                        c.status in ("complete", "in_progress", "partial") or c.hours_applied
                        for c in out.children
                    )
                )
            ),
            "substitution",
        )

    def scope(self, p: Program, ref: ScopeRef) -> set[str]:
        ids = set[str]()
        for k, t in self.slots.items():
            if t.prerequisite or t.reuse:
                continue
            if (ref.where == "this" and t.program != p.id) or (
                ref.where == "others" and t.program == p.id
            ):
                continue
            if ref.node_id:
                if f"{p.id}/{ref.node_id}" not in (*t.ancestors, k):
                    continue
            elif ref.component != t.component:
                continue
            ids.update(self.ids[k])
        return ids

    def overlay(self, rid: str, uses: list[Slot]) -> None:
        _require(len(uses) == 2, "overlay size")
        u = self.data.singles[rid]
        allowed = {r.outcome for r in self.data.catalog.core.outcomes if r.overlay_allowed}
        options = []
        for s in uses:
            areas = set[CoreOutcome]()
            if isinstance(s.node, CreditsNode | CountNode):
                areas.update(s.node.filter.outcomes)
            if not areas:
                path = (*(self.slots[k].node for k in s.ancestors), s.node)
                areas.update([n.core_area for n in path if n.core_area][-1:])
            options.append(u.outcomes & areas)
        _require(
            any(
                a != b
                and {a, b} & allowed
                and ((a in options[0] and b in options[1]) or (a in options[1] and b in options[0]))
                for a, b in u.overlays
            ),
            "overlay pair",
        )

    def program(self, p: Program, result: ProgramAudit) -> None:
        regs = self.data.catalog.regulations
        _require(not set(p.excluded_with).intersection(self.data.request.program_ids), "excluded")
        sections: dict[str, list[Slot]] = defaultdict(list)
        counts: Counter[str] = Counter()
        prereq: Counter[str] = Counter()
        degree = set[str]()
        own = [s for s in self.slots.values() if s.program == p.id]
        for s in own:
            self.node(p, s)
            if not s.prerequisite:
                degree.update(self.ids[s.key])
            if s.reuse:
                continue
            if s.prerequisite:
                prereq.update(self.ids[s.key])
                continue
            for x in self.nodes[s.key].applied:
                sections[x.record_id].append(s)
                counts[x.record_id] += int(x.counts_for_hours)
        _require(all(n == 1 for n in prereq.values()), "prerequisite reuse")
        core = set[str]()
        overlaid: Counter[str] = Counter()
        for s in own:
            if s.component == "carolina_core" and s.reuse and not s.prerequisite:
                overlaid.update(self.ids[s.key])
        for rid, uses in sections.items():
            _require(counts[rid] == 1, "credit counted twice or lost")
            parts = [s.component for s in uses]
            exclusive = set(parts).intersection(regs.exclusive_components)
            _require(
                len(exclusive) <= 1 and ("elective" not in parts or len(parts) == 1), "overlap"
            )
            if "carolina_core" in parts:
                core.add(rid)
            for component, n in Counter(parts).items():
                if n > 1:
                    _require(component == "carolina_core", "duplicate component credit")
                    self.overlay(rid, [s for s in uses if s.component == component])
            overlaid[rid] += parts.count("carolina_core")
        _require(max(overlaid.values(), default=0) <= 2, "overlay size")
        overlays = sum(n == 2 for n in overlaid.values())
        _require(
            overlays == result.overlays_used <= self.data.catalog.core.max_overlays, "overlay cap"
        )
        for rule in p.sharing:
            _require(
                len(self.scope(p, rule.a) & self.scope(p, rule.b)) <= rule.max_courses, "sharing"
            )

        def verify_hours(label: str, ids: set[str], required: float, unknown: bool = False) -> None:
            rows = [h for h in result.hours if h.label == label]
            _require(len(rows) == 1, "missing policy")
            h = rows[0]
            earned = {i for i in ids if self.data.records[i].status == "completed"}
            unknown = unknown and round(h.earned + h.in_progress, 3) >= required
            _require(
                h.required == required
                and h.earned == self.hours(earned)
                and h.in_progress == self.hours(ids - earned)
                and h.met == (None if unknown else h.earned >= required),
                "hours or residency",
            )

        verify_hours(
            "Degree hours" if p.kind == "major" else "Minor hours", degree, p.total_hours.min
        )
        if any(s.component == "carolina_core" and not (s.prerequisite or s.reuse) for s in own):
            verify_hours("Carolina Core hours", core, self.data.catalog.core.minimum_hours)
        resident = {i for i in degree if self.data.records[i].origin == "usc"}
        if p.kind == "major":
            band = next(
                (
                    b.minimum_hours
                    for b in regs.residency
                    if b.total_hours.min <= p.total_hours.min <= b.total_hours.max
                ),
                None,
            )
            verify_hours("Hours in residence", resident, band or 0, band is None)
            verify_hours(
                "Last 25% in residence",
                resident,
                p.total_hours.min / 4,
                any(self.data.records[i].origin == "transfer" for i in self.credit),
            )
        part = [s for s in own if s.component == p.kind and not (s.prerequisite or s.reuse)]
        if part:
            sub = {i for s in part for i in self.ids[s.key]}
            base = max(
                self.hours(sub),
                sum(s.demand for s in part if not s.ancestors and not s.optional) / SCALE,
            )
            if p.kind == "minor":
                base = max(base, p.total_hours.min)
            share = regs.major_residency_share if p.kind == "major" else regs.minor_residency_share
            verify_hours(f"{p.kind.title()} hours in residence", sub & resident, share * base)
        self.gpa(p, result)
        self.status(p, result)

    def status(self, p: Program, result: ProgramAudit) -> None:
        def current(r: ProgramAudit) -> bool:
            return any(n.status == "in_progress" for n in r.requirements if not n.optional) or any(
                h.met is False for h in r.hours
            )

        def reviews(n: AuditNode) -> int:
            if n.optional or n.status in ("complete", "in_progress"):
                return 0
            below = sum(reviews(c) for c in n.children if f"{p.id}/{c.id}" in self.a.active)
            return max(below, int(n.status == "needs_review"))

        best = self.best.get(p.id)
        applied = any(self.ids[s.key] for s in self.slots.values() if s.program == p.id)
        doubts = (
            sum(reviews(r) for r in result.requirements)
            + sum(h.met is None for h in result.hours)
            + sum(g.met is None and g.actual is not None for g in result.gpa)
        )
        advised = _short(result) and best is not None and not _short(best)
        work_left = (_short(result) and not advised) or any(g.met is False for g in result.gpa)
        if advised:
            doubts = max(doubts, 1)
        done = best if advised and best else result
        waiting = current(done)
        taken = applied or any(n.applied for n in _flat(done.requirements))
        ungraded = sum(g.met is None and g.actual is None for g in result.gpa)
        if taken and not work_left and not waiting:
            doubts += ungraded
        _require(result.review_count == doubts, "review count")
        if work_left:
            expected = "partial" if applied else "not_started"
        elif doubts:
            expected = "needs_review"
        elif ungraded and not taken:
            expected = "not_started"
        else:
            expected = "in_progress" if waiting else "complete"
        _require(result.status == expected, f"program status is not {expected}")

    def gpa(self, p: Program, result: ProgramAudit) -> None:
        warnings = self.warnings
        _require(len(p.gpa_rules) == len(result.gpa), "missing GPA rule")
        for rule, out in zip(p.gpa_rules, result.gpa, strict=True):
            codes = set(rule.extra_courses)
            for name in rule.node_ids:
                root = f"{p.id}/{name}"
                for k, t in self.slots.items():
                    if k != root and root not in t.ancestors:
                        continue
                    codes.update(a.code for a in self.nodes[k].applied)
                    if k not in self.a.active:
                        continue
                    if isinstance(t.node, CourseNode):
                        codes.add(t.node.course)
                    elif isinstance(t.node, CountNode | CreditsNode):
                        codes.update(t.node.filter.courses)
            rows = [
                r
                for r in self.data.records.values()
                if r.status in ("no_credit", "completed")
                and counts_in_gpa(r.grade or "", r.origin)
                and (
                    not r.excluded_from_gpa
                    or (rule.scope == "nodes" and not rule.apply_forgiveness)
                )
                and (rule.scope == "institutional" or codes & self.data.index.aliases(r.code))
            ]
            left_out = any(
                w.startswith(f"{p.title}: {rule.label} does not include ") for w in warnings
            )
            total = sum(r.hours for r in rows)
            points = sum(r.hours * GRADE_POINTS[normalize_grade(r.grade or "")] for r in rows)
            _require(
                out.minimum == rule.minimum
                and (
                    (out.met is None and left_out)
                    or out.met == (round(points - total * rule.minimum, 9) >= 0 if total else None)
                )
                and (
                    isclose(out.actual, points / total)
                    if total and out.actual is not None
                    else not total and out.actual is None
                ),
                "GPA",
            )


def check(problem: Problem, assignment: Assignment, result: AuditResult) -> None:
    _ledger(problem.ledger)
    verifier = _Verifier(problem, assignment, result)
    _require(
        [p.id for p in problem.ledger.programs] == [r.program_id for r in result.programs],
        "program selection",
    )
    for p, r in zip(problem.ledger.programs, result.programs, strict=True):
        verifier.program(p, r)
