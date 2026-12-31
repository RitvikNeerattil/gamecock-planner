"""What a plan may contain: courses the requirements name, what those need first, and
placeholders for choices that belong to the student."""

from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field, replace
from itertools import pairwise

from gamecock.audit.normalize import (
    SCALE,
    AuditInputError,
    Ledger,
    Unit,
    bundle,
    make_unit,
    named_low,
    ticks,
)
from gamecock.audit.problem import Problem, Slot
from gamecock.courses import CourseIndex
from gamecock.domain.base import number_of
from gamecock.domain.catalog import MapItem, Season
from gamecock.domain.grades import meets_minimum
from gamecock.domain.prerequisites import (
    PrereqAll,
    PrereqAny,
    PrereqCourse,
    PrereqExpr,
    PrereqOther,
    PrereqRange,
)
from gamecock.domain.requirements import (
    AnyNode,
    AttestNode,
    CountNode,
    CourseFilter,
    CourseNode,
    CreditsNode,
    ManualNode,
    RequirementNode,
    SubjectRange,
)
from gamecock.domain.student import CourseRecord, Placement, PlanRequest
from gamecock.prereq.evaluate import evaluate
from gamecock.prereq.map_conflicts import map_conflicts

PLACEHOLDER_HOURS = 3
# A longer list is a choice for the student, so it becomes a placeholder.
SHORT_LIST = 12


class PlanInputError(AuditInputError):
    """Safe to display. Do not interpolate free text from the student."""


@dataclass(frozen=True)
class Item:
    """Something that can be put in a term. ``leaf`` is set only for a placeholder."""

    rid: str
    label: str
    hours: int
    """Degree credit. A course near its published credit cap earns less than it is long."""
    load: int
    course: str | None = None
    leaf: str | None = None
    # A finished attempt at the same course. Only one of the two earns credit.
    retakes: str | None = None
    seasons: frozenset[Season] = frozenset()
    lock: Placement | None = None


@dataclass
class Pool:
    base: Ledger
    items: dict[str, Item]
    problem: Problem
    conflicts: frozenset[str]
    substitutes: str = "none"
    """Published substitutions that no item was added for: "none", "left out" or "added"."""
    targets: dict[str, int] = field(default_factory=dict)

    @property
    def index(self) -> CourseIndex:
        return self.base.index


