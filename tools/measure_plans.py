"""Plan each program for a new student, and time it. Run from the repository root:

    python -m tools.measure_plans --year 2026-2027 --workers 6

A minor is planned together with the History major.
"""

import argparse
import os
import platform
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import cache, partial
from statistics import median
from time import perf_counter

from gamecock.audit.normalize import Catalog
from gamecock.catalog.files import FileCatalogRepository
from gamecock.domain.student import AuditRequest, PlanPreferences, PlanRequest
from gamecock.planner import plan
from gamecock.settings import DEFAULT_CATALOG_DIR

BESIDE_A_MINOR = "history-ba"


@cache
def catalog(year: str) -> Catalog:
    found = FileCatalogRepository(DEFAULT_CATALOG_DIR).get_catalog(year)
    if found is None:
        raise SystemExit(f"No catalog for {year}")
    return Catalog.from_snapshot(found)


def trial(year: str, programs: tuple[str, ...]) -> tuple[str, str, float]:
    found = catalog(year)
    request = PlanRequest(
        audit=AuditRequest(year=year, program_ids=programs, records=()),
        preferences=PlanPreferences(start_term="Fall 2026"),
    )
    start = perf_counter()
    result = plan(request, found)
    return programs[-1], result.outcome, perf_counter() - start


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", default="2026-2027")
    parser.add_argument("--workers", type=int, default=min(6, os.cpu_count() or 1))
    args = parser.parse_args()
    jobs = [
        (p.id,) if p.kind == "major" else (BESIDE_A_MINOR, p.id)
        for p in catalog(args.year).programs
    ]
    print(platform.platform(), os.cpu_count(), "logical processors", platform.python_version())
    start = perf_counter()
    with ProcessPoolExecutor(args.workers) as pool:
        runs = list(pool.map(partial(trial, args.year), jobs))
    times = sorted(seconds for _, _, seconds in runs)
    outcomes = Counter(outcome for _, outcome, _ in runs)
    print(f"{args.year}: {len(runs)} programs, {args.workers} workers, {dict(outcomes)}")
    print(
        f"Median {median(times):.1f}s p90 {times[(90 * len(times) - 1) // 100]:.1f}s",
        f"slowest {times[-1]:.1f}s wall {perf_counter() - start:.0f}s",
    )
    print("No plan:", [name for name, outcome, _ in runs if outcome == "infeasible"])


if __name__ == "__main__":
    main()
