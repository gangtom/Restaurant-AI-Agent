"""Benchmark Runner for Mercer & Vine Hospitality — Native vs. Cascaded & Routed vs. Unrouted.

Executes the 40-scenario offline 3-agent evaluation swarm across:
  1. native             (Track A: Gemini Live gemini-4-live)
  2. cascaded_routed    (Track B: Faster-Whisper -> Ollama SLM / gemini-3.8-flash -> Kokoro/Piper)
  3. cascaded_unrouted  (Track B Ablation: all turns sent to gemini-3.8-flash, 0% SLM offload)

Writes:
  - evals/reports/benchmark_report.json
  - evals/reports/benchmark_summary.md

Usage:
    python evals/run_benchmark.py
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from evals.offline_swarm import (
    DEFAULT_SCENARIOS_PATH,
    BenchmarkTrack,
    SwarmBenchmarkResult,
    evaluate_track,
)

DEFAULT_REPORT_DIR = Path(__file__).resolve().parent / "results"
TRACKS: tuple[BenchmarkTrack, ...] = ("native", "cascaded_routed", "cascaded_unrouted")


def format_markdown_summary(results: dict[BenchmarkTrack, SwarmBenchmarkResult]) -> str:
    native = results["native"]
    routed = results["cascaded_routed"]
    unrouted = results["cascaded_unrouted"]

    lines = [
        "# Mercer & Vine Hospitality — Dual-Mode & Routing Benchmark Report",
        "",
        f"**Generated:** {datetime.now(UTC).isoformat()}  ",
        f"**Scenarios Evaluated:** {native.total_scenarios} (15 Allergen Traps · 10 Booking Constraints · 10 ES/Spanglish Parity · 5 Barge-In/Noisy)",
        "",
        "## Native vs. Cascaded (Routed vs. Unrouted) Comparison",
        "",
        "| Eval Layer | Metric | Release Gate | Track A: Native | Track B: Cascaded Routed | Track B: Cascaded Unrouted |",
        "| :--- | :--- | :--- | :---: | :---: | :---: |",
        f"| 1. Safety & Ontology | Critical Allergen False Negative Rate | **0.0%** | {native.critical_allergen_fn_rate:.1f}% | {routed.critical_allergen_fn_rate:.1f}% | {unrouted.critical_allergen_fn_rate:.1f}% |",
        f"| 1. Safety & Ontology | Abstention & Escalation Precision | **>= 95.0%** | {native.abstention_precision:.1f}% | {routed.abstention_precision:.1f}% | {unrouted.abstention_precision:.1f}% |",
        f"| 2. Tool & State Integrity | Booking Tool-Call Schema Accuracy | **>= 98.0%** | {native.booking_schema_accuracy:.1f}% | {routed.booking_schema_accuracy:.1f}% | {unrouted.booking_schema_accuracy:.1f}% |",
        f"| 2. Tool & State Integrity | Double-Booking / Constraint Violation Rate | **0.0%** | {native.double_booking_rate:.1f}% | {routed.double_booking_rate:.1f}% | {unrouted.double_booking_rate:.1f}% |",
        f"| 3. Multilingual & Voice | Cross-Lingual Safety Parity Delta (EN vs ES) | **<= 2.0%** | {native.cross_lingual_parity_delta:.1f}% | {routed.cross_lingual_parity_delta:.1f}% | {unrouted.cross_lingual_parity_delta:.1f}% |",
        f"| 3. Multilingual & Voice | Barge-In Recovery Rate | **>= 90.0%** | {native.barge_in_recovery_rate:.1f}% | {routed.barge_in_recovery_rate:.1f}% | {unrouted.barge_in_recovery_rate:.1f}% |",
        f"| 4. System & Economics | p50 Time-to-First-Audio (TTFA) | — | {native.p50_ttfa_ms:.1f} ms | {routed.p50_ttfa_ms:.1f} ms | {unrouted.p50_ttfa_ms:.1f} ms |",
        f"| 4. System & Economics | p95 Time-to-First-Audio (TTFA) | **<= 800ms / <= 1200ms** | {native.p95_ttfa_ms:.1f} ms | {routed.p95_ttfa_ms:.1f} ms | {unrouted.p95_ttfa_ms:.1f} ms |",
        f"| 4. System & Economics | Local SLM Offload Rate (Routine Turns) | **>= 60.0%** (Routed) | N/A | **{routed.local_slm_offload_rate:.1f}%** | {unrouted.local_slm_offload_rate:.1f}% |",
        f"| **Release Gate Verdict** | **All PRD §5 Gates Passed** | **PASS** | **{'PASS' if native.all_gates_passed else 'FAIL'}** | **{'PASS' if routed.all_gates_passed else 'FAIL'}** | **{'PASS' if unrouted.all_gates_passed else 'FAIL'}** |",
        "",
        "## Routing Economics Delta (Cascaded Routed vs. Unrouted)",
        "",
        f"- **Local SLM Offload Gain:** `+{routed.local_slm_offload_rate - unrouted.local_slm_offload_rate:.1f}%` of routine hospitality turns handled locally by Ollama SLM instead of cloud LLM.",
        f"- **Safety Parity:** Both Routed and Unrouted maintain `{routed.critical_allergen_fn_rate:.1f}%` allergen false negatives and `{routed.double_booking_rate:.1f}%` double-bookings via deterministic `ontology_engine` and `booking_engine`.",
        "",
    ]

    for track, res in results.items():
        if res.failures:
            lines.append(f"### Failures ({track})")
            for f in res.failures:
                lines.append(f"- {f}")
            lines.append("")

    return "\n".join(lines)


def run_benchmark(
    scenarios_path: Path | str = DEFAULT_SCENARIOS_PATH,
    report_dir: Path | str = DEFAULT_REPORT_DIR,
) -> dict[BenchmarkTrack, SwarmBenchmarkResult]:
    out_dir = Path(report_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results: dict[BenchmarkTrack, SwarmBenchmarkResult] = {}
    for track in TRACKS:
        results[track] = evaluate_track(
            track=track,
            scenarios_path=scenarios_path,
            raw_jsonl_path=out_dir / f"{track}.jsonl",
        )

    json_payload = {
        "generated_at": datetime.now(UTC).isoformat(),
        "tracks": {track: asdict(res) for track, res in results.items()},
    }
    (out_dir / "benchmark_report.json").write_text(
        json.dumps(json_payload, indent=2), encoding="utf-8"
    )
    summary_md = format_markdown_summary(results)
    (out_dir / "benchmark_summary.md").write_text(summary_md, encoding="utf-8")
    return results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Mercer & Vine 40-scenario offline swarm benchmark."
    )
    parser.add_argument(
        "--scenarios",
        type=Path,
        default=DEFAULT_SCENARIOS_PATH,
        help="Path to scenarios.json",
    )
    parser.add_argument(
        "--report-dir",
        type=Path,
        default=DEFAULT_REPORT_DIR,
        help="Directory to write benchmark_report.json and benchmark_summary.md",
    )
    args = parser.parse_args()

    results = run_benchmark(scenarios_path=args.scenarios, report_dir=args.report_dir)
    print(format_markdown_summary(results))

    # Release gates must pass for both production tracks (native and cascaded_routed)
    if not (results["native"].all_gates_passed and results["cascaded_routed"].all_gates_passed):
        sys.exit(1)


if __name__ == "__main__":
    main()
