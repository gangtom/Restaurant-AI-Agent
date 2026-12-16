"""Track B — Cascaded + Routed Voice Pipeline.

Pipeline stages:
    Browser Audio/Text
      -> Faster-Whisper (local STT, lazy-loaded when audio bytes arrive)
      -> IntentRouter (backend/router.py: local Ollama SLM for routine intents;
         gemini-3.8-flash for multi-constraint / allergen / Spanglish reasoning)
      -> ConciergeTools (deterministic NetworkX ontology + atomic SQLite booking)
      -> Kokoro / Piper (local neural TTS, with browser Web Speech fallback signal)
      -> TelemetryManager (structured JSONL + live Glass-Box WebSocket stream)
"""

from __future__ import annotations

import asyncio
import base64
import shutil
import subprocess
import tempfile
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from backend.router import (
    IntentRouter,
    extract_single_us_phone,
    synthesize_with_routed_model,
    try_ollama_native_tool_call,
)
from backend.session_memory import SessionMemory
from backend.telemetry import LatencyBreakdown, TelemetryManager, TurnTelemetry
from backend.tools import ConciergeTools


def _decode_audio_to_16k_float32(file_path: str) -> Any:
    """Decode WebM/MP4/WAV/OGG to 16 kHz mono float32 numpy array.

    Bypasses faster_whisper.audio.decode_audio(), which passes the deprecated
    `metadata_errors="ignore"` kwarg removed in PyAV 17+.
    """
    import numpy as np

    try:
        import av

        resampler = av.AudioResampler(format="s16", layout="mono", rate=16000)
        chunks: list[Any] = []
        with av.open(file_path, mode="r") as container:
            audio_streams = [s for s in container.streams if s.type == "audio"]
            if not audio_streams:
                return np.zeros(0, dtype=np.float32)
            for frame in container.decode(audio_streams[0]):
                for resampled in resampler.resample(frame):
                    chunks.append(resampled.to_ndarray().reshape(-1))
            for resampled in resampler.resample(None):
                chunks.append(resampled.to_ndarray().reshape(-1))
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        pcm16 = np.concatenate(chunks)
        return pcm16.astype(np.float32) / 32768.0
    except Exception:
        # Fallback to system ffmpeg if PyAV fails on a container variant
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-nostdin",
                "-i",
                file_path,
                "-f",
                "s16le",
                "-ac",
                "1",
                "-ar",
                "16000",
                "-",
            ],
            check=True,
            capture_output=True,
        )
        if not proc.stdout:
            return np.zeros(0, dtype=np.float32)
        pcm16 = np.frombuffer(proc.stdout, dtype=np.int16)
        return pcm16.astype(np.float32) / 32768.0


