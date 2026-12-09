# CineSeat-SeatBookingPlatform-
Theatre Seat Booking System
# CineSeat

CineSeat is a theatre seat booking application built with FastAPI, SQLite,
SQLAlchemy, HTML, CSS, JavaScript, and pytest. The API validates the original
seat layout, maintains its valid inventory in SQLite, and supports temporary
holds, confirmation, and cancellation.

## Project layout

### Backend

- `backend/main.py` creates the FastAPI application and mounts the API router.
- `backend/database.py` configures the SQLite engine, SQLAlchemy model base,
  and session factory.
- `backend/models.py` defines the persisted seat and hold records.
- `backend/routes.py` exposes the seat and hold REST APIs.
- `backend/seat_service.py` loads the original seat layout and rejects seats
  that are missing, invalid, or not available before returning bookable seat
  details.
- `backend/hold_service.py` transactionally creates, expires, confirms, and
  cancels seat holds.
- `backend/validation.py` validates seat identifiers, layout, prices, and
  statuses without modifying the source dataset; every finding is logged.
- `backend/seats.json` is the original seat-layout dataset. See
  [DATA_ISSUES.md](DATA_ISSUES.md) for detected issues and resolutions.

### Frontend

- `frontend/index.html` provides the initial application page.
- `frontend/style.css` contains the starting page styles.
- `frontend/app.js` is the entry point for future browser-side interaction.

### Supporting files and directories

- `tests/` contains pytest coverage for seat validation and the REST APIs.
- `scripts/` is reserved for small project-support scripts when needed.
- `README.md` documents the project structure and local run instructions.
- `DECISIONS.md` records initial architecture decisions.
- `DATA_ISSUES.md` tracks unresolved data questions and assumptions.
- `AI_USAGE.md` records AI assistance used for this scaffold.
- `requirements.txt` lists the direct Python dependencies.
- `.gitignore` excludes local environments, caches, and generated database files.

## Setup and run

From the project root, install dependencies and start the API:

```powershell
python -m pip install -r requirements.txt
python -m uvicorn backend.main:app --reload
```

The API is available at `http://127.0.0.1:8000`; interactive API documentation
is available at `http://127.0.0.1:8000/docs`. The frontend is a static starting
page and is not yet wired to the API.

Every API request requires an `X-User-Id` header.

| Method | Path | Behavior |
| --- | --- | --- |
| `GET` | `/seats` | Returns validated seats and their current database states. |
| `POST` | `/holds` | Creates a hold for 1-4 available `seatIds`, expiring in 120 seconds. |
| `POST` | `/holds/{holdId}/confirm` | Confirms the caller's active hold and marks its seats sold. |
| `DELETE` | `/holds/{holdId}` | Cancels the caller's active hold and returns HTTP 204. |

On first startup, only seats that pass source-data validation are seeded into an
empty SQLite database. Well-formed but unknown or unavailable seat IDs receive
HTTP 409; malformed requests or IDs receive HTTP 400. Hold ownership
violations receive HTTP 403, and expired holds receive HTTP 410.

Hold creation validates the complete affected row before committing any seat
changes. A request is rejected if its simulated holds would create a newly
lonely available seat; a lonely seat that already existed does not block an
unrelated request. Expiration is checked in UTC on each operation, and expired
seats are released transactionally.

Run tests with:

```powershell
python -m pytest
```
