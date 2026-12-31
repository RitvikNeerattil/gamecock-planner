"""Choose courses and their terms together, on top of the audit's own assignment model.

Sharing the model means a plan and an audit cannot read a requirement differently. The solver
only proposes a plan. ``review.py`` audits it again before anyone sees it.
"""

import math
import re
from collections import defaultdict
from dataclasses import dataclass, replace
from itertools import pairwise

from ortools.sat.python import cp_model as cp

from gamecock.audit.normalize import SCALE, ticks
from gamecock.audit.problem import Assignment, Problem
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
from gamecock.planner.pool import Item, Pool, unsettled
from gamecock.planner.terms import limit_for, season_of
from gamecock.prereq.evaluate import current, evaluate

MENTION = re.compile(r"\b[A-Z]{4} \d{3}[A-Z]{0,2}\b")
SUMMER_ONLY = "is offered only in summer, and this plan has no summer terms"
SOLVED = (cp.OPTIMAL, cp.FEASIBLE)
SEARCH_LIMIT = 4.0
POLISH_LIMIT = 1.0
AUDIT_LIMIT = 5.0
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
    short: int = 0
    """Published hours the plan does not reach because its courses cannot add up to them."""


def current_load(records: tuple[CourseRecord, ...], term: TermLabel) -> int:
    return sum(ticks(r.hours) for r in records if r.status == "in_progress" and r.term == term)


