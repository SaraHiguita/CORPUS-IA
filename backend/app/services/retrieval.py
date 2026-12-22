"""Permission-aware search over document fragments.

Access rules are applied inside the same SQL query that ranks results, so a fragment the
user cannot see is never retrieved, ranked, or sent to the model.
"""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import desc, select
from sqlalchemy.dialects.mysql import match
from sqlalchemy.orm import Session

from app.models import Document, DocumentChunk
from app.services.documents import CLASSIFICATION_ORDER, access_filter
from app.services.organizations import ActorCtx

MAX_QUERY_CHARS = 500


@dataclass
class Hit:
    chunk_id: int
    document_id: str
    title: str
    page: int | None
    text: str
    classification: str
    score: float


def allowed_classifications(max_classification: str) -> list[str]:
    # "restringido" is never allowed, whatever the setting says.
    top = min(CLASSIFICATION_ORDER.index(max_classification), CLASSIFICATION_ORDER.index("confidencial"))
    return list(CLASSIFICATION_ORDER[: top + 1])


def search(db: Session, ctx: ActorCtx, department_id: str | None, query: str, *, limit: int,
           max_classification: str | None) -> list[Hit]:
    """``max_classification=None`` is only for the user's own on-screen search (nothing leaves the platform)."""
    query = " ".join(query.split())[:MAX_QUERY_CHARS]
    if not query:
        return []
    classes = list(CLASSIFICATION_ORDER) if max_classification is None else allowed_classifications(max_classification)
    score = match(DocumentChunk.text, against=query).in_natural_language_mode()
    stmt = (
        select(DocumentChunk, Document, score.label("score"))
        .join(Document, DocumentChunk.document_id == Document.id)
        .where(DocumentChunk.organization_id == ctx.org_id,
               access_filter(ctx, department_id),
               Document.status == "ready",
               Document.classification.in_(classes),
               score > 0)
        .order_by(desc("score"))
        .limit(limit)
    )
    return [Hit(chunk_id=c.id, document_id=d.id, title=d.title, page=c.page, text=c.text,
                classification=d.classification, score=float(s)) for c, d, s in db.execute(stmt)]
