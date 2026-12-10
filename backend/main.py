"""FastAPI application entry point."""

from pathlib import Path
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.auth import get_auth_secret
from backend.database import SessionLocal, create_tables
from backend.hold_service import seed_seats
from backend.routes import router

app = FastAPI(title="CineSeat")
allowed_origins = [
    origin.strip()
    for origin in os.environ.get("CINESEAT_CORS_ORIGINS", "").split(",")
    if origin.strip()
]
if allowed_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )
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
    get_auth_secret()
    create_tables()
    with SessionLocal() as session:
        seed_seats(session)
