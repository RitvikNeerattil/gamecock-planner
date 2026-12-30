"""CP-SAT assignment only. Every objective must be certified before moving on."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import replace
from fractions import Fraction
from itertools import batched, combinations
from math import lcm

from ortools.sat.python import cp_model as cp

from gamecock.audit.normalize import SCALE, Unit, ticks
from gamecock.audit.problem import Assignment, Problem, Slot
from gamecock.domain.catalog import Program, ScopeRef
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CountNode,
    CourseNode,
    CreditsNode,
    ManualNode,
)

TIE_BREAK_LIMIT = 0.1


class SearchLimit(RuntimeError):
    """No verified optimum is available."""


def add_up(terms: Iterable[cp.LinearExpr]) -> cp.LinearExpr:
    return cp.LinearExpr.sum(list(terms))


class Model:
    def __init__(self, problem: Problem) -> None:
        self.problem = problem
        self.data = problem.ledger
        self.slots = problem.slots
        self.m = cp.CpModel()
        self.active = {k: self.m.new_bool_var("") for k in self.slots}
        self.complete = {k: self.m.new_bool_var("") for k in self.slots}
        self.vars: dict[str, list[tuple[Unit, cp.IntVar]]] = {}
        self.by_record: dict[str, dict[str, cp.IntVar]] = defaultdict(dict)
        # Always-required named courses of the majors, or of the minors when there is no major.
        self.named: list[cp.LinearExpr] = []
        self.gaps: dict[str, cp.LinearExpr] = {}
        self.policy_gaps: list[tuple[cp.IntVar, int, bool]] = []
        self.free_gaps: dict[str, cp.IntVar] = {}
        self.block_gaps: dict[str, cp.IntVar] = {}
        self.degree_gaps: list[cp.IntVar] = []
        self.residency_gaps: list[cp.IntVar] = []
        self.pending: list[cp.LinearExpr] = []
        self.specific: list[cp.LinearExpr] = []
        self.substitutions: list[cp.LinearExpr] = []
        self.spent = 0.0
        # Per program: required rules, and gaps that are zero once nothing is left to take.
        self.goals: dict[str, tuple[list[cp.IntVar], list[cp.IntVar]]] = {}
        for k, s in self.slots.items():
            if k in problem.choices or not s.ancestors:
                self.m.add(self.active[k] == 1)
            pairs = [(unit, self.m.new_bool_var("")) for unit in s.candidates]
            self.vars[k] = pairs
            uses: dict[str, list[cp.IntVar]] = defaultdict(list)
            for unit, v in pairs:
                self.m.add(v <= self.active[k])
                for rid in unit.ids:
                    uses[rid].append(v)
            for rid, vs in sorted(uses.items()):
                if len(vs) > 1:
                    self.m.add_at_most_one(vs)
                flag = self._used(vs)
                self.by_record[rid][k] = flag
                if not s.optional:
                    if self.data.records[rid].status == "in_progress":
                        # Finished work belongs in the requirements, pending work in electives.
                        self.pending.append(-(2 if s.specificity else 1) * flag)
                    # Free electives score nothing. Rewarding them would pack in as many
                    # short courses as fit, which is slow to prove and means nothing.
                    if s.specificity:
                        self.specific.append(s.specificity * flag)
        for new, old in self.data.retakes.items():
            attempts = [list(self.by_record[i].values()) for i in (new, old) if i in self.by_record]
            if len(attempts) == 2:
                self.m.add_at_most_one(self._used(flags) for flags in attempts)
        majors = {p.id for p in self.data.programs if p.kind == "major"}
        self.first = majors or {p.id for p in self.data.programs}
        for p in self.data.programs:
            for s in self.slots.values():
                if s.program == p.id:
                    self._node(s, p)
            blocks = [s for s in self.slots.values() if s.program == p.id and s.block_minimum]
            for s in sorted(blocks, key=lambda s: -len(s.ancestors)):
                self._block(s)
            self._policies(p)

    def _used(self, vs: list[cp.IntVar]) -> cp.IntVar:
        if len(vs) == 1:
            return vs[0]
        result = self.m.new_bool_var("")
        self.m.add_max_equality(result, vs)
        return result

    def _reached(self, value: cp.LinearExpr, goal: int | cp.LinearExpr) -> cp.IntVar:
        result = self.m.new_bool_var("")
        self.m.add(value >= goal).only_enforce_if(result)
        self.m.add(value < goal).only_enforce_if(~result)
        return result

    def _hours(self, keys: set[str], *, resident: bool = False) -> cp.LinearExpr:
        terms = []
        for rid, vs in self.by_record.items():
            if resident and self.data.records[rid].origin != "usc":
                continue
            flags = [v for k, v in vs.items() if k in keys]
            if flags:
                terms.append(self.data.singles[rid].hours * self._used(flags))
        return add_up(terms)

    def _allows_overlay(self, rid: str, a: str, b: str) -> bool:
        first, second = self.slots[a].node, self.slots[b].node
        if not (
            isinstance(first, CreditsNode | CountNode)
            and isinstance(second, CreditsNode | CountNode)
        ):
            return False
        unit = self.data.singles[rid]
        allowed = {r.outcome for r in self.data.catalog.core.outcomes if r.overlay_allowed}
        outcomes = unit.outcomes
        return any(
            x != y
            and (x in allowed or y in allowed)
            and ((x, y) in unit.overlays or (y, x) in unit.overlays)
            for x in outcomes.intersection(first.filter.outcomes)
            for y in outcomes.intersection(second.filter.outcomes)
        )

    def _atomic(self, p: Program) -> None:
        regs = self.data.catalog.regulations
        overlays = []
        for rid, vs in self.by_record.items():
            keys = [k for k in vs if self.slots[k].program == p.id and not self.slots[k].reuse]
            prereqs = [vs[k] for k in keys if self.slots[k].prerequisite]
            if len(prereqs) > 1:
                self.m.add_at_most_one(prereqs)
            degree = [k for k in keys if not self.slots[k].prerequisite]
            core = [
                k
                for k in vs
                if self.slots[k].program == p.id and self.slots[k].component == "carolina_core"
            ]
            for a, b in combinations(degree, 2):
                ca, cb = self.slots[a].component, self.slots[b].component
                if ca == cb == "carolina_core" and self._allows_overlay(rid, a, b):
                    continue
                if (
                    ca == cb
                    or "elective" in (ca, cb)
                    or (ca in regs.exclusive_components and cb in regs.exclusive_components)
                ):
                    self.m.add(vs[a] + vs[b] <= 1)
            if len(core) > 1:
                count = add_up(vs[k] for k in core)
                self.m.add(count <= 2)
                overlays.append(self._reached(count, 2))
        self.m.add(add_up(overlays) <= self.data.catalog.core.max_overlays)

    def _scope(self, pid: str, ref: ScopeRef) -> set[str]:
        if ref.node_id:
            root = f"{pid}/{ref.node_id}"
            return {
                k
                for k, s in self.slots.items()
                if s.contributes and (k == root or root in s.ancestors)
            }
        return {
            k
            for k, s in self.slots.items()
            if s.contributes
            and s.component == ref.component
            and (ref.where == "anywhere" or (s.program == pid) == (ref.where == "this"))
        }

    def _policies(self, p: Program) -> None:
        self._atomic(p)
        rules = [
            self.complete[k]
            for k, s in self.slots.items()
            if s.program == p.id and not s.ancestors and not s.optional
        ]
        before = len(self.policy_gaps), len(self.residency_gaps)
        for rule in p.sharing:
            a, b = self._scope(p.id, rule.a), self._scope(p.id, rule.b)
            shared = []
            for vs in self.by_record.values():
                left = [v for k, v in vs.items() if k in a]
                right = [v for k, v in vs.items() if k in b]
                if left and right:
                    shared.append(self._reached(self._used(left) + self._used(right), 2))
            self.m.add(add_up(shared) <= rule.max_courses)
        all_credit = {k for k, s in self.slots.items() if s.program == p.id and not s.prerequisite}
        self.degree_gaps.append(self._positive(ticks(p.total_hours.min) - self._hours(all_credit)))
        gaps = [self.degree_gaps[-1]]
        self.goals[p.id] = rules, gaps
        if p.kind == "major":
            here = 4 * self._hours(all_credit, resident=True)
            band = 4 * ticks(self.data.catalog.regulations.residency_for(p) or 0)
            # The last quarter is known to be resident only when no transfer credit counts.
            quarter = (1 - self._transferred()) * ticks(p.total_hours.min)
            self.residency_gaps.append(self._positive(band - here, quarter - here))
        degree = {k for k in all_credit if not self.slots[k].reuse}
        core = {k for k in degree if self.slots[k].component == "carolina_core"}
        if core:
            target = ticks(self.data.catalog.core.minimum_hours)
            self.policy_gaps.append(
                (
                    self._positive(target - self._hours(core) - self._remaining(core)),
                    1,
                    p.kind == "major",
                )
            )

        regs = self.data.catalog.regulations
        section = {k for k in degree if self.slots[k].component == p.kind}
        share = Fraction(
            str(regs.major_residency_share if p.kind == "major" else regs.minor_residency_share)
        ).limit_denominator()
        if section and share:
            demand = sum(
                self.slots[k].demand
                for k in sorted(section)
                if not self.slots[k].ancestors and not self.slots[k].optional
            )
            if p.kind == "minor":
                demand = max(demand, ticks(p.total_hours.min))
            total = self._hours(section)
            resident = self._hours(section, resident=True)
            # Keep the fractional requirements exact, even for half-credit policies.
            # A 100% rule cannot be repaired by adding resident hours after transfer.
            ratio = share / (1 - share) if share < 1 else Fraction(200 * 200 * SCALE + 1)
            denominator = lcm(share.denominator, ratio.denominator)
            covered = denominator * (resident + self._remaining(section))
            floor = int(denominator * share) * demand
            from_transfer = int(denominator * ratio) * (total - resident)
            gap = self._positive(floor - covered, from_transfer - covered)
            self.policy_gaps.append((gap, denominator, p.kind == "major"))
        gaps += [gap for gap, _, _ in self.policy_gaps[before[0] :]]
        gaps += self.residency_gaps[before[1] :]

    def _transferred(self) -> cp.IntVar | int:
        """Whether any transfer credit counts. A replaced attempt does not."""
        replaced = {old: new for new, old in self.data.retakes.items()}
        some: list[cp.LinearExpr] = []
        for rid in self.data.singles:
            if self.data.records[rid].origin != "transfer":
                continue
            if rid in self.data.retakes:
                some.append(self._applied(rid))
            elif rid in replaced:
                some.append(1 - self._applied(replaced[rid]))
            else:
                return 1
        if not some:
            return 0
        result = self.m.new_bool_var("")
        self.m.add_max_equality(result, some)
        return result

    def _applied(self, rid: str) -> cp.LinearExpr:
        flags = list(self.by_record[rid].values()) if rid in self.by_record else []
        return self._used(flags) + 0 if flags else cp.LinearExpr.sum([])

    def _goal(self, s: Slot) -> cp.LinearExpr:
        """Published hours of an active group, unless a rule inside has hours nobody knows."""
        unread = [self.active[k] for k in self.problem.unread(s.key)]
        waived = self._used(unread) if s.block_minimum and unread else 0
        return s.block_minimum * (self.active[s.key] - waived)

    def _block_hours(self, s: Slot) -> list[cp.IntVar]:
        if not s.block_minimum:
            return []
        return [self._reached(self._hours(self._inside(s)), self._goal(s))]

    def _inside(self, s: Slot) -> set[str]:
        return {k for k, t in self.slots.items() if s.key in t.ancestors and not t.reuse}

    def _block(self, s: Slot) -> None:
        """A block's published hours can ask for more than its rules leave by themselves."""
        inside = self._inside(s)
        goal = self._goal(s)
        if not s.optional:
            hours = self._hours(inside)
            free = add_up(v for k, v in self.free_gaps.items() if k in inside)
            gap = self._positive(goal - hours - self._remaining(inside) - free)
            self.gaps[s.key] = self.block_gaps[s.key] = gap

    def _remaining(self, keys: set[str]) -> cp.LinearExpr:
        return add_up(v for k, v in self.gaps.items() if k in keys)

    def _positive(self, *expressions: cp.LinearExpr) -> cp.IntVar:
        gap = self.m.new_int_var(0, 1 << 51, "")
        self.m.add_max_equality(gap, [0, *expressions])
        return gap

    def _alternatives(self, s: Slot, n: AnyNode) -> None:
        # Choices are binding, including a choice nested under an alternative.
        # Of the remaining places, fill as many as possible with decidable rules.
        forced = self.problem.choices.intersection(s.children)
        free = []
        for c in s.children:
            if self.slots[c].node.optional:
                self.m.add(self.active[c] == 0)
            elif c not in forced:
                free.append(c)
        known = [c for c in free if not self.problem.undecidable(c)]
        places = n.n - len(forced)
        self.m.add(add_up(self.active[c] for c in free) == places * self.active[s.key])
        self.m.add(
            add_up(self.active[c] for c in known) == min(places, len(known)) * self.active[s.key]
        )

    def _node(self, s: Slot, p: Program) -> None:
        k, n = s.key, s.node
        active, done = self.active[k], self.complete[k]
        pairs = self.vars[k]
        count = add_up(v for _, v in pairs)
        if isinstance(n, AnyNode):
            self._alternatives(s, n)
            enough = self._reached(add_up(self.complete[c] for c in s.children), n.n)
            self.m.add_min_equality(done, [enough, *self._block_hours(s)])
        elif isinstance(n, AllNode):
            for c in s.children:
                self.m.add(self.active[c] == active)
            required = [self.complete[c] for c in s.children if not self.slots[c].node.optional]
            self.m.add_min_equality(done, [active, *required, *self._block_hours(s)])
        elif isinstance(n, AttestNode):
            self.m.add(done == (active if k in self.data.request.attested else 0))
        elif isinstance(n, CourseNode | CountNode | CreditsNode):
            hours = add_up(unit.hours * v for unit, v in pairs)
            demand: int | cp.LinearExpr = s.demand
            if isinstance(n, CreditsNode):
                if n.fill_to_total:
                    others = {
                        key
                        for key, t in self.slots.items()
                        if t.program == p.id and not t.prerequisite and key != k
                    }
                    total = ticks(p.total_hours.min)
                    goals: list[tuple[int | cp.LinearExpr, set[str]]] = [(total, others)]
                    for a in () if s.reuse else s.ancestors:
                        inside = self._inside(self.slots[a]) - {k}
                        goals.append((self._goal(self.slots[a]), inside))
                    most = max(total, *(self.slots[a].block_minimum for a in (*s.ancestors, k)))
                    demand = self.m.new_int_var(s.demand, max(s.demand, most), "")
                    self.m.add_max_equality(
                        demand, [s.demand, *(goal - self._hours(keys) for goal, keys in goals)]
                    )
                self.m.add_min_equality(done, [active, self._reached(hours, demand)])
                # An atomic final course may overshoot, but no selected course can
                # be removed without dropping back below the hours requirement.
                for unit, v in pairs:
                    self.m.add(hours - unit.hours < demand).only_enforce_if(v)
            else:
                limit = n.n if isinstance(n, CountNode) else 1
                self.m.add(count <= limit)
                self.m.add(done == self._reached(count, limit))
            if s.optional:
                pass
            elif isinstance(n, CreditsNode):
                if n.fill_to_total:
                    unused = (1 - active) * 200 * SCALE
                    self.free_gaps[k] = self._positive(demand - hours - unused)
                else:
                    capped = self.m.new_int_var(0, max(s.demand, 200 * SCALE), "")
                    self.m.add_min_equality(capped, [hours, demand])
                    self.gaps[k] = s.demand * active - capped
            else:
                # Each missing course leaves its hours. A filled place leaves nothing,
                # even when the course is shorter than the published hours.
                self.gaps[k] = s.demand // limit * (limit * active - count)
                if isinstance(n, CourseNode) and s.obligation and p.id in self.first:
                    self.named.append(done)
        else:
            approved = isinstance(n, ManualNode) and self.problem.approved
            self.m.add(done == (active if approved else 0))
        if n.fallback:
            self.substitutions.append(-active)

    def optimize(self, limit: float, *, work_only: bool = False) -> Assignment:
        solver = cp.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.random_seed = 0
        solver.parameters.absolute_gap_limit = 0.0
        # The stronger relaxation proves the hours levels far sooner on real programs.
        solver.parameters.linearization_level = 2

        # The search can stall on its first assignment although an easy one exists: each named
        # course in its place and nothing else applied. Hints speed it up, never change it.
        placed: set[str] = set()
        for k, pairs in self.vars.items():
            s = self.slots[k]
            named = isinstance(s.node, CourseNode) and s.obligation and not s.optional
            for i, (unit, v) in enumerate(pairs):
                use = named and i == 0 and not placed.intersection(unit.ids)
                self.m.add_hint(v, use)
                if use:
                    placed.update(unit.ids)

        values: list[int] = []

        def keep() -> None:
            """Start the next level from this level's answer."""
            values[:] = solver.response_proto.solution
            self.m.clear_hints()  # type: ignore[no-untyped-call]
            for i, value in enumerate(values):
                self.m.add_hint(self.m.get_int_var_from_proto_index(i), value)

        # One budget covers every level, so a hard request cannot spend it several times over.
        def fix(objective: cp.LinearExpr) -> None:
            self.m.maximize(objective)
            solver.parameters.max_deterministic_time = max(limit - self.spent, 0.0)
            status = solver.solve(self.m)
            self.spent += solver.deterministic_time
            if status in (cp.FEASIBLE, cp.UNKNOWN):
                raise SearchLimit("Could not prove an optimal audit within the work limit.")
            if status != cp.OPTIMAL:
                raise RuntimeError("Invalid or infeasible audit model")
            self.m.add(objective == solver.value(objective))
            keep()

        def work(*, majors_only: bool) -> cp.LinearExpr:
            majors = {p.id for p in self.data.programs if p.kind == "major"}
            gaps = [
                g
                for k, g in self.gaps.items()
                if not majors_only or self.slots[k].program in majors
            ]
            policies = [(g, d) for g, d, major in self.policy_gaps if major or not majors_only]
            scale = lcm(*(d for _, d in policies))
            return scale * add_up(gaps) + add_up((scale // d) * g for g, d in policies)

        if self.named:
            fix(add_up(self.named))
        fix(-work(majors_only=False))
        if len({p.kind for p in self.data.programs}) > 1:
            fix(-work(majors_only=True))
        fix(-add_up([*self.degree_gaps, *self.free_gaps.values()]))
        if self.residency_gaps:
            fix(-add_up(self.residency_gaps))
        # A choice held in a plan has only one place, so it goes before a course that has more.
        held: list[cp.LinearExpr] = [
            v + 0 for rid in self.problem.reserved for v in self.by_record.get(rid, {}).values()
        ]
        tidy = () if work_only else (self.pending, self.specific)
        for terms in (held, self.substitutions, *tidy):
            if terms:
                fix(add_up(terms))
        # Every remaining assignment is equally good by the rules above, so this only picks one
        # of them the same way each time. No proof is needed: the search is deterministic, and
        # its best answer within the limit is kept.
        solver.parameters.max_deterministic_time = max(
            0.0, min(limit - self.spent, TIE_BREAK_LIMIT)
        )
        ordered = [vs[k] for _, vs in sorted(self.by_record.items()) for k in sorted(vs)]
        for block in batched(ordered, 40, strict=False):
            self.m.maximize(add_up((1 << i) * v for i, v in enumerate(reversed(block))))
            if solver.solve(self.m) in (cp.OPTIMAL, cp.FEASIBLE):
                keep()
            self.spent += solver.deterministic_time
            for v in block:
                self.m.add(v == values[v.index])
        self.finished = [
            pid
            for pid, (rules, gaps) in self.goals.items()
            if all(values[v.index] for v in rules) and not any(values[v.index] for v in gaps)
        ]
        return Assignment(
            frozenset(k for k, x in self.active.items() if values[x.index]),
            {k: tuple(u for u, v in pairs if values[v.index]) for k, pairs in self.vars.items()},
        )


def solve(problem: Problem, *, work_limit: float = 5.0, work_only: bool = False) -> Assignment:
    """``work_only`` stops once the work left is proven, for callers that need no tidy layout."""
    model = Model(problem)
    found = model.optimize(work_limit, work_only=work_only)
    if work_only or not problem.questions:
        return found
    # Whether advisor decisions are all that is left cannot be read off one rule at a time:
    # one course may be wanted in two places. So the best case is solved like any other audit.
    # A program that is finished today must stay finished, or the promise would be empty.
    easier = Model(problem.best_case())
    for pid in model.finished:
        rules, gaps = easier.goals[pid]
        for rule in rules:
            easier.m.add(rule == 1)
        for gap in gaps:
            easier.m.add(gap == 0)
    return replace(found, best=easier.optimize(work_limit - model.spent))
