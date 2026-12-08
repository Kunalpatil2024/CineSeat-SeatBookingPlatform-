import copy
import json
from pathlib import Path

from backend.validation import validate_seat_data

SEATS_PATH = Path(__file__).parents[1] / "backend" / "seats.json"


def test_current_source_data_is_reported_without_mutation():
    source_text = SEATS_PATH.read_text(encoding="utf-8")
    data = json.loads(source_text)
    original = copy.deepcopy(data)

    report = validate_seat_data(data)

    assert data == original
    assert SEATS_PATH.read_text(encoding="utf-8") == source_text
    assert not report.is_valid
    assert any(issue.code == "seat.id.duplicate" for issue in report.issues)
    assert any(issue.code == "seat.id.missing" for issue in report.issues)
    assert any(issue.code == "seat.id.malformed" for issue in report.issues)
    assert any(issue.code == "row.unexpected" for issue in report.issues)
    assert any(issue.code == "seat.number.duplicate" for issue in report.issues)
    assert any(issue.code == "price.invalid_type" for issue in report.issues)
    assert any(issue.code == "price.negative" for issue in report.issues)
    assert any(issue.code == "seat.status.invalid" for issue in report.issues)
    assert any(issue.code == "row.seats.unexpected_count" for issue in report.issues)
    assert report.seats
    assert all(not seat.bookable for seat in report.seats)


def test_valid_available_seat_is_bookable_but_sold_seat_is_not():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 2,
                "seats": [
                    {"id": "A1", "seat": 1, "status": "AVAILABLE"},
                    {"id": "A2", "seat": 2, "status": "SOLD"},
                ],
            }
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=2
    )

    assert report.is_valid
    assert [seat.bookable for seat in report.seats] == [True, False]


def test_duplicate_ids_make_every_duplicate_non_bookable():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 2,
                "seats": [
                    {"id": "A1", "seat": 1, "status": "AVAILABLE"},
                    {"id": "A1", "seat": 2, "status": "AVAILABLE"},
                ],
            }
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=2
    )

    assert sum(issue.code == "seat.id.duplicate" for issue in report.issues) == 2
    assert all(not seat.bookable for seat in report.seats)
    assert all(not seat.valid for seat in report.seats)


def test_invalid_seat_fields_never_produce_a_bookable_seat():
    data = {
        "rows": [
            {
                "row": "A",
                "basePrice": 500,
                "seatCount": 1,
                "seats": [
                    {"id": "A1", "seat": "1", "status": "available"},
                ],
            }
        ]
    }

    report = validate_seat_data(
        data, expected_rows=("A",), expected_seat_count=1
    )

    assert not report.seats[0].valid
    assert not report.seats[0].bookable
    assert {issue.code for issue in report.issues} >= {
        "seat.number.invalid",
        "seat.status.invalid",
    }


def test_invalid_expected_layout_configuration_is_rejected():
    try:
        validate_seat_data({}, expected_rows=("A", "A"))
    except ValueError as error:
        assert "duplicates" in str(error)
    else:
        raise AssertionError("duplicate expected rows must be rejected")
