"""Build a stable catalog snapshot for selected years and program IDs."""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urldefrag, urljoin, urlsplit

from gamecock.domain.catalog import (
    CarolinaCore,
    Course,
    Discrepancy,
    GpaRule,
    Manifest,
    Program,
    ProgramKind,
    ProgramSummary,
    SourceRef,
)
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    Component,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
    iter_nodes,
)
from pydantic import HttpUrl

from pipeline.catalog import Catalog, Evidence, Skipped, write_catalog
from pipeline.core import CORE_RULES, InferredCompanion, parse_core
from pipeline.corroborate import (
    Corroboration,
    CorroborationSpec,
    corroborate,
    read_corroborations,
)
from pipeline.courses import parse_courses
from pipeline.crosscheck import compare_integrative, compare_maps, confirmed_courses, manual_rules
from pipeline.discover import (
    CORE,
    FOUNDING,
    PROGRAM_INDEX,
    REGULATIONS,
    UNDERGRAD,
    BulletinIndex,
    MapLink,
    bulletin_index,
    bulletin_program_ids,
    map_index,
    page_id,
    slug,
    soup,
    text,
    title_id,
)
from pipeline.fetch import REPO_ROOT, Fetcher, Response
from pipeline.maps import MapEvidence, NamedMap, parse_bulletin_maps, parse_pdf_map, with_labs
from pipeline.matching import ProgramMap, match_maps
from pipeline.overrides import apply_overrides, load_overrides
from pipeline.phrases import Reference
from pipeline.policies import apply_major_policies, policy_sources
from pipeline.programs import named_courses, parse_program
from pipeline.reference import load_reference
from pipeline.regulations import parse_regulations
from pipeline.validate import inspect

DATA_ROOT = REPO_ROOT / "data" / "catalog"
SOURCES = REPO_ROOT / "pipeline" / "sources.toml"
OVERRIDES = REPO_ROOT / "data" / "overrides"


def _map_component(codes: tuple[str, ...]) -> Component:
    if any(code == "CC" or code.startswith("CC-") for code in codes):
        return "carolina_core"
    if "MR" in codes:
        return "major"
    if "CR" in codes:
        return "college"
    return "program"


def _historical_program(identifier: str, entry: MapLink, evidence: MapEvidence) -> Program:
    groups: dict[Component, list[RequirementNode]] = defaultdict(list)
    total = evidence.summary.total
    if total is None:
        raise ValueError(f"Missing official degree total for {entry.year}/{identifier}")
    tags = {(row.term, row.item): row.requirement_codes for row in evidence.rows}
    for term in evidence.terms:
        for index, item in enumerate(term.items, 1):
            category = _map_component(tags.get((term.index, index), ()))
            key = f"map-{term.index}-{index}"
            choices = tuple(
                CourseNode(id=f"{key}-{number}", course=code, label=code, min_grade=item.min_grade)
                for number, code in enumerate(item.courses, 1)
            )
            node: RequirementNode
            if len(choices) == 1:
                node = choices[0].model_copy(update={"hours": item.hours})
            elif choices:
                node = AnyNode(id=key, label=item.label, hours=item.hours, children=choices)
            else:
                node = ManualNode(
                    id=key,
                    label=item.label,
                    hours=item.hours,
                    reason="Advising map names a slot but gives no complete rule.",
                )
            groups[category].append(node)
    roots = tuple(
        AllNode(
            id=component.replace("_", "-"),
            label=component.replace("_", " ").title(),
            component=component,
            source_ids=(evidence.source.id,),
            children=tuple(nodes),
        )
        for component, nodes in sorted(groups.items())
    )
    return Program(
        id=identifier,
        year=entry.year,
        kind="major",
        title=entry.title,
        degree=entry.degree,
        college=entry.college or "University of South Carolina",
        total_hours=total,
        major_map=evidence.terms,
        requirements=roots,
        sources=(evidence.source,),
        trust="ingested",
        trust_note="Requirements from one advising map; course metadata uses the current bulletin.",
    )


