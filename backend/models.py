"""SQLite models for the validated seat inventory and temporary holds."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from backend.database import Base


class Seat(Base):
    __tablename__ = "seats"
    __table_args__ = (
        UniqueConstraint("row", "seat_number", name="uq_seat_row_number"),
        CheckConstraint("seat_number > 0", name="ck_seat_positive_number"),
        CheckConstraint("price >= 0", name="ck_seat_nonnegative_price"),
        CheckConstraint(
            "status IN ('AVAILABLE', 'BROKEN', 'HOLD', 'SOLD')",
            name="ck_seat_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    row: Mapped[str] = mapped_column(String(1), nullable=False)
    seat_number: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    hold_id: Mapped[str | None] = mapped_column(
        ForeignKey("holds.id"), nullable=True, index=True
    )


class Hold(Base):
    __tablename__ = "holds"
    __table_args__ = (
        CheckConstraint("seat_count BETWEEN 1 AND 4", name="ck_hold_seat_count"),
        CheckConstraint(
            "status IN ('ACTIVE', 'CONFIRMED', 'CANCELLED', 'EXPIRED')",
            name="ck_hold_status",
        ),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    seat_count: Mapped[int] = mapped_column(Integer, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
