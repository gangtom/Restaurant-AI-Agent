# Mercer & Vine Voice Concierge — Engineering Journal & Technical Ready Reckoner

**Author:** Venkata Narsi Reddy Gangula & Engineering Pair  
**Repository:** `gangtom/Restaurant-AI-Agent`  
**Commits Covered:** `9605219` -> `c38be32` (29 commits across 6 build & hardening phases)  
**Target Environment:** Local Apple Silicon (MacBook Pro M3 Pro) + Google AI Studio Free Tier (`$0` cloud spend)  
**Current Verification Baseline:** `44/44` `pytest` tests passing · `ruff` clean · Vite `tsc -b` build clean · `50`-scenario evaluation swarm

> **Purpose of This Document:** A deep-dive technical postmortem, architecture log, and day-1 engineering ready reckoner covering **how the system was built**, **every failure encountered in live testing**, **how each was fixed**, **second-order bugs surfaced *after* fixes**, model/latency trade-offs, and M3 Pro runbooks.  
> *For product vision, UX craft, quality gates, PM decision logs, and Eval-Driven Product Development storytelling, see [`PM_JOURNAL.md`](./PM_JOURNAL.md).*

---

## 1. Technical Snapshot & The 10 Golden Engineering Rules

### System Vital Signs
* **4 Flagship Outlets:** New York SoHo (`nyc_soho`), San Francisco Jackson Square (`sf_jackson_sq`), Chicago West Loop (`chi_west_loop`), Miami Brickell (`mia_brickell`)
* **Deterministic Grounding:** `52` dishes across `9` canonical allergens (`CulinaryOntologyEngine` in NetworkX) + atomic SQLite inventory seeded `60` days ahead with 90-minute turn-time enforcement (`BookingEngine`)
* **10 Deterministic Tools (`ConciergeTools`):** `check_dish_safety`, `find_safe_dishes`, `browse_menu`, `get_outlet_policy`, `check_availability`, `create_reservation`, `modify_reservation`, `cancel_reservation`, `lookup_reservation`, `request_host_callback`
* **Dual-Track Voice Pipelines:** Track A (**Native Speech-to-Speech** via `gemini-4-live`) and Track B (**Cascaded + Routed** via Faster-Whisper -> Ollama SLM / `gemini-3.8-flash` -> Web Speech / local TTS)
* **Budget:** `$0` cloud spend (`load_dotenv()`, Ollama local models, Faster-Whisper CPU `int8`, Gemini free-tier endpoints)

### The 10 Golden Rules ("If I Had to Build This Again From Day 1")
1. **Write `PRD.md` and Workspace Invariants (`GEMINI.md`) before the first line of code.** Locking hard release gates (`0.0%` allergen FNR, `0.0%` double-bookings) and UI palette/telemetry boundaries upfront prevented scope drift during rapid bugfix iterations.
2. **Use a Knowledge Graph—not Vector RAG—for culinary negation and kitchen cross-contact.** Vector similarity chokes on *"no hidden butter"* and outlet-specific rules (Chicago's shared fryer vs. SF's dedicated nut-free station). A typed NetworkX graph with an explicit **Abstention Gate** gave deterministic `0.0%` critical allergen FNR.
3. **Never put a Multi-Agent Swarm on the live voice hot path.** Inter-agent handoffs add `400–800 ms` per hop, compound ASR drift, and break barge-in cancellation. Use **1 low-latency orchestrator live**, and run your **Multi-Agent Swarm offline** in CI (`evals/offline_swarm.py`).
4. **Never trust 100% deterministic offline CI passes alone—benchmark with `--require-live-llm` early.** Offline regex fallbacks hit `100%` across every gate, masking real Ollama JSON quirks, `null` arguments, timeout cold-starts, and barge-in phrasing failures (`94.7%` booking schema & `80.0%` barge-in under live SLM).
5. **Pair Native LLM Tool-Calling with a `< 1 ms` Post-Generation Faithfulness Guardrail.** SLMs (3B–9B) will lie about unconfirmed bookings, invent entities (*"hotel messaging system"*), leak raw JSON, or drift into Spanish unless audited deterministically against `TOOL_RESULT` (`backend/guardrails.py`).
6. **Never ask an SLM to do calendar arithmetic—inject explicit date landmarks.** Small models miss weekday alignment (*Dec 18 vs. Dec 19*) and relative spans (*"two weeks from now"*). Inject a computed `7-day` map **plus** explicit `1 week`, `2 weeks`, `1 month`, and `60-day` boundary dates into the system prompt.
7. **Protect high-stakes literal strings (phone numbers) with deterministic extraction guards.** BPE tokenization causes SLMs to subtly transpose dictated digits (`4-4-3-4-1-2-4-0-3-7` -> `444-341-2403`) *and* TTS reads unhyphenated 10-digit strings (`4411243212`) as *"four billion..."*. Enforce `XXX-XXX-XXXX` normalization + scoped exact-digit overrides.
8. **Enforce `min-h-0` on *every* ancestor in a scrolling CSS Flexbox modal chain.** Simply placing a mic bar outside a scrollable chat div will fail inside a modal unless every flex wrapper (`ConciergeModal` body + `GuestConcierge` root + thread) explicitly sets `min-h-0`.
9. **Load `.env` before module imports and pass `"think": False` to Ollama reasoning models.** Importing `OLLAMA_MODEL` before `load_dotenv()` silently locks you onto the default model, and reasoning models (like `gemma4` / `qwen3`) burn your entire `num_predict` token budget in hidden thinking unless `"think": False` and a cold-start `20s` timeout are set.
10. **Respect exact Gemini Live `v1beta` audio/modality contracts.** Conversational Live models reject `["AUDIO", "TEXT"]`—use `response_modalities=[Modality.AUDIO]` with audio transcription configs, send `16 kHz` PCM16 in, wrap `24 kHz` PCM16 output in a WAV container for `<audio>` playback, and block unverified audio behind your Rule #2 allergen gate.

