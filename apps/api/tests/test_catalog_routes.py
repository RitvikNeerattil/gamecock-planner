"""Catalog and graph routes on the real app with the committed 2026-2027 catalog."""

import json
from functools import cache

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.repository import CachedCatalogRepository
from gamecock.http.app import create_app
from gamecock.http.bounded import MAX_JSON_BYTES
from gamecock.settings import DEFAULT_CATALOG_DIR

YEAR = "2026-2027"
CS = "computer-science-bscs"
GRAPH = {"year": YEAR, "program_ids": [CS], "records": []}


@cache
def api():
    app = create_app()
    app.state.catalog = CachedCatalogRepository(FileCatalogRepository(DEFAULT_CATALOG_DIR))
    return TestClient(app)


def get(path, status=200, **params):
    response = api().get(f"/api/v1/{path}", params={"year": YEAR} | params)
    assert response.status_code == status, response.text
    cache_control = "public, max-age=300" if status == 200 else "no-store"
    assert response.headers["cache-control"] == cache_control
    return response.json() if status == 200 else response.json()["detail"]["code"]


def post(status=200, **changes):
    response = api().post("/api/v1/graph", json=GRAPH | changes)
    assert response.status_code == status, response.text
    assert response.headers["cache-control"] == "no-store"
    return response.json() if status == 200 else response.json()["detail"]["code"]


def taken(code, status="completed", grade="A", **kwargs):
    return {"id": code, "code": code, "hours": 3, "status": status, "grade": grade, **kwargs}


def test_meta_counts_programs_by_trust():
    meta = get("meta")
    assert meta["catalog_years"] == [y["year"] for y in meta["years"]]
    assert meta["catalog_years"] == sorted(meta["catalog_years"])
    assert all(y["programs"].get("verified", 0) == 0 for y in meta["years"])
    year = meta["years"][-1]
    rows = get("programs")["programs"]
    assert year["year"] == YEAR
    assert year["updated_at"].startswith("2026-")
    assert sum(year["programs"].values()) == len(rows)
    for trust, count in year["programs"].items():
        assert count == len(get("programs", trust=trust)["programs"])
    assert year["programs"]["not_yet"] > 0
    assert year["programs"]["ingested"] > 0


def test_program_search():
    rows = get("programs", q="computer science", kind="major")["programs"]
    assert CS in [r["id"] for r in rows]
    assert {r["kind"] for r in rows} == {"major"}
    titles = [r["title"] for r in get("programs")["programs"]]
    assert titles == sorted(titles)
    assert get("programs", q="no such program")["programs"] == []
    assert get("programs", 422, kind="hobby") == "invalid-request"


def test_program_detail_has_what_the_screens_need():
    detail = get(f"programs/{CS}")
    program = detail["program"]
    assert detail["summary"]["trust"] == program["trust"]
    assert program["sources"][0]["url"].startswith("https://")
    assert all(root["component"] for root in program["requirements"])
    assert "carolina_core" in {root["component"] for root in program["requirements"]}
    assert detail["attests"][0]["prompt"].endswith("?")
    tracks = next(c for c in detail["choices"] if len(c["options"]) == 3)
    assert tracks["pick"] == 1
    # Every reference the detail offers is one the graph and audit accept.
    body = {"attested": [detail["attests"][0]["ref"]], "choices": [tracks["options"][0]["ref"]]}
    post(**body)
    assert api().post("/api/v1/audit", json=GRAPH | body).status_code == 200


def test_program_not_available_yet_has_a_summary_only():
    row = get("programs", trust="not_yet")["programs"][0]
    detail = get(f"programs/{row['id']}")
    assert detail["summary"] == row
    assert detail["program"] is None
    assert detail["choices"] == detail["attests"] == []
    assert get("programs/no-such-program", 404) == "unknown-program"
    assert get("programs/NOT%20A%20SLUG", 422) == "invalid-request"


def test_course_search():
    def codes(**params):
        return [c["code"] for c in get("courses", **params)["courses"]]

    assert codes(q="csce 14") == codes(q="CSCE14") == codes(q="csce-14") == ["CSCE 145", "CSCE 146"]
    assert "CSCE 350" in codes(q="structures data")
    assert codes(q="zzzz") == []
    upper = get("courses", subject="CSCE", min_number=500, limit=100)
    assert upper["total"] == len(upper["courses"]) > 40
    assert codes(subject="CSCE", min_number=500, limit=2, offset=1) == [
        c["code"] for c in upper["courses"][1:3]
    ]
    assert codes(subject="MATH", max_number=141, min_number=141) == ["MATH 141"]
    science = get("courses", outcome="SCI", limit=100)["courses"]
    assert all("SCI" in c["core"] for c in science)
    assert get("courses")["total"] == get("meta")["years"][0]["course_count"]


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 101},
        {"limit": 0},
        {"offset": -1},
        {"q": "x" * 101},
        {"subject": "cs"},
        {"outcome": "XYZ"},
        {"min_number": 1000},
        {"year": "soon"},
    ],
)
def test_course_search_inputs_are_bounded(params):
    assert get("courses", 422, **params) == "invalid-request"


