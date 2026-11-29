"""Farmer notes: stored in the original language, English translation embedded as a knowledge chunk."""

from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..core.timeutil import iso
from ..db.models import FarmNote, User
from ..db.session import get_db
from ..gateway.agents import AgentsClient, get_agents_client
from ..knowledge.chunks import build_note_chunk
from .deps import current_user, user_farm

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


def _item(n: FarmNote) -> dict:
    return {"id": n.id, "text": n.text_original, "text_en": n.text_en, "lang": n.lang, "created_at": iso(n.created_at)}


@router.post("", status_code=201)
def create_note(body: NoteIn, user: User = Depends(current_user), db: Session = Depends(get_db),
                client: AgentsClient = Depends(get_agents_client)):
    farm = user_farm(db, user)
    text = body.text.strip()
    text_en = text
    if user.language != "en":
        res = client.translate([text], "auto", "en")  # falls back to the original when translation is unavailable
        if res and isinstance(res["texts"][0], str) and res["texts"][0].strip():
            text_en = res["texts"][0].strip()
    note = FarmNote(farm_id=farm.id, user_id=user.id, text_original=text, lang=user.language, text_en=text_en)
    db.add(note)
    db.flush()
    build_note_chunk(db, note)
    db.commit()
    return _item(note)


@router.get("")
def list_notes(user: User = Depends(current_user), db: Session = Depends(get_db)):
    farm = user_farm(db, user)
    rows = db.scalars(sa.select(FarmNote).where(FarmNote.farm_id == farm.id).order_by(FarmNote.created_at.desc()).limit(100))
    return [_item(n) for n in rows]
