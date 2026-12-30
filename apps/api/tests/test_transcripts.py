import logging
import sys
import tempfile
from io import BytesIO
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas
from tools.transcripts.generate import IDENTITY, SCENARIOS, draw, generate

from gamecock import transcript
from gamecock.http.limits import Limits
from gamecock.http.transcripts import router
from gamecock.transcript import parse_transcript
from gamecock.transcript.rows import classify
from gamecock.transcript.worker import extract

URL = "/api/v1/transcripts/parse"


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.state.limits = Limits(0, 1)
    app.include_router(router)
    return TestClient(app)


@pytest.mark.parametrize("seed", range(len(SCENARIOS) * 8))
def test_layouts(seed: int) -> None:
    data, expected = generate(seed)
    assert extract(data) == expected


def test_seed() -> None:
    assert generate(84) == generate(84)


def test_transfer_tokens() -> None:
    for grade in ("TA", "TB+", "TC", "TC+", "CR", "T", "TR"):
        assert classify(grade, "exam") == "completed"
        assert classify(grade, "usc") == "unresolved"
    for grade in ("TW", "TI", "U", "F", "TF", "WF", "TD", "TD+"):
        assert classify(grade, "transfer") in {"withdrawn", "no_credit"}
    assert classify("A", "transfer") == "completed"
    assert classify("ZZ", "transfer") == "unresolved"


def test_independent_table() -> None:
    data = draw(
        [
            "TRANSFER CREDIT ACCEPTED BY INSTITUTION",
            "Advanced Placement",
            {
                30: "Level",
                100: "Course",
                160: "Subject",
                240: "Title",
                360: "Grade",
                410: "Credit Hours",
            },
            {30: "UG", 100: "1XX", 160: "MATH", 240: "Topics", 360: "ZZ", 410: "3.0"},
            "INSTITUTION CREDIT",
            "Term: Summer 2024",
            {
                30: "Subject",
                90: "Course",
                160: "Title",
                280: "Grade",
                340: "Credit Hours",
                450: "Dates",
            },
            {30: "CHEM", 90: "111L", 160: "Lab", 280: "B+", 340: "1.0", 450: "06/20"},
            {30: "HIST", 90: "201", 160: "History", 280: "WF", 340: "3.0"},
            "TRANSCRIPT TOTALS",
            "Overall 7 1 1 4 3.50 3.25",
        ]
    )
    result = parse_transcript(data)
    assert result.totals_match is False
    assert result.records[0].status == "unresolved"
    assert result.records[0].origin == "exam"
    assert result.computed.gpa == 0.88
    assert result.computed.earned == 1
    assert {i.code for i in result.issues} == {"unknown-grade", "missing-term", "totals-mismatch"}


def test_repeated_credit() -> None:
    result = parse_transcript(generate(4)[0])
    assert result.computed.gpa_hours == 9
    assert result.computed.earned == 6
    assert result.computed.quality_points == 27
    assert [r.superseded for r in result.records] == [True, True, False, False]


def test_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(transcript.NotPDF):
        parse_transcript(b"fake")
    with pytest.raises(transcript.TooLarge):
        parse_transcript(b"%PDF-" + bytes(transcript.MAX_BYTES))
    with pytest.raises(transcript.TooLarge):
        parse_transcript(draw(["empty", None] * 31))
    monkeypatch.setattr(transcript, "TIMEOUT", 0.001)
    with pytest.raises(transcript.TimedOut):
        parse_transcript(generate(8)[0])


def test_encrypted() -> None:
    out = BytesIO()
    canvas = Canvas(out, encrypt="test-only")
    canvas.drawString(20, 20, IDENTITY[0])
    canvas.save()
    with pytest.raises(transcript.Encrypted):
        parse_transcript(out.getvalue())


