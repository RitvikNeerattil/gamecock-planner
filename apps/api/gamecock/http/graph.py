"""Prerequisite graph endpoint. Application middleware supplies redaction and cache policy."""

from fastapi import APIRouter, Request
from starlette.responses import JSONResponse

from gamecock.domain.results import PrereqGraph
from gamecock.domain.student import GraphRequest
from gamecock.http.bounded import BoundedRoute
from gamecock.http.errors import ErrorDetail, error_response

router = APIRouter(route_class=BoundedRoute)


@router.post(
    "/api/v1/graph",
    response_model=PrereqGraph,
    operation_id="buildGraph",
    responses={status: {"model": ErrorDetail} for status in (413, 422, 500, 503)},
)
def _post(body: GraphRequest, request: Request) -> PrereqGraph | JSONResponse:
    return error_response(503, "not-ready", "The prerequisite graph is not ready yet.")
