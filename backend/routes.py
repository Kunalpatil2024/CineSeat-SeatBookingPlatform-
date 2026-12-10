"""REST API routes for validated seats and their hold lifecycle."""

from __future__ import annotations

import json
import hashlib
import re
import uuid
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import (
    InvalidTokenError,
    create_access_token,
    get_auth_secret,
    hash_password,
    verify_access_token,
    verify_password,
)
from backend.database import get_db
from backend.hold_service import (
    HoldServiceError,
    cancel_hold,
    confirm_hold,
    create_hold,
    list_seats,
)
from backend.models import User

router = APIRouter()
_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MIN_PASSWORD_LENGTH = 12
_MAX_PASSWORD_LENGTH = 1024


def get_user_id(
    authorization: str | None = Header(default=None),
    session: Session = Depends(get_db),
) -> str:
    if authorization is None or not authorization.startswith("Bearer "):
        _raise_authentication_required()
    try:
        user_id = verify_access_token(authorization[7:])
    except InvalidTokenError:
        _raise_authentication_required()
    if session.get(User, user_id) is None:
        _raise_authentication_required()
    session.rollback()
    return user_id


def _raise_authentication_required() -> None:
    raise HTTPException(
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
        detail={"code": "authentication_required", "message": "Valid bearer authentication is required."},
    )


def _credentials_or_400(request_data: object) -> tuple[str, str]:
    if not isinstance(request_data, dict) or set(request_data) != {"email", "password"}:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_credentials",
                "message": "Request body must contain only email and password.",
            },
        )
    email = request_data["email"]
    password = request_data["password"]
    if (
        not isinstance(email, str)
        or len(email.strip()) > 254
        or not _EMAIL_PATTERN.fullmatch(email.strip())
        or not isinstance(password, str)
        or not _MIN_PASSWORD_LENGTH <= len(password) <= _MAX_PASSWORD_LENGTH
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_credentials",
                "message": "Provide a valid email and a password between 12 and 1024 characters.",
            },
        )
    return email.strip().lower(), password


async def _read_json(request: Request) -> object:
    try:
        return await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_json", "message": "Request body must be valid JSON."},
        )


@router.post("/auth/register", status_code=201)
async def register(request: Request, session: Session = Depends(get_db)):
    get_auth_secret()
    email, password = _credentials_or_400(await _read_json(request))
    user = User(id=str(uuid.uuid4()), email=email, password_hash=hash_password(password))
    session.add(user)
    try:
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=409,
            detail={"code": "email_registered", "message": "An account with this email already exists."},
        )
    return _token_response(user.id)


@router.post("/auth/login")
async def login(request: Request, session: Session = Depends(get_db)):
    get_auth_secret()
    email, password = _credentials_or_400(await _read_json(request))
    user = session.scalar(select(User).where(User.email == email))
    if user is None:
        hashlib_scrypt_dummy(password)
        raise HTTPException(
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
            detail={"code": "invalid_login", "message": "Email or password is incorrect."},
        )
    if not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=401,
            headers={"WWW-Authenticate": "Bearer"},
            detail={"code": "invalid_login", "message": "Email or password is incorrect."},
        )
    return _token_response(user.id)


def hashlib_scrypt_dummy(password: str) -> None:
    """Perform a password-hash-sized operation for unknown account names."""
    hashlib.scrypt(
        password.encode("utf-8"),
        salt=b"\0" * 16,
        n=2**15,
        r=8,
        p=1,
        dklen=64,
        maxmem=64 * 1024 * 1024,
    )


def _token_response(user_id: str) -> dict[str, object]:
    return {
        "accessToken": create_access_token(user_id),
        "tokenType": "bearer",
        "expiresIn": 3600,
    }


def _hold_id_or_400(hold_id: str) -> str:
    try:
        UUID(hold_id)
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_hold_id", "message": "holdId must be a UUID."},
        )
    return hold_id


def _raise_service_error(error: HoldServiceError) -> None:
    raise HTTPException(
        status_code=error.status_code,
        detail={"code": error.code, "message": str(error)},
    )


@router.get("/seats")
def get_seats(
    _user_id: str = Depends(get_user_id),
    session: Session = Depends(get_db),
):
    return {
        "seats": [
            {
                "id": seat.id,
                "row": seat.row,
                "seat": seat.seat_number,
                "price": float(seat.price),
                "status": seat.status,
            }
            for seat in list_seats(session)
        ]
    }


@router.post("/holds", status_code=201)
async def post_hold(
    request: Request,
    user_id: str = Depends(get_user_id),
    session: Session = Depends(get_db),
):
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_json", "message": "Request body must be valid JSON."},
        )

    if not isinstance(payload, dict) or set(payload) != {"seatIds"}:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_request",
                "message": "Request body must contain only a seatIds array.",
            },
        )
    seat_ids = payload["seatIds"]
    if not isinstance(seat_ids, list) or any(
        not isinstance(seat_id, str) for seat_id in seat_ids
    ):
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_seat_ids",
                "message": "seatIds must be an array of seat ID strings.",
            },
        )

    try:
        hold = create_hold(session, user_id, seat_ids)
    except HoldServiceError as error:
        _raise_service_error(error)

    return {
        "holdId": hold.hold_id,
        "expiresAt": hold.expires_at.isoformat().replace("+00:00", "Z"),
    }


@router.post("/holds/{hold_id}/confirm")
def post_confirm_hold(
    hold_id: str,
    user_id: str = Depends(get_user_id),
    session: Session = Depends(get_db),
):
    hold_id = _hold_id_or_400(hold_id)
    try:
        confirm_hold(session, hold_id, user_id)
    except HoldServiceError as error:
        _raise_service_error(error)
    return {"holdId": hold_id, "status": "CONFIRMED"}


@router.delete("/holds/{hold_id}", status_code=204)
def delete_hold(
    hold_id: str,
    user_id: str = Depends(get_user_id),
    session: Session = Depends(get_db),
):
    hold_id = _hold_id_or_400(hold_id)
    try:
        cancel_hold(session, hold_id, user_id)
    except HoldServiceError as error:
        _raise_service_error(error)
    return Response(status_code=204)
