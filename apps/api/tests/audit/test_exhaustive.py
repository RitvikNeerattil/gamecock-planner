"""Compare the solver with exhaustive search on small random catalogs.

The scoring here follows docs/ARCHITECTURE.md and works from the published program only. It must
not use ``Problem``, ``Slot`` or the solver, or it would repeat their mistakes. Lecture and lab
bundles are not generated here; test_nodes.py covers them.
"""

from collections import Counter
from fractions import Fraction
from itertools import combinations, product
from math import prod

from hypothesis import HealthCheck, assume, given, settings
from hypothesis import strategies as st

from gamecock.audit.check import check
from gamecock.audit.evaluate import evaluate
from gamecock.audit.normalize import normalize
from gamecock.audit.problem import Problem
from gamecock.audit.solve import solve

from .fixtures import A, B, C, D, course, credits, named, node, program, record, setup

CODES = (A, B, C, D)
EXCLUSIVE = {"major", "carolina_core", "college", "program"}
OVERLAY_ALLOWED = {"AIU", "GHS"}
ZERO = Fraction(0)


class Entry:
    """One published node with what it inherits."""

    def __init__(self, pid, spec, parent, *, prereq=False):
        self.pid, self.spec, self.key = pid, spec, f"{pid}/{spec['id']}"
        self.type = spec["type"]
        self.group = self.type in ("any", "all")
        self.above = (*parent.above, parent.key) if parent else ()
        self.prereq = prereq
        self.component = spec.get("component") or (parent.component if parent else None)
        self.area = spec.get("core_area") or (parent.area if parent else None)
        self.minimum = spec.get("min_grade") or (parent.minimum if parent else None)
        self.reuse = spec.get("co_satisfy", False) or bool(parent and parent.reuse)
        self.optional = spec.get("optional", False) or bool(parent and parent.optional)
        # Always required: nothing above it offers a choice.
        self.always = parent is None or (parent.always and parent.type != "any")
        self.children = []

    @property
    def degree(self):
        return not (self.prereq or self.reuse)

    @property
    def specificity(self):
        if self.type == "course":
            return 3
        f = self.spec["filter"]
        if f["courses"]:
            return 2
        return int(bool(f["outcomes"]) or any(r.get("subject") for r in f["ranges"]))


