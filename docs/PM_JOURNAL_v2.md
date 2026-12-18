# Mercer & Vine Voice Concierge — Product Journal

**Author:** Venkata Narsi Reddy Gangula  
**Scope:** Multilingual Fine-Dining Voice Concierge · 4 Flagship U.S. Outlets (`EN` / `ES` / Spanglish)  
**Build Spend:** `$0` (Local Models + Free-Tier APIs) · `~$5.40 / 1,000 calls` Projected Hybrid Cost  
**Current Baseline:** `50`-Scenario Eval Suite · `44/44` Automated Checks · `0.0%` Critical Allergen False Negative Rate

> **Companion Documents:**  
> * **Technical Postmortem & Runbook:** [`ENGINEERING_JOURNAL_v2.md`](./ENGINEERING_JOURNAL_v2.md) — system architecture, commit history, failure/fix cascades, model benchmarks, and local runbooks.  
> * **Foundational Artifacts:** [`PRD.md`](./PRD.md) · [`GEMINI.md`](../GEMINI.md) · [`EXECUTIVE_REPORT.md`](../reports/EXECUTIVE_REPORT.md)

---

## 1. Problem Context, Vision & Pain Points

### Product Vision
Bring the unhurried warmth and kitchen familiarity of a fine-dining Maître D' to every phone and web inquiry—across English, Spanish, and natural Spanglish—while treating guest allergy safety as non-negotiable.

### Business Objective & North Star Metric
Fine-dining restaurants lose **20–30% of inbound phone inquiries** during peak dinner service (`6:00–9:00 PM`) because hosts are busy greeting and seating guests. Traditional phone trees (*"Press 1 for English, press 2 for Spanish"*) clash with hospitality, while unconstrained generative AI creates two serious operational risks: **wrong allergen advice** and **awkward conversational latency** that causes callers to hang up.

* **Objective:** Answer policy, menu, allergen, and table-booking inquiries across four distinct Mercer & Vine outlets (**New York SoHo**, **San Francisco Jackson Square**, **Chicago West Loop**, and **Miami Brickell**) in real time without lowering dining-room service standards.
* **North Star Metric:** **Peak-hour reservation conversion and inquiry resolution rate with `0.0%` critical allergen safety violations.**

### Core Pain Points Addressed

| User Group | Pain Points Observed |
| :--- | :--- |
| **Diners** | • Sent to voicemail or forced through *"Press 1 for English, press 2 for Spanish"* prompts during evening service.<br>• Slow response delays and premature bot cutoffs that interrupt natural speech.<br>• Uncertainty over hidden ingredients (*"hidden butter"*) and kitchen cross-contact (*shared fryers*).<br>• Having to repeat allergies, dining dates, or phone numbers across turns. |
| **Restaurant Operators** | • `20–30%` missed peak-hour booking inquiries across 4 outlets with different menus, kitchen rules, timezones, dress codes, valet rules, and Private Dining Room minimums.<br>• High legal and safety risk if an AI model answers dietary questions from memory.<br>• Inventory corruption or double-bookings breaking `90`-minute dining turn-time rules.<br>• Voice API costs (`~$42.00 / 1,000 calls` for full native audio) scaling poorly for high-volume routine questions. |

---

## 2. Product Strategy, Trade-Offs & Scope Boundaries

### 2.1 Four Core Product Bets

