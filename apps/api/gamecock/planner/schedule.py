"""Choose courses and their terms together, on top of the audit's own assignment model.

Sharing the model means a plan and an audit cannot read a requirement differently. The solver
only proposes a plan. ``review.py`` audits it again before anyone sees it.
"""

import re
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise

from ortools.sat.python import cp_model as cp

from gamecock.audit.normalize import SCALE, ticks
from gamecock.audit.problem import Problem
from gamecock.audit.solve import Model, add_up
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqExpr,
    PrereqOther,
    PrereqRange,
    iter_prereq_nodes,
)
from gamecock.domain.requirements import AllNode, AnyNode, AttestNode, ManualNode
from gamecock.domain.student import CourseRecord, PlanPreferences, TermLabel
from gamecock.planner.pool import Item, Pool
from gamecock.planner.terms import limit_for, season_of
from gamecock.prereq.evaluate import evaluate

MENTION = re.compile(r"\b[A-Z]{4} \d{3}[A-Z]{0,2}\b")
SOLVED = (cp.OPTIMAL, cp.FEASIBLE)
SEARCH_LIMIT = 4.0
POLISH_LIMIT = 0.6
# Weights that keep the parts of `effort` strictly in order.
HOUR_TICK = 10**6
SUBSTITUTION = 10**13

type Placed = tuple[tuple[Item, TermLabel], ...]


@dataclass(frozen=True)
class Outcome:
    kind: str  # "found", "infeasible" or "search_limit"
    placed: Placed = ()
    blockers: tuple[str, ...] = ()
    fewest_terms: bool = False
    relaxed: bool = False


def current_load(records: tuple[CourseRecord, ...], term: TermLabel) -> int:
    return sum(ticks(r.hours) for r in records if r.status == "in_progress" and r.term == term)


