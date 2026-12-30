"""Public planning service: build a plan, or check one the student edited."""

from gamecock.audit.normalize import SCALE, Catalog, normalize
from gamecock.audit.problem import Problem
from gamecock.audit.solve import SearchLimit, solve
from gamecock.domain.requirements import AllNode, AnyNode
from gamecock.domain.results import PlanResult
from gamecock.domain.student import Placement, PlanCheckRequest, PlanRequest
from gamecock.planner.pool import Builder, PlanInputError
from gamecock.planner.review import DISCLAIMER, review
from gamecock.planner.schedule import Outcome, blockers, least_short, search, short_of
from gamecock.planner.terms import term_range

__all__ = ["PlanInputError", "PlanViolation", "check_plan", "plan"]


class PlanViolation(RuntimeError):
    """The scheduler proposed a plan its own review rejects. A bug, never a result."""


def _find(request: PlanRequest, catalog: Catalog) -> Outcome:
    prefs, terms = request.preferences, term_range(request.preferences)
    base = normalize(request.audit, catalog)
    pool = Builder(base, request).build()
    more = pool.substitutes == "left out"
    found = search(pool, prefs, terms, explain=not more)
    if more and (found.kind == "infeasible" or found.short):
        # Published substitutions are only for a student whom nothing else fits.
        pool = Builder(base, request, substitutes=True).build()
        wider = search(pool, prefs, terms)
        if found.kind != "found" or (wider.kind == "found" and wider.short < found.short):
            found = wider
    if found.short and request.locked:
        # Hours that only the student's own locks put out of reach are not for an advisor.
        free = _find(request.model_copy(update={"locked": ()}), catalog)
        if free.kind == "found" and free.short < found.short:
            named = blockers(pool, prefs, terms, short=free.short)
            return Outcome("infeasible", blockers=named) if named else Outcome("search_limit")
    return found


def _settled(request: PlanRequest, catalog: Catalog) -> tuple[PlanRequest, tuple[str, ...]]:
    """The request with its open concentrations picked: those the student's credit goes furthest
    in. A major with many of them is too much to plan at once."""
    problem = Problem(normalize(request.audit, catalog))
    active = solve(problem, work_only=True).active
    picked = [
        problem.slots[c]
        for s in problem.slots.values()
        if isinstance(s.node, AnyNode) and not s.ancestors and not s.optional
        if problem.choices.isdisjoint(s.children)
        for c in s.children
        if c in active and isinstance(problem.slots[c].node, AllNode)
    ]
    choices = (*request.audit.choices, *(s.key for s in picked))
    audit = request.audit.model_copy(update={"choices": choices})
    return request.model_copy(update={"audit": audit}), tuple(s.node.label for s in picked)


def _unavoidable(problem: Problem, request: PlanRequest, catalog: Catalog) -> bool:
    """Whether a plan that misses published hours comes as close as the planner could."""
    base, prefs = normalize(request.audit, catalog), request.preferences
    ours = short_of(problem)
    pool = Builder(base, request).build()
    if not ours or ours > least_short(pool, prefs):
        return False
    if pool.substitutes == "none":
        return True
    if ours <= least_short(Builder(base, request, substitutes=True).build(), prefs):
        return True
    # A substitution would do better. It counts only if it fits into the terms.
    found = _find(request, catalog)
    return found.kind == "infeasible" or (found.kind == "found" and ours <= found.short)


def plan(request: PlanRequest, catalog: Catalog) -> PlanResult:
    prefs = request.preferences
    if any(lock.term not in term_range(prefs) for lock in request.locked):
        raise PlanInputError("A locked course is outside the terms this plan may use.")
    found = _find(request, catalog)
    picked: tuple[str, ...] = ()
    if found.kind == "search_limit":
        settled, labels = _settled(request, catalog)
        retry = _find(settled, catalog) if labels else found
        # One concentration that cannot be planned says nothing about the others.
        if retry.kind == "found":
            found, picked, request = retry, labels, settled
    if found.kind != "found":
        return PlanResult(
            outcome="infeasible" if found.kind == "infeasible" else "search_limit",
            blockers=found.blockers,
            data_updated_at=catalog.updated_at,
            disclaimer=DISCLAIMER,
        )
    placements, locked = [], set()
    for i, (item, term) in enumerate(found.placed):
        if item.lock:
            locked.add(i)
        placements.append(
            Placement(course=item.course, term=term)
            if item.course
            else Placement(requirement=item.leaf, hours=item.hours / SCALE, term=term)
        )
    try:
        reviewed = review(request.audit, catalog, prefs, placements, frozenset(locked))
    except SearchLimit:
        return PlanResult(
            outcome="search_limit", data_updated_at=catalog.updated_at, disclaimer=DISCLAIMER
        )
    result = reviewed.result
    if result.outcome == "needs_changes":
        if not (found.short and reviewed.hours_only):
            raise PlanViolation("The proposed plan did not pass its review.")
        result = reviewed.excused()
    if picked:
        chosen = " and ".join(picked)
        notice = f"This plan follows {chosen}. To plan another option, pick it in the audit first."
        result = result.model_copy(update={"warnings": (notice, *result.warnings)})
    if not found.fewest_terms:
        result = result.model_copy(
            update={
                "warnings": (*result.warnings, "A plan with fewer terms may exist."),
            }
        )
    return result


def check_plan(request: PlanCheckRequest, catalog: Catalog) -> PlanResult:
    reviewed = review(request.audit, catalog, request.preferences, request.placements)
    if reviewed.hours_only:
        # The planner excuses hours that no plan could reach, so an edited plan is judged alike.
        fresh = PlanRequest(audit=request.audit, preferences=request.preferences)
        if _unavoidable(reviewed.problem, fresh, catalog):
            return reviewed.excused()
    return reviewed.result
