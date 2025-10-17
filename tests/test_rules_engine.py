import pytest

from app.profiles import BrandProfile
from app import rules_engine


@pytest.fixture(autouse=True)
def clear_cache():
    rules_engine._cache.clear()  # type: ignore[attr-defined]


@pytest.fixture
def sample_profile() -> BrandProfile:
    return BrandProfile(
        name="Whoosh!",
        competitor_brands=["Zeiss", "Lens Magic"],
        product_uses=["Screen", "Phone"],
        auto_negate_terms=["refurbished", "cd-rom"],
        notes=None,
    )


def test_classify_branded(sample_profile: BrandProfile):
    label, reason = rules_engine.classify("Premium WHOOSH screen cleaner", sample_profile)
    assert label == "Branded"
    assert "brand: whoosh" in reason
    assert "use: screen" in reason


def test_classify_competitor_phrase(sample_profile: BrandProfile):
    label, reason = rules_engine.classify("best lens magic wipes", sample_profile)
    assert label == "Competitor"
    assert "competitor: lens magic" in reason


def test_classify_irrelevant(sample_profile: BrandProfile):
    label, reason = rules_engine.classify("refurbished cleaner", sample_profile)
    assert label == "Irrelevant"
    assert "negate: refurbished" in reason


def test_priority_order(sample_profile: BrandProfile):
    term = "Whoosh zeiss combo kit"
    label, reason = rules_engine.classify(term, sample_profile)
    assert label == "Branded"
    assert reason.startswith("brand: whoosh")


def test_product_use_only_affects_reason(sample_profile: BrandProfile):
    label, reason = rules_engine.classify("screen safe cloth", sample_profile)
    assert label == "Unlabeled"
    assert "use: screen" in reason


def test_classify_cached_returns_same(sample_profile: BrandProfile):
    term = "whoosh phone cleaner"
    first = rules_engine.classify_cached("brand-1", term, sample_profile)
    second = rules_engine.classify_cached("brand-1", term, sample_profile)
    assert first == second
