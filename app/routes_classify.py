from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .profiles import BrandProfile, get_profile
from .rules_engine import classify_cached_with_meta

router = APIRouter()


class ClassifyIn(BaseModel):
    brand_id: str
    terms: list[str] = Field(..., min_length=1)


class ClassifyOut(BaseModel):
    term: str
    label: str
    reason: str
    from_cache: bool


@router.post("/classify", response_model=list[ClassifyOut])
async def classify_terms(payload: ClassifyIn) -> list[ClassifyOut]:
    try:
        profile: BrandProfile = await get_profile(payload.brand_id)
    except LookupError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - propagate as HTTP errors
        raise HTTPException(status_code=500, detail="Failed to load brand profile") from exc

    results: list[ClassifyOut] = []
    for term in payload.terms:
        (label, reason), from_cache = classify_cached_with_meta(payload.brand_id, term, profile)
        results.append(
            ClassifyOut(term=term, label=label, reason=reason, from_cache=from_cache)
        )
    return results
