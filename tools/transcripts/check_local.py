"""Offline summary only. Use python -B -m tools.transcripts.check_local PATH."""

import sys
from collections import Counter
from pathlib import Path

from gamecock.transcript import MAX_BYTES, TranscriptError, parse_transcript


def main() -> int:
    if len(sys.argv) != 2:
        print("Supply one PDF path.")
        return 2
    try:
        with Path(sys.argv[1]).open("rb") as stream:
            result = parse_transcript(stream.read(MAX_BYTES + 1))
    except OSError, ValueError, TranscriptError:
        print("Unable to parse.")
        return 1
    print("Records", len(result.records))
    print("Terms", dict(Counter(r.term for r in result.records)))
    print(
        "Unrecognised grades",
        sorted({r.grade for r in result.records if r.status == "unresolved" and r.grade}),
    )
    print("Totals match", result.totals_match)
    return 0


if __name__ == "__main__":
    sys.exit(main())
