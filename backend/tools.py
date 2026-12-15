"""Shared deterministic tool layer for Track A (Native) and Track B (Cascaded).

Enforces GEMINI.md Rule #2 (Zero-Hallucination Allergen Rule):
Every culinary safety check calls ontology_engine.check_dish_safety() or
ontology_engine.find_safe_dishes(). Never answers allergen, dietary, or
cross-contamination questions from LLM parametric memory.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.booking_engine import DEFAULT_DB_PATH, BookingEngine
from backend.ontology_engine import (
    CulinaryOntologyEngine,
    SafetyVerdict,
    normalize_outlet_id,
)

OUTLET_DISPLAY_NAMES: dict[str, str] = {
    "nyc_soho": "New York SoHo",
    "sf_jackson_sq": "San Francisco Jackson Square",
    "chi_west_loop": "Chicago West Loop",
    "mia_brickell": "Miami Brickell",
}


@dataclass
class ToolExecutionResult:
    tool_name: str
    data: dict[str, Any]
    ambient_status: str
    ontology_nodes_visited: list[str] = field(default_factory=list)
    graph_paths: list[list[str]] = field(default_factory=list)
    safety_verdict: str = "NOT_APPLICABLE"
    escalate_to_host: bool = False
    latency_ms: float = 0.0


class ConciergeTools:
    """Single deterministic tool facade shared by Native Live & Cascaded pipelines."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.ontology = CulinaryOntologyEngine(db_path=self.db_path)
        self.booking = BookingEngine(db_path=self.db_path)

    def list_outlets(self) -> list[dict[str, Any]]:
        outlets: list[dict[str, Any]] = []
        for oid in ("nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"):
            policy = self.booking.get_outlet_policy(oid)
            if policy:
                outlets.append(policy.model_dump())
        return outlets

    def execute(self, tool_name: str, args: dict[str, Any]) -> ToolExecutionResult:
        """Execute a named concierge tool deterministically and capture telemetry metadata."""
        t0 = time.perf_counter()
        outlet_raw = str(args.get("outlet_id", "nyc_soho"))
        outlet_id = normalize_outlet_id(outlet_raw) or outlet_raw
        outlet_label = OUTLET_DISPLAY_NAMES.get(outlet_id, outlet_id)

        if tool_name == "check_dish_safety":
            assessment = self.ontology.check_dish_safety(
                outlet_id=outlet_id,
                dish_id_or_name=str(args.get("dish_name", "")),
                allergens=list(args.get("allergens", [])),
                severity=str(args.get("severity", "standard")),
                language=str(args.get("language", "en")),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=assessment.model_dump(mode="json"),
                ambient_status=f"Checking {outlet_label} kitchen cross-contact for {assessment.dish_name}...",
                ontology_nodes_visited=assessment.ontology_nodes_visited,
                graph_paths=assessment.graph_paths,
                safety_verdict=assessment.verdict.value,
                escalate_to_host=assessment.escalate_to_host,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "find_safe_dishes":
            report = self.ontology.find_safe_dishes(
                outlet_id=outlet_id,
                allergens=list(args.get("allergens", [])),
                category=args.get("category"),
                severity=str(args.get("severity", "standard")),
                language=str(args.get("language", "en")),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0

            # Summarize highest-risk verdict for telemetry
            if report.escalate_to_host and not report.safe_dishes:
                verdict = SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT.value
            elif report.abstained_dishes:
                verdict = report.abstained_dishes[0].verdict.value
            elif report.safe_dishes:
                verdict = SafetyVerdict.SAFE.value
            else:
                verdict = SafetyVerdict.ABSTAIN_AMBIGUOUS.value

            paths: list[list[str]] = []
            for item in (report.abstained_dishes + report.unsafe_dishes)[:6]:
                paths.extend(item.graph_paths[:2])

            return ToolExecutionResult(
                tool_name=tool_name,
                data=report.model_dump(mode="json"),
                ambient_status=f"Checking {outlet_label} kitchen cross-contact...",
                ontology_nodes_visited=report.ontology_nodes_visited,
                graph_paths=paths,
                safety_verdict=verdict,
                escalate_to_host=report.escalate_to_host or bool(report.abstained_dishes),
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "get_outlet_policy":
            policy = self.booking.get_outlet_policy(outlet_id)
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=policy.model_dump() if policy else {"error": f"Unknown outlet {outlet_id}"},
                ambient_status=f"Consulting {outlet_label} house guide...",
                safety_verdict="NOT_APPLICABLE",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "check_availability":
            avail = self.booking.check_availability(
                outlet_id=outlet_id,
                reservation_date=str(args.get("reservation_date", "")),
                start_time=str(args.get("start_time", "19:30")),
                party_size=int(args.get("party_size", 2)),
                prefer_pdr=bool(args.get("prefer_pdr", False)),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            party = int(args.get("party_size", 2))
            start_t = str(args.get("start_time", "19:30"))
            return ToolExecutionResult(
                tool_name=tool_name,
                data=avail.model_dump(),
                ambient_status=f"Checking {outlet_label} {party}-top availability at {start_t}...",
                safety_verdict="NOT_APPLICABLE",
                escalate_to_host=avail.escalate_to_host,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "create_reservation":
            res = self.booking.create_reservation(
                outlet_id=outlet_id,
                guest_name=str(args.get("guest_name", "Valued Guest")),
                guest_contact=str(args.get("guest_contact", "guest@mercerandvine.com")),
                reservation_date=str(args.get("reservation_date", "")),
                start_time=str(args.get("start_time", "19:30")),
                party_size=int(args.get("party_size", 2)),
                special_requests=str(args.get("special_requests", "")),
                language=str(args.get("language", "en")),
                prefer_pdr=bool(args.get("prefer_pdr", False)),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            party = int(args.get("party_size", 2))
            start_t = str(args.get("start_time", "19:30"))
            status = (
                f"Holding {party}-top at {start_t} · {outlet_label}"
                if res.success
                else f"Checking alternative tables at {outlet_label}..."
            )
            return ToolExecutionResult(
                tool_name=tool_name,
                data=res.model_dump(),
                ambient_status=status,
                safety_verdict="NOT_APPLICABLE",
                escalate_to_host=res.escalate_to_host,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "get_reservation":
            rec = self.booking.get_reservation(str(args.get("confirmation_code", "")))
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=rec.model_dump() if rec else {"error": "Reservation not found"},
                ambient_status="Looking up reservation record...",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "modify_reservation":
            res = self.booking.modify_reservation(
                confirmation_code=str(args.get("confirmation_code", "")),
                new_date=args.get("new_date"),
                new_time=args.get("new_time"),
                new_party_size=int(args["new_party_size"]) if args.get("new_party_size") else None,
                special_requests=args.get("special_requests"),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=res.model_dump(),
                ambient_status="Updating reservation in dining ledger...",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "cancel_reservation":
            res = self.booking.cancel_reservation(str(args.get("confirmation_code", "")))
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=res.model_dump(),
                ambient_status="Releasing table reservation...",
                latency_ms=round(elapsed, 2),
            )

        elapsed = (time.perf_counter() - t0) * 1000.0
        return ToolExecutionResult(
            tool_name=tool_name,
            data={"error": f"Unknown tool: {tool_name}"},
            ambient_status="Consulting concierge desk...",
            latency_ms=round(elapsed, 2),
        )

    @staticmethod
    def gemini_function_declarations() -> list[dict[str, Any]]:
        """Return Gemini tool declarations for gemini-4-live and gemini-3.8-flash."""
        return [
            {
                "name": "check_dish_safety",
                "description": (
                    "REQUIRED for every dish allergen, hidden ingredient, or cross-contact check. "
                    "Traverses the Mercer & Vine Culinary Ontology Graph."
                ),
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "outlet_id": {"type": "STRING"},
                        "dish_name": {"type": "STRING"},
                        "allergens": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "severity": {"type": "STRING", "enum": ["standard", "anaphylaxis"]},
                        "language": {"type": "STRING", "enum": ["en", "es"]},
                    },
                    "required": ["outlet_id", "dish_name", "allergens"],
                },
            },
            {
                "name": "find_safe_dishes",
                "description": (
                    "Find all safe, unsafe, and abstained dishes at an outlet for given allergens."
                ),
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "outlet_id": {"type": "STRING"},
                        "allergens": {"type": "ARRAY", "items": {"type": "STRING"}},
                        "category": {
                            "type": "STRING",
                            "enum": ["starter", "raw_bar", "main", "side", "dessert"],
                        },
                        "severity": {"type": "STRING", "enum": ["standard", "anaphylaxis"]},
                        "language": {"type": "STRING", "enum": ["en", "es"]},
                    },
                    "required": ["outlet_id", "allergens"],
                },
            },
            {
                "name": "get_outlet_policy",
                "description": "Retrieve operating hours, dress code, valet, corkage, and PDR minimums.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {"outlet_id": {"type": "STRING"}},
                    "required": ["outlet_id"],
                },
            },
            {
                "name": "check_availability",
                "description": "Check live table availability enforcing 90-minute turn times.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "outlet_id": {"type": "STRING"},
                        "reservation_date": {"type": "STRING"},
                        "start_time": {"type": "STRING"},
                        "party_size": {"type": "INTEGER"},
                        "prefer_pdr": {"type": "BOOLEAN"},
                    },
                    "required": ["outlet_id", "reservation_date", "start_time", "party_size"],
                },
            },
            {
                "name": "create_reservation",
                "description": "Atomically book a table in SQLite and return a confirmation code.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "outlet_id": {"type": "STRING"},
                        "guest_name": {"type": "STRING"},
                        "guest_contact": {"type": "STRING"},
                        "reservation_date": {"type": "STRING"},
                        "start_time": {"type": "STRING"},
                        "party_size": {"type": "INTEGER"},
                        "special_requests": {"type": "STRING"},
                        "language": {"type": "STRING"},
                    },
                    "required": [
                        "outlet_id",
                        "guest_name",
                        "guest_contact",
                        "reservation_date",
                        "start_time",
                        "party_size",
                    ],
                },
            },
        ]
