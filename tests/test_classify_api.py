import pytest
from fastapi.testclient import TestClient

from app.main import app, require_user
from app import profiles
from app.profiles import BrandProfile
from app.rules_engine import clear_cache


@pytest.fixture(autouse=True)
def reset_cache():
    clear_cache()
    profiles.clear_profile_cache()
    yield
    clear_cache()
    profiles.clear_profile_cache()


@pytest.fixture
def client():
    app.dependency_overrides[require_user] = lambda: {"sub": "tester"}
    try:
        yield TestClient(app)
    finally:
        app.dependency_overrides.pop(require_user, None)


def sample_profile() -> BrandProfile:
    return BrandProfile(
        name="Acme",
        competitor_brands=["Contoso"],
        product_uses=["Camping"],
        auto_negate_terms=["free"],
        notes=None,
    )


async def _profile_stub(_brand_id: str) -> BrandProfile:
    return sample_profile()


def test_classify_api_returns_ordered_results(monkeypatch, client):
    monkeypatch.setattr("app.routes_classify.get_profile", _profile_stub)

    response = client.post(
        "/classify",
        json={"brand_id": "1", "terms": ["Acme Boots", "Acme Boots"]},
    )

    assert response.status_code == 200
    payload = response.json()
    assert [item["term"] for item in payload] == ["Acme Boots", "Acme Boots"]
    assert payload[0]["label"] == "Branded"
    assert not payload[0]["from_cache"]
    assert payload[1]["from_cache"]


def test_classify_api_brand_not_found(monkeypatch, client):
    async def _raise(_brand_id: str) -> BrandProfile:
        raise LookupError("missing")

    monkeypatch.setattr("app.routes_classify.get_profile", _raise)

    response = client.post("/classify", json={"brand_id": "1", "terms": ["term"]})
    assert response.status_code == 400


def test_classify_api_empty_terms(monkeypatch, client):
    monkeypatch.setattr("app.routes_classify.get_profile", _profile_stub)
    response = client.post("/classify", json={"brand_id": "1", "terms": []})
    assert response.status_code == 422
