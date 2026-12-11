"""FastAPI application entry point."""

import os
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.types import ASGIApp

from backend.auth import get_auth_secret
from backend.database import SessionLocal, create_tables
from backend.hold_service import seed_seats
from backend.routes import router

def parse_cors_origins(configured_origins: str | None) -> list[str]:
    origins = [
        origin.strip()
        for origin in (configured_origins or "").split(",")
        if origin.strip()
    ]
    if "*" in origins:
        raise RuntimeError(
            "CINESEAT_CORS_ORIGINS must list exact origins; wildcards are not allowed."
        )
    return origins


def wrap_with_cors(application: ASGIApp, origins: list[str]) -> CORSMiddleware:
    if "*" in origins:
        raise RuntimeError(
            "CINESEAT_CORS_ORIGINS must list exact origins; wildcards are not allowed."
        )

    return CORSMiddleware(
    app=application,
    allow_origins=origins,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=[
        "Authorization",
        "Content-Type",
        "X-User-Id",
    ],
    allow_credentials=False,
)

allowed_origins = parse_cors_origins(os.environ.get("CINESEAT_CORS_ORIGINS"))
fastapi_app = FastAPI(title="CineSeat", debug=False)
fastapi_app.include_router(router)
fastapi_app.mount(
    "/",
    StaticFiles(
        directory=Path(__file__).resolve().parent.parent / "frontend",
        html=True,
    ),
    name="frontend",
)


@fastapi_app.middleware("http")
async def add_security_headers(request: Request, call_next) -> Response:
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
    )
    return response


@fastapi_app.on_event("startup")
def initialize_seat_database() -> None:
    get_auth_secret()
    create_tables()
    with SessionLocal() as session:
        seed_seats(session)


# Wrapping the whole FastAPI app lets CORS headers reach unhandled error responses.
app = wrap_with_cors(fastapi_app, allowed_origins)
