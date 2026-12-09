from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine, URL
from sqlalchemy.orm import Session, sessionmaker

from backend.database import create_tables
from backend.hold_service import HoldServiceError, create_hold
from backend.models import Hold, Seat


def _create_database(
    database_path: Path,
) -> tuple[Engine, sessionmaker[Session]]:
    engine = create_engine(
        URL.create("sqlite", database=str(database_path)),
        connect_args={"check_same_thread": False, "timeout": 15},
    )
    create_tables(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with sessions() as session:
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
    return engine, sessions


def test_concurrent_holds_for_one_seat_allow_only_one_winner(tmp_path):
    engine, sessions = _create_database(
        tmp_path / "concurrent-booking.sqlite"
    )
    start_together = Barrier(2)

    def request_hold(user_id: str) -> int:
        with sessions() as session:
            start_together.wait()
            try:
                create_hold(session, user_id, ["A1"])
            except HoldServiceError as error:
                return error.status_code
            return 201

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(request_hold, ("user-1", "user-2")))

        assert sorted(results) == [201, 409]
        with sessions() as session:
            assert session.get(Seat, "A1").status == "HOLD"
            active_holds = session.scalars(
                select(Hold).where(Hold.status == "ACTIVE")
            ).all()
            assert len(active_holds) == 1
    finally:
        engine.dispose()


def test_concurrent_holds_for_different_seats_both_succeed(tmp_path):
    engine, sessions = _create_database(
        tmp_path / "independent-booking.sqlite"
    )
    start_together = Barrier(2)

    def request_hold(request: tuple[str, str]) -> int:
        user_id, seat_id = request
        with sessions() as session:
            start_together.wait()
            try:
                create_hold(session, user_id, [seat_id])
            except HoldServiceError as error:
                return error.status_code
            return 201

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(
                executor.map(
                    request_hold,
                    (("user-1", "A1"), ("user-2", "A8")),
                )
            )

        assert results == [201, 201]
        with sessions() as session:
            seats = [session.get(Seat, seat_id) for seat_id in ("A1", "A8")]
            assert all(seat.status == "HOLD" for seat in seats)
            assert seats[0].hold_id != seats[1].hold_id
            active_holds = session.scalars(
                select(Hold).where(Hold.status == "ACTIVE")
            ).all()
            assert len(active_holds) == 2
    finally:
        engine.dispose()
