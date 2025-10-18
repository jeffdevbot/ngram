"""Brand profile retrieval utilities."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from fastapi import HTTPException
from supabase import Client, create_client


@dataclass
class BrandProfile:
    name: str
    competitor_brands: List[str]
    product_uses: List[str]
    auto_negate_terms: List[str]
    notes: Optional[str]


_SUPABASE_URL = os.getenv("SUPABASE_URL")
_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE")
_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")

_SERVICE_CLIENT: Optional[Client] = None
_PROFILE_CACHE: Dict[str, BrandProfile] = {}


def _ensure_supabase_config() -> None:
    if not _SUPABASE_URL:
        raise HTTPException(status_code=500, detail="Failed to load client profile (upstream).")
    if not _SERVICE_ROLE_KEY and not _ANON_KEY:
        raise HTTPException(status_code=500, detail="Failed to load client profile (upstream).")


def _get_service_client() -> Client:
    global _SERVICE_CLIENT
    if _SERVICE_ROLE_KEY is None:
        raise HTTPException(status_code=500, detail="Failed to load client profile (upstream).")
    if _SERVICE_CLIENT is None:
        _SERVICE_CLIENT = create_client(_SUPABASE_URL, _SERVICE_ROLE_KEY)
    return _SERVICE_CLIENT


def _create_token_client(access_token: str) -> Client:
    if not _ANON_KEY:
        raise HTTPException(status_code=500, detail="Failed to load client profile (upstream).")
    client = create_client(_SUPABASE_URL, _ANON_KEY)
    # ``postgrest.auth`` configures the Authorization header for PostgREST requests.
    client.postgrest.auth(access_token)
    return client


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


async def _fetch_profile_row(brand_id: str, access_token: Optional[str]) -> Dict[str, Any]:
    _ensure_supabase_config()

    if _SERVICE_ROLE_KEY:
        client = _get_service_client()
    else:
        if not access_token:
            raise HTTPException(status_code=401, detail="Invalid or missing token.")
        client = _create_token_client(access_token)

    def _execute() -> Dict[str, Any]:
        try:
            response = (
                client.table("client_profiles")
                .select(
                    "brand_name, competitor_brands, product_uses, auto_negate_terms, notes"
                )
                .eq("id", brand_id)
                .single()
                .execute()
            )
        except Exception as exc:  # pragma: no cover - defensive against SDK surprises
            raise HTTPException(
                status_code=500, detail="Failed to load client profile (upstream)."
            ) from exc

        error = getattr(response, "error", None)
        if error:
            raise HTTPException(status_code=500, detail="Failed to load client profile (upstream).")

        data = getattr(response, "data", None)
        if not data:
            raise HTTPException(status_code=404, detail="Client profile not found.")
        return data

    return await asyncio.to_thread(_execute)


async def get_profile(brand_id: str, access_token: Optional[str] = None) -> BrandProfile:
    """Fetch a client profile from Supabase and return a ``BrandProfile`` instance."""
    if not brand_id:
        raise HTTPException(status_code=404, detail="Client profile not found.")

    if _SERVICE_ROLE_KEY and brand_id in _PROFILE_CACHE:
        return _PROFILE_CACHE[brand_id]

    row = await _fetch_profile_row(brand_id, access_token)

    profile = BrandProfile(
        name=str(row.get("brand_name", "")).strip(),
        competitor_brands=_ensure_list(row.get("competitor_brands")),
        product_uses=_ensure_list(row.get("product_uses")),
        auto_negate_terms=_ensure_list(row.get("auto_negate_terms")),
        notes=(str(row.get("notes")) if row.get("notes") not in (None, "") else None),
    )
    if _SERVICE_ROLE_KEY:
        _PROFILE_CACHE[brand_id] = profile
    return profile


def clear_profile_cache() -> None:
    """Clear the in-memory profile cache (useful for tests)."""
    _PROFILE_CACHE.clear()
