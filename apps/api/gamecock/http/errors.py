from pydantic import BaseModel
from starlette.responses import JSONResponse


class ErrorMessage(BaseModel):
    code: str
    message: str


class ErrorDetail(BaseModel):
    detail: ErrorMessage


def error_response(
    status: int, code: str, message: str, headers: dict[str, str] | None = None
) -> JSONResponse:
    body = ErrorDetail(detail=ErrorMessage(code=code, message=message))
    return JSONResponse(
        body.model_dump(),
        status_code=status,
        headers={"Cache-Control": "no-store", **(headers or {})},
    )
