"""Unit tests for deterministic faithfulness guardrail, timezone conversion, callbacks, and Ollama tool-calling."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from backend.guardrails import verify_reply_faithfulness
from backend.router import try_ollama_native_tool_call
from backend.tools import ConciergeTools, ToolExecutionResult, convert_time_to_outlet_tz
from data.seed_restaurants import seed_database


def test_timezone_conversion_est_to_sf_pst() -> None:
    local_hhmm, local_date, note = convert_time_to_outlet_tz(
        hhmm="21:00",
        reservation_date="2026-12-16",
        source_tz_ref="EST",
        outlet_iana_tz="America/Los_Angeles",
    )
    assert local_hhmm == "18:00"
    assert local_date == "2026-12-16"
    assert note is not None
    assert "9:00 PM EST" in note
    assert "6:00 PM PST" in note


def test_faithfulness_guardrail_catches_all_screenshot_hallucinations() -> None:
    # 1. Hallucinated confirmation when create_reservation failed (12 PM outside hours)
    failed_booking = ToolExecutionResult(
        tool_name="create_reservation",
        data={"success": False, "message": "12:00 is outside seating hours (17:00-21:30)."},
        ambient_status="",
    )
    v1 = verify_reply_faithfulness(
        "I've booked a table for you at 17:30 on December 18th.",
        expected_language="en",
        tool_result=failed_booking,
    )
    assert v1.passed is False
    assert "Hallucinated booking confirmation" in v1.violation_reason

    # 2. Wrong time & corrupted confirmation code when create_reservation succeeded
    ok_booking = ToolExecutionResult(
        tool_name="create_reservation",
        data={
            "success": True,
            "reservation": {
                "confirmation_code": "MV-SF-AD408A",
                "reservation_date": "2026-12-15",
                "start_time": "17:30",
            },
        },
        ambient_status="",
    )
    v2 = verify_reply_faithfulness(
        "I've booked a table for you at 12:00 PM on December 18th, confirmation code MV-AD408A.",
        expected_language="en",
        tool_result=ok_booking,
    )
    assert v2.passed is False

    # 3. Fabricated hotel messaging system / minimum party size of 12
    v3 = verify_reply_faithfulness(
        "I've sent you a message through the hotel's messaging system.",
        expected_language="en",
        tool_result=None,
    )
    assert v3.passed is False

    v4 = verify_reply_faithfulness(
        "Yes, a table is available at 12:00 PM, and they have a minimum party size of 12 people.",
        expected_language="en",
        tool_result=None,
    )
    assert v4.passed is False

    # 4. Spanish drift on English turn
    v5 = verify_reply_faithfulness(
        "Lo siento, pero no podemos cambiar la hora de la reserva.",
        expected_language="en",
        tool_result=None,
    )
    assert v5.passed is False

    # 5. Faithful reply passes cleanly
    v_ok = verify_reply_faithfulness(
        "Your table is confirmed under MV-SF-AD408A for 2026-12-15 at 17:30 (5:30 PM PST).",
        expected_language="en",
        tool_result=ok_booking,
    )
    assert v_ok.passed is True


def test_request_host_callback_asks_for_contact_before_confirming(tmp_path: Path) -> None:
    db_path = tmp_path / "cb.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)

    missing = tools.execute(
        "request_host_callback",
        {"outlet_id": "sf_jackson_sq", "guest_contact": "", "reason": "Dietary questions"},
    )
    assert missing.data["needs_contact"] is True
    assert missing.data["success"] is False
    assert missing.escalate_to_host is True

    provided = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "sf_jackson_sq",
            "guest_contact": "415-555-9988",
            "reason": "Dietary questions",
        },
    )
    assert provided.data["needs_contact"] is False
    assert provided.data["success"] is True


def test_ollama_native_tool_call_parses_structured_arguments() -> None:
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {
        "message": {
            "tool_calls": [
                {
                    "function": {
                        "name": "create_reservation",
                        "arguments": {
                            "outlet_id": "sf_jackson_sq",
                            "reservation_date": "2026-12-18",
                            "start_time": "21:00",
                            "source_timezone": "EST",
                            "party_size": 10,
                        },
                    }
                }
            ]
        }
    }
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.return_value = mock_resp

    with patch("backend.router.httpx.AsyncClient", return_value=mock_client):
        result = asyncio.run(
            try_ollama_native_tool_call(
                user_text="Book me a table for 10 on December 18th at 9 PM EST",
                outlet_id="sf_jackson_sq",
                outlet_tz="America/Los_Angeles",
            )
        )

    assert result is not None
    tool_name, tool_args = result
    assert tool_name == "create_reservation"
    assert tool_args["reservation_date"] == "2026-12-18"
    assert tool_args["source_timezone"] == "EST"
    assert tool_args["party_size"] == 10


def test_tools_execute_handles_json_null_llm_arguments(tmp_path: Path) -> None:
    db_path = tmp_path / "null_args.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)

    res = tools.execute(
        "create_reservation",
        {
            "outlet_id": "sf_jackson_sq",
            "party_size": None,
            "start_time": None,
            "reservation_date": None,
            "guest_name": None,
            "guest_contact": None,
        },
    )
    assert res.data["success"] is True
    assert res.data["reservation"]["party_size"] == 2


def test_malformed_leaked_tool_json_is_salvaged_never_shown_to_guest() -> None:
    leaked = (
        '{"name":"check_availability","parameters{"outlet_id":"nyc_soho",'
        '"reservation_date":"2026-12-18","start_time":"18:00","party_size":7,"source_timezone":"PST"}}'
    )
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"message": {"content": leaked}}
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.return_value = mock_resp

    with patch("backend.router.httpx.AsyncClient", return_value=mock_client):
        result = asyncio.run(
            try_ollama_native_tool_call(
                user_text="I am talking PST not EST",
                outlet_id="nyc_soho",
                outlet_tz="America/New_York",
            )
        )

    assert result is not None
    tool_name, tool_args = result
    assert tool_name == "check_availability"
    assert tool_args["party_size"] == 7
    assert tool_args["source_timezone"] == "PST"

    # Guardrail also blocks raw JSON if it ever reaches synthesis
    v = verify_reply_faithfulness(leaked, expected_language="en", tool_result=None)
    assert v.passed is False


