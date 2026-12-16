"""FastAPI WebSocket Backend for Mercer & Vine Hospitality — Multilingual Voice Concierge.

Supports both toggleable voice pipelines behind a single WebSocket interface:
- Track A (native): backend/pipelines/native_live.py (gemini-4-live)
- Track B (cascaded): backend/pipelines/cascaded.py (Faster-Whisper -> Router -> Kokoro/Piper)
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

load_dotenv()

from backend.booking_engine import DEFAULT_DB_PATH
from backend.ontology_engine import normalize_outlet_id
from backend.pipelines.cascaded import CascadedPipeline
from backend.pipelines.native_live import NativeLivePipeline
from backend.session_memory import SessionMemory
from backend.telemetry import DEFAULT_TELEMETRY_PATH, TelemetryManager
from backend.tools import ConciergeTools

FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"


def create_app(
    db_path: Path | str = DEFAULT_DB_PATH,
    telemetry_path: Path | str = DEFAULT_TELEMETRY_PATH,
    force_unrouted: bool = False,
) -> FastAPI:
    app = FastAPI(
        title="Mercer & Vine Hospitality — Multilingual Voice Concierge",
        version="1.0.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    tools = ConciergeTools(db_path=db_path)
    telemetry = TelemetryManager(log_path=telemetry_path)
    native_pipeline = NativeLivePipeline(tools=tools, telemetry=telemetry)
    cascaded_pipeline = CascadedPipeline(
        tools=tools, telemetry=telemetry, force_unrouted=force_unrouted
    )

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "service": "mercer-and-vine-concierge",
            "modes": ["native", "cascaded"],
            "capabilities": {
                "gemini_api_configured": bool(os.getenv("GEMINI_API_KEY")),
                "faster_whisper_available": cascaded_pipeline.stt.is_available,
                "tts_engine": cascaded_pipeline.tts.engine_name,
            },
        }

    @app.get("/api/outlets")
    async def list_outlets() -> dict[str, Any]:
        return {"outlets": tools.list_outlets()}

    @app.get("/api/telemetry/recent")
    async def recent_telemetry(limit: int = 30) -> dict[str, Any]:
        return {"records": telemetry.read_recent(limit=limit)}

    @app.websocket("/ws/concierge")
    async def concierge_websocket(websocket: WebSocket) -> None:
        await websocket.accept()
        session_id = uuid.uuid4().hex[:12]
        active_mode = "cascaded"
        active_outlet = "nyc_soho"
        session_memory = SessionMemory(last_outlet_id=active_outlet)
        active_task: asyncio.Task[Any] | None = None

        async def send_json(payload: dict[str, Any]) -> None:
            await websocket.send_json(payload)

        await send_json(
            {
                "type": "session_ready",
                "session_id": session_id,
                "mode": active_mode,
                "outlet_id": active_outlet,
                "outlets": tools.list_outlets(),
                "faster_whisper_available": cascaded_pipeline.stt.is_available,
                "gemini_api_configured": bool(os.getenv("GEMINI_API_KEY")),
            }
        )

        try:
            while True:
                msg = await websocket.receive_json()
                msg_type = str(msg.get("type", ""))

                if msg_type == "mode_switch":
                    requested = str(msg.get("mode", "")).lower()
                    if requested in ("native", "cascaded"):
                        active_mode = requested
                        await send_json(
                            {
                                "type": "mode_updated",
                                "mode": active_mode,
                            }
                        )
                    else:
                        await send_json(
                            {
                                "type": "error",
                                "message": f"Unsupported mode '{requested}'. Use 'native' or 'cascaded'.",
                            }
                        )
                    continue

                if msg_type == "outlet_select":
                    raw_outlet = str(msg.get("outlet_id", "nyc_soho"))
                    resolved = normalize_outlet_id(raw_outlet) or "nyc_soho"
                    active_outlet = resolved
                    await send_json(
                        {
                            "type": "outlet_updated",
                            "outlet_id": active_outlet,
                        }
                    )
                    continue

                if msg_type == "barge_in":
                    if active_task and not active_task.done():
                        active_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await active_task
                    await send_json(
                        {
                            "type": "barge_in_ack",
                            "message": "Playback interrupted; listening for guest.",
                        }
                    )
                    continue

                if msg_type in ("user_text", "user_audio"):
                    # Cancel any in-flight turn on new input (implicit barge-in)
                    if active_task and not active_task.done():
                        active_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await active_task

                    if msg.get("mode") in ("native", "cascaded"):
                        active_mode = msg["mode"]
                    if msg.get("outlet_id"):
                        active_outlet = (
                            normalize_outlet_id(str(msg["outlet_id"])) or active_outlet
                        )

                    user_text = msg.get("text")
                    audio_b64 = msg.get("audio_b64")
                    audio_mime_type = str(msg.get("mime_type", "audio/webm"))
                    pipeline = native_pipeline if active_mode == "native" else cascaded_pipeline

                    async def _run_turn(
                        p: NativeLivePipeline | CascadedPipeline = pipeline,
                        txt: str | None = user_text,
                        aud: str | None = audio_b64,
                        mime: str = audio_mime_type,
                        out_id: str = active_outlet,
                    ) -> None:
                        await p.process_turn(
                            session_id=session_id,
                            outlet_id=out_id,
                            user_text=txt,
                            audio_b64=aud,
                            audio_mime_type=mime,
                            ws_sender=send_json,
                            memory=session_memory,
                        )

                    active_task = asyncio.create_task(_run_turn())
                    await active_task
                    continue

                await send_json(
                    {
                        "type": "error",
                        "message": f"Unknown message type '{msg_type}'.",
                    }
                )
        except WebSocketDisconnect:
            if active_task and not active_task.done():
                active_task.cancel()

    if FRONTEND_DIST.exists():
        app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="frontend")

    return app


app = create_app()
