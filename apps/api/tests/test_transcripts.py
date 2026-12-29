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
from gamecock.http.transcripts import router
from gamecock.transcript import parse_transcript
from gamecock.transcript.rows import classify
from gamecock.transcript.worker import extract

URL = "/api/v1/transcripts/parse"


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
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
    from gamecock.http.transcripts import _slots

    with _slots, _slots:
        response = client.post(URL, content=IDENTITY[0])
        assert response.status_code == 503
        assert response.headers["Retry-After"] == "5"
        assert response.headers["Cache-Control"] == "no-store"
        assert response.json()["detail"]["code"] == "parser-busy"
        assert IDENTITY[0] not in response.text
    assert client.post(URL).status_code == 400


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