class _Plan(Model):
    """``terms=None`` drops every rule about time and asks only which courses are needed."""

    def __init__(
        self,
        pool: Pool,
        prefs: PlanPreferences,
        terms: tuple[TermLabel, ...] | None,
        *,
        strict: bool = True,
        explain: bool = False,
    ) -> None:
        super().__init__(pool.problem)
        self.pool = pool
        self.prefs = prefs
        self.terms = terms
        self.explain = explain
        self.guards: dict[int, str] = {}
        self.records = tuple(pool.base.records.values())
        self.shared = len(self.m.proto.variables)
        steps = range(len(terms) if terms else 1)
        # by[rid][t]: the course is finished or under way by the end of term t.
        self.by = {rid: [self.m.new_bool_var("") for _ in steps] for rid in pool.items}
        self.taken = {rid: row[-1] for rid, row in self.by.items()}
        self.escapes: list[cp.IntVar] = []
        self.shortfalls: list[cp.LinearExpr] = []
        for rid, row in self.by.items():
            for a, b in pairwise(row):
                self.m.add_implication(a, b)
            for flag in self.by_record.get(rid, {}).values():
                self.m.add_implication(flag, self.taken[rid])
        self._goals(strict)
        self._credit_once()
        for rid, item in pool.items.items():
            if item.course and item.course not in pool.conflicts:
                self._requirements_of(rid, item.course)
        self._time()

    # What the degree needs

    def _goals(self, strict: bool) -> None:
        for k, s in self.slots.items():
            if s.optional or isinstance(s.node, ManualNode | AttestNode):
                continue
            if not isinstance(s.node, AllNode | AnyNode):
                self.m.add(self.complete[k] >= self.active[k])
            elif s.node.hours and not s.reuse and not open_ended(self.problem, k):
                under = {
                    c
                    for c, t in self.slots.items()
                    if k in t.ancestors and not t.reuse and not isinstance(t.node, AllNode)
                }
                goal = ticks(s.node.hours.min) * self.active[k]
                self.shortfalls.append(self._positive(goal - self._hours(under)))
        self.shortfalls.extend(gap for gap, _, _ in self.policy_gaps)
        self.shortfalls.extend(self.total_gaps)
        for p in self.data.programs:
            band = next(
                (
                    b.minimum_hours
                    for b in self.data.catalog.regulations.residency
                    if b.total_hours.min <= p.total_hours.min <= b.total_hours.max
                ),
                0,
            )
            if p.kind == "major" and band:
                keys = {
                    k for k, s in self.slots.items() if s.program == p.id and not s.prerequisite
                }
                self.shortfalls.append(
                    self._positive(ticks(band) - self._hours(keys, resident=True))
                )
        if strict:
            for gap in self.shortfalls:
                self.m.add(gap == 0)

    def _credit_once(self) -> None:
        items = self.pool.items
        for rid, item in items.items():
            for old in item.replaces:
                for flag in self.by_record.get(old, {}).values():
                    self.m.add_implication(flag, ~self.taken[rid])
        rids = [r for r, i in items.items() if i.course]
        for n, a in enumerate(rids):
            names = self.pool.index.aliases(items[a].course or "")
            banned = self.pool.index.exclusions(items[a].course or "")
            for b in rids[n + 1 :]:
                other = items[b].course or ""
                if (
                    banned & self.pool.index.aliases(other)
                    or names & self.pool.index.exclusions(other)
                ):  # fmt: skip
                    self.m.add_bool_or(~self.taken[a], ~self.taken[b])
        # Interchangeable placeholders are used in order, so the search sees one of each plan.
        alike: dict[tuple[str, int], list[str]] = defaultdict(list)
        for rid, item in items.items():
            if item.leaf and not item.lock:
                alike[item.leaf, item.hours].append(rid)
        for group in alike.values():
            for x, y in pairwise(group):
                for first, second in zip(self.by[x], self.by[y], strict=True):
                    self.m.add_implication(second, first)

    # Prerequisites

    def _requirements_of(self, rid: str, code: str) -> None:
        for c in self.pool.index.equivalents(code):
            for expr, coreq in ((c.prerequisites, False), (c.corequisites, True)):
                if expr is None:
                    continue
                escapes: dict[int, cp.IntVar] = {}
                for t, var in enumerate(self.by[rid]):
                    ready = self._ready(expr, t, coreq, rid, escapes)
                    if ready is False:
                        self.m.add(var == 0)
                    elif ready is not True:
                        self.m.add_implication(var, ready)

    def _matches(self, expr: PrereqExpr, rid: str) -> list[str]:
        """Planned courses that satisfy one named condition."""
        found = []
        for other, item in self.pool.items.items():
            if other == rid or not item.course:
                continue
            names = self.pool.index.aliases(item.course)
            if isinstance(expr, PrereqRange):
                if any(expr.range.matches(n) for n in names):
                    found.append(other)
            elif not isinstance(expr, PrereqAll | PrereqAny | PrereqOther) and (
                expr.course in names
            ):
                found.append(other)
        return found

    def _ready(
        self, expr: PrereqExpr, t: int, coreq: bool, rid: str, escapes: dict[int, cp.IntVar]
    ) -> cp.IntVar | bool:
        """Whether a condition holds in term ``t``. Text we could not read never blocks."""
        if isinstance(expr, PrereqOther):
            return True
        if isinstance(expr, PrereqAll):
            parts = [self._ready(e, t, coreq, rid, escapes) for e in expr.items]
            if False in [p for p in parts if isinstance(p, bool)]:
                return False
            needed = [p for p in parts if not isinstance(p, bool)]
            if len(needed) < 2:
                return needed[0] if needed else True
            both = self.m.new_bool_var("")
            for p in needed:
                self.m.add_implication(both, p)
            return both
        if isinstance(expr, PrereqAny):
            readable = [e for e in expr.items if not isinstance(e, PrereqOther)]
            parts = [self._ready(e, t, coreq, rid, escapes) for e in readable]
            if True in [p for p in parts if isinstance(p, bool)]:
                return True
            options = [p for p in parts if not isinstance(p, bool)]
            if len(readable) < len(expr.items):
                # "MATH 142 or equivalent": the student may have the equivalent, but if the
                # plan holds MATH 142 anyway, it has to come first.
                if not options and not self.terms:
                    return True
                if id(expr) not in escapes:
                    way_out = escapes[id(expr)] = self.m.new_bool_var("")
                    self.escapes.append(way_out)
                    for e in readable:
                        if not isinstance(e, PrereqAll | PrereqAny):
                            for other in self._matches(e, rid):
                                self.m.add_implication(way_out, ~self.taken[other])
                options.append(escapes[id(expr)])
            return self._either(options)
        if self._recorded(expr, t, coreq):
            return True
        step = t if coreq or expr.concurrent or not self.terms else t - 1
        if step < 0:
            return False
        return self._either([self.by[other][step] for other in self._matches(expr, rid)])

    def _either(self, options: list[cp.IntVar]) -> cp.IntVar | bool:
        if len(options) < 2:
            return options[0] if options else False
        any_of = self.m.new_bool_var("")
        self.m.add_bool_or(~any_of, *options)
        return any_of

    def _recorded(self, expr: PrereqExpr, t: int, coreq: bool) -> bool:
        term = self.terms[t] if self.terms else None
        found = evaluate(expr, self.records, term, index=self.pool.index, corequisite=coreq)
        return found != "unmet"

    # Terms, loads and locks

    def _when(self, reason: str) -> list[cp.IntVar]:
        """Rules the student set can be switched off, to find which of them conflict."""
        if not self.explain:
            return []
        for i, known in self.guards.items():
            if known == reason:
                return [self.m.get_bool_var_from_proto_index(i)]
        guard = self.m.new_bool_var("")
        self.guards[guard.index] = reason
        return [guard]

    def _time(self) -> None:
        items = self.pool.items
        for rid, item in items.items():
            if item.lock:
                self.m.add(self.taken[rid] == 1).only_enforce_if(
                    self._when(f"{item.label} is locked in {item.lock.term}")
                )
        if not self.terms:
            return
        load: list[list[cp.LinearExpr]] = [[] for _ in self.terms]
        held = set(self.prefs.locked_terms)
        for rid, item in items.items():
            row = self.by[rid]
            for t, term in enumerate(self.terms):
                here = row[t] - row[t - 1] if t else row[t] + 0
                load[t].append(item.hours * here)
                if item.lock:
                    self.m.add(here == (term == item.lock.term)).only_enforce_if(
                        self._when(f"{item.label} is locked in {item.lock.term}")
                    )
                elif term in held:
                    self.m.add(here == 0).only_enforce_if(self._when(f"{term} is locked"))
                if item.seasons and season_of(term) not in item.seasons:
                    self.m.add(here == 0)
        for t, term in enumerate(self.terms):
            limit = limit_for(term, self.prefs)
            room = max(0, limit * SCALE - current_load(self.records, term))
            self.m.add(add_up(load[t]) <= room).only_enforce_if(
                self._when(
                    f"At most {limit} hours in a "
                    + ("summer term" if season_of(term) == "summer" else "fall or spring term")
                )
            )
        self.loads = [add_up(row) for row in load]

    # Objectives

    def effort(self) -> cp.LinearExpr:
        """Fewest substitutions, then hours, then prerequisites the student has to prove, then
        courses picked for the student where a placeholder would leave the choice open."""
        items = self.pool.items
        hours = add_up(item.hours * self.taken[rid] for rid, item in items.items())
        picked = add_up(self.taken[rid] for rid, item in items.items() if item.course)
        return (
            -add_up(self.substitutions) * SUBSTITUTION
            + hours * HOUR_TICK
            + add_up(self.escapes) * 1000
            + picked
        )

    def distance(self) -> cp.LinearExpr:
        """How many terms the planned courses sit away from their place on the official map."""
        assert self.terms is not None  # noqa: S101 - only called with terms
        last = len(self.terms) - 1
        span = max(self.pool.targets.values(), default=0)
        away: list[cp.LinearExpr] = []
        for rid, k in self.pool.targets.items():
            # With fewer terms than the map has left, keep its order and close the gaps.
            goal = k if span <= last else round(k * last / span)
            row = self.by[rid]
            away.extend(row[t] + 0 for t in range(goal))
            away.extend(row[-1] - row[t] for t in range(goal, last))
        return add_up(away)

    def out_of_order(self) -> cp.LinearExpr:
        """Courses planned no later than one their unreadable prerequisite text mentions."""
        late: list[cp.LinearExpr] = []
        for rid, item in self.pool.items.items():
            texts = [
                n.text
                for c in self.pool.index.equivalents(item.course or "")
                for n in iter_prereq_nodes(c.prerequisites)
                if isinstance(n, PrereqOther)
            ]
            codes = {
                alias
                for text in texts
                for code in MENTION.findall(text)
                for alias in self.pool.index.aliases(code)
            }
            for other, before in self.pool.items.items():
                if other != rid and before.course in codes:
                    row, first = self.by[rid], self.by[other]
                    flag = self.m.new_bool_var("")
                    late.append(flag + 0)
                    for t, var in enumerate(row):
                        ready = [first[t - 1]] if t else []
                        self.m.add_bool_or(~var, ~self.taken[other], flag, *ready)
        return add_up(late)

    def peak(self) -> cp.IntVar:
        top = self.m.new_int_var(0, 30 * SCALE, "")
        for row in self.loads:
            self.m.add(row <= top)
        return top


