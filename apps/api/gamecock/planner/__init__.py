"""Public planning service: build a plan, or check one the student edited."""

from gamecock.audit.normalize import SCALE, Catalog, normalize
from gamecock.audit.solve import SearchLimit
from gamecock.domain.results import PlanResult
from gamecock.domain.student import Placement, PlanCheckRequest, PlanRequest
from gamecock.planner.pool import Builder, PlanInputError
from gamecock.planner.review import DISCLAIMER, review
from gamecock.planner.schedule import search
from gamecock.planner.terms import term_range

__all__ = ["PlanInputError", "PlanViolation", "check_plan", "plan"]


class PlanViolation(RuntimeError):
    """The scheduler proposed a plan its own review rejects. A bug, never a result."""


def plan(request: PlanRequest, catalog: Catalog) -> PlanResult:
    prefs = request.preferences
    terms = term_range(prefs)
    if any(lock.term not in terms for lock in request.locked):
        raise PlanInputError("A locked course is outside the terms this plan may use.")
    pool = Builder(normalize(request.audit, catalog), request).build()
    found = search(pool, prefs, terms)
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
        result = review(request.audit, catalog, prefs, placements, frozenset(locked))
    except SearchLimit:
        return PlanResult(
            outcome="search_limit", data_updated_at=catalog.updated_at, disclaimer=DISCLAIMER
        )
    if result.outcome == "needs_changes":
        broken = any(t.problems or any(x.problems for x in t.items) for t in result.terms)
        if broken or not found.relaxed:
            raise PlanViolation("The proposed plan did not pass its review.")
        # Published blocks that cannot add up are the advisor's question, not the plan's fault.
        result = result.model_copy(
            update={
                "outcome": "conditional",
                "open_items": (*result.open_items, *result.unmet),
                "unmet": (),
            }
        )
    if not found.fewest_terms:
        result = result.model_copy(
            update={
                "warnings": (*result.warnings, "A plan with fewer terms may exist."),
            }
        )
    return result


def check_plan(request: PlanCheckRequest, catalog: Catalog) -> PlanResult:
    return review(request.audit, catalog, request.preferences, request.placements)
