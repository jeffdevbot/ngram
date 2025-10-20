"""Brand profile retrieval utilities."""
from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional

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


def _cache_key(value: str) -> str:
    return value.strip().lower()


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


def _normalise_response_data(data: Any) -> List[Dict[str, Any]]:
    if not data:
        return []
    if isinstance(data, list):
        return [dict(item) for item in data if item is not None]
    return [dict(data)]


async def _query_profiles(client: Client, column: str, value: str) -> List[Dict[str, Any]]:
    def _execute() -> List[Dict[str, Any]]:
        try:
            response = (
                client.table("client_profiles")
                .select(
                    "id, brand_name, competitor_brands, product_uses, auto_negate_terms, notes"
                )
                .eq(column, value)
                .execute()
            )
        except Exception as exc:  # pragma: no cover - network/SDK errors
            raise HTTPException(status_code=503, detail="supabase_unavailable") from exc

        error = getattr(response, "error", None)
        if error:
            raise HTTPException(status_code=503, detail="supabase_unavailable")

        return _normalise_response_data(getattr(response, "data", None))

    return await asyncio.to_thread(_execute)


def _cache_store(profile: BrandProfile, keys: Iterable[str]) -> None:
    for key in keys:
        if not key:
            continue
        _PROFILE_CACHE[_cache_key(key)] = profile


async def get_profile(identifier: str, access_token: Optional[str] = None) -> BrandProfile:
    """Fetch a client profile from Supabase and return a ``BrandProfile`` instance."""
    identifier = str(identifier or "").strip()
    if not identifier:
        raise HTTPException(status_code=400, detail="unknown_client")

    cache_lookup_key = _cache_key(identifier)
    if _SERVICE_ROLE_KEY and cache_lookup_key in _PROFILE_CACHE:
        return _PROFILE_CACHE[cache_lookup_key]

    _ensure_supabase_config()

    if _SERVICE_ROLE_KEY:
        client = _get_service_client()
    else:
        if not access_token:
            raise HTTPException(status_code=401, detail="Invalid or missing token.")
        client = _create_token_client(access_token)

    search_columns = ["id"]
    if "brand_name" not in search_columns:
        search_columns.append("brand_name")

    row: Optional[Dict[str, Any]] = None
    for column in search_columns:
        if column == "id":
            rows = await _query_profiles(client, column, identifier)
            if len(rows) == 1:
                row = rows[0]
                break
            if len(rows) > 1:
                raise HTTPException(status_code=400, detail="ambiguous_client")
            continue
        rows = await _query_profiles(client, column, identifier)
        if len(rows) == 1:
            row = rows[0]
            break
        if len(rows) > 1:
            raise HTTPException(status_code=400, detail="ambiguous_client")

    if row is None:
        raise HTTPException(status_code=400, detail="unknown_client")

    profile = BrandProfile(
        name=str(row.get("brand_name", "")).strip(),
        competitor_brands=_ensure_list(row.get("competitor_brands")),
        product_uses=_ensure_list(row.get("product_uses")),
        auto_negate_terms=_ensure_list(row.get("auto_negate_terms")),
        notes=(str(row.get("notes")) if row.get("notes") not in (None, "") else None),
    )

    if _SERVICE_ROLE_KEY:
        cache_keys = {identifier, row.get("id", ""), row.get("brand_name", "")}
        _cache_store(profile, cache_keys)

    return profile


def clear_profile_cache() -> None:
    """Clear the in-memory profile cache (useful for tests)."""
    _PROFILE_CACHE.clear()
