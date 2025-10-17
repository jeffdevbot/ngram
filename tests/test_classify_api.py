import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.profiles import BrandProfile
from app import rules_engine

client = TestClient(app)


@pytest.fixture(autouse=True)
def clear_cache():
    rules_engine._cache.clear()  # type: ignore[attr-defined]


@pytest.fixture
def mock_profile() -> BrandProfile:
    return BrandProfile(
        name="Whoosh!",
        competitor_brands=["Zeiss", "Lens Magic"],
        product_uses=["Screen", "Phone"],
        auto_negate_terms=["refurbished", "cd-rom"],
        notes=None,
    )


def test_classify_api_happy_path(monkeypatch, mock_profile: BrandProfile):
    async def fake_get_profile(_brand_id: str) -> BrandProfile:
        return mock_profile

    monkeypatch.setattr("app.routes_classify.get_profile", fake_get_profile)

    terms = [
        "Premium whoosh screen cleaner",
        "Budget zeiss wipes",
        "cd-rom install disc",
        "generic screen cloth",
        "Lens Magic camera kit",
    ]

    resp = client.post("/classify", json={"brand_id": "abc", "terms": terms})
    assert resp.status_code == 200
    data = resp.json()
    assert [item["term"] for item in data] == terms

    labels = [item["label"] for item in data]
    assert "Branded" in labels
    assert "Competitor" in labels
    assert "Irrelevant" in labels

    # Second call should use cache for all terms
    resp_cached = client.post("/classify", json={"brand_id": "abc", "terms": terms})
    assert resp_cached.status_code == 200
    cached_data = resp_cached.json()
    assert all(item["from_cache"] for item in cached_data)


def test_classify_api_brand_not_found(monkeypatch):
    async def fake_get_profile(_brand_id: str):
        raise LookupError("Brand profile 'missing' not found")

    monkeypatch.setattr("app.routes_classify.get_profile", fake_get_profile)

    resp = client.post("/classify", json={"brand_id": "missing", "terms": ["term"]})
    assert resp.status_code == 400


@pytest.mark.parametrize("terms", [[], None])
def test_classify_api_validation_errors(terms):
    payload = {"brand_id": "abc", "terms": terms}
    resp = client.post("/classify", json=payload)
    assert resp.status_code == 422
