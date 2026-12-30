"""Prerequisite graph endpoint. Application middleware supplies redaction and cache policy."""

from fastapi import APIRouter, Depends, Request
from starlette.responses import JSONResponse

from gamecock.audit.normalize import AuditInputError
from gamecock.domain.results import PrereqGraph
from gamecock.domain.student import GraphRequest
from gamecock.graph import build
from gamecock.http.bounded import BoundedRoute
from gamecock.http.catalog import load_catalog
from gamecock.http.errors import ErrorDetail, error_response
from gamecock.http.limits import limited

router = APIRouter(route_class=BoundedRoute)


@router.post(
    "/api/v1/graph",
    response_model=PrereqGraph,
    operation_id="buildGraph",
    responses={status: {"model": ErrorDetail} for status in (413, 422, 429, 500, 503)},
    dependencies=[Depends(limited("compute"))],
)
def _post(body: GraphRequest, request: Request) -> PrereqGraph | JSONResponse:
    catalog = load_catalog(request, body.year)
    if isinstance(catalog, JSONResponse):
        return catalog
    try:
        return build(body, catalog)
    except AuditInputError as error:
        return error_response(422, "invalid-graph", str(error))