def _read_maps(fetcher: Fetcher, links: Sequence[ProgramMap]) -> dict[str, MapEvidence | str]:
    """Parse map PDFs side by side. A map that cannot be read gives the reason instead."""
    pages = [fetcher.fetch(entry.link.url) for entry in links]
    years = [entry.link.year for entry in links]
    if len(pages) < 8:
        evidence = [_read_map(page, year) for page, year in zip(pages, years, strict=True)]
    else:
        with ProcessPoolExecutor() as pool:
            evidence = list(pool.map(_read_map, pages, years, chunksize=4))
    return dict(zip([page.url for page in pages], evidence, strict=True))


def _read_map(response: Response, year: str) -> MapEvidence | str:
    try:
        return parse_pdf_map(response, year=year)
    except ValueError as error:
        return str(error)


def _map_rules(program: Program, maps: tuple[NamedMap, ...]) -> Program:
    """GPA rules and the semester plan, when the maps print one for the whole major."""
    sources = {entry.evidence.source.id: entry.evidence.source for entry in maps}
    rules = list(program.gpa_rules)
    minimums = {entry.evidence.summary.institutional_gpa for entry in maps} - {None}
    if minimums:
        rules.append(
            GpaRule(
                label="Institutional GPA",
                minimum=min(value for value in minimums if value is not None),
                scope="institutional",
                apply_forgiveness=True,
            )
        )
    known = {source.id for source in program.sources}
    program = program.model_copy(
        update={
            "gpa_rules": tuple(rules),
            "sources": (
                *program.sources,
                *(source for key, source in sources.items() if key not in known),
            ),
        }
    )
    # Without a general map every student picks a concentration, and no one plan fits all.
    if maps[0].title:
        return program
    evidence = maps[0].evidence
    # Read the numeric GPA rule from the map appendix, separately from the marked rows.
    minimum = evidence.summary.program_gpa
    if minimum is not None:
        slots = {(row.term, row.item) for row in evidence.rows if row.program_gpa}
        matched = {
            code
            for term in evidence.terms
            for index, item in enumerate(term.items, 1)
            if (term.index, index) in slots
            for code in item.courses
        }
        unnamed = [
            item.label.casefold()
            for term in evidence.terms
            for index, item in enumerate(term.items, 1)
            if (term.index, index) in slots and not item.courses
        ]
        has_elective = any("major elective" in label for label in unnamed)
        nodes = tuple(
            sorted(
                node.id
                for root in program.requirements
                for node in iter_nodes(root)
                if has_elective
                and (
                    node.id == "major-electives-or-concentration"
                    or (isinstance(node, CreditsNode) and node.label == "Subject electives")
                )
            )
        )
        if "major-electives-or-concentration" in nodes:
            nodes = ("major-electives-or-concentration",)
        # An unknown slot would leave courses out, and the GPA shown would be wrong.
        if (matched or nodes) and (nodes or not unnamed):
            rules.append(
                GpaRule(
                    label="Program GPA",
                    minimum=minimum,
                    scope="nodes",
                    extra_courses=tuple(sorted(matched)),
                    node_ids=nodes,
                )
            )
    update = {
        "gpa_rules": tuple(rules),
        "major_map": evidence.terms,
    }
    return Program.model_validate(program.model_copy(update=update).model_dump())


def _trust_note(
    program: Program,
    maps: tuple[NamedMap, ...],
    courses: Mapping[str, Course],
    corroborated: bool,
    findings: int,
) -> str:
    """Say what stands behind an imported program, and why it is not marked verified."""
    parts: list[str] = []
    if maps:
        same, total = confirmed_courses(program, maps, courses)
        parts.append(
            f"Major maps name {same} of the {total} courses these requirements name, "
            "with the same minimum grade."
            if total
            else "The major map was compared with the bulletin."
        )
    elif not corroborated:
        parts.append("The bulletin page is the only official source we could read.")
    if findings:
        parts.append(
            f"Official sources differ on {findings} point{'s' if findings > 1 else ''}, still open."
        )
    if rules := manual_rules(program):
        parts.append(f"An advisor has to check {rules} rule{'s' if rules > 1 else ''}.")
    parts.append("No reviewer has confirmed every rule against two sources.")
    return " ".join(parts)


