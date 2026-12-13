"""PostgreSQL and Redis connection management."""

from collections.abc import Generator
from functools import lru_cache

import redis
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.db.models import Base


def _normalize_database_url(url: str) -> str:
    """Ensure standard postgresql:// URLs route to the installed psycopg2 driver."""
    if url.startswith("postgres://"):
        return "postgresql+psycopg2://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg2://" + url[len("postgresql://") :]
    return url


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """Create and cache the SQLAlchemy engine using DATABASE_URL."""
    settings = get_settings()
    return create_engine(_normalize_database_url(settings.database_url), pool_pre_ping=True)


@lru_cache(maxsize=1)
def get_session_factory() -> sessionmaker[Session]:
    """Create and cache the SQLAlchemy session factory."""
    return sessionmaker(autocommit=False, autoflush=False, bind=get_engine())


@lru_cache(maxsize=1)
def get_redis_client() -> redis.Redis:
    """Create and cache the Redis client using REDIS_URL."""
    settings = get_settings()
    return redis.Redis.from_url(settings.redis_url, decode_responses=True)


def init_db() -> None:
    """Create database tables and ensure Phase 2/Phase 4 columns exist."""
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "ALTER TABLE audit_logs "
                "ADD COLUMN IF NOT EXISTS simulation_status VARCHAR(16) NOT NULL DEFAULT 'SKIPPED'"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE audit_logs "
                "ADD COLUMN IF NOT EXISTS simulation_summary JSON"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE audit_logs "
                "ALTER COLUMN decision TYPE VARCHAR(32)"
            )
        )
        conn.execute(
            text(
                "ALTER TABLE agent_policies "
                "ADD COLUMN IF NOT EXISTS hitl_threshold_usd NUMERIC(18, 6)"
            )
        )


def get_db() -> Generator[Session, None, None]:
    """Yield a PostgreSQL database session and close it after the request."""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def get_redis() -> redis.Redis:
    """Return the shared Redis client."""
    return get_redis_client()
