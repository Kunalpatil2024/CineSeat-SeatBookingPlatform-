"""Transactional seat hold and booking operations."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.models import Hold, Seat
from backend.seat_service import get_valid_seats
from backend.validation import EXPECTED_ROWS, EXPECTED_SEAT_COUNT

HOLD_DURATION = timedelta(seconds=120)
_SEAT_ID_PATTERN = re.compile(r"^[A-Z][1-9][0-9]*$")
_TAKEN_STATUSES = frozenset({"BROKEN", "HOLD", "SOLD", "HELD", "BOOKED"})


class HoldServiceError(Exception):
    def __init__(self, status_code: int, code: str, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


@dataclass(frozen=True)
class CreatedHold:
    hold_id: str
    expires_at: datetime


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def seed_seats(session: Session) -> None:
    """Add validated source seats that are missing from the database."""
    existing_ids = set(session.scalars(select(Seat.id)))
    session.rollback()

    for seat in get_valid_seats():
        if seat.seat_id in existing_ids:
            continue
        session.add(
            Seat(
                id=seat.seat_id,
                row=seat.row,
                seat_number=seat.seat_number,
                price=seat.price,
                status=seat.status,
            )
        )
    session.commit()


def expire_stale_holds(session: Session, now: datetime | None = None) -> None:
    """Release every active hold whose 120-second window has elapsed."""
    current_time = _as_utc(now) if now is not None else utc_now()
    with session.begin():
        session.execute(
            update(Hold)
            .where(
                Hold.status == "ACTIVE",
                Hold.expires_at <= current_time,
            )
            .values(status="EXPIRED")
        )
        expired_ids = list(
            session.scalars(
                select(Hold.id).where(
                    Hold.status == "EXPIRED",
                    Hold.expires_at <= current_time,
                )
            )
        )
        if expired_ids:
            session.execute(
                update(Seat)
                .where(Seat.hold_id.in_(expired_ids), Seat.status == "HOLD")
                .values(status="AVAILABLE", hold_id=None)
            )


def list_seats(session: Session) -> list[Seat]:
    expire_stale_holds(session)
    return list(
        session.scalars(select(Seat).order_by(Seat.row, Seat.seat_number))
    )


def create_hold(
    session: Session,
    user_id: str,
    seat_ids: list[str],
    *,
    now: datetime | None = None,
) -> CreatedHold:
    if not seat_ids or len(seat_ids) > 4:
        raise HoldServiceError(
            400,
            "invalid_seat_count",
            "A hold must contain between 1 and 4 seats.",
        )
    if any(
        not isinstance(seat_id, str) or not _SEAT_ID_PATTERN.fullmatch(seat_id)
        for seat_id in seat_ids
    ):
        raise HoldServiceError(
            400,
            "invalid_seat_id",
            "Each seat ID must be an uppercase row letter followed by a positive number.",
        )
    if len(set(seat_ids)) != len(seat_ids):
        raise HoldServiceError(
            400, "duplicate_seat_id", "A seat can appear only once in a hold."
        )

    requested_time = _as_utc(now) if now is not None else None
    expire_stale_holds(session, requested_time)
    current_time = requested_time or utc_now()
    expires_at = current_time + HOLD_DURATION

    hold_id = str(uuid.uuid4())
    with session.begin():
        session.add(
            Hold(
                id=hold_id,
                user_id=user_id,
                status="ACTIVE",
                seat_count=len(seat_ids),
                expires_at=expires_at,
            )
        )
        session.flush()
        result = session.execute(
            update(Seat)
            .where(Seat.id.in_(seat_ids), Seat.status == "AVAILABLE")
            .values(status="HOLD", hold_id=hold_id)
        )
        if result.rowcount != len(seat_ids):
            raise HoldServiceError(
                409,
                "seats_unavailable",
                "One or more requested seats are missing or unavailable.",
            )

        requested_rows = {seat_id[0] for seat_id in seat_ids}
        for row_name in requested_rows:
            row_seats = list(
                session.scalars(
                    select(Seat)
                    .where(Seat.row == row_name)
                    .order_by(Seat.seat_number)
                )
            )
            expected_numbers = set(range(1, EXPECTED_SEAT_COUNT + 1))
            if (
                row_name not in EXPECTED_ROWS
                or {seat.seat_number for seat in row_seats} != expected_numbers
                or any(
                    seat.id != f"{row_name}{seat.seat_number}"
                    or seat.status not in {"AVAILABLE", *_TAKEN_STATUSES}
                    for seat in row_seats
                )
            ):
                raise HoldServiceError(
                    400,
                    "incomplete_row",
                    f"Cannot hold seats because row {row_name} is incomplete or invalid.",
                )

            after_statuses = {
                seat.seat_number: seat.status for seat in row_seats
            }
            before_statuses = {
                seat.seat_number: (
                    "AVAILABLE" if seat.hold_id == hold_id else seat.status
                )
                for seat in row_seats
            }
            previously_lonely = _lonely_seat_numbers(before_statuses)
            now_lonely = _lonely_seat_numbers(after_statuses)
            newly_lonely = sorted(now_lonely - previously_lonely)
            if newly_lonely:
                seat_names = ", ".join(
                    f"{row_name}{seat_number}" for seat_number in newly_lonely
                )
                raise HoldServiceError(
                    400,
                    "lonely_seat_created",
                    f"This hold would create lonely seat(s): {seat_names}.",
                )

    return CreatedHold(hold_id=hold_id, expires_at=expires_at)


def confirm_hold(
    session: Session,
    hold_id: str,
    user_id: str,
    *,
    now: datetime | None = None,
) -> None:
    requested_time = _as_utc(now) if now is not None else None
    expire_stale_holds(session, requested_time)
    expired_during_confirmation = False

    with session.begin():
        _lock_hold_for_update(session, hold_id)
        hold = session.scalar(select(Hold).where(Hold.id == hold_id))
        if hold is None:
            raise HoldServiceError(404, "hold_not_found", "Hold was not found.")
        if hold.user_id != user_id:
            raise HoldServiceError(
                403, "hold_forbidden", "This hold belongs to another user."
            )
        if hold.status == "EXPIRED":
            raise HoldServiceError(410, "hold_expired", "This hold has expired.")
        if hold.status != "ACTIVE":
            raise HoldServiceError(
                409, "hold_not_active", "This hold is no longer active."
            )

        decision_time = requested_time or utc_now()
        if _as_utc(hold.expires_at) <= decision_time:
            _release_hold_seats(session, hold.id, "AVAILABLE")
            hold.status = "EXPIRED"
            expired_during_confirmation = True
        else:
            result = session.execute(
                update(Seat)
                .where(Seat.hold_id == hold.id, Seat.status == "HOLD")
                .values(status="SOLD", hold_id=None)
            )
            if result.rowcount != hold.seat_count:
                raise HoldServiceError(
                    409,
                    "hold_seats_unavailable",
                    "The seats for this hold are no longer available.",
                )
            hold.status = "CONFIRMED"

    if expired_during_confirmation:
        raise HoldServiceError(410, "hold_expired", "This hold has expired.")


def cancel_hold(
    session: Session,
    hold_id: str,
    user_id: str,
    *,
    now: datetime | None = None,
) -> None:
    requested_time = _as_utc(now) if now is not None else None
    expire_stale_holds(session, requested_time)
    expired_during_cancellation = False

    with session.begin():
        _lock_hold_for_update(session, hold_id)
        hold = session.scalar(select(Hold).where(Hold.id == hold_id))
        if hold is None:
            raise HoldServiceError(404, "hold_not_found", "Hold was not found.")
        if hold.user_id != user_id:
            raise HoldServiceError(
                403, "hold_forbidden", "This hold belongs to another user."
            )
        if hold.status == "EXPIRED":
            raise HoldServiceError(410, "hold_expired", "This hold has expired.")
        if hold.status == "CANCELLED":
            return
        if hold.status != "ACTIVE":
            raise HoldServiceError(
                409,
                "hold_not_active",
                "A confirmed booking cannot be cancelled as a hold.",
            )

        decision_time = requested_time or utc_now()
        if _as_utc(hold.expires_at) <= decision_time:
            _release_hold_seats(session, hold.id, "AVAILABLE")
            hold.status = "EXPIRED"
            expired_during_cancellation = True
        else:
            released_count = _release_hold_seats(session, hold.id, "AVAILABLE")
            if released_count != hold.seat_count:
                raise HoldServiceError(
                    409,
                    "hold_seats_unavailable",
                    "The seats for this hold are no longer held.",
                )
            hold.status = "CANCELLED"

    if expired_during_cancellation:
        raise HoldServiceError(410, "hold_expired", "This hold has expired.")


def _release_hold_seats(session: Session, hold_id: str, status: str) -> int:
    result = session.execute(
        update(Seat)
        .where(Seat.hold_id == hold_id, Seat.status == "HOLD")
        .values(status=status, hold_id=None)
    )
    return result.rowcount or 0


def _lock_hold_for_update(session: Session, hold_id: str) -> None:
    session.execute(
        update(Hold)
        .where(Hold.id == hold_id, Hold.status == "ACTIVE")
        .values(status=Hold.status)
        .execution_options(synchronize_session=False)
    )


def _lonely_seat_numbers(statuses: dict[int, str]) -> set[int]:
    lonely: set[int] = set()
    for seat_number, status in statuses.items():
        if status != "AVAILABLE":
            continue
        left_taken = (
            seat_number > 1
            and statuses[seat_number - 1] in _TAKEN_STATUSES
        )
        right_taken = (
            seat_number < EXPECTED_SEAT_COUNT
            and statuses[seat_number + 1] in _TAKEN_STATUSES
        )
        if (
            (seat_number == 1 and right_taken)
            or (
                seat_number == EXPECTED_SEAT_COUNT
                and left_taken
            )
            or (
                1 < seat_number < EXPECTED_SEAT_COUNT
                and left_taken
                and right_taken
            )
        ):
            lonely.add(seat_number)
    return lonely
