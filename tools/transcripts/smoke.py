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


def check_uploads(client: httpx2.Client) -> None:
    data, expected = generate(12)
    path = "/api/v1/transcripts/parse"
    pdf = near_limit(data)
    response = client.post(path, files={"file": ("synthetic.pdf", pdf, "application/pdf")})
    response.raise_for_status()
    if response.json() != expected.model_dump(mode="json"):
        raise SystemExit("Unexpected transcript response")
    if response.headers.get("cache-control") != "no-store":
        raise SystemExit("Missing cache policy")
    oversized = pdf + bytes(MAX_BYTES + 1 - len(pdf))
    rejected = client.post(path, files={"file": ("synthetic.pdf", oversized, "application/pdf")})
    if rejected.status_code != 400 or rejected.json()["detail"]["code"] != "too-large":
        raise SystemExit("Oversized upload was not rejected correctly")
    if rejected.headers.get("cache-control") != "no-store":
        raise SystemExit("Missing error cache policy")


if __name__ == "__main__":
    with httpx2.Client(base_url="http://127.0.0.1:3000", timeout=20) as client:
        check_uploads(client)
