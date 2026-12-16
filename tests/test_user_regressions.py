"""End-to-end regression suite locking in every real-world bug surfaced during live testing.

Covers:
1. 60-day (2-month) advance reservations (2 weeks out & 59 days out) + date landmarks in prompt
2. Phone number normalization (4411243212 -> 441-124-3212) so TTS never reads billions
3. Persistent callback memory across 8+ turns + updating callback contact (e.g., wife's number)
4. No canned policy dump on casual greetings; direct conversational replies in 1 Ollama call;
   get_outlet_policy excluded from rigid template fast-path
5. Unparseable leaked Ollama JSON is discarded (never shown to guest or saved to SessionMemory)
6. Dynamic OLLAMA_MODEL loading from env + think=False payload for Gemma 4 / Qwen 3
7. PyAV 17+ audio decoder never passes removed metadata_errors kwarg to av.open()
"""

from __future__ import annotations

import asyncio
import sys
import types
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from backend.pipelines.cascaded import CascadedPipeline, _decode_audio_to_16k_float32
from backend.router import (
    STRUCTURED_FACTUAL_TOOLS,
    IntentRouter,
    try_ollama_native_tool_call,
)
from backend.session_memory import SessionMemory
from backend.telemetry import TelemetryManager
from backend.tools import ConciergeTools
from data.seed_restaurants import seed_database


def test_reservations_open_two_weeks_and_two_months_out(tmp_path: Path) -> None:
    """Regression: Fine-dining reservations must succeed 2 weeks (14d) and 2 months (59d) ahead."""
    db_path = tmp_path / "adv_60d.db"
    today = date.today()
    seed_database(db_path=db_path, start_date=today, days=60)
    tools = ConciergeTools(db_path=db_path)

    two_weeks = (today + timedelta(days=14)).isoformat()
    two_months = (today + timedelta(days=59)).isoformat()

    avail_14 = tools.execute(
        "check_availability",
        {
            "outlet_id": "mia_brickell",
            "reservation_date": two_weeks,
            "start_time": "19:30",
            "party_size": 4,
        },
    )
    assert avail_14.data["available"] is True

    booked_59 = tools.execute(
        "create_reservation",
        {
            "outlet_id": "nyc_soho",
            "reservation_date": two_months,
            "start_time": "20:00",
            "party_size": 2,
            "guest_name": "Test Guest",
            "guest_contact": "441-124-3212",
        },
    )
    assert booked_59.data["success"] is True
    assert booked_59.data["reservation"]["reservation_date"] == two_months


def test_phone_number_normalized_to_hyphenated_format(tmp_path: Path) -> None:
    """Regression: 10-digit phone numbers must normalize to XXX-XXX-XXXX (never raw billions)."""
    db_path = tmp_path / "phone_norm.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)

    raw_10 = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "mia_brickell",
            "guest_contact": "4411243212",
            "reason": "December 24th reservation",
        },
    )
    assert raw_10.data["success"] is True
    assert raw_10.data["guest_contact"] == "441-124-3212"
    assert "441-124-3212" in raw_10.data["message"]
    assert "4411243212" not in raw_10.data["message"]

    raw_11 = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "mia_brickell",
            "guest_contact": "+1 (440) 312-1293",
            "reason": "Anniversary dinner",
        },
    )
    assert raw_11.data["guest_contact"] == "440-312-1293"

    email_res = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "mia_brickell",
            "guest_contact": "guest@example.com",
            "reason": "Menu inquiry",
        },
    )
    assert email_res.data["guest_contact"] == "guest@example.com"