def test_no_rollover(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def forbid(*args: object) -> None:
        pytest.fail("Upload spooled to disk")

    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", forbid)
    caplog.set_level(logging.DEBUG)
    data, truth = generate(82)
    # Valid PDF with a large comment before its final EOF marker.
    data = data.replace(b"%%EOF", b"%" + b"x" * 1200000 + b"\n%%EOF")
    response = client.post(URL, files={"file": (IDENTITY[0], data, "application/pdf")})
    assert response.status_code == 200
    assert response.json() == truth.model_dump(mode="json")
    for secret in IDENTITY:
        assert secret not in response.text + caplog.text


@pytest.mark.parametrize(
    ("data", "error"),
    [
        (b"fake", transcript.NotPDF),
        (b"%PDF- broken", transcript.TranscriptError),
        (draw(["."]), transcript.ImageOnly),
        (draw(list(IDENTITY)), transcript.NotTranscript),
    ],
)
def test_errors(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    data: bytes,
    error: type[transcript.TranscriptError],
) -> None:
    with pytest.raises(error) as caught:
        parse_transcript(data)
    assert caught.type is error
    response = client.post(URL, files={"file": (IDENTITY[0], data, "application/pdf")})
    assert response.status_code in (400, 422)
    assert response.json()["detail"]["code"] == error.code
    for secret in IDENTITY:
        assert secret not in response.text + caplog.text + str(caught.value)


def test_bad_parts(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    for key, mime in [(IDENTITY[1], "application/pdf"), ("file", "text/plain")]:
        response = client.post(URL, files={key: (IDENTITY[0], IDENTITY[2].encode(), mime)})
        assert response.status_code == 400
        assert all(secret not in response.text + caplog.text for secret in IDENTITY)
    response = client.post(
        URL, files={"file": ("big", bytes(transcript.MAX_BYTES), "application/pdf")}
    )
    assert response.json()["detail"]["code"] == "too-large"


def test_chunked_limit(client: TestClient) -> None:
    start = b'--test\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n'
    chunks = iter(
        [
            start + b"Content-Type: application/pdf\r\n\r\n%PDF-",
            bytes(transcript.MAX_BYTES // 2),
            bytes(transcript.MAX_BYTES // 2),
        ]
    )
    response = client.post(
        URL, content=chunks, headers={"Content-Type": "multipart/form-data; boundary=test"}
    )
    assert response.json()["detail"]["code"] == "too-large"


def test_page_boundary_and_reordered_totals() -> None:
    result = extract(
        draw(
            [
                "INSTITUTION CREDIT",
                "Term: Fall 2024",
                {30: "Subject", 100: "Course", 160: "Title", 300: "Grade", 360: "Credit Hours"},
                {30: "MATH", 100: "141", 160: "Calculus", 300: "A", 360: "3"},
                None,
                {160: IDENTITY[0]},
                "TRANSCRIPT TOTALS",
                "GPA Earned Hours GPA Hours Quality Points Attempt Hours",
                "Overall 4.0 3 3 12 3",
            ]
        )
    )
    assert result.totals_match is True
    assert result.records[0].title == "Calculus"


def test_local_summary(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    from tools.transcripts import check_local

    data, truth = generate(0)
    monkeypatch.setattr(sys, "argv", ["check_local", "unused"])
    monkeypatch.setattr(Path, "open", lambda *_: BytesIO(data))
    assert check_local.main() == 0
    output = capsys.readouterr().out
    assert "Fall 2024" in output
    assert all(s not in output for s in IDENTITY)
    assert all(r.title not in output and r.code not in output for r in truth.records)


def test_busy(client: TestClient) -> None:
    from gamecock.http.transcripts import _slots, _uploads

    pdf = {"file": ("x.pdf", generate(0)[0], "application/pdf")}

    def check_busy() -> None:
        response = client.post(URL, files=pdf)
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["detail"]["code"] == "parser-busy"

    with _slots, _slots:
        check_busy()
    for _ in range(8):
        assert _uploads.acquire(blocking=False)
    try:
        check_busy()
    finally:
        _uploads.release(8)
    assert client.post(URL, files=pdf).status_code == 200


PARTIAL = (
    b'--x\r\nContent-Disposition: form-data; name="file"; filename="Invented Person.pdf"\r\n'
    b"Content-Type: application/pdf\r\n\r\n%PDF-1.4 invented text"
)


@pytest.mark.parametrize("first", [None, PARTIAL])
@pytest.mark.parametrize("ending", ["timeout", "disconnect", "cancel"])
def test_unfinished_uploads_release_their_place(
    monkeypatch: pytest.MonkeyPatch, first: bytes | None, ending: str
) -> None:
    import asyncio

    from starlette.requests import Request
    from starlette.responses import JSONResponse, Response
    from starlette.types import Message

    from gamecock.http import transcripts

    free: list[int] = []
    chunks = [first] if first else []

    async def receive() -> Message:
        free.append(transcripts._slots._value)
        if chunks:
            return {"type": "http.request", "body": chunks.pop(), "more_body": True}
        if ending == "disconnect":
            return {"type": "http.disconnect"}
        await asyncio.sleep(30)
        raise AssertionError

    async def run() -> object:
        headers = [(b"content-type", b"multipart/form-data; boundary=x")]
        request = Request({"type": "http", "method": "POST", "headers": headers}, receive)
        task = asyncio.create_task(transcripts.parse_upload(request, Response()))
        if ending == "cancel":
            await asyncio.sleep(0.05)
            task.cancel()
        return await task

    monkeypatch.setattr(transcripts, "UPLOAD_SECONDS", 0.05 if ending == "timeout" else 30)
    if ending == "cancel":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(run())
    else:
        result = asyncio.run(run())
        assert isinstance(result, JSONResponse)
        assert result.status_code == (408 if ending == "timeout" else 400)
        assert b"nvented" not in bytes(result.body)
    assert set(free) == {2}
    assert transcripts._slots._value == 2
    assert transcripts._uploads._value == 8


@pytest.mark.parametrize(
    ("grades", "printed", "matches"),
    [
        ("AAB", "3.66", True),
        ("AAB", "3.67", True),
        ("AAB", "3.666", True),
        ("AAB", "3.667", True),
        ("AAB", "3.6666", True),
        ("AAB", "3.65", False),
        ("AAB", "3.68", False),
        ("ABB", "3.33", True),
        ("ABB", "3.34", False),
        ("B", "3.00", True),
        ("B", "3.000", True),
        ("B", "2.99", False),
        ("B", "3.01", False),
        ("C", "1.99", False),
        ("F", "0.00", True),
        ("F", "0.01", False),
        ("S", "0.00", True),
    ],
)
def test_printed_gpa_must_be_rounded_or_cut(grades: str, printed: str, matches: bool) -> None:
    from gamecock.transcript.rows import Line, parse_lines

    def line(*cells: tuple[float, str]) -> Line:
        return list(cells)

    points = sum(3 * {"A": 4, "B": 3, "C": 2}.get(g, 0) for g in grades)
    hours = 3 * len(grades)
    earned = 0 if grades == "F" else hours
    gpa_hours = 0 if grades == "S" else hours
    rows = [
        line((10, "MATH"), (60, str(141 + i)), (110, "Synthetic"), (300, g), (350, "3.000"))
        for i, g in enumerate(grades)
    ]
    result = parse_lines(
        [
            line((10, "INSTITUTION CREDIT")),
            line((10, "Term: Fall 2024")),
            line((10, "SUBJ"), (60, "CRSE"), (110, "TITLE"), (300, "GRADE"), (350, "CREDIT")),
            *rows,
            line((10, "TRANSCRIPT TOTALS")),
            line((10, f"Overall {hours}.0 {earned}.0 {gpa_hours}.0 {points}.00 {printed}")),
        ]
    )
    assert result.totals_match is matches


def test_factory_upload_limits() -> None:
    from tools.transcripts.smoke import check_uploads

    from gamecock.http.app import create_app

    with TestClient(create_app()) as app_client:
        check_uploads(app_client)


def test_unreadable_number() -> None:
    result = extract(
        draw(
            [
                "INSTITUTION CREDIT",
                "Term: Spring 2024",
                {30: "Subject", 90: "Course", 160: "Title", 280: "Grade", 340: "Credit Hours"},
                {30: "MATH", 90: "???", 160: "Unreadable", 280: "B", 340: "3.0"},
            ]
        )
    )
    assert not result.records
    assert result.issues[0].code == "invalid-course"
    assert "MATH" not in result.model_dump_json()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux address space limit")
def test_memory_limit() -> None:
    import subprocess

    # Run separately so the test runner keeps its original resource limits.
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import resource; from gamecock.transcript.worker import limit_memory; "
            "limit_memory(); assert max(resource.getrlimit(resource.RLIMIT_AS)) <= 2**30",
        ],
        check=True,
    )


def test_benchmark_review_cases() -> None:
    # Pin benchmark coverage independently of the generator's expected output.
    titles, placeholders, topics = [parse_transcript(generate(i)[0]) for i in (12, 13, 14)]
    assert [r.title for r in titles.records] == [
        "Web Page Design",
        "Unofficial Histories",
        "Advanced Methods for Program Design",
        "Field Experience in Student Teaching",
    ]
    assert [r.code for r in placeholders.records[:2]] == ["CHEM 1XXL", "HIST 2--"]
    assert [r.superseded for r in topics.records] == [False, False]
    assert topics.computed.earned == 6
    assert [issue.code for issue in topics.issues] == ["possible-repeat"]
