"""Track A — Native Speech-to-Speech Pipeline using Gemini Live API (gemini-4-live).

Connects browser WebSocket audio/text turns to gemini-4-live with deterministic
tool-calling wired to ConciergeTools (ontology_engine + booking_engine).
Gracefully falls back to deterministic grounded tool execution when
GEMINI_API_KEY is not configured, while still emitting full Rule #4 telemetry.
"""

from __future__ import annotations

import base64
import logging
import os
import time
from collections.abc import Awaitable, Callable
from typing import Any

from backend.guardrails import verify_reply_faithfulness
from backend.router import IntentRouter, format_grounded_response
from backend.session_memory import SessionMemory
from backend.telemetry import LatencyBreakdown, TelemetryManager, TurnTelemetry
from backend.tools import ConciergeTools

logger = logging.getLogger(__name__)
GEMINI_LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-4-live")

NATIVE_SYSTEM_INSTRUCTION = (
    "You are the Mercer & Vine Hospitality luxury voice concierge across New York (SoHo), "
    "San Francisco (Jackson Square), Chicago (West Loop), and Miami (Brickell). "
    "Speak warmly and concisely in English, Spanish, or Spanglish matching the guest. "
    "CRITICAL SAFETY RULE: Never answer allergen, dietary, or cross-contact questions from memory. "
    "Always call check_dish_safety or find_safe_dishes. If risk is ambiguous or high_cross_contact, "
    "abstain and escalate to the human host."
)


