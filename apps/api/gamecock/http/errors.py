from typing import Any

from pydantic import BaseModel
from starlette.responses import JSONResponse


class ErrorMessage(BaseModel):
    code: str
    message: str


class ErrorDetail(BaseModel):
    detail: ErrorMessage


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """The ``responses`` of a route. 429 and 503 can say how long to wait."""
    wait = {
        "description": "Seconds to wait. Absent when waiting does not help.",
        "schema": {"type": "integer"},
    }
    return {
        status: {"model": ErrorDetail}
        | ({"headers": {"Retry-After": wait}} if status in (429, 503) else {})
        for status in statuses
    }


def error_response(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorDetail(detail=ErrorMessage(code=code, message=message))
    return JSONResponse(
        body.model_dump(),
        status_code=status,
        headers={"Cache-Control": "no-store", **(headers or {})},
    )
