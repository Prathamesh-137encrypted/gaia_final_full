"""Hybrid farm knowledge retrieval: pgvector + multilingual lexical search + RRF.

Supports en, mr, hi, ta, kn with explicit capability disclosure:
- PostgreSQL 'english' provides snowball stemming + GIN FTS + trigram + vector.
- 'mr', 'hi', 'ta', 'kn' do not ship native PostgreSQL snowball stemmers, so lexical
  retrieval uses language-neutral 'simple' tokenization + Unicode word matching /
  pg_trgm (when PostgreSQL pg_trgm is available) alongside vector similarity.
"""

from __future__ import annotations

import math
import unicodedata
from collections import Counter
from dataclasses import dataclass
from datetime import datetime

import numpy as np
import sqlalchemy as sa
from pgvector.sqlalchemy import Vector
from sqlalchemy.orm import Session

from app.infrastructure.database.models import KnowledgeChunk
from app.knowledge.embeddings import EmbeddingNotConfiguredError, EmbeddingProvider

RRF_K = 60
SUPPORTED_LANGUAGES = ("en", "mr", "hi", "ta", "kn")

LANGUAGE_LEXICAL_SUPPORT: dict[str, dict] = {
    "en": {
        "stemmer_available": True,
        "pg_fts_config": "english",
        "supports_unicode_tokens": True,
        "notes": "Full PostgreSQL English stemmer + simple + trigram + vector.",
    },
    "mr": {
        "stemmer_available": False,
        "pg_fts_config": "simple",
        "supports_unicode_tokens": True,
        "notes": "No native PostgreSQL Marathi stemmer; uses 'simple' tokenization, pg_trgm, and vector.",
    },
    "hi": {
        "stemmer_available": False,
        "pg_fts_config": "simple",
        "supports_unicode_tokens": True,
        "notes": "No native PostgreSQL Hindi stemmer; uses 'simple' tokenization, pg_trgm, and vector.",
    },
    "ta": {
        "stemmer_available": False,
        "pg_fts_config": "simple",
        "supports_unicode_tokens": True,
        "notes": "No native PostgreSQL Tamil stemmer; uses 'simple' tokenization, pg_trgm, and vector.",
    },
    "kn": {
        "stemmer_available": False,
        "pg_fts_config": "simple",
        "supports_unicode_tokens": True,
        "notes": "No native PostgreSQL Kannada stemmer; uses 'simple' tokenization, pg_trgm, and vector.",
    },
}

_ENGLISH_STOP = frozenset(
    "a an the and or of to in on at for from by with is are was were be been it its this that "
    "what how when which who do does did my me i you your our we there than then as".split()
)

def tokenize_multilingual(text: str, language: str = "en") -> list[str]:
    """Extract normalized tokens for English and Indic scripts (mr, hi, ta, kn).

    Uses Unicode character categories (Letters ``L*``, Numbers ``N*``, and
    Combining Marks ``M*``) so Indic vowel signs/matras remain attached to their
    base characters instead of splitting words.
    """
    tokens: list[str] = []
    buf: list[str] = []

    def _flush() -> None:
        if not buf:
            return
        tok = "".join(buf)
        buf.clear()
        if language == "en" and tok in _ENGLISH_STOP:
            return
        if len(tok) == 1 and tok.isascii() and not tok.isdigit():
            return
        tokens.append(tok)

    for ch in text.lower():
        cat = unicodedata.category(ch)
        if cat[0] in {"L", "N", "M"}:
            buf.append(ch)
        else:
            _flush()
    _flush()
    return tokens


@dataclass
class HybridHit:
    id: str
    farm_id: str
    plot_id: str | None
    source_type: str
    source_id: str
    title: str
    content: str
    language: str
    time_start: datetime | None
    time_end: datetime | None
    meta: dict
    score: float
    vector_similarity: float | None = None
    lexical_score: float | None = None
    vector_rank: int | None = None
    lexical_rank: int | None = None

    @classmethod
    def from_chunk(cls, chunk: KnowledgeChunk) -> HybridHit:
        return cls(
            id=chunk.id,
            farm_id=chunk.farm_id,
            plot_id=chunk.plot_id,
            source_type=chunk.source_type,
            source_id=chunk.source_id,
            title=chunk.title,
            content=chunk.content,
            language=chunk.language,
            time_start=chunk.time_start,
            time_end=chunk.time_end,
            meta=dict(chunk.meta or {}),
            score=0.0,
        )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "farm_id": self.farm_id,
            "plot_id": self.plot_id,
            "source_type": self.source_type,
            "source_id": self.source_id,
            "title": self.title,
            "content": self.content,
            "language": self.language,
            "time_start": self.time_start.isoformat() if self.time_start else None,
            "time_end": self.time_end.isoformat() if self.time_end else None,
            "metadata": self.meta,
            "score": round(self.score, 6),
            "vector_similarity": None if self.vector_similarity is None else round(self.vector_similarity, 4),
            "lexical_score": None if self.lexical_score is None else round(self.lexical_score, 4),
            "vector_rank": self.vector_rank,
            "lexical_rank": self.lexical_rank,
        }


