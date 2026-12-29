"""Exercise the Compose web proxy and read-only API with a near-limit PDF."""

import httpx2

from tools.transcripts.generate import generate

from gamecock.transcript import MAX_BYTES


def near_limit(data: bytes) -> bytes:
    # PDF comments before startxref leave all object offsets intact.
    padding = b"%" + b"x" * 998 + b"\n"
    count = (MAX_BYTES - len(data) - 4096) // len(padding)
    prefix, marker, suffix = data.rpartition(b"startxref")
    return prefix + padding * count + marker + suffix


if __name__ == "__main__":
    data, expected = generate(12)
    response = httpx2.post(
        "http://127.0.0.1:3000/api/v1/transcripts/parse",
        files={"file": ("synthetic.pdf", near_limit(data), "application/pdf")},
        timeout=20,
    )
    response.raise_for_status()
    if response.json() != expected.model_dump(mode="json"):
        raise SystemExit("Unexpected transcript response")
