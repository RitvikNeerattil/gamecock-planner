import importlib

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from gamecock.catalog.files import FileCatalogRepository
from gamecock.catalog.repository import CachedCatalogRepository
from gamecock.http.app import create_app
from gamecock.settings import DEFAULT_CATALOG_DIR

URL = "/api/v1/audit"
BODY = {"year": "2026-2027", "program_ids": ["computer-science-bscs"], "records": []}


class Counting(FileCatalogRepository):
    loads = 0
    down = False

    def get_manifest(self, year):
        if self.down:
            raise OperationalError("", {}, Exception())
        return super().get_manifest(year)

    def get_catalog(self, year):
        self.loads += 1
        return super().get_catalog(year)


def client(source):
    app = create_app()
    app.state.catalog = CachedCatalogRepository(source)
    return TestClient(app)


def test_audit_route_reuses_the_loaded_catalog():
    source = Counting(DEFAULT_CATALOG_DIR)
    api = client(source)
    for _ in range(2):
        response = api.post(URL, json=BODY)
        assert response.status_code == 200
        assert response.json()["programs"][0]["status"] == "not_started"
        assert "advisor" in response.json()["disclaimer"]
    assert source.loads == 1


def test_audit_route_errors_use_the_common_body(monkeypatch):
    source = Counting(DEFAULT_CATALOG_DIR)
    api = client(source)

    def code(status, **changes):
        response = api.post(URL, json=BODY | changes)
        assert response.status_code == status
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["detail"]["message"]
        return response.json()["detail"]["code"]

    assert code(422, year="2098-2099") == "unknown-year"
    assert code(422, year="next year") == "invalid-request"
    assert code(422, program_ids=["no-such-program"]) == "invalid-audit"
    assert code(422, attested=["x" * 201]) == "invalid-request"
    assert code(422, choices=["x" * 201]) == "invalid-request"
    route = importlib.import_module("gamecock.http.audit")

    def stall(*_):
        raise route.SearchLimit

    with monkeypatch.context() as patch:
        patch.setattr(route, "audit", stall)
        assert code(422) == "search-limit"
    source.down = True
    assert code(503) == "catalog-unavailable"


def test_cache_follows_the_manifest():
    source = Counting(DEFAULT_CATALOG_DIR)
    cached = CachedCatalogRepository(source)
    first = cached.get_catalog("2026-2027")
    assert cached.get_catalog("2026-2027") is first
    assert cached.get_catalog("2098-2099") is None
    manifest = first.manifest.model_copy(update={"course_count": 1})
    source.get_manifest = lambda _year: manifest
    cached.get_catalog("2026-2027")
    assert source.loads == 2