def open_ended(problem: Problem, key: str) -> bool:
    """True when part of a block is a rule we could not structure, so its hours are unknown."""
    return any(
        key in s.ancestors and not s.optional and isinstance(s.node, ManualNode | AttestNode)
        for s in problem.slots.values()
    )


def _solver(limit: float) -> cp.CpSolver:
    solver = cp.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = 0
    solver.parameters.max_deterministic_time = limit
    solver.parameters.linearization_level = 2
    return solver


def _keep(plan: _Plan, values: list[int]) -> None:
    plan.m.clear_hints()  # type: ignore[no-untyped-call]
    for i, value in enumerate(values):
        plan.m.add_hint(plan.m.get_int_var_from_proto_index(i), value)


def _read(plan: _Plan, values: list[int], terms: tuple[TermLabel, ...]) -> Placed:
    placed = []
    for rid, row in plan.by.items():
        t = next((i for i, v in enumerate(row) if values[v.index]), None)
        if t is not None:
            placed.append((plan.pool.items[rid], terms[t]))
    return tuple(placed)


def _blockers(pool: Pool, prefs: PlanPreferences, terms: tuple[TermLabel, ...]) -> tuple[str, ...]:
    """The student's own settings that cannot all hold, as few as we can show."""
    plan = _Plan(pool, prefs, terms, explain=True)
    solver = _solver(SEARCH_LIMIT)

    def conflict(guards: list[int]) -> bool:
        plan.m.clear_assumptions()  # type: ignore[no-untyped-call]
        plan.m.add_assumptions([plan.m.get_bool_var_from_proto_index(g) for g in guards])
        return bool(solver.solve(plan.m) == cp.INFEASIBLE)

    if not conflict(list(plan.guards)):
        return ()
    core = sorted(set(solver.sufficient_assumptions_for_infeasibility()) & plan.guards.keys())
    solver.parameters.max_deterministic_time = 1.0
    for g in core[:12]:
        rest = [x for x in core if x != g]
        if g in core and conflict(rest):
            core = rest
    return tuple(plan.guards[g] for g in core)


