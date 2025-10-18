"""Classification API routes."""
from __future__ import annotations

from typing import List

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, field_validator

from .profiles import BrandProfile, get_profile
from .rules_engine import classify_with_cache


router = APIRouter()


class ClassifyIn(BaseModel):
    brand_id: str = Field(..., description="Client profile identifier")
    terms: List[str]

    @field_validator("terms")
    @classmethod
    def validate_terms(cls, value: List[str]) -> List[str]:
        if not value:
            raise ValueError("terms must not be empty")
        return value


class ClassifyOut(BaseModel):
    term: str
    label: str
    reason: str
    from_cache: bool


@router.post("/classify", response_model=List[ClassifyOut])
async def classify_terms(payload: ClassifyIn, request: Request):
    brand_id = payload.brand_id.strip()
    if not brand_id:
        raise HTTPException(status_code=400, detail="Please select a client profile.")

    access_token = getattr(request.state, "access_token", None)
    if not access_token:
        raise HTTPException(status_code=401, detail="Invalid or missing token.")

    profile: BrandProfile = await get_profile(brand_id, access_token=access_token)

    results: List[ClassifyOut] = []
    for term in payload.terms:
        label, reason, from_cache = classify_with_cache(brand_id, term, profile)
        results.append(
            ClassifyOut(term=term, label=label, reason=reason, from_cache=from_cache)
        )
    return results