def test_course_detail_keeps_the_printed_tree_and_marks_unparsed_text():
    course = get("courses/CSCE 146")
    tree = course["prerequisites"]
    assert (tree["op"], tree["items"][0]["op"]) == ("all", "any")
    assert course["unparsed"] == [i["text"] for i in tree["items"] if i["op"] == "other"] != []
    assert course["hours"] == {"min": 4, "max": 4}
    assert course["url"].startswith("https://academicbulletins.sc.edu/")
    assert "ARP" in [c["outcome"] for c in get("courses/CSCE 145")["core"]]
    assert not any("description" in key for key in course)
    assert get("courses/CSCE 999", 404) == "unknown-course"
    assert get("courses/nonsense", 422) == "invalid-request"


def test_unknown_years_and_database_errors(monkeypatch):
    for path in ("programs", f"programs/{CS}", "courses", "courses/CSCE 145"):
        assert get(path, 422, year="2098-2099") == "unknown-year"
    assert post(422, year="2098-2099") == "unknown-year"

    def down(*_):
        raise OperationalError("", {}, Exception())

    monkeypatch.setattr(api().app.state.catalog, "get_catalog", down)
    for path in ("meta", "programs", f"programs/{CS}", "courses", "courses/CSCE 145"):
        assert get(path, 503) == "catalog-unavailable"
    assert post(503) == "catalog-unavailable"


def test_graph_errors_do_not_echo_the_request():
    assert post(422, program_ids=["no-such-program"]) == "invalid-graph"
    assert post(422, choices=["no-such/choice"]) == "invalid-graph"
    assert post(422, records=[taken("CSCE 145", grade="x" * 9)]) == "invalid-request"
    assert post(422, attested=["x" * 201]) == "invalid-request"
    assert post(422, records=[taken(f"CSCE {n}") for n in range(100, 301)]) == "invalid-request"


@pytest.mark.parametrize("path", ["graph", "audit"])
def test_large_bodies_are_refused_before_they_are_parsed(path):
    body = json.dumps(GRAPH | {"padding": "x" * MAX_JSON_BYTES})
    whole = api().post(f"/api/v1/{path}", content=body)
    chunked = api().post(f"/api/v1/{path}", content=iter([body[:9].encode(), body[9:].encode()]))
    for response in (whole, chunked):
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "request-too-large"
        assert response.headers["cache-control"] == "no-store"


def test_graph_of_the_whole_computer_science_degree():
    graph = post()
    nodes = {n["code"]: n for n in graph["nodes"]}
    assert 40 <= len(nodes) <= 90
    for code in ("CSCE 145", "CSCE 492", "MATH 344L", "ENGL 101"):
        assert nodes[code]["required"]
    assert not nodes["CSCE 580"]["required"]
    # The open "CSCE 500 or higher" choice is listed, not drawn.
    electives = next(x for x in graph["lists"] if x["node_id"] == "subject-electives")
    assert electives["course_count"] > 40
    assert "CSCE 513" in electives["courses"]
    assert "CSCE 513" not in nodes
    assert nodes["CSCE 145"]["status"] == "needs_review"
    assert "major map" in nodes["CSCE 145"]["notes"][0]
    assert nodes["CSCE 146"]["status"] == "locked"
    for node in nodes.values():
        assert node["status"] != "complete"
        assert not (node["status"] == "locked" and not node["groups"])
    for edge in graph["edges"]:
        assert nodes[edge["source"]]["depth"] < nodes[edge["target"]]["depth"]
    drawn = {g["id"] for n in nodes.values() for g in n["groups"] if g["drawn"]}
    assert drawn == {e["group"] for e in graph["edges"]}


def test_graph_follows_the_transcript():
    graph = post(
        records=[
            taken("MATH 141", grade="C"),
            taken("CSCE 145", grade="C"),
            taken("CSCE 146", status="in_progress", grade=None, term="Spring 2027"),
            taken("HIST 111"),
        ]
    )
    status = {n["code"]: n["status"] for n in graph["nodes"]}
    assert status["CSCE 145"] == status["MATH 141"] == status["HIST 111"] == "complete"
    assert status["CSCE 146"] == "in_progress"
    assert status["CSCE 215"] == status["CSCE 211"] == status["MATH 142"] == "available"
    assert status["CSCE 247"] == "conditional"
    assert status["CSCE 240"] == status["CSCE 492"] == "locked"


def test_graph_with_both_minors_stays_readable():
    graph = post(program_ids=[CS, "data-science-minor", "cybersecurity-operations-minor"])
    assert len(graph["nodes"]) <= 110
    assert {x["program_id"] for x in graph["lists"]} == {CS, "data-science-minor"}
