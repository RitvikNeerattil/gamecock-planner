import logging

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from gamecock.http.app import create_app


def test_sensitive_requests_are_redacted(
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://planner.example")
    app = create_app()

    class Submission(BaseModel):
        number: int

    @app.post("/test/{filename}")
    def submit(filename: str, body: Submission) -> None:
        raise ValueError(f"{filename} {body.number}")

    with (
        TestClient(app) as client,
        caplog.at_level(logging.INFO, logger="uvicorn.error.gamecock_access"),
    ):
        path = "/test/private-filename.pdf?token=private-query"
        invalid = client.post(
            path,
            json={"number": "private-identifier"},
            headers={"Origin": "https://planner.example"},
        )
        failed = client.post(path, json={"number": 123456789})
        missing = client.post("/private-missing.pdf")

    assert invalid.status_code == 422
    assert invalid.json() == {"detail": {"code": "invalid-request", "message": "Invalid request"}}
    assert invalid.headers["access-control-allow-origin"] == "https://planner.example"
    assert failed.status_code == 500
    assert failed.json() == {
        "detail": {"code": "internal-error", "message": "Internal server error"}
    }
    assert missing.status_code == 404
    for response in (invalid, failed, missing):
        assert response.headers["Cache-Control"] == "no-store"
        assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert [entry.getMessage().rsplit(" ", 1)[0] for entry in caplog.records] == [
        "POST /test/{filename} 422",
        "POST /test/{filename} 500",
        "POST <unmatched> 404",
    ]


def test_cors_preflights_are_limited_to_configured_origins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CORS_ORIGINS", "https://planner.example")
    with TestClient(create_app()) as client:
        allowed = client.options(
            "/api/v1/meta",
            headers={"Origin": "https://planner.example", "Access-Control-Request-Method": "GET"},
        )
        denied = client.options(
            "/api/v1/meta",
            headers={"Origin": "https://other.example", "Access-Control-Request-Method": "GET"},
        )

    assert allowed.status_code == 200
    assert allowed.headers["Access-Control-Allow-Origin"] == "https://planner.example"
    assert allowed.headers["X-Content-Type-Options"] == "nosniff"
    assert denied.status_code == 400
    assert "Access-Control-Allow-Origin" not in denied.headers