class LocalSTTAdapter:
    """Lazy-loaded Faster-Whisper STT adapter (zero cloud spend)."""

    def __init__(self, model_size: str = "base") -> None:
        self.model_size = model_size
        self._model: Any = None
        self._available: bool | None = None

    @property
    def is_available(self) -> bool:
        if self._available is None:
            try:
                import faster_whisper  # noqa: F401

                self._available = True
            except ImportError:
                self._available = False
        return self._available

    @staticmethod
    def _has_non_latin_or_garbled(text: str) -> bool:
        """Detect non-Latin scripts (Devanagari/CJK/Arabic) or garbled '???' tokens."""
        if not text:
            return False
        if "???" in text or "\ufffd" in text:
            return True
        # Reject non-Latin alphabetic scripts (Devanagari, CJK, Arabic, etc.) while keeping EN/ES accents & punctuation
        non_latin = sum(1 for ch in text if ch.isalpha() and ord(ch) > 0x024F)
        return non_latin > 0

    def transcribe(self, audio_b64: str, mime_type: str = "audio/webm") -> tuple[str, float]:
        t0 = time.perf_counter()
        if not self.is_available:
            return "", round((time.perf_counter() - t0) * 1000.0, 2)

        from faster_whisper import WhisperModel

        if self._model is None:
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")

        suffix = ".webm"
        lower_mime = mime_type.lower()
        if "wav" in lower_mime:
            suffix = ".wav"
        elif "mp4" in lower_mime or "m4a" in lower_mime:
            suffix = ".mp4"
        elif "ogg" in lower_mime:
            suffix = ".ogg"

        # Domain prompt biases Whisper toward Latin-script English & Spanish hospitality vocabulary
        initial_prompt = (
            "Mercer & Vine Hospitality concierge in New York SoHo, San Francisco Jackson Square, "
            "Chicago West Loop, and Miami Brickell. Reservations, menus, allergens, English y Español."
        )

        raw = base64.b64decode(audio_b64)
        with tempfile.NamedTemporaryFile(suffix=suffix, delete=True) as tmp:
            tmp.write(raw)
            tmp.flush()
            audio_np = _decode_audio_to_16k_float32(tmp.name)
            if len(audio_np) == 0:
                return "", round((time.perf_counter() - t0) * 1000.0, 2)
            segments, info = self._model.transcribe(
                audio_np,
                vad_filter=True,
                initial_prompt=initial_prompt,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()

            # PRD §6: Only English ('en') and Spanish ('es') are supported in v1.
            # If Whisper misdetects Hindi/Urdu/etc. (e.g. from dish names like "paneer butter masala")
            # or outputs non-Latin / garbled '???' characters, re-transcribe explicitly in English.
            detected_lang = getattr(info, "language", "en") if info is not None else "en"
            if detected_lang not in ("en", "es") or self._has_non_latin_or_garbled(text):
                en_segments, _ = self._model.transcribe(
                    audio_np,
                    language="en",
                    vad_filter=True,
                    initial_prompt=initial_prompt,
                )
                text = " ".join(seg.text.strip() for seg in en_segments).strip()
        return text, round((time.perf_counter() - t0) * 1000.0, 2)


class LocalTTSAdapter:
    """Local Kokoro / Piper neural TTS adapter (zero cloud spend)."""

    def __init__(self, piper_model_path: str | None = None) -> None:
        self.piper_bin = shutil.which("piper")
        self.piper_model = piper_model_path
        self._kokoro_available: bool | None = None

    @property
    def engine_name(self) -> str:
        if self._check_kokoro():
            return "kokoro"
        if self.piper_bin and self.piper_model and Path(self.piper_model).exists():
            return "piper"
        return "browser_speech_fallback"

    def _check_kokoro(self) -> bool:
        if self._kokoro_available is None:
            try:
                import kokoro  # noqa: F401

                self._kokoro_available = True
            except ImportError:
                self._kokoro_available = False
        return self._kokoro_available

    def synthesize(self, text: str, language: str = "en") -> tuple[str | None, float]:
        """Return (base64_wav_or_none, tts_ms)."""
        t0 = time.perf_counter()
        if self.piper_bin and self.piper_model and Path(self.piper_model).exists():
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=True) as tmp:
                proc = subprocess.run(
                    [self.piper_bin, "--model", self.piper_model, "--output_file", tmp.name],
                    input=text.encode("utf-8"),
                    capture_output=True,
                    check=False,
                    timeout=5,
                )
                if proc.returncode == 0:
                    wav_bytes = Path(tmp.name).read_bytes()
                    return (
                        base64.b64encode(wav_bytes).decode("ascii"),
                        round((time.perf_counter() - t0) * 1000.0, 2),
                    )
        # No local TTS binary/weights installed -> signal frontend to use Web Speech synthesis
        return None, round((time.perf_counter() - t0) * 1000.0, 2)


