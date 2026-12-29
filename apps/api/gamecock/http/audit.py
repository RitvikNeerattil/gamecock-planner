"""Mount router directly. The factory provides app.state.catalog and global privacy middleware."""

from collections.abc import Callable, Coroutine
from typing import Any, Protocol, cast

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute

from gamecock.audit import audit
from gamecock.audit.normalize import AuditInputError, Catalog
from gamecock.audit.solve import SearchLimit
from gamecock.domain.results import AuditResult
from gamecock.domain.student import AuditRequest

__all__ = ["router"]
_HEADERS = {"Cache-Control": "no-store"}


class _CatalogAccess(Protocol):
    def audit_catalog(self, year: str, program_ids: tuple[str, ...]) -> Catalog:
        """Return a snapshot, or raise LookupError for an unavailable selection."""
        ...


class _StudentRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        handle = super().get_route_handler()

        async def redacted(request: Request) -> Response:
            try:
                return await handle(request)
            except RequestValidationError:
                raise HTTPException(422, "Invalid audit request.", headers=_HEADERS) from None

        return redacted


router = APIRouter(route_class=_StudentRoute)


@router.post("/api/v1/audit")
def _post(body: AuditRequest, request: Request, response: Response) -> AuditResult:
    repo = cast(_CatalogAccess, request.app.state.catalog)
    response.headers.update(_HEADERS)
    try:
        snapshot = repo.audit_catalog(body.year, body.program_ids)
    except LookupError:
        raise HTTPException(422, "Unknown catalog year or program.", headers=_HEADERS) from None
    try:
        return audit(body, snapshot)
    except AuditInputError as exc:
        raise HTTPException(422, str(exc), headers=_HEADERS) from None
    except SearchLimit as exc:
        raise HTTPException(503, str(exc), headers=_HEADERS) from None
