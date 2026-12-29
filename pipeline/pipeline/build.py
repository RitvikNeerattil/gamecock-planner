"""Build a stable catalog snapshot for selected years and program IDs."""

from __future__ import annotations

import re
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from gamecock.domain.catalog import Course, Discrepancy, GpaRule, Manifest, Program, SourceRef
from gamecock.domain.requirements import (
    AllNode, AnyNode, Component, CourseNode, CreditsNode, ManualNode, RequirementNode, iter_nodes,
)

from pipeline.catalog import Catalog, Evidence, write_catalog
from pipeline.core import CORE_RULES, parse_core
from pipeline.corroborate import Corroboration, corroborate, read_corroborations
from pipeline.crosscheck import compare_maps
from pipeline.discover import (
    CORE, FOUNDING, PROGRAM_INDEX, REGULATIONS, BulletinIndex, MapLink, bulletin_index,
    bulletin_program_ids, map_index, page_id, soup, text, title_id,
)
from pipeline.fetch import REPO_ROOT, Fetcher, Response
from pipeline.maps import MapEvidence, parse_bulletin_map, parse_pdf_map
from pipeline.overrides import apply_overrides, load_overrides
from pipeline.policies import apply_major_policies, policy_sources
from pipeline.programs import parse_program
from pipeline.regulations import parse_regulations
from pipeline.courses import parse_courses
from pipeline.validate import inspect

DATA_ROOT = REPO_ROOT / "data" / "catalog"
SOURCES = REPO_ROOT / "pipeline" / "sources.toml"
OVERRIDES = REPO_ROOT / "data" / "overrides"


def _match_map(entries: tuple[MapLink, ...], identifier: str) -> MapLink | None:
    applicable = [row for row in entries if row.program_id == identifier
                  or (row.degree and title_id(f"{row.title}, {row.degree}") == identifier)]
    if len(applicable) > 1:
        raise ValueError(f"Several maps match {identifier}: {', '.join(e.url for e in applicable)}")
    return applicable[0] if applicable else None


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
            choices = tuple(CourseNode(id=f"{key}-{number}", course=code, label=code,
                                       min_grade=item.min_grade) for number, code in
                            enumerate(item.courses, 1))
            node: RequirementNode
            if len(choices) == 1:
                node = choices[0].model_copy(update={"hours": item.hours})
            elif choices:
                node = AnyNode(id=key, label=item.label, hours=item.hours, children=choices)
            else:
                node = ManualNode(id=key, label=item.label, hours=item.hours,
                                  reason="Advising map names a slot but gives no complete rule.")
            groups[category].append(node)
    roots = tuple(AllNode(id=component.replace("_", "-"), label=component.replace("_", " ").title(),
                          component=component, source_ids=(evidence.source.id,), children=tuple(nodes))
                  for component, nodes in sorted(groups.items()))
    return Program(id=identifier, year=entry.year, kind="major", title=entry.title,
                   degree=entry.degree, college=entry.college or "University of South Carolina",
                   total_hours=total, major_map=evidence.terms, requirements=roots,
                   sources=(evidence.source,), trust="ingested",
                   trust_note="Requirements from one advising map; course metadata uses the current bulletin.")


def _map_rules(program: Program, evidence: MapEvidence, pdf: Response) -> Program:
    rules = list(program.gpa_rules)
    if evidence.summary.institutional_gpa is not None:
        rules.append(GpaRule(label="Institutional GPA", minimum=evidence.summary.institutional_gpa,
                             scope="institutional", apply_forgiveness=True))
    # Read the numeric GPA rule from the map appendix, separately from the marked rows.
    minimum = evidence.summary.program_gpa
    if minimum is not None:
        slots = {(row.term, row.item) for row in evidence.rows if row.program_gpa}
        matched = {code for term in evidence.terms for index, item in enumerate(term.items, 1)
                   if (term.index, index) in slots for code in item.courses}
        has_elective = any(not item.courses and "major elective" in item.label.casefold()
                           for term in evidence.terms for index, item in enumerate(term.items, 1)
                           if (term.index, index) in slots)
        nodes = tuple(sorted(node.id for root in program.requirements for node in iter_nodes(root)
                             if has_elective and isinstance(node, CreditsNode)
                             and node.label == "Subject electives"))
        if matched or nodes:
            rules.append(GpaRule(label="Program GPA", minimum=minimum, scope="nodes",
                                 extra_courses=tuple(sorted(matched)), node_ids=nodes))
    update = {"gpa_rules": tuple(rules), "major_map": evidence.terms,
              "sources": (*program.sources, pdf.source(kind="major_map"))}
    return Program.model_validate(program.model_copy(update=update).model_dump())


def _load_courses(fetcher: Fetcher, index: BulletinIndex) -> tuple[dict[str, Course], list[SourceRef]]:
    courses: dict[str, Course] = {}
    sources: list[SourceRef] = []
    for url in index.courses:
        response = fetcher.fetch(url)
        sources.append(response.source())
        for course in parse_courses(response):
            if course.code in courses:
                raise ValueError(f"Duplicate course {course.code}: {url} and {courses[course.code].url}")
            courses[course.code] = course
    return courses, sources


