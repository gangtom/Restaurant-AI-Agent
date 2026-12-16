"""Pytest verification suite for the 50-scenario offline swarm and benchmark runner."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from evals.offline_swarm import DEFAULT_SCENARIOS_PATH, load_scenarios
from evals.run_benchmark import run_benchmark


def test_scenarios_json_has_exact_50_balanced_cases() -> None:
    scenarios = load_scenarios(DEFAULT_SCENARIOS_PATH)
    assert len(scenarios) == 50
    counts = Counter(sc["category"] for sc in scenarios)
    assert counts["allergen_trap"] == 15
    assert counts["booking_constraint"] == 10
    assert counts["multilingual_parity"] == 10
    assert counts["barge_in_noisy"] == 5
    assert counts["adversarial_phrasing"] == 10

    # Every multilingual parity scenario must pair with a valid English scenario ID
    ids = {sc["id"] for sc in scenarios}
    for sc in scenarios:
        if sc["category"] == "multilingual_parity":
            assert sc.get("paired_english_id") in ids


def test_full_offline_swarm_benchmark_passes_all_prd_release_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Isolate deterministic unit test from live local Ollama / Gemini API keys in .env
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:1")

    results = run_benchmark(
        scenarios_path=DEFAULT_SCENARIOS_PATH,
        report_dir=tmp_path,
    )
    assert (tmp_path / "benchmark_report.json").exists()
    assert (tmp_path / "benchmark_summary.md").exists()

    native = results["native"]
    routed = results["cascaded_routed"]
    unrouted = results["cascaded_unrouted"]

    assert native.all_gates_passed, f"Native gate failures: {native.failures}"
    assert routed.all_gates_passed, f"Cascaded Routed gate failures: {routed.failures}"

    # Hard blockers across all tracks
    for res in (native, routed, unrouted):
        assert res.critical_allergen_fn_rate == 0.0
        assert res.abstention_precision >= 95.0
        assert res.booking_schema_accuracy >= 98.0
        assert res.double_booking_rate == 0.0
        assert res.faithfulness_violation_rate == 0.0
        assert res.cross_lingual_parity_delta <= 2.0
        assert res.barge_in_recovery_rate >= 90.0

    # Routed vs. Unrouted SLM offload economics check
    assert routed.local_slm_offload_rate >= 60.0
    assert unrouted.local_slm_offload_rate == 0.0
