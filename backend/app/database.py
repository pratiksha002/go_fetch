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
    insp = inspect(engine)
    with engine.begin() as c:
        for table in Base.metadata.sorted_tables:      # add columns introduced after a database was first created
            have = {x["name"] for x in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                if col.name == "embedding" and engine.dialect.name == "postgresql":
                    kind = f"vector({settings.embedding_dim})"
                else:
                    kind = col.type.compile(dialect=engine.dialect)
                default = ""
                if col.server_default is not None:
                    arg = col.server_default.arg
                    sql = arg if isinstance(arg, str) else getattr(arg, "text", None) or str(arg.compile(dialect=engine.dialect))
                    default = f" DEFAULT '{sql}'" if isinstance(arg, str) else f" DEFAULT {sql}"
                c.execute(text(f'ALTER TABLE {table.name} ADD COLUMN {col.name} {kind}{default}'))
    with engine.begin() as c:
        if engine.dialect.name == "postgresql":
            c.execute(text("CREATE INDEX IF NOT EXISTS opportunities_embedding_hnsw "
                           "ON opportunities USING hnsw (embedding vector_cosine_ops)"))
    from sqlalchemy import select, update
    from sqlalchemy.orm import Session
    from .models import Opportunity
    from .services.normalize import norm_company
    with Session(engine) as db:
        rows = db.execute(select(Opportunity.id, Opportunity.company).where(Opportunity.company_norm.is_(None))).all()
        for i in range(0, len(rows), 500):
            for oid, comp in rows[i:i + 500]:
                db.execute(update(Opportunity).where(Opportunity.id == oid).values(company_norm=norm_company(comp or "")))
            db.commit()
