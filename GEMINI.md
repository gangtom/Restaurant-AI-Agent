# Workspace Invariants — Mercer & Vine Voice Concierge

1. **Source of Truth:** Always read `docs/PRD.md` before designing schemas, prompts, or UI components.
2. **Zero-Hallucination Allergen Rule:** Never answer allergen, dietary, or cross-contamination questions from LLM parametric memory. Every culinary safety check MUST call `ontology_engine.check_dish_safety()`. If risk is `ambiguous` or `high_cross_contact`, enforce deterministic abstention and human-host escalation.
3. **Zero Cloud Spend:** Use only local models (Ollama, Faster-Whisper, Kokoro/Piper) and Gemini API free-tier endpoints (`gemini-4-live`, `gemini-3.8-flash`). Never add paid SaaS dependencies.
4. **Telemetry First:** Every turn in both Native and Cascaded modes must emit a structured JSONL telemetry record containing `mode`, `language`, `router_target`, `ontology_nodes_visited`, `safety_verdict`, and `ttfa_ms`.
5. **Hospitality Taste:** The Guest View must use warm editorial styling (`#FAF8F5` background, `#1C1917` text, `#B08D57` accent, serif headings). Keep all developer metrics strictly inside the collapsible Glass-Box Inspector drawer.