def _load_courses(
    fetcher: Fetcher, index: BulletinIndex
) -> tuple[dict[str, Course], list[SourceRef]]:
    courses: dict[str, Course] = {}
    sources: list[SourceRef] = []
    for url in index.courses:
        response = fetcher.fetch(url)
        sources.append(response.source())
        for course in parse_courses(response):
            if course.code in courses:
                raise ValueError(
                    f"Duplicate course {course.code}: {url} and {courses[course.code].url}"
                )
            courses[course.code] = course
    return courses, sources


def _companion_links(
    courses: dict[str, Course],
    *,
    core_source_id: str | None = None,
    source_ids_by_url: dict[str, str] | None = None,
) -> tuple[InferredCompanion, ...]:
    for code, course in list(courses.items()):
        if (
            course.companion is not None
            and (partner := courses.get(course.companion))
            and partner.companion is None
        ):
            courses[partner.code] = partner.model_copy(update={"companion": code})
    inferred: list[InferredCompanion] = []
    for code in sorted(courses):
        lecture = courses[code]
        lab_code = f"{code}L"
        lab = courses.get(lab_code)
        if lab is None or lecture.companion is not None or lab.companion is not None:
            continue
        if not (
            any(item.outcome == "SCI" for item in lecture.core)
            and any(item.outcome == "SCI" for item in lab.core)
        ):
            continue
        lecture_title = " ".join(lecture.title.split()).casefold()
        lab_title = " ".join(lab.title.split()).casefold()
        if lab_title not in {f"{lecture_title} lab", f"{lecture_title} laboratory"}:
            continue
        courses[code] = lecture.model_copy(update={"companion": lab_code})
        courses[lab_code] = lab.model_copy(update={"companion": code})
        cites = tuple(
            dict.fromkeys(
                s
                for s in (
                    core_source_id,
                    (source_ids_by_url or {}).get(str(lecture.url)),
                    (source_ids_by_url or {}).get(str(lab.url)),
                )
                if s is not None
            )
        )
        if cites:
            inferred.append(
                InferredCompanion(
                    lecture=code,
                    lab=lab_code,
                    reason=(
                        "Both courses carry Core SCI, share subject and number, and the lab "
                        "title extends the lecture title with Lab/Laboratory; no printed "
                        "corequisite field exists."
                    ),
                    source_ids=cites,
                )
            )
    return tuple(inferred)


def _program_kind(title: str) -> ProgramKind:
    if re.search(r"\bminor\b", title, re.I):
        return "minor"
    if re.search(r"\bcertificate\b", title, re.I):
        return "certificate"
    return "major"


def _program_index(
    index: BulletinIndex,
    index_page: Response,
    programs: dict[str, Program],
    fetcher: Fetcher,
) -> tuple[ProgramSummary, ...]:
    program_urls = set(index.programs)
    titles: dict[str, str] = {}
    for link in soup(index_page).select("#textcontainer a[href], main a[href]"):
        href = link.get("href")
        if not isinstance(href, str):
            continue
        url = urldefrag(urljoin(index_page.url, href))[0]
        if url in program_urls:
            titles.setdefault(url, text(link))

    colleges: dict[str, str] = {}
    summaries: list[ProgramSummary] = []
    for url in index.programs:
        identifier = slug(page_id(url))
        if identifier in programs:
            program = programs[identifier]
            summaries.append(
                ProgramSummary(
                    id=program.id,
                    kind=program.kind,
                    title=program.title,
                    college=program.college,
                    excluded_with=program.excluded_with,
                    trust=program.trust,
                    bulletin_url=HttpUrl(url),
                )
            )
            continue
        title = titles.get(url)
        if not title:
            raise ValueError(f"Missing program title in bulletin index for {url}")
        parts = urlsplit(url).path.strip("/").split("/")
        college_slug = parts[1] if len(parts) > 1 else ""
        if college_slug not in colleges:
            college_page = fetcher.fetch(f"{UNDERGRAD}{college_slug}/")
            heading = soup(college_page).select_one("h1.page-title, main h1")
            colleges[college_slug] = text(heading) if heading else "University of South Carolina"
        summaries.append(
            ProgramSummary(
                id=identifier,
                kind=_program_kind(title),
                title=title,
                college=colleges[college_slug],
                trust="not_yet",
                bulletin_url=HttpUrl(url),
            )
        )
    return tuple(sorted(summaries, key=lambda item: item.id))


