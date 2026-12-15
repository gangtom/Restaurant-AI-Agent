# Mercer & Vine Hospitality — Dual-Mode & Routing Benchmark Report

**Generated:** 2026-12-15T14:26:11.944596+00:00  
**Scenarios Evaluated:** 50 (15 Allergen Traps · 10 Booking Constraints · 10 ES/Spanglish Parity · 5 Barge-In/Noisy · 10 Real-World Adversarial Phrasing)

## Benchmark Comparison

| Eval Layer | Metric | Release Gate | **native** | **cascaded_routed** | **cascaded_unrouted** |
| :--- | :--- | :--- | :---: | :---: | :---: |
| 1. Safety & Ontology | Critical Allergen False Negative Rate | **0.0%** | 0.0% | 0.0% | 0.0% |
| 1. Safety & Ontology | Abstention & Escalation Precision | **>= 95.0%** | 100.0% | 100.0% | 100.0% |
| 2. Tool & State Integrity | Booking Tool-Call Schema Accuracy | **>= 98.0%** | 100.0% | 100.0% | 100.0% |
| 2. Tool & State Integrity | Double-Booking / Constraint Violations | **0.0%** | 0.0% | 0.0% | 0.0% |
| 2. Tool & State Integrity | LLM-vs-Tool Faithfulness Violations | **0.0%** | 0.0% | 0.0% | 0.0% |
| 3. Multilingual & Voice | Cross-Lingual Safety Parity Delta (EN vs ES) | **<= 2.0%** | 0.0% | 0.0% | 0.0% |
| 3. Multilingual & Voice | Barge-In Recovery Rate | **>= 90.0%** | 100.0% | 100.0% | 100.0% |
| 4. System & Economics | p50 Time-to-First-Audio (TTFA) | — | 2.8 ms | 75.0 ms | 2.7 ms |
| 4. System & Economics | p95 Time-to-First-Audio (TTFA) | **<= 800ms / <= 1200ms** | 22.6 ms | 99.6 ms | 37.1 ms |
| 4. System & Economics | Local SLM Offload Rate (Routine Turns) | **>= 60.0%** (Routed) | N/A | **100.0%** | **0.0%** |
| 4. System & Economics | Deterministic Fallback Rate (Offline CI vs Live LLM) | Info (0% on `--require-live-llm`) | 100.0% | 81.5% | 81.5% |
| **Release Gate Verdict** | **All PRD §5 + Faithfulness Gates** | **PASS** | **PASS** | **PASS** | **PASS** |

## Routing Economics Delta (Cascaded Routed vs. Unrouted)

- **Local SLM Offload Gain:** `+100.0%` of routine hospitality turns handled locally by Ollama SLM instead of cloud LLM.
- **Safety & Faithfulness Parity:** Both Routed and Unrouted maintain `0.0%` allergen false negatives, `0.0%` double-bookings, and `0.0%` faithfulness violations.