class NativeLivePipeline:
    """Track A orchestrator backed by Gemini Live API (gemini-4-live)."""

    def __init__(
        self,
        tools: ConciergeTools,
        telemetry: TelemetryManager,
    ) -> None:
        self.tools = tools
        self.telemetry = telemetry
        self.intent_helper = IntentRouter(tools=tools)

    async def process_turn(
        self,
        session_id: str,
        outlet_id: str,
        user_text: str | None = None,
        audio_b64: str | None = None,
        audio_mime_type: str = "audio/webm",
        ws_sender: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        memory: SessionMemory | None = None,
    ) -> dict[str, Any]:
        """Process a single Native Live turn, stream events, and emit JSONL telemetry."""
        t_start = time.perf_counter()
        transcript = (user_text or "").strip()

        # Pre-classify to determine outlet/language & execute deterministic tool if needed
        decision = self.intent_helper.route(
            transcript or "Hello", active_outlet_id=outlet_id, memory=memory
        )

        # 1. Emit ambient status card before tool execution
        if ws_sender is not None and decision.tool_name:
            await ws_sender(
                {
                    "type": "ambient_status",
                    "status": f"Connecting to {GEMINI_LIVE_MODEL} · {decision.outlet_id}...",
                }
            )

        # 2. Execute deterministic tool first so safety & DB state are always grounded
        tool_result = None
        if decision.tool_name:
            tool_result = self.tools.execute(decision.tool_name, decision.tool_args)
            if memory is not None:
                memory.update_from_tool_result(
                    decision.tool_name, decision.tool_args, tool_result.data
                )
            if ws_sender is not None:
                await ws_sender(
                    {"type": "ambient_status", "status": tool_result.ambient_status}
                )

        # 3. Attempt Gemini Live API (gemini-4-live) when API key is configured
        reply_text = ""
        audio_out_b64: str | None = None
        fallback_used = False
        t_llm = time.perf_counter()

        api_key = os.getenv("GEMINI_API_KEY")
        if api_key and not (
            tool_result
            and tool_result.escalate_to_host
            and tool_result.safety_verdict.startswith("ABSTAIN")
        ):
            try:
                history_text = memory.format_history() if memory else ""
                reply_text, audio_out_b64 = await self._run_gemini_live_turn(
                    api_key=api_key,
                    transcript=transcript,
                    audio_b64=audio_b64,
                    tool_data=tool_result.data if tool_result else {},
                    history_text=history_text,
                )
            except (RuntimeError, OSError, ValueError) as exc:
                logger.debug("Gemini Live unavailable (%s); using grounded fallback.", exc)
                fallback_used = True
        else:
            fallback_used = not bool(api_key)

        guardrail_triggered = False
        guardrail_reason = ""
        if reply_text:
            verdict = verify_reply_faithfulness(
                reply_text=reply_text,
                expected_language=decision.language,
                tool_result=tool_result,
            )
            if not verdict.passed:
                guardrail_triggered = True
                guardrail_reason = verdict.violation_reason
                reply_text = format_grounded_response(decision, tool_result)
        else:
            reply_text = format_grounded_response(decision, tool_result)

        if memory is not None:
            memory.add_turn(transcript, reply_text)

        llm_ms = round((time.perf_counter() - t_llm) * 1000.0, 2)
        ttfa_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        # 4. Stream assistant reply & optional audio to Guest View
        if ws_sender is not None:
            await ws_sender(
                {
                    "type": "assistant_text",
                    "text": reply_text,
                    "mode": "native",
                    "language": decision.language,
                    "escalate_to_host": bool(tool_result and tool_result.escalate_to_host),
                    "tool_name": tool_result.tool_name if tool_result else None,
                    "tool_data": tool_result.data if tool_result else {},
                    "reservation": (
                        tool_result.data.get("reservation")
                        if tool_result and tool_result.tool_name == "create_reservation"
                        else None
                    ),
                }
            )
            if audio_out_b64:
                await ws_sender(
                    {
                        "type": "assistant_audio",
                        "audio_b64": audio_out_b64,
                        "mime_type": "audio/pcm;rate=24000",
                    }
                )
            if tool_result and tool_result.escalate_to_host:
                await ws_sender(
                    {
                        "type": "safety_escalation",
                        "verdict": tool_result.safety_verdict,
                        "message": reply_text,
                    }
                )

        # 5. Emit mandatory Rule #4 JSONL + live Glass-Box telemetry
        event = TurnTelemetry(
            session_id=session_id,
            mode="native",
            language=decision.language,
            outlet_id=decision.outlet_id,
            intent=decision.intent,
            router_target=GEMINI_LIVE_MODEL,
            routing_reason="Track A: Native Speech-to-Speech via Gemini Live API",
            fallback_used=fallback_used,
            faithfulness_guardrail_triggered=guardrail_triggered,
            faithfulness_violation_reason=guardrail_reason,
            ontology_nodes_visited=tool_result.ontology_nodes_visited if tool_result else [],
            graph_paths=tool_result.graph_paths if tool_result else [],
            safety_verdict=tool_result.safety_verdict if tool_result else "NOT_APPLICABLE",
            escalate_to_host=tool_result.escalate_to_host if tool_result else False,
            ttfa_ms=ttfa_ms,
            latency=LatencyBreakdown(
                stt_ms=0.0,
                routing_ms=decision.routing_ms,
                tool_ms=tool_result.latency_ms if tool_result else 0.0,
                llm_ms=llm_ms,
                tts_ms=0.0,
                total_ms=ttfa_ms,
            ),
            ambient_status=tool_result.ambient_status if tool_result else "",
            user_transcript=transcript,
        )
        telemetry_payload = await self.telemetry.emit(event, ws_sender=ws_sender)
        return {
            "reply": reply_text,
            "audio_b64": audio_out_b64,
            "telemetry": telemetry_payload,
        }

    async def _run_gemini_live_turn(
        self,
        api_key: str,
        transcript: str,
        audio_b64: str | None,
        tool_data: dict[str, Any],
        history_text: str = "",
    ) -> tuple[str, str | None]:
        """Execute a live session turn against Gemini Live API (gemini-4-live)."""
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key)
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO", "TEXT"],
            system_instruction=NATIVE_SYSTEM_INSTRUCTION,
        )
        text_chunks: list[str] = []
        audio_chunks: list[bytes] = []

        async with client.aio.live.connect(model=GEMINI_LIVE_MODEL, config=config) as session:
            if audio_b64:
                raw_audio = base64.b64decode(audio_b64)
                await session.send_realtime_input(
                    audio=types.Blob(data=raw_audio, mime_type="audio/pcm;rate=16000")
                )
            history_prefix = f"Conversation history:\n{history_text}\n\n" if history_text else ""
            prompt = f"{history_prefix}Guest said: {transcript}\nVerified tool context: {tool_data}"
            await session.send_client_content(
                turns=types.Content(role="user", parts=[types.Part(text=prompt)]),
                turn_complete=True,
            )
            async for msg in session.receive():
                sc = getattr(msg, "server_content", None)
                if sc and getattr(sc, "model_turn", None):
                    for part in sc.model_turn.parts:
                        if getattr(part, "text", None):
                            text_chunks.append(part.text)
                        if getattr(part, "inline_data", None) and part.inline_data.data:
                            audio_chunks.append(part.inline_data.data)
                if sc and getattr(sc, "turn_complete", False):
                    break

        combined_audio = (
            base64.b64encode(b"".join(audio_chunks)).decode("ascii") if audio_chunks else None
        )
        return "".join(text_chunks).strip(), combined_audio
