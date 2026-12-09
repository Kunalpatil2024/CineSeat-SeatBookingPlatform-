"""REST API routes for validated seats and their hold lifecycle."""

from __future__ import annotations

import json
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.hold_service import (
    HoldServiceError,
    cancel_hold,
    confirm_hold,
    create_hold,
    list_seats,
)

router = APIRouter()


def get_user_id(x_user_id: str | None = Header(default=None, alias="X-User-Id")) -> str:
    if x_user_id is None or not x_user_id.strip() or len(x_user_id.strip()) > 255:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "invalid_user_id",
                "message": "A non-empty X-User-Id header of at most 255 characters is required.",
            },
        )
    return x_user_id.strip()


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