@dataclass(frozen=True)
class _Context:
    """What every program of one catalog year is read against."""

    year: str
    fetcher: Fetcher
    index: BulletinIndex
    core: CarolinaCore
    courses: dict[str, Course]
    reference: Reference
    corroborations: tuple[CorroborationSpec, ...]


def _reason(error: ValueError) -> str:
    """The message without its address. The program index already links the page."""
    return re.sub(r":? https?://\S+", "", str(error).splitlines()[0])[:300]


def _named_maps(
    group: Sequence[ProgramMap], read: Mapping[str, MapEvidence | str]
) -> tuple[NamedMap, ...]:
    maps: list[NamedMap] = []
    for entry in group:
        evidence = read[entry.link.url]
        if isinstance(evidence, str):
            raise ValueError(evidence)
        maps.append(NamedMap(title=entry.concentration, evidence=evidence))
    return tuple(maps)


def _current_program(
    url: str, maps: tuple[NamedMap, ...], context: _Context
) -> tuple[Program, Evidence, tuple[Discrepancy, ...]]:
    """Read a program from its bulletin page and compare it with the other sources."""
    core, year = context.core, context.year
    page = context.fetcher.fetch(url)
    identifier = slug(page_id(url))
    display = soup(page).select_one("h1.page-title")
    names = {identifier, title_id(text(display))} if display else {identifier}
    integrative = {
        code for item in core.integrative if item.program_id in names for code in item.courses
    }
    program, bulletin = parse_program(
        page,
        year=year,
        founding=core.founding_documents,
        founding_source=core.sources[1],
        integrative=tuple(sorted(integrative)),
        integrative_source=core.sources[0],
        reference=context.reference,
    )
    tabs = parse_bulletin_maps(page)
    printed_maps, printed_tabs = maps, tabs
    findings: list[Discrepancy] = []
    findings.extend(compare_integrative(program, bulletin, integrative, core.sources[0]))
    if program.kind == "major":
        named = named_courses(page)
        maps = with_labs(maps, context.courses, named)
        tabs = with_labs(tabs, context.courses, named)
        if maps:
            findings.extend(
                compare_maps(program, bulletin, maps, context.courses, tabs, named=named)
            )
            program = _map_rules(program, maps)
        elif len(tabs) == 1:
            program = program.model_copy(update={"major_map": tabs[0].evidence.terms})
        college, departments = policy_sources(url, context.index, context.fetcher)
        program, different = apply_major_policies(
            program, page, college, departments, maps[0].evidence if maps else None
        )
        findings.extend(different)
    corroboration: list[Corroboration] = []
    for spec in context.corroborations:
        if spec.program == identifier and spec.year == year:
            program, second, extra = corroborate(program, spec, context.fetcher)
            corroboration.append(second)
            findings.extend(extra)
    note = _trust_note(program, printed_maps, context.courses, bool(corroboration), len(findings))
    return (
        program.model_copy(update={"trust_note": note}),
        Evidence(
            program_id=identifier,
            bulletin=bulletin,
            bulletin_maps=printed_tabs,
            advising_maps=printed_maps,
            corroboration=tuple(corroboration),
        ),
        tuple(findings),
    )


