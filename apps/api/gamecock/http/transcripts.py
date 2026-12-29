"""Stream the multipart envelope ourselves, before FastAPI can spool files."""

from collections.abc import AsyncGenerator
from threading import BoundedSemaphore

from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartParser

from gamecock.domain.student import ParsedTranscript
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
    responses={503: {"description": "All transcript workers are busy"}},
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
async def parse_upload(request: Request) -> ParsedTranscript:
    if not _slots.acquire(blocking=False):
        raise HTTPException(
            503, detail="Transcript parser busy. Try again shortly.", headers={"Retry-After": "5"}
        )
    try:
        return await run_in_threadpool(parse_transcript, await upload(request))
    except TranscriptError as error:
        status = 400 if isinstance(error, (NotPDF, TooLarge)) else 422
        raise HTTPException(status, detail={"code": error.code, "message": error.message}) from None
    finally:
        _slots.release()
