"""FastAPI application entry point."""

from fastapi import FastAPI

from backend.database import SessionLocal, create_tables
from backend.hold_service import seed_seats
from backend.routes import router

app = FastAPI(title="CineSeat")
app.include_router(router)


@app.on_event("startup")
def initialize_seat_database() -> None:
    create_tables()
    with SessionLocal() as session:
        seed_seats(session)