def least_hours(node: RequirementNode) -> int:
    """The fewest hours one choice for a slot may have."""
    if not isinstance(node, ManualNode) or not node.places or not node.hours:
        return 1
    return max(1, int(node.hours.min // node.places.n))


def _printed(rule: CourseFilter, parts: Collection[frozenset[str]]) -> bool:
    """Whether a rule means this lecture and lab together. A list prints the pairs it means as
    "BIOL 101 & 101L", so the companion in the catalog must be the same lab."""
    if not all(rule.names(codes) for codes in parts):
        return False
    names = {code for codes in parts for code in codes}.intersection(rule.courses)
    listed = [codes for codes in parts if codes & names]
    return len(listed) < len(parts) or any(f"{code}L" in names for code in names)


def assumed(
    problem: Problem,
    new: Collection[str] = (),
    *,
    building: bool = False,
    explained: Collection[str] = (),
) -> None:
    """Let a grade that cannot be decided fill its place, and credit fill a slot that a source
    counts but does not explain. The student is asked to confirm both. While a plan is
    ``building``, its ``new`` courses do not fill such a slot, because each has another reason
    to be there. Afterwards a choice in the plan keeps its place from any other course,
    and a course the student planned may fill whatever place is left. The ``explained`` ones are
    there for another course, so they fill a place only when the source hints that they fit."""
    ledger = problem.ledger
    for slot in problem.slots.values():
        slot.candidates.extend(slot.undecided)
        slot.undecided = []
        n = slot.node
        if not isinstance(n, ManualNode) or not n.places or slot.optional or slot.reuse:
            continue
        slot.places = n.places.n
        held = 0 if building else sum(key == slot.key for key in problem.reserved.values())
        # A lab by itself does not fill a place for a course of three hours.
        most = int(n.hours.max // n.places.n) if n.hours else PLACEHOLDER_HOURS
        whole = max(least_hours(n), min(PLACEHOLDER_HOURS, most)) * SCALE
        slot.assumable = max(0, slot.places - held)
        paired = n.places.filter is not None and n.places.filter.bundle_companions
        for unit in ledger.bundled if paired else ledger.singles.values():
            planned = any(i in new for i in unit.ids)
            if any(i in problem.reserved for i in unit.ids):
                fits = all(problem.reserved.get(i) == slot.key for i in unit.ids)
            else:
                records = [ledger.records[i] for i in unit.ids]
                # Without a clear hint about the slot, only the student can say what fills it.
                rule = n.places.filter if planned else n.places.assume
                likely = (
                    rule.matches(unit.codes, hours=unit.hours / SCALE, outcomes=unit.outcomes)
                    if rule
                    else planned and not any(i in explained for i in unit.ids)
                )
                if likely and rule and len(unit.ids) > 1:
                    likely = _printed(rule, [ledger.singles[i].codes for i in unit.ids])
                fits = (
                    unit.hours >= whole
                    and likely
                    and not (building and planned)
                    and ledger.fits_level(unit, n)
                    and all(
                        r.status == "in_progress"
                        or meets_minimum(r.grade or "", slot.minimum, r.origin, r.term) is not False
                        for r in records
                    )
                )
            if fits:
                slot.candidates.append(unit)


def unsettled(problem: Problem, key: str) -> list[str]:
    """Rules inside a block that only an advisor or the student can settle. While one of them is
    in use, nobody knows how many of the block's published hours it covers."""
    return [
        k
        for k, s in problem.slots.items()
        if key in s.ancestors
        and not s.optional
        and isinstance(s.node, ManualNode | AttestNode)
        and k not in problem.ledger.request.attested
    ]


def may_retake(r: CourseRecord) -> bool:
    """A retake earns no new credit, so it makes sense only after a grade below C."""
    return r.status == "completed" and meets_minimum(r.grade or "", "C", r.origin, r.term) is False


def extend(ledger: Ledger, items: Collection[Item], units: dict[str, Unit]) -> Ledger:
    records, singles = dict(ledger.records), dict(ledger.singles)
    for item in items:
        records[item.rid] = CourseRecord(
            id=item.rid,
            code=item.course or "Your choice",
            hours=item.hours / SCALE,
            status="in_progress",
        )
        singles[item.rid] = units[item.rid]
    retakes = ledger.retakes | {i.rid: i.retakes for i in items if i.retakes}
    return replace(
        ledger, records=records, singles=singles, bundled=bundle(singles), retakes=retakes
    )


def placeholder_unit(rid: str, hours: int) -> Unit:
    none = frozenset[str]()
    return Unit((rid,), frozenset({rid}), hours, none, frozenset(), none)


def may_choose(node: RequirementNode) -> bool:
    """Whether a choice still to be made can stand for this rule in a plan."""
    if isinstance(node, ManualNode):
        return node.places is not None
    return isinstance(node, CourseNode | CountNode | CreditsNode)


def is_open(slot: Slot, index: CourseIndex) -> bool:
    """True when the student has a real choice, or the catalog cannot name a course."""
    n = slot.node
    if isinstance(n, CourseNode):
        return not index.equivalents(n.course)
    if isinstance(n, ManualNode):
        return n.places is not None
    if not isinstance(n, CountNode | CreditsNode):
        return False
    # With "all", the named courses are the whole choice and the rest only narrows it.
    named = n.filter.match == "all" and n.filter.courses
    return (
        bool((n.filter.ranges or n.filter.outcomes) and not named)
        or len(n.filter.courses) > SHORT_LIST
        or not any(index.equivalents(c) for c in n.filter.courses)
    )


def _named(slot: Slot) -> tuple[str, ...]:
    n = slot.node
    if isinstance(n, CourseNode):
        return (n.course,)
    if isinstance(n, CountNode | CreditsNode) and len(n.filter.courses) <= SHORT_LIST:
        return n.filter.courses
    return ()


def _in_fallback(problem: Problem, slot: Slot) -> bool:
    return any(problem.slots[k].node.fallback for k in (*slot.ancestors, slot.key))


def _ruled_out(problem: Problem, slot: Slot) -> bool:
    """Whether the student has picked other alternatives than the one this rule belongs to."""
    path = (*slot.ancestors, slot.key)
    for above, below in pairwise(path):
        s = problem.slots[above]
        if not isinstance(s.node, AnyNode) or below in problem.choices:
            continue
        if len(problem.choices.intersection(s.children)) == s.node.n:
            return True
    return False


def offered(index: CourseIndex, code: str, map_items: Iterable[MapItem]) -> frozenset[Season]:
    names = index.aliases(code)
    published = frozenset(s for c in index.equivalents(code) for s in c.seasons)
    return published or frozenset(
        s for i in map_items if names.intersection(i.courses) for s in i.seasons
    )


def all_conflicts(base: Ledger) -> frozenset[str]:
    return frozenset(c for p in base.programs for c in map_conflicts(p, base.index))


class Builder:
    """``substitutes`` also adds courses and choices for published substitutions, which a plan
    uses only when nothing else fits."""

    def __init__(self, base: Ledger, request: PlanRequest, *, substitutes: bool = False) -> None:
        self.base = base
        self.substitutes = substitutes
        self.index = base.index
        self.request = request
        self.problem = Problem(base)
        self.records = tuple(base.records.values())
        self.map_items = [i for p in base.programs for t in p.major_map for i in t.items]
        self.conflicts = all_conflicts(base)
        self.lowest = base.catalog.regulations.max_remedial_number
        self.low = named_low(base.programs, base.index, self.lowest)
        self.items: dict[str, Item] = {}
        self.units: dict[str, Unit] = {}
        self.reserved: dict[str, str] = {}
        self.seen: dict[str, str | None] = {}
        self.fixed = {min(self.index.aliases(p.course)): p.term for p in request.locked if p.course}

    def add_course(self, code: str) -> str | None:
        """The item for a course, or None when it cannot earn credit for this student."""
        index = self.index
        names = index.aliases(code)
        key = min(names)
        if key in self.seen:
            return self.seen[key]
        self.seen[key] = None
        courses = index.equivalents(code)
        if not courses or ((number_of(code) or 0) <= self.lowest and code not in self.low):
            return None
        code = code if code in index.courses else courses[0].code
        earlier = [i for i, u in self.base.singles.items() if u.codes & names]
        hours = load = ticks(index.courses[code].hours.min)
        retakes = None
        if any(c.repeatable for c in courses):
            caps = [ticks(c.max_degree_hours) for c in courses if c.max_degree_hours is not None]
            if caps:
                used = sum(self.base.singles[i].hours for i in earlier)
                hours = min(hours, min(caps) - used)
                if hours <= 0:
                    return None
        elif earlier:
            if not all(may_retake(self.base.records[i]) for i in earlier):
                return None
            retakes = earlier[0]
        excluded = index.exclusions(code)
        if any(
            u.codes & excluded or any(names & index.exclusions(c) for c in u.codes)
            for i, u in self.base.singles.items()
            if i != retakes
        ):
            return None
        rid = f"course {code}"
        self.items[rid] = Item(
            rid, code, hours, load, course=code, retakes=retakes,
            seasons=offered(index, code, self.map_items),
        )  # fmt: skip
        # Core credit that starts later than the plan is not relied on, whatever the term.
        term = self.fixed.get(key, self.request.preferences.start_term)
        self.units[rid] = make_unit(index, rid, code, hours, term)
        self.seen[key] = rid
        return rid

    def add_placeholders(self, slot: Slot, sizes: Iterable[int]) -> None:
        for i, hours in enumerate(sizes, len(self.reserved)):
            rid = f"choice {i:03}"
            self.items[rid] = Item(rid, slot.node.label, hours, hours, leaf=slot.key)
            self.units[rid] = placeholder_unit(rid, hours)
            self.reserved[rid] = slot.key

    def _unmet_names(self, expr: PrereqExpr | None, coreq: bool) -> Iterator[str]:
        """Courses that could still satisfy a condition the student's record does not. A course
        that ends after the plan starts leaves the other ways to meet it open."""
        start = self.request.preferences.start_term
        if expr is None or (
            evaluate(expr, self.records, start, index=self.index, corequisite=coreq) != "unmet"
        ):
            return
        match expr:
            case PrereqAll(items=parts) | PrereqAny(items=parts):
                for part in parts:
                    yield from self._unmet_names(part, coreq)
            case PrereqCourse(course=code):
                yield code
            case PrereqRange(range=wanted):
                yield from self._in_range(wanted)
            case PrereqOther():
                return

    def _in_range(self, wanted: SubjectRange) -> Iterator[str]:
        """A few courses that would do. Those the student is ready for come first."""

        def order(code: str) -> tuple[bool, int, str]:
            c = self.index.courses[code]
            waits = "unmet" in (
                evaluate(c.prerequisites, self.records, index=self.index),
                evaluate(c.corequisites, self.records, index=self.index, corequisite=True),
            )
            return waits, number_of(code) or 0, code

        found = sorted(filter(wanted.matches, self.index.courses), key=order)
        added: set[str] = set()
        for code in found:
            if len(added) == SHORT_LIST:
                return
            if rid := self.add_course(code):
                added.add(rid)
                yield code

    def _elective_sizes(self, slot: Slot, node: CreditsNode) -> list[int]:
        """Enough hours to fill the degree when everything else counts only once."""
        program = next(p for p in self.base.programs if p.id == slot.program)
        others = sum(
            self.problem.slots[f"{program.id}/{root.id}"].demand
            for root in program.requirements
            if not root.optional and not root.co_satisfy
        )
        room = max(ticks(node.required_hours), ticks(program.total_hours.min) - others)
        chunk = PLACEHOLDER_HOURS * SCALE
        # Overlays and shared courses can leave more to fill than the published blocks suggest.
        return [chunk] * (room // chunk + 4) + [SCALE] * 2

    def build(self) -> Pool:
        slots = [
            s
            for s in self.problem.slots.values()
            if not s.optional and not _ruled_out(self.problem, s)
        ]
        published = [s for s in slots if _in_fallback(self.problem, s)]
        if not self.substitutes:
            slots = [s for s in slots if s not in published]
        majors = {p.id for p in self.base.programs if p.kind == "major"}
        slots.sort(key=lambda s: (s.program not in majors, s.key))
        for lock in self.request.locked:
            if lock.course and not self.add_course(lock.course):
                raise PlanInputError(
                    f"{lock.course} cannot be planned. It is not in this catalog, or it earns "
                    "no new credit. Unlock it and try again."
                )
        # An optional lab may be what a block needs to reach its published hours.
        keys = {s.key for s in slots if s.block_minimum}
        spare = [
            s
            for s in self.problem.slots.values()
            if isinstance(s.node, CourseNode) and s.node.optional and s.ancestors[-1:]
            if s.ancestors[-1] in keys
        ]
        for slot in (*slots, *spare):
            for code in _named(slot):
                self.add_course(code)
        for unit in tuple(self.base.singles.values()):
            for code in sorted(unit.companions):
                self.add_course(code)
        done: set[str] = set()
        while todo := [i for r, i in self.items.items() if r not in done and i.course]:
            for item in todo:
                done.add(item.rid)
                for c in self.index.equivalents(item.course or ""):
                    for expr, coreq in ((c.prerequisites, False), (c.corequisites, True)):
                        if not coreq and item.course in self.conflicts:
                            continue
                        for code in tuple(self._unmet_names(expr, coreq)):
                            self.add_course(code)

        for slot in slots:
            n = slot.node
            if not is_open(slot, self.index):
                continue
            if isinstance(n, CreditsNode) and n.fill_to_total:
                self.add_placeholders(slot, self._elective_sizes(slot, n))
            elif isinstance(n, CreditsNode):
                size = ticks(max(n.filter.course_hours.min, 1)) if n.filter.course_hours else (
                    PLACEHOLDER_HOURS * SCALE
                )  # fmt: skip
                self.add_placeholders(slot, [size] * -(-slot.demand // size))
            elif isinstance(n, CountNode):
                hours = n.filter.course_hours.min if n.filter.course_hours else PLACEHOLDER_HOURS
                self.add_placeholders(slot, [ticks(hours)] * n.n)
            elif isinstance(n, ManualNode) and n.places:
                whole, over = divmod(slot.demand // SCALE, n.places.n)
                sizes = [whole + (i < over) for i in range(n.places.n)]
                self.add_placeholders(slot, [size * SCALE or SCALE for size in sizes])
            else:
                self.add_placeholders(slot, [slot.demand])
        self._lock()

        problem = Problem(extend(self.base, self.items.values(), self.units), self.reserved)
        assumed(problem, self.items, building=True)
        substitutes = "none" if not published else "added" if self.substitutes else "left out"
        pool = Pool(self.base, self.items, problem, self.conflicts, substitutes)
        _aim(pool)
        return pool

    def _lock(self) -> None:
        for lock in self.request.locked:
            if lock.course:
                rid = self.seen[min(self.index.aliases(lock.course))]
                item = self.items[rid or ""]
                if item.lock:
                    raise PlanInputError(f"{lock.course} is locked in more than one term.")
            else:
                slot = self.problem.slots.get(lock.requirement or "")
                if slot is None or not may_choose(slot.node):
                    raise PlanInputError("A locked choice does not belong to these programs.")
                if isinstance(slot.node, CourseNode) and not is_open(slot, self.index):
                    raise PlanInputError(
                        f"{slot.node.course} is a required course, not a choice. Lock the course."
                    )
                hours = ticks(lock.hours) if lock.hours is not None else PLACEHOLDER_HOURS * SCALE
                if hours < least_hours(slot.node) * SCALE:
                    raise PlanInputError(
                        f"A locked choice for {slot.node.label} needs at least "
                        f"{least_hours(slot.node)} hours."
                    )

                def free(hours: int = hours, key: str = slot.key) -> Item | None:
                    return next(
                        (
                            i
                            for i in self.items.values()
                            if i.leaf == key and i.hours == hours and not i.lock
                        ),
                        None,
                    )

                found = free()
                if found is None:
                    self.add_placeholders(slot, [hours])
                    found = free()
                assert found is not None  # noqa: S101 - just added
                item = found
            self.items[item.rid] = replace(item, lock=lock)


def _aim(pool: Pool) -> None:
    """The map term each item belongs to, counted from the first map term with work left."""
    left = {r: i for r, i in pool.items.items()}
    credited = frozenset(c for u in pool.base.singles.values() for c in u.codes)
    found: dict[str, int] = {}
    slots = pool.problem.slots
    for p in pool.base.programs:
        for t in p.major_map:
            for entry in t.items:
                names = frozenset(a for c in entry.courses for a in pool.index.aliases(c))
                if names & credited:
                    continue
                for rid, item in left.items():
                    if rid in found:
                        continue
                    if item.course:
                        hit = item.course in names
                    else:
                        slot = slots[item.leaf or ""]
                        hit = (
                            not names
                            and slot.program == p.id
                            and item.hours == ticks(entry.hours.min)
                            and _describes(entry, slot)
                        )
                    if hit:
                        found[rid] = t.index
                        if not names:
                            break
    # A map may print a lecture and its lab as one course. Then the lab goes with the lecture.
    placed = {left[rid].course: k for rid, k in found.items()}
    for rid, item in left.items():
        course = pool.index.courses.get(item.course or "")
        if rid not in found and course and course.companion in placed:
            found[rid] = placed[course.companion]
    if found:
        first = min(found.values())
        pool.targets = {rid: k - first for rid, k in found.items()}


def _describes(entry: MapItem, slot: Slot) -> bool:
    n = slot.node
    if isinstance(n, ManualNode):
        # "Cognate Course (4 courses)" stands for four entries of the map.
        return entry.label.startswith(n.label.partition(" (")[0])
    if not isinstance(n, CountNode | CreditsNode):
        return False
    if entry.outcome:
        return entry.outcome in n.filter.outcomes
    subjects = {r.subject for r in n.filter.ranges if r.subject}
    if subjects:
        return any(s in entry.label for s in subjects)
    # "Elective" alone means free electives, not "CSCE Major Elective".
    return bool(n.filter.ranges) and slot.component == "elective" and entry.label == "Elective"
