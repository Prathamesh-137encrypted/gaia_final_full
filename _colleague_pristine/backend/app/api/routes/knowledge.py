"""Farm knowledge notes, document ingestion, and hybrid vector + lexical search routes."""

from __future__ import annotations

from datetime import datetime
from io import BytesIO

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.deps import get_container, get_current_user, get_db, require_farm_membership
from app.api.schemas.diagnoses import NoteCreateIn
from app.container import Container
from app.domain.auth import AuthenticatedUser
from app.infrastructure.database.models import FarmDocument
from app.infrastructure.database.repositories import PlotRepository
from app.knowledge import HybridSearchService, KnowledgeStore

router = APIRouter(prefix="/farms/{farm_id}/knowledge", tags=["knowledge"])

MAX_DOC_BYTES = 10 * 1024 * 1024


def _extract_doc_text(filename: str, data: bytes) -> str:
    low = filename.lower()
    if low.endswith(".pdf"):
        from pypdf import PdfReader

        try:
            reader = PdfReader(BytesIO(data))
            return "\n\n".join(page.extract_text() or "" for page in reader.pages)
        except Exception as exc:
            raise HTTPException(422, f"Unable to extract text from PDF: {exc}") from exc
    if low.endswith((".txt", ".md", ".csv", ".markdown")):
        return data.decode("utf-8", errors="replace")
    raise HTTPException(415, "Supported document types: .pdf, .txt, .md, .csv")


@router.get("")
def list_knowledge_chunks(
    farm_id: str,
    plot_id: str | None = Query(default=None),
    source_type: str | None = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    store = KnowledgeStore(session, container.embedder)
    chunks = store.list_chunks(
        farm_id=farm_id,
        plot_id=plot_id,
        source_type=source_type,
        limit=limit,
        offset=offset,
    )
    return {
        "stats": store.stats(farm_id=farm_id),
        "items": [
            {
                "id": c.id,
                "farm_id": c.farm_id,
                "plot_id": c.plot_id,
                "source_type": c.source_type,
                "source_id": c.source_id,
                "chunk_index": c.chunk_index,
                "title": c.title,
                "content": c.content,
                "language": c.language,
                "embedding_status": c.embedding_status,
                "embedding_model": c.embedding_model,
                "embedding_version": c.embedding_version,
                "time_start": c.time_start.isoformat() if c.time_start else None,
                "time_end": c.time_end.isoformat() if c.time_end else None,
                "metadata": c.meta,
            }
            for c in chunks
        ],
    }


@router.get("/search")
def hybrid_search_knowledge(
    farm_id: str,
    q: str = Query(..., min_length=1, max_length=500),
    language: str = Query(default="en", pattern=r"^(en|mr|hi|ta|kn)$"),
    plot_id: str | None = Query(default=None),
    source_type: list[str] | None = Query(default=None),
    time_start: datetime | None = Query(default=None),
    time_end: datetime | None = Query(default=None),
    k: int = Query(default=8, ge=1, le=30),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="viewer")
    resp = HybridSearchService(session, container.embedder).search(
        farm_id=farm_id,
        query=q,
        language=language,
        plot_id=plot_id,
        source_types=source_type,
        time_start=time_start,
        time_end=time_end,
        k=k,
    )
    return {
        "query": resp.query,
        "language": resp.language,
        "vector_used": resp.vector_used,
        "lexical_used": resp.lexical_used,
        "lexical_capability": resp.lexical_capability,
        "warnings": resp.warnings,
        "results": [hit.to_dict() for hit in resp.results],
    }


@router.post("/notes", status_code=201)
def create_farm_note(
    farm_id: str,
    body: NoteCreateIn,
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="operator")
    if body.plot_id and PlotRepository(session).get_for_farm(farm_id, body.plot_id) is None:
        raise HTTPException(400, f"Plot {body.plot_id!r} does not belong to farm {farm_id}.")
    doc = FarmDocument(
        farm_id=farm_id,
        plot_id=body.plot_id,
        user_id=current.user_id,
        kind="note",
        title=body.title.strip(),
        language=body.language,
        content=body.text.strip(),
    )
    session.add(doc)
    session.flush()
    chunk_ids = KnowledgeStore(session, container.embedder).index_document_text(
        farm_id=farm_id,
        plot_id=body.plot_id,
        source_type="farm_note",
        source_id=doc.id,
        title=doc.title,
        content=doc.content,
        language=body.language,
        meta={"document_id": doc.id, "kind": "note"},
    )
    doc.chunk_count = len(chunk_ids)
    session.commit()
    return {"id": doc.id, "chunk_ids": chunk_ids, "chunk_count": len(chunk_ids)}


@router.post("/documents", status_code=201)
async def upload_farm_document(
    farm_id: str,
    file: UploadFile = File(...),
    title: str | None = Form(default=None),
    plot_id: str | None = Form(default=None),
    language: str = Form(default="en"),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="operator")
    if plot_id and PlotRepository(session).get_for_farm(farm_id, plot_id) is None:
        raise HTTPException(400, f"Plot {plot_id!r} does not belong to farm {farm_id}.")
    data = await file.read(MAX_DOC_BYTES + 1)
    await file.close()
    if len(data) > MAX_DOC_BYTES:
        raise HTTPException(413, "Document exceeds 10 MB limit.")
    text = _extract_doc_text(file.filename or "upload.txt", data)
    if not text.strip():
        raise HTTPException(422, "No extractable text in document.")
    doc = FarmDocument(
        farm_id=farm_id,
        plot_id=plot_id,
        user_id=current.user_id,
        kind="document",
        title=(title or file.filename or "Farm Document").strip()[:200],
        filename=file.filename,
        language=language if language in {"en", "mr", "hi", "ta", "kn"} else "en",
        content=text,
    )
    session.add(doc)
    session.flush()
    chunk_ids = KnowledgeStore(session, container.embedder).index_document_text(
        farm_id=farm_id,
        plot_id=plot_id,
        source_type="document",
        source_id=doc.id,
        title=doc.title,
        content=doc.content,
        language=doc.language,
        meta={"document_id": doc.id, "kind": "document", "filename": doc.filename},
    )
    doc.chunk_count = len(chunk_ids)
    session.commit()
    return {"id": doc.id, "chunk_ids": chunk_ids, "chunk_count": len(chunk_ids), "characters": len(text)}


@router.post("/embed-pending")
def trigger_embedding_jobs(
    farm_id: str,
    batch_size: int = Query(default=32, ge=1, le=200),
    current: AuthenticatedUser = Depends(get_current_user),
    session: Session = Depends(get_db),
    container: Container = Depends(get_container),
) -> dict:
    require_farm_membership(farm_id=farm_id, user=current, session=session, min_role="operator")
    return container.embedding_jobs.process_batch(worker_id="manual-api", batch_size=batch_size)
