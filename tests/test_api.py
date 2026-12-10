from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import create_tables, get_db
from backend.auth import create_access_token
from backend.hold_service import seed_seats
from backend.models import Hold, Seat, User
from backend.routes import router


@pytest.fixture(autouse=True)
def auth_secret(monkeypatch):
    monkeypatch.setenv("CINESEAT_AUTH_SECRET", "test-only-secret-with-at-least-32-bytes")


def _create_test_api(seed_inventory):
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    create_tables(test_engine)
    test_sessions = sessionmaker(
        bind=test_engine, autoflush=False, autocommit=False
    )
    with test_sessions() as session:
        seed_inventory(session)
        session.add_all(
            [
                User(id=user_id, email=f"{user_id}@example.test", password_hash="unused")
                for user_id in ("user-1", "user-2", "another-user")
            ]
        )
        session.commit()

    app = FastAPI()
    app.include_router(router)

    def override_get_db():
        session = test_sessions()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as client:
        yield client, test_sessions
    test_engine.dispose()


def _seed_complete_rows(session):
    session.add_all(
        [
            Seat(
                id=f"{row}{number}",
                row=row,
                seat_number=number,
                price=500,
                status="AVAILABLE",
            )
            for row in ("B",)
            for number in range(1, 9)
        ]
    )
    session.commit()


@pytest.fixture
def api():
    yield from _create_test_api(seed_seats)


@pytest.fixture
def complete_api():
    yield from _create_test_api(_seed_complete_rows)


def _headers(user_id="user-1"):
    return {
        "Authorization": f"Bearer {create_access_token(user_id)}",
        "X-User-Id": "spoofed-user",
    }


def test_authentication_registers_and_logs_in_with_hashed_password(complete_api,):
    client, sessions = complete_api
    credentials = {"email": "Cinema.User@example.com", "password": "correct horse battery"}

    registered = client.post("/auth/register", json=credentials)

    assert registered.status_code == 201
    assert registered.json()["tokenType"] == "bearer"
    assert registered.json()["expiresIn"] == 3600
    with sessions() as session:
        user = session.query(User).filter_by(email="cinema.user@example.com").one()
        assert user.password_hash.startswith("scrypt$")
        assert credentials["password"] not in user.password_hash

    logged_in = client.post(
        "/auth/login",
        json={"email": "CINEMA.USER@example.com", "password": credentials["password"]},
    )
    assert logged_in.status_code == 200
    seats = client.get(
        "/seats",
        headers={"Authorization": f"Bearer {logged_in.json()['accessToken']}"},
    )
    assert seats.status_code == 200

    assert client.post("/auth/register", json=credentials).status_code == 409
    assert client.post(
        "/auth/login",
        json={"email": credentials["email"], "password": "incorrect password"},
    ).status_code == 401


def test_protected_routes_reject_missing_or_invalid_bearer_tokens(complete_api):
    client, _ = complete_api

    assert client.get("/seats", headers={"X-User-Id": "user-1"}).status_code == 401
    assert client.post("/holds", json={"seatIds": ["B1"]}).status_code == 401
    assert client.post(
        "/holds/00000000-0000-0000-0000-000000000000/confirm",
        headers={"Authorization": "Bearer invalid"},
    ).status_code == 401
    assert client.delete(
        "/holds/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": "Bearer invalid"},
    ).status_code == 401


def test_get_seats_lists_only_valid_database_seats(api):
    client, _ = api

    response = client.get("/seats", headers=_headers())

    assert response.status_code == 200
    seats = response.json()["seats"]
    assert [seat["id"] for seat in seats] == [
        f"{row}{number}"
        for row in ("A", "B", "C", "D")
        for number in range(1, 9)
    ]
    assert next(seat for seat in seats if seat["id"] == "B6")["status"] == "BROKEN"
    assert next(seat for seat in seats if seat["id"] == "B8")["status"] == "SOLD"
    assert client.get("/seats").status_code == 401


def test_valid_source_row_can_be_held(api):
    client, _ = api

    response = client.post(
        "/holds",
        headers=_headers(),
        json={"seatIds": ["A1"]},
    )

    assert response.status_code == 201
    assert response.json()["holdId"]
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert next(seat for seat in states if seat["id"] == "A1")["status"] == "HOLD"


