from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import settings

_args = {"check_same_thread": False} if settings.database_url.startswith("sqlite") else {}
engine = create_engine(settings.database_url, connect_args=({**_args, "timeout": 30} if _args else _args), pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


if settings.database_url.startswith("sqlite"):
    @event.listens_for(engine, "connect")
    def _sqlite_pragmas(conn, _):
        cur = conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")      # readers and one writer no longer block each other
        cur.execute("PRAGMA busy_timeout=30000")    # wait up to 30s for a lock instead of failing
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.close()


class Base(DeclarativeBase):
    pass


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def prepare_schema():
    """create_all plus the pgvector extension, the embedding column and an HNSW index.
    Use Alembic migrations for real deployments."""
    from sqlalchemy import inspect, text
    with engine.begin() as c:
        if engine.dialect.name == "postgresql":
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(engine)
    cols = {x["name"] for x in inspect(engine).get_columns("opportunities")}
    with engine.begin() as c:
        if "embedding" not in cols:
            kind = f"vector({settings.embedding_dim})" if engine.dialect.name == "postgresql" else "JSON"
            c.execute(text(f"ALTER TABLE opportunities ADD COLUMN embedding {kind}"))
        if engine.dialect.name == "postgresql":
            c.execute(text("CREATE INDEX IF NOT EXISTS opportunities_embedding_hnsw "
                           "ON opportunities USING hnsw (embedding vector_cosine_ops)"))
