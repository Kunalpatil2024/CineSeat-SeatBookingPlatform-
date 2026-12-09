from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from sqlalchemy import create_engine, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from backend.database import create_tables
from backend.hold_service import HoldServiceError, create_hold
from backend.models import Hold, Seat


def test_concurrent_holds_for_one_seat_allow_only_one_winner(tmp_path):
    database_path = tmp_path / "concurrent-booking.sqlite"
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
