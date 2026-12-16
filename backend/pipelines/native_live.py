"""Track A — Native Speech-to-Speech Pipeline using Gemini Live API (gemini-4-live).

Connects browser WebSocket audio/text turns to gemini-4-live over the v1beta
Live WebSocket API with native audio output (`Modality.AUDIO`), input/output
transcriptions, and native asynchronous tool calling wired to ConciergeTools
(ontology_engine + booking_engine).

Gracefully falls back to deterministic grounded tool execution when
GEMINI_API_KEY is not configured or the upstream Live API is unreachable, while
still emitting full Rule #4 telemetry and enforcing Rule #2 allergen safety.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
import tempfile
import time
import wave
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from backend.guardrails import verify_reply_faithfulness
from backend.ontology_engine import normalize_outlet_id
from backend.pipelines.cascaded import _decode_audio_to_16k_float32
from backend.router import (
    IntentRouter,
    extract_single_us_phone,
    format_grounded_response,
)
from backend.session_memory import SessionMemory
from backend.telemetry import LatencyBreakdown, TelemetryManager, TurnTelemetry
from backend.tools import ConciergeTools, ToolExecutionResult

logger = logging.getLogger(__name__)
GEMINI_LIVE_MODEL = os.getenv("GEMINI_LIVE_MODEL", "gemini-4-live")
GEMINI_LIVE_VOICE = os.getenv("GEMINI_LIVE_VOICE", "Aoede")


def _get_gemini_live_model() -> str:
    return os.getenv("GEMINI_LIVE_MODEL", GEMINI_LIVE_MODEL)


def _get_gemini_live_voice() -> str:
    return os.getenv("GEMINI_LIVE_VOICE", GEMINI_LIVE_VOICE)


def _pcm16_to_wav_bytes(
    pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1
) -> bytes:
    """Wrap raw signed 16-bit little-endian PCM bytes in a playable WAV container."""
    if not pcm_bytes:
        return b""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


def _decode_browser_audio_to_16k_pcm16(
    audio_b64: str, mime_type: str = "audio/webm"
) -> bytes:
    """Convert browser MediaRecorder WebM/MP4/WAV/OGG base64 audio to 16 kHz mono PCM16."""
    lower_mime = mime_type.lower()
    raw = base64.b64decode(audio_b64)
    if not raw:
        return b""
    if "pcm" in lower_mime:
        return raw

    import numpy as np

    suffix = ".webm"
    if "wav" in lower_mime:
        suffix = ".wav"
    elif "mp4" in lower_mime or "m4a" in lower_mime:
        suffix = ".mp4"
    elif "ogg" in lower_mime:
        suffix = ".ogg"

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
        tmp.write(raw)
        tmp.flush()
        audio_np = _decode_audio_to_16k_float32(tmp.name)
        if len(audio_np) == 0:
            return b""
        pcm16 = (np.clip(audio_np, -1.0, 1.0) * 32767.0).astype(np.int16)
        return pcm16.tobytes()


def _build_native_system_instruction(
    outlet_id: str,
    outlet_summary: str,
    outlet_tz: str,
    memory: SessionMemory | None = None,
) -> str:
    """Build dynamic Maître D' system instruction grounded in calendar & session state."""
    today = date.today()
    booking_window_end = (today + timedelta(days=59)).isoformat()
    one_week_out = (today + timedelta(days=7)).isoformat()
    two_weeks_out = (today + timedelta(days=14)).isoformat()
    one_month_out = (today + timedelta(days=30)).isoformat()
    calendar_map = ", ".join(
        f"{(today + timedelta(days=i)).strftime('%a')}={(today + timedelta(days=i)).isoformat()}"
        for i in range(7)
    )

    code_hint = (
        f"Active confirmation code in session: {memory.last_confirmation_code}."
        if memory and memory.last_confirmation_code
        else "No active table reservation confirmation code in session yet."
    )
    allergen_hint = (
        f"Remembered guest allergens: {memory.active_allergens} (severity={memory.severity})."
        if memory and memory.active_allergens
        else "No guest allergens recorded yet."
    )
    callback_hint = (
        f"Active host callback ALREADY scheduled in session: contact={memory.last_callback['guest_contact']}, "
        f"outlet={memory.last_callback['outlet_id']}, reason='{memory.last_callback['reason']}'."
        if memory and memory.last_callback
        else "No host callback scheduled yet."
    )

    history_block = ""
    if memory and memory.history:
        recent = memory.history[-12:]
        lines = [
            f"{'Guest' if e['role'] == 'guest' else 'Concierge'}: {e['text']}"
            for e in recent
        ]
        history_block = "\nRecent conversation:\n" + "\n".join(lines)

    return (
        f"You are the Mercer & Vine Hospitality luxury voice concierge for {outlet_summary} "
        f"(active outlet_id={outlet_id}, timezone={outlet_tz}) across New York (SoHo), "
        "San Francisco (Jackson Square), Chicago (West Loop), and Miami (Brickell).\n"
        f"Today is {today.strftime('%A')}, {today.isoformat()}. "
        f"Reservations are open 60 days (2 months) in advance (through {booking_window_end}). "
        f"Reference dates: 1 week from now={one_week_out}, 2 weeks from now={two_weeks_out}, "
        f"1 month from now={one_month_out}. Upcoming 7-day calendar: {calendar_map}.\n"
        f"Session memory: {code_hint} {callback_hint} {allergen_hint}\n"
        "TONE & LANGUAGE: Speak with the warmth, grace, and unhurried poise of a Michelin-starred "
        "Maître D' in 1-2 concise sentences. Match the guest's language naturally in English, "
        "Spanish, or Spanglish. Format US phone numbers cleanly as XXX-XXX-XXXX.\n"
        "CRITICAL SAFETY RULE: NEVER answer allergen, dietary safety, or cross-contamination "
        "questions from memory. ALWAYS call `check_dish_safety` (for a specific dish) or "
        "`find_safe_dishes` (for safe menu options). If a tool returns `ABSTAIN_*` or "
        "`escalate_to_host=true`, abstain immediately from recommending the dish and inform the "
        "guest you are connecting them with our dining room host and chef.\n"
        "TOOL GUIDELINES: Use `browse_menu` for general dietary/lifestyle browsing (vegetarian, "
        "vegan, halal, kid-friendly, spice level, calories, pairings); `check_availability` for "
        "read-only table checks; `create_reservation`, `get_reservation`, `modify_reservation`, "
        "`cancel_reservation` for bookings; `get_outlet_policy` for hours/dress code/valet/PDR; "
        "and `request_host_callback` whenever the guest asks for a callback or updates their "
        f"callback phone number.{history_block}"
    )


