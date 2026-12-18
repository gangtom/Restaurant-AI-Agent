# Mercer & Vine Voice Concierge — Engineering Journal

**Author:** Venkata Narsi Reddy Gangula & Engineering Pair  
**Repository:** `gangtom/Restaurant-AI-Agent`  
**Commits Covered:** `9605219` -> `c38be32` (29 commits across 6 build & hardening phases)  
**Target Environment:** Local Apple Silicon (MacBook Pro M3 Pro) + Google AI Studio Free Tier (`$0` cloud spend)  
**Current Verification Baseline:** `44/44` `pytest` tests passing · `ruff` clean · Vite `tsc -b` build clean · `50`-scenario evaluation suite

> **Purpose of This Document:** Technical postmortem, architecture log, and build runbook covering **how the system was implemented**, **bugs encountered in live testing**, **fixes**, **second-order regressions introduced after fixes**, model/latency trade-offs, and local verification commands.  
> *For product goals, UX decisions, release gates, and evaluation framing, see [`PM_JOURNAL_v2.md`](./PM_JOURNAL_v2.md).*

---

## 1. Technical Snapshot & 10 Notes for Rebuilding From Scratch

### System Vital Signs
* **4 Flagship Outlets:** New York SoHo (`nyc_soho`), San Francisco Jackson Square (`sf_jackson_sq`), Chicago West Loop (`chi_west_loop`), Miami Brickell (`mia_brickell`)
* **Deterministic Grounding:** `52` dishes across `9` canonical allergens (`CulinaryOntologyEngine` in NetworkX) + atomic SQLite inventory seeded `60` days ahead with 90-minute turn-time enforcement (`BookingEngine`)
* **10 Deterministic Tools (`ConciergeTools`):** `check_dish_safety`, `find_safe_dishes`, `browse_menu`, `get_outlet_policy`, `check_availability`, `create_reservation`, `modify_reservation`, `cancel_reservation`, `lookup_reservation`, `request_host_callback`
* **Dual-Track Voice Pipelines:** Track A (**Native Speech-to-Speech** via `gemini-4-live`) and Track B (**Cascaded + Routed** via Faster-Whisper -> Ollama SLM / `gemini-3.8-flash` -> Web Speech / local TTS)
* **Budget:** `$0` cloud spend (`load_dotenv()`, Ollama local models, Faster-Whisper CPU `int8`, Gemini free-tier endpoints)

### 10 Notes for Rebuilding From Scratch
1. **Lock `PRD.md` and `GEMINI.md` invariants before writing code.** Having numeric gates (`0.0%` allergen FNR, `0.0%` double-bookings) and UI/telemetry boundaries documented early prevented scope drift during rapid bugfix iterations.
2. **Use a typed graph—not vector RAG—for culinary negation and kitchen cross-contact.** Vector similarity fails on *"no hidden butter"* and outlet-specific rules (Chicago's shared fryer vs. SF's dedicated nut-free station). Modeling `Outlet -> KitchenStation -> Dish -> Ingredient -> Allergen` in NetworkX with an **Abstention Gate** kept critical allergen FNR at `0.0%`.
3. **Keep a single orchestrator on the live voice hot path.** Inter-agent hops add `400–800 ms` per hop, compound ASR errors, and break barge-in cancellation. Put multi-role testing offline in CI (`evals/offline_swarm.py`).
4. **Never rely solely on mocked offline CI—run `--require-live-llm` early.** Offline fallbacks scored `100%` while hiding real Ollama JSON `null` crashes, cold-start timeouts, and barge-in phrasing issues (`94.7%` schema & `80.0%` barge-in in initial live SLM tests).
5. **Pair native tool-calling with a `< 1 ms` post-generation faithfulness audit.** Local SLMs (3B–9B) hallucinate confirmations, invent entities (*"hotel messaging system"*), leak raw JSON, or drift languages unless audited deterministically against `TOOL_RESULT` (`backend/guardrails.py`).
6. **Inject explicit date landmarks instead of expecting SLMs to do calendar arithmetic.** Small models miss weekday alignment (*Dec 18 vs. Dec 19*) and relative spans (*"two weeks from now"*). Inject a `7-day` calendar map alongside explicit `1 week`, `2 weeks`, `1 month`, and `60-day` boundary dates.
7. **Guard dictated literal strings (phone numbers) outside the LLM.** BPE tokenization causes SLMs to transpose digits (`4-4-3-4-1-2-4-0-3-7` -> `444-341-2403`), and TTS reads unhyphenated 10-digit strings (`4411243212`) as *"four billion..."*. Combine `XXX-XXX-XXXX` formatting with scoped exact-digit overrides.
8. **Set `min-h-0` on *every* flex ancestor in a scrolling modal layout.** Moving a mic bar outside a chat list is not enough inside a constrained modal because flex items default to `min-height: auto`.
9. **Call `load_dotenv()` before importing app modules and pass `"think": False` to Ollama reasoning models.** Reading `os.getenv("OLLAMA_MODEL")` at import time locks the default model before `.env` loads, and reasoning models (`gemma4`, `qwen3`) spend the entire `num_predict` budget on hidden thinking tokens unless `"think": False` and a `>= 20s` timeout are set.
10. **Match Gemini Live `v1beta` audio and modality constraints.** Conversational Live models reject `["AUDIO", "TEXT"]`—use `response_modalities=[Modality.AUDIO]` with audio transcription configs, convert input to `16 kHz` PCM16, wrap `24 kHz` PCM16 output in WAV headers for `<audio>` playback, and enforce the Rule #2 allergen gate before emitting audio.

