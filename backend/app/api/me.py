"""Profile: language, theme, farm details."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..config import LANGUAGES, THEMES
from ..db.models import User
from ..db.session import get_db
from .deps import current_user, farm_dict, user_dict, user_farm

router = APIRouter(prefix="/api/v1", tags=["profile"])


class FarmPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    district: str | None = Field(default=None, max_length=80)
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


class MePatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=80)
    language: str | None = None
    theme: str | None = None
    farm: FarmPatch | None = None


def _me(db: Session, user: User) -> dict:
    return {"user": user_dict(user), "farm": farm_dict(user_farm(db, user))}


@router.get("/me")
def get_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    out = _me(db, user)
    db.commit()
    return out


@router.patch("/me")
def patch_me(body: MePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if body.language is not None:
        if body.language not in LANGUAGES:
            raise HTTPException(422, "invalid_language")
        user.language = body.language
    if body.theme is not None:
        if body.theme not in THEMES:
            raise HTTPException(422, "invalid_theme")
        user.theme = body.theme
    if body.name is not None:
        user.name = body.name.strip()
    if body.farm is not None:
        farm = user_farm(db, user)
        for field in body.farm.model_fields_set:
            setattr(farm, field, getattr(body.farm, field))
    db.commit()
    return _me(db, user)
