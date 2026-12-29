"""One document per interpreter. Never forward library diagnostics."""

import logging
import sys
from io import BytesIO

import pdfplumber
from pdfminer.pdfdocument import PDFPasswordIncorrect
from pdfminer.pdfpage import PDFPage

from gamecock.domain.student import ParsedTranscript
from gamecock.transcript import (
    MAX_BYTES,
    MAX_PAGES,
    Encrypted,
    ImageOnly,
    TooLarge,
    TranscriptError,
)
from gamecock.transcript.rows import Line, parse_lines


def extract(data: bytes) -> ParsedTranscript:
    lines: list[Line] = []
    with pdfplumber.open(BytesIO(data)) as pdf:
        if pdf.doc.encryption is not None:
            raise Encrypted
        objects = (item for xref in pdf.doc.xrefs for item in xref.get_objids())
        for count, _ in enumerate(objects, 1):
            if count > 20_000:
                raise TooLarge
        for n, _ in enumerate(PDFPage.create_pages(pdf.doc), 1):
            if n > MAX_PAGES:
                raise TooLarge
        for page in pdf.pages:
            # Preserve a page boundary for guarded title continuation.
            lines.append([])
            top = -100.0
            if len(page.chars) > 50_000:
                raise TooLarge
            words = page.extract_words(x_tolerance=1.5)
            for word in sorted(words, key=lambda w: w["top"]):
                if not lines[-1] or abs(word["top"] - top) > 2.5:
                    lines.append([])
                    top = word["top"]
                lines[-1].append((word["x0"], word["text"]))
            page.close()
    if sum(len(s) for line in lines for _, s in line) < 20:
        raise ImageOnly
    return parse_lines([sorted(line) for line in lines])


def limit_memory() -> None:
    if sys.platform != "win32":
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = min(n for n in (1 << 30, soft, hard) if n != resource.RLIM_INFINITY)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


if __name__ == "__main__":
    limit_memory()
    logging.disable(sys.maxsize)
    try:
        parsed = extract(sys.stdin.buffer.read(MAX_BYTES + 1))
    except PDFPasswordIncorrect:
        sys.stdout.write(Encrypted.code)
    except TranscriptError as error:
        sys.stdout.write(error.code)
    except Exception as exc:
        if isinstance(exc.__context__, PDFPasswordIncorrect):
            sys.stdout.write(Encrypted.code)
    else:
        sys.stdout.buffer.write(parsed.model_dump_json().encode())
        sys.exit(0)
    sys.exit(1)
