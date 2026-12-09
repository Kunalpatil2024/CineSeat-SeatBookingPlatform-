# Seat data validation findings

The original `backend/seats.json` is preserved byte-for-byte. Validation uses
the expected layout of rows A-D with seats 1-8 in each row. It found 32
actionable issue instances; each is logged with its source path and resolution.
Invalid records and every record in a row with an unexpected record count are
not bookable.

## Findings and resolutions

- **Row A has 9 records instead of 8** (`rows[0]`), despite `seatCount: 8`.
  Reconcile the extra record after checking the original layout; the declared
  and actual counts must agree. Seat 3 is duplicated by `A3` and `a3`; the
  lowercase ID is malformed and both records share the same row/seat number.
  Verify the physical seat and retain only one uniquely identified record.
- **Row B has invalid seat numbering and conflicting identifiers.** The
  `seat` value for `B4` is the string `"4"` rather than a positive integer;
  no valid seat 4 is present. The final row record has ID `C2` and seat number
  2, so it conflicts with B2 by position and with C2 by ID, and its ID does
  not match row B. Confirm the physical seat and correct all fields together.
  The row is also missing a valid seat 8; restore it only after confirming the
  source layout.
- **Row B6 has status `BROKEN`.** This is not a supported status. Verify the
  seat's actual condition and set an allowed status; do not make it bookable
  until verified.
- **Row A5 has a negative price of -500.** Confirm the intended non-negative
  price in rupees before correcting it.
- **Row C has 9 records instead of 8** (`rows[2]`), while `seatCount` is 8.
  Reconcile the record count with the physical layout. C4 appears twice with
  the same ID and row/seat number; verify which record represents the physical
  seat before resolving the duplicate.
- **Row D has 9 records instead of 8** (`rows[3]`), while `seatCount` is 8.
  Reconcile the record count with the physical layout. Seat 9 is outside the
  expected range; confirm whether it is an erroneous extra or whether the
  documented layout should intentionally change. The IDs `D-1` and `" D3 "`
  are malformed, and seat 6 has a null ID; assign canonical IDs only after
  verifying the seats.
- **Row E is unexpected** (`rows[4]`) and declares/contains only 2 seats
  instead of the expected 8. Confirm whether row E is part of the actual
  theatre. If not, remove it only through a deliberate source-data update; if
  it is, update the verified layout expectations and complete its records.
- **Row B is missing valid seat numbers 4 and 8.** Correct/restore the records
  only after checking the physical layout; invalid entries are not treated as
  proof that those seats exist.

## Safe normalizations

These source values are valid alternate formats and are normalized only in
memory; the JSON file is not rewritten:

- Row A's `A2.price` value `"₹550"` becomes `550` rupees.
- Row B's `basePrice` string `"400"` becomes `400` rupees.
- Row B's lowercase `sold` status becomes `SOLD`.
- Row D's `basePricePaise: 20000` becomes `200` rupees.

All other status values must normalize to `AVAILABLE`, `SOLD`, or `HOLD`.
Negative, null, malformed, or ambiguous prices are rejected. No source values
have been repaired automatically; confirm intended physical seating and pricing
before applying any data correction.
