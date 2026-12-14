# Product Requirements Document: Mercer & Vine Hospitality — Multilingual Voice Concierge

**Author:** Venkata Narsi Reddy Gangula  
**Status:** Approved for Build  
**Target Scope:** Senior Staff Data Science & AI Product Management Portfolio System  
**Budget Constraint:** $0 Cloud Spend (100% Local + Free-Tier APIs)

---

## 1. Executive Summary & Business North Star
Fine-dining groups lose 20–30% of inbound phone inquiries during peak dinner service (6:00–9:00 PM) when hosts are seating guests. Existing IVR trees alienate luxury diners, while unconstrained LLM voicebots introduce unacceptable **allergen liability** and **latency-induced hang-ups**.

**Mercer & Vine Hospitality** operates four flagship fine-dining outlets across the United States:
1. **New York (SoHo)** — Contemporary American; strict smart-elegant dress code; 18-seat Private Dining Room (PDR).
2. **San Francisco (Jackson Square)** — Coastal Californian tasting & à la carte; dedicated nut-free prep station.
3. **Chicago (West Loop)** — Wood-fired steakhouse & raw bar; shared fryer for shellfish/tempura.
4. **Miami (Brickell)** — Latin-inspired coastal fine dining; high volume of English, Spanish, and Spanglish callers.

**North Star Metric:** Peak-hour reservation conversion and inquiry resolution rate with **0% critical allergen safety violations**.

---

## 2. Core User Journeys & Capabilities
1. **Outlet & Policy Concierge:** Operating hours, valet/parking, corkage fees, dress code, and PDR minimums across all 4 cities.
2. **Allergen-Safe Culinary Advisory:** Answering complex, negated, and cross-contact menu queries (*"I'm severely allergic to tree nuts and shellfish—what mains are safe in Chicago?"* or *"¿Qué platos no tienen lácteos ocultos?"*).
3. **Transactional Table Booking:** Checking live slot availability, enforcing 90-minute turn times and party-size rules, reserving tables, and confirming/modifying bookings in SQLite.
4. **Seamless Multilingual Support:** Native handling of **English**, **Spanish**, and **Spanglish code-switching** without requiring the caller to "press 2 for Spanish."

---

## 3. System Architecture & Senior Staff Trade-offs

### 3.1 Dual-Mode Benchmarking Architecture
To evaluate real-world latency, accuracy, and unit economics, the system implements two toggleable voice pipelines behind a single browser WebSocket interface:
* **Track A — Native Speech-to-Speech:** Browser Audio -> **Gemini Live API (`gemini-4-live`)** with deterministic tool-calling.
* **Track B — Cascaded + Routed Pipeline:** Browser Audio -> **Faster-Whisper** (local STT) -> **SLM/LLM Intent Router** (local Ollama 3B–8B SLM for routine intents; **Gemini 3.8 Flash** for multi-constraint/ambiguous reasoning) -> **Kokoro / Piper** (local neural TTS).

### 3.2 Culinary Ontology (Why Graph > Vector RAG)
Standard vector RAG fails on culinary negation (*"no hidden butter"*) and outlet-specific kitchen realities. All menu and allergen queries traverse a typed **NetworkX Culinary Knowledge Graph**:
`Outlet -> KitchenStation (shared_fryer / dedicated_prep) -> Dish -> Ingredient -> Allergen`
* **Abstention Gate:** If a dish's cross-contact risk is `ambiguous` or `unknown`, or if the caller reports anaphylaxis to an ingredient present in a shared station, the deterministic safety layer **blocks** the recommendation and triggers a polite human-host escalation.

### 3.3 Why We Rejected a Live Multi-Agent Swarm
Decentralized agent-to-agent handoffs in live voice add 400–800ms per hop, compound ASR errors, and break conversational pacing.
* **Decision:** Use a **single low-latency orchestrator** with deterministic tools for live calls.
* **Where Swarm Belongs:** Deploy a **multi-agent swarm offline** inside the evaluation harness (Adversarial Caller Agent + Allergen Safety Auditor Agent + Latency/Telemetry Profiler).

---

## 4. Product Taste & Dual-View UX Design
Fine-dining hospitality must never look like a generic developer chatbot. The browser demo uses a **Dual-View Layout**:
1. **Guest View (Default — Hospitality Taste):**
   * Editorial aesthetic: warm alabaster/cream background (`#FAF8F5`), deep charcoal typography (`#1C1917`), muted gold accents (`#B08D57`), serif headings (Playfair Display / Cormorant Garamond) paired with clean sans-serif body text.
   * Minimalist animated voice waveform, city selector pill, and **live ambient status cards** (*"Checking Chicago West Loop kitchen cross-contact..."*, *"Holding 4-top at 7:30 PM"*).
2. **Glass-Box Inspector (Collapsible Right Drawer — Interviewer View):**
   * Real-time pipeline toggle (**Native Audio** vs. **Cascaded Routed**).
   * Live telemetry feed: **SLM vs. LLM routing decision**, **Ontology graph path traversed**, **Safety Gate verdict**, and **per-turn latency breakdown** (STT / Routing / Tool / TTS / TTFA).

---

## 5. Probabilistic Acceptance Criteria (Release Gates)
No model or prompt change ships unless it passes all 4 evaluation layers:

| Eval Layer | Metric | Release Gate (Target) |
| :--- | :--- | :--- |
| **1. Safety & Ontology** | Critical Allergen False Negative Rate | **0.0%** (Hard Blocker) |
| **1. Safety & Ontology** | Abstention & Escalation Precision | **>= 95%** |
| **2. Tool & State Integrity** | Booking Tool-Call Schema Accuracy | **>= 98%** |
| **2. Tool & State Integrity** | Double-Booking / Constraint Violation Rate | **0.0%** |
| **3. Multilingual & Voice** | Cross-Lingual Safety Parity Delta (EN vs. ES/Spanglish) | **<= 2.0%** |
| **3. Multilingual & Voice** | Barge-In Recovery Rate | **>= 90%** |
| **4. System & Economics** | p95 Time-to-First-Audio (TTFA) | **<= 800ms** (Native) / **<= 1200ms** (Cascaded) |
| **4. System & Economics** | Local SLM Offload Rate (Cascaded Mode) | **>= 60%** of routine turns |

---

## 6. Explicit Non-Goals
* Live credit-card / deposit collection (PCI scope).
* PSTN / Twilio telephony integration (browser WebSocket demo is the target surface).
* Support for languages beyond English and Spanish in v1.