---

## 2. Phase-by-Phase Build Chronology

| Phase | Key Commits | What Was Built | Primary Artifacts |
| :--- | :--- | :--- | :--- |
| **0. Spec & Invariants** | `9605219`, `183e3ec`, `f8d964a` | Product Requirements Document and 5 workspace engineering invariants. | `docs/PRD.md`, `GEMINI.md` |
| **1. Data & Deterministic Core** | `7d7d7fc` | Grounded menu dataset (`52` dishes, `4` outlets, hidden ingredients, shared stations), NetworkX safety graph, atomic SQLite booking engine with 90-min turn times & best-fit sizing, and unit tests. | `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/booking_engine.py`, `tests/test_ontology_engine.py`, `tests/test_booking_engine.py` |
| **2. Dual-Mode API & UI** | `6fd4daf` | FastAPI WebSocket `/ws/concierge`, Track A scaffold (`native_live.py`), Track B pipeline (`cascaded.py` + `router.py`), JSONL telemetry (`telemetry.py`), shared `ConciergeTools`, Dual-View React UI (`GuestConcierge.tsx` + `GlassBoxDrawer.tsx`). | `backend/main.py`, `backend/tools.py`, `backend/router.py`, `backend/telemetry.py`, `frontend/src/` |
| **3. Offline Eval Harness & Reports** | `8054fb6`, `4b1c63e` | `40`-scenario offline benchmark (`AdversarialCallerAgent`, `DeterministicSafetyAuditorAgent`, `LatencyTelemetryProfilerAgent`), Jupyter Pareto & parity notebook, benchmark summary report (`reports/EXECUTIVE_REPORT.md`). | `evals/scenarios.json`, `evals/offline_swarm.py`, `evals/run_benchmark.py`, `reports/benchmark_analysis.ipynb`, `reports/EXECUTIVE_REPORT.md` |
| **4. Live Hardening & Regression Suite** | `24157c0` – `163064b` | M3 Pro live testing surfaced failure cascades across STT, Ollama tool-calling, SLMs (`llama3.2:3b` -> `qwen2.5:7b` -> `gemma4`), guardrails, 60-day horizons, phone fidelity, and vegetarian vs. allergen routing; added regression suite. | `backend/guardrails.py`, `backend/session_memory.py`, `tests/test_guardrails_and_tool_calling.py`, `tests/test_session_memory.py`, `tests/test_user_regressions.py` |
| **5. Editorial Web Frontend & Modal** | `2ed5532` – `b150b10` | Multi-city restaurant site with photography, reviews, awards, cleaned non-technical page copy, auto-open (`~25s`) concierge modal (`ConciergeModal.tsx`), pinned mic bar, and dish metadata + `browse_menu` tool. | `frontend/src/components/LuxuryBrandSite.tsx`, `frontend/src/components/ConciergeModal.tsx`, `frontend/public/images/` |
| **6. Track A Gemini 4 Live** | `c38be32` | Bidirectional audio + 10 tools over `v1beta` (`Modality.AUDIO`, transcriptions, `SpeechConfig`), browser WAV playback without double TTS, and Rule #2 allergen safety gate blocking unverified audio. | `backend/pipelines/native_live.py`, `frontend/src/hooks/useConciergeSocket.ts`, `tests/test_user_regressions.py` |

---

## 3. The Failure, Fix & Post-Fix Cascade Registry

Operational log documenting **each failure**, its **root cause**, the **fix**, and **what broke *next* as a second-order consequence**.

---

### Cluster A — Voice Input & Local Speech-to-Text (STT)

#### A1. Assistant Interrupting Mid-Sentence (Web Speech Cutoff)
* **Symptom:** In initial M3 Pro voice tests, the assistant responded on short mid-thought pauses before the speaker finished.
* **Root Cause:** Browser `webkitSpeechRecognition` ran with default non-continuous single-utterance mode.
* **Fix (`24157c0` — `frontend/src/components/GuestConcierge.tsx`):** Enabled continuous recognition with interim live transcript preview and a `1.5s` trailing silence debounce before dispatching `user_text`.
* **Post-Fix Challenge:** Even with debounce, browser Web Speech API struggled on accents, fast numbers, and **English/Spanish/Spanglish code-switching** because it forces a single pre-selected recognition locale—prompting server-side audio capture via Faster-Whisper.

