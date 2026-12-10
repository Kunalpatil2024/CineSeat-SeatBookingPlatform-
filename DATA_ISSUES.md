# Seat data validation findings

The original `backend/seats.json` is left unchanged. Validation expects rows
A-D, with seats 1-8 in each row. Running the current validator reports 32
issue instances (including multiple reports for the same underlying conflict).
Invalid records are excluded; rows with an unexpected record count cannot be
held. Valid individual records from incomplete rows may still appear in the
seeded inventory, but a hold in that row is rejected until the row is complete
and consistent.

## Findings and recommended resolutions

- **Row A has 9 records instead of 8.** The declared count is 8. `A3` and
  `a3` claim the same position; the lowercase ID is malformed and duplicate
  detection treats it as the same ID. Verify the physical seat, retain one
  record, and reconcile the count. `A5` has price `-500`; confirm the intended
  non-negative rupee price before changing it.
- **Row B has conflicting and incomplete seat coordinates.** `B4` uses the
  string `"4"` instead of a positive integer. Its last record has ID `C2` and
  seat number 2, conflicting with `B2` by position and with row C's `C2` by
  ID. No valid seats numbered 4 or 8 are present. Verify the physical layout,
  correct or restore the records, and reconcile the IDs and positions.
  `B6` has unsupported status `BROKEN`; verify its condition and use a
  supported status only when its availability is known.
- **Row C has 9 records instead of 8.** `C4` is duplicated with the same ID
  and position. Verify which record represents the physical seat and reconcile
  the count. `C5` has status `HOLD` and a `holdExpiresAt` value in the source.
  The status itself is accepted, but C5 is currently excluded because of the
  row's structural validation failure. The importer does not read
  `holdExpiresAt` or create a corresponding hold record; if the row is
  corrected and C5 is imported as `HOLD`, it will have no expiring hold and
  remain unavailable. Before admitting the record, verify whether C5 should
  be available or sold and correct the source deliberately. This is an
  importer/data consistency issue, not one of the validator's 32 findings.
- **Row D has 9 records instead of 8.** Seat 9 is outside the expected range.
  `D-1` and `" D3 "` are malformed IDs, and seat 6 has a null ID. Confirm the
  actual layout and IDs, resolve seat 9, then reconcile the count.
- **Row E is unexpected and incomplete.** It contains 2 seats while the
  configured layout expects rows A-D with 8 seats per row. Verify whether E
  belongs in the theatre. If it does, update the explicitly configured layout
  and provide the complete verified inventory; otherwise remove it only as a
  deliberate source-data correction.

Do not infer missing seats or repair ambiguous records from the validation
output alone. Confirm physical seating and pricing, update the source data
deliberately, then validate again. The validator logs findings and does not
rewrite or automatically repair the source file.

## Accepted in-memory normalizations

These observed values are normalized for valid fields; normalization does not
override other errors on the record:

- Row A `A2.price` value `"₹550"` becomes 550 rupees.
- Row B `basePrice` string `"400"` becomes 400 rupees.
- Row B's lowercase `sold` status normalizes to `SOLD`, although its record is
  invalid because of its ID/position conflict.
- Row D `basePricePaise: 20000` becomes 200 rupees.

Prices must be finite and non-negative, and statuses must normalize to
`AVAILABLE`, `SOLD`, or `HOLD`. A valid price override can be used without a
row base price. No source values have been repaired automatically.