def shortfalls(model: Model) -> list[cp.IntVar]:
    """Require every course and choice. The gaps in published hours that can remain are
    returned, because some programs print hours that their own rules do not add up to."""
    found: list[cp.IntVar] = []
    for k, s in model.slots.items():
        if s.optional or isinstance(s.node, ManualNode | AttestNode):
            if s.places:
                filled = add_up(v for _, v in model.vars[k])
                model.m.add(filled == s.places * model.active[k])
                # Two courses of three hours fill two places, but not seven hours.
                hours = add_up(unit.hours * v for unit, v in model.vars[k])
                model.m.add(hours >= s.demand * model.active[k])
            continue
        if not isinstance(s.node, AllNode | AnyNode):
            model.m.add(model.complete[k] >= model.active[k])
        elif k in model.block_gaps:
            gap = model.block_gaps[k]
            if unknown := unsettled(model.problem, k):
                known = model.m.new_int_var(0, 1 << 51, "")
                model.m.add(known >= gap).only_enforce_if([~model.active[u] for u in unknown])
                gap = known
            found.append(gap)
    found.extend(gap for gap, _, _ in model.policy_gaps)
    return [*found, *model.degree_gaps, *model.residency_gaps]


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
        for rid, row in self.by.items():
            for a, b in pairwise(row):
                self.m.add_implication(a, b)
            for flag in self.by_record.get(rid, {}).values():
                self.m.add_implication(flag, self.taken[rid])
        self.shortfalls = shortfalls(self)
        if strict:
            for gap in self.shortfalls:
                self.m.add(gap == 0)
        self._credit_once()
        for rid, item in pool.items.items():
            if item.course:
                self._requirements_of(rid, item.course)
        self._time()

    def _credit_once(self) -> None:
        items = self.pool.items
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
                # The official map can outrank a prerequisite, never a corequisite.
                if expr is None or (not coreq and code in self.pool.conflicts):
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
            items = current(expr.items, self.records, self.pool.index)
            readable = [e for e in items if not isinstance(e, PrereqOther)]
            parts = [self._ready(e, t, coreq, rid, escapes) for e in readable]
            if True in [p for p in parts if isinstance(p, bool)]:
                return True
            options = [p for p in parts if not isinstance(p, bool)]
            if len(readable) < len(items):
                # "MATH 142 or equivalent": the student may have the equivalent, but if the
                # plan holds MATH 142 anyway, it has to come first.
                if not options and not self.terms:
                    return True
                if id(expr) not in escapes:
                    way_out = escapes[id(expr)] = self.m.new_bool_var("")
                    self.escapes.append(way_out)
                    for e in readable:
                        held = self._held(e, rid)
                        self.m.add(way_out + held <= 1)
                options.append(escapes[id(expr)])
            return self._either(options)
        if self._recorded(expr, t, coreq):
            return True
        step = t if coreq or expr.concurrent or not self.terms else t - 1
        if step < 0:
            return False
        return self._either([self.by[other][step] for other in self._matches(expr, rid)])

    def _held(self, expr: PrereqExpr, rid: str) -> cp.IntVar | int:
        """At least 1 when the plan holds courses that meet a condition, in whatever term."""
        if isinstance(expr, PrereqOther):
            return 1
        parts: list[cp.IntVar | int]
        if isinstance(expr, PrereqAll | PrereqAny):
            items = expr.items
            if isinstance(expr, PrereqAny):
                known = current(items, self.records, self.pool.index)
                items = tuple(e for e in known if not isinstance(e, PrereqOther))
            parts = [self._held(e, rid) for e in items]
        elif evaluate(expr, self.records, index=self.pool.index) != "unmet":
            return 1
        else:
            parts = [self.taken[other] for other in self._matches(expr, rid)]
        held = self.m.new_bool_var("")
        if isinstance(expr, PrereqAll):
            self.m.add(held >= sum(parts) - len(parts) + 1)
        else:
            for p in parts:
                self.m.add(held >= p)
        return held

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
                when = self._when(f"{item.label} is locked in {item.lock.term}")
                self.m.add(self.taken[rid] == 1).only_enforce_if(when)
                if item.leaf:
                    # More choices than the requirement has places for would mean nothing.
                    self.m.add_bool_or(self.by_record[rid].values()).only_enforce_if(when)
        if not self.terms:
            return
        load: list[list[cp.LinearExpr]] = [[] for _ in self.terms]
        held = set(self.prefs.locked_terms)
        seasons = {season_of(t) for t in self.terms}
        for rid, item in items.items():
            row = self.by[rid]
            for t, term in enumerate(self.terms):
                here = row[t] - row[t - 1] if t else row[t] + 0
                load[t].append(item.load * here)
                if item.lock:
                    self.m.add(here == (term == item.lock.term)).only_enforce_if(
                        self._when(f"{item.label} is locked in {item.lock.term}")
                    )
                elif term in held:
                    self.m.add(here == 0).only_enforce_if(self._when(f"{term} is locked"))
                if item.seasons and season_of(term) not in item.seasons:
                    self.m.add(here == 0).only_enforce_if(
                        self._when(f"{item.label} {SUMMER_ONLY}")
                        if item.seasons == {"summer"} and "summer" not in seasons
                        else []
                    )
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
        picked = add_up(self.taken[r] for r, item in self.pool.items.items() if item.course)
        return (
            -add_up(self.substitutions) * SUBSTITUTION
            + self.total() * HOUR_TICK
            + add_up(self.escapes) * 1000
            + picked
        )

    def total(self) -> cp.LinearExpr:
        return add_up(item.load * self.taken[rid] for rid, item in self.pool.items.items())

    def map_terms(self) -> dict[str, int]:
        """With fewer terms than the map has left, keep its order and close the gaps."""
        last = len(self.terms or ()) - 1
        span = max(self.pool.targets.values(), default=0)
        return {
            rid: k if span <= last else round(k * last / span)
            for rid, k in self.pool.targets.items()
        }

    def distance(self) -> cp.LinearExpr:
        """How many terms the planned courses sit away from their place on the official map."""
        assert self.terms is not None  # noqa: S101 - only called with terms
        last = len(self.terms) - 1
        away: list[cp.LinearExpr] = []
        for rid, goal in self.map_terms().items():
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
        """The fullest term, in whole hours."""
        top = self.m.new_int_var(0, 30, "")
        for row in self.loads:
            self.m.add(row <= top * SCALE)
        return top


@dataclass(frozen=True)
class Answer:
    status: cp.CpSolverStatus
    values: list[int]
    objective: float = 0.0
    bound: float = 0.0
    gap: int = 0
    """How far from the best answer the search was allowed to stop."""

    @property
    def found(self) -> bool:
        return self.status in SOLVED

    @property
    def least(self) -> int:
        """A whole number that no answer is below. The solver reports large ones inexactly."""
        if self.status == cp.OPTIMAL and not self.gap:
            return round(self.objective)
        return max(0, math.floor(self.bound)) if self.found else 0


def _solver(limit: float, seed: int = 0) -> cp.CpSolver:
    solver = cp.CpSolver()
    solver.parameters.num_workers = 1
    solver.parameters.random_seed = seed
    solver.parameters.max_deterministic_time = limit
    solver.parameters.linearization_level = 2
    return solver