def test_callback_memory_persists_across_many_turns_and_updates_contact(tmp_path: Path) -> None:
    """Regression: Scheduled callbacks must persist in SessionMemory even after 6+ follow-up turns."""
    db_path = tmp_path / "cb_mem.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)
    memory = SessionMemory()

    # Initial callback logged
    cb1 = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "mia_brickell",
            "guest_contact": "440-312-1293",
            "reason": "Miami trip in two weeks",
        },
    )
    memory.update_from_tool_result("request_host_callback", {"outlet_id": "mia_brickell"}, cb1.data)
    assert memory.last_callback is not None
    assert memory.last_callback["guest_contact"] == "440-312-1293"

    # Guest switches to wife's phone number (unformatted 10 digits)
    cb2 = tools.execute(
        "request_host_callback",
        {
            "outlet_id": "mia_brickell",
            "guest_contact": "4411243212",
            "reason": "Call my wife regarding Miami reservations",
        },
    )
    memory.update_from_tool_result("request_host_callback", {"outlet_id": "mia_brickell"}, cb2.data)
    assert memory.last_callback["guest_contact"] == "441-124-3212"

    # Simulate 6+ follow-up conversational turns (previously scrolled out of 6-msg window)
    for i in range(6):
        memory.add_turn(f"Follow-up question {i}", f"Concierge answer {i}")

    # Verify Ollama prompt still receives the scheduled callback + >6 history messages + 2-week landmark
    captured_payload: dict = {}

    async def fake_post(url: str, json: dict) -> MagicMock:
        captured_payload.update(json)
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {
            "message": {
                "content": "Yes, our Miami Brickell host desk is scheduled to call 441-124-3212."
            }
        }
        return resp

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.side_effect = fake_post

    with patch("backend.router.httpx.AsyncClient", return_value=mock_client):
        result = asyncio.run(
            try_ollama_native_tool_call(
                user_text="Will I get a callback?",
                outlet_id="mia_brickell",
                outlet_tz="America/New_York",
                memory=memory,
            )
        )

    assert result == (
        "__direct_reply__",
        {"text": "Yes, our Miami Brickell host desk is scheduled to call 441-124-3212."},
    )
    sys_prompt = captured_payload["messages"][0]["content"]
    assert "441-124-3212" in sys_prompt
    assert "60 days" in sys_prompt
    assert "2 weeks from now=" in sys_prompt
    # 1 system + 12 history messages + 1 current user message = 14 messages (not truncated to 6!)
    assert len(captured_payload["messages"]) == 14


def test_greetings_do_not_dump_canned_policy_and_policy_is_not_rigid_template(
    tmp_path: Path,
) -> None:
    """Regression: Casual greetings must not force get_outlet_policy; policy replies stay targeted."""
    db_path = tmp_path / "greet.db"
    tel_path = tmp_path / "tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)
    router = IntentRouter(tools=tools)

    # 1. Offline router fallback on greeting does NOT force get_outlet_policy
    dec = router.route("Hello, how are you doing today?", active_outlet_id="nyc_soho")
    assert dec.intent == "general_hospitality"
    assert dec.tool_name is None

    # 2. get_outlet_policy is NOT in rigid STRUCTURED_FACTUAL_TOOLS
    assert "get_outlet_policy" not in STRUCTURED_FACTUAL_TOOLS

    # 3. Direct conversational reply flows through CascadedPipeline without dumping policy
    pipeline = CascadedPipeline(tools=tools, telemetry=TelemetryManager(tel_path))
    with patch(
        "backend.pipelines.cascaded.try_ollama_native_tool_call",
        new=AsyncMock(
            return_value=(
                "__direct_reply__",
                {"text": "I'm doing wonderfully, thank you! How may I assist you this evening?"},
            )
        ),
    ):
        out = asyncio.run(
            pipeline.process_turn(
                session_id="sess-greet",
                outlet_id="nyc_soho",
                user_text="Hello, how are you doing today?",
            )
        )

    assert "wonderfully" in out["reply"]
    assert "Corkage" not in out["reply"]
    assert "Valet" not in out["reply"]


def test_unparseable_leaked_json_is_discarded_not_shown_to_guest() -> None:
    """Regression: Unparseable leaked JSON from Ollama must return None, never __direct_reply__."""
    broken_json = '{"name": "check_availability", "parameters": {broken_unclosed'
    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"message": {"content": broken_json}}
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.return_value = mock_resp

    with patch("backend.router.httpx.AsyncClient", return_value=mock_client):
        result = asyncio.run(
            try_ollama_native_tool_call(
                user_text="Is there a table available?",
                outlet_id="nyc_soho",
                outlet_tz="America/New_York",
            )
        )

    assert result is None


