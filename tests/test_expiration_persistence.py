from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Barrier

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session, sessionmaker

from backend.database import create_tables
from backend.hold_service import (
    HoldServiceError,
    cancel_hold,
    confirm_hold,
    create_hold,
    expire_stale_holds,
    seed_seats,
)
from backend.models import Hold, Seat


@pytest.fixture
def session_factory(tmp_path):
    database_path = tmp_path / "booking-tests.sqlite"
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    create_tables(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with factory() as session:
        _insert_complete_row(session)
    yield factory, engine
    engine.dispose()


def _insert_complete_row(session: Session) -> None:
    session.add_all(
        [
            Seat(
                id=f"A{number}",
                row="A",
                seat_number=number,
                price=500,
                status="AVAILABLE",
            )
            for number in range(1, 9)
        ]
    )
    session.commit()


def _statuses(factory: sessionmaker) -> dict[str, str]:
    with factory() as session:
        seats = session.scalars(select(Seat).order_by(Seat.seat_number)).all()
        return {seat.id: seat.status for seat in seats}


def test_hold_is_valid_for_exactly_120_seconds_and_releases_at_expiry(
    session_factory,
):
    factory, _ = session_factory
    started_at = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    with factory() as session:
        hold = create_hold(session, "owner", ["A1"], now=started_at)

    assert hold.expires_at == started_at + timedelta(seconds=120)
    with factory() as session:
        expire_stale_holds(session, started_at + timedelta(seconds=119))
        assert session.get(Hold, hold.hold_id).status == "ACTIVE"
        assert session.get(Seat, "A1").status == "HOLD"

    with factory() as session:
        expire_stale_holds(session, hold.expires_at)
        assert session.get(Hold, hold.hold_id).status == "EXPIRED"
        assert session.get(Seat, "A1").status == "AVAILABLE"


def test_expired_hold_cannot_be_confirmed_and_seats_are_released(session_factory):
    factory, _ = session_factory
    started_at = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    with factory() as session:
        hold = create_hold(session, "owner", ["A1"], now=started_at)

    with factory() as session, pytest.raises(HoldServiceError) as error:
        confirm_hold(session, hold.hold_id, "owner", now=hold.expires_at)

    assert error.value.status_code == 410
    assert error.value.code == "hold_expired"
    assert _statuses(factory)["A1"] == "AVAILABLE"


def test_expired_hold_does_not_block_a_future_hold(session_factory):
    factory, _ = session_factory
    started_at = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    with factory() as session:
        original = create_hold(session, "owner", ["A1"], now=started_at)

    with factory() as session:
        replacement = create_hold(
            session, "next-owner", ["A1"], now=original.expires_at
        )

    assert replacement.hold_id != original.hold_id
    assert _statuses(factory)["A1"] == "HOLD"
    with factory() as session:
        assert session.get(Hold, original.hold_id).status == "EXPIRED"
        assert session.get(Hold, replacement.hold_id).status == "ACTIVE"


@pytest.mark.parametrize("operation", [confirm_hold, cancel_hold])
def test_another_user_cannot_confirm_or_cancel_a_hold(
    session_factory, operation
):
    factory, _ = session_factory
    with factory() as session:
        hold = create_hold(session, "owner", ["A1"])

    with factory() as session, pytest.raises(HoldServiceError) as error:
        operation(session, hold.hold_id, "intruder")

    assert error.value.status_code == 403
    assert _statuses(factory)["A1"] == "HOLD"


def test_confirmation_and_expiration_racing_cannot_book_an_expired_hold(
    session_factory,
):
    factory, _ = session_factory
    started_at = datetime(2026, 12, 9, 10, 0, tzinfo=timezone.utc)
    with factory() as session:
        hold = create_hold(session, "owner", ["A1"], now=started_at)

    decision_time = hold.expires_at
    barrier = Barrier(2)

    def expire():
        with factory() as session:
            barrier.wait()
            expire_stale_holds(session, decision_time)
        return "expired"

    def confirm():
        with factory() as session:
            barrier.wait()
            try:
                confirm_hold(
                    session, hold.hold_id, "owner", now=decision_time
                )
            except HoldServiceError as error:
                return error.status_code
        return 200

    with ThreadPoolExecutor(max_workers=2) as executor:
        expiry_result = executor.submit(expire)
        confirmation_result = executor.submit(confirm)
        assert expiry_result.result(timeout=15) == "expired"
        assert confirmation_result.result(timeout=15) == 410

    assert _statuses(factory)["A1"] == "AVAILABLE"
    with factory() as session:
        assert session.get(Hold, hold.hold_id).status == "EXPIRED"


def test_booked_seats_survive_database_reconnection_and_reseeding(session_factory):
    factory, first_engine = session_factory
    with factory() as session:
        hold = create_hold(session, "owner", ["A1", "A2"])
        confirm_hold(session, hold.hold_id, "owner")
    first_engine.dispose()

    second_engine = create_engine(
        URL.create(
            "sqlite",
            database=str(first_engine.url.database),
        ),
        connect_args={"check_same_thread": False, "timeout": 10},
    )
    create_tables(second_engine)
    reopened_sessions = sessionmaker(
        bind=second_engine, autoflush=False, autocommit=False
    )
    with reopened_sessions() as session:
        seed_seats(session)
        states = {
            seat.id: seat.status
            for seat in session.scalars(select(Seat)).all()
        }

    assert states["A1"] == "SOLD"
    assert states["A2"] == "SOLD"
    second_engine.dispose()
