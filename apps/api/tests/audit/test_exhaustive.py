"""Compare the solver with exhaustive search on small random catalogs.

The scoring here follows docs/ARCHITECTURE.md and works from the published program only. It must
not use ``Problem``, ``Slot`` or the solver, or it would repeat their mistakes.
"""

from collections import Counter
from fractions import Fraction
from itertools import combinations, product

from hypothesis import HealthCheck, given, settings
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


class Leaf:
    def __init__(self, pid, spec, component, path):
        self.pid, self.spec, self.component, self.path = pid, spec, component, path
        self.key = f"{pid}/{spec['id']}"
        self.reuse = spec.get("co_satisfy", False)
        self.optional = spec.get("optional", False)


class Search:
    """Every feasible assignment, scored on the first seven objective levels."""

    def __init__(self, programs, records, courses, core, regs):
        self.programs = [p.model_dump(mode="json", exclude_none=True) for p in programs]
        self.records = {r.id: r for r in records}
        self.courses = {c.code: c for c in courses}
        self.core, self.regs = core, regs
        self.leaves = []
        self.groups = []
        for p in self.programs:
            for root in p["requirements"]:
                self.walk(p["id"], root, root["component"], ())
        self.by_key = {leaf.key: leaf for leaf in self.leaves}

    def walk(self, pid, spec, component, path):
        if spec["type"] in ("any", "all"):
            if spec["type"] == "any":
                self.groups.append((f"{pid}/{spec['id']}", spec))
            for child in spec["children"]:
                self.walk(pid, child, component, (*path, f"{pid}/{child['id']}"))
        else:
            self.leaves.append(Leaf(pid, spec, component, path))

    def accepts(self, leaf, r):
        s = leaf.spec
        if s["type"] == "course":
            return s["course"] == r.code
        if s["type"] == "manual":
            return False
        f = s["filter"]
        return r.code in f["courses"] or bool(self.outcomes(r) & set(f["outcomes"]))

    def outcomes(self, r):
        return {c.outcome for c in self.courses[r.code].core}

    def overlay(self, r, a, b):
        if "course" in (a.spec["type"], b.spec["type"]):
            return False
        pairs = {(c.outcome, o) for c in self.courses[r.code].core for o in c.overlay_with}
        return any(
            x != y and {x, y} & OVERLAY_ALLOWED and {(x, y), (y, x)} & pairs
            for x in a.spec["filter"]["outcomes"]
            for y in b.spec["filter"]["outcomes"]
        )

    def together(self, r, a, b):
        if a.pid != b.pid or a.reuse or b.reuse:
            return True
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
        options = []
        for key, spec in self.groups:
            pid = key.split("/")[0]
            children = [c for c in spec["children"] if not c.get("optional")]
            picks = list(combinations(children, spec["n"]))
            fewest = min(sum(c["type"] == "manual" for c in pick) for pick in picks)
            options.append(
                [
                    (key, {f"{pid}/{c['id']}" for c in pick}, sum(c["fallback"] for c in pick))
                    for pick in picks
                    if sum(c["type"] == "manual" for c in pick) == fewest
                ]
            )
        for picks in product(*options):
            on = set().union(*(p[1] for p in picks)) if picks else set()
            children = {
                f"{key.split('/')[0]}/{c['id']}"
                for key, spec in self.groups
                for c in spec["children"]
            }
            off = children - on
            active = {leaf.key for leaf in self.leaves if not off.intersection(leaf.path)}
            yield active, sum(p[2] for p in picks)

    def hours(self, ids):
        return sum((Fraction(self.records[i].hours) for i in ids), Fraction(0))

    def demand(self, pid, spec):
        kind = spec["type"]
        if kind == "course":
            return Fraction(self.courses[spec["course"]].hours.min)
        if kind == "count":
            return Fraction(3 * spec["n"])
        if kind == "credits":
            return Fraction(spec["required_hours"])
        parts = sorted(
            self.demand(pid, c)
            for c in spec["children"]
            if c["type"] != "manual" and not c.get("optional")
        )
        return sum(parts[: spec["n"]] if kind == "any" else parts, Fraction(0))

    def score(self, active, fallbacks, chosen):
        """None when infeasible. ``chosen`` maps a record to the leaves it fills."""
        ids = {leaf.key: set() for leaf in self.leaves}
        for rid, keys in chosen.items():
            for k in keys:
                ids[k].add(rid)
        if any(ids[k] and k not in active for k in ids):
            return None
        filled = work = major_work = short = pending = specific = 0
        for p in self.programs:
            before = work
            own = [leaf for leaf in self.leaves if leaf.pid == p["id"]]
            total = Fraction(p["total_hours"]["min"])
            left = {}
            for leaf in own:
                s, got = leaf.spec, ids[leaf.key]
                left[leaf.key] = Fraction(0)
                if s["type"] == "manual":
                    continue
                if s["type"] == "credits":
                    need = Fraction(s["required_hours"])
                    if s.get("fill_to_total"):
                        others = set().union(*(ids[x.key] for x in own if x is not leaf), set())
                        need = max(need, total - self.hours(others))
                    if any(self.hours(got) - self.hours({i}) >= need for i in got):
                        return None
                    rest = max(Fraction(0), need - self.hours(got))
                    if s.get("fill_to_total"):
                        rest = Fraction(0)
                else:
                    limit = s.get("n", 1)
                    if len(got) > limit:
                        return None
                    rest = self.demand(p["id"], s) / limit * (limit - len(got))
                    if s["type"] == "course" and not leaf.path and not leaf.optional:
                        filled += len(got)
                if leaf.key in active and not leaf.optional:
                    left[leaf.key] = rest
                    work += rest
                if not leaf.optional:
                    pending += sum(self.records[i].status == "in_progress" for i in got)
                    if s["type"] == "course":
                        specific += 3 * len(got)
                    else:
                        specific += len(got) * (2 if s["filter"]["courses"] else 1)
            degree = [leaf for leaf in own if not leaf.reuse]

            def scope(component, degree=degree, left=left):
                keys = [x.key for x in degree if x.component == component]
                used = set().union(*(ids[k] for k in keys), set())
                return used, sum((left[k] for k in keys), Fraction(0))

            uses = Counter(i for x in degree if x.component == "carolina_core" for i in ids[x.key])
            if uses and (
                max(uses.values()) > 2
                or sum(n == 2 for n in uses.values()) > self.core["max_overlays"]
            ):
                return None
            if any(x.component == "carolina_core" for x in degree):
                used, rest = scope("carolina_core")
                work += max(Fraction(0), self.core["minimum_hours"] - self.hours(used) - rest)
            share = Fraction(self.regs[f"{p['kind']}_residency_share"])
            if share and any(x.component == p["kind"] for x in degree):
                used, rest = scope(p["kind"])
                need = sum(
                    self.demand(p["id"], r)
                    for r in p["requirements"]
                    if r["component"] == p["kind"]
                    and not r.get("co_satisfy")
                    and not r.get("optional")
                )
                if p["kind"] == "minor":
                    need = max(need, total)
                usc = self.hours({i for i in used if self.records[i].origin == "usc"})
                away = self.hours(used) - usc
                goal = max(share * need, share / (1 - share) * away)
                work += max(Fraction(0), goal - usc - rest)
            if p["kind"] == "major":
                major_work += work - before
            for rule in p["sharing"]:
                mine = {i for x in self.leaves if self.scoped(p, rule["a"], x) for i in ids[x.key]}
                theirs = {
                    i for x in self.leaves if self.scoped(p, rule["b"], x) for i in ids[x.key]
                }
                if len(mine & theirs) > rule["max_courses"]:
                    return None
            applied = set().union(*(ids[x.key] for x in own), set())
            short += max(Fraction(0), total - self.hours(applied))
            if p["kind"] == "major":
                usc = self.hours({i for i in applied if self.records[i].origin == "usc"})
                minimum = self.regs["residency"][0]["minimum_hours"]
                short += max(Fraction(0), Fraction(minimum) - usc)
        return filled, -work, -major_work, -short, -fallbacks, -pending, specific

    @staticmethod
    def scoped(p, ref, leaf):
        same = leaf.pid == p["id"]
        return (
            not leaf.reuse
            and leaf.component == ref["component"]
            and (ref["where"] == "anywhere" or same == (ref["where"] == "this"))
        )

    def best(self):
        options = [list(self.uses(r)) for r in self.records.values()]
        return max(
            score
            for active, fallbacks in self.activations()
            for picks in product(*options)
            if (score := self.score(active, fallbacks, dict(zip(self.records, picks, strict=True))))
            is not None
        )


