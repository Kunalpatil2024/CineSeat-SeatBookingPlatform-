"""Safe access to seats that have passed layout and field validation."""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from backend.validation import (
    EXPECTED_ROWS,
    EXPECTED_SEAT_COUNT,
    ValidationReport,
    validate_seat_data,
)

SEATS_PATH = Path(__file__).with_name("seats.json")
_LOGGER = logging.getLogger(__name__)


class SeatUnavailableError(LookupError):
    """Raised when a requested seat is missing, invalid, or not available."""


@dataclass(frozen=True)
class ValidatedSeat:
    seat_id: str
    row: str
    seat_number: int
    price: Decimal
    status: str


def load_seat_layout(
    path: Path = SEATS_PATH,
    *,
    expected_rows: tuple[str, ...] = EXPECTED_ROWS,
    expected_seat_count: int = EXPECTED_SEAT_COUNT,
) -> ValidationReport:
    """Read the original layout and validate it without modifying the file."""
    try:
        source_text = path.read_text(encoding="utf-8")
    except OSError:
        _LOGGER.exception("Unable to read seat layout at %s", path)
        raise

    try:
        source_data = json.loads(source_text)
    except json.JSONDecodeError:
        _LOGGER.exception("Seat layout at %s is not valid JSON", path)
        raise

    return validate_seat_data(
        source_data,
        expected_rows=expected_rows,
        expected_seat_count=expected_seat_count,
    )


def get_bookable_seat(
    seat_id: object,
    *,
    data: object | None = None,
    expected_rows: tuple[str, ...] = EXPECTED_ROWS,
    expected_seat_count: int = EXPECTED_SEAT_COUNT,
) -> ValidatedSeat:
    """Return one verified available seat or reject the request.

    Supplying ``data`` is intended for callers that already loaded a layout
    and for tests; it is validated on every call.
    """
    if not isinstance(seat_id, str):
        raise SeatUnavailableError("Seat is unavailable.")

    seat = next(
        (
            seat
            for seat in get_valid_seats(
                data=data,
                expected_rows=expected_rows,
                expected_seat_count=expected_seat_count,
            )
            if seat.seat_id == seat_id and seat.status == "AVAILABLE"
        ),
        None,
    )
    if seat is None:
        raise SeatUnavailableError("Seat is unavailable.")
    return seat


def get_valid_seats(
    *,
    data: object | None = None,
    expected_rows: tuple[str, ...] = EXPECTED_ROWS,
    expected_seat_count: int = EXPECTED_SEAT_COUNT,
) -> tuple[ValidatedSeat, ...]:
    """Return sanitized valid seats, including SOLD and held seats."""
    report = (
        load_seat_layout(
            expected_rows=expected_rows,
            expected_seat_count=expected_seat_count,
        )
        if data is None
        else validate_seat_data(
            data,
            expected_rows=expected_rows,
            expected_seat_count=expected_seat_count,
        )
    )
    validated: list[ValidatedSeat] = []
    for seat in report.seats:
        if (
            not seat.valid
            or not isinstance(seat.seat_id, str)
            or not isinstance(seat.row, str)
            or not isinstance(seat.seat_number, int)
            or not isinstance(seat.normalized_price, Decimal)
            or not isinstance(seat.normalized_status, str)
            or seat.normalized_status not in {"AVAILABLE", "BROKEN", "SOLD", "HOLD"}
        ):
            continue
        validated.append(
            ValidatedSeat(
                seat_id=seat.seat_id,
                row=seat.row,
                seat_number=seat.seat_number,
                price=seat.normalized_price,
                status=seat.normalized_status,
            )
        )
    return tuple(validated)
