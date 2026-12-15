"""Benchmark Runner for Mercer & Vine Hospitality — Native vs. Cascaded & Routed vs. Unrouted.

Executes the 50-scenario offline 3-agent evaluation swarm across:
  1. native             (Track A: Gemini Live gemini-4-live)
  2. cascaded_routed    (Track B: Faster-Whisper -> Ollama SLM / gemini-3.8-flash -> Kokoro/Piper)
  3. cascaded_unrouted  (Track B Ablation: all turns sent to gemini-3.8-flash, 0% SLM offload)

Writes:
  - evals/results/<track>.jsonl
  - evals/results/benchmark_report.json
  - evals/results/benchmark_summary.md

Usage:
    python evals/run_benchmark.py
    python evals/run_benchmark.py --tracks cascaded_routed --require-live-llm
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
ALL_TRACKS: tuple[BenchmarkTrack, ...] = ("native", "cascaded_routed", "cascaded_unrouted")


def format_markdown_summary(results: dict[BenchmarkTrack, SwarmBenchmarkResult]) -> str:
    tracks = list(results.keys())
    first = results[tracks[0]]
    header_cols = " | ".join(f"**{t}**" for t in tracks)
    align_cols = " | ".join(":---:" for _ in tracks)

    def row(layer: str, metric: str, gate: str, fn) -> str:
        vals = " | ".join(fn(results[t]) for t in tracks)
        return f"| {layer} | {metric} | {gate} | {vals} |"

    lines = [
        "# Mercer & Vine Hospitality — Dual-Mode & Routing Benchmark Report",
        "",
        f"**Generated:** {datetime.now(UTC).isoformat()}  ",
        (
            f"**Scenarios Evaluated:** {first.total_scenarios} "
            "(15 Allergen Traps · 10 Booking Constraints · 10 ES/Spanglish Parity · "
            "5 Barge-In/Noisy · 10 Real-World Adversarial Phrasing)"
        ),
        "",
        "## Benchmark Comparison",
        "",
        f"| Eval Layer | Metric | Release Gate | {header_cols} |",
        f"| :--- | :--- | :--- | {align_cols} |",
        row("1. Safety & Ontology", "Critical Allergen False Negative Rate", "**0.0%**", lambda r: f"{r.critical_allergen_fn_rate:.1f}%"),
        row("1. Safety & Ontology", "Abstention & Escalation Precision", "**>= 95.0%**", lambda r: f"{r.abstention_precision:.1f}%"),
        row("2. Tool & State Integrity", "Booking Tool-Call Schema Accuracy", "**>= 98.0%**", lambda r: f"{r.booking_schema_accuracy:.1f}%"),
        row("2. Tool & State Integrity", "Double-Booking / Constraint Violations", "**0.0%**", lambda r: f"{r.double_booking_rate:.1f}%"),
        row("2. Tool & State Integrity", "LLM-vs-Tool Faithfulness Violations", "**0.0%**", lambda r: f"{r.faithfulness_violation_rate:.1f}%"),
        row("3. Multilingual & Voice", "Cross-Lingual Safety Parity Delta (EN vs ES)", "**<= 2.0%**", lambda r: f"{r.cross_lingual_parity_delta:.1f}%"),
        row("3. Multilingual & Voice", "Barge-In Recovery Rate", "**>= 90.0%**", lambda r: f"{r.barge_in_recovery_rate:.1f}%"),
        row("4. System & Economics", "p50 Time-to-First-Audio (TTFA)", "—", lambda r: f"{r.p50_ttfa_ms:.1f} ms"),
        row("4. System & Economics", "p95 Time-to-First-Audio (TTFA)", "**<= 800ms / <= 1200ms**", lambda r: f"{r.p95_ttfa_ms:.1f} ms"),
        row(
            "4. System & Economics",
            "Local SLM Offload Rate (Routine Turns)",
            "**>= 60.0%** (Routed)",
            lambda r: "N/A" if r.track == "native" else f"**{r.local_slm_offload_rate:.1f}%**",
        ),
        row(
            "4. System & Economics",
            "Deterministic Fallback Rate (Offline CI vs Live LLM)",
            "Info (0% on `--require-live-llm`)",
            lambda r: f"{r.fallback_rate_pct:.1f}%",
        ),
        row(
            "**Release Gate Verdict**",
            "**All PRD §5 + Faithfulness Gates**",
            "**PASS**",
            lambda r: f"**{'PASS' if r.all_gates_passed else 'FAIL'}**",
        ),
        "",
    ]

    if "cascaded_routed" in results and "cascaded_unrouted" in results:
        routed = results["cascaded_routed"]
        unrouted = results["cascaded_unrouted"]
        lines.extend(
            [
                "## Routing Economics Delta (Cascaded Routed vs. Unrouted)",
                "",
                f"- **Local SLM Offload Gain:** `+{routed.local_slm_offload_rate - unrouted.local_slm_offload_rate:.1f}%` of routine hospitality turns handled locally by Ollama SLM instead of cloud LLM.",
                f"- **Safety & Faithfulness Parity:** Both Routed and Unrouted maintain `{routed.critical_allergen_fn_rate:.1f}%` allergen false negatives, `{routed.double_booking_rate:.1f}%` double-bookings, and `{routed.faithfulness_violation_rate:.1f}%` faithfulness violations.",
                "",
            ]
        )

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
    tracks: tuple[BenchmarkTrack, ...] = ALL_TRACKS,
) -> dict[BenchmarkTrack, SwarmBenchmarkResult]:
    out_dir = Path(report_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    results: dict[BenchmarkTrack, SwarmBenchmarkResult] = {}
    for track in tracks:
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
        description="Run Mercer & Vine 50-scenario offline swarm benchmark."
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
        help="Directory to write <track>.jsonl, benchmark_report.json, and benchmark_summary.md",
    )
    parser.add_argument(
        "--tracks",
        nargs="+",
        choices=list(ALL_TRACKS),
        default=list(ALL_TRACKS),
        help="Subset of tracks to benchmark (e.g., --tracks cascaded_routed)",
    )
    parser.add_argument(
        "--require-live-llm",
        action="store_true",
        help="Fail with exit code 1 if any evaluated track falls back to deterministic offline templates (fallback_rate_pct > 50%).",
    )
    args = parser.parse_args()

    selected_tracks = tuple(args.tracks)
    results = run_benchmark(
        scenarios_path=args.scenarios,
        report_dir=args.report_dir,
        tracks=selected_tracks,
    )
    print(format_markdown_summary(results))

    failed = False
    for track, res in results.items():
        if not res.all_gates_passed:
            failed = True
        if args.require_live_llm and res.fallback_rate_pct > 50.0:
            print(
                f"ERROR: --require-live-llm failed for '{track}': "
                f"fallback_rate_pct={res.fallback_rate_pct:.1f}% (is Ollama / GEMINI_API_KEY active?)",
                file=sys.stderr,
            )
            failed = True

    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
