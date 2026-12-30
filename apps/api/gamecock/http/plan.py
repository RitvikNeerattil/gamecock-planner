"""Planning endpoints. Application middleware supplies redaction and cache policy."""

from collections.abc import Callable
from typing import cast

from fastapi import APIRouter, Depends, Request
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse

from gamecock.audit.normalize import AuditInputError, Catalog
from gamecock.audit.solve import SearchLimit
from gamecock.catalog.repository import CatalogRepository
from gamecock.domain.results import PlanResult
from gamecock.domain.student import PlanCheckRequest, PlanRequest
from gamecock.http.bounded import BoundedRoute
from gamecock.http.errors import ErrorDetail, error_response
from gamecock.http.limits import limited, solver
from gamecock.planner import check_plan, plan

__all__ = ["router"]

router = APIRouter(
    route_class=BoundedRoute,
    dependencies=[Depends(limited("compute")), Depends(solver, scope="function")],
)
_ERRORS: dict[int | str, dict[str, object]] = {
    status: {"model": ErrorDetail} for status in (413, 422, 429, 500, 503)
}


def _answer(
    request: Request, year: str, run: Callable[[Catalog], PlanResult]
) -> PlanResult | JSONResponse:
    repo = cast(CatalogRepository, request.app.state.catalog)
    try:
        snapshot = repo.get_catalog(year)
    except SQLAlchemyError:
        return error_response(503, "catalog-unavailable", "Catalog unavailable.")
    if snapshot is None:
        return error_response(422, "unknown-year", "Choose an available catalog year.")
    if snapshot.regulations is None:
        return error_response(
            503, "catalog-incomplete", "Regulations are unavailable for this catalog year."
        )
    try:
        return run(Catalog.from_snapshot(snapshot))
    except AuditInputError as exc:
        return error_response(422, "invalid-plan", str(exc))
    except SearchLimit:
        return error_response(
            422, "search-limit", "This plan could not be checked in time. Try fewer programs."
        )


@router.post("/api/v1/plan", response_model=PlanResult, operation_id="buildPlan", responses=_ERRORS)
def build(body: PlanRequest, request: Request) -> PlanResult | JSONResponse:
    return _answer(request, body.audit.year, lambda catalog: plan(body, catalog))


@router.post(
    "/api/v1/plan/check", response_model=PlanResult, operation_id="checkPlan", responses=_ERRORS
)
def check(body: PlanCheckRequest, request: Request) -> PlanResult | JSONResponse:
    return _answer(request, body.audit.year, lambda catalog: check_plan(body, catalog))
