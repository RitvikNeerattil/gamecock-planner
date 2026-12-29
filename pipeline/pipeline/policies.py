"""Rules published in program notes and the owning college's bulletin text."""

from __future__ import annotations

import re

from gamecock.domain.catalog import Discrepancy, GpaRule, Program, RepeatRule, ScopeRef, SharingRule
from gamecock.domain.requirements import RequirementNode, iter_nodes

from pipeline.crosscheck import discrepancy
from pipeline.discover import BulletinIndex, page_id, soup, text
from pipeline.facts import GRADE, course_codes
from pipeline.fetch import Fetcher, Response
from pipeline.maps import MapEvidence

_COUNT = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5}


def _scope(nodes: dict[str, RequirementNode], phrase: str) -> str | None:
    lower = phrase.casefold().rstrip("s .")
    if lower == "carolina core":
        key = "carolina-core"
    elif lower == "lower division computing":
        key = "lower-division-computing"
    elif lower.endswith(" elective"):
        key = next(
            (
                name
                for name in ("major-electives-or-concentration", "major-electives")
                if name in nodes
            ),
            "major-electives",
        )
    elif lower.endswith(" major"):
        key = "major-courses" if "major-courses" in nodes else "major-requirements"
    else:
        return None
    return key if key in nodes else None


def _repeat(college: Response, departments: tuple[Response, ...]) -> RepeatRule | None:
    container = soup(college).select_one("#textcontainer")
    if container is None:
        return None
    prose = text(container)
    minimum = re.search(
        r"cannot repeat courses from .{1,130}?grade of ([ABCD]\+?) or better", prose, re.I
    )
    attempts = re.search(r"within (\w+) attempts", prose, re.I)
    repeat_limit = re.search(
        r"(?:repeat no more than|no more than) (\w+) courses from", prose, re.I
    )
    if not (minimum and attempts and repeat_limit):
        return None
    subjects = {
        code[:4]
        for response in departments
        for tab in soup(response).select("#coursestextcontainer")
        for row in tab.select("[data-coursecode]")
        for code in course_codes(str(row["data-coursecode"]))
    }
    if not subjects:
        raise ValueError(f"The published repeat rule has no department course lists: {college.url}")
    attempt_count = _COUNT.get(attempts[1].lower())
    course_limit = _COUNT.get(repeat_limit[1].lower())
    if attempt_count is None or course_limit is None:
        raise ValueError(f"Unrecognized repeat limits at {college.url}")
    return RepeatRule(
        subjects=tuple(sorted(subjects)),
        max_attempts=attempt_count,
        max_repeated_courses=course_limit,
        no_repeat_at_or_above=GRADE.validate_python(minimum[1].upper()),
        source_id=college.source().id,
    )


def _append_sources(program: Program, *pages: Response) -> tuple[Response, ...]:
    return tuple(
        {
            page.url: page
            for page in pages
            if page.source().id not in {source.id for source in program.sources}
        }.values()
    )


def apply_major_policies(
    program: Program,
    bulletin: Response,
    college: Response,
    departments: tuple[Response, ...],
    map_evidence: MapEvidence | None,
) -> tuple[Program, tuple[Discrepancy, ...]]:
    program_page = soup(bulletin)
    all_notes = [text(node) for node in program_page.select(".page_content p, .page_content li")]
    nodes = {node.id: node for root in program.requirements for node in iter_nodes(root)}
    sharing = list(program.sharing)
    for note in all_notes:
        match = re.search(r"^No (.+?) course may be counted toward a minor", note, re.I)
        if not match:
            continue
        for name in re.split(r",\s*(?:or\s+)?|\s+or\s+", match[1]):
            node = _scope(nodes, name)
            if node is None:
                raise ValueError(f"Unmapped major sharing scope {name!r}: {bulletin.url}")
            sharing.append(
                SharingRule(
                    a=ScopeRef(node_id=node),
                    b=ScopeRef(component="minor", where="others"),
                    note="Bulletin excludes this requirement from minor sharing.",
                    source_id=bulletin.source().id,
                )
            )
        break
    rules = list(program.gpa_rules)
    college_policy = text(soup(college).select_one("#textcontainer") or soup(college))
    findings: list[Discrepancy] = []
    note = next((note for note in all_notes if "used to determine the Program GPA" in note), "")
    scope = re.search(r"program:\s*all\s+(.+)$", note, re.I)
    minimum = re.search(r"program GPA of (\d\.\d+) or better", college_policy, re.I)
    if scope and minimum:
        named = course_codes(scope[1])
        phrases = re.split(r",\s*(?:and\s+)?", scope[1])
        scopes = {
            _scope(nodes, value.removesuffix(" courses"))
            for value in phrases
            if value.strip() and not course_codes(value)
        }
        if None in scopes:
            raise ValueError(f"Unable to identify all Program GPA scopes: {bulletin.url}")
        forgiveness = bool(
            re.search(
                r"Program GPA computation will include all repeated grades, "
                r"with the exception of those for which the university approved "
                r"grade forgiveness",
                college_policy,
                re.I,
            )
        )
        rules = [rule for rule in rules if rule.scope != "nodes"]
        rules.append(
            GpaRule(
                label="Program GPA",
                minimum=float(minimum[1]),
                scope="nodes",
                node_ids=tuple(sorted(value for value in scopes if value is not None)),
                extra_courses=named,
                apply_forgiveness=forgiveness,
            )
        )
        if any("elective" in value.casefold() for value in phrases):
            supplementary = map_evidence.source if map_evidence else college.source()
            findings.append(
                discrepancy(
                    program,
                    "rule",
                    "program-gpa-free-electives",
                    'The bulletin says "Computer Science Elective" in the Program GPA scope. '
                    "The advising source identifies major elective slots. GPA and minor sharing "
                    "currently use the published major elective or concentration block. "
                    "Application to courses used only as free electives remains open.",
                    bulletin.source(),
                    supplementary,
                )
            )
    repeat = _repeat(college, departments)
    added = _append_sources(program, college, *(departments if repeat else ()))
    unique_sharing = {(rule.a.node_id, rule.b.component): rule for rule in sharing}
    return Program.model_validate(
        {
            **program.model_dump(),
            "gpa_rules": tuple(rules),
            "sharing": tuple(unique_sharing.values()),
            "repeat_rules": (*program.repeat_rules, *((repeat,) if repeat else ())),
            "sources": (*program.sources, *(response.source() for response in added)),
        }
    ), tuple(findings)


def policy_sources(
    program_url: str,
    index: BulletinIndex,
    fetcher: Fetcher,
) -> tuple[Response, tuple[Response, ...]]:
    prefix = program_url.rstrip("/").split("/", 5)[:5]
    college_url = "/".join(prefix) + "/"
    college = fetcher.fetch(college_url)
    dept_urls = tuple(
        url
        for url in index.pages
        if url.startswith(college_url)
        and url[len(college_url) :].count("/") == 1
        and page_id(url) not in {page_id(item) for item in index.programs}
    )
    return college, tuple(fetcher.fetch(url) for url in dept_urls)
