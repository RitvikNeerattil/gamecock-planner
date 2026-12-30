"""Command-line interface for Gamecock Planner catalog ingestion."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from gamecock.domain.base import CatalogYear
from pydantic import TypeAdapter

from pipeline.build import DATA_ROOT, OVERRIDES, SOURCES, build
from pipeline.discover import bulletin_index, map_index, prewarm
from pipeline.fetch import REPO_ROOT, Fetcher, FetchError
from pipeline.reports import catalog_years, write_reports
from pipeline.validate import inspect

_YEAR = TypeAdapter(CatalogYear)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fetch = commands.add_parser("fetch", help="populate the cache for named official URLs")
    fetch.add_argument("urls", nargs="+")
    fetch.add_argument("--refresh", action="store_true")
    discover = commands.add_parser("discover", help="list bulletin and major map sources")
    discover.add_argument("--refresh", action="store_true")
    discover.add_argument("--prewarm", action="store_true")
    discover.add_argument("--first", action="append", default=[], metavar="PROGRAM")
    builder = commands.add_parser("build", help="build and validate catalog snapshots")
    builder.add_argument("--year", action="append", required=True)
    chosen = builder.add_mutually_exclusive_group(required=True)
    chosen.add_argument("--program", action="append")
    chosen.add_argument("--all", action="store_true", help="every major and minor")
    builder.add_argument("--refresh", action="store_true")
    builder.add_argument("--overrides", type=Path, default=OVERRIDES)
    builder.add_argument("--sources", type=Path, default=SOURCES)
    coverage = commands.add_parser("coverage", help="generate Markdown coverage and discrepancies")
    coverage.add_argument("--year", action="append", default=[])
    validate = commands.add_parser("validate", help="validate saved catalog snapshots")
    validate.add_argument("--year", action="append", default=[])
    validate.add_argument(
        "--strict", action="store_true", help="fail on any published data finding"
    )
    for command in (builder, coverage, validate):
        command.add_argument("--data-root", type=Path, default=DATA_ROOT)
    for command in (builder, coverage):
        command.add_argument("--reports-root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(argv)
    try:
        match args.command:
            case "fetch":
                fetcher = Fetcher(refresh=args.refresh)
                for url in args.urls:
                    print(fetcher.fetch(url).source().model_dump_json())
            case "discover":
                if args.prewarm:
                    return int(bool(prewarm(args.first, refresh=args.refresh)))
                fetcher = Fetcher(refresh=args.refresh)
                data = {
                    "bulletin": asdict(bulletin_index(fetcher)),
                    "maps": {
                        year: [asdict(item) for item in items]
                        for year, items in map_index(fetcher).items()
                    },
                }
                print(json.dumps(data, indent=2))
            case "build":
                build(
                    tuple(_YEAR.validate_python(year) for year in args.year),
                    None if args.all else tuple(args.program),
                    fetcher=Fetcher(refresh=args.refresh),
                    data_root=args.data_root,
                    overrides_dir=args.overrides,
                    source_config=args.sources,
                )
                write_reports(catalog_years(args.data_root), reports_root=args.reports_root)
            case "coverage":
                catalogs = catalog_years(
                    args.data_root, tuple(_YEAR.validate_python(y) for y in args.year)
                )
                write_reports(catalogs, reports_root=args.reports_root)
            case "validate":
                catalogs = catalog_years(
                    args.data_root, tuple(_YEAR.validate_python(y) for y in args.year)
                )
                status = 0
                for catalog in catalogs:
                    findings = inspect(catalog)
                    print(
                        f"{catalog.manifest.year}: {len(catalog.courses)} courses, "
                        f"{len(catalog.programs)} programs, {len(findings)} catalog findings"
                    )
                    if findings != catalog.findings:
                        print(
                            "Stored validation findings differ from the current snapshot.",
                            file=sys.stderr,
                        )
                        status = 1
                    if args.strict and findings:
                        for finding in findings:
                            print(f"{finding.target}: {finding.detail}", file=sys.stderr)
                        status = 1
                return status
    except (ValueError, OSError, FetchError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0
