import pytest

from app.profiles import BrandProfile
from app import profiles
from app.rules_engine import (
    classify,
    classify_with_cache,
    clear_cache,
    normalize,
    tokenize,
)


@pytest.fixture(autouse=True)
def reset_cache():
    clear_cache()
    profiles.clear_profile_cache()
    yield
    clear_cache()
    profiles.clear_profile_cache()


def make_profile(**kwargs) -> BrandProfile:
    defaults = {
        "name": "Acme",
        "competitor_brands": ["Contoso"],
        "product_uses": ["Camping", "Hiking"],
        "auto_negate_terms": ["Free"],
        "notes": None,
    }
    defaults.update(kwargs)
    return BrandProfile(**defaults)


def test_normalize_and_tokenize_basic():
    assert normalize("Âcme!!!  Gear") == "acme gear"
    assert tokenize("Acme  Gear") == ["acme", "gear"]


def test_brand_match_precedence_over_competitor():
    profile = make_profile(competitor_brands=["Acme Pro"])
    label, reason = classify("Acme Shoes", profile)
    assert label == "Branded"
    assert "brand:" in reason


def test_competitor_match():
    profile = make_profile()
    label, reason = classify("contoso boots", profile)
    assert label == "Competitor"
    assert "competitor:" in reason


def test_irrelevant_match():
    profile = make_profile(auto_negate_terms=["cheap", "discount"])
    label, reason = classify("discount accessories", profile)
    assert label == "Irrelevant"
    assert "negated:" in reason


def test_product_use_in_reason_only():
    profile = make_profile(product_uses=["outdoor", "camping"])
    label, reason = classify("Acme outdoor gear", profile)
    assert label == "Branded"
    assert "use: outdoor" in reason


def test_cache_hit_path():
    profile = make_profile()
    label, reason, from_cache = classify_with_cache("123", "acme tents", profile)
    assert label == "Branded"
    assert not from_cache
    label2, reason2, from_cache2 = classify_with_cache("123", "acme tents", profile)
    assert (label2, reason2, from_cache2) == (label, reason, True)
