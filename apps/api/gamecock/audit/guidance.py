"""Student-facing gaps and examples generated from the published selectors."""

from itertools import islice

from gamecock.audit.normalize import SCALE, Ledger
from gamecock.audit.problem import Slot
from gamecock.domain.requirements import (
    AllNode,
    AnyNode,
    AttestNode,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
    SubjectRange,
)
from gamecock.domain.results import AuditStatus


def _numbers(r: SubjectRange) -> str:
    if r.max_number == 999:
        return f"{r.min_number} or higher"
    return f"{r.min_number} to {r.max_number}" if r.max_number > r.min_number else f"{r.min_number}"


def describe(f: CourseFilter) -> str:
    groups = []
    if f.courses:
        groups.append(
            " or ".join(f.courses[:4]) + (" or another listed course" if len(f.courses) > 4 else "")
        )
    if f.outcomes:
        groups.append(" or ".join(f.outcomes))
    combined = f.match == "all" and f.outcomes and f.ranges and not f.courses
    if combined and not any(r.subject for r in f.ranges):
        numbers = " or ".join(_numbers(r) for r in f.ranges)
        return f"{' or '.join(f.outcomes)} courses numbered {numbers}"
    options = [f"{r.subject or 'any course numbered'} {_numbers(r)}" for r in f.ranges]
    if options:
        groups.append(" or ".join(options))
    return (" and " if f.match == "all" else " or ").join(groups)


def gap(slot: Slot, status: AuditStatus, missing: int) -> str | None:
    n = slot.node
    if status == "complete":
        return None
    if status == "in_progress":
        return "Finish the courses in progress" + (
            f" with {slot.minimum} or higher." if slot.minimum else "."
        )
    if isinstance(n, ManualNode):
        return f"Needs advisor review. {n.reason}"
    if status == "needs_review":
        if slot.undecided:
            return (
                f"Needs advisor review. Confirm whether the grade meets the {slot.minimum} minimum."
            )
        if isinstance(n, AllNode | AnyNode):
            return "Needs advisor review. Check the requirements below."
        return "Needs advisor review. A decision on another requirement can settle this."
    if isinstance(n, AttestNode):
        return n.prompt
    if isinstance(n, AllNode):
        return "Complete the remaining requirements below."
    if isinstance(n, AnyNode):
        return f"Complete {missing} more option{'s' if missing != 1 else ''} below."
    grade = f" with {slot.minimum} or higher" if slot.minimum else ""
    ask = " Ask an advisor whether a grade you have counts here." if slot.undecided else ""
    if isinstance(n, CourseNode):
        return f"Take {n.course}{grade}.{ask}"
    if isinstance(n, CountNode):
        amount = f"{missing} more course{'s' if missing != 1 else ''}"
        if n.applied_in:
            place = n.applied_in.replace("_", " ").replace("carolina core", "Carolina Core")
            ask = f" It also has to count in the {place} part of this program.{ask}"
    else:
        amount = f"{missing / SCALE:g} more hour{'s' if missing != SCALE else ''}"
    return f"Take {amount} from {describe(n.filter)}{grade}.{ask}"


def suggestions(data: Ledger, s: Slot) -> tuple[str, ...]:
    node = s.node
    if isinstance(node, CourseNode):
        return (node.course,)
    if not isinstance(node, CreditsNode | CountNode):
        return ()
    taken = {c for u in data.singles.values() for c in u.codes}
    found = data.index.matching(node.filter, data.catalog.regulations.max_remedial_number)
    return tuple(islice((c.code for c in found if c.code not in taken), 5))