class Search:
    """Every feasible assignment, scored on every objective level except the tie-break."""

    def __init__(
        self, programs, records, courses, core, regs, attested=(), choices=(), approved=False
    ):
        # The best case: every open grade and every rule nobody can read is accepted.
        self.approved = approved
        self.programs = [p.model_dump(mode="json", exclude_none=True) for p in programs]
        self.records = {r.id: r for r in records}
        self.courses = {c.code: c for c in courses}
        self.core, self.regs = core, regs
        self.attested = set(attested)
        self.entries = {}
        for p in self.programs:
            for root in p["requirements"]:
                self.walk(p["id"], root, None)
            if "prerequisites" in p:
                self.walk(p["id"], p["prerequisites"], None, prereq=True)
        # Two attempts at one course. Only one of them earns credit.
        by_code = {}
        for r in records:
            by_code.setdefault(r.code, []).append(r.id)
        self.repeats = [ids for ids in by_code.values() if len(ids) > 1]
        self.first = "major" if any(p["kind"] == "major" for p in self.programs) else "minor"
        self.leaves = [e for e in self.entries.values() if "filter" in e.spec or e.type == "course"]
        self.choices = {
            k
            for choice in choices
            for k in (choice, *self.entries[choice].above)
            if self.entries[k].above and self.entries[self.entries[k].above[-1]].type == "any"
        }

    def walk(self, pid, spec, parent, *, prereq=False):
        e = Entry(pid, spec, parent, prereq=prereq)
        self.entries[e.key] = e
        for child in spec.get("children", ()):
            e.children.append(self.walk(pid, child, e, prereq=prereq))
        return e

    def selects(self, leaf, r):
        s = leaf.spec
        if leaf.type == "course":
            return s["course"] == r.code
        f = s["filter"]
        subject, number = r.code.split()
        return r.code not in f["exclude_courses"] and (
            r.code in f["courses"]
            or bool(self.outcomes(r) & set(f["outcomes"]))
            or any(
                x.get("subject", subject) == subject and int(number) >= x["min_number"]
                for x in f["ranges"]
            )
        )

    def grade_ok(self, leaf, r):
        """None for a pass that does not say whether it reaches a C."""
        if r.status == "in_progress" or leaf.minimum is None:
            return True
        return {"A": True, "TA": True, "D": False, "S": self.approved or None}[r.grade]

    def accepts(self, leaf, r):
        return self.selects(leaf, r) and self.grade_ok(leaf, r) is True

    def undecidable(self, e):
        if e.type == "manual":
            return not self.approved
        if e.type == "attest":
            return e.key not in self.attested
        if e.group:
            required = [c for c in e.children if not c.spec.get("optional")]
            need = e.spec["n"] if e.type == "any" else len(required)
            return sum(not self.undecidable(c) for c in required) < need
        rows = [r for r in self.records.values() if self.selects(e, r)]
        good = [r for r in rows if self.grade_ok(e, r)]
        if not any(self.grade_ok(e, r) is None for r in rows):
            return False
        if e.type == "credits":
            return self.hours({r.id for r in good}) < Fraction(e.spec["required_hours"])
        return len(good) < e.spec.get("n", 1)

    def outcomes(self, r):
        return {c.outcome for c in self.courses[r.code].core}

    @staticmethod
    def areas(leaf):
        printed = leaf.spec.get("filter", {}).get("outcomes")
        return printed or ([leaf.area] if leaf.area else [])

    def overlay(self, r, a, b):
        pairs = {(c.outcome, o) for c in self.courses[r.code].core for o in c.overlay_with}
        return any(
            x != y and {x, y} & OVERLAY_ALLOWED and {(x, y), (y, x)} & pairs
            for x in self.areas(a)
            for y in self.areas(b)
        )

    def together(self, r, a, b):
        if a.pid != b.pid or a.reuse or b.reuse:
            return True
        if a.prereq or b.prereq:
            return not (a.prereq and b.prereq)
        parts = {a.component, b.component}
        if parts == {"carolina_core"}:
            return self.overlay(r, a, b)
        return not (len(parts) == 1 or "elective" in parts or parts <= EXCLUSIVE)

    def uses(self, r):
        fits = [leaf for leaf in self.leaves if self.accepts(leaf, r)]
        for n in range(len(fits) + 1):
            for chosen in combinations(fits, n):
                if all(self.together(r, a, b) for a, b in combinations(chosen, 2)):
                    yield frozenset(leaf.key for leaf in chosen)

    def activations(self):
        """Every allowed way to pick alternatives, as the set of nodes in use."""
        options = []
        for e in self.entries.values():
            if e.type != "any":
                continue
            children = [c for c in e.children if not c.spec.get("optional")]
            picks = [
                pick
                for pick in combinations(children, e.spec["n"])
                if self.choices.intersection(c.key for c in e.children) <= {c.key for c in pick}
            ]
            doubts = [
                sum(self.undecidable(c) for c in pick if c.key not in self.choices)
                for pick in picks
            ]
            dropped = [
                {c.key for c in e.children} - {c.key for c in pick}
                for pick, n in zip(picks, doubts, strict=True)
                if n == min(doubts)
            ]
            options.append(dropped)
        found = set()
        for picks in product(*options):
            off = set().union(*picks)
            found.add(
                frozenset(k for k, e in self.entries.items() if not off.intersection((*e.above, k)))
            )
        return found

    def hours(self, ids):
        return sum((Fraction(self.records[i].hours) for i in ids), ZERO)

    def demand(self, e):
        s = e.spec
        if e.type == "credits":
            return Fraction(s["required_hours"])
        if "hours" in s:
            return Fraction(s["hours"]["min"])
        if e.type == "course":
            return Fraction(self.courses[s["course"]].hours.min)
        if e.type == "count":
            return Fraction(3 * s["n"])
        parts = sorted(
            self.demand(c)
            for c in e.children
            if c.type != "manual" and not c.spec.get("optional") and not c.reuse
        )
        return sum(parts[: s["n"]] if e.type == "any" else parts, ZERO)

    def published(self, group, active):
        """A group's hours. An accepted rule inside it may hide some, so nothing is known."""
        hidden = self.approved and any(
            group.key in self.entries[k].above
            and self.entries[k].type == "manual"
            and not (self.entries[k].optional or self.entries[k].reuse)
            for k in active
        )
        return 0 if hidden else group.spec["hours"]["min"]

    def finished(self, active, chosen):
        """Whether nothing is left to take in any program."""
        score = self.score(active, chosen)
        if score is None or any(score[1:5]):
            return False
        for k in active:
            e = self.entries[k]
            if e.type == "attest" and not e.optional and k not in self.attested:
                return False
        return True

    def score(self, active, chosen):
        """None when infeasible. ``chosen`` maps a record to the leaves it fills."""
        ids = {leaf.key: set() for leaf in self.leaves}
        for rid, keys in chosen.items():
            for k in keys:
                ids[k].add(rid)
        if any(ids[k] and k not in active for k in ids):
            return None
        if any(sum(bool(chosen[i]) for i in pair) > 1 for pair in self.repeats):
            return None
        filled = work = major_work = short = away_short = pending = specific = 0
        fallbacks = sum(self.entries[k].spec["fallback"] for k in active)
        for p in self.programs:
            before = work
            everything = [e for e in self.entries.values() if e.pid == p["id"]]
            own = [leaf for leaf in self.leaves if leaf.pid == p["id"]]
            total = Fraction(p["total_hours"]["min"])
            left = {}
            free = {}
            for leaf in own:
                s, got = leaf.spec, ids[leaf.key]
                if leaf.type == "credits":
                    need = Fraction(s["required_hours"])
                    if s.get("fill_to_total"):
                        others = set().union(
                            *(ids[x.key] for x in own if x is not leaf and not x.prereq), set()
                        )
                        need = max(need, total - self.hours(others))
                        for a in () if leaf.reuse else leaf.above:
                            if "hours" in self.entries[a].spec:
                                near = [x for x in own if a in x.above and x is not leaf]
                                inside = set().union(*(ids[x.key] for x in near if not x.reuse))
                                minimum = self.published(self.entries[a], active)
                                need = max(need, minimum - self.hours(inside))
                    if any(self.hours(got) - self.hours({i}) >= need for i in got):
                        return None
                    rest = max(ZERO, need - self.hours(got))
                else:
                    limit = s.get("n", 1)
                    if len(got) > limit:
                        return None
                    if part := s.get("applied_in"):
                        there = [x for x in own if x is not leaf and x.degree]
                        there = [ids[x.key] for x in there if x.component == part]
                        if not got <= set().union(*there):
                            return None
                    rest = self.demand(leaf) / limit * (limit - len(got))
                    if (
                        leaf.type == "course"
                        and leaf.always
                        and not leaf.optional
                        and p["kind"] == self.first
                    ):
                        filled += len(got)
                if leaf.key in active and not leaf.optional:
                    if s.get("fill_to_total"):
                        free[leaf.key] = rest
                    else:
                        left[leaf.key] = rest
                if not leaf.optional:
                    waiting = sum(self.records[i].status == "in_progress" for i in got)
                    pending += waiting * (2 if leaf.specificity else 1)
                    specific += leaf.specificity * len(got)

            # A group's own published hours, innermost group first.
            for e in sorted(everything, key=lambda e: -len(e.above)):
                if not e.group or "hours" not in e.spec or e.optional or e.reuse:
                    continue
                if e.key not in active:
                    continue
                inside = {x.key for x in everything if e.key in x.above and not x.reuse}
                got = set().union(*(ids[k] for k in inside & ids.keys()), set())
                rest = sum((v for k, v in (left | free).items() if k in inside), ZERO)
                left[e.key] = max(ZERO, self.published(e, active) - self.hours(got) - rest)
            work += sum(left.values(), ZERO)
            short += sum(free.values(), ZERO)

            def scope(component, everything=everything, left=left):
                keys = [x.key for x in everything if x.degree and x.component == component]
                used = set().union(*(ids[k] for k in keys if k in ids), set())
                return used, sum((left.get(k, ZERO) for k in keys), ZERO)

            uses = Counter(
                i
                for x in own
                if x.component == "carolina_core" and not x.prereq
                for i in ids[x.key]
            )
            if uses and (
                max(uses.values()) > 2
                or sum(n == 2 for n in uses.values()) > self.core["max_overlays"]
            ):
                return None
            if any(x.degree and x.component == "carolina_core" for x in everything):
                used, rest = scope("carolina_core")
                work += max(ZERO, self.core["minimum_hours"] - self.hours(used) - rest)
            share = Fraction(self.regs[f"{p['kind']}_residency_share"])
            if share and any(x.degree and x.component == p["kind"] for x in everything):
                used, rest = scope(p["kind"])
                need = sum(
                    self.demand(e)
                    for e in everything
                    if not e.above and e.degree and e.component == p["kind"] and not e.optional
                )
                if p["kind"] == "minor":
                    need = max(need, total)
                usc = self.hours({i for i in used if self.records[i].origin == "usc"})
                away = self.hours(used) - usc
                goal = max(share * need, share / (1 - share) * away)
                work += max(ZERO, goal - usc - rest)
            if p["kind"] == "major":
                major_work += work - before
            for rule in p["sharing"]:
                mine = {i for x in self.leaves if self.scoped(p, rule["a"], x) for i in ids[x.key]}
                theirs = {
                    i for x in self.leaves if self.scoped(p, rule["b"], x) for i in ids[x.key]
                }
                if len(mine & theirs) > rule["max_courses"]:
                    return None
            applied = set().union(*(ids[x.key] for x in own if not x.prereq), set())
            short += max(ZERO, total - self.hours(applied))
            if p["kind"] == "major":
                usc = self.hours({i for i in applied if self.records[i].origin == "usc"})
                minimum = self.regs["residency"][0]["minimum_hours"]
                away_short += max(ZERO, Fraction(minimum) - usc, total / 4 - usc)
        return (
            filled,
            -work,
            -major_work,
            -short,
            -away_short,
            -fallbacks,
            -pending,
            specific,
        )

    @staticmethod
    def scoped(p, ref, leaf):
        same = leaf.pid == p["id"]
        return (
            leaf.degree
            and leaf.component == ref["component"]
            and (ref["where"] == "anywhere" or same == (ref["where"] == "this"))
        )

    def size(self):
        return len(self.activations()) * prod(
            len(list(self.uses(r))) for r in self.records.values()
        )

    def layouts(self):
        options = [list(self.uses(r)) for r in self.records.values()]
        for active in self.activations():
            for picks in product(*options):
                yield active, dict(zip(self.records, picks, strict=True))

    def best(self):
        return max(score for x in self.layouts() if (score := self.score(*x)) is not None)

    def can_finish(self):
        return any(self.finished(*x) for x in self.layouts())


