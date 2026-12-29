"""Bounded, in-memory interface. Only validated records or fixed error codes cross back."""

import subprocess
import sys

from gamecock.domain.student import ParsedTranscript

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 30
TIMEOUT = 5.0


class TranscriptError(Exception):
    code = "invalid-pdf"
    message = "Upload a readable PDF or enter courses manually."

    def __init__(self) -> None:
        super().__init__(self.message)


class NotPDF(TranscriptError):
    code = "not-a-pdf"


class Encrypted(TranscriptError):
    code = "encrypted"
    message = "Upload an unlocked PDF or enter courses manually."


class ImageOnly(TranscriptError):
    code = "image-only"
    message = "Upload a text-based PDF or enter courses manually."


class NotTranscript(TranscriptError):
    code = "not-a-transcript"
    message = "Upload an unofficial Banner transcript or enter courses manually."


class TooLarge(TranscriptError):
    code = "too-large"
    message = "Upload a smaller PDF."


class TimedOut(TranscriptError):
    code = "timed-out"
    message = "Parsing timed out. Try a smaller PDF or enter courses manually."


def parse_transcript(data: bytes) -> ParsedTranscript:
    if len(data) > MAX_BYTES:
        raise TooLarge
    if not data.startswith(b"%PDF-"):
        raise NotPDF
    failure: type[TranscriptError] = TranscriptError
    try:
        result = subprocess.run(
            [sys.executable, "-B", "-m", "gamecock.transcript.worker"],
            input=data,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=TIMEOUT,
            check=False,
        )
        if result.returncode == 0:
            return ParsedTranscript.model_validate_json(result.stdout)
        for error in (Encrypted, ImageOnly, NotTranscript, TooLarge, NotPDF):
            if result.stdout == error.code.encode():
                failure = error
    except subprocess.TimeoutExpired:
        failure = TimedOut
    except OSError, ValueError:
        pass
    raise failure
