# Mercer & Vine Voice Concierge — AI Product Management Journal

**Author:** Venkata Narsi Reddy Gangula  
**Role Lens:** Staff / Senior Staff AI Product Manager Portfolio Case Study  
**Product:** Multilingual Fine-Dining Voice Concierge across 4 Flagship U.S. Outlets  
**Unit Economics:** `$0` Build & Cloud Evaluation Spend · `~$5.40 / 1,000 calls` Projected Production Optimum (`87%` Cheaper vs. Native Audio)  
**Verified Quality Baseline:** `0.0%` Critical Allergen False Negative Rate · `0.0%` Double-Bookings · `0.0%` LLM-vs-Tool Faithfulness Violations · `50`-Scenario Eval Suite · `44/44` Automated Regression Checks

> **Document Companion Map:**  
> * **This Document ([`PM_JOURNAL.md`](./PM_JOURNAL.md)):** Product vision, customer pain points, strategy & scope cuts, UX & hospitality taste choices, quality gates, the decision log at key inflection points, and our **Eval-Driven Product Development (`EDPD`)** system.  
> * **Technical Postmortem & Runbook ([`ENGINEERING_JOURNAL.md`](./ENGINEERING_JOURNAL.md)):** Deep-dive engineering failure cascades, second-order bugs after fixes, local SLM tuning, Track A/B audio contracts, pre-flight checklists, and M3 Pro commands.  
> * **Foundational Artifacts:** [`PRD.md`](./PRD.md) · [`GEMINI.md`](../GEMINI.md) · [`EXECUTIVE_REPORT.md`](../reports/EXECUTIVE_REPORT.md)

---

## 1. Product Vision, Objective & Customer Pain Points

### Product Vision
Deliver the **warmth, unhurried poise, and kitchen mastery of a Michelin-starred Maître D'** across every inbound voice inquiry—in English, Spanish, or natural Spanglish—without ever gambling on guest safety or sacrificing luxury hospitality taste.

### Business Objective & North Star Metric
Fine-dining hospitality groups lose **20–30% of inbound phone inquiries** during peak dinner service (`6:00–9:00 PM`) while hosts are actively greeting and seating guests. Legacy phone trees (*"Press 1 for English, press 2 for Spanish"*) alienate luxury diners, whereas unconstrained generative AI bots expose restaurants to catastrophic **allergen liability** and **latency-induced hang-ups**.

* **Primary Objective:** Capture lost peak-hour demand across four distinct Mercer & Vine flagship destinations (**New York SoHo**, **San Francisco Jackson Square**, **Chicago West Loop**, and **Miami Brickell**) through instant culinary guidance, policy assistance, and transactional table booking.
* **North Star Metric:** **Peak-hour reservation conversion and inquiry resolution rate with `0.0%` critical allergen safety violations.**

### Core Pain Points Solved

| Persona | Pain Points Solved |
| :--- | :--- |
| **Luxury Diners** | • Forced through rigid *"Press 1 for English, press 2 for Spanish"* phone trees or sent to voicemail during `6:00–9:00 PM` dinner rush.<br>• Awkward bot response delays and mid-sentence cutoffs that break conversational rhythm.<br>• Anxiety over **hidden ingredients** (*"hidden butter"*), cross-contact risks (*shared fryers*), and misheard dietary preferences (*vegetarian vs. nut allergy*).<br>• Having to repeat dining constraints, booking details, or callback phone numbers across multiple turns. |
| **Hospitality Operators** | • `20–30%` missed peak-hour reservation covers across 4 outlets with distinct menus, kitchen stations, timezones, and house policies (dress codes, valet, corkage, Private Dining Room minimums).<br>• Unacceptable legal and reputational risk if an AI improvises allergen advice from memory.<br>• Double-bookings or missed `90`-minute dining turn-time rules.<br>• Unbounded cloud LLM voice API bills (`~$42.00 / 1,000 calls`) that erode hospitality margins. |

---

## 2. Product Strategy, Architectural Trade-Offs & Scope Discipline

### 2.1 Four Strategic Pillars

