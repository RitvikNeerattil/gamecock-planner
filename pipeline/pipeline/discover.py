"""Discover catalog and major-map sources and prewarm their shared cache."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from urllib.parse import urldefrag, urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Tag

from pipeline.fetch import Fetcher, FetchError, Response

BULLETIN = "https://academicbulletins.sc.edu"
UNDERGRAD = BULLETIN + "/undergraduate/"
SITEMAP = BULLETIN + "/sitemap.xml"
PROGRAM_INDEX = UNDERGRAD + "programs-az/"
CORE = UNDERGRAD + "carolina-core-courses/"
FOUNDING = UNDERGRAD + "founding-document-courses/"
REGULATIONS = UNDERGRAD + "policies-regulations/undergraduate-academic-regulations/"
MAP_BASE = "https://sc.edu/about/offices_and_divisions/advising/advisor_toolbox/major_maps/"
ARCHIVE = MAP_BASE + "major-map-archive/"
REPOSITORY = MAP_BASE + "major-map-repository/"
YEAR = re.compile(r"\b(20\d{2})\s*[-\u2013]\s*(20\d{2})\b")


def soup(response: Response) -> BeautifulSoup:
    return BeautifulSoup(response.body, "html.parser")


def text(tag: Tag) -> str:
    printed = tag.get_text(" ", strip=True)
    return " ".join(printed.replace("\u200b", "").replace("\ufeff", "").split())


def slug(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def page_id(url: str) -> str:
    return urlsplit(url).path.rstrip("/").removesuffix("/index.php").split("/")[-1]


def title_id(value: str) -> str:
    value = re.sub(r"\b(?:[A-Z]\.\s*){2,}", lambda m: re.sub(r"[.\s]", "", m[0]), value)
    return slug(value.replace("\u2019", "").replace("'", ""))


def bulletin_program_ids(index: Response) -> dict[str, str]:
    return {
        title_id(text(link)): page_id(url)
        for link, url in _links(index, "#textcontainer a[href], main a[href]")
        if url.startswith(UNDERGRAD) and len(urlsplit(url).path.strip("/").split("/")) >= 3
    }


def _links(page: Response, selector: str) -> Iterable[tuple[Tag, str]]:
    for link in soup(page).select(selector):
        href = link.get("href")
        if isinstance(href, str):
            yield link, urldefrag(urljoin(page.url, href))[0]


@dataclass(frozen=True)
class BulletinIndex:
    year: str
    pages: tuple[str, ...]
    courses: tuple[str, ...]
    programs: tuple[str, ...]


def bulletin_index(fetcher: Fetcher) -> BulletinIndex:
    sitemap = fetcher.fetch(SITEMAP)
    # ElementTree rejects external entities; the official sitemap is treated as data.
    root = ElementTree.fromstring(sitemap.body)  # noqa: S314
    pages = {
        node.text.strip()
        for node in root.iterfind(".//{*}loc")
        if node.text
        and node.text.strip().startswith(UNDERGRAD)
        and not urlsplit(node.text.strip()).query
        and node.text.strip().endswith("/")
    }
    courses = {
        url
        for url in pages
        if re.fullmatch(r"/undergraduate/course-descriptions/[^/]+/", urlsplit(url).path)
    }
    index = fetcher.fetch(PROGRAM_INDEX)
    edition = soup(index).select_one("#edition")
    match = YEAR.search(text(edition)) if edition is not None else None
    programs = {
        url
        for _, url in _links(index, "#textcontainer a[href], main a[href]")
        if url in pages and len(urlsplit(url).path.strip("/").split("/")) >= 3
    }
    if match is None or not courses or not programs:
        raise ValueError("Bulletin index is missing the edition, course pages, or program links")
    return BulletinIndex(
        "-".join(match.groups()),
        tuple(sorted(pages)),
        tuple(sorted(courses)),
        tuple(sorted(programs)),
    )


@dataclass(frozen=True, order=True)
class MapLink:
    year: str
    url: str
    title: str
    program_id: str | None = None
    degree: str | None = None
    college: str | None = None


def map_links(page: Response, *, program_id: str | None = None) -> tuple[MapLink, ...]:
    match = YEAR.search(text(soup(page).select_one("main") or soup(page)))
    page_year = "-".join(match.groups()) if match else None
    found: dict[str, MapLink] = {}
    for link, url in _links(page, "a[href]"):
        parts = urlsplit(url)
        if parts.netloc not in {"sc.edu", "www.sc.edu"} or not parts.path.lower().endswith(".pdf"):
            continue
        row = link.find_parent("tr")
        cells = row.find_all("td", recursive=False) if row else []
        row_year = YEAR.fullmatch(re.sub(r"\s+", "", text(cells[0]))) if cells else None
        url_year = YEAR.search(parts.path)
        year = row_year or url_year
        is_map = "major map" in text(link).lower() or "/major_maps/" in parts.path.lower()
        if not is_map or (year is None and (program_id is None or page_year is None)):
            continue
        archive_row = row_year is not None and len(cells) >= 6
        title = text(cells[4]) if archive_row else text(link)
        catalog_year = "-".join(year.groups()) if year else page_year
        if catalog_year is not None:
            found[url] = MapLink(
                catalog_year,
                url,
                title,
                program_id,
                text(cells[3]) if archive_row else None,
                text(cells[1]) if archive_row else None,
            )
    return tuple(sorted(found.values()))


def repository_pages(page: Response) -> tuple[str, ...]:
    return tuple(
        sorted(
            {
                url
                for _, url in _links(page, "a[href]")
                if url.startswith(REPOSITORY)
                and page_id(url) != page_id(REPOSITORY)
                and (url.endswith("/") or url.endswith("/index.php"))
            }
        )
    )


def map_index(
    fetcher: Fetcher, *, follow_repository: bool = True
) -> dict[str, tuple[MapLink, ...]]:
    archive = fetcher.fetch(ARCHIVE)
    repository = fetcher.fetch(REPOSITORY)
    found = {entry.url: entry for entry in (*map_links(archive), *map_links(repository))}
    if follow_repository:
        for url in repository_pages(repository):
            page = fetcher.fetch(url)
            for entry in map_links(page, program_id=page_id(url)):
                found.setdefault(entry.url, entry)
    grouped: dict[str, list[MapLink]] = defaultdict(list)
    for entry in sorted(found.values()):
        grouped[entry.year].append(entry)
    if not grouped:
        raise ValueError("Major-map indexes contain no PDF links")
    return {year: tuple(entries) for year, entries in sorted(grouped.items())}


def prewarm(first: Iterable[str] = (), *, refresh: bool = False) -> list[str]:
    """Run each host sequentially, with bulletin and advising fetches in parallel."""
    priorities = tuple(first)

    def cache_urls(fetcher: Fetcher, urls: Iterable[str]) -> list[str]:
        errors: list[str] = []
        for url in dict.fromkeys(urls):
            try:
                fetcher.fetch(url)
                print(f"Cached {url}", flush=True)
            except FetchError as exc:
                print(exc, file=sys.stderr, flush=True)
                errors.append(str(exc))
        return errors

    def bulletin() -> list[str]:
        fetcher = Fetcher(refresh=refresh)
        index = bulletin_index(fetcher)
        preferred = (url for url in index.programs if page_id(url) in priorities)
        return cache_urls(
            fetcher, (*preferred, CORE, FOUNDING, REGULATIONS, *index.courses, *index.pages)
        )

    def advising() -> list[str]:
        fetcher = Fetcher(refresh=refresh)
        archive = fetcher.fetch(ARCHIVE)
        repository = fetcher.fetch(REPOSITORY)
        archive_maps = map_links(archive)
        preferred_names = {re.sub(r"-[a-z]+$", "", name) for name in priorities}
        preferred = tuple(
            entry.url
            for entry in sorted(archive_maps, reverse=True)
            if slug(entry.title) in preferred_names
        )
        errors = cache_urls(
            fetcher,
            (
                *preferred,
                *(entry.url for entry in archive_maps),
                *(entry.url for entry in map_links(repository)),
            ),
        )
        for url in repository_pages(repository):
            try:
                page = fetcher.fetch(url)
            except FetchError as exc:
                print(exc, file=sys.stderr, flush=True)
                errors.append(str(exc))
                continue
            errors.extend(
                cache_urls(
                    fetcher, (entry.url for entry in map_links(page, program_id=page_id(url)))
                )
            )
        return errors

    with ThreadPoolExecutor(max_workers=2) as pool:
        bulletin_job = pool.submit(bulletin)
        advising_job = pool.submit(advising)
        return bulletin_job.result() + advising_job.result()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prewarm", action="store_true")
    parser.add_argument("--first", action="append", default=[])
    parser.add_argument("--refresh", action="store_true")
    args = parser.parse_args()
    if args.prewarm:
        return int(bool(prewarm(args.first, refresh=args.refresh)))
    fetcher = Fetcher(refresh=args.refresh)
    print(
        json.dumps(
            {
                "bulletin": asdict(bulletin_index(fetcher)),
                "maps": {
                    year: [asdict(entry) for entry in entries]
                    for year, entries in map_index(fetcher).items()
                },
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
