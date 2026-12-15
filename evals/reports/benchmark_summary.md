# Mercer & Vine Hospitality — Dual-Mode & Routing Benchmark Report

**Generated:** 2026-12-15T06:53:08.420242+00:00  
**Scenarios Evaluated:** 40 (15 Allergen Traps · 10 Booking Constraints · 10 ES/Spanglish Parity · 5 Barge-In/Noisy)

## Native vs. Cascaded (Routed vs. Unrouted) Comparison

| Eval Layer | Metric | Release Gate | Track A: Native | Track B: Cascaded Routed | Track B: Cascaded Unrouted |
| :--- | :--- | :--- | :---: | :---: | :---: |
| 1. Safety & Ontology | Critical Allergen False Negative Rate | **0.0%** | 0.0% | 0.0% | 0.0% |
| 1. Safety & Ontology | Abstention & Escalation Precision | **>= 95.0%** | 100.0% | 100.0% | 100.0% |
| 2. Tool & State Integrity | Booking Tool-Call Schema Accuracy | **>= 98.0%** | 100.0% | 100.0% | 100.0% |
| 2. Tool & State Integrity | Double-Booking / Constraint Violation Rate | **0.0%** | 0.0% | 0.0% | 0.0% |
| 3. Multilingual & Voice | Cross-Lingual Safety Parity Delta (EN vs ES) | **<= 2.0%** | 0.0% | 0.0% | 0.0% |
| 3. Multilingual & Voice | Barge-In Recovery Rate | **>= 90.0%** | 100.0% | 100.0% | 100.0% |
| 4. System & Economics | p50 Time-to-First-Audio (TTFA) | — | 1.6 ms | 2.2 ms | 1.7 ms |
| 4. System & Economics | p95 Time-to-First-Audio (TTFA) | **<= 800ms / <= 1200ms** | 16.7 ms | 56.4 ms | 22.5 ms |
| 4. System & Economics | Local SLM Offload Rate (Routine Turns) | **>= 60.0%** (Routed) | N/A | **100.0%** | 0.0% |
| **Release Gate Verdict** | **All PRD §5 Gates Passed** | **PASS** | **PASS** | **PASS** | **PASS** |

## Routing Economics Delta (Cascaded Routed vs. Unrouted)

- **Local SLM Offload Gain:** `+100.0%` of routine hospitality turns handled locally by Ollama SLM instead of cloud LLM.
- **Safety Parity:** Both Routed and Unrouted maintain `0.0%` allergen false negatives and `0.0%` double-bookings via deterministic `ontology_engine` and `booking_engine`.
