from __future__ import annotations

import base64
import json
import re
import sys
import zlib
from pathlib import Path
from typing import Any

import pytest
from tools.transcripts import render

from gamecock.domain.student import CourseRecord, TranscriptTotals

FIXTURES_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "transcripts"
REPO_ROOT = Path(__file__).resolve().parents[4]

_SECTION_MARKERS = frozenset(
    {
        "TRANSFER CREDIT ACCEPTED BY INSTITUTION",
        "INSTITUTION CREDIT",
        "TRANSCRIPT TOTALS",
        "COURSES IN PROGRESS",
    }
)
_PII_PREFIXES = (
    "Student Name:",
    "Name:",
    "Student ID:",
    "ID:",
    "Birth Date:",
    "Date of Birth:",
    "DOB:",
    "Address:",
    "Account Holder:",
    "Account Number:",
)


def _fixture_paths() -> list[Path]:
    return sorted(FIXTURES_DIR.glob("*.json"))


def _load_fixture(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _extract_identity_strings(lines: list[Any]) -> list[str]:
    tokens: list[str] = []
    for item in lines:
        if not isinstance(item, str):
            continue
        if item.strip().upper() in _SECTION_MARKERS:
            break
        for prefix in _PII_PREFIXES:
            if item.startswith(prefix):
                raw_val = item[len(prefix) :].strip()
                if not raw_val:
                    continue
                tokens.append(raw_val)
                if prefix in ("Student Name:", "Name:", "Account Holder:"):
                    for part in raw_val.split():
                        if len(part) >= 3:
                            tokens.append(part)
                elif prefix == "Address:":
                    parts = [p.strip() for p in raw_val.split(",") if p.strip()]
                    if parts:
                        tokens.append(parts[0])
                    if len(parts) >= 3:
                        state_zip = parts[-1].split()
                        if len(state_zip) >= 2:
                            tokens.append(state_zip[-1])
                break
    return list(dict.fromkeys(tokens))


def _coerce_draw_lines(lines: list[Any]) -> list[str | dict[int, str] | None]:
    coerced: list[str | dict[int, str] | None] = []
    for line in lines:
        if isinstance(line, dict):
            coerced.append({int(k): str(v) for k, v in line.items()})
        else:
            coerced.append(line)
    return coerced


def _unpacked(pdf: bytes) -> bytes:
    """The whole file with its page streams unpacked.

    How well zlib packs differs by platform, and with it the packed lengths and offsets.
    """
    pdf = re.sub(
        rb"stream\n(.*?)endstream",
        lambda m: zlib.decompress(base64.a85decode(m[1].strip().removesuffix(b"~>"))),
        pdf,
        flags=re.S,
    )
    return re.sub(rb"/Length \d+|\b\d{10}(?= \d{5} n)|(?<=startxref\n)\d+", b"", pdf)


def test_the_demo_transcript_is_the_invented_student() -> None:
    demo = Path(__file__).resolve().parents[4] / "demo" / "invented-transcript.pdf"
    fixture = render.FIXTURES / "01_plain_student.json"
    # All of its content, so that no other transcript can ever take its place unnoticed.
    assert _unpacked(demo.read_bytes()) == _unpacked(render.render(fixture))


def test_fixture_directory_has_independent_fixtures() -> None:
    paths = _fixture_paths()
    assert len(paths) >= 14


@pytest.mark.parametrize("fixture_path", _fixture_paths(), ids=lambda p: p.name)
def test_fixture_schema_and_domain_validation(fixture_path: Path) -> None:
    fixture = _load_fixture(fixture_path)

    assert isinstance(fixture.get("description"), str)
    assert fixture["description"].strip()
    assert isinstance(fixture.get("font"), str)
    assert fixture["font"].strip()
    spacing = fixture.get("spacing")
    assert isinstance(spacing, (int, float))
    assert spacing > 0

    lines = fixture.get("lines")
    assert isinstance(lines, list)
    assert len(lines) > 0
    for line in lines:
        if line is None or isinstance(line, str):
            continue
        assert isinstance(line, dict)
        for key, value in line.items():
            assert isinstance(key, str)
            x_pos = int(key)
            assert 0 <= x_pos <= 612
            assert isinstance(value, str)

    has_expected = "expected" in fixture
    has_error = "expected_error" in fixture
    assert has_expected != has_error

    if has_error:
        assert isinstance(fixture["expected_error"], str)
        assert fixture["expected_error"].strip()
        return

    expected = fixture["expected"]
    assert isinstance(expected, dict)
    records = expected["records"]
    assert isinstance(records, list)

    for idx, rec in enumerate(records, start=1):
        assert rec["id"] == f"r{idx}"
        to_validate = {**rec, "status": "no_credit"} if rec.get("status") == "unresolved" else rec
        CourseRecord.model_validate(to_validate)

    TranscriptTotals.model_validate(expected["computed"])
    totals_match = expected["totals_match"]
    assert totals_match is None or isinstance(totals_match, bool)


@pytest.mark.parametrize("fixture_path", _fixture_paths(), ids=lambda p: p.name)
def test_parse_independent_transcript_fixture(fixture_path: Path) -> None:
    if (REPO_ROOT / "tools").is_dir() and str(REPO_ROOT) not in sys.path:
        sys.path.insert(0, str(REPO_ROOT))

    generate_mod = pytest.importorskip("tools.transcripts.generate")
    transcript_mod = pytest.importorskip("gamecock.transcript")

    fixture = _load_fixture(fixture_path)
    draw_lines = _coerce_draw_lines(fixture["lines"])
    pdf_bytes: bytes = generate_mod.draw(
        draw_lines,
        font=fixture["font"],
        spacing=fixture["spacing"],
    )
    identity_strings = _extract_identity_strings(fixture["lines"])

    if "expected_error" in fixture:
        try:
            transcript_mod.parse_transcript(pdf_bytes)
        except Exception as exc:
            err_lower = str(exc).lower()
            for token in identity_strings:
                assert token.lower() not in err_lower, (
                    f"Identity token {token!r} leaked in error for {fixture_path.name}"
                )
        else:
            pytest.fail(
                f"Expected parse_transcript to reject {fixture_path.name} "
                f"({fixture['expected_error']!r})"
            )
        return

    parsed = transcript_mod.parse_transcript(pdf_bytes)
    expected = fixture["expected"]

    actual_records = [rec.model_dump() for rec in parsed.records]
    assert actual_records == expected["records"]
    assert parsed.computed.model_dump() == expected["computed"]
    assert parsed.totals_match == expected["totals_match"]

    serialized_lower = parsed.model_dump_json().lower()
    for token in identity_strings:
        assert token.lower() not in serialized_lower, (
            f"Identity token {token!r} leaked in parsed JSON for {fixture_path.name}"
        )
