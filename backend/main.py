"""FastAPI application entry point."""

from fastapi import FastAPI

from backend.routes import router

app = FastAPI(title="CineSeat")
app.include_router(router)