---

## 2. Phase-by-Phase Build Chronology

| Phase | Key Commits | What Was Built | Primary Artifacts |
| :--- | :--- | :--- | :--- |
| **0. Spec & Invariants** | `9605219`, `183e3ec`, `f8d964a` | Product Requirements Document and 5 non-negotiable engineering invariants. | `docs/PRD.md`, `GEMINI.md` |
| **1. Data & Deterministic Core** | `7d7d7fc` | Grounded restaurant dataset (`52` dishes, `4` outlets, hidden ingredients, shared stations), NetworkX culinary safety graph, atomic SQLite booking engine with 90-min turn times & best-fit sizing, and initial pytest suite. | `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/booking_engine.py`, `tests/test_ontology_engine.py`, `tests/test_booking_engine.py` |
| **2. Dual-Mode API & UI** | `6fd4daf` | FastAPI WebSocket `/ws/concierge`, Track A scaffold (`native_live.py`), Track B pipeline (`cascaded.py` + `router.py`), JSONL telemetry stream (`telemetry.py`), shared `ConciergeTools`, Dual-View React UI (`GuestConcierge.tsx` + `GlassBoxDrawer.tsx`). | `backend/main.py`, `backend/tools.py`, `backend/router.py`, `backend/telemetry.py`, `frontend/src/` |
| **3. Offline Eval Swarm & Reports** | `8054fb6`, `4b1c63e` | 40-scenario offline benchmark (`AdversarialCallerAgent`, `DeterministicSafetyAuditorAgent`, `LatencyTelemetryProfilerAgent`), Jupyter Pareto & Parity notebook, VP/CDS Executive Report. | `evals/scenarios.json`, `evals/offline_swarm.py`, `evals/run_benchmark.py`, `reports/benchmark_analysis.ipynb`, `reports/EXECUTIVE_REPORT.md` |
| **4. Live Hardening & Regression Suite** | `24157c0` – `163064b` | Real M3 Pro live testing uncovered 15+ failure cascades across STT, Ollama tool-calling, SLMs (`llama3.2:3b` -> `qwen2.5:7b` -> `gemma4`), guardrails, 60-day horizons, phone fidelity, and vegetarian vs. allergen confusion; locked into `test_user_regressions.py`. | `backend/guardrails.py`, `backend/session_memory.py`, `tests/test_guardrails_and_tool_calling.py`, `tests/test_session_memory.py`, `tests/test_user_regressions.py` |
| **5. Luxury Brand Web Experience** | `2ed5532` – `b150b10` | Multi-city luxury restaurant website with bespoke imagery, reviews, awards, stripped internal "ontology" copy, collapsible auto-open (~25s) concierge modal (`ConciergeModal.tsx`), sticky mic bar, and rich dish metadata + `browse_menu` tool. | `frontend/src/components/LuxuryBrandSite.tsx`, `frontend/src/components/ConciergeModal.tsx`, `frontend/public/images/` |
| **6. Track A Gemini 4 Live** | `c38be32` | Full bidirectional audio + 10 tools over `v1beta` (`Modality.AUDIO`, transcriptions, `SpeechConfig`), browser WAV playback without double TTS, and Rule #2 deterministic allergen safety net blocking unsafe audio. | `backend/pipelines/native_live.py`, `frontend/src/hooks/useConciergeSocket.ts`, `tests/test_user_regressions.py` |

---

## 3. The Failure, Fix & Post-Fix Cascade Registry

This is the core operational log: **every real failure**, its **root cause**, **exact fix**, and **what broke *next* as a second-order consequence**.

---

### Cluster A — Voice Input & Local Speech-to-Text (STT)

#### A1. Assistant Interrupting Mid-Sentence (Web Speech Cutoff)
* **Symptom:** In the first M3 Pro voice tests, the assistant fired a response on any brief conversational pause before the guest finished speaking.
* **Root Cause:** Browser `webkitSpeechRecognition` ran with default single-utterance non-continuous settings and submitted immediately on short pauses.
* **Fix (`24157c0` — `frontend/src/components/GuestConcierge.tsx`):** Enabled continuous recognition with interim live transcript preview and a `1.5s` trailing silence debounce before dispatching `user_text`.
* **Post-Fix Challenge:** Even without premature cutoff, browser Web Speech API still suffered on non-native accents, fast number strings, and **English/Spanish/Spanglish code-switching** (since it forces a single pre-selected recognition language). That pushed us to move audio capture server-side via Faster-Whisper.

#### A2. Faster-Whisper Migration Crashes Immediately on PyAV 17+
* **Symptom:** After wiring browser `MediaRecorder` (`WebM`/`MP4`) streaming to `LocalSTTAdapter` (`8cff21c`), every voice turn crashed on the M3 Pro with:
  ```text
  TypeError: open() got an unexpected keyword argument 'metadata_errors'
  ```
  inside `faster_whisper/audio.py -> av.open(input_file, mode="r", metadata_errors="ignore")`.
