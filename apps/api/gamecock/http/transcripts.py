"""Stream the multipart envelope ourselves, before FastAPI can spool files."""

from asyncio import timeout
from collections.abc import AsyncGenerator
from threading import BoundedSemaphore

from fastapi import APIRouter, Depends, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser
from starlette.responses import JSONResponse

from gamecock.domain.student import ParsedTranscript
from gamecock.http.errors import error_response, errors
from gamecock.http.limits import charge
from gamecock.transcript import MAX_BYTES, NotPDF, TooLarge, TranscriptError, parse_transcript

router = APIRouter()
# Uploads and parses are limited apart, so slow uploads cannot hold the parser slots.
UPLOAD_SECONDS = 60.0
_uploads = BoundedSemaphore(8)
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


async def _charge(request: Request) -> None:
    charge(request, "parse")


def busy() -> JSONResponse:
    return error_response(
        503,
        "parser-busy",
        "Transcript parser busy. Try again shortly.",
        headers={"Retry-After": "5"},
    )


@router.post(
    "/api/v1/transcripts/parse",
    operation_id="parseTranscript",
    response_model=ParsedTranscript,
    responses=errors(400, 408, 422, 429, 503),
    dependencies=[Depends(_charge)],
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
    if not _uploads.acquire(blocking=False):
        return busy()
    try:
        async with timeout(UPLOAD_SECONDS):
            data = await upload(request)
        if not _slots.acquire(blocking=False):
            return busy()
        try:
            return await run_in_threadpool(parse_transcript, data)
        finally:
            _slots.release()
    except TimeoutError:
        return error_response(
            408, "upload-timed-out", "The upload took too long. Try again on a faster connection."
        )
    except TranscriptError as error:
        status = 400 if isinstance(error, (NotPDF, TooLarge)) else 422
        return error_response(status, error.code, error.message)
    finally:
        _uploads.release()
