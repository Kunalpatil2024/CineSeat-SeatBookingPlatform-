"""Non-mutating validation for the theatre seat-layout JSON document."""

from __future__ import annotations

import logging
import math
import re
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

EXPECTED_ROWS = ("A", "B", "C", "D")
EXPECTED_SEAT_COUNT = 8
VALID_STATUSES = frozenset({"AVAILABLE", "BROKEN", "SOLD", "HOLD"})
_ROW_PATTERN = re.compile(r"^[A-Z]$")
_SEAT_ID_PATTERN = re.compile(r"^[A-Z][1-9][0-9]*$")
_PRICE_PATTERN = re.compile(
    r"^(?:₹\s*)?(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,2})?$"
)
_LOGGER = logging.getLogger(__name__)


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
    row: object
    seat_id: object
    seat_number: object
    valid: bool
    bookable: bool
    normalized_price: Decimal | None
    normalized_status: str | None
    issues: tuple[ValidationIssue, ...]


@dataclass(frozen=True)
class ValidationReport:
    """All findings and per-seat booking eligibility for a layout document."""

    issues: tuple[ValidationIssue, ...]
    seats: tuple[SeatValidation, ...]

    @property
    def is_valid(self) -> bool:
        return not self.issues


@dataclass
class _PendingSeat:
    path: str
    row: object
    seat_id: object
    seat_number: object
    normalized_price: Decimal | None
    normalized_status: str | None
    row_valid: bool
    issues: list[ValidationIssue] = field(default_factory=list)


