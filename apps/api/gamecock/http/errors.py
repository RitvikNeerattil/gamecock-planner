"""Public error envelope. Only static or explicitly safe text belongs here."""

from pydantic import BaseModel
from starlette.responses import JSONResponse


class Error(BaseModel):
    code: str
    message: str


class ErrorDetail(BaseModel):
    detail: Error


def error(status: int, code: str, message: str) -> JSONResponse:
    body = ErrorDetail(detail=Error(code=code, message=message))
    return JSONResponse(body.model_dump(), status_code=status)