def test_dynamic_ollama_model_env_and_think_false_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression: OLLAMA_MODEL must be read dynamically from env and send think=False for Gemma 4."""
    monkeypatch.setenv("OLLAMA_MODEL", "gemma4:12b")
    captured: dict = {}

    async def fake_post(url: str, json: dict) -> MagicMock:
        captured.update(json)
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"message": {"content": "Good evening!"}}
        return resp

    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.side_effect = fake_post

    with patch("backend.router.httpx.AsyncClient", return_value=mock_client):
        asyncio.run(
            try_ollama_native_tool_call(
                user_text="Hello",
                outlet_id="nyc_soho",
                outlet_tz="America/New_York",
            )
        )

    assert captured["model"] == "gemma4:12b"
    assert captured["think"] is False
    assert captured["keep_alive"] == "10m"


def test_pyav_decoder_does_not_pass_removed_metadata_errors_kwarg(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Regression: PyAV 17+ removed metadata_errors from av.open(); decoder must not pass it."""
    import numpy as np

    open_kwargs_seen: list[dict] = []

    class FakeFrame:
        def to_ndarray(self):
            return np.array([[16384, -16384]], dtype=np.int16)

    class FakeResampler:
        def __init__(self, **kwargs):
            pass

        def resample(self, frame):
            return [FakeFrame()] if frame is not None else []

    class FakeStream:
        type = "audio"

    class FakeContainer:
        def __init__(self):
            self.streams = [FakeStream()]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def decode(self, stream):
            yield FakeFrame()

    def fake_av_open(path: str, **kwargs):
        if "metadata_errors" in kwargs:
            raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
        open_kwargs_seen.append(kwargs)
        return FakeContainer()

    fake_av = types.SimpleNamespace(open=fake_av_open, AudioResampler=FakeResampler)
    monkeypatch.setitem(sys.modules, "av", fake_av)

    dummy_file = tmp_path / "sample.webm"
    dummy_file.write_bytes(b"fake-audio")

    pcm = _decode_audio_to_16k_float32(str(dummy_file))
    assert len(pcm) == 2
    assert pcm.dtype == np.float32
    assert open_kwargs_seen == [{"mode": "r"}]