@st.composite
def leaf(draw, key, outcomes=False):
    kind = draw(st.sampled_from(["course", "course", "credits", "count"]))
    grade = draw(st.sampled_from([{}, {}, {}, {"min_grade": "C"}]))
    if kind == "course":
        return named(key, draw(st.sampled_from(CODES)), **grade)
    if outcomes and draw(st.booleans()):
        selector = {"outcomes": [draw(st.sampled_from(["AIU", "SCI"]))]}
    elif draw(st.integers(0, 3)) == 0:
        selector = {"ranges": [{"subject": "DEMO", "min_number": draw(st.integers(201, 203))}]}
    else:
        selector = {"courses": draw(st.lists(st.sampled_from(CODES), min_size=1, unique=True))}
    if "courses" not in selector and draw(st.booleans()):
        selector["exclude_courses"] = [draw(st.sampled_from(CODES))]
    if kind == "credits":
        return credits(key, draw(st.sampled_from([1, 3, 4, 6])), selector, **grade)
    part = draw(st.sampled_from([None, None, None, "major", "carolina_core"]))
    grade |= {"applied_in": part} if part else {}
    return node(key, "count", n=draw(st.integers(1, 2)), filter=selector, **grade)


def published_hours(draw):
    if draw(st.integers(0, 2)):
        return {}
    n = draw(st.sampled_from([3, 4, 6, 7]))
    return {"hours": {"min": n, "max": n + draw(st.integers(0, 2))}}


