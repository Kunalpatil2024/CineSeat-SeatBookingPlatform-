from collections.abc import Callable

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database import create_tables
from backend.hold_service import HoldServiceError, create_hold
from backend.models import Hold, Seat


@pytest.fixture
def session_factory():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    create_tables(engine)
    factory = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    yield factory
    engine.dispose()


def _insert_row(
    factory: Callable[[], Session], taken_seats: dict[int, str] | None = None
) -> None:
    taken_seats = taken_seats or {}
    with factory() as session:
        session.add_all(
            [
                Seat(
                    id=f"A{number}",
                    row="A",
                    seat_number=number,
                    price=500,
                    status=taken_seats.get(number, "AVAILABLE"),
                )
                for number in range(1, 9)
            ]
        )
        session.commit()


def _create_hold(factory: Callable[[], Session], seat_ids: list[str]):
    with factory() as session:
        return create_hold(session, "user-1", seat_ids)


def _row_states(factory: Callable[[], Session]) -> dict[str, str]:
    with factory() as session:
        seats = session.scalars(select(Seat).order_by(Seat.seat_number)).all()
        return {seat.id: seat.status for seat in seats}


def test_a1_taken_and_a3_requested_rejects_without_partially_holding_seats(
    session_factory,
):
    _insert_row(session_factory, {1: "SOLD"})

    with pytest.raises(HoldServiceError) as error:
        _create_hold(session_factory, ["A3"])

    assert error.value.status_code == 400
    assert error.value.code == "lonely_seat_created"
    assert "A2" in str(error.value)
    assert _row_states(session_factory)["A3"] == "AVAILABLE"
    with session_factory() as session:
        assert session.scalar(select(Hold.id)) is None


def test_a1_taken_and_a2_requested_is_allowed(session_factory):
    _insert_row(session_factory, {1: "SOLD"})

    hold = _create_hold(session_factory, ["A2"])

    assert hold.hold_id
    assert _row_states(session_factory)["A2"] == "HOLD"


def test_a1_taken_and_a2_a3_requested_together_is_allowed(session_factory):
    _insert_row(session_factory, {1: "SOLD"})

    hold = _create_hold(session_factory, ["A2", "A3"])

    assert hold.hold_id
    states = _row_states(session_factory)
    assert states["A2"] == "HOLD"
    assert states["A3"] == "HOLD"


@pytest.mark.parametrize(
    ("taken_seat", "requested_seat", "lonely_seat"),
    [(3, "A2", "A1"), (6, "A7", "A8")],
)
def test_first_and_last_boundaries_reject_new_lonely_seats(
    session_factory, taken_seat, requested_seat, lonely_seat
):
    _insert_row(session_factory, {taken_seat: "SOLD"})

    with pytest.raises(HoldServiceError) as error:
        _create_hold(session_factory, [requested_seat])

    assert error.value.status_code == 400
    assert lonely_seat in str(error.value)
    assert _row_states(session_factory)[requested_seat] == "AVAILABLE"


def test_multiple_selection_rejection_rolls_back_every_requested_seat(
    session_factory,
):
    _insert_row(session_factory, {1: "SOLD"})

    with pytest.raises(HoldServiceError) as error:
        _create_hold(session_factory, ["A3", "A5"])

    assert error.value.code == "lonely_seat_created"
    states = _row_states(session_factory)
    assert states["A3"] == "AVAILABLE"
    assert states["A5"] == "AVAILABLE"


def test_preexisting_lonely_seat_does_not_reject_an_unrelated_hold(session_factory):
    _insert_row(session_factory, {1: "SOLD", 3: "SOLD"})

    hold = _create_hold(session_factory, ["A6"])

    assert hold.hold_id
    assert _row_states(session_factory)["A6"] == "HOLD"


def test_incomplete_affected_row_is_rejected(session_factory):
    with session_factory() as session:
        session.add_all(
            [
                Seat(
                    id=f"A{number}",
                    row="A",
                    seat_number=number,
                    price=500,
                    status="AVAILABLE",
                )
                for number in range(1, 4)
            ]
        )
        session.commit()

    with pytest.raises(HoldServiceError) as error:
        _create_hold(session_factory, ["A2"])

    assert error.value.code == "incomplete_row"
    assert _row_states(session_factory)["A2"] == "AVAILABLE"
