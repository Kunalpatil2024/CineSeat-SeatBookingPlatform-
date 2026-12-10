# Seat data validation

The default `backend/seats.json` now validates against the configured layout:
rows A-D with seats 1-8 in each row. The validator reports no issues, and all
32 canonical seat IDs are loaded. The file is preserved as the source inventory
and is not rewritten automatically.

## Corrections made

- Removed the duplicate A3 record and removed A5's negative price override so
  it uses row A's valid base price.
- Corrected B4's seat number to an integer and corrected the final row B
  record from conflicting C2/seat 2 to B8/seat 8.
- Kept B6's source status `BROKEN`; it is now an accepted, visible,
  unavailable status and cannot be held.
- Removed the duplicate C4 record, retaining the canonical first record.
  Changed C5 from a source hold whose `holdExpiresAt` was already past to
  `AVAILABLE`; source hold timestamps are not imported as active database
  holds.
- Corrected row D's malformed IDs to match its row and seat numbers and
  removed seat 9, which is outside the configured layout.
- Removed row E because the configured theatre layout is rows A-D only.

The sample inventory currently contains 29 available seats, two sold seats
(A7 and B8), and one broken seat (B6). Changing these statuses or prices for a
real theatre should be based on verified venue data.

## Database initialization

At startup, the application inserts validated seat IDs that are missing from
SQLite. It does not overwrite existing seat states or delete existing rows, so
prior bookings remain intact. SQLite databases with the earlier seat-status
constraint are migrated to allow `BROKEN`.

The API and frontend treat `BROKEN` as unavailable. Only `AVAILABLE` seats can
be held; `HOLD` and `SOLD` retain their existing booking meanings.