@dataclass
class LiveTurnOutput:
    reply_text: str
    wav_audio_b64: str | None
    user_transcript: str = ""
    executed_tools: list[ToolExecutionResult] = field(default_factory=list)
    first_audio_ms: float | None = None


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
        live_model = _get_gemini_live_model()
        resolved_outlet = normalize_outlet_id(outlet_id) or outlet_id
        transcript = (user_text or "").strip()

        policy = self.tools.booking.get_outlet_policy(resolved_outlet)
        outlet_tz = policy.timezone if policy else "America/New_York"
        outlet_summary = f"{policy.name} ({policy.cuisine})" if policy else resolved_outlet

        reply_text = ""
        audio_out_b64: str | None = None
        fallback_used = False
        guardrail_triggered = False
        guardrail_reason = ""
        executed_tools: list[ToolExecutionResult] = []
        tool_result: ToolExecutionResult | None = None
        decision = None
        ttfa_ms = 0.0
        t_llm = time.perf_counter()
        live_succeeded = False

        api_key = os.getenv("GEMINI_API_KEY")
        if api_key:
            pcm16_in: bytes | None = None
            if audio_b64 and not transcript:
                pcm16_in = await asyncio.to_thread(
                    _decode_browser_audio_to_16k_pcm16, audio_b64, audio_mime_type
                )
                if not pcm16_in:
                    empty_reply = "I didn't quite catch that — could you please repeat your request?"
                    total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                    if ws_sender is not None:
                        await ws_sender(
                            {
                                "type": "assistant_text",
                                "text": empty_reply,
                                "mode": "native",
                                "language": "en",
                                "tts_engine": "browser_speech_fallback",
                                "escalate_to_host": False,
                                "reservation": None,
                            }
                        )
                    empty_event = TurnTelemetry(
                        session_id=session_id,
                        mode="native",
                        language="en",
                        outlet_id=resolved_outlet,
                        intent="empty_audio",
                        router_target=live_model,
                        routing_reason="Native audio stream contained no audible speech",
                        ontology_nodes_visited=[],
                        graph_paths=[],
                        safety_verdict="NOT_APPLICABLE",
                        escalate_to_host=False,
                        ttfa_ms=total_ms,
                        latency=LatencyBreakdown(total_ms=total_ms),
                        ambient_status="",
                        user_transcript="",
                    )
                    telemetry_payload = await self.telemetry.emit(empty_event, ws_sender=ws_sender)
                    return {
                        "reply": empty_reply,
                        "audio_b64": None,
                        "telemetry": telemetry_payload,
                    }

            if ws_sender is not None:
                await ws_sender(
                    {"type": "ambient_status", "status": f"Speaking with {live_model}..."}
                )

            try:
                live_out = await asyncio.wait_for(
                    self._run_gemini_live_turn(
                        api_key=api_key,
                        live_model=live_model,
                        outlet_id=resolved_outlet,
                        outlet_summary=outlet_summary,
                        outlet_tz=outlet_tz,
                        transcript=transcript,
                        pcm16_in=pcm16_in,
                        ws_sender=ws_sender,
                        memory=memory,
                        t_start=t_start,
                    ),
                    timeout=25.0,
                )
                live_succeeded = True
                transcript = transcript or live_out.user_transcript.strip()
                if not user_text and transcript and ws_sender is not None:
                    await ws_sender({"type": "transcript", "text": transcript})

                decision = self.intent_helper.route(
                    transcript or "Hello", active_outlet_id=resolved_outlet, memory=memory
                )
                reply_text = live_out.reply_text.strip()
                audio_out_b64 = live_out.wav_audio_b64
                executed_tools = list(live_out.executed_tools)

                # Rule #2 Zero-Hallucination Allergen Safety Net:
                # Never trust parametric allergen answers if Gemini Live skipped ontology tools.
                called_allergen_tool = any(
                    t.tool_name in ("check_dish_safety", "find_safe_dishes")
                    for t in executed_tools
                )
                if decision.intent.startswith("allergen_") and not called_allergen_tool and decision.tool_name:
                    safety_res = self.tools.execute(decision.tool_name, decision.tool_args)
                    executed_tools.append(safety_res)
                    if memory is not None:
                        memory.update_from_tool_result(
                            decision.tool_name, decision.tool_args, safety_res.data
                        )
                    if ws_sender is not None:
                        await ws_sender(
                            {"type": "ambient_status", "status": safety_res.ambient_status}
                        )
                    is_unsafe_or_abstain = safety_res.escalate_to_host or (
                        safety_res.safety_verdict != "SAFE"
                    )
                    if is_unsafe_or_abstain or not reply_text:
                        reply_text = format_grounded_response(decision, safety_res)
                        audio_out_b64 = None
                        guardrail_triggered = True
                        guardrail_reason = (
                            "Rule #2 safety net: Gemini Live skipped deterministic ontology tool"
                        )

                # Pick primary tool_result (prefer any escalating or allergen tool, else last executed)
                for res in executed_tools:
                    if res.escalate_to_host or res.tool_name in (
                        "check_dish_safety",
                        "find_safe_dishes",
                    ):
                        tool_result = res
                        break
                if tool_result is None and executed_tools:
                    tool_result = executed_tools[-1]

                # Faithfulness guardrail check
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
                        audio_out_b64 = None
                elif tool_result and tool_result.escalate_to_host and tool_result.safety_verdict.startswith("ABSTAIN"):
                    reply_text = format_grounded_response(decision, tool_result)
                    audio_out_b64 = None
                elif not reply_text:
                    reply_text = format_grounded_response(decision, tool_result)

                ttfa_ms = (
                    live_out.first_audio_ms
                    if live_out.first_audio_ms is not None
                    else round((time.perf_counter() - t_start) * 1000.0, 2)
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("Gemini Live unavailable (%s); using grounded fallback.", exc)
                live_succeeded = False

        # Offline / Error Deterministic Fallback branch
        if not live_succeeded:
            fallback_used = True
            decision = self.intent_helper.route(
                transcript or "Hello", active_outlet_id=resolved_outlet, memory=memory
            )
            if ws_sender is not None and decision.tool_name:
                await ws_sender(
                    {
                        "type": "ambient_status",
                        "status": f"Connecting to {live_model} · {decision.outlet_id}...",
                    }
                )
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
            reply_text = format_grounded_response(decision, tool_result)
            audio_out_b64 = None
            ttfa_ms = round((time.perf_counter() - t_start) * 1000.0, 2)

        assert decision is not None
        if memory is not None:
            memory.add_turn(transcript, reply_text)

        llm_ms = round((time.perf_counter() - t_llm) * 1000.0, 2)
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        tts_engine = "gemini_live_native" if audio_out_b64 else "browser_speech_fallback"

        # Stream assistant reply & WAV audio to Guest View
        if ws_sender is not None:
            await ws_sender(
                {
                    "type": "assistant_text",
                    "text": reply_text,
                    "mode": "native",
                    "language": decision.language,
                    "tts_engine": tts_engine,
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
                        "mime_type": "audio/wav",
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

        # Emit mandatory Rule #4 JSONL + live Glass-Box telemetry (strictly LAST event)
        event = TurnTelemetry(
            session_id=session_id,
            mode="native",
            language=decision.language,
            outlet_id=decision.outlet_id,
            intent=decision.intent,
            router_target=live_model,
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
                total_ms=total_ms,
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
        live_model: str,
        outlet_id: str,
        outlet_summary: str,
        outlet_tz: str,
        transcript: str,
        pcm16_in: bytes | None,
        ws_sender: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        memory: SessionMemory | None = None,
        t_start: float | None = None,
    ) -> LiveTurnOutput:
        """Execute a live session turn against Gemini Live API (v1beta, AUDIO + transcriptions + tools)."""
        from google import genai
        from google.genai import types

        turn_t0 = t_start if t_start is not None else time.perf_counter()
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

        decls = [
            types.FunctionDeclaration(
                name=t["function"]["name"],
                description=t["function"]["description"],
                parameters=t["function"]["parameters"],
            )
            for t in ConciergeTools.ollama_tool_schemas()
        ]
        sys_instruction = _build_native_system_instruction(
            outlet_id=outlet_id,
            outlet_summary=outlet_summary,
            outlet_tz=outlet_tz,
            memory=memory,
        )
        config = types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            tools=[types.Tool(function_declarations=decls)],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=_get_gemini_live_voice()
                    )
                )
            ),
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            system_instruction=sys_instruction,
        )

        input_transcript_parts: list[str] = []
        output_transcript_parts: list[str] = []
        fallback_text_parts: list[str] = []
        audio_chunks: list[bytes] = []
        executed_tools: list[ToolExecutionResult] = []
        first_audio_ms: float | None = None
        current_user_transcript = transcript

        async with client.aio.live.connect(model=live_model, config=config) as session:
            if pcm16_in:
                chunk_size = 16000
                for offset in range(0, len(pcm16_in), chunk_size):
                    chunk = pcm16_in[offset : offset + chunk_size]
                    await session.send_realtime_input(
                        audio=types.Blob(data=chunk, mime_type="audio/pcm;rate=16000")
                    )
                await session.send_realtime_input(audio_stream_end=True)
            else:
                await session.send_client_content(
                    turns=types.Content(
                        role="user", parts=[types.Part(text=transcript or "Hello")]
                    ),
                    turn_complete=True,
                )

            async for msg in session.receive():
                tc = getattr(msg, "tool_call", None)
                if tc and getattr(tc, "function_calls", None):
                    fn_responses: list[types.FunctionResponse] = []
                    for fc in tc.function_calls:
                        fc_name = str(getattr(fc, "name", "") or "").strip()
                        raw_args = getattr(fc, "args", None)
                        fc_args = dict(raw_args) if isinstance(raw_args, dict) else {}
                        fc_args.setdefault("outlet_id", outlet_id)

                        if fc_name == "request_host_callback":
                            exact_phone = extract_single_us_phone(current_user_transcript)
                            if exact_phone:
                                fc_args["guest_contact"] = exact_phone

                        res = self.tools.execute(fc_name, fc_args)
                        if memory is not None:
                            memory.update_from_tool_result(fc_name, fc_args, res.data)
                        if ws_sender is not None:
                            await ws_sender(
                                {"type": "ambient_status", "status": res.ambient_status}
                            )
                        executed_tools.append(res)
                        fn_responses.append(
                            types.FunctionResponse(
                                id=getattr(fc, "id", None),
                                name=fc_name,
                                response=res.data,
                            )
                        )
                    await session.send_tool_response(function_responses=fn_responses)

                sc = getattr(msg, "server_content", None)
                if sc:
                    in_tr = getattr(sc, "input_transcription", None)
                    if in_tr and getattr(in_tr, "text", None):
                        input_transcript_parts.append(in_tr.text)
                        current_user_transcript = "".join(input_transcript_parts).strip()

                    out_tr = getattr(sc, "output_transcription", None)
                    if out_tr and getattr(out_tr, "text", None):
                        output_transcript_parts.append(out_tr.text)

                    model_turn = getattr(sc, "model_turn", None)
                    if model_turn and getattr(model_turn, "parts", None):
                        for part in model_turn.parts:
                            if getattr(part, "text", None):
                                fallback_text_parts.append(part.text)
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                if first_audio_ms is None:
                                    first_audio_ms = round(
                                        (time.perf_counter() - turn_t0) * 1000.0, 2
                                    )
                                audio_chunks.append(inline.data)

                    if getattr(sc, "turn_complete", False):
                        break

        wav_bytes = _pcm16_to_wav_bytes(b"".join(audio_chunks), sample_rate=24000, channels=1)
        wav_b64 = base64.b64encode(wav_bytes).decode("ascii") if wav_bytes else None
        reply_text = "".join(output_transcript_parts).strip() or "".join(
            fallback_text_parts
        ).strip()
        user_transcript = "".join(input_transcript_parts).strip()

        return LiveTurnOutput(
            reply_text=reply_text,
            wav_audio_b64=wav_b64,
            user_transcript=user_transcript,
            executed_tools=executed_tools,
            first_audio_ms=first_audio_ms,
        )
