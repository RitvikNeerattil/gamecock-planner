"""Render the hand-worked synthetic transcripts as PDFs, for the browser tests.

    python -m tools.transcripts.render OUTPUT_DIRECTORY
"""

import argparse
import json
from pathlib import Path

from tools.transcripts.generate import Line, draw

FIXTURES = Path(__file__).resolve().parents[2] / "apps/api/tests/fixtures/transcripts"


def render(fixture: Path) -> bytes:
    data = json.loads(fixture.read_text(encoding="utf-8"))
    lines: list[Line] = [
        {int(x): text for x, text in line.items()} if isinstance(line, dict) else line
        for line in data["lines"]
    ]
    return draw(lines, data["font"], data["spacing"])


def main() -> None:
    parser = argparse.ArgumentParser(description="Render the synthetic transcript fixtures")
    parser.add_argument("output", type=Path)
    output: Path = parser.parse_args().output
    output.mkdir(parents=True, exist_ok=True)
    for fixture in sorted(FIXTURES.glob("*.json")):
        (output / fixture.with_suffix(".pdf").name).write_bytes(render(fixture))


if __name__ == "__main__":
    main()
