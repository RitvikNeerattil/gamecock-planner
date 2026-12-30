"""Public planning service: build a plan, or check one the student edited."""

from gamecock.audit.normalize import SCALE, Catalog, normalize
from gamecock.audit.solve import SearchLimit
from gamecock.domain.results import PlanResult
from gamecock.domain.student import Placement, PlanCheckRequest, PlanRequest
from gamecock.planner.pool import Builder, PlanInputError
from gamecock.planner.review import DISCLAIMER, review
from gamecock.planner.schedule import Outcome, as_full_as_possible, search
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
    if not more or found.kind == "search_limit" or (found.kind == "found" and not found.short):
        return found
    # Published substitutions are only for a student whom nothing else fits.
    wider = search(Builder(base, request, substitutes=True).build(), prefs, terms)
    if found.kind == "found" and not (wider.kind == "found" and wider.short < found.short):
        return found
    return wider


def plan(request: PlanRequest, catalog: Catalog) -> PlanResult:
    prefs = request.preferences
    if any(lock.term not in term_range(prefs) for lock in request.locked):
        raise PlanInputError("A locked course is outside the terms this plan may use.")
    found = _find(request, catalog)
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
        pool = Builder(normalize(request.audit, catalog), fresh, substitutes=True).build()
        if as_full_as_possible(reviewed.problem, pool, request.preferences):
            return reviewed.excused()
    return reviewed.result