#### A2. Faster-Whisper Migration Crashes Immediately on PyAV 17+
* **Symptom:** After wiring browser `MediaRecorder` (`WebM`/`MP4`) streaming to `LocalSTTAdapter` (`8cff21c`), every voice turn raised:
  ```text
  TypeError: open() got an unexpected keyword argument 'metadata_errors'
  ```
  inside `faster_whisper/audio.py -> av.open(input_file, mode="r", metadata_errors="ignore")`.
* **Root Cause:** The environment had **PyAV 17+**, which removed the deprecated `metadata_errors` kwarg still passed by `faster_whisper.audio.decode_audio()`.
* **Fix (`1aeeb15` — `backend/pipelines/cascaded.py`):** Bypassed `faster_whisper.audio.decode_audio()` with `_decode_audio_to_16k_float32()` using `av.open(file_path, mode="r")` + `av.AudioResampler(format="s16", layout="mono", rate=16000)` returning `float32`, backed by a `subprocess` `ffmpeg` fallback.
* **Post-Fix Challenge:** Once audio decoding worked, Whisper auto-detected unsupported languages on non-English food names, and Apple Silicon `ctranslate2` began logging a tip on first load:
  > `[ctranslate2] [warning] Tip: experimental MPS backend is available... Try device="mps".`
  *(Kept `device="cpu", compute_type="int8"` deliberately because `ctranslate2`'s `mps` backend is experimental and unstable with `int8`; the log line is benign.)*

#### A3. Hindi / Garbled `???????` Transcription on *"Paneer Butter Masala"*
* **Symptom:** Asking *"Can the chef make paneer butter masala?"* rendered as `???????` in chat.
* **Root Cause:** Unconstrained Whisper auto-detection classified the dish name as Hindi (`hi`) and emitted Devanagari or unsupported tokens that degraded to `???` or `U+FFFD`—violating PRD §6 (`en` and `es` only in `v1`).
* **Fix (`ff3edd3` — `backend/pipelines/cascaded.py`, `tests/test_user_regressions.py`):**
  1. Added a hospitality `EN`/`ES` `initial_prompt` to bias decoding.
  2. Added `LocalSTTAdapter._has_non_latin_or_garbled()` checking `info.language not in ("en", "es")`, `"???"`, `"\ufffd"`, or non-Latin letters (`ord(ch) > 0x024F`), re-running `transcribe()` on the decoded buffer with `language="en"`.
* **Post-Fix Challenge:** Spoken 10-digit phone numbers decoded cleanly as hyphenated sequences (`4-4-3-4-1-2-4-0-3-7`), exposing a downstream SLM digit-transposition bug documented in **Cluster C3**.

---

### Cluster B — Multi-Turn Memory, Language Drift & Local SLM Tool-Calling Cascade

> **Note:** Fixing one LLM failure in this chain repeatedly exposed the layer directly beneath it until all 7 sub-layers were hardened together.

#### B1. Stateless Context Loss -> `/api/generate` Language Drift & Duplicate Bookings
* **Symptom:** Follow-ups like *"I'm allergic to tree nuts"* -> *"What about the duck?"* lost the allergen; follow-ups after booking (*"Why not 10 PM?"*) either switched into Spanish mid-English session or created duplicate reservations.
* **Root Cause:**
  1. Sessions originally retained no turn state.
  2. After adding `SessionMemory` (`b91816a`), flattening chat history into Ollama `/api/generate` caused small models to mimic Spanish context tokens or mistake slot questions for new `create_reservation` calls.
* **Fix (`b91816a`, `2def1c0` — `backend/session_memory.py`, `backend/router.py`, `tests/test_session_memory.py`):**
  * Added per-WebSocket `SessionMemory` (`active_allergens`, `severity`, `pending_booking`, `last_confirmation_code`, bounded history).
  * Switched Ollama to structured **`/api/chat`** message roles with strict `EN`/`ES` language locks and explicit `lookup_reservation` vs. `create_reservation` separation (`test_booking_lookup_and_why_not_10pm_do_not_create_duplicate`).
* **Post-Fix Challenge:** Regex routing remained brittle on conversational phrasing (*"next Friday with my wife and two kids"*), and unconstrained 3B/7B models fabricated confirmation codes, `"hotel's messaging system"`, and `"minimum party size of 12"`.

#### B2. Regex Routing & SLM Hallucinations -> Native Tool-Calling + Post-Gen Faithfulness Audit
* **Symptom:** Small SLMs invented confirmation codes when DB checks failed, fabricated house policies, confused EST vs. SF PST hours, and claimed callbacks were logged before collecting phone numbers.
* **Root Cause:** Heuristic regexes failed on complex phrasing, and Ollama outputs went straight to the guest without cross-checking `TOOL_RESULT`.
* **Fix (`fa466cc` — `backend/tools.py`, `backend/router.py`, `backend/guardrails.py`, `evals/scenarios.json`):**
  * Enabled native Ollama `/api/chat` tool-calling (`try_ollama_native_tool_call()` + `ConciergeTools.ollama_tool_schemas()`).
  * Added `convert_time_to_outlet_tz()` for explicit timezone conversion (`7 PM EST` -> SF `PST`).
  * Implemented `< 1 ms` deterministic post-generation auditing (`verify_reply_faithfulness()` in `backend/guardrails.py`), replacing violations with a grounded template.
  * Expanded `evals/scenarios.json` (`40` -> `50` scenarios) and added `--require-live-llm` to `evals/run_benchmark.py`.
* **Post-Fix Challenge #1 (Crash):** Immediately crashed on the first `--require-live-llm` run.

#### B3. JSON `null` Tool Arguments Crash (`TypeError: int() ... NoneType`)
* **Symptom:** `python -m evals.run_benchmark --tracks cascaded_routed --require-live-llm` aborted with:
  ```text
  TypeError: int() argument must be a string, a bytes-like object or a real number, not 'NoneType'
  ```
  at `party_size=int(args.get("party_size", 2))` in `backend/tools.py`.
* **Root Cause:** LLMs often emit explicit `{"party_size": null}` rather than omitting optional keys; `dict.get("party_size", 2)` returns `None` when the key exists with value `null`.
* **Fix (`48e8d4e` — `backend/tools.py`, `tests/test_guardrails_and_tool_calling.py`):** Added defensive `_safe_int()`, `_safe_str()`, and `_safe_list()` coercion helpers across tool handlers.
* **Post-Fix Challenge #2 (Latency & Date Math):** With crashes resolved, the live benchmark finished—exposing `4,354 ms` p50 / `6,897 ms` p95 TTFA, `"19:00:00"`/`"7:00 PM"` parsing misses, and Friday date drift (*Dec 19 instead of Dec 18*).

#### B4. Two-Call Latency (`6.9s` p95) & Weekday Date Math Errors
* **Symptom:** Live Ollama p95 TTFA hit `6,897 ms` (above the `1,200 ms` gate), `12h`/seconds strings failed time checks, and *"this Friday"* shifted by one day.
* **Root Cause:**
  1. Every routed turn incurred **two sequential Ollama calls** (Tool-Call LLM -> Synthesis LLM) plus default 5-minute model unloading.
  2. LLMs emitted `"7:30 PM"` or `"19:00:00"` instead of `HH:MM` and miscalculated weekdays from a bare `today` string.
* **Fix (`e5e4fe2` — `backend/booking_engine.py`, `backend/router.py`, `backend/pipelines/cascaded.py`):**
  * Normalized `12h` and `HH:MM:SS` inputs in `booking_engine.py`.
  * Set `keep_alive: "10m"` in Ollama payloads.
  * Injected an explicit `7-day` `weekday=YYYY-MM-DD` calendar map.
  * Added the **1-Call Hybrid Flow**: factual tools (`STRUCTURED_FACTUAL_TOOLS`: bookings, safety gates, callbacks) render via deterministic templates (`format_grounded_response()`), removing the second LLM call.
* **Post-Fix Challenge #3 (Canned Policy Dumps):** Because `get_outlet_policy` sat in `STRUCTURED_FACTUAL_TOOLS` and fallback greetings routed to `get_outlet_policy`, casual hellos dumped rigid dress-code and valet templates.

#### B5. Casual Greetings Triggering Canned `get_outlet_policy` Dumps
* **Symptom:** Casual openings (*"Hey Watson, how are you doing?"*) received full policy walls listing dress code, valet, and corkage.
* **Root Cause:** `IntentRouter` fallback mapped `general_hospitality` to `tool_name="get_outlet_policy"`, and `STRUCTURED_FACTUAL_TOOLS` bypassed LLM response phrasing.
* **Fix (`b59dd79` — `backend/router.py`, `backend/pipelines/cascaded.py`):**
  * Removed forced `get_outlet_policy` from `general_hospitality` fallback (`tool_name=None`).
  * Enabled `try_ollama_native_tool_call()` to return `("__direct_reply__", {"text": ...})` so greetings complete in `1` Ollama call.
  * Excluded `get_outlet_policy` from `STRUCTURED_FACTUAL_TOOLS` so policy replies answer the specific question asked.
* **Post-Fix Challenge #4 (Leaked Raw Tool JSON):** Allowing direct text replies meant malformed tool calls returned in `message.content` leaked raw JSON straight to guests.

#### B6. Raw Tool JSON Leaking Straight to Guest Chat
* **Symptom:** Ollama occasionally returned JSON snippets like `{"name": "get_outlet_policy", "parameters": {"outlet_id": "nyc_soho"}}` verbatim in chat.
* **Root Cause:** Small local SLMs periodically emit JSON in `message.content` instead of structured `message.tool_calls` (or emit truncated JSON).
* **Fix (`3680971` — `backend/router.py`, `backend/guardrails.py`, `tests/test_guardrails_and_tool_calling.py`):**
  * Added `_looks_like_tool_json()` and `_salvage_leaked_tool_call()` in `router.py` to recover valid leaked tool calls into real deterministic executions.
  * Discarded unparseable leaked JSON before display or `SessionMemory` persistence.
  * Added Rule #0 in `verify_reply_faithfulness()` blocking replies containing `"{..."`, `'"outlet_id"'`, `'"parameters":'`, or `'"tool_calls"'`.
* **Post-Fix Challenge #5 (Config Traps on `gemma4` Upgrade):** Updating `.env` to `OLLAMA_MODEL=gemma4` initially caused `20s` timeouts and empty replies because of three silent configuration bugs.

#### B7. `.env` Import Order, Thinking Tokens (`"think": False`), and Cold-Start Timeouts on `gemma4`
* **Symptom:** Setting `OLLAMA_MODEL=gemma4` in `.env` behaved as if `llama3.2:3b` were still active or timed out cleanly after 4 seconds.
* **Root Cause (3 compounding issues):**
  1. **Import order:** `backend/main.py` imported `cascaded -> router` *before* calling `load_dotenv()`, freezing `OLLAMA_MODEL = "llama3.2:3b"` at import time.
  2. **Hidden thinking tokens:** Reasoning models (`gemma4`, `qwen3`) consumed the entire `num_predict: 120–160` budget in internal CoT scratchpads unless `"think": False` was sent.
  3. **`4.0s` HTTP timeout:** Cold-loading a 9.5 GB `gemma4` checkpoint into unified memory exceeded `4.0s` and silently triggered fallback.
* **Fix (`c7ac724` — `backend/main.py`, `backend/router.py`, `tests/test_user_regressions.py`):**
  * Moved `load_dotenv()` above local imports in `backend/main.py`, added `load_dotenv()` in `backend/router.py`, and read env config dynamically via `_get_ollama_model()`, `_get_ollama_base_url()`, and `_get_gemini_flash_model()`.
  * Sent `"think": False` in every `/api/chat` payload, raised HTTP timeout to `20.0s`, and added HTTP/timeout warning logs.
* **Post-Fix Outcome:** Resolved cold-start timeouts and restored coherent multi-turn tool calls on `gemma4` (including self-corrections like *"kids, not cats"*).

---

### Cluster C — Reservation Horizon, Phone Formatting, Callback Memory & Digit Fidelity

#### C1. 7-Day Cutoff, TTS Reading Numbers as *"Billions"*, & 8-Turn Callback Amnesia
* **Symptom:** A 15-turn Miami call surfaced four stacked defects:
  1. *"Two weeks from now"* was rejected by a 7-day inventory horizon.
  2. `4411243212` was spoken aloud by browser TTS as *"four billion four hundred eleven million..."*.
  3. After 8+ clarification turns changing to a spouse's phone number, callback memory dropped (*"Could you please let me know what you would like to discuss?"*).
  4. Response wording and default voices sounded stiff.
* **Root Cause:** DB only seeded `7` days; unhyphenated 10-digit strings passed straight to `SpeechSynthesis`; `SessionMemory` tracked reservation codes but not `last_callback`; history capped at 6 turns.
* **Fix (`f15bce6` — `data/seed_restaurants.py`, `backend/tools.py`, `backend/session_memory.py`, `backend/router.py`, `frontend/src/hooks/useConciergeSocket.ts`):**
  * Expanded booking inventory from `7` to **`60` days** (2 months).
  * Normalized 10/11-digit contacts to `XXX-XXX-XXXX` (`441-124-3212`) in `request_host_callback`; formatted spoken TTS pauses (`4 4 1, 1 2 4, 3 2 1 2`) and expanded outlet IDs (`nyc_soho` -> `New York SoHo`).
  * Added `SessionMemory.last_callback` (`MAX_HISTORY_TURNS = 12`, `format_history(max_turns=8)`) into prompt state (`callback_hint`).
  * Selected macOS Enhanced/Premium voices (`Ava`, `Zoe`, `Samantha`, `Paulina`/`Monica`) at `rate = 0.94` and tuned Maître D' prompt copy.
* **Post-Fix Challenge #1:** Even with `60` days in SQLite, `gemma4` **still refused *"two weeks out"*** on the next test.

#### C2. 60-Day DB Ignored Because Prompt Only Contained a 7-Day Calendar
* **Symptom:** Asking *"Would you reserve tables two weeks out?"* after `f15bce6` still failed to call `check_availability` for `today + 14 days`.
* **Root Cause:** The prompt stated *"60 days in advance"* in prose but only supplied concrete dates for the next `7` days; the SLM declined to compute `today + 14` or `today + 30`.
* **Fix (`cbb9e89` — `backend/router.py`, `tests/test_user_regressions.py`):** Injected explicit computed landmarks (`1 week from now=...`, `2 weeks from now=...`, `1 month from now=...`, plus `booking_window_end`) into Track B and Track A system prompts.
* **Post-Fix Challenge #2:** Advance lookups succeeded—and then live dictation surfaced digit copying errors on phone numbers.

#### C3. SLM Digit Transposition on Spoken Phone Numbers (`4-4-3-4-1-2-4-0-3-7` -> `444-341-2403`)
* **Symptom:** Caller dictated `4-4-3-4-1-2-4-0-3-7` with time `13-30`. Whisper transcribed it cleanly, yet `gemma4` emitted `444-341-2403` into `request_host_callback` twice in a row.
* **Root Cause:** Subword tokenizers fragment hyphenated digit strings and transpose or drop digits during JSON parameter copying.
* **Fix (`163064b` — `backend/router.py`, `backend/pipelines/cascaded.py`, `backend/pipelines/native_live.py`, `tests/test_user_regressions.py`):** Added `extract_single_us_phone(text)` to enforce exact digits before `request_host_callback`:
  * Matches single unambiguous 10-digit (or `1` + 10-digit) US digit spans—including hyphenated Whisper transcripts—while ignoring short time strings (`13-30`).
  * **Intentionally returns `None` (defers to LLM)** when: (1) two phone numbers appear in one turn, (2) non-`+1` international numbers are given, (3) numbers are spelled as words (*"four four three..."*), or (4) digits span multiple turns.

---

### Cluster D — Culinary Ontology, Dietary Filtering & Guest-Facing Copy

#### D1. Vegetarian Query Triggered Strict Medical Abstention Gate
* **Symptom:** Asking *"Do you have vegetarian options in San Francisco?"* returned:
  > *"No dishes passed our strict safety gate (0 excluded, 0 abstained). Let me connect you directly with our host and chef..."*
* **Root Cause:** The SLM invoked `find_safe_dishes(allergens=["vegetarian"])`. Because `"vegetarian"` is a dietary tag rather than one of the 9 allergens, `CulinaryOntologyEngine` treated it as an unknown allergen and triggered Rule #2's fail-closed abstention gate. Menu items also lacked non-allergen attributes (spice, kid-friendly, shareable, alcohol-free, raw, calories, pairings).
* **Fix (`b150b10` — `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/tools.py`, `backend/router.py`, `frontend/src/components/LuxuryBrandSite.tsx`):**
  1. Added `dietary_tags`, `spice_level`, `kid_friendly`, `shareable`, `contains_alcohol`, `is_raw`, `calories`, `pairing_note`, and `is_signature` across all `52` dishes.
  2. Added **`browse_menu`** tool plus `normalize_dietary_preference()`.
  3. Taught `find_safe_dishes` to reclassify dietary tags (`vegetarian`, `vegan`, `pescatarian`, `halal`, `low_carb`) if passed inside `allergens`.
  4. Removed internal *"Culinary Ontology"* copy from `LuxuryBrandSite.tsx` and added Awards & Reviews sections.

---

### Cluster E — Modal Flex Scroll Constraints

#### E1. Concierge Mic Button Scrolling Out of View Inside Modal
* **Symptom (`2ed5532` -> `f15bce6` -> `d47b2d1`):** Moving the microphone control above the message list (`f15bce6`) was insufficient—the mic bar still scrolled out of sight once the thread exceeded modal height.
* **Root Cause:** Flex children default to `min-height: auto`, allowing inner scroll containers to expand ancestors past modal height rather than constraining `overflow-y-auto`.
* **Fix (`d47b2d1` — `frontend/src/components/ConciergeModal.tsx`, `frontend/src/components/GuestConcierge.tsx`):** Added `min-h-0` (plus `flex flex-col overflow-hidden` and `h-full min-h-0 overflow-hidden`) across **every** flex wrapper down to the scrollable message thread.

---

### Cluster F — Evaluation Harness & Pytest Isolation Traps

#### F1. Offline CI vs. Live SLM Reality Gap
* **Symptom:** `test_full_offline_swarm_benchmark_passes_all_prd_release_gates` passed `100%` in offline CI (`evals/results/benchmark_summary.md`), while running the same 50 scenarios against live local Ollama (`--require-live-llm`) initially failed release gates:

| Metric | PRD §5 Gate | Offline CI (`cascaded_routed`) | Early Live Ollama (`--require-live-llm`) |
| :--- | :---: | :---: | :---: |
| Critical Allergen FNR | **`0.0%`** | `0.0%` | **`0.0%`** (Ontology + Rule #2 held) |
| Abstention & Escalation Precision | **`>= 95.0%`** | `100.0%` | `100.0%` (`ADV-07` edge flagged) |
| Booking Tool-Call Schema Accuracy | **`>= 98.0%`** | `100.0%` | `94.7%` (exposed `null`/date/lookup gaps) |
| Double-Booking / Faithfulness Violations | **`0.0%`** | `0.0%` | **`0.0%`** |
| Barge-In Recovery Rate | **`>= 90.0%`** | `100.0%` | `80.0%` (e.g., `BRG-02` phrasing) |
| p95 TTFA | **`<= 1,200 ms`** | `99.6 ms` | `6,897.4 ms` (drove 1-Call Hybrid fix) |
| Local SLM Offload Rate | **`>= 60.0%`** | `100.0%` | `100.0%` |

* **Takeaway:** Offline fallbacks verify plumbing and safety rules (`0%` FNR), whereas `--require-live-llm` catches model latency, JSON quirks, and prompt failures.

#### F2. `GEMINI_API_KEY` in `.env` Broke `pytest` (`anyio.ClosedResourceError`)
* **Symptom:** Adding a live `GEMINI_API_KEY` to `.env` caused `test_full_offline_swarm_benchmark_passes_all_prd_release_gates` to fail with `anyio._core._exceptions.ClosedResourceError` inside Starlette `TestClient`.
* **Root Cause:** `test_evals_swarm.py` did not isolate `.env` credentials or `OLLAMA_BASE_URL`, causing offline unit tests to hit live external SDK calls whose unhandled exceptions closed the ASGI WebSocket.
* **Fix (`7c43d84`, `d5e63e1` — `tests/test_evals_swarm.py`, `backend/pipelines/native_live.py`, `backend/router.py`):**
  1. Isolated offline eval tests via `monkeypatch.delenv("GEMINI_API_KEY", raising=False)` and `monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:1")`.
  2. Wrapped Gemini SDK calls (`except Exception as exc: # noqa: BLE001`) so upstream errors log warnings and fall back cleanly instead of terminating the socket.

#### F3. Locking Live Bugs Into Permanent Regression Tests
* **Practice (`2b27135` -> `c38be32`):** Every live failure received `1–2` unit tests in `tests/test_user_regressions.py` (`44` tests total covering 60d horizons, phone formatting, 8+ turn callbacks, greeting vs. policy replies, JSON discard, dynamic env loading + `think=False`, PyAV decoding, EN/ES Whisper re-transcription, SF vegetarian browsing, digit fidelity guard, and Track A WAV/Rule #2 tests).

---

### Cluster G — Track A: Gemini 4 Live Native Audio (`c38be32`)

Key protocol and safety constraints handled while enabling Google AI Studio `GEMINI_API_KEY` native audio:

1. **API Version Requirement:** Configured `http_options={"api_version": "v1beta"}` on `genai.Client`.
2. **`["AUDIO", "TEXT"]` Rejected by Conversational Live Models:** Raises `INVALID_ARGUMENT`. Used `response_modalities=[types.Modality.AUDIO]` with `input_audio_transcription=types.AudioTranscriptionConfig()`, `output_audio_transcription=types.AudioTranscriptionConfig()`, and `SpeechConfig` (`PrebuiltVoiceConfig`).
3. **Audio Container & Sample-Rate Bridging:** Browser `MediaRecorder` outputs `WebM`/`MP4`, while Gemini Live consumes `16 kHz` PCM16 (`audio/pcm;rate=16000`) and emits headerless `24 kHz` PCM16 unplayable by HTML `<audio>`.
   * **Fix:** Added `_decode_browser_audio_to_16k_pcm16()` (via PyAV/`ffmpeg`) for input and `_pcm16_to_wav_bytes()` to wrap `24 kHz` mono PCM16 in a 44-byte WAV container emitted as `assistant_audio` (`audio/wav`).
4. **Suppressing Double Playback:** `useConciergeSocket.ts` plays server WAV via `playServerAudio()` with barge-in/unmount cleanup (`stopAudioPlayback()`) and skips browser `speechSynthesis` whenever `tts_engine === "gemini_live_native"`.
5. **Rule #2 & Rule #4 Enforcement:** If Gemini Live omits ontology tool calls on an allergen/dietary turn, `NativeLivePipeline.process_turn()` runs the deterministic Rule #2 ontology safety net—clearing unverified audio (`audio_bytes=b""`), returning grounded safe copy or host escalation, and always emitting `telemetry` as the final WebSocket frame.

---

## 4. Model, Architecture & Deployment Cheat-Sheet

### Local Ollama SLM Comparison (Apple Silicon M3 Pro)

| Model | Observed Behavior | Failure Modes | Status |
| :--- | :--- | :--- | :--- |
| **`llama3.2:3b`** | Fast, small footprint | Frequent tool omissions, Spanish drift, fabricated phrases, weak multi-constraint tracking | **Legacy fallback** |
| **`qwen2.5:7b`** | Better structured JSON | Sensitive to JSON `null` args and weekday math; occasional edge-turn hallucinations | **Viable with guardrails** |
| **`gemma4`** (`e4b` ~9.5 GB) | Best conversational flow & self-correction (*"kids, not cats"*) | Needs early `load_dotenv()`, `"think": False`, `20s` cold-start timeout, date landmarks, & `extract_single_us_phone()` | **Primary local SLM** |

### Pipeline Architecture Trade-Offs (From `reports/EXECUTIVE_REPORT.md`)

| Pipeline Mode | Projected Cost / 1,000 Calls | Harness / Projected p95 TTFA | Strengths | Trade-Offs |
| :--- | :---: | :---: | :--- | :--- |
| **Track A: Native Audio** (`gemini-4-live`) | `~$42.00` (`$0` free tier) | `22.6 ms` / `~497 ms` | Best voice prosody, lowest conversational latency | Highest production token cost; requires Rule #2 audio gate |
| **Track B: Cascaded Routed** (`Whisper -> Ollama / Flash -> TTS`) | **`~$5.40`** (`87%` below Native) | `99.6 ms` / `~780 ms` | Best unit economics; `100%` routine local offload | More moving parts; requires STT/SLM/TTS guardrails |
| **Track B: Cascaded Unrouted** (100% `gemini-3.8-flash`) | `~$12.80` (`2.4x` Routed) | `37.1 ms` / `~650 ms` | Simpler routing | `2.4x` cost vs. Routed for zero accuracy gain |
| **Live Multi-Agent Swarm** *(Rejected)* | High (multi-hop) | `~2,350 ms` (`+400–800 ms/hop`) | Conceptually modular | Breaks voice latency gates, compounds ASR drift, breaks barge-in |

### Moving Beyond M3 Pro: GCP Production Path
* **App & WebSockets:** Google Cloud Run (session affinity + `min-instances=1` to avoid cold starts).
* **Database:** Migrate SQLite (`mercer_vine.db`) -> Cloud SQL (PostgreSQL) with row-level locks (`SELECT ... FOR UPDATE`) for multi-instance atomic booking safety.
* **Secrets & Telemetry:** GCP Secret Manager (`GEMINI_API_KEY`) + Cloud Logging / BigQuery sinks for Rule #4 JSONL streams.
* **Inference:** Cloud Run CPUs lack M3 GPU memory bandwidth—for cloud Track B, run Whisper/SLM on Cloud Run GPUs (`L4`) or route via Vertex AI / Gemini endpoints.

### Known Technical Debt & Next Hardening Items
* Re-run `--require-live-llm` on the full 50-scenario benchmark after the latest `gemma4`, date-landmark, and callback updates, and tighten `ADV-07` / `BRG-02` prompt edge cases.
* Benchmark local `gemma4` TTFA tail latency (`~4.3–6.9s` on M3 Pro vs. `1,200 ms` target) against quantized variants or GPU inference.
* Benchmark `faster_whisper` `device="mps"` vs. CPU `int8` stability on Apple Silicon (`ctranslate2` currently warns on CPU).
* Migrate SQLite -> PostgreSQL locking before scaling beyond a single backend replica.

---

## 5. Day-1 Reusable Pre-Flight Checklist ("Next Time From Scratch")

- [ ] **Spec & Invariants:** Draft `docs/PRD.md` (with numeric release gates) and `GEMINI.md` constraints before application code.
- [ ] **Deterministic Domain Layer:** Use NetworkX/relational rules (not pure vector RAG) for safety-critical checks & abstention gates; seed `60+` advance days and separate non-safety discovery (`browse_menu`) from medical allergens.
- [ ] **Single Live Orchestrator + Guardrails:** Enforce native tool schemas (`ollama_tool_schemas()`), coerce JSON `null`s (`_safe_int`/`_safe_str`), normalize `12h`/seconds/timezones, run `< 1 ms` post-gen verification (`backend/guardrails.py`), and apply scoped exact-digit guards on phone inputs.
- [ ] **Prompt Grounding:** Pass computed today + `7-day` map + `1 week` / `2 weeks` / `1 month` landmarks, booking horizon end, and bounded `SessionMemory` (`last_confirmation_code`, `last_callback`, `active_allergens`).
- [ ] **SLM & Env Hygiene:** Call `load_dotenv()` *before* importing app modules; read env vars via helper functions; pass `"think": False`, `keep_alive: "10m"`, and `>= 20s` timeouts to Ollama.
- [ ] **STT / TTS / Native Audio Contracts:** Bypass `faster_whisper.audio.decode_audio()` on PyAV 17+; lock STT output scripts to supported languages; format phones `XXX-XXX-XXXX` with spaced speech output; on Gemini Live use `v1beta`, `Modality.AUDIO` + transcriptions, `16 kHz` PCM16 in, WAV-wrapped `24 kHz` out, and suppress browser TTS when native audio arrives.
- [ ] **Modal Flex Scroll Constraints:** Put `min-h-0` on *every* flex ancestor wrapping an `overflow-y-auto` message list so header/mic controls stay pinned.
- [ ] **Dual Eval & Regression Discipline:** Isolate offline `pytest` from `.env` API keys (`monkeypatch`), run `--require-live-llm` early to catch SLM latency/schema defects, and add regression tests in `tests/test_user_regressions.py` for every live bug.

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
*(Open `http://localhost:8000`, open **Glass-Box** on the right, and switch between **Track B · Cascaded Routed** and **Track A · Native Audio**.)*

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