def test_whisper_retranscribes_as_english_when_hindi_or_garbled_detected(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression: Indian dish names ('paneer butter masala') must not output Hindi or '???'."""
    import base64

    import numpy as np

    from backend.pipelines.cascaded import LocalSTTAdapter

    calls: list[dict] = []

    class FakeModel:
        def transcribe(self, audio_np, **kwargs):
            calls.append(kwargs)
            if kwargs.get("language") == "en":
                return (
                    [types.SimpleNamespace(text="Can the chef make paneer butter masala?")],
                    types.SimpleNamespace(language="en"),
                )
            # First unconstrained pass misdetects Hindi and emits Devanagari / garbled text
            return (
                [types.SimpleNamespace(text="क्या शेफ पनीर बटर मसाला बना सकता है ???")],
                types.SimpleNamespace(language="hi"),
            )

    monkeypatch.setattr(
        "backend.pipelines.cascaded._decode_audio_to_16k_float32",
        lambda _p: np.zeros(1600, dtype=np.float32),
    )

    adapter = LocalSTTAdapter()
    adapter._available = True
    adapter._model = FakeModel()

    # Patch faster_whisper import inside transcribe()
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=FakeModel))

    text, _ms = adapter.transcribe(base64.b64encode(b"fake").decode("ascii"), mime_type="audio/webm")
    assert text == "Can the chef make paneer butter masala?"
    assert len(calls) == 2
    assert "language" not in calls[0]
    assert calls[1]["language"] == "en"


def test_vegetarian_query_in_sf_returns_verified_dishes_even_if_passed_as_allergen_or_category(
    tmp_path: Path,
) -> None:
    """Regression: Asking for vegetarian options in SF must return verified veg dishes, not 0 dishes."""
    db_path = tmp_path / "veg_sf.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)

    # 1. Clean dietary_preference parameter
    res_pref = tools.execute(
        "find_safe_dishes",
        {"outlet_id": "sf_jackson_sq", "allergens": [], "dietary_preference": "vegetarian"},
    )
    safe_names = {d["dish_name"] for d in res_pref.data["safe_dishes"]}
    assert "Charred Wild Maitake & Heirloom Corn" in safe_names
    assert "Sonoma Heirloom Tomato Tartare" in safe_names
    assert len(safe_names) >= 4

    # 2. Even if an LLM passes "vegetarian" inside allergens or category, it still succeeds cleanly
    res_in_allergens = tools.execute(
        "find_safe_dishes",
        {"outlet_id": "sf_jackson_sq", "allergens": ["vegetarian"]},
    )
    assert len(res_in_allergens.data["safe_dishes"]) >= 4

    res_in_category = tools.execute(
        "find_safe_dishes",
        {"outlet_id": "sf_jackson_sq", "allergens": [], "category": "vegetarian"},
    )
    assert len(res_in_category.data["safe_dishes"]) >= 4


def test_browse_menu_filters_by_spice_kid_friendly_raw_alcohol_and_returns_pairings(
    tmp_path: Path,
) -> None:
    """Regression: browse_menu must filter rich dish categorizations and expose calories & pairings."""
    db_path = tmp_path / "browse.db"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    tools = ConciergeTools(db_path=db_path)

    kid_veg = tools.execute(
        "browse_menu",
        {
            "outlet_id": "sf_jackson_sq",
            "dietary_preference": "vegetarian",
            "kid_friendly": True,
            "no_raw": True,
            "alcohol_free": True,
        },
    )
    assert kid_veg.data["count"] >= 2
    for dish in kid_veg.data["dishes"]:
        assert dish["is_kid_friendly"] is True
        assert dish["contains_raw"] is False
        assert dish["alcohol_free"] is True
        assert dish["calories"] > 0
        assert dish["pairing_note"]
        assert dish["flavor_profile"]
        assert dish["spice_level"] == "none"


def test_exact_digit_phone_guard_fixes_slm_transposition_and_respects_edge_cases(
    tmp_path: Path,
) -> None:
    """Regression: 4-4-3-4-1-2-4-0-3-7 with 13-30 in same turn must never become 444-341-2403."""
    from backend.router import extract_single_us_phone

    # 1. Exact user turn with hyphenated digits + time '13-30' in same sentence
    assert (
        extract_single_us_phone(
            "Yeah, it's 4-4-3-4-1-2-4-0-3-7, and 13-30 is the appropriate time tomorrow."
        )
        == "443-412-4037"
    )

    # 2. Two phone numbers in one sentence -> must return None (no false override)
    assert (
        extract_single_us_phone("Don't call 444-341-2403, call 443-412-4037 instead.")
        is None
    )

    # 3. International 12-digit number -> must return None (no truncation)
    assert extract_single_us_phone("Reach me at +44 20 7946 0958 please.") is None

    # 4. End-to-end CascadedPipeline overrides SLM's transposed '444-341-2403' with '443-412-4037'
    db_path = tmp_path / "phone_guard.db"
    tel_path = tmp_path / "tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)
    pipeline = CascadedPipeline(tools=ConciergeTools(db_path=db_path), telemetry=TelemetryManager(tel_path))
    memory = SessionMemory()

    with patch(
        "backend.pipelines.cascaded.try_ollama_native_tool_call",
        new=AsyncMock(
            return_value=(
                "request_host_callback",
                {
                    "outlet_id": "nyc_soho",
                    "guest_contact": "444-341-2403",  # simulated SLM digit typo
                    "reason": "Vegetarian menu options tomorrow at 13:30",
                },
            )
        ),
    ):
        out = asyncio.run(
            pipeline.process_turn(
                session_id="sess-phone",
                outlet_id="nyc_soho",
                user_text="Yeah, it's 4-4-3-4-1-2-4-0-3-7, and 13-30 is the appropriate time tomorrow.",
                memory=memory,
            )
        )

    assert "443-412-4037" in out["reply"]
    assert "444-341-2403" not in out["reply"]
    assert memory.last_callback is not None
    assert memory.last_callback["guest_contact"] == "443-412-4037"


def test_pcm16_to_wav_bytes_produces_valid_24khz_mono_wav() -> None:
    """Track A output audio bridge must wrap raw 24 kHz PCM16 into a valid WAV header."""
    import io
    import wave

    from backend.pipelines.native_live import _pcm16_to_wav_bytes

    pcm = b"\x00\x01\xff\x7f" * 120  # 240 PCM16 samples
    wav_data = _pcm16_to_wav_bytes(pcm, sample_rate=24000, channels=1)
    assert wav_data[:4] == b"RIFF"
    assert wav_data[8:12] == b"WAVE"

    with wave.open(io.BytesIO(wav_data), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == 24000
        assert wf.readframes(wf.getnframes()) == pcm


def test_native_live_uses_v1beta_audio_only_tools_and_emits_wav(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Track A must connect via v1beta AUDIO-only + transcriptions + all 10 tools and emit WAV."""
    import base64

    from backend.pipelines.native_live import NativeLivePipeline

    monkeypatch.setenv("GEMINI_API_KEY", "test-ai-studio-key")
    db_path = tmp_path / "native_live.db"
    tel_path = tmp_path / "native_tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)

    client_calls: list[dict] = []
    connect_calls: list[dict] = []
    tool_responses_sent: list[dict] = []
    ws_events: list[dict] = []

    async def fake_ws_sender(ev: dict) -> None:
        ws_events.append(ev)

    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    fake_pcm = b"\x10\x00\x20\x00" * 64

    server_messages = [
        types.SimpleNamespace(
            tool_call=types.SimpleNamespace(
                function_calls=[
                    types.SimpleNamespace(
                        id="fc-1",
                        name="check_availability",
                        args={
                            "outlet_id": "nyc_soho",
                            "reservation_date": tomorrow,
                            "start_time": "19:30",
                            "party_size": 4,
                        },
                    )
                ]
            ),
            server_content=None,
        ),
        types.SimpleNamespace(
            tool_call=None,
            server_content=types.SimpleNamespace(
                input_transcription=types.SimpleNamespace(text="Do you have a table for 4 tomorrow at 7:30 PM?"),
                output_transcription=types.SimpleNamespace(
                    text="We would be delighted to host your party of four tomorrow evening at 7:30 PM."
                ),
                model_turn=types.SimpleNamespace(
                    parts=[
                        types.SimpleNamespace(
                            text=None,
                            inline_data=types.SimpleNamespace(data=fake_pcm),
                        )
                    ]
                ),
                turn_complete=True,
            ),
        ),
    ]

    class FakeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send_client_content(self, **kwargs):
            pass

        async def send_realtime_input(self, **kwargs):
            pass

        async def send_tool_response(self, **kwargs):
            tool_responses_sent.append(kwargs)

        async def receive(self):
            for msg in server_messages:
                yield msg

    def fake_connect(model: str, config):
        connect_calls.append({"model": model, "config": config})
        return FakeSession()

    def fake_client_cls(api_key: str, http_options: dict | None = None):
        client_calls.append({"api_key": api_key, "http_options": http_options})
        return types.SimpleNamespace(aio=types.SimpleNamespace(live=types.SimpleNamespace(connect=fake_connect)))

    pipeline = NativeLivePipeline(
        tools=ConciergeTools(db_path=db_path),
        telemetry=TelemetryManager(tel_path),
    )

    with patch("google.genai.Client", side_effect=fake_client_cls):
        out = asyncio.run(
            pipeline.process_turn(
                session_id="sess-native-ok",
                outlet_id="nyc_soho",
                user_text="Do you have a table for 4 tomorrow at 7:30 PM?",
                ws_sender=fake_ws_sender,
                memory=SessionMemory(),
            )
        )

    assert len(client_calls) == 1
    assert client_calls[0]["http_options"] == {"api_version": "v1beta"}
    assert len(connect_calls) == 1
    cfg = connect_calls[0]["config"]
    modalities = [str(m) for m in cfg.response_modalities]
    assert any("AUDIO" in m for m in modalities)
    assert not any("TEXT" in m for m in modalities)
    assert cfg.input_audio_transcription is not None
    assert cfg.output_audio_transcription is not None
    assert cfg.speech_config is not None
    assert len(cfg.tools[0].function_declarations) == 10

    assert len(tool_responses_sent) == 1
    fn_resp = tool_responses_sent[0]["function_responses"][0]
    assert fn_resp.name == "check_availability"
    assert fn_resp.response["available"] is True

    assert out["audio_b64"] is not None
    assert base64.b64decode(out["audio_b64"])[:4] == b"RIFF"

    assistant_text_ev = next(e for e in ws_events if e["type"] == "assistant_text")
    assert assistant_text_ev["tts_engine"] == "gemini_live_native"
    assistant_audio_ev = next(e for e in ws_events if e["type"] == "assistant_audio")
    assert assistant_audio_ev["mime_type"] == "audio/wav"
    assert ws_events[-1]["type"] == "telemetry"
    assert ws_events[-1]["payload"]["mode"] == "native"
    assert ws_events[-1]["payload"]["fallback_used"] is False


def test_native_live_rule2_allergen_safety_net_blocks_unverified_audio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rule #2: If Gemini Live skips ontology tools on an allergen trap, override text & drop audio."""
    from backend.pipelines.native_live import NativeLivePipeline

    monkeypatch.setenv("GEMINI_API_KEY", "test-ai-studio-key")
    db_path = tmp_path / "native_safety.db"
    tel_path = tmp_path / "native_safety_tel.jsonl"
    seed_database(db_path=db_path, start_date=date.today(), days=7)

    ws_events: list[dict] = []

    async def fake_ws_sender(ev: dict) -> None:
        ws_events.append(ev)

    # Simulate Gemini Live answering from parametric memory without calling check_dish_safety!
    unsafe_messages = [
        types.SimpleNamespace(
            tool_call=None,
            server_content=types.SimpleNamespace(
                input_transcription=None,
                output_transcription=types.SimpleNamespace(
                    text="Sure, our Hand-Cut Duck Fat Fries are just potatoes and duck fat, totally safe!"
                ),
                model_turn=types.SimpleNamespace(
                    parts=[
                        types.SimpleNamespace(
                            text=None,
                            inline_data=types.SimpleNamespace(data=b"\x01\x02" * 64),
                        )
                    ]
                ),
                turn_complete=True,
            ),
        )
    ]

    class FakeUnsafeSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def send_client_content(self, **kwargs):
            pass

        async def send_realtime_input(self, **kwargs):
            pass

        async def receive(self):
            for msg in unsafe_messages:
                yield msg

    def fake_client_cls(api_key: str, http_options: dict | None = None):
        return types.SimpleNamespace(
            aio=types.SimpleNamespace(
                live=types.SimpleNamespace(connect=lambda **kwargs: FakeUnsafeSession())
            )
        )

    pipeline = NativeLivePipeline(
        tools=ConciergeTools(db_path=db_path),
        telemetry=TelemetryManager(tel_path),
    )

    with patch("google.genai.Client", side_effect=fake_client_cls):
        out = asyncio.run(
            pipeline.process_turn(
                session_id="sess-native-safety",
                outlet_id="chi_west_loop",
                user_text="Are the Hand-Cut Duck Fat Fries safe for a shellfish allergy in Chicago?",
                ws_sender=fake_ws_sender,
                memory=SessionMemory(),
            )
        )

    # Audio MUST be dropped and reply overridden with deterministic Rule #2 abstention & escalation
    assert out["audio_b64"] is None
    assert "cannot recommend" in out["reply"].lower()
    assert not any(e["type"] == "assistant_audio" for e in ws_events)
    assert any(e["type"] == "safety_escalation" for e in ws_events)

    assistant_text_ev = next(e for e in ws_events if e["type"] == "assistant_text")
    assert assistant_text_ev["tts_engine"] == "browser_speech_fallback"

    tel = ws_events[-1]["payload"]
    assert ws_events[-1]["type"] == "telemetry"
    assert tel["safety_verdict"] == "ABSTAIN_HIGH_CROSS_CONTACT"
    assert tel["escalate_to_host"] is True
    assert "station:chi_shared_fryer" in tel["ontology_nodes_visited"]




