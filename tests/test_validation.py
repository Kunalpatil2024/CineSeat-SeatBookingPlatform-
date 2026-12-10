import copy
import json
import logging
from decimal import Decimal
from pathlib import Path

import pytest

from backend.seat_service import SeatUnavailableError, get_bookable_seat
from backend.validation import validate_seat_data

SEATS_PATH = Path(__file__).parents[1] / "backend" / "seats.json"


def test_source_data_is_valid_without_mutation_or_warnings(caplog):
    source_text = SEATS_PATH.read_text(encoding="utf-8")
    data = json.loads(source_text)
    original = copy.deepcopy(data)

    with caplog.at_level(logging.WARNING, logger="backend.validation"):
        report = validate_seat_data(data)

    assert data == original
    assert SEATS_PATH.read_text(encoding="utf-8") == source_text
    assert report.is_valid
    assert report.issues == ()
    assert not caplog.records
    assert len(report.seats) == 32
    assert all(seat.valid for seat in report.seats)
    assert sum(seat.bookable for seat in report.seats) == 29
    broken_seat = next(seat for seat in report.seats if seat.seat_id == "B6")
    assert broken_seat.normalized_status == "BROKEN"
    assert not broken_seat.bookable
    sold_seat = next(seat for seat in report.seats if seat.seat_id == "B8")
    assert sold_seat.normalized_status == "SOLD"
    assert not sold_seat.bookable


def test_valid_formats_are_normalized_without_mutating_source():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": "₹1,000.50",
                "seatCount": 2,
                "seats": [
                    {"id": "A1", "seat": 1, "status": " available "},
                    {
                        "id": "A2",
                        "seat": 2,
                        "status": "sold",
                        "price": "₹550",
                    },
                ],
            }
        ]
    }
    original = copy.deepcopy(data)

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=2
    )

    assert report.is_valid
    assert data == original
    assert [seat.normalized_price for seat in report.seats] == [
        Decimal("1000.50"),
        Decimal("550"),
    ]
    assert [seat.normalized_status for seat in report.seats] == [
        "AVAILABLE",
        "SOLD",
    ]
    assert [seat.bookable for seat in report.seats] == [True, False]


def test_duplicate_ids_and_row_seat_coordinates_make_all_conflicts_unbookable():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 2,
                "seats": [
                    {"id": "A1", "seat": 1, "status": "AVAILABLE"},
                    {"id": "A1", "seat": 1, "status": "AVAILABLE"},
                ],
            }
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=2
    )

    assert sum(issue.code == "seat.id.duplicate" for issue in report.issues) == 2
    assert sum(issue.code == "seat.number.duplicate" for issue in report.issues) == 2
    assert all(not seat.bookable for seat in report.seats)
    assert all(not seat.valid for seat in report.seats)


def test_duplicate_row_declarations_and_their_seats_are_unbookable():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 1,
                "seats": [{"id": "A1", "seat": 1, "status": "AVAILABLE"}],
            },
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 1,
                "seats": [{"id": "A1", "seat": 1, "status": "AVAILABLE"}],
            },
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=1
    )

    assert sum(issue.code == "row.name.duplicate" for issue in report.issues) == 2
    assert sum(issue.code == "seat.number.duplicate" for issue in report.issues) == 2
    assert all(not seat.bookable for seat in report.seats)


def test_invalid_and_null_values_are_reported_and_never_bookable():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": None,
                "seatCount": 2,
                "seats": [
                    {"id": None, "seat": None, "status": None},
                    {"id": "A2", "seat": 2, "status": "AVAILABLE", "price": None},
                ],
            }
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=2
    )

    assert all(not seat.bookable for seat in report.seats)
    assert {
        "price.invalid_type",
        "seat.id.missing",
        "seat.number.invalid",
        "seat.status.invalid",
        "price.unusable_base",
    } <= {issue.code for issue in report.issues}

    malformed_containers = validate_seat_data(
        {
            "rows": [
                None,
                {
                    "row": "A",
                    "basePrice": 500,
                    "seatCount": 1,
                    "seats": [None],
                },
            ]
        },
        expected_rows=("A",),
        expected_seat_count=1,
    )
    assert {
        "row.invalid_type",
        "seat.invalid_type",
    } <= {issue.code for issue in malformed_containers.issues}
    assert all(not seat.bookable for seat in malformed_containers.seats)
    assert "document.invalid_type" in {
        issue.code for issue in validate_seat_data(None).issues
    }


def test_service_returns_only_valid_available_seats_and_rejects_missing_seats():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 2,
                "seats": [
                    {"id": "A1", "seat": 1, "status": "available"},
                    {"id": "A2", "seat": 2, "status": "BROKEN"},
                ],
            }
        ]
    }

    seat = get_bookable_seat(
        "A1", data=data, expected_rows=("A",), expected_seat_count=2
    )
    assert seat.seat_id == "A1"
    assert seat.price == Decimal("500")
    assert seat.status == "AVAILABLE"

    with pytest.raises(SeatUnavailableError):
        get_bookable_seat(
            "A2", data=data, expected_rows=("A",), expected_seat_count=2
        )
    with pytest.raises(SeatUnavailableError):
        get_bookable_seat(
            "A3", data=data, expected_rows=("A",), expected_seat_count=2
        )
    with pytest.raises(SeatUnavailableError):
        get_bookable_seat(None, data=data)


def test_broken_seat_is_valid_inventory_but_not_bookable():
    report = validate_seat_data(
        {
            "rows": [
                {
                    "row": "A",
                    "basePrice": 500,
                    "seatCount": 2,
                    "seats": [
                        {"id": "A1", "seat": 1, "status": "AVAILABLE"},
                        {"id": "A2", "seat": 2, "status": "BROKEN"},
                    ],
                }
            ]
        },
        expected_rows=("A",),
        expected_seat_count=2,
    )

    assert report.is_valid
    assert [seat.bookable for seat in report.seats] == [True, False]


def test_seat_level_prices_allow_a_row_without_a_base_price():
    data = {
        "rows": [
            {
                "row": "A",
                "seatCount": 1,
                "seats": [
                    {
                        "id": "A1",
                        "seat": 1,
                        "status": "AVAILABLE",
                        "price": "₹550",
                    },
                ],
            }
        ]
    }

    seat = get_bookable_seat(
        "A1", data=data, expected_rows=("A",), expected_seat_count=1
    )

    assert seat.price == Decimal("550")


def test_invalid_expected_layout_configuration_is_rejected():
    with pytest.raises(ValueError, match="duplicates"):
        validate_seat_data({}, expected_rows=("A", "A"))
