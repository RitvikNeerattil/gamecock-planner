import importlib

from gamecock.settings import DEFAULT_CATALOG_DIR

from ..audit.test_route import Counting, client

URL = "/api/v1/plan"
MINOR = "cybersecurity-operations-minor"
AUDIT = {"year": "2026-2027", "program_ids": [MINOR], "records": []}
PREFS = {"start_term": "Fall 2027"}
BODY = {"audit": AUDIT, "preferences": PREFS}


def test_build_then_check_over_http():
    api = client(Counting(DEFAULT_CATALOG_DIR))
    built = api.post(URL, json=BODY)
    assert built.status_code == 200
    assert built.headers["cache-control"] == "no-store"
    terms = built.json()["terms"]
    assert built.json()["checks_meeting_times"] is False
    moves = [{"course": i["course"], "term": t["term"]} for t in terms for i in t["items"]]
    good = api.post(f"{URL}/check", json=BODY | {"placements": moves}).json()
    assert good["outcome"] == "complete"
    bad = api.post(f"{URL}/check", json=BODY | {"placements": moves[1:]}).json()
    assert bad["outcome"] == "needs_changes"
    assert bad["unmet"]


def test_plan_errors_use_the_common_body(monkeypatch):
    source = Counting(DEFAULT_CATALOG_DIR)
    api = client(source)

    def code(status, path=URL, **changes):
        response = api.post(path, json=BODY | changes)
        assert response.status_code == status
        assert response.headers["cache-control"] == "no-store"
        return response.json()["detail"]["code"]

    assert code(422, audit=AUDIT | {"year": "2098-2099"}) == "unknown-year"
    assert code(422, locked=[{"course": "NONE 101", "term": "Fall 2027"}]) == "invalid-plan"
    assert code(422, locked=[{"term": "Fall 2027"}]) == "invalid-request"
    assert code(422, preferences=PREFS | {"max_hours": 40}) == "invalid-request"
    route = importlib.import_module("gamecock.http.plan")

    def stall(*_):
        raise route.SearchLimit

    with monkeypatch.context() as patch:
        patch.setattr(route, "check_plan", stall)
        assert code(422, f"{URL}/check", placements=[]) == "search-limit"
    source.down = True
    assert code(503) == "catalog-unavailable"
