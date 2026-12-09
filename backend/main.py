"""FastAPI application entry point."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.database import SessionLocal, create_tables
from backend.hold_service import seed_seats
from backend.routes import router

app = FastAPI(title="CineSeat")
app.include_router(router)
app.mount(
    "/",
    StaticFiles(
        directory=Path(__file__).resolve().parent.parent / "frontend",
        html=True,
    ),
    name="frontend",
)


@app.on_event("startup")
def initialize_seat_database() -> None:
    create_tables()
    with SessionLocal() as session:
        seed_seats(session)