def _companion_links(courses: dict[str, Course]) -> None:
    for code, course in courses.items():
        if course.companion is not None and (partner := courses.get(course.companion)):
            if partner.companion is None:
                courses[partner.code] = partner.model_copy(update={"companion": code})


def build(years: tuple[str, ...], identifiers: tuple[str, ...], *, fetcher: Fetcher,
          data_root: Path = DATA_ROOT, overrides_dir: Path = OVERRIDES,
          source_config: Path = SOURCES) -> tuple[Catalog, ...]:
    index = bulletin_index(fetcher)
    urls = {page_id(url): url for url in index.programs}
    unknown = set(identifiers) - urls.keys()
    if unknown:
        raise ValueError(f"Unknown bulletin program IDs: {', '.join(sorted(unknown))}")
    edition_numbers = [tuple(map(int, year.split("-"))) for year in years]
    if any(last != first + 1 or year > index.year
           for year, (first, last) in zip(years, edition_numbers, strict=True)):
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
        core, memberships, core_evidence = parse_core(core_page, founding_page, core_policy, year,
                                                       program_ids)
        regulation = parse_regulations(regulation_page, year)
        courses = {code: course.model_copy(update={"core": memberships.get(code, ())})
                   for code, course in courses_base.items()}
        _companion_links(courses)
        programs: dict[str, Program] = {}
        evidence_by_id: dict[str, Evidence] = {}
        sources = [*course_sources, *core.sources, *regulation.sources, index_page.source()]
        findings: list[Discrepancy] = []
        for identifier in sorted(set(identifiers)):
            map_entry = _match_map(map_list.get(year, ()), identifier)
            if year != index.year:
                if map_entry is None:
                    raise ValueError(f"No reachable historical major map for {year}/{identifier}")
                pdf = fetcher.fetch(map_entry.url)
                historical_map = parse_pdf_map(pdf, year=year)
                program = _historical_program(identifier, map_entry, historical_map)
                programs[identifier] = program
                evidence_by_id[identifier] = Evidence(program_id=identifier, advising_map=historical_map)
                sources.extend(program.sources)
                continue
            program_page = fetcher.fetch(urls[identifier])
            display = soup(program_page).select_one("h1.page-title")
            matching = tuple(sorted({code for item in core.integrative for code in item.courses
                                     if item.program_id == identifier or (display and
                                         item.program_id == title_id(text(display)))}))
            program, program_evidence = parse_program(
                program_page, year=year, founding=core.founding_documents,
                founding_source=core.sources[1], integrative=matching, integrative_source=core.sources[0],
            )
            bulletin_map = parse_bulletin_map(program_page)
            map_evidence = None
            if map_entry is not None and program.kind == "major":
                pdf = fetcher.fetch(map_entry.url)
                map_evidence = parse_pdf_map(pdf, year=year)
                findings.extend(compare_maps(program, program_evidence, map_evidence, courses,
                                             bulletin_map))
                program = _map_rules(program, map_evidence, pdf)
            elif bulletin_map is not None:
                program = program.model_copy(update={"major_map": bulletin_map.terms})
            if program.kind == "major":
                college, department_pages = policy_sources(program_page.url, index, fetcher)
                program, policy_findings = apply_major_policies(
                    program, program_page, college, department_pages, map_evidence,
                )
                findings.extend(policy_findings)
            additional: list[Corroboration] = []
            for spec in source_entries:
                if spec.program == identifier and spec.year == year:
                    program, corroboration, different = corroborate(program, spec, fetcher)
                    additional.append(corroboration)
                    findings.extend(different)
            programs[identifier] = program
            evidence_by_id[identifier] = Evidence(program_id=identifier, bulletin=program_evidence,
                                                  bulletin_map=bulletin_map, advising_map=map_evidence,
                                                  corroboration=tuple(additional))
            sources.extend(program.sources)
        applied, override_sources = apply_overrides(year, overrides, courses, programs, fetcher)
        sources.extend(override_sources)
        evidence_sources: dict[str, SourceRef] = {}
        for source in sources:
            evidence_sources.setdefault(source.id, source)
        for identifier, program in programs.items():
            discrepancy_ids = tuple(sorted(item.id for item in findings if item.program_id == identifier))
            programs[identifier] = program.model_copy(update={"discrepancy_ids": discrepancy_ids})
        manifest = Manifest(year=year, updated_at=max(s.retrieved_at for s in evidence_sources.values()),
                            course_count=len(courses), program_count=len(programs),
                            sources=tuple(sorted(evidence_sources.values(), key=lambda ref: str(ref.url))))
        catalog = Catalog(manifest=manifest, courses=tuple(courses[key] for key in sorted(courses)),
                          programs=tuple(programs[key] for key in sorted(programs)), core=core,
                          core_details=core_evidence, regulations=regulation,
                          evidence=tuple(evidence_by_id[key] for key in sorted(evidence_by_id)),
                          discrepancies=tuple(sorted(findings, key=lambda item: item.id)),
                          overrides=applied)
        results.append(catalog.model_copy(update={"findings": inspect(catalog)}))
    for catalog in results:
        write_catalog(data_root, catalog)
    return tuple(results)
