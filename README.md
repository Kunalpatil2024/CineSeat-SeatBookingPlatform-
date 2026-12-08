<<<<<<< HEAD
# CineSeat-SeatBookingPlatform-
Theatre Seat Booking System
=======
# CineSeat

CineSeat is a theatre seat booking application scaffolded with FastAPI, SQLite,
SQLAlchemy, HTML, CSS, JavaScript, and pytest. The project is intentionally
limited to its initial structure; booking and seat-hold business rules are not
implemented yet.

## Project layout

### Backend

- `backend/main.py` creates the FastAPI application and mounts the API router.
- `backend/database.py` configures the SQLite engine, SQLAlchemy model base,
  and session factory.
- `backend/models.py` is the location for SQLAlchemy model definitions.
- `backend/routes.py` is the API route registration point.
- `backend/seat_service.py` is reserved for seat-related application logic.
- `backend/hold_service.py` is reserved for seat-hold application logic.
- `backend/validation.py` is reserved for shared request and domain validation.
- `backend/seats.json` is an empty placeholder for seat-layout data; its schema
  and contents have not been assumed.

### Frontend

- `frontend/index.html` provides the initial application page.
- `frontend/style.css` contains the starting page styles.
- `frontend/app.js` is the entry point for future browser-side interaction.

### Supporting files and directories

- `tests/` is reserved for pytest tests as behavior is introduced.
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

Run tests with:

```powershell
python -m pytest
```
>>>>>>> f89d5f5 (Add seat data validation and issue detection)