def test_post_hold_uses_exact_120_second_expiration_and_conflicts(
    complete_api, monkeypatch
):
    import backend.hold_service as hold_service

    client, _ = complete_api
    fixed_now = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(hold_service, "utc_now", lambda: fixed_now)

    response = client.post(
        "/holds",
        headers=_headers(),
        json={"seatIds": ["B1", "B2"]},
    )

    assert response.status_code == 201
    hold_data = response.json()
    expires_at = datetime.fromisoformat(
        hold_data["expiresAt"].replace("Z", "+00:00")
    )
    assert expires_at == fixed_now + timedelta(seconds=120)
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert [seat["status"] for seat in states[:2]] == ["HOLD", "HOLD"]

    conflict = client.post(
        "/holds",
        headers=_headers("user-2"),
        json={"seatIds": ["B1"]},
    )
    assert conflict.status_code == 409


def test_post_hold_rejects_bad_requests_and_unavailable_seats(complete_api):
    client, _ = complete_api

    four_seat_hold = client.post(
        "/holds",
        headers=_headers(),
        json={"seatIds": ["B1", "B2", "B3", "B4"]},
    )
    assert four_seat_hold.status_code == 201
    assert client.delete(
        f"/holds/{four_seat_hold.json()['holdId']}", headers=_headers()
    ).status_code == 204

    assert client.post("/holds", json={"seatIds": ["B1"]}).status_code == 401
    assert client.post(
        "/holds", headers=_headers(), json={"seatIds": []}
    ).status_code == 400
    assert client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B1"] * 5}
    ).status_code == 400
    assert client.post(
        "/holds", headers=_headers(), json={"seatIds": ["bad-id"]}
    ).status_code == 400
    assert client.post(
        "/holds", headers=_headers(), json={"seatIds": ["C1"]}
    ).status_code == 409
    partial_conflict = client.post(
        "/holds",
        headers=_headers(),
        json={"seatIds": ["B1", "C1"]},
    )
    assert partial_conflict.status_code == 409
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert next(seat for seat in states if seat["id"] == "B1")["status"] == "AVAILABLE"
    invalid_json = client.post(
        "/holds",
        headers={**_headers(), "Content-Type": "application/json"},
        content="{",
    )
    assert invalid_json.status_code == 400


def test_api_rejects_new_lonely_seat_and_identifies_it(complete_api):
    client, sessions = complete_api
    with sessions() as session:
        seat = session.get(Seat, "B1")
        seat.status = "SOLD"
        session.commit()

    response = client.post(
        "/holds",
        headers=_headers(),
        json={"seatIds": ["B3"]},
    )

    assert response.status_code == 400
    error = response.json()["detail"]
    assert error["code"] == "lonely_seat_created"
    assert "B2" in error["message"]
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert next(seat for seat in states if seat["id"] == "B3")["status"] == "AVAILABLE"


def test_confirm_books_hold_and_enforces_owner_and_expiration(complete_api):
    client, sessions = complete_api
    hold_response = client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B1", "B2"]}
    )
    hold_id = hold_response.json()["holdId"]

    forbidden = client.post(
        f"/holds/{hold_id}/confirm", headers=_headers("user-2")
    )
    assert forbidden.status_code == 403

    confirmed = client.post(
        f"/holds/{hold_id}/confirm", headers=_headers()
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["status"] == "CONFIRMED"
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert [seat["status"] for seat in states[:2]] == ["SOLD", "SOLD"]

    expiring = client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B5"]}
    )
    expiring_id = expiring.json()["holdId"]
    with sessions() as session:
        hold = session.get(Hold, expiring_id)
        hold.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()

    expired = client.post(
        f"/holds/{expiring_id}/confirm", headers=_headers()
    )
    assert expired.status_code == 410
    assert "expired" in expired.json()["detail"]["message"].lower()
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert next(seat for seat in states if seat["id"] == "B5")["status"] == "AVAILABLE"


def test_delete_hold_returns_204_and_releases_seats(complete_api):
    client, sessions = complete_api
    hold_response = client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B1", "B2"]}
    )
    hold_id = hold_response.json()["holdId"]

    deleted = client.delete(f"/holds/{hold_id}", headers=_headers())

    assert deleted.status_code == 204
    assert deleted.content == b""
    states = client.get("/seats", headers=_headers()).json()["seats"]
    assert [seat["status"] for seat in states[:2]] == ["AVAILABLE", "AVAILABLE"]
    active_hold = client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B5"]}
    )
    active_hold_id = active_hold.json()["holdId"]
    assert client.delete(
        f"/holds/{active_hold_id}", headers=_headers("another-user")
    ).status_code == 403
    assert client.delete(
        f"/holds/{active_hold_id}", headers=_headers()
    ).status_code == 204

    expired_response = client.post(
        "/holds", headers=_headers(), json={"seatIds": ["B5"]}
    )
    expired_id = expired_response.json()["holdId"]
    with sessions() as session:
        hold = session.get(Hold, expired_id)
        hold.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        session.commit()
    assert client.delete(
        f"/holds/{expired_id}", headers=_headers()
    ).status_code == 410