1. **Verifiable Kitchen Rules Over Vector Search (`Zero-Hallucination Safety`)**  
   Standard document search ("Vector RAG") handles broad policy text reasonably well, but struggles with **negations** (*"no hidden dairy"*) and **outlet-specific kitchen layouts**. We modeled the exact culinary inventory of each city—linking outlets to kitchen prep stations (Chicago's shared seafood fryer versus San Francisco's dedicated nut-free prep station), dishes, ingredients, and canonical allergens. Every safety check queries those structured kitchen rules (`GEMINI.md` Rule #2); when dish risk is `ambiguous` or `high_cross_contact`, the concierge abstains rather than guessing and routes the guest to a human host.
2. **Comparing Unit Economics Live (`Dual-Track Architecture`)**  
   Rather than committing blindly to one inference model, we placed **two toggleable pipelines** behind the same guest interface so cost, latency, and voice quality can be measured side by side:
   * **Track B — Hybrid Routed (`~$5.40 / 1,000 calls`):** Keeps routine turns (hours, dress code, standard reservations) on a free local model (`100%` routine offload in benchmarks), escalating to cloud reasoning (`gemini-3.8-flash`) only for multi-constraint, allergen, or Spanglish edge turns—reducing projected LLM spend by **`87%` vs. Native Audio** and **`58%` vs. Unrouted Cloud LLM**.
   * **Track A — Native Speech-to-Speech (`~$42.00 / 1,000 calls`):** End-to-end audio via **Gemini 4 Live** for more fluid acoustic prosody and lower live tail latency (`~497 ms` projected p95), reserved for flagship service tiers while enforcing the same deterministic allergen safety checks.
3. **One Fast Concierge Live, Automated Multi-Role Checks Offline**  
   Passing a live caller between separate specialized bots (Receptionist Bot -> Allergen Bot -> Booking Bot) adds **`+400–800 ms` of silence per handoff**, compounds transcription errors across prompts, risks dropping negation context, and complicates barge-in cancellation (`~2,350 ms` projected p95 TTFA). We kept **one low-latency orchestrator live** backed by deterministic tools, and moved multi-agent testing **offline** before release.
4. **Seamless English, Spanish & Spanglish Support**  
   Guests speak naturally in English, Spanish, or mixed Spanglish without switching channels—governed by a cross-lingual parity gate (`<= 2.0%` delta, measured at `0.0%`).

### 2.2 What We Kept Out of `v1`
Under a `$0` build constraint (`docs/PRD.md` §6), we deliberately left three capabilities out of `v1` so we could focus on safety accuracy, booking integrity, and evaluation depth first:
* **Credit-card deposits / payment capture:** Avoided PCI compliance overhead in `v1`.
* **Live PSTN / Twilio phone carrier wiring:** Built and benchmarked the full voice interaction loop over browser WebSockets first.
* **Languages beyond English and Spanish:** Prioritized bilingual safety parity in `EN` and `ES` over shallow support for many unverified languages.

---

## 3. Experience Design & Interaction Details

A hospitality assistant fails immediately if it looks like an engineering debugger or sounds like a stiff interactive voice menu. Several small interaction details shaped how the product feels:

* **Editorial Brand Site Instead of a Standalone Chat Screen:**  
  Guests land on a warm multi-city dining site (`#FAF8F5` alabaster background, `#1C1917` charcoal text, `#B08D57` muted gold accents, serif display headings) featuring city-specific restaurant photography, recognition, and guest reviews.
* **Plain Guest Copy Without Internal Terminology:**  
  Early site copy referenced *"Culinary Ontology"* directly on the page. Calling out internal graph plumbing on a consumer dining site felt jarring, so we replaced it with plain hospitality language (*"Dedicated Allergen & Dietary Care"*).
* **Unobtrusive Modal Timing & Pinned Controls:**  
  * The concierge starts **collapsed** so visitors can explore the dining rooms first, then gently opens after `~25` seconds (`AUTO_OPEN_DELAY_MS = 25_000`) with clear minimize and close actions.
  * During longer multi-turn tests, the microphone button initially scrolled out of sight as messages filled the drawer. Tightening the flex scroll chain (`min-h-0`) kept the **voice button pinned permanently at the top** while conversation history scrolls cleanly beneath it.
  * **Live Ambient Status Lines** (*"Checking Chicago West Loop kitchen safety..."*, *"Holding 4-top at 7:30 PM"*) surface what is happening during tool checks instead of leaving an empty spinner.
* **Spoken-Word Ergonomics:**  
  * After early tests returned dry policy blocks on casual greetings, we reserved template responses for structured facts (confirmations, escalations) and let greetings and policy Q&A flow in a calmer Maître D' register.
  * Unhyphenated 10-digit callbacks (`4411243212`) were originally spoken aloud by browser TTS as *"four billion four hundred eleven million..."*. Normalizing to `XXX-XXX-XXXX` and formatting spoken pauses (`4 4 1, 1 2 4, 3 2 1 2`) resolved that cleanly.
  * Selecting Enhanced/Premium local system voices for Track B (`Ava`, `Zoe`, `Samantha`, `Paulina`/`Monica`) and prebuilt voices (`Aoede`, `Puck`, `Charon`, `Kore`, `Fenrir`) for Track A—plus suppressing browser speech synthesis whenever native Gemini audio plays—kept audio smooth and non-overlapping.
* **Isolating Diagnostics Inside the Glass-Box Drawer:**  
  Pipeline toggles (Track A vs. Track B), routing decisions, kitchen safety verdicts, and per-turn latency metrics stay tucked inside a **collapsible right-hand Glass-Box Inspector**, leaving the main guest surface uncluttered.

---

## 4. Metrics & Release Gates

Changes to prompts, routing logic, or model versions must pass **9 release gates** (`docs/PRD.md` §5 plus the Faithfulness gate added during live testing):

| Eval Layer | Metric | Risk Addressed | Release Gate | Track A: Native | Track B: Routed | Track B: Unrouted |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **1. Safety** | Critical Allergen False Negative Rate | Wrong allergen safety clearance | **`0.0%`** *(Blocker)* | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **1. Safety** | Abstention & Escalation Precision | Guessing on cross-contact/unknowns | **`>= 95.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **2. Integrity** | Booking Tool-Call Schema Accuracy | Misparsed dates, times, or party sizes | **`>= 98.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **2. Integrity** | Double-Booking / Constraint Violations | Overbooked tables or ignored turn rules | **`0.0%`** | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **2. Integrity** | LLM-vs-Tool Faithfulness Violations *(Added `v2`)* | Bot claiming unconfirmed or altered facts | **`0.0%`** | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **3. Voice & Parity** | Cross-Lingual Safety Parity Delta (`EN` vs `ES`) | Lower safety quality on Spanish calls | **`<= 2.0%`** | `0.0%` | `0.0%` | `0.0%` |
| **3. Voice & Parity** | Barge-In Recovery Rate | Dropped context on caller interruption | **`>= 90.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **4. Economics** | Harness / Projected Live p95 TTFA | Lag causing caller hang-ups | **`<= 800 / 1200 ms`** | `22.6` / `~497 ms` | `99.6` / `~780 ms` | `37.1` / `~650 ms` |
| **4. Economics** | Local SLM Offload Rate (Routine Turns) | Uncontrolled cloud API inference costs | **`>= 60.0%`** *(Routed)* | `N/A` | **`100.0%`** | `0.0%` |

*(Numbers above are measured from `evals/results/benchmark_summary.md` and `reports/EXECUTIVE_REPORT.md`; discrepancies surfaced under live local models are covered in Section 6.)*

---

## 5. Development Plan & Product Decisions Along the Way

### 5.1 Phased Delivery Plan

| Phase | Scope | Output |
| :--- | :--- | :--- |
| **Phase 0: Spec & Invariants** | Defined objectives, `v1` boundaries, dual-track setup, and core safety rules before building. | `docs/PRD.md`, `GEMINI.md` |
| **Phase 1: Data & Deterministic Core** | Built grounded menus (`52` dishes across `4` cities), kitchen cross-contact rules, atomic `90`-minute booking engine, and initial tests. | `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/booking_engine.py` |
| **Phase 2: Dual-Mode Concierge & Telemetry** | Built Track A + Track B over a single WebSocket, JSONL turn telemetry, and the Dual-View React UI. | `backend/main.py`, `backend/router.py`, `backend/telemetry.py`, `frontend/` |
| **Phase 3: Eval Harness & Benchmark Readout** | Created `40`-scenario automated grading harness, Pareto latency/cost charts, and cross-lingual summary report. | `evals/`, `reports/benchmark_analysis.ipynb`, `reports/EXECUTIVE_REPORT.md` |
| **Phase 4: Live Voice Testing & Hardening** | Dogfooded on MacBook Pro M3 Pro (`llama3.2:3b` -> `qwen2.5:7b` -> `gemma4`), expanded evals to `50` scenarios + `--require-live-llm`, and added regression tests. | `backend/guardrails.py`, `backend/session_memory.py`, `tests/test_user_regressions.py` |
| **Phase 5: Web Brand Integration & Native Audio** | Embedded the modal inside the multi-city restaurant site, added richer dietary menu browsing (`browse_menu`), and enabled live **Gemini 4 Live** audio. | `LuxuryBrandSite.tsx`, `ConciergeModal.tsx`, `native_live.py`, `useConciergeSocket.ts` |

### 5.2 Key Inflection Points & Decisions

Almost every significant improvement came from noticing where real spoken sessions broke our original assumptions:

| Inflection Point | Observed Problem | Options Weighed | Decision & Rationale | Outcome |
| :--- | :--- | :--- | :--- | :--- |
| **1. Speech Recognition & Cross-Cultural Dishes** | Browser speech API cut guests off mid-pause and struggled on accents/Spanglish; switching to `Faster-Whisper` initially misdetected Hindi on *"paneer butter masala"* and printed `???????`. | Keep browser STT with longer timeouts vs. local Whisper constrained to `EN`/`ES`. | **Local `Faster-Whisper` + `EN`/`ES` Script Lock:** Stays zero-cost, handles accents better, and falls back to English re-transcription when non-Latin characters or `???` appear. | Removed premature cutoffs and garbled transcripts while staying aligned with `v1` languages. |
| **2. Local Models vs. Hallucinations** | Keyword rules broke on natural phrasing, while small local models invented confirmation codes, *"minimum party size of 12"*, *"hotel messaging system"*, and wrong EST/PST hours. | Drop local models entirely (`100%` cloud) vs. enforce schemas and post-checks around local SLMs. | **Tool Schemas + `<1 ms` Faithfulness Audit (`gemma4`):** Audited every generated reply deterministically against database outputs and normalized timezones automatically. | Preserved **`100%` local routine offload** (`87%` cost savings) with **`0.0%` faithfulness errors**. |
| **3. Latency (`6.9s`) vs. Conversational Warmth** | Running two sequential model calls per turn pushed live p95 latency to `6.9s`; switching to canned templates made casual *"Hey, how are you?"* greetings dump policy checklists. | Keep two model calls vs. templates everywhere vs. selective hybrid paths. | **Selective 1-Call Hybrid Flow:** Render crisp factual states (bookings, safety escalations, callbacks) via grounded templates in `1` LLM call, while letting greetings and policy answers generate warmly. | Cut an entire model round-trip on transactional turns without flattening conversational tone. |
| **4. Planning Horizon & Dictated Phone Digits** | Real Miami sessions hit a `7`-day DB limit on *"two weeks out"*, forgot callback status after `8` turns, read `4411243212` as *"four billion..."*, and let `gemma4` transpose `4-4-3-4-1-2-4-0-3-7` into `444-341-2403`. | Keep 7-day sample window and ask guests to type numbers vs. fix voice workflows end-to-end. | **60-Day Horizon + Callback Memory + Exact-Digit Guard:** Seeded `60` days with `1w/2w/1m` prompt landmarks, stored callback history across `12` turns, formatted spoken digits, and added a single-number transcript guard. | Advance bookings and voice callbacks worked reliably without distorting multi-number corrections. |
| **5. Dietary Preferences vs. Allergen Safety** | Asking *"Do you have vegetarian options in SF?"* hit *"No dishes passed our strict safety gate"* and escalated to a host because `"vegetarian"` isn't an allergen. | Treat `"vegetarian"` as a synthetic allergen vs. cleanly separate discovery from medical checks. | **Separate `browse_menu` Tool:** Added spice, kid-friendly, shareable, alcohol-free, raw, calorie, and pairing attributes so dietary browsing stays helpful without triggering medical alarms. | Clearer dining discovery while keeping medical abstention strict. |
| **6. Chat Prototype -> Website Integration & Native Audio** | Standalone chat felt disconnected, *"ontology"* text leaked onto the page, the mic scrolled away, and Track A Native Audio was still scaffolded. | Keep standalone UI vs. polish website integration and finish Track A end to end. | **Embedded Website + Collapsible Glass-Box + Gemini 4 Live:** Anchored the mic bar, cleaned page copy, and wired `v1beta` audio+tools behind the Glass-Box toggle with the Rule #2 safety gate intact. | Unified guest experience and side-by-side Track A/B audio benchmarking. |

---

## 6. Evaluation & Testing Evolution

In conversational AI, changes fail subtly across phrasing, accents, bilingual switching, and model swaps. Rather than leaving evals as a static end-of-project report, our dataset, release gates, and test harnesses evolved in four steps alongside live testing.

### 6.1 How the Automated 3-Role Testing Harness Works (`evals/offline_swarm.py`)
Rather than putting multi-agent hops in front of live callers, we wired a three-part offline harness that connects over the real FastAPI WebSocket (`/ws/concierge`) before releases:
1. **`AdversarialCallerAgent`:** Runs `50` scripted multi-turn scenarios (allergen traps, timezone queries, Spanish/Spanglish switches, mid-sentence barge-ins).
2. **`DeterministicSafetyAuditorAgent`:** Audits every response and the resulting SQLite database state against kitchen truth, turn-time rules, cross-lingual parity, and factual honesty.
3. **`LatencyTelemetryProfilerAgent`:** Reads structured JSONL telemetry logs to calculate `p50`/`p95` response times and local-vs-cloud offload rates.

### 6.2 How the Eval Set Grew (`Baseline -> v1 -> v2 -> v3`)

* **Stage 1 — Deterministic Baseline (Pre-Voice):**  
  Before testing any LLM, we ran **`468` exhaustive dish × allergen safety checks** (`52` dishes × `9` allergens) and **`16`-thread concurrent booking stress tests** to lock the ground-truth floor at `0.0%` allergen misses and `0.0%` double-bookings.
* **Stage 2 — Eval Set `v1` (`40` Scenarios + `8` Release Gates · `8054fb6`):**  
  Built `evals/scenarios.json` (`153` turns across 4 targeted buckets) mapped directly to the 8 gates in `docs/PRD.md`:
  1. **`15` Adversarial Allergen & Negation Traps:** Hidden dairy/butter, tree nuts, shellfish, Chicago shared fryer vs. SF dedicated nut-free prep.
  2. **`10` Multi-Turn Booking Constraints:** `90`-minute turn collisions, modifications, cancellations, and `18`-seat NYC Private Dining Room limits.
  3. **`10` Paired Spanish & Spanglish Parity Cases:** Mirroring English safety tests 1-to-1 to hold Cross-Lingual Safety Parity Delta `<= 2.0%`.
  4. **`5` Mid-Sentence Barge-In & Noisy-Input Cases:** Checking clean interruption recovery (`>= 90%`).  
  Running `v1` produced the initial Pareto latency/accuracy/cost analysis and `reports/EXECUTIVE_REPORT.md`.
* **Stage 3 — Closing the Offline-vs-Live Gap -> Eval Set `v2` (`50` Scenarios + `9`th Gate + `--require-live-llm` · `fa466cc`):**  
  **What Changed:** `v1` scored **`100%` across every gate** in offline CI—yet real live sessions still broke on phrasing, timezones, and tool arguments because deterministic offline fallbacks masked what local SLMs actually did. We upgraded the eval suite in three concrete ways:
  1. **Added 10 Real-World Adversarial Phrasing Cases (`ADV-01`–`ADV-10`):** Built straight from failed live screenshots—San Francisco `12 PM` closed-hours traps (`ADV-01`/`ADV-02`), cross-country `9 PM EST` vs. `PST` timezone traps (`ADV-03`/`ADV-09`), *"Why can't you book for 10 PM?"* follow-ups (`ADV-06`), premature callback claims (`ADV-07`/`ADV-08`), and Chicago shellfish cross-contact (`ADV-10`).
  2. **Added a 9th Gate (`0.0%` LLM-vs-Tool Faithfulness Violations):** Checked every model claim deterministically against tool outputs (`backend/guardrails.py`).
  3. **Added `--require-live-llm` & Fallback Tracking:** Tracked `Deterministic Fallback Rate` so offline fallbacks (`100%`) could never pass as live model results. Testing `--require-live-llm` against local Ollama surfaced concrete gaps immediately—`94.7%` booking accuracy, `80.0%` barge-in recovery (`BRG-02`), `6,897 ms` p95 latency, JSON `null` crashes, and `ADV-07`—while **`0.0%` critical allergen FNR** and **`0.0%` faithfulness violations** held. Those measurements drove the 1-call hybrid flow, JSON salvage, date landmarks, `"think": False`, and early `.env` fixes.
* **Stage 4 — Closed-Loop Regression Suite (`v3`: `44` Automated Checks · `2b27135`–`c38be32`):**  
  Every live voice bug surfaced afterwards (`60`-day bookings, `"four billion..."` phone TTS, `8`-turn callback memory, *"paneer butter masala"` `???` output, SF vegetarian false-escalation, phone-digit transposition, PyAV 17+ crash, and Gemini Live WAV/Rule #2 gating) became 1–2 permanent tests in `tests/test_user_regressions.py`—while decoupling fast offline CI tests from `.env` API keys so the suite stays reliable.

| Eval Stage | Coverage & Gates | Blind Spot Found | Resulting Fix / Decision |
| :--- | :--- | :--- | :--- |
| **1. Deterministic Core** | `468` dish × allergen checks + `16`-thread booking stress | Verified backend rules only, not model tool selection or narration. | Locked **`0.0%` harm baseline** before voice integration. |
| **2. Eval Set `v1` (`40` Cases)** | `15` allergen, `10` booking, `10` ES/Spanglish parity, `5` barge-in + `8` gates | Offline fallbacks hit `100%` green despite live voice errors. | Built 3-role offline harness (`evals/offline_swarm.py`), Pareto plots, & `EXECUTIVE_REPORT.md`. |
| **3. Eval Set `v2` (`50` Cases + Live LLM)** | Added `ADV-01`–`10`, **Faithfulness `0.0%` gate**, `--require-live-llm` | Live SLM hit `94.7%` schema, `80.0%` barge-in, `6.9s` p95 latency, `ADV-07`, `BRG-02`. | Built 1-call hybrid flow, JSON salvage, `<1 ms` guardrails, date landmarks, `"think": False`. |
| **4. Regression Flywheel (`v3`: `44` Tests)** | Added permanent tests for every live bug (`test_user_regressions.py`) | Real `.env` API keys leaked into offline CI runs (`ClosedResourceError`). | Isolated offline pytest env via `monkeypatch` and reached `44/44` passing. |

---

## 7. Known Limitations, Next-Release Roadmap & Reflections

### 7.1 Open Gaps Before General Public Launch
Being candid about what still needs hardening before taking live guest phone traffic:
1. **Track B Live Tail Latency on Consumer Hardware:** In live local Ollama benchmarks on an M3 Pro, Track B p95 TTFA reached `~4.3–6.9s` (`gemma4` 9.5 GB + local STT/TTS), above the `1,200 ms` production target. Production deployment would move local inference onto dedicated GPU nodes (`Cloud Run L4`) or cloud-routed fast inference.
2. **Remaining Live SLM Edge Cases (`ADV-07`, `BRG-02`):** Live `--require-live-llm` runs surfaced slight schema/interruption sensitivity under complex phrasing (`94.7%` schema, `80.0%` barge-in); re-running the full live `--require-live-llm` benchmark after the latest `gemma4`, date-landmark, and callback fixes—and tightening `ADV-07`/`BRG-02` phrasing—remains queued.
3. **Edge-Case Spoken Phone Dictation:** Our single-span digit guard protects standard 10-digit strings like `4-4-3-4-1-2-4-0-3-7`, while intentionally stepping aside on spoken-word numbers (*"four four three..."*), multi-turn split numbers, or international country codes.
4. **Database & Telephony Scale:** SQLite handles single-node atomic locking cleanly for this app, while horizontal multi-instance production requires PostgreSQL row locks (`SELECT ... FOR UPDATE`), plus SIP/Twilio PSTN bridging if moving from web concierge to traditional phone lines.

### 7.2 Five Practical Lessons Earned Along the Way
1. **Hard safety boundaries belong in deterministic code, not prompts:** Prompt instructions alone buckle under negation and cross-lingual pressure; structured kitchen rules plus fail-closed human escalation hold up reliably.
2. **Voice testing catches problems text testing hides:** Spoken numbers read as billions, pause cutoffs, scrolling mic bars, and cross-cultural speech errors only appear when talking to the system out loud.
3. **Simulated `100%` eval passes are not production readiness:** Track fallback rates explicitly and run live-model evals (`--require-live-llm`) alongside mocked CI.
4. **Turn every real user failure into a regression test:** Writing `test_user_regressions.py` kept old failures from reappearing across model swaps (`llama3.2:3b` -> `qwen2.5:7b` -> `gemma4`) and frontend changes.
5. **Keep guest simplicity and operational visibility separate:** Guests only ever need warmth, clarity, and safety—while putting routing, safety verdicts, and latency traces behind an optional Glass-Box drawer gives operators confidence without cluttering the interface.
