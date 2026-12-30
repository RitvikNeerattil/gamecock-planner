"""Academic policies evaluated over attempts, including attempts without credit."""

from collections import defaultdict

from gamecock.audit.normalize import Ledger
from gamecock.audit.problem import Assignment, Problem
from gamecock.courses import term_key
from gamecock.domain.base import subject_of
from gamecock.domain.catalog import GpaRule, Program
from gamecock.domain.grades import GRADE_POINTS, counts_in_gpa, meets_minimum, normalize_grade
from gamecock.domain.requirements import CountNode, CourseNode, CreditsNode
from gamecock.domain.results import GpaResult
from gamecock.domain.student import CourseRecord


def gpa(
    problem: Problem, assignment: Assignment, pid: str, rule: GpaRule
) -> tuple[GpaResult, tuple[str, ...]]:
    """The result, and courses the published scope may cover that were left out of it.

    ``met`` is None when those courses could change the answer.
    """
    data = problem.ledger
    scoped = set(rule.extra_courses)
    roots = {f"{pid}/{k}" for k in rule.node_ids}
    leaves = []
    for k, s in problem.slots.items():
        if k in roots or roots.intersection(s.ancestors):
            leaves.append(s.node)
            # An alternative the student is not using names courses that need not count.
            if k in assignment.active:
                if isinstance(s.node, CourseNode):
                    scoped.add(s.node.course)
                if isinstance(s.node, CreditsNode | CountNode):
                    scoped.update(s.node.filter.courses)
            for unit in assignment.selected[k]:
                scoped.update(unit.codes)

    def possible(r: CourseRecord) -> bool:
        codes = data.index.aliases(r.code)
        unit = data.singles.get(r.id)
        outcomes = unit.outcomes if unit else frozenset[str]()
        return any(
            (isinstance(n, CourseNode) and n.course in codes)
            or (
                isinstance(n, CreditsNode | CountNode)
                and n.filter.matches(codes, hours=r.hours, outcomes=outcomes)
            )
            for n in leaves
        )

    left_out = set()
    points = hours = lowest = highest = 0.0
    for r in data.records.values():
        if r.status not in ("completed", "no_credit") or not counts_in_gpa(r.grade or "", r.origin):
            continue
        if r.excluded_from_gpa and (rule.scope == "institutional" or rule.apply_forgiveness):
            continue
        margin = r.hours * (GRADE_POINTS[normalize_grade(r.grade or "")] - rule.minimum)
        if rule.scope == "nodes" and not data.index.aliases(r.code).intersection(scoped):
            if possible(r):
                left_out.add(r.code)
                lowest += min(margin, 0)
                highest += max(margin, 0)
            continue
        lowest += margin
        highest += margin
        hours += r.hours
        points += r.hours * GRADE_POINTS[normalize_grade(r.grade or "")]
    met = None
    if hours and round(lowest, 9) >= 0:
        met = True
    elif hours and round(highest, 9) < 0:
        met = False
    result = GpaResult(
        label=rule.label,
        minimum=rule.minimum,
        actual=points / hours if hours else None,
        met=met,
    )
    return result, tuple(sorted(left_out))


def repeat_warnings(data: Ledger, p: Program) -> list[str]:
    warnings = []
    for rule in p.repeat_rules:
        attempts: dict[str, list[CourseRecord]] = defaultdict(list)
        for r in data.records.values():
            if (
                r.status == "withdrawn"
                or normalize_grade(r.grade or "") in ("AUD", "W")
                or r.origin != "usc"
                or not any(subject_of(c) in rule.subjects for c in data.index.aliases(r.code))
                or any(c.repeatable for c in data.index.equivalents(r.code))
            ):
                continue
            attempts[min(data.index.aliases(r.code))].append(r)
        for code, rows in attempts.items():
            rows.sort(key=lambda r: (term_key(r.term) if r.term else (9999, 0), r.id))
            if len(rows) > rule.max_attempts:
                warnings.append(
                    f"{p.title}: {code} exceeds the limit of {rule.max_attempts} attempts."
                )
            if rule.no_repeat_at_or_above and any(
                meets_minimum(r.grade or "", rule.no_repeat_at_or_above, r.origin, r.term)
                for r in rows[:-1]
            ):
                warnings.append(
                    f"{p.title}: Check permission to repeat {code} after earning "
                    f"{rule.no_repeat_at_or_above} or higher."
                )
        if (
            rule.max_repeated_courses is not None
            and sum(len(a) > 1 for a in attempts.values()) > rule.max_repeated_courses
        ):
            warnings.append(f"{p.title}: More than {rule.max_repeated_courses} courses repeated.")
    return warnings
