"""Stream the multipart envelope ourselves, before FastAPI can spool files."""

from collections.abc import AsyncGenerator
from threading import BoundedSemaphore

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser
from starlette.responses import JSONResponse

from gamecock.domain.student import ParsedTranscript
from gamecock.http.errors import ErrorDetail, error_response
from gamecock.transcript import MAX_BYTES, NotPDF, TooLarge, TranscriptError, parse_transcript

router = APIRouter()
_slots = BoundedSemaphore(2)


class MemoryMultipart(MultiPartParser):
    # Greater than the entire bounded stream, including multipart overhead.
    spool_max_size = MAX_BYTES + 1
    max_file_size = spool_max_size


async def bounded(request: Request) -> AsyncGenerator[bytes]:
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > MAX_BYTES:
            raise TooLarge
        yield chunk


async def upload(request: Request) -> bytes:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise NotPDF
    parser = MemoryMultipart(request.headers, bounded(request), max_files=1, max_fields=0)
    try:
        form = await parser.parse()
        try:
            file = form.get("file")
            if not isinstance(file, UploadFile) or file.content_type != "application/pdf":
                raise NotPDF
            return await file.read()
        finally:
            await form.close()
    except TranscriptError:
        raise
    except Exception:  # noqa: S110
        # Never return validation details, filenames, or multipart parser errors.
        pass
    raise NotPDF


@router.post(
    "/api/v1/transcripts/parse",
    operation_id="parseTranscript",
    response_model=ParsedTranscript,
    responses={status: {"model": ErrorDetail} for status in (400, 422, 503)},
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {
                        "type": "object",
                        "required": ["file"],
                        "properties": {"file": {"type": "string", "format": "binary"}},
                    }
                }
            },
        }
    },
)
async def parse_upload(request: Request, response: Response) -> ParsedTranscript | JSONResponse:
    response.headers["Cache-Control"] = "no-store"
    if not _slots.acquire(blocking=False):
        return error_response(
            503,
            "parser-busy",
            "Transcript parser busy. Try again shortly.",
            headers={"Retry-After": "5"},
        )
    try:
        return await run_in_threadpool(parse_transcript, await upload(request))
    except TranscriptError as error:
        status = 400 if isinstance(error, (NotPDF, TooLarge)) else 422
        return error_response(status, error.code, error.message)
    finally:
        _slots.release()
