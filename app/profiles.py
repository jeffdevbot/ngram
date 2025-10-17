import asyncio
import json
import os
import re
from dataclasses import dataclass
from typing import Any, Optional

from supabase import create_client


@dataclass
class BrandProfile:
    name: str
    competitor_brands: list[str]
    product_uses: list[str]
    auto_negate_terms: list[str]
    notes: str | None


_SUPABASE_URL = os.getenv("SUPABASE_URL")
_SUPABASE_SERVICE_ROLE = os.getenv("SUPABASE_SERVICE_ROLE")
_SUPABASE_ANON_KEY = os.getenv("SUPABASE_ANON_KEY")
_SUPABASE_KEY = _SUPABASE_SERVICE_ROLE or _SUPABASE_ANON_KEY

_client = None
if _SUPABASE_URL and _SUPABASE_KEY:
    _client = create_client(_SUPABASE_URL, _SUPABASE_KEY)

_PROFILE_COLUMNS = "brand_name,competitor_brands,product_uses,auto_negate_terms,notes"


def _coerce_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return []
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(v).strip() for v in parsed if str(v).strip()]
        except json.JSONDecodeError:
            pass
        parts = re.split(r"[\n;,]", text)
        return [part.strip() for part in parts if part.strip()]
    return [str(value).strip()]


async def get_profile(brand_id: str) -> BrandProfile:
    """Fetch one row from Supabase table `client_profiles` by id and return BrandProfile."""

    if not brand_id:
        raise ValueError("brand_id is required")
    if _client is None:
        raise RuntimeError("Supabase client not configured")

    def _fetch_one() -> Optional[dict[str, Any]]:
        response = (
            _client.table("client_profiles")
            .select(_PROFILE_COLUMNS)
            .eq("id", brand_id)
            .limit(1)
            .execute()
        )
        data = getattr(response, "data", None)
        if not data:
            return None
        return data[0]

    row = await asyncio.get_running_loop().run_in_executor(None, _fetch_one)
    if row is None:
        raise LookupError(f"Brand profile '{brand_id}' not found")

    brand_name = str(row.get("brand_name") or "").strip()
    competitor_brands = _coerce_list(row.get("competitor_brands"))
    product_uses = _coerce_list(row.get("product_uses"))
    auto_negate_terms = _coerce_list(row.get("auto_negate_terms"))
    notes_val = row.get("notes")
    notes = str(notes_val).strip() if isinstance(notes_val, str) and notes_val.strip() else None

    return BrandProfile(
        name=brand_name,
        competitor_brands=competitor_brands,
        product_uses=product_uses,
        auto_negate_terms=auto_negate_terms,
        notes=notes,
    )
