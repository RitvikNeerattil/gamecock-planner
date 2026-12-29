"""Run from the repository root with python -m tools.transcripts.measure."""

import argparse
import os
import platform
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import perf_counter

from tools.transcripts.generate import generate

from gamecock.transcript import TranscriptError, parse_transcript


def trial(seed: int) -> tuple[int, int, bool, float, str]:
    data, truth = generate(seed)
    start = perf_counter()
    try:
        actual = parse_transcript(data)
    except TranscriptError as error:
        return 0, len(truth.records), False, perf_counter() - start, error.code
    duration = perf_counter() - start
    count = sum(a == b for a, b in zip(actual.records, truth.records, strict=False))
    return (
        count,
        max(len(actual.records), len(truth.records)),
        actual == truth,
        duration,
        "" if actual == truth else "mismatch",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("-n", type=int, default=200)
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 1))
    args = parser.parse_args()
    if args.n < 1:
        parser.error("Expected a positive count")
    print(
        platform.platform(),
        platform.processor(),
        os.cpu_count(),
        "logical processors",
        platform.python_version(),
        args.workers,
        "workers, seeds 0 to",
        args.n - 1,
    )
    start = perf_counter()
    with ThreadPoolExecutor(args.workers) as pool:
        runs = list(pool.map(trial, range(args.n)))
    elapsed = perf_counter() - start
    hits, total, exact, times, errors = zip(*runs, strict=True)
    print(
        f"Records {sum(hits)}/{sum(total)} ({sum(hits) / sum(total):.2%})",
        f"transcripts {sum(exact)}/{args.n} ({sum(exact) / args.n:.2%})",
    )
    print(
        f"Median {median(times):.3f}s p95 {sorted(times)[(95 * args.n - 1) // 100]:.3f}s",
        f"wall {elapsed:.2f}s",
    )
    print(
        "Failures",
        dict(Counter(filter(None, errors))),
        "seeds",
        [i for i, error in enumerate(errors) if error],
    )


if __name__ == "__main__":
    main()
