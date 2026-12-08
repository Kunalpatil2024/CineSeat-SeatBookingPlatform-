"""Non-mutating validation for the theatre seat-layout JSON document."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

EXPECTED_ROWS = ("A", "B", "C", "D")
EXPECTED_SEAT_COUNT = 8
VALID_STATUSES = frozenset({"AVAILABLE", "SOLD", "HOLD"})
_ROW_PATTERN = re.compile(r"^[A-Z]$")
_SEAT_ID_PATTERN = re.compile(r"^[A-Z][1-9][0-9]*$")


@dataclass(frozen=True)
class ValidationIssue:
    """A validation finding with a source path and a suggested resolution."""

    path: str
    code: str
    message: str
    resolution: str


@dataclass(frozen=True)
class SeatValidation:
    """Validation result for one source seat; source data is never rewritten."""

    path: str
    seat_id: object
    seat_number: object
    valid: bool
    bookable: bool
    issues: tuple[ValidationIssue, ...]


@dataclass(frozen=True)
class ValidationReport:
    """All findings and per-seat booking eligibility for a layout document."""

    issues: tuple[ValidationIssue, ...]
    seats: tuple[SeatValidation, ...]

    @property
    def is_valid(self) -> bool:
        return not self.issues


def _is_positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _price_issue(value: object, path: str, field: str) -> ValidationIssue | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return ValidationIssue(
            path=path,
            code="price.invalid_type",
            message=f"{field} must be a number, not {type(value).__name__}.",
            resolution=f"Set {field} to a finite, non-negative number in rupees.",
        )
    if isinstance(value, float) and not math.isfinite(value):
        return ValidationIssue(
            path=path,
            code="price.not_finite",
            message=f"{field} must be finite.",
            resolution=f"Replace {field} with a finite, non-negative number in rupees.",
        )
    if value < 0:
        return ValidationIssue(
            path=path,
            code="price.negative",
            message=f"{field} cannot be negative.",
            resolution=f"Set {field} to the intended non-negative price in rupees.",
        )
    return None


def validate_seat_data(
    data: object,
    *,
    expected_rows: Sequence[str] = EXPECTED_ROWS,
    expected_seat_count: int = EXPECTED_SEAT_COUNT,
) -> ValidationReport:
    """Validate a seat-layout document without modifying the input.

    Row and seat-count expectations are configurable so callers can validate
    another explicitly defined layout without weakening the default checks.
    """
    if not expected_rows or any(
        not isinstance(row, str) or not _ROW_PATTERN.fullmatch(row)
        for row in expected_rows
    ):
        raise ValueError("expected_rows must contain uppercase single-letter names")
    if len(set(expected_rows)) != len(expected_rows):
        raise ValueError("expected_rows must not contain duplicates")
    if not _is_positive_integer(expected_seat_count):
        raise ValueError("expected_seat_count must be a positive integer")

    issues: list[ValidationIssue] = []
    seat_results: list[SeatValidation] = []

    def add_issue(path: str, code: str, message: str, resolution: str) -> ValidationIssue:
        issue = ValidationIssue(path, code, message, resolution)
        issues.append(issue)
        return issue

    if not isinstance(data, Mapping):
        add_issue(
            "$",
            "document.invalid_type",
            "The document root must be a JSON object.",
            "Provide an object containing a rows array.",
        )
        return ValidationReport(tuple(issues), ())

    rows = data.get("rows")
    if not isinstance(rows, list):
        add_issue(
            "$.rows",
            "rows.invalid_type",
            "rows must be an array.",
            "Provide the theatre rows as an array of row objects.",
        )
        return ValidationReport(tuple(issues), ())

    expected_row_set = set(expected_rows)
    seen_rows: dict[str, list[str]] = defaultdict(list)
    present_expected_rows: set[str] = set()
    id_occurrences: dict[str, list[int]] = defaultdict(list)
    pending_seats: list[dict[str, object]] = []

    for row_index, row_data in enumerate(rows):
        row_path = f"$.rows[{row_index}]"
        if not isinstance(row_data, Mapping):
            add_issue(
                row_path,
                "row.invalid_type",
                "Each row must be an object.",
                "Replace this entry with a row object containing row, basePrice, seatCount, and seats.",
            )
            continue

        row_name = row_data.get("row")
        row_name_valid = isinstance(row_name, str) and bool(
            _ROW_PATTERN.fullmatch(row_name)
        )
        row_issues: list[ValidationIssue] = []
        if not row_name_valid:
            row_issues.append(
                add_issue(
                    f"{row_path}.row",
                    "row.name.invalid",
                    "Row name must be one uppercase letter.",
                    "Use the canonical uppercase row name from the expected layout.",
                )
            )
        else:
            seen_rows[row_name].append(row_path)
            if row_name in expected_row_set:
                present_expected_rows.add(row_name)
            else:
                row_issues.append(
                    add_issue(
                        f"{row_path}.row",
                        "row.unexpected",
                        f"Row {row_name} is not in the expected layout.",
                        f"Confirm whether row {row_name} belongs in the layout; add it to the explicit expectations or correct the source row.",
                    )
                )

        base_price = row_data.get("basePrice")
        if "basePrice" not in row_data:
            row_issues.append(
                add_issue(
                    f"{row_path}.basePrice",
                    "price.missing",
                    "Row basePrice is required when a seat has no price override.",
                    "Add the row's base price in rupees, or confirm and consistently adopt another price field and unit.",
                )
            )
        else:
            price_issue = _price_issue(
                base_price, f"{row_path}.basePrice", "basePrice"
            )
            if price_issue is not None:
                issues.append(price_issue)
                row_issues.append(price_issue)

        seat_data_list = row_data.get("seats")
        if not isinstance(seat_data_list, list):
            row_issues.append(
                add_issue(
                    f"{row_path}.seats",
                    "seats.invalid_type",
                    "seats must be an array.",
                    "Provide the seats in this row as an array.",
                )
            )
            seat_data_list = []

        declared_count = row_data.get("seatCount")
        if not _is_positive_integer(declared_count):
            row_issues.append(
                add_issue(
                    f"{row_path}.seatCount",
                    "row.seat_count.invalid",
                    "seatCount must be a positive integer.",
                    "Set seatCount to the intended positive integer count.",
                )
            )
        elif declared_count != expected_seat_count:
            row_issues.append(
                add_issue(
                    f"{row_path}.seatCount",
                    "row.seat_count.unexpected",
                    f"Expected {expected_seat_count} seats for this row, got {declared_count}.",
                    "Confirm the theatre layout; correct the count or explicitly configure the expected count.",
                )
            )

        if len(seat_data_list) != expected_seat_count:
            row_issues.append(
                add_issue(
                    f"{row_path}.seats",
                    "row.seats.unexpected_count",
                    f"Expected {expected_seat_count} seat records, got {len(seat_data_list)}.",
                    "Restore missing records or remove confirmed extras in the source after verifying the intended layout.",
                )
            )
        if _is_positive_integer(declared_count) and declared_count != len(seat_data_list):
            row_issues.append(
                add_issue(
                    f"{row_path}.seatCount",
                    "row.seat_count.mismatch",
                    f"seatCount is {declared_count}, but the seats array contains {len(seat_data_list)} records.",
                    "Reconcile the declared count with the verified seat records.",
                )
            )

        seats_by_number: dict[int, list[str]] = defaultdict(list)
        for seat_index, seat_data in enumerate(seat_data_list):
            seat_path = f"{row_path}.seats[{seat_index}]"
            seat_issues: list[ValidationIssue] = []
            if not isinstance(seat_data, Mapping):
                seat_issues.append(
                    add_issue(
                        seat_path,
                        "seat.invalid_type",
                        "Each seat must be an object.",
                        "Replace this entry with an object containing id, seat, and status.",
                    )
                )
                pending_seats.append(
                    {
                        "path": seat_path,
                        "id": None,
                        "number": None,
                        "status": None,
                        "row_valid": not row_issues,
                        "issues": seat_issues,
                    }
                )
                continue

            seat_id = seat_data.get("id")
            if "id" not in seat_data or seat_id is None:
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.id",
                        "seat.id.missing",
                        "Seat ID is missing.",
                        "Assign a unique ID matching the row and seat number, such as A1.",
                    )
                )
            elif not isinstance(seat_id, str) or not _SEAT_ID_PATTERN.fullmatch(seat_id):
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.id",
                        "seat.id.malformed",
                        "Seat ID must be an uppercase row letter immediately followed by a positive seat number.",
                        "Use the canonical ID format without spaces or punctuation, such as A1.",
                    )
                )
                if isinstance(seat_id, str):
                    id_occurrences[seat_id].append(len(pending_seats))
            else:
                id_occurrences[seat_id].append(len(pending_seats))

            seat_number = seat_data.get("seat")
            if not _is_positive_integer(seat_number):
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.seat",
                        "seat.number.invalid",
                        "Seat number must be a positive integer.",
                        "Set seat to its positive integer position in the row.",
                    )
                )
            else:
                seats_by_number[seat_number].append(seat_path)
                if seat_number > expected_seat_count:
                    seat_issues.append(
                        add_issue(
                            f"{seat_path}.seat",
                            "seat.number.unexpected",
                            f"Seat number {seat_number} exceeds the expected range 1–{expected_seat_count}.",
                            "Confirm the intended layout and correct the seat number or explicit expected count.",
                        )
                    )

            if (
                isinstance(seat_id, str)
                and _SEAT_ID_PATTERN.fullmatch(seat_id)
                and row_name_valid
                and _is_positive_integer(seat_number)
                and seat_id != f"{row_name}{seat_number}"
            ):
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.id",
                        "seat.id.mismatch",
                        f"Seat ID {seat_id} does not match row {row_name} and seat number {seat_number}.",
                        f"Correct the ID or row/seat fields so they identify the same seat.",
                    )
                )

            if "price" in seat_data:
                price_issue = _price_issue(
                    seat_data["price"], f"{seat_path}.price", "price"
                )
                if price_issue is not None:
                    seat_issues.append(price_issue)
                    issues.append(price_issue)
            elif _price_issue(base_price, f"{row_path}.basePrice", "basePrice"):
                seat_issues.append(
                    ValidationIssue(
                        path=f"{row_path}.basePrice",
                        code="price.unusable_base",
                        message="This seat has no valid price override and its row basePrice is invalid.",
                        resolution="Provide a valid non-negative row basePrice or a valid seat-level price.",
                    )
                )

            status = seat_data.get("status")
            if not isinstance(status, str) or status not in VALID_STATUSES:
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.status",
                        "seat.status.invalid",
                        f"Status must be one of {', '.join(sorted(VALID_STATUSES))}.",
                        "Set status to an allowed uppercase value after confirming the seat's actual state.",
                    )
                )

            pending_seats.append(
                {
                    "path": seat_path,
                    "id": seat_id,
                    "number": seat_number,
                    "status": status,
                    "row_valid": not row_issues,
                    "issues": seat_issues,
                }
            )

        for number, paths in seats_by_number.items():
            if len(paths) > 1:
                for duplicate_path in paths:
                    duplicate_issue = add_issue(
                        f"{duplicate_path}.seat",
                        "seat.number.duplicate",
                        f"Seat number {number} occurs more than once in row {row_name}.",
                        "Keep one verified seat record for this row and number; resolve duplicates in the source deliberately.",
                    )
                    for pending in pending_seats:
                        if pending["path"] == duplicate_path:
                            pending["issues"].append(duplicate_issue)

        present_numbers = set(seats_by_number)
        missing_numbers = sorted(
            set(range(1, expected_seat_count + 1)) - present_numbers
        )
        for missing_number in missing_numbers:
            add_issue(
                f"{row_path}.seats",
                "seat.number.missing",
                f"Row {row_name} has no valid seat record numbered {missing_number}.",
                "Restore or correctly number the missing seat after checking the original layout.",
            )

    for row_name, paths in seen_rows.items():
        if len(paths) > 1:
            for row_path in paths:
                add_issue(
                    f"{row_path}.row",
                    "row.name.duplicate",
                    f"Row name {row_name} is declared more than once.",
                    "Merge or rename duplicate row declarations after confirming the intended layout.",
                )
                for pending in pending_seats:
                    if pending["path"].startswith(f"{row_path}."):
                        pending["row_valid"] = False

    for row_name in expected_rows:
        if row_name not in present_expected_rows:
            add_issue(
                "$.rows",
                "row.missing",
                f"Expected row {row_name} is missing.",
                f"Restore row {row_name} if it belongs in the theatre layout, or update the explicit expected rows.",
            )

    for seat_id, positions in id_occurrences.items():
        if len(positions) > 1:
            for position in positions:
                pending = pending_seats[position]
                duplicate_issue = add_issue(
                    f"{pending['path']}.id",
                    "seat.id.duplicate",
                    f"Seat ID {seat_id!r} occurs more than once in the document.",
                    "Assign each physical seat a unique canonical ID; verify all affected records before changing source data.",
                )
                pending["issues"].append(duplicate_issue)

    for pending in pending_seats:
        seat_issues = pending["issues"]
        row_valid = bool(pending["row_valid"])
        valid = not seat_issues and row_valid
        bookable = (
            valid
            and pending["status"] == "AVAILABLE"
        )
        seat_results.append(
            SeatValidation(
                path=pending["path"],
                seat_id=pending["id"],
                seat_number=pending["number"],
                valid=valid,
                bookable=bookable,
                issues=tuple(seat_issues),
            )
        )

    return ValidationReport(tuple(issues), tuple(seat_results))
