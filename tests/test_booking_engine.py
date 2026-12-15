"""Pytest verification suite for backend/booking_engine.py.

Verifies:
- 0.0% double-booking rate under high multi-threaded concurrency
- Exact 90-minute turn-time overlap boundaries
- Best-fit table allocation & NYC 18-seat Private Dining Room (PDR) rules
- Operating hours validation, alternative slot suggestions, modify & cancel flows
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import pytest

from backend.booking_engine import BookingEngine
from data.seed_restaurants import seed_database

TEST_DATE = "2026-12-16"  # Clean day (day 2 of 7) with no seed reservations


@pytest.fixture()
def booking_engine(tmp_path: Path) -> BookingEngine:
    db_path = tmp_path / "mercer_vine_booking_test.db"
    seed_database(db_path=db_path, start_date=date(2026, 12, 14), days=7)
    return BookingEngine(db_path=db_path)


def test_90_minute_turn_time_boundary_enforcement(booking_engine: BookingEngine) -> None:
    """A 6-top in SF (only 1 table: T5, 4-6 guests) booked at 18:00 blocks [18:00, 19:30),
    rejects overlapping 18:30 / 19:15 / 19:29, and permits back-to-back 19:30."""
    first = booking_engine.create_reservation(
        outlet_id="sf_jackson_sq",
        guest_name="Alice Mercer",
        guest_contact="alice@example.com",
        reservation_date=TEST_DATE,
        start_time="18:00",
        party_size=5,
    )
    assert first.success is True
    assert first.reservation is not None
    assert first.reservation.table_code == "T5"
    assert first.reservation.end_time == "19:30"

    # Overlapping requests (5 guests only fits T5 since PDR1 is min 6)
    for bad_time in ("18:00", "18:30", "19:15", "19:29"):
        attempt = booking_engine.create_reservation(
            outlet_id="sf_jackson_sq",
            guest_name="Bob Overlap",
            guest_contact="bob@example.com",
            reservation_date=TEST_DATE,
            start_time=bad_time,
            party_size=5,
        )
        assert attempt.success is False, f"Expected overlap conflict at {bad_time}"
        assert attempt.alternative_times, "Should suggest nearest alternative times"

    # Exact 90-minute turn boundary (19:30) MUST succeed on the same table T5
    back_to_back = booking_engine.create_reservation(
        outlet_id="sf_jackson_sq",
        guest_name="Clara Next",
        guest_contact="clara@example.com",
        reservation_date=TEST_DATE,
        start_time="19:30",
        party_size=5,
    )
    assert back_to_back.success is True
    assert back_to_back.reservation is not None
    assert back_to_back.reservation.table_code == "T5"
    assert booking_engine.find_overlapping_confirmed_bookings() == []


def test_best_fit_table_sizing_and_nyc_pdr(booking_engine: BookingEngine) -> None:
    """Party of 2 gets a 2-top; party of 16 in NYC gets the 18-seat PDR; party of 25 escalates."""
    small = booking_engine.create_reservation(
        outlet_id="New York",
        guest_name="Diner Two",
        guest_contact="two@example.com",
        reservation_date=TEST_DATE,
        start_time="19:00",
        party_size=2,
    )
    assert small.success is True
    assert small.reservation is not None
    assert small.reservation.table_code in ("T1", "T2")

    pdr = booking_engine.create_reservation(
        outlet_id="nyc_soho",
        guest_name="Board Dinner",
        guest_contact="events@example.com",
        reservation_date=TEST_DATE,
        start_time="19:00",
        party_size=16,
    )
    assert pdr.success is True
    assert pdr.reservation is not None
    assert pdr.reservation.table_code == "PDR1"
    assert pdr.reservation.section == "private_dining"

    oversized = booking_engine.create_reservation(
        outlet_id="nyc_soho",
        guest_name="Huge Gala",
        guest_contact="gala@example.com",
        reservation_date=TEST_DATE,
        start_time="19:00",
        party_size=25,
    )
    assert oversized.success is False
    assert oversized.escalate_to_host is True


def test_operating_hours_and_modify_and_cancel(booking_engine: BookingEngine) -> None:
    """Verify operating hours rejection, self-non-conflicting modification, and cancel slot release."""
    too_early = booking_engine.check_availability("chi_west_loop", TEST_DATE, "15:00", 2)
    assert too_early.available is False
    assert too_early.alternative_times

    too_late = booking_engine.check_availability("chi_west_loop", TEST_DATE, "22:00", 2)
    assert too_late.available is False

    created = booking_engine.create_reservation(
        outlet_id="sf_jackson_sq",
        guest_name="Elena Rostova",
        guest_contact="elena@example.com",
        reservation_date=TEST_DATE,
        start_time="19:00",
        party_size=5,
    )
    assert created.success is True
    code = created.reservation.confirmation_code

    # Modify by 15 minutes (overlaps own previous slot 19:00-20:30 -> must NOT self-conflict!)
    modified = booking_engine.modify_reservation(
        confirmation_code=code,
        new_time="19:15",
        special_requests="Nut-free celebration",
    )
    assert modified.success is True
    assert modified.reservation is not None
    assert modified.reservation.start_time == "19:15"
    assert modified.reservation.end_time == "20:45"

    # Cancel and verify the exact slot is immediately re-bookable
    cancelled = booking_engine.cancel_reservation(code)
    assert cancelled.success is True
    assert cancelled.reservation is not None
    assert cancelled.reservation.status == "cancelled"

    rebooked = booking_engine.create_reservation(
        outlet_id="sf_jackson_sq",
        guest_name="New Guest",
        guest_contact="new@example.com",
        reservation_date=TEST_DATE,
        start_time="19:15",
        party_size=5,
    )
    assert rebooked.success is True
    assert booking_engine.find_overlapping_confirmed_bookings() == []


def test_concurrent_stress_zero_double_bookings(booking_engine: BookingEngine) -> None:
    """HARD BLOCKER: 16 concurrent threads race for the ONLY 5-top table (SF T5) at 19:00.
    Exactly 1 MUST succeed, 15 MUST fail gracefully, and 0 double-bookings may exist."""
    num_threads = 16

    def attempt_booking(idx: int) -> bool:
        res = booking_engine.create_reservation(
            outlet_id="sf_jackson_sq",
            guest_name=f"Concurrent Guest {idx}",
            guest_contact=f"guest{idx}@example.com",
            reservation_date=TEST_DATE,
            start_time="19:00",
            party_size=5,
        )
        return res.success

    with ThreadPoolExecutor(max_workers=num_threads) as pool:
        results = list(pool.map(attempt_booking, range(num_threads)))

    assert results.count(True) == 1, f"Expected exactly 1 winner, got {results.count(True)}"
    assert results.count(False) == num_threads - 1
    assert booking_engine.find_overlapping_confirmed_bookings() == []


def test_outlet_policy_lookup(booking_engine: BookingEngine) -> None:
    """Verify outlet policy retrieval for concierge policy queries."""
    nyc = booking_engine.get_outlet_policy("SoHo")
    assert nyc is not None
    assert nyc.id == "nyc_soho"
    assert nyc.pdr_capacity == 18
    assert nyc.corkage_fee_usd == 65
    assert "smart-elegant" in nyc.dress_code.lower()


def test_12h_and_seconds_time_format_normalization(booking_engine: BookingEngine) -> None:
    """Live LLMs frequently pass '7:15 PM', '7 PM', or '19:15:00' — all must normalize cleanly."""
    created = booking_engine.create_reservation(
        outlet_id="sf_jackson_sq",
        guest_name="Format Tester",
        guest_contact="fmt@example.com",
        reservation_date=TEST_DATE,
        start_time="7:00 PM",
        party_size=5,
    )
    assert created.success is True
    assert created.reservation is not None
    assert created.reservation.start_time == "19:00"

    modified = booking_engine.modify_reservation(
        confirmation_code=created.reservation.confirmation_code,
        new_time="7:15 PM",
    )
    assert modified.success is True
    assert modified.reservation is not None
    assert modified.reservation.start_time == "19:15"

    modified_sec = booking_engine.modify_reservation(
        confirmation_code=created.reservation.confirmation_code,
        new_time="19:30:00",
    )
    assert modified_sec.success is True
    assert modified_sec.reservation is not None
    assert modified_sec.reservation.start_time == "19:30"

