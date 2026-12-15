"""Structured JSONL telemetry & live Glass-Box Inspector streaming.

Enforces GEMINI.md Rule #4 (Telemetry First):
Every turn in both Native and Cascaded modes emits a structured JSONL record
containing mode, language, router_target, ontology_nodes_visited,
safety_verdict, and ttfa_ms.
"""

from __future__ import annotations

import json
import threading
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_TELEMETRY_PATH = Path(__file__).resolve().parent.parent / "logs" / "telemetry.jsonl"


class LatencyBreakdown(BaseModel):
    stt_ms: float = 0.0
    routing_ms: float = 0.0
    tool_ms: float = 0.0
    llm_ms: float = 0.0
    tts_ms: float = 0.0
    total_ms: float = 0.0


class TurnTelemetry(BaseModel):
    turn_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    session_id: str
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())
    mode: Literal["native", "cascaded"]
    language: Literal["en", "es", "spanglish"]
    outlet_id: str
    intent: str = "general"
    router_target: str
    routing_reason: str = ""
    fallback_used: bool = False
    faithfulness_guardrail_triggered: bool = False
    faithfulness_violation_reason: str = ""
    ontology_nodes_visited: list[str] = Field(default_factory=list)
    graph_paths: list[list[str]] = Field(default_factory=list)
    safety_verdict: str = "NOT_APPLICABLE"
    escalate_to_host: bool = False
    ttfa_ms: float
    latency: LatencyBreakdown = Field(default_factory=LatencyBreakdown)
    ambient_status: str = ""
    user_transcript: str = ""


class TelemetryManager:
    """Thread-safe JSONL writer and live async streamer for turn telemetry."""

    def __init__(self, log_path: Path | str = DEFAULT_TELEMETRY_PATH) -> None:
        self.log_path = Path(log_path)
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, event: TurnTelemetry) -> dict[str, Any]:
        """Persist a single TurnTelemetry record to JSONL and return its dict."""
        payload = event.model_dump()
        line = json.dumps(payload, ensure_ascii=False)
        with self._lock:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return payload

    async def emit(
        self,
        event: TurnTelemetry,
        ws_sender: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
    ) -> dict[str, Any]:
        """Persist telemetry to JSONL and stream it live over WebSocket if connected."""
        payload = self.record(event)
        if ws_sender is not None:
            await ws_sender({"type": "telemetry", "payload": payload})
        return payload

    def read_recent(self, limit: int = 50) -> list[dict[str, Any]]:
        """Read the most recent JSONL telemetry records."""
        if not self.log_path.exists():
            return []
        with self._lock:
            lines = self.log_path.read_text(encoding="utf-8").splitlines()
        records: list[dict[str, Any]] = []
        for line in lines[-limit:]:
            line = line.strip()
            if not line:
                continue
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return records