* **Root Cause:** The environment installed **PyAV 17+**, which removed the deprecated `metadata_errors` keyword argument that `faster_whisper.audio.decode_audio()` still passes unconditionally.
* **Fix (`1aeeb15` — `backend/pipelines/cascaded.py`):** Bypassed `faster_whisper.audio.decode_audio()` completely with custom `_decode_audio_to_16k_float32()` using `av.open(file_path, mode="r")` + `av.AudioResampler(format="s16", layout="mono", rate=16000)` returning `float32`, backed by a `subprocess` `ffmpeg` fallback.
* **Post-Fix Challenge:** Once decoding succeeded smoothly, Whisper began auto-detecting unsupported languages on cross-cultural English food terms, **and** Apple Silicon `ctranslate2` began printing a recurring warning on first load:
  > `[ctranslate2] [warning] Tip: experimental MPS backend is available... Try device="mps".`
  *(Note: We intentionally kept `device="cpu", compute_type="int8"` because `ctranslate2`'s `mps` backend is experimental and unstable with `int8`; the tip is harmless and confirms Track B is active.)*

#### A3. Hindi / Garbled `???????` Transcription on *"Paneer Butter Masala"*
* **Symptom:** Asking *"Can the chef make paneer butter masala?"* rendered as garbled question marks (`???????`) in the chat window.
* **Root Cause:** Faster-Whisper with unconstrained language auto-detection guessed Hindi (`hi`) from the dish name, emitted Devanagari script or unsupported tokens that stripped/collapsed to `???` or `U+FFFD` downstream—even though PRD §6 restricts v1 strictly to **English (`en`)** and **Spanish (`es`)**.
* **Fix (`ff3edd3` — `backend/pipelines/cascaded.py`, `tests/test_user_regressions.py`):**
  1. Added a hospitality English/Spanish `initial_prompt` to bias Whisper vocabulary.
  2. Added `LocalSTTAdapter._has_non_latin_or_garbled()` checking `info.language not in ("en", "es")`, `"???"`, `"\ufffd"`, or non-Latin alphabetic characters (`ord(ch) > 0x024F`), automatically re-transcribing the decoded audio buffer with `language="en"`.
* **Post-Fix Challenge:** None in Whisper decoding itself, though dictated 10-digit phone numbers returned as hyphenated single-digit sequences (`4-4-3-4-1-2-4-0-3-7`), setting up a downstream SLM digit-copying failure documented in **Cluster C3**.

---

### Cluster B — Multi-Turn Memory, Language Drift & Local SLM Tool-Calling Cascade

> **Lesson Learned:** This cluster illustrates why **fixing one LLM integration flaw repeatedly exposes the next layer down**. Every optimization (routing -> native tools -> 1-call hybrid -> direct replies -> reasoning model upgrade) triggered a distinct new failure until all 6 layers were hardened together.

#### B1. Stateless Context Loss -> `/api/generate` Language Drift & Duplicate Bookings
* **Symptom:** Follow-up questions like *"I'm allergic to tree nuts"* -> *"What about the duck?"* lost the allergen constraint; worse, follow-up questions after booking (*"Why not 10 PM?"*) either flipped abruptly into Spanish mid-English conversation or created duplicate reservations.
* **Root Cause:**
  1. Sessions had zero persistent conversation state.
  2. After adding `SessionMemory` (`b91816a`), passing raw flattened text history into Ollama `/api/generate` caused small models to echo Spanish examples from system context or misread booking follow-ups as brand-new `create_reservation` intents.
* **Fix (`b91816a`, `2def1c0` — `backend/session_memory.py`, `backend/router.py`, `tests/test_session_memory.py`):**
  * Added per-WebSocket `SessionMemory` tracking `active_allergens`, `severity`, `pending_booking`, `last_confirmation_code`, and bounded conversation turns.
  * Switched Ollama to structured **`/api/chat`** with system/user/assistant message roles, explicit English/Spanish language-lock instructions, and explicit `lookup_reservation` vs. `create_reservation` intent separation (`test_booking_lookup_and_why_not_10pm_do_not_create_duplicate`).
* **Post-Fix Challenge:** Brittle keyword/regex routing still choked on natural phrasing (*"next Friday with my wife and two kids"*), and the unconstrained 3B/7B SLM hallucinated fake confirmations, `"hotel's messaging system"`, and `"minimum party size of 12"`.

#### B2. Regex Routing & SLM Hallucinations -> Native Tool-Calling + Post-Gen Faithfulness Guardrail
* **Symptom:** Small SLMs fabricated reservation codes when DB booking failed, invented `"minimum party size of 12"` / `"hotel's messaging system"`, mixed up EST vs. SF PST times, and claimed callbacks were already scheduled before collecting contact details.
* **Root Cause:** Keyword rules couldn't parse rich natural-language dates/constraints, and Ollama had no structural separation between *choosing a tool* vs. *narrating tool results* without a deterministic audit gate.
* **Fix (`fa466cc` — `backend/tools.py`, `backend/router.py`, `backend/guardrails.py`, `evals/scenarios.json`):**
  * Implemented native Ollama `/api/chat` tool-calling (`try_ollama_native_tool_call()` + `ConciergeTools.ollama_tool_schemas()`).
  * Added `convert_time_to_outlet_tz()` so timezone-qualified queries (`7 PM EST` for SF `PST`) convert deterministically.
  * Built `< 1 ms` deterministic post-generation audit (`verify_reply_faithfulness()` in `backend/guardrails.py`), blocking fake confirmations, mismatched codes/times, fabricated entities, premature callback claims, and Spanish drift—replacing violations with a grounded formatter.
  * Expanded `evals/scenarios.json` from `40` to `50` scenarios (adding 10 real-world adversarial phrasing traps) and added `--require-live-llm` to `evals/run_benchmark.py`.
* **Post-Fix Challenge #1 (Crash):** Immediately crashed on first live `--require-live-llm` benchmark run!

#### B3. JSON `null` Tool Arguments Crash (`TypeError: int() ... NoneType`)
* **Symptom:** Running `python -m evals.run_benchmark --tracks cascaded_routed --require-live-llm` crashed with:
  ```text
  TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'
  ```
  at `party_size=int(args.get("party_size", 2))` in `backend/tools.py`.
* **Root Cause:** When an LLM omits an optional JSON Schema field, it frequently emits `{"party_size": null}` rather than omitting the key. Python's `args.get("party_size", 2)` returns `None` when the key exists with value `null`.
* **Fix (`48e8d4e` — `backend/tools.py`, `tests/test_guardrails_and_tool_calling.py`):** Replaced direct casts across all tool handlers with defensive `_safe_int()`, `_safe_str()`, and `_safe_list()` helpers that handle `None` and empty strings cleanly.
* **Post-Fix Challenge #2 (Latency & Date Math):** With crashes gone, the live benchmark finished—and exposed `4,354 ms` p50 / `6,897 ms` p95 TTFA alongside `"19:00:00"`/`"7:00 PM"` time mismatches and Friday date miscalculations (*Dec 19 instead of Dec 18*).

#### B4. Two-Call Latency Explosion (`6.9s` p95) & Weekday Date Math Errors
* **Symptom:** Live Ollama benchmark p95 TTFA hit `6,897 ms` (failing the `1,200 ms` PRD gate), natural times failed HH:MM parsing, and *"this Friday"* resolved off by one day.
* **Root Cause:**
  1. Every routed turn paid **two sequential Ollama calls** (Tool-Call LLM -> Synthesis LLM) plus Ollama's default 5-minute model unload overhead.
  2. LLMs often emitted `12h` (`"7:30 PM"`) or `"19:00:00"` instead of `HH:MM`, and miscalculated weekdays from a bare `today` string.
* **Fix (`e5e4fe2` — `backend/booking_engine.py`, `backend/router.py`, `backend/pipelines/cascaded.py`):**
  * Normalized `12h` and `HH:MM:SS` strings in `booking_engine.py`.
  * Sent `keep_alive: "10m"` to Ollama.
  * Injected an explicit `7-day` `weekday=YYYY-MM-DD` calendar map into the system prompt.
  * Introduced the **1-Call Hybrid Flow**: structured factual tool outputs (`STRUCTURED_FACTUAL_TOOLS`: bookings, safety gates, callbacks) render via grounded deterministic templates (`format_grounded_response()`), eliminating the second LLM synthesis round-trip.
* **Post-Fix Challenge #3 (Canned Policy Dumps):** Because `get_outlet_policy` was included in `STRUCTURED_FACTUAL_TOOLS` and fallback greetings routed to `get_outlet_policy`, casual hellos like *"Hey, what's up?"* dumped robotic hours/dress-code templates!

#### B5. Casual Greetings Triggering Canned `get_outlet_policy` Dumps
* **Symptom:** Friendly openings (*"Hey Watson, how are you doing?"*) or ordinary small talk received rigid policy templates reciting dress code, valet, and corkage.
* **Root Cause:** `IntentRouter` fallback mapped `general_hospitality` to `tool_name="get_outlet_policy"`, and `STRUCTURED_FACTUAL_TOOLS` intercepted `get_outlet_policy` before any natural phrasing could be synthesized.
* **Fix (`b59dd79` — `backend/router.py`, `backend/pipelines/cascaded.py`):**
  * Removed forced `get_outlet_policy` from `general_hospitality` fallback (`tool_name=None`).
  * Enabled `try_ollama_native_tool_call()` to return `("__direct_reply__", {"text": ...})` so greetings and open hospitality chat complete naturally in **1 single Ollama call**.
  * Excluded `get_outlet_policy` from `STRUCTURED_FACTUAL_TOOLS` so policy answers synthesize warm, specific hospitality phrasing around the question actually asked.
* **Post-Fix Challenge #4 (Leaked Raw Tool JSON):** Allowing Ollama to return plain text directly without always extracting a `tool_calls` array meant malformed tool attempts leaked straight into chat as raw JSON!

#### B6. Raw Tool JSON Leaking Straight to Guest Chat
* **Symptom:** Instead of calling a tool or answering warmly, Ollama occasionally printed text like `{"name": "get_outlet_policy", "parameters": {"outlet_id": "nyc_soho"}}` verbatim in the guest UI.
* **Root Cause:** Small local SLMs occasionally emit JSON in `message.content` instead of populating the structured `message.tool_calls` field—or emit truncated/malformed JSON snippets.
* **Fix (`3680971` — `backend/router.py`, `backend/guardrails.py`, `tests/test_guardrails_and_tool_calling.py`):**
  * Added `_looks_like_tool_json()` and `_salvage_leaked_tool_call()` in `router.py` to recover valid leaked tool calls into real deterministic executions.
  * Unparseable leaked JSON is discarded (never shown to the guest and never saved into `SessionMemory`).
  * Added Rule #0 in `verify_reply_faithfulness()` blocking any reply containing `"{..."`, `'"outlet_id"'`, `'"parameters":'`, or `'"tool_calls"'`.
* **Post-Fix Challenge #5 (Silent Config Traps When Upgrading to Gemma 4):** Switching `.env` to `OLLAMA_MODEL=gemma4` initially performed *worse* (`20s` timeouts, empty answers, same old errors) because of three hidden configuration traps!

#### B7. Silent `.env` Import Order, Thinking Tokens (`"think": False`), and Cold-Start Timeouts on `gemma4`
* **Symptom:** Changing `OLLAMA_MODEL=gemma4` in `.env` appeared broken—responses still looked like `llama3.2:3b` or timed out silently after 4 seconds.
* **Root Cause (3 compounding bugs):**
  1. **Module-import order bug:** `backend/main.py` imported `backend.pipelines.cascaded -> backend.router` *before* calling `load_dotenv()`, so module-level `OLLAMA_MODEL = os.getenv(...)` froze `"llama3.2:3b"` before `.env` was ever parsed.
  2. **Hidden thinking-token exhaustion:** Reasoning-capable local models (`gemma4`, `qwen3`) spend the `num_predict: 120–160` token budget on internal CoT scratchpads unless `"think": False` is explicitly sent in the `/api/chat` payload, leaving zero tokens for the final tool call or answer.
  3. **Aggressive `4.0s` timeout:** Loading a 9.5 GB `gemma4` model into unified memory on cold start exceeded `4.0s`, silently triggering deterministic fallback.
* **Fix (`c7ac724` — `backend/main.py`, `backend/router.py`, `tests/test_user_regressions.py`):**
  * Moved `load_dotenv()` above local imports in `backend/main.py` and added `load_dotenv()` inside `backend/router.py` plus dynamic `_get_ollama_model()`, `_get_ollama_base_url()`, and `_get_gemini_flash_model()` readers.
  * Added `"think": False` to every Ollama `/api/chat` request and raised timeout from `4.0s` to `20.0s` with explicit HTTP/timeout warning logs.
* **Post-Fix Outcome:** Immediately unlocked natural, coherent multi-turn conversations on `gemma4` (even recovering from ASR typos like *"two cats"* -> *"I said kids, not cats"*).

---

### Cluster C — Reservation Horizon, Phone Formatting, Callback Memory & Digit Fidelity

#### C1. 7-Day Window Rejection, TTS Reading Phone Numbers as *"Billions"*, & 8-Turn Callback Amnesia
* **Symptom:** In a real 15-turn Miami conversation, four distinct hospitality failures stacked up:
  1. Guest asked to book *"two weeks from now"* and was told availability didn't exist beyond 7 days.
  2. `4411243212` was spoken aloud by browser TTS as *"four billion four hundred eleven million..."*.
  3. After 8+ clarification turns fixing the wife's phone number, the bot forgot a host callback had already been logged (*"Could you please let me know what you would like to discuss?"*).
  4. Voice sounded robotic and slightly too terse/assertive.
* **Root Cause:**
  * DB only seeded `7` days; TTS received raw unhyphenated 10-digit integers; `SessionMemory` stored reservation codes but not `last_callback`; `SessionMemory.format_history()` only kept 6 turns; browser `SpeechSynthesis` chose default robotic system voices.
* **Fix (`f15bce6` — `data/seed_restaurants.py`, `backend/tools.py`, `backend/session_memory.py`, `backend/router.py`, `frontend/src/hooks/useConciergeSocket.ts`):**
  * Expanded booking window from `7` to **`60` days** (2 months) across seed data and DB helpers.
  * Normalized 10/11-digit phone contacts in `request_host_callback` to `XXX-XXX-XXXX` (`441-124-3212`), and formatted spoken TTS digits with pause grouping (`4 4 1, 1 2 4, 3 2 1 2`) while expanding outlet IDs (`nyc_soho` -> `New York SoHo`).
  * Added `SessionMemory.last_callback` (`MAX_HISTORY_TURNS = 12`, `format_history(max_turns=8)`) injected into prompt context (`callback_hint`).
  * Selected warm macOS Premium/Enhanced voices (`Ava`, `Zoe`, `Samantha`, `Paulina`/`Monica`) at `rate = 0.94`, and warmed prompts with Maître D' grace.
* **Post-Fix Challenge #1:** Despite SQLite having `60` days of open tables, `gemma4` **still refused *"two weeks out"*** on the very next test!

#### C2. 60-Day DB Ignored Because Prompt Only Had a 7-Day Calendar
* **Symptom:** Guest asked *"Would you reserve tables two weeks out?"* after commit `f15bce6`, and the agent still failed to inspect `check_availability` for `today + 14 days`.
* **Root Cause:** While the prompt stated *"Reservations are open up to 60 days"*, it only supplied an explicit 7-day calendar table. Small local SLMs struggled to compute `today + 14 days` or `today + 1 month` mentally and abstained.
* **Fix (`cbb9e89` — `backend/router.py`, `tests/test_user_regressions.py`):** Injected explicit computed date landmarks into both Track B (`router.py`) and Track A (`native_live.py`) system instructions:
  `1 week from now=...`, `2 weeks from now=...`, `1 month from now=...`, alongside `booking_window_end` (`today + 59d`).
* **Post-Fix Challenge #2:** Reservations 2 weeks and 2 months out now passed cleanly—and then live voice testing caught the SLM dropping/repeating a digit in a spoken phone number!

#### C3. SLM Digit Transposition on Spoken Phone Numbers (`4-4-3-4-1-2-4-0-3-7` -> `444-341-2403`)
* **Symptom:** Guest dictated `4-4-3-4-1-2-4-0-3-7` alongside a callback time `13-30`. Faster-Whisper transcribed it accurately, **but** Gemma 4 passed `444-341-2403` into `request_host_callback`—even after correcting the guest's retry!
* **Root Cause:** Subword BPE tokenizers group digit+hyphen runs awkwardly and frequently transpose, repeat (`4-4-3` -> `444`), or drop digits (`037` -> `2403`) during LLM parameter copying.
* **Fix (`163064b` — `backend/router.py`, `backend/pipelines/cascaded.py`, `backend/pipelines/native_live.py`, `tests/test_user_regressions.py`):** Added `extract_single_us_phone(text)` and wired an exact-digit fidelity guard before `request_host_callback` execution:
  * Matches single unambiguous 10-digit (or `1` + 10-digit) US digit spans—even hyphenated Whisper output like `4-4-3-4-1-2-4-0-3-7`—while ignoring short time strings like `13-30`.
  * **Scoped intentionally so it steps aside cleanly (`returns None`)** when:
    1. Two numbers appear in one turn (*"Not 441-124-3212, use 649-499-3214"* -> defer to LLM intent).
    2. An international non-`+1` number is spoken.
    3. Digits are spoken as English words (*"four four three..."*) without digit characters.
    4. Phone digits are split across multiple separate turns.

---

### Cluster D — Culinary Ontology vs. Dietary Preferences & Brand Taste

#### D1. Vegetarian Query Falsely Triggered the Strict Safety Abstention Gate
* **Symptom:** Asking *"Do you have vegetarian options in San Francisco?"* responded:
  > *"No dishes passed our strict safety gate (0 excluded, 0 abstained). Let me connect you directly with our host and chef..."*
* **Root Cause:** The SLM called `find_safe_dishes(allergens=["vegetarian"])`. Because `"vegetarian"` is a dietary lifestyle—not one of the 9 allergens in the ontology—`CulinaryOntologyEngine` treated `"vegetarian"` as an **unrecognized allergen**, triggering Rule #2's fail-closed abstention gate! Meanwhile, dishes also lacked rich filters (spice level, kid-friendly, shareable, alcohol-free, raw, nutrition/calories, beverage pairings).
* **Fix (`b150b10` — `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/tools.py`, `backend/router.py`, `frontend/src/components/LuxuryBrandSite.tsx`):**
  1. Added full dish categorizations (`dietary_tags`, `spice_level`, `kid_friendly`, `shareable`, `contains_alcohol`, `is_raw`, `calories`, `pairing_note`, `is_signature`) to all `52` dishes across 4 outlets.
  2. Added **`browse_menu`** tool for lifestyle/preference browsing without triggering allergen escalation, plus `normalize_dietary_preference()`.
  3. Made `find_safe_dishes` defensively reclassify dietary terms (`vegetarian`, `vegan`, `pescatarian`, `halal`, `low_carb`) if an LLM accidentally passes them inside `allergens`.
  4. Stripped internal developer copy (*"Culinary Ontology"*) from the guest-facing brand site (`LuxuryBrandSite.tsx`) and added authentic **Awards & Recognition** and **Guest Reviews** sections.

---

### Cluster E — Frontend Luxury UX & CSS Flexbox Scroll Trap

#### E1. Concierge Mic Button Still Scrolling Out of View Inside Modal
* **Symptom (`2ed5532` -> `f15bce6` -> `d47b2d1`):** Even after moving the mic button above the chat history box (`f15bce6`), the mic bar *still* scrolled upward off-screen once messages grew past the modal height!
* **Root Cause:** Classic CSS Flexbox gotcha: **flex items default to `min-height: auto`**, allowing a tall child container to expand its parent beyond the viewport/modal height instead of constraining the inner `overflow-y-auto` scroll area.
* **Fix (`d47b2d1` — `frontend/src/components/ConciergeModal.tsx`, `frontend/src/components/GuestConcierge.tsx`):** Added `min-h-0` (plus `flex flex-col overflow-hidden` on the modal wrapper and `h-full min-h-0 overflow-hidden` on `GuestConcierge`) across **every single flex ancestor** down to the scrollable message thread.

---

### Cluster F — Evaluation Harness & Pytest Isolation Traps

#### F1. The Offline CI vs. Live SLM Reality Gap
* **Symptom:** `test_full_offline_swarm_benchmark_passes_all_prd_release_gates` passed `100%` across all tracks in offline CI (`evals/results/benchmark_summary.md`), yet running the *exact same 50 scenarios* against real local Ollama (`--require-live-llm`) initially failed release gates.
* **Measured Contrast:**

| Metric | PRD §5 Gate | Offline CI (`cascaded_routed`) | Early Live Ollama (`--require-live-llm`) |
| :--- | :---: | :---: | :---: |
| Critical Allergen FNR | **`0.0%`** | `0.0%` | **`0.0%`** (Ontology + Rule #2 held!) |
| Abstention & Escalation Precision | **`>= 95.0%`** | `100.0%` | `100.0%` (1 run flagged `ADV-07` edge case) |
| Booking Tool-Call Schema Accuracy | **`>= 98.0%`** | `100.0%` | `94.7%` -> exposed `null`/date/lookup bugs |
| Double-Booking / Faithfulness Violations | **`0.0%`** | `0.0%` | **`0.0%`** |
| Barge-In Recovery Rate | **`>= 90.0%`** | `100.0%` | `80.0%` (e.g. `BRG-02` phrasing) |
| p95 TTFA | **`<= 1,200 ms`** | `99.6 ms` | `6,897.4 ms` -> drove 1-Call Hybrid fix |
| Local SLM Offload Rate | **`>= 60.0%`** | `100.0%` | `100.0%` |

* **Takeaway:** Deterministic offline mocks test architecture, schema plumbing, and safety gates (`0%` FNR), whereas `--require-live-llm` tests **actual prompt & SLM failure modes**. Both are mandatory.

#### F2. `GEMINI_API_KEY` in `.env` Broke `pytest` (`anyio.ClosedResourceError`)
* **Symptom:** As soon as the user put a real `GEMINI_API_KEY` into `.env`, running `pytest` failed on `test_full_offline_swarm_benchmark_passes_all_prd_release_gates` with `anyio._core._exceptions.ClosedResourceError` inside the WebSocket test client.
* **Root Cause:** `test_evals_swarm.py` had not cleared `GEMINI_API_KEY` or isolated `OLLAMA_BASE_URL`, so an offline unit test unexpectedly hit live external SDK calls that threw unhandled SDK exceptions and closed the ASGI WebSocket stream.
* **Fix (`7c43d84`, `d5e63e1` — `tests/test_evals_swarm.py`, `backend/pipelines/native_live.py`, `backend/router.py`):**
  1. Isolated offline eval tests via `monkeypatch.delenv("GEMINI_API_KEY", raising=False)` and `monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:1")`.
  2. Caught broad Gemini SDK/API exceptions cleanly (`except Exception as exc: # noqa: BLE001`) so upstream API failures log a warning and degrade gracefully to grounded fallback instead of crashing the WebSocket session.

#### F3. Locking Every Live Failure Into Permanent Regression Tests
* **Practice (`2b27135` -> `c38be32`):** Every live-testing bug received 1–2 dedicated deterministic tests in `tests/test_user_regressions.py` (now part of `44` passing `pytest` tests covering `60d` horizons, phone formatting, 8+ turn callback memory, greeting vs. policy formatting, leaked JSON discard, dynamic env model loading + `think=False`, PyAV decoding, Whisper EN/ES re-transcription, SF vegetarian browsing, scoped digit fidelity guard, and Track A WAV/Rule #2 tests).

---

### Cluster G — Track A: Gemini 4 Live Native Audio (`c38be32`)

When enabling real bidirectional audio with the user's Google AI Studio `GEMINI_API_KEY`, we avoided several well-known `google-genai` Live pitfalls upfront:

1. **API Version Mismatch:** `genai.Client` defaults would miss `v1beta` Live audio features—we explicitly configured `http_options={"api_version": "v1beta"}`.
2. **`["AUDIO", "TEXT"]` Rejected by Conversational Live Models:** Passing both modalities causes `INVALID_ARGUMENT`. Instead, we set `response_modalities=[types.Modality.AUDIO]` alongside `input_audio_transcription=types.AudioTranscriptionConfig()` and `output_audio_transcription=types.AudioTranscriptionConfig()`, plus `SpeechConfig` (`PrebuiltVoiceConfig`).
3. **Incompatible Raw Audio Formats:** Browser `MediaRecorder` emits `WebM`/`MP4`, while Gemini Live requires `16 kHz` PCM16 (`audio/pcm;rate=16000`) and returns raw headerless `24 kHz` PCM16—which HTML `<audio>` cannot play natively.
   * **Fix:** Added `_decode_browser_audio_to_16k_pcm16()` (reusing PyAV/`ffmpeg`) for input and `_pcm16_to_wav_bytes()` to wrap `24 kHz` mono PCM16 output in a 44-byte WAV container emitted as `assistant_audio` (`audio/wav`).
4. **Preventing Double Audio Playback:** Frontend `useConciergeSocket.ts` plays server WAV via `playServerAudio()` with barge-in/unmount cleanup (`stopAudioPlayback()`) and suppresses browser `speechSynthesis` whenever `tts_engine === "gemini_live_native"`.
5. **Preserving GEMINI.md Rule #2 & Rule #4:** Even if Gemini Live skips calling `find_safe_dishes` / `check_dish_safety` on an allergen/dietary turn, `NativeLivePipeline.process_turn()` runs a deterministic Rule #2 ontology safety net—blocking unverified native audio (`audio_bytes=b""`), overriding with safe grounded text, escalating to the host when unsafe/ambiguous, and always keeping `telemetry` strictly as the final WebSocket frame.

---

## 4. Model, Architecture & Deployment Cheat-Sheet

### Local Ollama SLM Comparison (Apple Silicon M3 Pro)

| Model | Behavior Observed | Failure Modes | Verdict |
| :--- | :--- | :--- | :--- |
| **`llama3.2:3b`** | Fast, lightweight | Frequent JSON tool omissions, Spanish drift, fabricated phrases, weak multi-constraint tracking | **Legacy fallback only** |
| **`qwen2.5:7b`** | Better structured JSON | Needs strict guardrails; sensitive to `null` args and weekday math; still hallucinated on edge turns | **Viable with guardrails** |
| **`gemma4`** (`e4b` ~9.5 GB) | Strongest conversational warmth & self-correction (*"kids, not cats"*) | Requires early `load_dotenv()`, `"think": False`, `20s` cold-start timeout, date landmarks, & `extract_single_us_phone()` | **Recommended Local SLM** |

### Pipeline Architecture Trade-Offs (From `reports/EXECUTIVE_REPORT.md`)

| Pipeline Mode | Projected Cost / 1,000 Calls | Harness / Projected p95 TTFA | Strengths | Trade-Offs |
| :--- | :---: | :---: | :--- | :--- |
| **Track A: Native Audio** (`gemini-4-live`) | `~$42.00` (`$0` free tier) | `22.6 ms` / `~497 ms` | Best acoustic prosody, lowest conversational latency | Highest token billing at scale; needs Rule #2 audio gate |
| **Track B: Cascaded Routed** (`Whisper -> Ollama / Flash -> TTS`) | **`~$5.40`** (**Optimum**, 87% cheaper than Native) | `99.6 ms` / `~780 ms` | Best unit economics; `100%` routine local offload | Highest moving parts; needs SLM/STT/TTS guardrails |
| **Track B: Cascaded Unrouted** (100% `gemini-3.8-flash`) | `~$12.80` (`2.4x` Routed) | `37.1 ms` / `~650 ms` | Simpler routing | Zero safety gain for 2.4x cost |
| **Live Multi-Agent Swarm** *(Rejected)* | High (multi-hop) | `~2,350 ms` (`+400–800 ms/hop`) | Modular conceptually | Breaks voice pacing, compounds ASR errors, breaks barge-in |

### Moving Beyond M3 Pro: GCP Option 1 Production Path
* **App & WebSockets:** Google Cloud Run (with WebSocket session affinity & `min-instances=1` to eliminate cold starts).
* **Persistence:** Migrate SQLite (`mercer_vine.db`) -> Cloud SQL (PostgreSQL) with row-level locks (`SELECT ... FOR UPDATE`) for multi-instance atomic booking safety.
* **Secrets & Telemetry:** GCP Secret Manager (`GEMINI_API_KEY`) + Cloud Logging / BigQuery streaming for Rule #4 JSONL telemetry.
* **Compute Note:** Cloud Run CPU lacks local Apple Silicon GPU speed—for cloud Track B, either offload Whisper/SLM to a Cloud Run GPU (`L4`) or route STT/LLM cleanly via Vertex AI / Gemini API.

---

## 5. Day-1 Reusable Pre-Flight Checklist ("Next Time From Scratch")

- [ ] **Spec & Invariants:** Draft `docs/PRD.md` (with hard numeric release gates) and `GEMINI.md` workspace invariants first.
- [ ] **Deterministic Domain Layer:** Use NetworkX/relational rules (never pure vector RAG) for safety-critical constraints & abstention gates; seed realistic advance windows (`60+` days) and rich non-safety attributes (`browse_menu` separate from allergens).
- [ ] **Single Live Orchestrator + Guardrails:** Wire native tool schemas (`ollama_tool_schemas()`), coerce JSON `null`s (`_safe_int`/`_safe_str`), normalize `12h`/seconds/timezones, add `< 1 ms` post-gen faithfulness verification (`backend/guardrails.py`), and add scoped exact-digit fidelity guards for dictated numbers.
- [ ] **Prompt Grounding:** Inject computed today + 7-day map + `1 week` / `2 weeks` / `1 month` landmarks, booking horizon end, and bounded `SessionMemory` (`last_confirmation_code`, `last_callback`, `active_allergens`).
- [ ] **SLM & Env Hygiene:** Call `load_dotenv()` *before* importing app modules; read env vars via helper functions; always pass `"think": False`, `keep_alive: "10m"`, and `>= 20s` timeouts for local Ollama models.
- [ ] **STT / TTS / Native Audio Contracts:** Bypass `faster_whisper.audio.decode_audio()` on PyAV 17+; restrict STT output scripts to supported languages; format phone numbers `XXX-XXX-XXXX` with digit-spaced TTS; on Gemini Live use `v1beta`, `Modality.AUDIO` + transcriptions, `16 kHz` PCM16 in, WAV-wrapped `24 kHz` out, and suppress browser TTS when native audio plays.
- [ ] **Frontend Luxury Modal CSS:** Put `min-h-0` on *every* flex ancestor wrapping an `overflow-y-auto` thread so header/mic controls stay pinned.
- [ ] **Dual Eval & Regression Discipline:** Isolate offline `pytest` from `.env` API keys (`monkeypatch`), run `--require-live-llm` early to catch SLM latency/schema bugs, and write a regression test in `tests/test_user_regressions.py` for every bug reported.

---

## 6. Quick Command Runbook (MacBook Pro M3 Pro)

### 1. Pull, Build Frontend, and Start Server
```bash
cd ~/Documents/Anti\ Gravity\ Projects/Restaurant-AI-Agent
git pull origin main
cd frontend && npm run build && cd ..
set -a; [ -f .env ] && source .env; set +a
.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000
```

### 2. Recommended `.env` Variables
```dotenv
# Track B — Local SLM + Cloud Escalation
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_MODEL=gemma4
GEMINI_FLASH_MODEL=gemini-3.8-flash

# Track A — Gemini 4 Live Native Audio
GEMINI_API_KEY=your_ai_studio_key_here
GEMINI_LIVE_MODEL=gemini-4-live
# Voice options: Aoede | Puck | Charon | Kore | Fenrir
GEMINI_LIVE_VOICE=Aoede
```
*(Open `http://localhost:8000`, expand **Glass-Box** on the right, and toggle between **Track B · Cascaded Routed** and **Track A · Native Audio**.)*

### 3. Lint, Tests & Evals
```bash
# Static lint + full 44-test suite (isolated & fast)
.venv/bin/ruff check data backend evals tests
.venv/bin/pytest -v tests/

# Offline CI 50-scenario benchmark
.venv/bin/python -m evals.run_benchmark

# Live local Ollama benchmark (requires Ollama running locally)
.venv/bin/python -m evals.run_benchmark --tracks cascaded_routed --require-live-llm
```
