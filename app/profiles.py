"""Brand profile retrieval utilities."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from supabase import Client, create_client


@dataclass
class BrandProfile:
    name: str
    competitor_brands: List[str]
    product_uses: List[str]
    auto_negate_terms: List[str]
    notes: Optional[str]


_SUPABASE_CLIENT: Optional[Client] = None
_PROFILE_CACHE: Dict[str, BrandProfile] = {}


def _create_supabase_client() -> Client:
    url = os.getenv("SUPABASE_URL")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE") or os.getenv("SUPABASE_ANON_KEY")
    if not url or not service_key:
        raise RuntimeError("Supabase client not configured")
    return create_client(url, service_key)


def _get_supabase_client() -> Client:
    global _SUPABASE_CLIENT
    if _SUPABASE_CLIENT is None:
        _SUPABASE_CLIENT = _create_supabase_client()
    return _SUPABASE_CLIENT


def _ensure_list(value: Any) -> List[str]:
    if not value:
        return []
    if isinstance(value, list):
        iterable = value
    else:
        iterable = str(value).split(",")
    result: List[str] = []
    for item in iterable:
        if item is None:
            continue
        text = str(item).strip()
        if text:
            result.append(text)
    return result


async def _fetch_profile_row(brand_id: str) -> Dict[str, Any]:
    client = _get_supabase_client()

    def _execute() -> Dict[str, Any]:
        response = (
            client.table("client_profiles")
            .select(
                "brand_name, competitor_brands, product_uses, auto_negate_terms, notes"
            )
            .eq("id", brand_id)
            .single()
            .execute()
        )
        data = getattr(response, "data", None)
        if not data:
            raise LookupError("Client profile not found")
        return data

    return await asyncio.to_thread(_execute)


async def get_profile(brand_id: str) -> BrandProfile:
    """Fetch a client profile from Supabase and return a ``BrandProfile`` instance."""
    if not brand_id:
        raise LookupError("Client profile not found")

    if brand_id in _PROFILE_CACHE:
        return _PROFILE_CACHE[brand_id]

    row = await _fetch_profile_row(brand_id)

    profile = BrandProfile(
        name=str(row.get("brand_name", "")).strip(),
        competitor_brands=_ensure_list(row.get("competitor_brands")),
        product_uses=_ensure_list(row.get("product_uses")),
        auto_negate_terms=_ensure_list(row.get("auto_negate_terms")),
        notes=(str(row.get("notes")) if row.get("notes") not in (None, "") else None),
    )
    _PROFILE_CACHE[brand_id] = profile
    return profile


def clear_profile_cache() -> None:
    """Clear the in-memory profile cache (useful for tests)."""
    _PROFILE_CACHE.clear()