def search(pool: Pool, prefs: PlanPreferences, terms: tuple[TermLabel, ...]) -> Outcome:
    # Which courses are needed at all? This bounds the number of terms from below.
    strict = True
    need = _Plan(pool, prefs, None)
    solver = _solver(SEARCH_LIMIT)
    need.m.minimize(need.effort())
    status = solver.solve(need.m)
    if status == cp.INFEASIBLE:
        # Published block hours that do not add up are reported, not treated as impossible.
        strict = False
        need = _Plan(pool, prefs, None, strict=False)
        need.m.minimize(add_up(need.shortfalls))
        status = solver.solve(need.m)
        if status in SOLVED:
            need.m.add(add_up(need.shortfalls) <= solver.value(add_up(need.shortfalls)))
            need.m.minimize(need.effort())
            status = solver.solve(need.m)
    if status == cp.INFEASIBLE:
        return Outcome("infeasible", blockers=("The published requirements themselves conflict",))
    if status not in SOLVED:
        return Outcome("search_limit")
    least = round(solver.best_objective_bound)
    short = solver.value(add_up(need.shortfalls))
    base = list(solver.response_proto.solution)[: need.shared]
    chosen = {rid: solver.value(v) for rid, v in need.taken.items()}

    hours = least % SUBSTITUTION // HOUR_TICK
    locks = [terms.index(i.lock.term) + 1 for i in pool.items.values() if i.lock]
    records = tuple(pool.base.records.values())
    count, room = 0, 0
    while count < len(terms) and (room < hours or count < max(locks, default=0)):
        limit = limit_for(terms[count], prefs) * SCALE
        room += max(0, limit - current_load(records, terms[count]))
        count += 1
    proven = True
    for used in range(max(count, 1), len(terms) + 1):
        plan = _Plan(pool, prefs, terms[:used], strict=strict)
        if not strict:
            plan.m.add(add_up(plan.shortfalls) <= short)
        for i, value in enumerate(base):
            plan.m.add_hint(plan.m.get_int_var_from_proto_index(i), value)
        for rid, value in chosen.items():
            plan.m.add_hint(plan.taken[rid], value)
        effort = plan.effort()
        plan.m.add(effort >= least)
        plan.m.minimize(effort)
        solver = _solver(SEARCH_LIMIT)
        status = solver.solve(plan.m)
        if status == cp.INFEASIBLE:
            continue
        if status not in SOLVED:
            proven = False
            continue
        # The plan is valid from here on. The rest makes it better within a small limit.
        solver.parameters.max_deterministic_time = POLISH_LIMIT
        values = list(solver.response_proto.solution)
        plan.m.add(effort <= round(solver.objective_value))
        for goal in (plan.out_of_order(), plan.distance(), plan.peak()):
            _keep(plan, values)
            plan.m.minimize(goal)
            if solver.solve(plan.m) in SOLVED:
                values = list(solver.response_proto.solution)
                plan.m.add(goal <= round(solver.objective_value))
        return Outcome(
            "found",
            _read(plan, values, terms),
            fewest_terms=proven,
            relaxed=not strict,
        )
    if not proven:
        return Outcome("search_limit")
    blockers = (f"Finish in {len(terms)} terms, from {terms[0]} to {terms[-1]}",)
    if strict:
        blockers += _blockers(pool, prefs, terms)
    return Outcome("infeasible", blockers=blockers)


