"""Audit endpoint. Application middleware supplies redaction and cache policy."""

from typing import cast

from fastapi import APIRouter, Request
from sqlalchemy.exc import SQLAlchemyError
from starlette.responses import JSONResponse

from gamecock.audit import audit
from gamecock.audit.normalize import AuditInputError, Catalog
from gamecock.audit.solve import SearchLimit
from gamecock.catalog.repository import CatalogRepository
from gamecock.domain.results import AuditResult
from gamecock.domain.student import AuditRequest
from gamecock.http.bounded import BoundedRoute
from gamecock.http.errors import error_response, errors
from gamecock.http.limits import in_turn

__all__ = ["router"]

router = APIRouter(route_class=BoundedRoute)


@router.post(
    "/api/v1/audit",
    response_model=AuditResult,
    operation_id="auditDegree",
    responses=errors(413, 422, 429, 500, 503),
)
async def _post(body: AuditRequest, request: Request) -> AuditResult | JSONResponse:
    return await in_turn(request, lambda: _answer(body, request))


def _answer(body: AuditRequest, request: Request) -> AuditResult | JSONResponse:
    repo = cast(CatalogRepository, request.app.state.catalog)
    try:
        snapshot = repo.get_catalog(body.year)
    except SQLAlchemyError:
        return error_response(503, "catalog-unavailable", "Catalog unavailable.")
    if snapshot is None:
        return error_response(422, "unknown-year", "Choose an available catalog year.")
    if snapshot.regulations is None:
        return error_response(
            503, "catalog-incomplete", "Regulations are unavailable for this catalog year."
        )
    try:
        return audit(body, Catalog.from_snapshot(snapshot))
    except AuditInputError as exc:
        return error_response(422, "invalid-audit", str(exc))
    except SearchLimit:
        return error_response(
            422,
            "search-limit",
            "An optimal assignment could not be verified. "
            "Select specific alternatives or review the requirements with an advisor.",
        )