@dataclass
class HybridSearchResponse:
    query: str
    language: str
    vector_used: bool
    lexical_used: bool
    lexical_capability: dict
    warnings: list[str]
    results: list[HybridHit]


class HybridSearchService:
    """Farm-scoped hybrid vector + lexical search with Reciprocal Rank Fusion."""

    def __init__(self, session: Session, embedder: EmbeddingProvider) -> None:
        self.s = session
        self.embedder = embedder
        self.is_pg = session.get_bind().dialect.name == "postgresql"

    def _scope_conditions(
        self,
        *,
        farm_id: str,
        plot_id: str | None,
        source_types: list[str] | None,
        time_start: datetime | None,
        time_end: datetime | None,
    ) -> list:
        conds = [KnowledgeChunk.farm_id == farm_id]
        if plot_id is not None:
            conds.append(KnowledgeChunk.plot_id == plot_id)
        if source_types:
            conds.append(KnowledgeChunk.source_type.in_(list(source_types)))
        if time_start is not None and time_end is not None:
            conds.append(
                sa.or_(
                    KnowledgeChunk.time_start.is_(None),
                    sa.and_(
                        KnowledgeChunk.time_start < time_end,
                        sa.func.coalesce(KnowledgeChunk.time_end, KnowledgeChunk.time_start) >= time_start,
                    ),
                )
            )
        return conds

    def search(
        self,
        *,
        farm_id: str,
        query: str,
        language: str = "en",
        plot_id: str | None = None,
        source_types: list[str] | None = None,
        time_start: datetime | None = None,
        time_end: datetime | None = None,
        k: int = 8,
    ) -> HybridSearchResponse:
        lang = language if language in LANGUAGE_LEXICAL_SUPPORT else "en"
        cap = LANGUAGE_LEXICAL_SUPPORT[lang]
        warnings: list[str] = []
        if not cap["stemmer_available"]:
            warnings.append(
                f"Language '{lang}' lacks a native PostgreSQL stemmer; using language-neutral lexical matching."
            )

        cleaned = query.strip()
        if not cleaned:
            return HybridSearchResponse(
                query=query,
                language=lang,
                vector_used=False,
                lexical_used=False,
                lexical_capability=cap,
                warnings=warnings,
                results=[],
            )

        conds = self._scope_conditions(
            farm_id=farm_id,
            plot_id=plot_id,
            source_types=source_types,
            time_start=time_start,
            time_end=time_end,
        )
        pool = max(k * 4, 24)

        vector_hits: list[tuple[KnowledgeChunk, float]] = []
        vector_used = False
        info = self.embedder.get_model_info()
        if info.configured and info.model and info.version and info.dimensions:
            try:
                qvec = self.embedder.embed_query(cleaned)
                vector_hits = self._vector_search(qvec, conds, pool, info.model, info.version, info.dimensions, info.distance)
                vector_used = True
            except EmbeddingNotConfiguredError:
                warnings.append("embedding_model_not_configured: running lexical retrieval only.")
        else:
            warnings.append("embedding_model_not_configured: semantic vector search unavailable.")

        lexical_hits = self._lexical_search(cleaned, lang, conds, pool)

        fused: dict[str, HybridHit] = {}
        for rank, (chunk, sim) in enumerate(vector_hits, start=1):
            item = fused.setdefault(chunk.id, HybridHit.from_chunk(chunk))
            item.vector_similarity = sim
            item.vector_rank = rank
            item.score += 1.0 / (RRF_K + rank)

        for rank, (chunk, lex) in enumerate(lexical_hits, start=1):
            item = fused.setdefault(chunk.id, HybridHit.from_chunk(chunk))
            item.lexical_score = lex
            item.lexical_rank = rank
            item.score += 1.0 / (RRF_K + rank)

        ranked = sorted(fused.values(), key=lambda h: h.score, reverse=True)[:k]
        return HybridSearchResponse(
            query=cleaned,
            language=lang,
            vector_used=vector_used,
            lexical_used=True,
            lexical_capability=cap,
            warnings=warnings,
            results=ranked,
        )

    def _vector_search(
        self,
        qv: list[float],
        conds: list,
        limit: int,
        model: str,
        version: str,
        dimensions: int,
        distance_metric: str,
    ) -> list[tuple[KnowledgeChunk, float]]:
        model_filter = [
            KnowledgeChunk.embedding.is_not(None),
            KnowledgeChunk.embedding_model == model,
            KnowledgeChunk.embedding_version == version,
            KnowledgeChunk.embedding_dimensions == dimensions,
        ]
        if self.is_pg:
            op_map = {"cosine": "<=>", "l2": "<->", "inner_product": "<#>"}
            op = op_map.get(distance_metric, "<=>")
            param = sa.cast(sa.bindparam("qv", qv, type_=Vector(dimensions)), Vector(dimensions))
            dist = KnowledgeChunk.embedding.op(op, return_type=sa.Float)(param)
            rows = self.s.execute(
                sa.select(KnowledgeChunk, dist.label("d"))
                .where(*conds, *model_filter)
                .order_by(dist)
                .limit(limit)
            ).all()
            out: list[tuple[KnowledgeChunk, float]] = []
            for ch, d in rows:
                d_val = float(d)
                sim = 1.0 - d_val if distance_metric == "cosine" else (-d_val if distance_metric == "inner_product" else 1.0 / (1.0 + d_val))
                out.append((ch, sim))
            return out

        chunks = list(self.s.scalars(sa.select(KnowledgeChunk).where(*conds, *model_filter)).all())
        if not chunks:
            return []
        valid_chunks = [c for c in chunks if c.embedding and len(c.embedding) == len(qv)]
        if not valid_chunks:
            return []
        mat = np.asarray([c.embedding for c in valid_chunks], dtype=np.float64)
        q_arr = np.asarray(qv, dtype=np.float64)
        if distance_metric == "l2":
            dists = np.linalg.norm(mat - q_arr, axis=1)
            sims = 1.0 / (1.0 + dists)
        else:
            sims = mat @ q_arr
        order = np.argsort(-sims)[:limit]
        return [(valid_chunks[i], float(sims[i])) for i in order]

    def _lexical_search(
        self,
        query: str,
        language: str,
        conds: list,
        limit: int,
    ) -> list[tuple[KnowledgeChunk, float]]:
        if self.is_pg:
            cfg = "'english'::regconfig" if language == "en" else "'simple'::regconfig"
            doc_sql = f"to_tsvector({cfg}, coalesce(title, '') || ' ' || content)"
            doc = sa.literal_column(doc_sql)
            tsq = sa.func.websearch_to_tsquery(sa.literal_column(cfg), query)
            or_q = sa.func.to_tsquery(
                sa.literal_column(cfg),
                sa.func.replace(sa.cast(tsq, sa.Text), " & ", " | "),
            )
            rank = sa.func.ts_rank_cd(doc, or_q)
            rows = self.s.execute(
                sa.select(KnowledgeChunk, rank.label("r"))
                .where(*conds, doc.op("@@")(or_q))
                .order_by(rank.desc())
                .limit(limit)
            ).all()
            if rows:
                return [(r[0], float(r[1])) for r in rows]
            # Fallback to trigram similarity for Indic scripts / partial morphemes
            text_expr = sa.func.coalesce(KnowledgeChunk.title, "") + " " + KnowledgeChunk.content
            trgm_sim = sa.func.similarity(text_expr, query)
            trgm_rows = self.s.execute(
                sa.select(KnowledgeChunk, trgm_sim.label("sim"))
                .where(*conds, text_expr.op("%")(query))
                .order_by(trgm_sim.desc())
                .limit(limit)
            ).all()
            return [(r[0], float(r[1])) for r in trgm_rows]

        q_tokens = set(tokenize_multilingual(query, language=language))
        if not q_tokens:
            return []
        chunks = list(self.s.scalars(sa.select(KnowledgeChunk).where(*conds)).all())
        docs = [(c, Counter(tokenize_multilingual(f"{c.title} {c.content}", language=language))) for c in chunks]
        n = len(docs)
        df = Counter(t for _, tf in docs for t in q_tokens if t in tf)
        scored: list[tuple[KnowledgeChunk, float]] = []
        for c, tf in docs:
            score = sum(
                math.log(1.0 + (n - df[t] + 0.5) / (df[t] + 0.5)) * tf[t] / (tf[t] + 1.2)
                for t in q_tokens
                if t in tf
            )
            if score > 0:
                scored.append((c, score))
        scored.sort(key=lambda item: item[1], reverse=True)
        return scored[:limit]