class CascadedPipeline:
    """Track B orchestrator: Faster-Whisper -> SLM/LLM Router -> Tools -> Kokoro/Piper."""

    def __init__(
        self,
        tools: ConciergeTools,
        telemetry: TelemetryManager,
        force_unrouted: bool = False,
    ) -> None:
        self.tools = tools
        self.telemetry = telemetry
        self.router = IntentRouter(tools=tools)
        self.stt = LocalSTTAdapter()
        self.tts = LocalTTSAdapter()
        self.force_unrouted = force_unrouted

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
        t_start = time.perf_counter()

        # 1. STT Stage (Faster-Whisper auto-detects EN / ES / Spanglish when audio arrives)
        stt_ms = 0.0
        transcript = (user_text or "").strip()
        if not transcript and audio_b64:
            if ws_sender is not None:
                await ws_sender(
                    {"type": "ambient_status", "status": "Transcribing via Faster-Whisper (EN / ES auto-detect)..."}
                )
            transcript, stt_ms = await asyncio.to_thread(
                self.stt.transcribe, audio_b64, audio_mime_type
            )
            if not transcript:
                empty_reply = "I didn't quite catch that — could you please repeat your request?"
                total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
                if ws_sender is not None:
                    await ws_sender(
                        {
                            "type": "assistant_text",
                            "text": empty_reply,
                            "mode": "cascaded",
                            "language": "en",
                            "tts_engine": self.tts.engine_name,
                            "escalate_to_host": False,
                            "reservation": None,
                        }
                    )
                empty_event = TurnTelemetry(
                    session_id=session_id,
                    mode="cascaded",
                    language="en",
                    outlet_id=outlet_id,
                    intent="empty_audio",
                    router_target="stt_empty",
                    routing_reason="Faster-Whisper returned empty transcript (silence or background noise)",
                    ontology_nodes_visited=[],
                    graph_paths=[],
                    safety_verdict="NOT_APPLICABLE",
                    escalate_to_host=False,
                    ttfa_ms=total_ms,
                    latency=LatencyBreakdown(stt_ms=stt_ms, total_ms=total_ms),
                    ambient_status="",
                    user_transcript="",
                )
                telemetry_payload = await self.telemetry.emit(empty_event, ws_sender=ws_sender)
                return {"reply": empty_reply, "audio_b64": None, "telemetry": telemetry_payload}
            if ws_sender is not None:
                await ws_sender({"type": "transcript", "text": transcript})

        # 2. SLM / LLM Intent Routing + Native Ollama Tool-Calling when Ollama is live
        decision = self.router.route(transcript, active_outlet_id=outlet_id, memory=memory)
        native_tool_called = False
        direct_reply_text: str | None = None
        if self.force_unrouted:
            decision.router_target = "gemini-3.8-flash"
            decision.routing_reason = "Unrouted ablation baseline (all turns routed to gemini-3.8-flash)"
        elif decision.router_target == "ollama_slm" and not decision.intent.startswith("allergen_"):
            policy = self.tools.booking.get_outlet_policy(decision.outlet_id)
            outlet_tz = policy.timezone if policy else "America/New_York"
            outlet_summary = (
                f"{policy.name} ({policy.cuisine})" if policy else decision.outlet_id
            )
            native_call = await try_ollama_native_tool_call(
                user_text=transcript,
                outlet_id=decision.outlet_id,
                outlet_tz=outlet_tz,
                memory=memory,
                outlet_summary=outlet_summary,
                language=decision.language,
            )
            if native_call is not None:
                tool_name, tool_args = native_call
                if tool_name == "__direct_reply__":
                    direct_reply_text = str(tool_args.get("text", "")).strip()
                    decision.tool_name = None
                    decision.tool_args = {}
                    decision.routing_reason = "Native Ollama /api/chat direct conversational reply (1-call)"
                else:
                    decision.tool_name = tool_name
                    decision.tool_args = tool_args
                    decision.routing_reason = "Native Ollama /api/chat tool-calling (1-call hybrid)"
                    native_tool_called = True

        # 3. Deterministic Tool Execution (Ontology Graph / Atomic SQLite Booking)
        tool_result = None
        if decision.tool_name:
            # Exact-digit fidelity guard: if the guest's current message contains exactly one
            # unambiguous 10-digit US phone span (e.g. "4-4-3-4-1-2-4-0-3-7"), prevent SLM
            # digit-copying typos like "444-341-2403" while never overriding multi-number turns.
            if decision.tool_name == "request_host_callback":
                exact_phone = extract_single_us_phone(transcript)
                if exact_phone:
                    decision.tool_args["guest_contact"] = exact_phone
            tool_result = self.tools.execute(decision.tool_name, decision.tool_args)
            if memory is not None:
                memory.update_from_tool_result(
                    decision.tool_name, decision.tool_args, tool_result.data
                )
            if ws_sender is not None:
                await ws_sender(
                    {"type": "ambient_status", "status": tool_result.ambient_status}
                )

        # 4. 1-Call Hybrid Output / Routed LLM Synthesis + Faithfulness Guardrail
        if direct_reply_text:
            from backend.router import SynthesisResult

            synth = SynthesisResult(
                reply_text=direct_reply_text,
                llm_ms=round((time.perf_counter() - t_start) * 1000.0 - stt_ms, 2),
                fallback_used=False,
            )
        else:
            synth = await synthesize_with_routed_model(
                user_text=transcript,
                decision=decision,
                tool_result=tool_result,
                memory=memory,
                native_tool_called=native_tool_called,
            )
        reply_text = synth.reply_text
        llm_ms = synth.llm_ms
        fallback_used = synth.fallback_used
        if memory is not None:
            memory.add_turn(transcript, reply_text)

        # 5. Local Neural TTS Stage (Kokoro / Piper or browser speech fallback)
        audio_out_b64, tts_ms = self.tts.synthesize(reply_text, language=decision.language)
        total_ms = round((time.perf_counter() - t_start) * 1000.0, 2)
        ttfa_ms = total_ms

        # 6. Stream Guest View events
        if ws_sender is not None:
            await ws_sender(
                {
                    "type": "assistant_text",
                    "text": reply_text,
                    "mode": "cascaded",
                    "language": decision.language,
                    "tts_engine": self.tts.engine_name,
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

        # 7. Emit mandatory Rule #4 JSONL + live Glass-Box telemetry
        event = TurnTelemetry(
            session_id=session_id,
            mode="cascaded",
            language=decision.language,
            outlet_id=decision.outlet_id,
            intent=decision.intent,
            router_target=decision.router_target,
            routing_reason=decision.routing_reason,
            fallback_used=fallback_used,
            faithfulness_guardrail_triggered=synth.guardrail_triggered,
            faithfulness_violation_reason=synth.guardrail_reason,
            ontology_nodes_visited=tool_result.ontology_nodes_visited if tool_result else [],
            graph_paths=tool_result.graph_paths if tool_result else [],
            safety_verdict=tool_result.safety_verdict if tool_result else "NOT_APPLICABLE",
            escalate_to_host=tool_result.escalate_to_host if tool_result else False,
            ttfa_ms=ttfa_ms,
            latency=LatencyBreakdown(
                stt_ms=stt_ms,
                routing_ms=decision.routing_ms,
                tool_ms=tool_result.latency_ms if tool_result else 0.0,
                llm_ms=llm_ms,
                tts_ms=tts_ms,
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
