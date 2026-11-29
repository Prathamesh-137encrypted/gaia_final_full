"""Chunk upsert (content_hash idempotency) and the embed worker (retry with backoff)."""

from __future__ import annotations

from datetime import datetime, timedelta

import sqlalchemy as sa
from sqlalchemy.orm import Session

from ..core.security import sha256_hex
from ..core.timeutil import ensure_utc, iso, utcnow
from ..db.models import KnowledgeChunk
from .embeddings import EmbeddingError, EmbeddingProvider

MAX_ATTEMPTS = 8
BATCH = 16


def upsert_chunk(db: Session, *, farm_id: str, source_type: str, source_id: str, title: str, content: str,
                 time_start: datetime | None = None, time_end: datetime | None = None, meta: dict | None = None,
                 lang: str = "en", content_original: str | None = None, chunk_index: int = 0) -> KnowledgeChunk:
    """Insert or update by (farm, source_id, chunk_index). Unchanged content is never re-embedded."""
    h = sha256_hex(content)
    now = utcnow()
    existing = db.scalars(sa.select(KnowledgeChunk).where(
        KnowledgeChunk.farm_id == farm_id, KnowledgeChunk.source_id == source_id,
        KnowledgeChunk.chunk_index == chunk_index)).first()
    if existing is None:
        ch = KnowledgeChunk(
            farm_id=farm_id, source_type=source_type, source_id=source_id, chunk_index=chunk_index, title=title[:300],
            content=content, content_original=content_original, lang=lang, embed_status="pending",
            time_start=time_start, time_end=time_end, meta=meta or {}, content_hash=h, created_at=now, updated_at=now)
        db.add(ch)
        db.flush()
        return ch
    if existing.content_hash != h:
        existing.content, existing.content_hash, existing.content_original = content, h, content_original
        existing.embedding, existing.embed_model, existing.embed_status = None, "", "pending"
        existing.meta = {**(meta or {})}
        existing.updated_at = now
    else:
        keep = {k: v for k, v in (existing.meta or {}).items() if k.startswith("_embed")}
        new_meta = {**(meta or {}), **keep}
        if new_meta != existing.meta:
            existing.meta = new_meta
    existing.title, existing.time_start, existing.time_end, existing.lang = title[:300], time_start, time_end, lang
    db.flush()
    return existing


def _bump(ch: KnowledgeChunk, now: datetime) -> None:
    meta = dict(ch.meta or {})
    attempts = int(meta.get("_embed_attempts", 0)) + 1
    meta["_embed_attempts"] = attempts
    meta["_embed_retry_at"] = iso(now + timedelta(seconds=min(30 * 2 ** (attempts - 1), 3600)))
    ch.meta = meta
    if attempts >= MAX_ATTEMPTS:
        ch.embed_status = "failed"


def embed_pending(db: Session, provider: EmbeddingProvider | None, now: datetime | None = None, limit: int = 64) -> int:
    """Embed chunks with embed_status='pending' whose retry time has come. Returns how many were embedded."""
    if provider is None:
        return 0
    now = ensure_utc(now or utcnow())
    rows = list(db.scalars(
        sa.select(KnowledgeChunk).where(KnowledgeChunk.embed_status == "pending")
        .order_by(KnowledgeChunk.created_at).limit(limit * 4)))
    due = []
    for ch in rows:
        ra = (ch.meta or {}).get("_embed_retry_at")
        if ra and datetime.strptime(ra, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=now.tzinfo) > now:
            continue
        due.append(ch)
    done = 0
    for i in range(0, min(len(due), limit), BATCH):
        batch = due[i:i + BATCH]
        try:
            vecs = provider.embed([c.content for c in batch], "document")
        except EmbeddingError:
            for c in batch:
                _bump(c, now)
            continue
        for c, v in zip(batch, vecs):
            c.embedding, c.embed_model, c.embed_status = v, provider.model, "done"
            meta = {k: x for k, x in (c.meta or {}).items() if not k.startswith("_embed")}
            c.meta = meta
            done += 1
    db.flush()
    return done


def requeue_failed(db: Session) -> int:
    n = 0
    for c in db.scalars(sa.select(KnowledgeChunk).where(KnowledgeChunk.embed_status == "failed")):
        c.embed_status = "pending"
        c.meta = {k: v for k, v in (c.meta or {}).items() if not k.startswith("_embed")}
        n += 1
    db.flush()
    return n