@st.composite
def branch(draw, key, deep=True):
    kind = draw(st.sampled_from(["leaf", "leaf", "leaf", "group", "manual", "attest"]))
    if kind == "manual":
        return node(key, "manual", reason="Approval")
    if kind == "attest":
        return node(key, "attest", prompt="Placed out?")
    if kind == "group" and deep:
        children = [draw(branch(f"{key}-{i}", deep=False)) for i in range(2)]
        required = sum(not c.get("optional") for c in children)
        extra = published_hours(draw)
        if required and draw(st.booleans()):
            return node(key, "any", n=1, children=children, **extra)
        return node(key, "all", children=children, **extra)
    return draw(leaf(key)) | {
        "fallback": draw(st.sampled_from([False, False, True])),
        "optional": draw(st.sampled_from([False, False, False, True])),
    }


@st.composite
def root(draw, key):
    component = draw(st.sampled_from(["major", "major", "college", "carolina_core", "elective"]))
    if component != "carolina_core" and draw(st.integers(0, 2)) == 0:
        children = [draw(branch(f"{key}-{i}")) for i in range(draw(st.integers(2, 3)))]
        choices = sum(not c.get("optional") for c in children)
        extra = {"component": component} | published_hours(draw)
        if draw(st.booleans()):
            return node(key, "all", children=children, **extra)
        if choices:
            n = draw(st.integers(1, min(2, choices)))
            return node(key, "any", n=n, children=children, **extra)
    flags = draw(st.sampled_from([{}, {}, {}, {"optional": True}, {"co_satisfy": True}]))
    if component == "carolina_core" and draw(st.booleans()):
        flags = flags | {"core_area": draw(st.sampled_from(["AIU", "SCI"]))}
    return draw(leaf(key, component == "carolina_core")) | {"component": component} | flags