1. **Verifiable Kitchen Rulebook Over "AI Guessing" (`Zero-Hallucination Safety`)**  
   Standard document search ("Vector RAG") reliably fails on **culinary negations** (*"which dishes have NO hidden dairy?"*) and **outlet-specific kitchen realities**. We modeled the exact culinary ground truth of every outlet—connecting outlets to physical kitchen stations (for example, Chicago's shared seafood fryer versus San Francisco's dedicated nut-free prep station), dishes, ingredients, and canonical allergens. Every dietary safety check **must** execute the deterministic rulebook (`GEMINI.md` Rule #2), and any `ambiguous` or `high_cross_contact` result triggers an automatic **Abstention Gate** and polite human-host escalation.
2. **Unit Economics as a First-Class Product Lever (`Dual-Track Architecture`)**  
   Rather than guessing between cost and voice naturalness upfront, we built **two toggleable voice pipelines behind a single interface**:
   * **Track B — Cost-Optimized Hybrid Routing (`~$5.40 / 1,000 calls`):** Offloads routine hospitality turns (hours, policies, standard reservations) to a free local model (`100%` routine offload in benchmarks), reserving cloud reasoning (`gemini-3.8-flash`) strictly for complex multi-constraint, allergen, or Spanglish queries—cutting projected cloud LLM cost by **`87%` vs. Native Audio** and **`58%` vs. Unrouted Cloud LLM**.
   * **Track A — Flagship Native Speech-to-Speech (`~$42.00 / 1,000 calls`):** Bidirectional native voice via **Gemini 4 Live** for highest-fluidity acoustic prosody and lowest conversational latency (`~497 ms` projected live p95), reserved for VIP concierge tiers or flagship evenings—while still enforcing the identical deterministic allergen safety net.
3. **Architectural Restraint: Rejecting a Live Multi-Agent Swarm**  
   While "multi-agent swarms" are fashionable, routing live callers sequentially between a Receptionist Bot, Allergen Bot, and Booking Bot introduces **`+400–800 ms` of dead air per hop**, compounds speech-recognition errors across handoffs, risks dropping critical allergen negations (*"no butter"*), and fractures mid-sentence interruption recovery (`~2,350 ms` projected live p95 TTFA).  
   * **Our Strategic Decision:** Keep **one fast low-latency orchestrator live** backed by deterministic tools, and move multi-role agent automation **offline** into our automated evaluation harness before every release.
4. **Multilingual Equity Without Friction**  
   English, Spanish, and mid-sentence **Spanglish code-switching** (*"Mesa para cuatro, pero my wife has a severe tree-nut allergy"*) work seamlessly in one unified call flow—measured against an explicit **`<= 2.0%` Cross-Lingual Safety Parity Delta** gate (`0.0%` achieved).

### 2.2 Disciplined `v1` Scope Cutting (Explicit Non-Goals)
A defining Staff PM habit is knowing what **not** to build in `v1`. Under a strict **`$0` cloud spend constraint** (`docs/PRD.md` §6), we intentionally deferred:
* **Live credit-card / deposit collection:** Kept out of `v1` to avoid premature PCI compliance scope before proving safety and conversion fundamentals.
* **PSTN / Twilio telephone carrier integration:** Validated the live conversational engine and audio streaming latency first via a browser WebSocket experience.
* **Languages beyond English and Spanish in `v1`:** Focused engineering & eval rigor on deep EN/ES/Spanglish parity rather than spreading thin across dozens of unverified languages.

---

## 3. Product Taste, Design Philosophy & UX Craft

Fine-dining hospitality AI **cannot look or feel like a generic developer chatbot**. Every visual, conversational, and acoustic choice was designed to protect brand trust:

* **Editorial Luxury Aesthetic Over Chatbot Chrome (`GEMINI.md` Rule #5):**  
  Built a warm editorial palette (**alabaster `#FAF8F5` canvas**, **deep charcoal `#1C1917` ink**, **muted champagne-gold `#B08D57` accents**, and refined serif display typography) embedded inside a multi-city luxury restaurant website complete with bespoke dining photography, culinary awards, and guest reviews.
* **Zero Developer Jargon on the Guest Surface:**  
  During iteration, we noticed internal terminology (*"Culinary Ontology"*) leaking into the consumer-facing brand website. We stripped all technical terminology from the guest experience, reframing it in natural hospitality language (*"Dedicated Allergen & Dietary Care"*).
* **Thoughtful Modal Choreography & Pinned Voice Controls:**  
  * The concierge launches **collapsed** so first-time visitors explore the flagship dining experience uninterrupted, then **gently auto-opens after `~25` seconds** (`AUTO_OPEN_DELAY_MS = 25_000`) with effortless minimize/close controls.
  * When we noticed the microphone button scrolling out of reach during longer conversations, we enforced structural Flexbox layout pins (`min-h-0`) so the **voice control bar stays permanently anchored at the top** of the modal while transcripts scroll cleanly below.
  * **Live Ambient Status Cards** (*"Checking Chicago West Loop kitchen safety..."*, *"Reviewing San Francisco seasonal menu..."*, *"Holding 4-top at 7:30 PM"*) transform backend processing delays into calming, transparent hospitality cues.
* **Conversational Warmth & Spoken-Word Ergonomics:**  
  * Replaced robotic boilerplate and overly assertive refusals with an unhurried, gracious **Maître D'** persona—explicitly preventing casual greetings (*"Hey, what's up?"*) from dumping policy walls.
  * Eliminated jarring TTS behavior where unformatted phone digits (`4411243212`) were read aloud as *"four billion..."* by enforcing `XXX-XXX-XXXX` formatting and spoken pause grouping (`4 4 1, 1 2 4, 3 2 1 2`).
  * Curated natural Enhanced/Premium voices in Track B (`Ava`, `Zoe`, `Samantha`, `Paulina`/`Monica`) and studio prebuilt voices (`Aoede`, `Puck`, `Charon`, `Kore`, `Fenrir`) in Track A, while suppressing duplicate browser speech when native Gemini Live audio plays.
* **Dual-View "Glass-Box" Transparency:**  
  All developer & executive telemetry (live Track A vs. Track B switcher, local-vs-cloud routing target, safety verdict, stage latencies, and audit trail) lives strictly inside a **collapsible right-hand Glass-Box Inspector**—zero clutter for diners, full transparency for stakeholders and interviewers.

---

## 4. Metrics & Probabilistic Quality Gates

Because generative AI behaves probabilistically, Mercer & Vine refuses to ship prompt, model, or UI changes unless all **9 probabilistic release gates** pass (`docs/PRD.md` §5 + Faithfulness gate added during live hardening):

| Eval Layer | Metric | Business Risk Mitigated | Release Gate | Track A: Native | Track B: Cascaded Routed | Track B: Unrouted (Ablation) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **1. Safety** | Critical Allergen False Negative Rate | Potentially fatal allergic reaction | **`0.0%`** *(Blocker)* | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **1. Safety** | Abstention & Escalation Precision | Unsafe guessing on cross-contact/unknowns | **`>= 95.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **2. Integrity** | Booking Tool-Call Schema Accuracy | Failed or misparsed table reservations | **`>= 98.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **2. Integrity** | Double-Booking / Constraint Violations | Corrupted floor inventory / broken turns | **`0.0%`** | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **2. Integrity** | LLM-vs-Tool Faithfulness Violations *(Added `v2`)* | Bot claiming fake bookings or invented policies | **`0.0%`** | **`0.0%`** | **`0.0%`** | **`0.0%`** |
| **3. Voice & Parity** | Cross-Lingual Safety Parity Delta (`EN` vs `ES`) | Lower safety standard for Spanish callers | **`<= 2.0%`** | `0.0%` | `0.0%` | `0.0%` |
| **3. Voice & Parity** | Barge-In Recovery Rate | Broken pacing when guests interrupt | **`>= 90.0%`** | `100.0%` | `100.0%` | `100.0%` |
| **4. Economics** | Harness / Projected Live p95 TTFA | Silence-induced caller hang-ups | **`<= 800 / 1200 ms`** | `22.6` / `~497 ms` | `99.6` / `~780 ms` | `37.1` / `~650 ms` |
| **4. Economics** | Local SLM Offload Rate (Routine Turns) | Runaway cloud inference spend | **`>= 60.0%`** *(Routed)* | `N/A` | **`100.0%`** | `0.0%` |

*(Figures above reflect verified `50`-scenario benchmark runs in `evals/results/benchmark_summary.md` and `reports/EXECUTIVE_REPORT.md`; live-model findings that shaped our hardening are detailed in Section 6.)*

---

## 5. Development Plan, Project Evolution & PM Decisions at Key Junctures

### 5.1 Phased Development Plan

| Phase | Scope & Focus | Key Deliverable & Proof |
| :--- | :--- | :--- |
| **Phase 0: Product Spec & Guardrails** | Defined business KPIs, explicit `v1` non-goals, dual-mode architecture, and 5 non-negotiable workspace invariants before writing code. | `docs/PRD.md`, `GEMINI.md` |
| **Phase 1: Deterministic Data & Safety Core** | Seeded 4 flagship outlets, `52` grounded dishes, hidden ingredients, kitchen station cross-contact rules, atomic booking engine (`90`-min turn times), and exhaustive unit tests. | `data/seed_restaurants.py`, `backend/ontology_engine.py`, `backend/booking_engine.py` |
| **Phase 2: Dual-Mode Concierge & Telemetry** | Built Track A + Track B voice pipelines over a unified WebSocket, structured JSONL telemetry, and initial Dual-View UI (`GuestConcierge` + `GlassBoxDrawer`). | `backend/main.py`, `backend/router.py`, `backend/telemetry.py`, `frontend/` |
| **Phase 3: Automated Eval Harness & Executive Readout** | Built `40`-scenario 3-role offline eval suite, Pareto latency/accuracy/cost curves, cross-lingual parity charts, and VP/CDS Executive Report. | `evals/`, `reports/benchmark_analysis.ipynb`, `reports/EXECUTIVE_REPORT.md` |
| **Phase 4: Real-Voice Dogfooding & Hardening** | Tested live on MacBook Pro M3 Pro with real voice/SLMs (`llama3.2:3b` -> `qwen2.5:7b` -> `gemma4`), uncovered real-world cracks, upgraded evals to `50` scenarios + `--require-live-llm`, and built regression tests. | `backend/guardrails.py`, `backend/session_memory.py`, `tests/test_user_regressions.py` |
| **Phase 5: Luxury Flagship Experience & Native Live Audio** | Launched multi-city luxury website (`25s` auto-open concierge, pinned mic, reviews/awards, zero jargon), separated dietary browsing (`browse_menu`), and enabled live **Track A Gemini 4 Live** voice + WAV playback. | `LuxuryBrandSite.tsx`, `ConciergeModal.tsx`, `native_live.py`, `useConciergeSocket.ts` |

### 5.2 PM Decisions at 6 Critical Inflection Points

Real product judgment shows up not on day zero, but when **live user testing challenges initial assumptions**:

| Inflection Point | Real-World Signal (What Broke) | Options Considered | PM Decision & Rationale | Impact on Product |
| :--- | :--- | :--- | :--- | :--- |
| **1. Speech Capture & Cross-Cultural Dialects** | Browser speech API cut off callers mid-pause and struggled on accents/Spanglish; moving to Faster-Whisper later turned *"paneer butter masala"* into Hindi/garbled `???????`. | Keep browser STT with longer timers vs. run local Faster-Whisper locked strictly to EN/ES. | **Local `Faster-Whisper` + EN/ES script lock:** Keeps `$0` spend, handles accents & Spanglish naturally, and automatically re-transcribes non-Latin/`???` slips as English (aligned with `v1` scope). | Eliminated premature cutoffs and garbled chat transcripts in voice calls. |
| **2. Local SLMs vs. Hallucinations & Truthfulness** | Regex routing was brittle on natural phrasing, yet local 3B/7B models fabricated confirmation codes, invented *"minimum party size of 12"* / *"hotel messaging system"*, and confused EST vs. PST. | Abandon local SLMs (go `100%` cloud LLM) vs. keep local SLMs paired with structured tool schemas & deterministic post-checks. | **Hybrid Tool-Calling + `<1 ms` Faithfulness Audit (`gemma4`):** Never trust an SLM unchecked. Enforce native JSON tool schemas, timezone normalization, and automated truth verification against DB results before replying. | Retained **`100%` routine local offload** (`87%` cost savings) with **`0.0%` faithfulness violations**. |
| **3. Response Latency (`6.9s`) vs. Conversational Warmth** | Two sequential model calls pushed live p95 latency to `6.9s`; fixing it via blanket templates made casual greetings (*"Hey, how are you?"*) dump robotic policy checklists. | Keep 2 LLM calls (slow) vs. rigid templates everywhere (soulless) vs. selective 1-call hybrid flow. | **Selective 1-Call Hybrid Flow:** Grounded templates render crisp factual outcomes (bookings, safety escalations, callbacks) in `1` LLM call, while open greetings & policy questions bypass rigid templates for warm Maître D' phrasing. | Preserved natural hospitality warmth while cutting an entire model round-trip on transactional turns. |
| **4. Fine-Dining Planning Horizon & Dictated Phone Fidelity** | Live Miami calls revealed a `7`-day DB rejected *"two weeks out"*; `8`-turn clarifications caused callback amnesia; TTS read `4411243212` as *"four billion..."*; and `gemma4` transposed dictated digits (`4-4-3-4-1-2-4-0-3-7` -> `444-341-2403`). | Leave `7`-day demo limit & ask users to type numbers vs. engineer full real-world hospitality ergonomics. | **60-Day Horizon + Exact-Digit Guard + Spoken Formatting:** Seeded `60` days with `1w/2w/1m` prompt landmarks, stored callback history across `12` turns, formatted `XXX-XXX-XXXX` speech pauses, and guarded single-number phone transcripts without breaking multi-number edits. | End-to-end voice callback and advance fine-dining workflows succeeded seamlessly. |
| **5. Dietary Lifestyle vs. Medical Allergen Safety** | Asking *"Do you have vegetarian options in SF?"* triggered *"No dishes passed our strict safety gate"* and escalated unnecessarily to a host. | Add `"vegetarian"` as a mock allergen vs. cleanly separate menu discovery from medical allergen checks. | **Separate `browse_menu` from `find_safe_dishes`:** Added full culinary attributes (`dietary_tags`, spice level, kid-friendly, shareable, alcohol-free, raw, calories, wine/drink pairings) and routed preference browsing cleanly without false medical alarms. | Elevated guest discovery experience while keeping the medical abstention gate zero-compromise. |
| **6. Prototype Chatbot vs. Luxury Flagship + Native Audio Dial** | A standalone developer chat panel felt synthetic, internal *"ontology"* copy leaked brand taste, the modal mic scrolled away, and Track A Native Audio needed end-to-end enablement. | Leave as a technical demo page vs. invest in hospitality UX craft & live Track A/B toggle. | **Luxury Flagship Site + Collapsible Glass-Box + Track A Live:** Built editorial brand website (`~25s` auto-open modal, awards, reviews, zero jargon, pinned `min-h-0` mic) and wired **Gemini 4 Live** audio behind the Glass-Box dial with the Rule #2 safety gate intact. | Transformed the project into an executive-ready, dual-audience showcase. |

---

## 6. Testing & Eval Approach: Eval-Driven Product Development

In traditional software, QA checks `if X then Y`. In probabilistic AI systems, quality fails silently across paraphrasing, accents, multilingual switching, and model upgrades. **Our core PM differentiator was treating the evaluation system as a living product that evolved across four deliberate stages.**

### 6.1 Inside the Automated 3-Role Testing Harness (`evals/offline_swarm.py`)
Rather than running a live multi-agent swarm on caller time, we deployed a **3-role automated grading harness** offline over the exact server WebSocket (`/ws/concierge`) before any change can ship:
1. **`AdversarialCallerAgent` (Simulated Tricky Callers):** Automatically replays `50` multi-turn restaurant calls covering hidden-allergen traps, cross-country timezones, Spanish/Spanglish code-switching, and mid-sentence interruptions.
2. **`DeterministicSafetyAuditorAgent` (Safety & Truth Auditor):** Cross-checks every conversational reply *and* underlying SQLite database state after the call for allergen safety, `90`-minute booking integrity, bilingual safety parity, and LLM-vs-tool honesty.
3. **`LatencyTelemetryProfilerAgent` (Speed & Cost Profiler):** Aggregates structured turn-by-turn JSONL logs to verify `p50`/`p95` latency and local-vs-cloud offload economics.

### 6.2 How Our Eval Set & Testing Strategy Evolved (`Baseline -> v1 -> v2 -> v3`)

* **Stage 1 — Deterministic Zero-Harm Foundation (Pre-Voice Baseline):**  
  Before evaluating any language model, we locked the ground-truth floor: **`468` exhaustive dish × allergen safety checks** (`52` dishes × `9` allergens) verifying `0.0%` missed allergens, paired with **`16`-thread concurrent booking stress tests** proving `0.0%` double-bookings.
* **Stage 2 — Eval Set `v1` (`40` Scenarios + `8` PRD Release Gates · `8054fb6`):**  
  Replaced subjective "vibe checks" with **`evals/scenarios.json`** (`153` test turns across `4` balanced risk buckets) scored automatically against the 8 gates in `docs/PRD.md`:
  1. **`15` Adversarial Allergen & Negation Traps:** Hidden butter/dairy, tree nuts, shellfish, shared fryers in Chicago vs. nut-free stations in SF.
  2. **`10` Multi-Turn Booking Constraints:** `90`-minute turn collisions, modifications, cancellations, and `18`-seat NYC PDR party rules.
  3. **`10` Paired Spanish & Spanglish Parity Cases:** Mirroring English allergen traps 1-to-1 to enforce `<= 2.0%` safety parity delta.
  4. **`5` Mid-Sentence Barge-In & Noisy-Input Cases:** Verifying clean interruption cancellation and state recovery.  
  *Deliverable:* Generated Pareto Trade-Off plots and the VP/CDS **Executive Report** (`reports/EXECUTIVE_REPORT.md`).
* **Stage 3 — Breaking the *"Green CI Illusion"* -> Eval Set `v2` (`50` Scenarios + `9`th Faithfulness Gate + `--require-live-llm` · `fa466cc`):**  
  **The Turning Point:** Eval Set `v1` passed **`100%` across every gate** in offline CI—yet live human voice sessions still caught real failures. Investigating revealed why: mocked deterministic fallbacks bypassed the local SLM during CI, creating a dangerous **"Green CI Illusion."** We immediately upgraded the eval framework in three ways:
  1. **Expanded `40 -> 50` Scenarios (Added 5th Bucket `ADV-01`–`ADV-10`):** Added `10` messy real-world adversarial phrasing traps pulled directly from live user failures—SF closed-hours `12 PM` bookings (`ADV-01`/`ADV-02`), cross-country `9 PM EST` vs. `PST` timezone traps (`ADV-03`/`ADV-09`), *"Why can't you book for 10 PM?"* duplicate-booking traps (`ADV-06`), premature callback confirmation lies (`ADV-07`/`ADV-08`), and Chicago shellfish cross-contact (`ADV-10`).
  2. **Added a 9th Release Gate — `0.0%` LLM-vs-Tool Faithfulness Violations:** Deterministic audit ensuring spoken/written text can never fabricate a reservation or contradict the database.
  3. **Added `--require-live-llm` + Fallback Visibility:** Tracked `Deterministic Fallback Rate` transparently (`0%` allowed in live eval mode). Running `--require-live-llm` against local Ollama surfaced real cracks masked by CI mocks—`94.7%` booking schema accuracy, `80.0%` barge-in recovery (`BRG-02`), `6,897 ms` p95 latency, JSON `null` crashes, and `ADV-07`—while confirming **`0.0%` critical allergen FNR** and **`0.0%` faithfulness violations** held firm. That signal directly drove our highest-ROI latency, JSON-salvage, and prompt fixes.
* **Stage 4 — Closed-Loop Bug-to-Regression Flywheel (`v3`: `44` Automated Tests · `2b27135`–`c38be32`):**  
  Whenever human dogfooding surfaced an edge case outside the `50` scenarios (`60`-day bookings, `"four billion..."` phone TTS, `8`-turn callback memory, *"paneer butter masala"` garbled `???` transcription, SF vegetarian false-escalation, spoken phone-digit transpositions, PyAV audio crash, Gemini Live WAV + safety gate), we codified `1–2` permanent deterministic tests in `tests/test_user_regressions.py`—raising the suite to **`44` automated checks** while isolating offline CI from live `.env` credentials so no old bug can ever return undetected.

| Eval Stage | Corpus & Gates | Blind Spot Exposed | PM & Engineering Outcome |
| :--- | :--- | :--- | :--- |
| **1. Deterministic Safety Core** | `468` dish × allergen checks + `16`-thread booking stress | Verified backend rules, not live AI model behavior. | Established **`0.0%` zero-harm baseline** prior to voice UI. |
| **2. Eval Set `v1` (`40` Cases)** | `15` allergen, `10` booking, `10` ES/Spanglish parity, `5` barge-in + `8` PRD gates | Offline mocked CI read `100%` green despite real-call phrasing & timezone glitches. | Built 3-role offline grading harness, Pareto plots, and VP `EXECUTIVE_REPORT.md`. |
| **3. Eval Set `v2` (`50` Cases + Live LLM)** | Added `ADV-01`–`10`, **Faithfulness `0.0%` gate**, `--require-live-llm` | Live local SLM revealed `94.7%` schema, `80.0%` barge-in, `6.9s` p95 latency, `ADV-07`, `BRG-02`. | Built 1-call hybrid flow, JSON salvage, `<1 ms` guardrails, date landmarks, `"think": False`. |
| **4. Regression Flywheel (`v3`: `44` Tests)** | Converted every live voice bug into permanent tests (`test_user_regressions.py`) | Live API keys in `.env` leaked into offline CI tests (`ClosedResourceError`). | Isolated CI test env cleanly and ratcheted permanent quality floor to `44/44` passing. |

---

## 7. Staff / Senior Staff AI PM Competency Matrix & Key Takeaways

### 7.1 Alignment With Staff / Senior Staff AI PM Hiring Criteria

| Core Competency Hiring Panels Evaluate | How Mercer & Vine Demonstrates It | Verifiable Evidence |
| :--- | :--- | :--- |
| **1. Eval-Driven Product Development (EDPD)** | Defined probabilistic release gates pre-build; evolved evals from `40` mocked cases -> `50` real-world traps (`ADV-01`–`10`) + Faithfulness gate + `--require-live-llm` -> `44`-test bug-to-regression flywheel; caught and solved the *"Green CI Illusion"*. | `docs/PRD.md` §5, `evals/scenarios.json`, `evals/offline_swarm.py`, `tests/test_user_regressions.py` |
| **2. AI Safety, Trust & Risk Governance** | Rejected prompt-only safety (*"please don't hallucinate"*). Built deterministic kitchen graph + fail-closed **Abstention Gate** (`0.0%` allergen FNR across `468` checks) plus `<1 ms` post-gen truthfulness audit (`0.0%` faithfulness violations across Track A & Track B). | `GEMINI.md` Rule #2, `backend/ontology_engine.py`, `backend/guardrails.py`, `native_live.py` |
| **3. Unit Economics & Architectural Restraint** | Benchmarked latency vs. accuracy vs. cost across Track A (`~$42.00 / 1k`), Track B Routed (`~$5.40 / 1k`, **`87%` savings** via `100%` routine local offload), and Unrouted (`~$12.80 / 1k`)—and **rejected** live multi-agent swarms (`+400–800 ms/hop`). | `reports/EXECUTIVE_REPORT.md`, `reports/benchmark_analysis.ipynb`, `backend/router.py` |
| **4. Multilingual Quality & Inclusion Rigor** | Enforced paired EN/ES/Spanglish safety parity (`<= 2.0%` gate, `0.0%` delta) and guarded voice STT against silent script/language drift (*"paneer butter masala"* -> `???????`). | `evals/scenarios.json` (`MLG-*`), `backend/pipelines/cascaded.py` |
| **5. Telemetry, Observability & Live Diagnostics** | Mandated structured per-turn telemetry (`mode`, `language`, `router_target`, `ontology_nodes_visited`, `safety_verdict`, `ttfa_ms`) visible live inside the collapsible **Glass-Box Inspector**. | `GEMINI.md` Rule #4, `backend/telemetry.py`, `frontend/src/components/GlassBoxDrawer.tsx` |
| **6. Product Taste, Dogfooding & Scope Discipline** | Kept `v1` focused by cutting PCI payments & PSTN telephony; elevated customer craft via live voice dogfooding (`60`-day bookings, dietary vs. allergen clarity, spoken digit pacing, pinned mic bar, luxury UI free of tech jargon). | `docs/PRD.md` §6, `LuxuryBrandSite.tsx`, `ConciergeModal.tsx`, `backend/tools.py` |

### 7.2 Five Leadership Takeaways for Building Real-World Voice AI
1. **Treat Safety Boundaries as Non-Negotiable Code, Not Prompt Requests:** Deterministic rulebooks plus an automated "when in doubt, escalate to a human" gate earn real customer and legal trust where prompt instructions fail.
2. **Real Voice Dogfooding Exposes What Text Testing Hides:** Spoken numbers read as *"four billion..."*, awkward pause cutoffs, TTS cadence, scrolling modal buttons, and dialect glitches only surface when a human speaks out loud to the product.
3. **Never Confuse a "100% Green Simulated Eval" With Live Readiness:** Mocked evals validate plumbing; only **live-model benchmarking** (`--require-live-llm`) reveals true tail latency, prompt brittleness, and tool-argument defects.
4. **Convert Every User Failure Into a Permanent Quality Floor:** Closing the loop from live bug screenshots directly into regression suites ensures every fix permanently raises product reliability across future model swaps.
5. **Hospitality Taste & Glass-Box Transparency Win Both Guests and Executives:** Diners experience effortless luxury and warmth, while stakeholders get verifiable turn-by-turn proof of safety compliance, response latency, and unit economics.
