"""SQLite engine, ORM base, and session factory configuration."""

from collections.abc import Iterator
import os

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./cineseat.db")

engine_options = {}
if DATABASE_URL.startswith("sqlite"):
    engine_options["connect_args"] = {"check_same_thread": False}
engine = create_engine(DATABASE_URL, **engine_options)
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
    if target_engine.dialect.name == "sqlite":
        _migrate_sqlite_seat_status(target_engine)


def _migrate_sqlite_seat_status(target_engine: Engine) -> None:
    with target_engine.connect() as connection:
        table_sql = connection.exec_driver_sql(
            "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'seats'"
        ).scalar_one_or_none()

    if table_sql is None or "BROKEN" in table_sql.upper():
        return

    with target_engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE seats_new (
                id VARCHAR(8) NOT NULL PRIMARY KEY,
                row VARCHAR(1) NOT NULL,
                seat_number INTEGER NOT NULL,
                price NUMERIC(10, 2) NOT NULL,
                status VARCHAR(16) NOT NULL,
                hold_id VARCHAR(36),
                CONSTRAINT uq_seat_row_number UNIQUE (row, seat_number),
                CONSTRAINT ck_seat_positive_number CHECK (seat_number > 0),
                CONSTRAINT ck_seat_nonnegative_price CHECK (price >= 0),
                CONSTRAINT ck_seat_status
                    CHECK (status IN ('AVAILABLE', 'BROKEN', 'HOLD', 'SOLD')),
                FOREIGN KEY (hold_id) REFERENCES holds (id)
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO seats_new (id, row, seat_number, price, status, hold_id)
            SELECT id, row, seat_number, price, status, hold_id FROM seats
            """
        )
        connection.exec_driver_sql("DROP TABLE seats")
        connection.exec_driver_sql("ALTER TABLE seats_new RENAME TO seats")
        connection.exec_driver_sql(
            "CREATE INDEX IF NOT EXISTS ix_seats_hold_id ON seats (hold_id)"
        )
