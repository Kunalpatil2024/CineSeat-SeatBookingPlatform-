# Technical decisions

- **FastAPI serves the browser client and REST API together.** The client is
  plain HTML, CSS, and JavaScript and uses same-origin requests; this keeps the
  local demo simple without a separate frontend build or server.
- **SQLite and SQLAlchemy persist inventory and holds.** The database is
  created at startup and valid source records are seeded only if the seats
  table is empty. Existing bookings are not overwritten from the JSON source
  on later startups.
- **Source data is validated rather than silently repaired.** Accepted price
  and status formats may be normalized in memory, but malformed/conflicting
  records are not bookable. `BROKEN` is a valid, unavailable seat status.
  Validation logs issues and does not mutate `backend/seats.json`; see
  [DATA_ISSUES.md](DATA_ISSUES.md).
- **A hold is a persisted, temporary reservation, not a booking.** An active
  hold links one to four seats to a UUID hold record and expires after 120
  seconds. Confirmation marks seats sold; cancellation and expiration release
  them. Expiration is processed on API operations rather than by a background
  worker.
- **Seat claims use a conditional update in a transaction.** Only seats still
  in `AVAILABLE` state can be claimed, and a partial claim is rolled back.
  This ensures competing requests for the same seat cannot both succeed.
- **Newly isolated seats are rejected.** A requested hold cannot create a
  newly lonely available seat in its affected row; a pre-existing lonely seat
  does not prevent an unrelated hold. The complete affected row must also be
  present and consistent.
- **The demo uses `X-User-Id` for hold ownership.** The browser persists a
  generated identifier in local storage, and the API checks it when changing
  a hold. This identifies a caller for the demo; it is not user authentication
  and must not be treated as production authentication.

The application currently has no payment flow or separate authentication
system. These are not implied by the seat confirmation behavior.
