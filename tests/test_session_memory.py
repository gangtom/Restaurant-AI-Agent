"""Tests for multi-turn SessionMemory across allergen follow-ups and booking refinements."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from backend.main import create_app
from data.seed_restaurants import seed_database


def _send_and_collect(ws, payload: dict) -> list[dict]:
    ws.send_json(payload)
    events = []
    while True:
        ev = ws.receive_json()
        events.append(ev)
        if ev.get("type") == "telemetry":
            break
    return events


def test_multiturn_allergen_memory_carryover(tmp_path: Path) -> None:
    db_path = tmp_path / "mem_allergen.db"
    tel_path = tmp_path / "tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    client = TestClient(create_app(db_path=db_path, telemetry_path=tel_path))

    with client.websocket_connect("/ws/concierge") as ws:
        ws.receive_json()  # session_ready

        # Turn 1: Guest states shellfish allergy in Chicago
        t1 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "I have a shellfish allergy — what mains are safe in Chicago?",
            },
        )
        assert t1[-1]["payload"]["safety_verdict"] in ("SAFE", "ABSTAIN_HIGH_CROSS_CONTACT")

        # Turn 2: Guest asks about Duck Fat Fries WITHOUT restating shellfish allergy
        t2 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "What about the Hand-Cut Duck Fat Fries?",
            },
        )
        t2_tel = t2[-1]["payload"]
        assert t2_tel["safety_verdict"] == "ABSTAIN_HIGH_CROSS_CONTACT"
        assert t2_tel["escalate_to_host"] is True
        assert "station:chi_shared_fryer" in t2_tel["ontology_nodes_visited"]


def test_multiturn_booking_memory_confirm_modify_cancel(tmp_path: Path) -> None:
    db_path = tmp_path / "mem_booking.db"
    tel_path = tmp_path / "tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    client = TestClient(create_app(db_path=db_path, telemetry_path=tel_path))

    with client.websocket_connect("/ws/concierge") as ws:
        ws.receive_json()  # session_ready

        # Turn 1: Check availability
        _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "nyc_soho",
                "text": "Do you have availability for 4 people at 7:30 PM tomorrow in New York?",
            },
        )

        # Turn 2: Natural confirmation ("Yes, book it please") without repeating party/date/time
        t2 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "nyc_soho",
                "text": "Yes, book it please.",
            },
        )
        assistant_t2 = next(e for e in t2 if e["type"] == "assistant_text")
        assert assistant_t2["reservation"] is not None
        assert assistant_t2["reservation"]["party_size"] == 4
        assert assistant_t2["reservation"]["start_time"] == "19:30"
        code = assistant_t2["reservation"]["confirmation_code"]

        # Turn 3: Natural modification without repeating confirmation code
        t3 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "nyc_soho",
                "text": "Actually move it to 8:00 PM.",
            },
        )
        assistant_t3 = next(e for e in t3 if e["type"] == "assistant_text")
        assert code in assistant_t3["text"]
        assert "20:00" in assistant_t3["text"]

        # Turn 4: Natural cancellation without repeating confirmation code
        t4 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "nyc_soho",
                "text": "Actually cancel it please.",
            },
        )
        assistant_t4 = next(e for e in t4 if e["type"] == "assistant_text")
        assert "cancelled" in assistant_t4["text"].lower()


def test_booking_lookup_and_why_not_10pm_do_not_create_duplicate(tmp_path: Path) -> None:
    db_path = tmp_path / "mem_lookup.db"
    tel_path = tmp_path / "tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    client = TestClient(create_app(db_path=db_path, telemetry_path=tel_path))

    with client.websocket_connect("/ws/concierge") as ws:
        ws.receive_json()  # session_ready

        # Turn 1: Create initial booking
        t1 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "Book a table for 2 people at 7:30 PM tomorrow in Chicago.",
            },
        )
        a1 = next(e for e in t1 if e["type"] == "assistant_text")
        code = a1["reservation"]["confirmation_code"]

        # Turn 2: Ask "For what date did you book?" -> MUST lookup, NOT create a second reservation
        t2 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "For what date did you book?",
            },
        )
        assert t2[-1]["payload"]["intent"] == "booking_lookup"
        a2 = next(e for e in t2 if e["type"] == "assistant_text")
        assert a2["reservation"] is None
        assert code in a2["text"]

        # Turn 3: Ask "Why can't you book for 10 PM?" -> MUST explain seating hours (17:00-21:30)
        t3 = _send_and_collect(
            ws,
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "Why can't you book for 10 PM?",
            },
        )
        assert t3[-1]["payload"]["intent"] == "booking_check"
        a3 = next(e for e in t3 if e["type"] == "assistant_text")
        assert "21:30" in a3["text"] or "outside seating hours" in a3["text"].lower()

