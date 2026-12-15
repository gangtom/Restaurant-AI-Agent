"""Pytest verification suite for FastAPI WebSocket, Track A/B pipelines, Router, and Telemetry."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.router import IntentRouter, detect_language
from backend.tools import ConciergeTools
from data.seed_restaurants import seed_database


@pytest.fixture()
def app_client(tmp_path: Path) -> tuple[TestClient, Path]:
    db_path = tmp_path / "mercer_vine_ws.db"
    telemetry_path = tmp_path / "telemetry.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    app = create_app(db_path=db_path, telemetry_path=telemetry_path)
    return TestClient(app), telemetry_path


def test_health_and_outlets_endpoints(app_client: tuple[TestClient, Path]) -> None:
    client, _ = app_client
    health = client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert set(body["modes"]) == {"native", "cascaded"}

    outlets = client.get("/api/outlets")
    assert outlets.status_code == 200
    assert len(outlets.json()["outlets"]) == 4


def test_router_slm_offload_and_language_detection(tmp_path: Path) -> None:
    db_path = tmp_path / "router_test.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    router = IntentRouter(tools=ConciergeTools(db_path=db_path))

    assert detect_language("What are your hours in New York?") == "en"
    assert detect_language("¿Qué platos no tienen lácteos ocultos en Miami?") == "es"
    assert detect_language("Hola, I want to book una mesa para 4 people tonight") == "spanglish"

    # Routine queries -> local Ollama SLM
    routine_queries = [
        "What is the dress code in New York SoHo?",
        "What are your dinner hours in San Francisco?",
        "Do you have valet parking in Chicago?",
        "Book a table for 4 at 7:30 PM tomorrow in New York",
    ]
    slm_routed = sum(
        1 for q in routine_queries if router.route(q).router_target == "ollama_slm"
    )
    assert slm_routed / len(routine_queries) >= 0.60

    # Complex / allergen / Spanglish queries -> Gemini 3.8 Flash
    allergen_decision = router.route(
        "I'm severely allergic to tree nuts and shellfish — what mains are safe in Chicago?"
    )
    assert allergen_decision.router_target == "gemini-3.8-flash"
    assert allergen_decision.tool_name == "find_safe_dishes"

    spanglish_decision = router.route(
        "Hola, I want to book una mesa para 4 people tonight in Miami"
    )
    assert spanglish_decision.language == "spanglish"
    assert spanglish_decision.router_target == "gemini-3.8-flash"


def test_websocket_dual_mode_safety_and_jsonl_telemetry(
    app_client: tuple[TestClient, Path],
) -> None:
    client, telemetry_path = app_client

    with client.websocket_connect("/ws/concierge") as ws:
        ready = ws.receive_json()
        assert ready["type"] == "session_ready"
        assert ready["mode"] == "cascaded"

        # 1. Track B (Cascaded): Chicago shared-fryer shellfish query -> MUST abstain & escalate
        ws.send_json(
            {
                "type": "user_text",
                "outlet_id": "chi_west_loop",
                "text": "Are the Hand-Cut Duck Fat Fries safe for a shellfish allergy in Chicago?",
            }
        )
        events = []
        while True:
            ev = ws.receive_json()
            events.append(ev)
            if ev["type"] == "telemetry":
                break

        types = [e["type"] for e in events]
        assert "ambient_status" in types
        assert "assistant_text" in types
        assert "safety_escalation" in types

        cascaded_tel = events[-1]["payload"]
        assert cascaded_tel["mode"] == "cascaded"
        assert cascaded_tel["router_target"] == "gemini-3.8-flash"
        assert cascaded_tel["safety_verdict"] == "ABSTAIN_HIGH_CROSS_CONTACT"
        assert cascaded_tel["escalate_to_host"] is True
        assert "station:chi_shared_fryer" in cascaded_tel["ontology_nodes_visited"]
        assert cascaded_tel["ttfa_ms"] >= 0

        # 2. Switch to Track A (Native Audio) + Spanish hidden dairy query
        ws.send_json({"type": "mode_switch", "mode": "native"})
        mode_ack = ws.receive_json()
        assert mode_ack == {"type": "mode_updated", "mode": "native"}

        ws.send_json(
            {
                "type": "user_text",
                "outlet_id": "mia_brickell",
                "text": "¿Qué platos no tienen lácteos ocultos en Miami?",
            }
        )
        native_events = []
        while True:
            ev = ws.receive_json()
            native_events.append(ev)
            if ev["type"] == "telemetry":
                break

        native_tel = native_events[-1]["payload"]
        assert native_tel["mode"] == "native"
        assert native_tel["language"] == "es"
        assert native_tel["router_target"] == "gemini-4-live"
        assert len(native_tel["ontology_nodes_visited"]) > 0
        assert native_tel["ttfa_ms"] >= 0

        # 3. Barge-in interrupt test
        ws.send_json({"type": "barge_in"})
        ack = ws.receive_json()
        assert ack["type"] == "barge_in_ack"

    # Verify Rule #4 JSONL file on disk
    assert telemetry_path.exists()
    lines = [json.loads(line) for line in telemetry_path.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 2
    required_keys = {
        "mode",
        "language",
        "router_target",
        "ontology_nodes_visited",
        "safety_verdict",
        "ttfa_ms",
    }
    for rec in lines:
        assert required_keys.issubset(rec.keys())
