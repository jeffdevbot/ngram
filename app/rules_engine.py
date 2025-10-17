import re
import unicodedata
from collections import OrderedDict
from typing import Iterable

from .profiles import BrandProfile

MAX_CACHE_SIZE = 10000

_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_WHITESPACE_RE = re.compile(r"\s+")

_cache: OrderedDict[tuple[str, str], tuple[str, str]] = OrderedDict()


def normalize(term: str) -> str:
    if term is None:
        return ""
    text = str(term)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    text = text.lower()
    text = _PUNCT_RE.sub(" ", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    return text


def tokenize(term: str) -> list[str]:
    if not term:
        return []
    return term.split()


def _phrase_in_term(term: str, tokens: list[str], phrase: str) -> bool:
    if not phrase:
        return False
    padded_term = f" {term} "
    padded_phrase = f" {phrase} "
    if padded_phrase in padded_term:
        return True
    phrase_tokens = tokenize(phrase)
    n = len(phrase_tokens)
    if n == 0:
        return False
    if n == 1:
        return phrase_tokens[0] in tokens
    for idx in range(len(tokens) - n + 1):
        if tokens[idx: idx + n] == phrase_tokens:
            return True
    # Allow spacing variants like "oxiclean" vs "oxi clean"
    compact_term = term.replace(" ", "")
    compact_phrase = phrase.replace(" ", "")
    if compact_phrase and compact_phrase in compact_term:
        return True
    return False


def _first_match(term: str, tokens: list[str], candidates: Iterable[str]) -> tuple[str, str] | None:
    for candidate in candidates or []:
        normalized = normalize(candidate)
        if not normalized:
            continue
        if _phrase_in_term(term, tokens, normalized):
            return normalized, str(candidate)
    return None


def _collect_matches(term: str, tokens: list[str], candidates: Iterable[str]) -> list[str]:
    hits: list[str] = []
    seen: set[str] = set()
    for candidate in candidates or []:
        normalized = normalize(candidate)
        if not normalized or normalized in seen:
            continue
        if _phrase_in_term(term, tokens, normalized):
            hits.append(normalized)
            seen.add(normalized)
    return hits


def classify(term: str, profile: BrandProfile) -> tuple[str, str]:
    normalized_term = normalize(term)
    tokens = tokenize(normalized_term)

    reason_parts: list[str] = []

    brand_match = _first_match(normalized_term, tokens, [profile.name])
    if brand_match:
        reason_parts.append(f"brand: {brand_match[0]}")
        label = "Branded"
    else:
        competitor_match = _first_match(normalized_term, tokens, profile.competitor_brands)
        if competitor_match:
            reason_parts.append(f"competitor: {competitor_match[0]}")
            label = "Competitor"
        else:
            negate_match = _first_match(normalized_term, tokens, profile.auto_negate_terms)
            if negate_match:
                reason_parts.append(f"negate: {negate_match[0]}")
                label = "Irrelevant"
            else:
                label = "Unlabeled"

    use_hits = _collect_matches(normalized_term, tokens, profile.product_uses)
    for hit in use_hits:
        reason_parts.append(f"use: {hit}")

    reason = "; ".join(reason_parts)
    return label, reason


def _prune_cache_if_needed():
    while len(_cache) > MAX_CACHE_SIZE:
        _cache.popitem(last=False)


def _classify_cached_internal(brand_id: str, term: str, profile: BrandProfile) -> tuple[tuple[str, str], bool]:
    normalized_term = normalize(term)
    key = (brand_id, normalized_term)
    if key in _cache:
        value = _cache.pop(key)
        _cache[key] = value
        return value, True

    result = classify(term, profile)
    _cache[key] = result
    _prune_cache_if_needed()
    return result, False


def classify_cached(brand_id: str, term: str, profile: BrandProfile) -> tuple[str, str]:
    result, _ = _classify_cached_internal(brand_id, term, profile)
    return result


def classify_cached_with_meta(brand_id: str, term: str, profile: BrandProfile) -> tuple[tuple[str, str], bool]:
    return _classify_cached_internal(brand_id, term, profile)