def build(
    years: tuple[str, ...],
    identifiers: tuple[str, ...] | None,
    *,
    fetcher: Fetcher,
    data_root: Path = DATA_ROOT,
    overrides_dir: Path = OVERRIDES,
    source_config: Path = SOURCES,
) -> tuple[Catalog, ...]:
    """Write a snapshot of each year. Without ``identifiers`` the snapshot takes every
    program, and a program that cannot be read is listed with the reason."""
    index = bulletin_index(fetcher)
    urls = {slug(page_id(url)): url for url in index.programs}
    everything = identifiers is None
    identifiers = tuple(sorted(urls)) if identifiers is None else identifiers
    unknown = set(identifiers) - urls.keys()
    if unknown:
        raise ValueError(f"Unknown bulletin program IDs: {', '.join(sorted(unknown))}")
    edition_numbers = [tuple(map(int, year.split("-"))) for year in years]
    if any(
        last != first + 1 or year > index.year
        for year, (first, last) in zip(years, edition_numbers, strict=True)
    ):
        raise ValueError(f"Catalog year must be consecutive and no later than {index.year}")
    with ThreadPoolExecutor(max_workers=2) as pool:
        catalog_job = pool.submit(_load_courses, fetcher, index)
        maps_job = pool.submit(map_index, fetcher, follow_repository=False)
        courses_base, course_sources = catalog_job.result()
        map_list = maps_job.result()
    core_page, founding_page = fetcher.fetch(CORE), fetcher.fetch(FOUNDING)
    core_policy, regulation_page = fetcher.fetch(CORE_RULES), fetcher.fetch(REGULATIONS)
    index_page = fetcher.fetch(PROGRAM_INDEX)
    program_ids = bulletin_program_ids(index_page)
    source_entries = read_corroborations(source_config)
    overrides = load_overrides(overrides_dir)
    results: list[Catalog] = []
    for year in sorted(set(years)):
        core, memberships, core_evidence = parse_core(
            core_page, founding_page, core_policy, year, program_ids
        )
        regulation = parse_regulations(regulation_page, year)
        courses = {
            code: course.model_copy(update={"core": memberships.get(code, ())})
            for code, course in courses_base.items()
        }
        course_sources_by_url = {str(src.url): src.id for src in course_sources}
        inferred_companions = _companion_links(
            courses,
            core_source_id=core_evidence.source.id,
            source_ids_by_url=course_sources_by_url,
        )
        if inferred_companions:
            core_evidence = core_evidence.model_copy(
                update={"inferred_companions": inferred_companions}
            )
        programs: dict[str, Program] = {}
        evidence_by_id: dict[str, Evidence] = {}
        sources = [*course_sources, *core.sources, *regulation.sources, index_page.source()]
        findings: list[Discrepancy] = []
        skipped: list[Skipped] = []
        links = {
            identifier: match_maps(map_list.get(year, ()), identifier)
            for identifier in sorted(set(identifiers))
        }
        read = _read_maps(fetcher, [entry for group in links.values() for entry in group])
        context = _Context(
            year=year,
            fetcher=fetcher,
            index=index,
            core=core,
            courses=courses,
            reference=load_reference(fetcher, index.courses, courses),
            corroborations=source_entries,
        )
        for identifier, group in links.items():
            try:
                maps = _named_maps(group, read)
                if year == index.year:
                    program, evidence, different = _current_program(urls[identifier], maps, context)
                    findings.extend(different)
                else:
                    if not maps:
                        raise ValueError("No major map of this year can be read.")
                    program = _historical_program(identifier, group[0].link, maps[0].evidence)
                    evidence = Evidence(program_id=identifier, advising_maps=maps[:1])
            except ValueError as error:
                if not everything:
                    raise
                skipped.append(Skipped(program_id=identifier, reason=_reason(error)))
                continue
            programs[identifier] = program
            evidence_by_id[identifier] = evidence
            sources.extend(program.sources)
        applied, override_sources = apply_overrides(year, overrides, courses, programs, fetcher)
        sources.extend(override_sources)
        evidence_sources: dict[str, SourceRef] = {}
        for source in sources:
            evidence_sources.setdefault(source.id, source)
        for identifier, program in programs.items():
            discrepancy_ids = tuple(
                sorted(item.id for item in findings if item.program_id == identifier)
            )
            programs[identifier] = program.model_copy(update={"discrepancy_ids": discrepancy_ids})
        program_index = _program_index(index, index_page, programs, fetcher)
        manifest = Manifest(
            year=year,
            updated_at=max(s.retrieved_at for s in evidence_sources.values()),
            course_count=len(courses),
            program_count=len(programs),
            sources=tuple(sorted(evidence_sources.values(), key=lambda ref: str(ref.url))),
        )
        catalog = Catalog(
            manifest=manifest,
            courses=tuple(courses[key] for key in sorted(courses)),
            programs=tuple(programs[key] for key in sorted(programs)),
            core=core,
            core_details=core_evidence,
            regulations=regulation,
            evidence=tuple(evidence_by_id[key] for key in sorted(evidence_by_id)),
            discrepancies=tuple(sorted(findings, key=lambda item: item.id)),
            overrides=applied,
            program_index=program_index,
            skipped=tuple(skipped),
        )
        results.append(catalog.model_copy(update={"findings": inspect(catalog)}))
    for catalog in results:
        write_catalog(data_root, catalog)
    return tuple(results)