@st.composite
def leaf(draw, key, outcomes=False):
    kind = draw(st.sampled_from(["course", "course", "credits", "count"]))
    if kind == "course":
        return named(key, draw(st.sampled_from(CODES)))
    if outcomes and draw(st.booleans()):
        selector = {"outcomes": [draw(st.sampled_from(["AIU", "SCI"]))]}
    else:
        selector = {"courses": draw(st.lists(st.sampled_from(CODES), min_size=1, unique=True))}
    if kind == "credits":
        return credits(key, draw(st.sampled_from([1, 3, 4, 6])), selector)
    return node(key, "count", n=draw(st.integers(1, 2)), filter=selector)


@st.composite
def branch(draw, key):
    kind = draw(st.sampled_from(["leaf", "leaf", "all", "manual"]))
    if kind == "manual":
        return node(key, "manual", reason="Approval")
    if kind == "all":
        return node(key, "all", children=[draw(leaf(f"{key}-{i}")) for i in range(2)])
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
        if choices:
            n = draw(st.integers(1, min(2, choices)))
            return node(key, "any", n=n, children=children, component=component)
    flags = draw(st.sampled_from([{}, {}, {}, {"optional": True}, {"co_satisfy": True}]))
    return draw(leaf(key, component == "carolina_core")) | {"component": component} | flags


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
        record(
            c.code,
            credits=c.hours.min,
            **draw(
                st.sampled_from(
                    [
                        {},
                        {},
                        {"origin": "transfer", "grade": "TA"},
                        {"status": "in_progress", "grade": None},
                    ]
                )
            ),
        )
        for c in courses
        if draw(st.integers(0, 4))
    ]
    roots = [draw(root(f"r{i}")) for i in range(draw(st.integers(1, 3)))]
    if draw(st.booleans()):
        fill = credits("fill", 0, {"courses": list(CODES)}, fill_to_total=True)
        roots.append(fill | {"component": "elective"})
    programs = [program(*roots, total=draw(st.sampled_from([3, 6, 9])))]
    if draw(st.integers(0, 2)) == 0:
        rule = dict(
            a={"component": "minor"},
            b={"component": "major", "where": "others"},
            max_courses=draw(st.integers(0, 1)),
            note="Limit",
            source_id="pub",
        )
        minor = [draw(leaf(f"m{i}")) for i in range(draw(st.integers(1, 2)))]
        programs.append(program(*minor, pid="minor", kind="minor", sharing=[rule]))
    core = {"minimum_hours": draw(st.sampled_from([0, 6])), "max_overlays": draw(st.integers(0, 1))}
    regs = {
        "residency": [
            dict(total_hours={"min": 0, "max": 200}, minimum_hours=draw(st.sampled_from([0, 0, 3])))
        ],
        "major_residency_share": draw(st.sampled_from([0, 0.5, 0.75])),
        "minor_residency_share": draw(st.sampled_from([0, 0.5])),
    }
    return programs, records, courses, core, regs


@settings(
    max_examples=200, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck)
)
@given(catalogs())
def test_solver_matches_exhaustive_search(case):
    programs, records, courses, core, regs = case
    problem = Problem(normalize(*setup(programs, records, courses, core=core, regs=regs)))
    solution = solve(problem)
    check(problem, solution, evaluate(problem, solution))

    search = Search(programs, records, courses, core, regs)
    chosen = {r.id: set() for r in records}
    for k, units in solution.selected.items():
        for unit in units:
            for i in unit.ids:
                chosen[i].add(k)
    options = {r.id: set(search.uses(r)) for r in records}
    assert all(frozenset(keys) in options[i] for i, keys in chosen.items())
    active = solution.active & search.by_key.keys()
    settings_ = [s for s in search.activations() if s[0] == active]
    scores = [search.score(*s, chosen) for s in settings_]
    assert None not in scores
    assert scores
    assert max(scores) == search.best()