def _is_positive_integer(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _normalize_price(
    value: object, path: str, field_name: str, *, paise: bool = False
) -> tuple[Decimal | None, ValidationIssue | None]:
    if paise:
        if isinstance(value, bool) or not isinstance(value, int):
            return None, ValidationIssue(
                path,
                "price.invalid_type",
                f"{field_name} must be an integer number of paise.",
                f"Set {field_name} to a non-negative integer number of paise.",
            )
        if value < 0:
            return None, ValidationIssue(
                path,
                "price.negative",
                f"{field_name} cannot be negative.",
                f"Set {field_name} to the intended non-negative amount in paise.",
            )
        return Decimal(value) / Decimal(100), None

    if isinstance(value, bool):
        return None, ValidationIssue(
            path,
            "price.invalid_type",
            f"{field_name} must be a number or a rupee-formatted string.",
            f"Set {field_name} to a finite, non-negative amount in rupees.",
        )
    if isinstance(value, str):
        price_text = value.strip()
        if not _PRICE_PATTERN.fullmatch(price_text):
            return None, ValidationIssue(
                path,
                "price.invalid_format",
                f"{field_name} is not a valid rupee amount.",
                f"Use digits with an optional ₹ prefix, thousands separators, and up to two decimal places.",
            )
        price_text = price_text.removeprefix("₹").strip().replace(",", "")
        try:
            price = Decimal(price_text)
        except InvalidOperation:
            return None, ValidationIssue(
                path,
                "price.invalid_format",
                f"{field_name} is not a valid rupee amount.",
                f"Set {field_name} to a valid non-negative amount in rupees.",
            )
    elif isinstance(value, (int, float, Decimal)):
        if isinstance(value, float) and not math.isfinite(value):
            return None, ValidationIssue(
                path,
                "price.not_finite",
                f"{field_name} must be finite.",
                f"Replace {field_name} with a finite, non-negative number in rupees.",
            )
        try:
            price = Decimal(str(value))
        except InvalidOperation:
            return None, ValidationIssue(
                path,
                "price.invalid_format",
                f"{field_name} is not a valid rupee amount.",
                f"Set {field_name} to a valid non-negative amount in rupees.",
            )
    else:
        return None, ValidationIssue(
            path,
            "price.invalid_type",
            f"{field_name} must be a number or a rupee-formatted string, not {type(value).__name__}.",
            f"Set {field_name} to a finite, non-negative amount in rupees.",
        )

    if not price.is_finite():
        return None, ValidationIssue(
            path,
            "price.not_finite",
            f"{field_name} must be finite.",
            f"Replace {field_name} with a finite, non-negative number in rupees.",
        )
    if price < 0:
        return None, ValidationIssue(
            path,
            "price.negative",
            f"{field_name} cannot be negative.",
            f"Set {field_name} to the intended non-negative price in rupees.",
        )
    if price.as_tuple().exponent < -2:
        return None, ValidationIssue(
            path,
            "price.invalid_precision",
            f"{field_name} cannot have more than two decimal places.",
            f"Set {field_name} to an amount with at most two decimal places.",
        )
    return price, None


def validate_seat_data(
    data: object,
    *,
    expected_rows: Sequence[str] = EXPECTED_ROWS,
    expected_seat_count: int = EXPECTED_SEAT_COUNT,
) -> ValidationReport:
    """Validate a seat-layout document without modifying the input.

    Price strings and status casing/whitespace are normalized in the report.
    Invalid records are never marked bookable. Layout expectations can be
    configured for a separately verified theatre layout.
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
    pending_seats: list[_PendingSeat] = []

    def add_issue(
        path: str, code: str, message: str, resolution: str
    ) -> ValidationIssue:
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
        report = ValidationReport(tuple(issues), ())
        _log_issues(report)
        return report

    rows = data.get("rows")
    if not isinstance(rows, list):
        add_issue(
            "$.rows",
            "rows.invalid_type",
            "rows must be an array.",
            "Provide the theatre rows as an array of row objects.",
        )
        report = ValidationReport(tuple(issues), ())
        _log_issues(report)
        return report

    expected_row_set = set(expected_rows)
    row_occurrences: dict[str, list[str]] = defaultdict(list)
    present_expected_rows: set[str] = set()
    id_occurrences: dict[str, list[int]] = defaultdict(list)
    coordinate_occurrences: dict[tuple[str, int], list[int]] = defaultdict(list)
    present_numbers: dict[str, set[int]] = defaultdict(set)

    for row_index, row_data in enumerate(rows):
        row_path = f"$.rows[{row_index}]"
        if not isinstance(row_data, Mapping):
            add_issue(
                row_path,
                "row.invalid_type",
                "Each row must be an object.",
                "Replace this entry with a row object containing row, prices, seatCount, and seats.",
            )
            continue

        row_name = row_data.get("row")
        row_name_valid = isinstance(row_name, str) and bool(
            _ROW_PATTERN.fullmatch(row_name)
        )
        row_key = (
            row_name.strip().upper()
            if isinstance(row_name, str) and row_name.strip()
            else None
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
        if row_key is not None:
            row_occurrences[row_key].append(row_path)

        base_price: Decimal | None = None
        if "basePrice" in row_data and "basePricePaise" in row_data:
            row_issues.append(
                add_issue(
                    f"{row_path}.basePrice",
                    "price.ambiguous_base",
                    "Provide either basePrice in rupees or basePricePaise, not both.",
                    "Confirm the intended unit and keep only the corresponding base-price field.",
                )
            )
        elif "basePrice" in row_data:
            base_price, price_issue = _normalize_price(
                row_data["basePrice"], f"{row_path}.basePrice", "basePrice"
            )
            if price_issue is not None:
                issues.append(price_issue)
                row_issues.append(price_issue)
        elif "basePricePaise" in row_data:
            base_price, price_issue = _normalize_price(
                row_data["basePricePaise"],
                f"{row_path}.basePricePaise",
                "basePricePaise",
                paise=True,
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
                    _PendingSeat(
                        seat_path,
                        row_name,
                        None,
                        None,
                        None,
                        None,
                        not row_issues,
                        seat_issues,
                    )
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
            if isinstance(seat_id, str) and seat_id.strip():
                id_occurrences[seat_id.strip().upper()].append(len(pending_seats))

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
                if row_key is not None:
                    coordinate_occurrences[(row_key, seat_number)].append(
                        len(pending_seats)
                    )
                    if row_key in expected_row_set:
                        present_numbers[row_key].add(seat_number)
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
                        "Correct the ID or row/seat fields so they identify the same seat.",
                    )
                )

            normalized_price: Decimal | None = None
            if "price" in seat_data:
                normalized_price, price_issue = _normalize_price(
                    seat_data["price"], f"{seat_path}.price", "price"
                )
                if price_issue is not None:
                    issues.append(price_issue)
                    seat_issues.append(price_issue)
            else:
                normalized_price = base_price
                if normalized_price is None:
                    seat_issues.append(
                        add_issue(
                            f"{seat_path}.price",
                            "price.unusable_base",
                            "This seat has no valid price override and its row base price is invalid or missing.",
                            "Provide a valid row base price or a valid seat-level price.",
                        )
                    )

            raw_status = seat_data.get("status")
            normalized_status = (
                raw_status.strip().upper() if isinstance(raw_status, str) else None
            )
            if normalized_status not in VALID_STATUSES:
                normalized_status = None
                seat_issues.append(
                    add_issue(
                        f"{seat_path}.status",
                        "seat.status.invalid",
                        f"Status must be one of {', '.join(sorted(VALID_STATUSES))}.",
                        "Set status to an allowed value after confirming the seat's actual state.",
                    )
                )

            pending_seats.append(
                _PendingSeat(
                    seat_path,
                    row_name,
                    seat_id,
                    seat_number,
                    normalized_price,
                    normalized_status,
                    not row_issues,
                    seat_issues,
                )
            )

    for row_name, paths in row_occurrences.items():
        if len(paths) > 1:
            for row_path in paths:
                duplicate_issue = add_issue(
                    f"{row_path}.row",
                    "row.name.duplicate",
                    f"Row name {row_name} is declared more than once.",
                    "Merge or rename duplicate row declarations after confirming the intended layout.",
                )
                for pending in pending_seats:
                    if pending.path.startswith(f"{row_path}."):
                        pending.row_valid = False
                        pending.issues.append(duplicate_issue)

    for row_name in expected_rows:
        if row_name not in present_expected_rows:
            add_issue(
                "$.rows",
                "row.missing",
                f"Expected row {row_name} is missing.",
                f"Restore row {row_name} if it belongs in the theatre layout, or update the explicit expected rows.",
            )

        missing_numbers = sorted(
            set(range(1, expected_seat_count + 1)) - present_numbers[row_name]
        )
        for missing_number in missing_numbers:
            add_issue(
                "$.rows",
                "seat.number.missing",
                f"Row {row_name} has no valid seat record numbered {missing_number}.",
                "Restore or correctly number the missing seat after checking the original layout.",
            )

    for (row_name, seat_number), positions in coordinate_occurrences.items():
        if len(positions) > 1:
            for position in positions:
                pending = pending_seats[position]
                pending.issues.append(
                    add_issue(
                        f"{pending.path}.seat",
                        "seat.number.duplicate",
                        f"Seat number {seat_number} occurs more than once in row {row_name}.",
                        "Keep one verified seat record for this row and number; resolve duplicates in the source deliberately.",
                    )
                )

    for seat_id, positions in id_occurrences.items():
        if len(positions) > 1:
            for position in positions:
                pending = pending_seats[position]
                pending.issues.append(
                    add_issue(
                        f"{pending.path}.id",
                        "seat.id.duplicate",
                        f"Seat ID {seat_id!r} occurs more than once in the document (case/whitespace-insensitive).",
                        "Assign each physical seat a unique canonical ID; verify all affected records before changing source data.",
                    )
                )

    seat_results = tuple(
        SeatValidation(
            path=pending.path,
            row=pending.row,
            seat_id=pending.seat_id,
            seat_number=pending.seat_number,
            valid=not pending.issues and pending.row_valid,
            bookable=(
                not pending.issues
                and pending.row_valid
                and pending.normalized_status == "AVAILABLE"
                and pending.normalized_price is not None
            ),
            normalized_price=pending.normalized_price,
            normalized_status=pending.normalized_status,
            issues=tuple(pending.issues),
        )
        for pending in pending_seats
    )
    report = ValidationReport(tuple(issues), seat_results)
    _log_issues(report)
    return report


def _log_issues(report: ValidationReport) -> None:
    for issue in report.issues:
        _LOGGER.warning(
            "Seat data issue [%s] at %s: %s Resolution: %s",
            issue.code,
            issue.path,
            issue.message,
            issue.resolution,
        )
