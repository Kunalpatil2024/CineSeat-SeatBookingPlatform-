"""SQLite engine, ORM base, and session factory configuration."""

from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = "sqlite:///./cineseat.db"

engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    """Base class for SQLAlchemy models."""


def get_db() -> Iterator[Session]:
    """Provide one database session per request."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def create_tables(target_engine: Engine = engine) -> None:
    """Create the registered model tables on the provided SQLite engine."""
    import backend.models  # Register model metadata before creating tables.

    Base.metadata.create_all(bind=target_engine)