def nodes(spec):
    yield spec
    for child in spec.get("children", ()):
        yield from nodes(child)


@st.composite
def catalogs(draw):
    courses = []
    for code in CODES:
        core = draw(
            st.sampled_from(
                [
                    [],
                    [("AIU", [])],
                    [("SCI", [])],
                    [("AIU", ["SCI"]), ("SCI", [])],
                ]
            )
        )
        courses.append(
            course(
                code,
                draw(st.sampled_from([1, 3, 3, 4])),
                core=[dict(outcome=o, effective_from="Fall 2020", overlay_with=w) for o, w in core],
            )
        )
    records = [
        # Transfer credit may be worth fewer or more hours than the course here.
        record(
            c.code,
            credits=draw(st.sampled_from([c.hours.min, c.hours.min, 3])),
            **draw(
                st.sampled_from(
                    [
                        {},
                        {},
                        {"grade": "D"},
                        {"grade": "S"},
                        {"origin": "transfer", "grade": "TA"},
                        {"status": "in_progress", "grade": None},
                    ]
                )
            ),
        )
        for c in courses
        if draw(st.integers(0, 4))
    ]
    if records and draw(st.integers(0, 3)) == 0:
        old = draw(st.sampled_from(records))
        if old.status == "completed":
            again = {"origin": draw(st.sampled_from(["usc", "transfer"])), "grade": None}
            hours = draw(st.sampled_from([old.hours, 3]))
            records.append(record(old.code, "again", credits=hours, status="in_progress", **again))
    roots = [draw(root(f"r{i}")) for i in range(draw(st.integers(1, 3)))]
    if draw(st.booleans()):
        fill = credits("fill", draw(st.sampled_from([0, 0, 3])), fill_to_total=True)
        roots.append(fill | {"component": "elective"})
        if draw(st.integers(0, 2)) == 0:
            # Free electives inside a block with its own published hours, as in real programs.
            wrapped = node("wrap", "all", children=roots[-2:], component="program")
            roots[-2:] = [wrapped | published_hours(draw)]
    before = {"prerequisites": draw(leaf("before"))} if draw(st.integers(0, 4)) == 0 else {}
    programs = [program(*roots, total=draw(st.sampled_from([3, 6, 9, 14])), **before)]
    second = draw(st.sampled_from([None, None, None, "minor", "minor", "major"]))
    if second:
        rule = dict(
            a={"component": second},
            b={"component": "major", "where": "others"},
            max_courses=draw(st.integers(0, 1)),
            note="Limit",
            source_id="pub",
        )
        extra = [draw(leaf(f"m{i}")) for i in range(draw(st.integers(1, 2)))]
        programs.append(program(*extra, pid="second", kind=second, sharing=[rule]))
    core = {"minimum_hours": draw(st.sampled_from([0, 6])), "max_overlays": draw(st.integers(0, 1))}
    regs = {
        "residency": [
            dict(total_hours={"min": 0, "max": 200}, minimum_hours=draw(st.sampled_from([0, 0, 3])))
        ],
        "major_residency_share": draw(st.sampled_from([0, 0.5, 0.75])),
        "minor_residency_share": draw(st.sampled_from([0, 0.5])),
    }
    every = [n for r in roots for n in nodes(r)]
    attested = [f"main/{n['id']}" for n in every if n["type"] == "attest" and draw(st.booleans())]
    options = [
        f"main/{c['id']}"
        for n in every
        if n["type"] == "any"
        for c in n["children"]
        if not c.get("optional")
    ]
    choices = [draw(st.sampled_from(options))] if options and draw(st.integers(0, 3)) == 0 else []
    return programs, records, courses, core, regs, attested, choices


@settings(
    max_examples=200, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck)
)
@given(catalogs())
def test_solver_matches_exhaustive_search(case):
    programs, records, courses, core, regs, attested, choices = case
    search = Search(programs, records, courses, core, regs, attested, choices)
    assume(search.size() <= 20_000)
    picked = {"attested": attested, "choices": choices}
    problem = Problem(normalize(*setup(programs, records, courses, core=core, regs=regs, **picked)))
    solution = solve(problem)
    result = evaluate(problem, solution)
    check(problem, solution, result)

    chosen = {r.id: set() for r in records}
    for k, units in solution.selected.items():
        for unit in units:
            for i in unit.ids:
                chosen[i].add(k)
    options = {r.id: set(search.uses(r)) for r in records}
    assert all(frozenset(keys) in options[i] for i, keys in chosen.items())
    assert solution.active in search.activations()
    assert search.score(solution.active, chosen) == search.best()

    # "Only an advisor decision is left" must be true, and must not be missed.
    ideal = Search(programs, records, courses, core, regs, attested, choices, approved=True)
    if ideal.size() <= 20_000:
        no_work = all(p.status not in ("partial", "not_started") for p in result.programs)
        assert no_work == ideal.can_finish()
