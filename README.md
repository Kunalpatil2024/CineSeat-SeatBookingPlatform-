# CineSeat

CineSeat is a theatre seat-selection and booking demo. Its FastAPI backend
serves a small HTML/CSS/JavaScript client, validates the source seat layout,
persists inventory and temporary holds in SQLite, and supports hold,
confirmation, cancellation, and expiration.

## Features

- Four-row, eight-seat layout (rows A-D) populated from `backend/seats.json`.
- Validation of seat IDs, row/seat coordinates, prices, and statuses; invalid
  source records are excluded from the persisted inventory.
- Broken seats remain visible as unavailable inventory and cannot be held.
- Live seat availability, selection totals, and prevention of newly isolated
  available seats when a hold is requested.
- Holds of 1-4 seats for 120 seconds, with confirmation, cancellation, and
  automatic release when expiration is processed.
- Transactional seat claiming to prevent two requests from holding the same
  available seat.
- Persistent SQLite inventory; confirmed bookings survive application restarts.

## Technology

- Python, FastAPI, Uvicorn, SQLAlchemy, and SQLite
- Plain HTML, CSS, and JavaScript
- pytest and HTTPX for automated tests

Direct Python dependencies are listed in `requirements.txt`.

## Project layout

- `backend/main.py`: application setup, static frontend mount, and startup
  database initialization.
- `backend/routes.py`: REST endpoints and request validation.
- `backend/database.py`, `backend/models.py`: SQLite configuration and ORM
  schema.
- `backend/validation.py`, `backend/seat_service.py`: source layout validation
  and safe seat access.
- `backend/hold_service.py`: transactional holds, expiration, confirmation,
  cancellation, and lonely-seat checks.
- `backend/seats.json`: original source layout. It is not rewritten by
  validation; see [DATA_ISSUES.md](DATA_ISSUES.md).
- `frontend/`: browser interface and styles.
- `tests/`: API, validation, expiration, lonely-seat, and concurrency tests.
- [DECISIONS.md](DECISIONS.md): implementation decisions.
- [AI_USAGE.md](AI_USAGE.md): disclosure of AI assistance.

## Install and run

From the project root, create and activate a virtual environment, install
dependencies, and run the API:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

Open `http://127.0.0.1:8000` for the frontend or
`http://127.0.0.1:8000/docs` for interactive API documentation. The FastAPI
application serves the frontend and API from the same origin. On startup it
creates the database tables and adds validated seat IDs missing from the
source-backed inventory without overwriting existing seat states or deleting
records. The default database is `cineseat.db` in the project working
directory. Existing SQLite databases are migrated to accept the `BROKEN` seat
status.

Run the automated tests from the project root:

```powershell
python -m pytest
```

## API

All endpoints require an `X-User-Id` header containing a non-empty value of at
most 255 characters. The browser generates an ID and keeps it in local
storage. This header identifies the hold owner; it is not an authentication
mechanism.

### `GET /seats`

Returns validated persisted seats, ordered by row and seat number. This request
also processes expired holds.

```http
GET /seats
X-User-Id: web-example
```

```json
{
  "seats": [
    {"id": "B1", "row": "B", "seat": 1, "price": 400.0, "status": "AVAILABLE"}
  ]
}
```

Seat statuses are `AVAILABLE`, `BROKEN`, `HOLD`, or `SOLD`. `BROKEN` seats are
known inventory but are not bookable.

### `POST /holds`

Creates a hold and returns HTTP 201. The body must contain only `seatIds`, with
1-4 unique seat IDs in canonical uppercase form such as `B1`. IDs must be
available in the database, and all requested seats must pass the affected-row
integrity and lonely-seat checks.

```http
POST /holds
X-User-Id: web-example
Content-Type: application/json

{"seatIds": ["B1", "B2"]}
```

```json
{"holdId": "8b6f558a-58b6-4b79-bf68-f3db46d429b3", "expiresAt": "2026-12-10T05:00:00Z"}
```

### `POST /holds/{holdId}/confirm`

Confirms the caller's active, unexpired hold and changes its seats to `SOLD`.
Returns HTTP 200 with `{"holdId": "...", "status": "CONFIRMED"}`.

### `DELETE /holds/{holdId}`

Cancels the caller's active hold and releases its seats to `AVAILABLE`.
Returns HTTP 204 with no response body. Deleting a hold already cancelled by
the same caller also returns 204.

### Common errors

Errors use FastAPI's `detail` object with a machine-readable `code` and
human-readable `message`.

| HTTP | Meaning |
| --- | --- |
| 400 | Missing/invalid user ID, malformed body or IDs, invalid seat count, incomplete row, or a request that would create a lonely seat. |
| 403 | The hold belongs to another user. |
| 404 | The hold ID is not found. |
| 409 | A seat is missing or unavailable, the hold is no longer active, or its seats cannot be changed. |
| 410 | The hold has expired. |

## Database schema

SQLAlchemy creates two tables in SQLite:

- **`seats`**: `id` primary key; `row`; `seat_number`; `price` (`Numeric`,
rupees); `status`; and nullable `hold_id` referencing `holds.id`. The
  row/seat coordinate is unique. Seat number must be positive, price
non-negative, and status one of `AVAILABLE`, `BROKEN`, `HOLD`, or `SOLD`.
- **`holds`**: UUID `id` primary key; `user_id`; `status`; `seat_count` (1-4);
  and `expires_at`. Hold statuses are `ACTIVE`, `CONFIRMED`, `CANCELLED`, or
  `EXPIRED`.

The database is the source of current availability after initial seeding.
New validated seat IDs in `backend/seats.json` are added on startup, while
existing seat states and records are preserved. The frontend calls relative
API paths from the same FastAPI origin, so a separate API base URL and CORS
configuration are not required for the bundled client.

## Booking, expiration, and concurrency

1. The browser retrieves `/seats`, lets the user select up to four available
   seats, and refreshes availability every 2.5 seconds.
2. `POST /holds` validates the request and affected row, creates an `ACTIVE`
   hold, and conditionally changes each requested seat from `AVAILABLE` to
   `HOLD` in one transaction. If any seat cannot be claimed or a new lonely
   seat would result, the transaction is rejected and no partial hold remains.
3. Confirmation changes the held seats to `SOLD` and the hold to `CONFIRMED`.
   Cancellation changes the hold to `CANCELLED` and releases the seats.
4. A hold expires 120 seconds after creation. Expiration is evaluated in UTC
   and processed during seat listing, hold creation, confirmation, and
   cancellation; there is no separate background expiration worker. Expired
   holds become `EXPIRED` and their held seats are released. Confirmation
   after expiry is rejected.
5. Concurrent requests claim only rows still marked `AVAILABLE`. The
   transaction that cannot claim all requested seats rolls back and returns
   HTTP 409. Requests for distinct seats may both succeed.

The source dataset contains validation issues that affect which seats can be
seeded and held. See [DATA_ISSUES.md](DATA_ISSUES.md) before relying on its
inventory.