def _solve(model: cp.CpModel, limit: float, *, gap: int = 0) -> Answer:
    """``gap`` accepts any answer that is provably within it of the best one.

    A search that is usually quick can stall on one seed, and which one differs between
    machines. So a short try is followed by longer ones that start elsewhere. The seeds are
    fixed, so the same request still gets the same plan."""
    best = Answer(cp.UNKNOWN, [])
    for seed, share in enumerate((0.15, 0.25, 0.6)):
        solver = _solver(limit * share, seed)
        solver.parameters.absolute_gap_limit = gap
        status = solver.solve(model)
        if status in SOLVED:
            answer = Answer(
                status,
                list(solver.response_proto.solution),
                solver.objective_value,
                max(solver.best_objective_bound, best.bound),
                gap,
            )
            if not best.found or answer.objective < best.objective:
                best = answer
            else:
                best = replace(best, bound=answer.bound)
            _hint(model, best.values)
        if status in (cp.OPTIMAL, cp.INFEASIBLE):
            return best if best.found else Answer(status, [])
    return best


def _hint(model: cp.CpModel, values: list[int]) -> None:
    model.clear_hints()  # type: ignore[no-untyped-call]
    for i, value in enumerate(values):
        model.add_hint(model.get_int_var_from_proto_index(i), value)


def _read(plan: _Plan, values: list[int], terms: tuple[TermLabel, ...]) -> Placed:
    placed = []
    for rid, row in plan.by.items():
        item = plan.pool.items[rid]
        used = any(values[v.index] for v in plan.by_record[rid].values())
        if item.leaf and not item.lock and not used:
            # A plan found at the time limit can still hold a choice from another path.
            continue
        t = next((i for i, v in enumerate(row) if values[v.index]), None)
        if t is not None:
            placed.append((item, terms[t]))
    return tuple(placed)


def blockers(
    pool: Pool,
    prefs: PlanPreferences,
    terms: tuple[TermLabel, ...] | None,
    *,
    short: int | None = 0,
) -> tuple[str, ...]:
    """The student's own settings that cannot all hold, as few as we can show.

    ``short`` is how many published hours a plan may miss, and ``None`` sets no limit.
    """
    plan = _Plan(pool, prefs, terms, strict=short == 0, explain=True)
    if short:
        plan.m.add(add_up(plan.shortfalls) <= short)
    solver = _solver(SEARCH_LIMIT)

    def conflict(guards: list[int]) -> bool:
        plan.m.clear_assumptions()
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


def _start_on_the_map(plan: _Plan, values: list[int]) -> None:
    """Hint each course at its own map term, and everything else where it is."""
    hint = list(values)
    for rid, k in plan.map_terms().items():
        row = plan.by[rid]
        if values[row[-1].index]:
            for t, var in enumerate(row):
                hint[var.index] = int(t >= k)
    _hint(plan.m, hint)


def least_short(pool: Pool, prefs: PlanPreferences) -> int:
    """Published hours that no set of courses from the pool can avoid missing."""
    plan = _Plan(pool, prefs, None, strict=False)
    plan.m.minimize(add_up(plan.shortfalls))
    return _solve(plan.m, SEARCH_LIMIT).least


def short_of(problem: Problem) -> int | None:
    """Published hours that a finished plan misses, or None when it misses more than hours."""
    model = Model(problem)
    model.m.minimize(add_up(shortfalls(model)))
    answer = _solve(model.m, SEARCH_LIMIT)
    return round(answer.objective) if answer.found else None


def finished(problem: Problem) -> Assignment | None:
    """The assignment in which a plan completes every rule, or None when it does not.

    An audit counts the hours that are left, so between two alternatives it can prefer one with
    a course to take over one that waits only for an advisor. A plan has made that choice.
    """
    model = Model(problem)
    gaps = add_up(shortfalls(model))
    model.m.minimize(gaps)
    answer = _solve(model.m, SEARCH_LIMIT)
    if not answer.found:
        return None
    model.m.add(gaps <= round(answer.objective))
    model.m.clear_hints()  # type: ignore[no-untyped-call]
    return model.optimize(AUDIT_LIMIT, work_only=True)


