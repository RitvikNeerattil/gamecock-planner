"""Compare plan length and validity with exhaustive search. Uses no planner or solver code."""

from itertools import combinations, product

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from ..audit.fixtures import A, B, C, D, course, named, node, program
from .test_planner import build

CODES = (A, B, C, D)
TERMS = ("Fall 2027", "Spring 2028", "Fall 2028")


@st.composite
def cases(draw):
    rules, hours = {}, {}
    for n, code in enumerate(CODES):
        hours[code] = draw(st.sampled_from([1, 3, 4]))
        others = [c for c in CODES if c != code]
        rules[code] = dict(
            before=draw(st.lists(st.sampled_from(others), max_size=2, unique=True)) if n else [],
            every=draw(st.booleans()),
            together=draw(st.booleans()),
            season=draw(st.sampled_from([None, None, "fall", "spring"])),
        )
    required = draw(st.lists(st.sampled_from(CODES), min_size=1, max_size=3, unique=True))
    pick = draw(st.sampled_from([(), (A, B), (C, D), (B, C, D)]))
    return rules, hours, required, pick, draw(st.integers(4, 8))


def valid(at, rules, hours, required, pick, limit):
    if any(c not in at for c in required):
        return False
    # A course fills one place only, so the choice needs one that is not already required.
    if pick and not any(c in at and c not in required for c in pick):
        return False
    for code, t in at.items():
        rule = rules[code]
        if rule["season"] and TERMS[t].split()[0].lower() != rule["season"]:
            return False
        done = [
            c in at and (at[c] < t or (rule["together"] and at[c] == t)) for c in rule["before"]
        ]
        if done and not (all(done) if rule["every"] else any(done)):
            return False
    return all(sum(hours[c] for c in at if at[c] == t) <= limit for t in range(len(TERMS)))


def shortest(case):
    best = None
    for n in range(1, len(CODES) + 1):
        for chosen in combinations(CODES, n):
            for slots in product(range(len(TERMS)), repeat=n):
                at = dict(zip(chosen, slots, strict=True))
                if valid(at, *case) and (best is None or max(slots) + 1 < best):
                    best = max(slots) + 1
    return best


@settings(
    max_examples=120, deadline=None, derandomize=True, suppress_health_check=list(HealthCheck)
)
@given(cases())
def test_plans_are_valid_and_as_short_as_possible(case):
    rules, hours, required, pick, limit = case
    courses = []
    for code in CODES:
        rule = rules[code]
        items = [dict(op="course", course=c, concurrent=rule["together"]) for c in rule["before"]]
        tree = dict(op="all" if rule["every"] else "any", items=items) if items else None
        seasons = [rule["season"]] if rule["season"] else []
        courses.append(course(code, hours[code], prerequisites=tree, seasons=seasons))
    roots = [named(f"need-{i}", c) for i, c in enumerate(required)]
    if pick:
        children = [named(f"pick-{i}", c) for i, c in enumerate(pick)]
        roots.append(node("pick", "any", n=1, children=children))
    result = build([program(*roots, total=1)], courses, max_terms=len(TERMS), max_hours=limit)
    best = shortest(case)
    if best is None:
        assert result.outcome == "infeasible"
        return
    at = {i.course: TERMS.index(t.term) for t in result.terms for i in t.items}
    assert valid(at, *case)
    assert max(at.values()) + 1 == best
