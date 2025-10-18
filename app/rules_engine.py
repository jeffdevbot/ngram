"""Deterministic classification rules for search terms."""
from __future__ import annotations

import re
import unicodedata
from typing import Dict, Iterable, List, Set, Tuple

from .profiles import BrandProfile


_CACHE: Dict[Tuple[str, str], Tuple[str, str]] = {}


_PUNCT_RE = re.compile(r"[^\w\s]")
_WHITESPACE_RE = re.compile(r"\s+")


def normalize(term: str) -> str:
    """Normalize search terms for matching."""
    if term is None:
        return ""
    # Remove accents
    decomposed = unicodedata.normalize("NFKD", str(term))
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    lowered = without_accents.lower()
    # Strip punctuation (preserve spaces)
    no_punct = _PUNCT_RE.sub(" ", lowered)
    collapsed = _WHITESPACE_RE.sub(" ", no_punct).strip()
    return collapsed


def tokenize(term: str) -> List[str]:
    """Tokenize a term using whitespace after normalization."""
    normalized = normalize(term)
    if not normalized:
        return []
    return normalized.split(" ")


def _match_candidate(term_norm: str, term_tokens: Iterable[str], candidate: str) -> str | None:
    candidate_norm = normalize(candidate)
    if not candidate_norm:
        return None
    haystack = f" {term_norm} "
    needle = f" {candidate_norm} "
    if needle in haystack:
        return candidate
    candidate_tokens = candidate_norm.split()
    tokens_set = set(term_tokens)
    if len(candidate_tokens) == 1 and candidate_tokens[0] in tokens_set:
        return candidate
    return None


def _collect_use_tokens(term_tokens: Iterable[str], uses: Iterable[str]) -> List[str]:
    tokens_set: Set[str] = set(term_tokens)
    matches: Set[str] = set()
    for entry in uses:
        entry_norm = normalize(entry)
        if not entry_norm:
            continue
        for token in entry_norm.split():
            if token in tokens_set:
                matches.add(token)
    return sorted(matches)


def classify(term: str, profile: BrandProfile) -> Tuple[str, str]:
    """Classify a term deterministically using the provided profile."""
    term_norm = normalize(term)
    term_tokens = term_norm.split() if term_norm else []

    label = "Unlabeled"
    reasons: List[str] = []

    brand_match = _match_candidate(term_norm, term_tokens, profile.name)
    if brand_match:
        label = "Branded"
        reasons.append(f"brand: {brand_match}")
    else:
        competitor_match = None
        for competitor in profile.competitor_brands:
            competitor_match = _match_candidate(term_norm, term_tokens, competitor)
            if competitor_match:
                label = "Competitor"
                reasons.append(f"competitor: {competitor}")
                break
        if competitor_match is None:
            negate_match = None
            for neg in profile.auto_negate_terms:
                negate_match = _match_candidate(term_norm, term_tokens, neg)
                if negate_match:
                    label = "Irrelevant"
                    reasons.append(f"negated: {neg}")
                    break

    use_tokens = _collect_use_tokens(term_tokens, profile.product_uses)
    for token in use_tokens:
        reasons.append(f"use: {token}")

    if not reasons:
        reasons.append("No deterministic match")

    return label, "; ".join(reasons)


def classify_with_cache(brand_id: str, term: str, profile: BrandProfile) -> Tuple[str, str, bool]:
    """Classify a term and cache the result per brand."""
    key_term = normalize(term)
    key = (str(brand_id), key_term)
    if key in _CACHE:
        cached = _CACHE[key]
        return cached[0], cached[1], True

    label, reason = classify(term, profile)
    _CACHE[key] = (label, reason)
    return label, reason, False


def clear_cache() -> None:
    """Clear the classification cache (useful for tests)."""
    _CACHE.clear()
