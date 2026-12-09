"""Sentence-Transformers embeddings stored in pgvector (PostgreSQL) or JSON (SQLite)."""
import logging
import math

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..config import settings
from ..database import engine
from ..models import Opportunity

log = logging.getLogger("gofetch.embeddings")
_embedder = None
_tried = False


class STEmbedder:
    def __init__(self, name: str):
        from sentence_transformers import SentenceTransformer
        self.model = SentenceTransformer(name)

    def encode(self, texts: list[str]) -> list[list[float]]:
        return self.model.encode(texts, normalize_embeddings=True, batch_size=32).tolist()


def get_embedder():
    """Returns the embedder, or None when disabled or unavailable (ranking then falls back to TF-IDF)."""
    global _embedder, _tried
    if _embedder is None and not _tried and settings.embeddings_enabled:
        _tried = True
        try:
            _embedder = STEmbedder(settings.embedding_model)
            log.info("embedding model loaded: %s", settings.embedding_model)
        except Exception as exc:
            log.warning("embeddings unavailable, using TF-IDF fallback: %s", exc)
    return _embedder


def set_embedder(e):          # tests and custom models
    global _embedder, _tried
    _embedder, _tried = e, e is None


def opp_text(o: Opportunity) -> str:
    return f"{o.title}. {o.company}. Skills: {', '.join(o.skills or [])}. {(o.description or '')[:1500]}"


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


def cosine(a, b) -> float:
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def nearest_ids(db: Session, vec: list[float], limit: int = 300) -> list[int]:
    """Candidate retrieval. pgvector HNSW index on PostgreSQL; Python cosine on SQLite."""
    if engine.dialect.name == "postgresql":
        rows = db.execute(text("SELECT id FROM opportunities WHERE status = 'open' AND embedding IS NOT NULL "
                               "ORDER BY embedding <=> CAST(:v AS vector) LIMIT :n"),
                          {"v": "[" + ",".join(f"{x:.6f}" for x in vec) + "]", "n": limit})
        return [r[0] for r in rows]
    rows = db.execute(select(Opportunity.id, Opportunity.embedding).where(
        Opportunity.status == "open", Opportunity.embedding.is_not(None))).all()
    return [i for i, _ in sorted(rows, key=lambda r: -cosine(vec, r[1]))[:limit]]
