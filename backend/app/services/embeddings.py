"""Sentence-Transformers embeddings stored in pgvector (PostgreSQL) or JSON (SQLite)."""
import logging

import numpy as np

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..models import Opportunity

log = logging.getLogger("gofetch.embeddings")
_embedder = None
_tried = False
_error: str | None = None


class STEmbedder:
    def __init__(self, name: str):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(name)

    def encode(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, batch_size=32, show_progress_bar=False).tolist()


def get_embedder():
    """Returns the embedder, or None when disabled or unavailable (ranking then falls back to TF-IDF)."""
    global _embedder, _tried, _error
    if _embedder is None and not _tried and settings.embeddings_enabled:
        _tried = True
        try:
            _embedder = STEmbedder(settings.embedding_model)
            log.info("embedding model loaded: %s", settings.embedding_model)
        except Exception as exc:
            _error = str(exc)[:300]
            log.warning("embeddings unavailable, using TF-IDF fallback: %s", exc)
    return _embedder


def set_embedder(e):          # tests and custom models
    global _embedder, _tried
    _embedder, _tried = e, e is None


def opp_text(o: Opportunity) -> str:
    return f"{o.title}. {o.company}. Skills: {', '.join(o.skills or [])}. {(o.description or '')[:700]}"


def embed_opportunities(db: Session, opps: list[Opportunity]) -> int:
    e = get_embedder()
    if not e or not opps:
        return 0
    try:
        for o, v in zip(opps, e.encode([opp_text(o) for o in opps])):
            o.embedding = v
        db.commit()
        return len(opps)
    except Exception as exc:   # never fail a sync because embedding failed
        log.warning("embedding batch failed: %s", exc)
        db.rollback()
        return 0


def backfill(db: Session, batch: int = 64) -> int:
    n = 0
    while True:
        rows = db.scalars(select(Opportunity).where(Opportunity.embedding.is_(None)).limit(batch)).all()
        done = embed_opportunities(db, rows)
        if not done:
            return n
        n += done


def nearest_ids(db: Session, vec: list[float], limit: int = 300) -> list[int]:
    """Candidate retrieval. pgvector HNSW index on PostgreSQL; Python cosine on SQLite."""
    if engine.dialect.name == "postgresql":
        rows = db.execute(text("SELECT id FROM opportunities WHERE status = 'open' AND embedding IS NOT NULL "
                               "ORDER BY embedding <=> CAST(:v AS vector) LIMIT :n"),
                          {"v": "[" + ",".join(f"{x:.6f}" for x in vec) + "]", "n": limit})
        return [r[0] for r in rows]
    rows = db.execute(select(Opportunity.id, Opportunity.embedding).where(
        Opportunity.status == "open", Opportunity.embedding.is_not(None))).all()
    if not rows:
        return []
    m = np.asarray([r[1] for r in rows], dtype=np.float32)
    q = np.asarray(vec, dtype=np.float32)
    sims = (m @ q) / np.maximum(np.linalg.norm(m, axis=1) * np.linalg.norm(q), 1e-9)
    return [rows[i][0] for i in np.argsort(-sims)[:limit]]


def status() -> dict:
    if not settings.embeddings_enabled:
        return {"state": "disabled", "ranking": "keyword (TF-IDF)"}
    if _embedder is not None:
        return {"state": "loaded", "ranking": "sentence embeddings"}
    return {"state": "unavailable" if _tried else "not loaded yet", "ranking": "keyword (TF-IDF) fallback", "error": _error}