def search(
    pool: Pool, prefs: PlanPreferences, terms: tuple[TermLabel, ...], *, explain: bool = True
) -> Outcome:
    # Which courses are needed at all? This bounds the number of terms from below.
    strict = True
    need = _Plan(pool, prefs, None)
    need.m.minimize(need.effort())
    # Only the hours matter here. The choice between equal hours is made with the terms.
    answer = _solve(need.m, SEARCH_LIMIT, gap=HOUR_TICK - 1)
    if answer.status == cp.INFEASIBLE:
        # Published block hours that do not add up are reported, not treated as impossible.
        strict = False
        need = _Plan(pool, prefs, None, strict=False)
        need.m.minimize(add_up(need.shortfalls))
        answer = _solve(need.m, SEARCH_LIMIT)
        if answer.found:
            need.m.add(add_up(need.shortfalls) <= round(answer.objective))
            need.m.minimize(need.effort())
            answer = _solve(need.m, SEARCH_LIMIT, gap=HOUR_TICK - 1)
    if answer.status == cp.INFEASIBLE:
        named = blockers(pool, prefs, None, short=None) if explain else ()
        return Outcome(
            "infeasible", blockers=named or ("The published requirements themselves conflict",)
        )
    if not answer.found:
        return Outcome("search_limit")
    least = answer.least
    short = sum(answer.values[gap.index] for gap in need.shortfalls)
    base = answer.values[: need.shared]
    substituted = round(answer.objective) // SUBSTITUTION
    chosen = {rid: answer.values[v.index] for rid, v in need.taken.items()}

    locks = [terms.index(i.lock.term) + 1 for i in pool.items.values() if i.lock]
    records = tuple(pool.base.records.values())

    def terms_for(hours: int) -> int:
        count, room = 0, 0
        while count < len(terms) and (room < hours or count < max(locks, default=0)):
            limit = limit_for(terms[count], prefs) * SCALE
            room += max(0, limit - current_load(records, terms[count]))
            count += 1
        return count

    # Without substitutions, the least effort also proves the fewest hours.
    count = terms_for(0 if substituted or pool.substitutes == "added" else least // HOUR_TICK)
    if count < terms_for(sum(need.pool.items[r].load for r, x in chosen.items() if x)):
        _hint(need.m, answer.values)
        need.m.minimize(need.total())
        count = max(count, terms_for(_solve(need.m, SEARCH_LIMIT).least))
    proven = True
    for used in range(max(count, 1), len(terms) + 1):
        plan = _Plan(pool, prefs, terms[:used], strict=strict)
        if not strict:
            plan.m.add(add_up(plan.shortfalls) <= short)
        if pool.substitutes == "left out":
            # Saving a term is no reason to ask an advisor for a substitution.
            plan.m.add(-add_up(plan.substitutions) <= substituted)
        for i, value in enumerate(base):
            plan.m.add_hint(plan.m.get_int_var_from_proto_index(i), value)
        for rid, value in chosen.items():
            plan.m.add_hint(plan.taken[rid], value)
        effort = plan.effort()
        plan.m.add(effort >= least)
        plan.m.minimize(effort)
        answer = _solve(plan.m, SEARCH_LIMIT, gap=HOUR_TICK - 1)
        if answer.status == cp.INFEASIBLE:
            continue
        if not answer.found:
            proven = False
            continue
        # The plan is valid from here on. The rest makes it better within a small limit.
        if answer.status == cp.OPTIMAL:
            better = _solve(plan.m, POLISH_LIMIT)
            if better.found and better.objective <= answer.objective:
                answer = better
        values = answer.values
        plan.m.add(effort <= round(answer.objective))
        for goal in (plan.out_of_order, plan.distance, plan.peak):
            expression = goal()
            if goal == plan.distance:
                _start_on_the_map(plan, values)
            else:
                _hint(plan.m, values)
            plan.m.minimize(expression)
            answer = _solve(plan.m, POLISH_LIMIT)
            if answer.found:
                values = answer.values
                plan.m.add(expression <= round(answer.objective))
        return Outcome(
            "found",
            _read(plan, values, terms),
            fewest_terms=proven,
            short=short,
        )
    if not proven:
        return Outcome("search_limit")
    reasons: tuple[str, ...] = (
        f"Finish in {len(terms)} term{'s' * (len(terms) > 1)}, from {terms[0]} to {terms[-1]}",
    )
    if explain:
        named = blockers(pool, prefs, terms, short=short)
        # Without summers, more terms are no help to a course that needs one.
        summer = bool(named) and all(SUMMER_ONLY in x for x in named)
        summer = summer and not prefs.include_summers
        reasons = named if summer else reasons + named
    return Outcome("infeasible", blockers=reasons)
