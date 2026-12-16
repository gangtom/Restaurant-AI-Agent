"""Shared deterministic tool layer for Track A (Native) and Track B (Cascaded).

Enforces GEMINI.md Rule #2 (Zero-Hallucination Allergen Rule):
Every culinary safety check calls ontology_engine.check_dish_safety() or
ontology_engine.find_safe_dishes(). Never answers allergen, dietary, or
cross-contamination questions from LLM parametric memory.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from backend.booking_engine import DEFAULT_DB_PATH, BookingEngine, hhmm_to_minutes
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

TIMEZONE_ALIASES: dict[str, str] = {
    "EST": "America/New_York",
    "EDT": "America/New_York",
    "ET": "America/New_York",
    "EASTERN": "America/New_York",
    "CST": "America/Chicago",
    "CDT": "America/Chicago",
    "CT": "America/Chicago",
    "CENTRAL": "America/Chicago",
    "MST": "America/Denver",
    "MDT": "America/Denver",
    "MT": "America/Denver",
    "MOUNTAIN": "America/Denver",
    "PST": "America/Los_Angeles",
    "PDT": "America/Los_Angeles",
    "PT": "America/Los_Angeles",
    "PACIFIC": "America/Los_Angeles",
}

IANA_TO_ABBR: dict[str, str] = {
    "America/New_York": "EST",
    "America/Chicago": "CST",
    "America/Denver": "MST",
    "America/Los_Angeles": "PST",
}


def format_12h(hhmm: str) -> str:
    """Convert '21:30' to '9:30 PM'."""
    try:
        hours, minutes = map(int, hhmm.split(":"))
    except ValueError:
        return hhmm
    suffix = "AM" if hours < 12 else "PM"
    h12 = hours % 12 or 12
    return f"{h12}:{minutes:02d} {suffix}"


def convert_time_to_outlet_tz(
    hhmm: str,
    reservation_date: str,
    source_tz_ref: str | None,
    outlet_iana_tz: str,
) -> tuple[str, str, str | None]:
    """Deterministically convert a guest-supplied time into the outlet's local timezone."""
    if not source_tz_ref:
        return hhmm, reservation_date, None
    key = source_tz_ref.strip().upper()
    src_iana = TIMEZONE_ALIASES.get(key, source_tz_ref.strip())
    try:
        src_zone = ZoneInfo(src_iana)
        dst_zone = ZoneInfo(outlet_iana_tz)
        d = date.fromisoformat(reservation_date) if reservation_date else date.today()
        total_min = hhmm_to_minutes(hhmm)
        hours, minutes = divmod(total_min, 60)
        norm_hhmm = f"{hours:02d}:{minutes:02d}"
        dt_src = datetime(d.year, d.month, d.day, hours, minutes, tzinfo=src_zone)
        dt_dst = dt_src.astimezone(dst_zone)
        local_hhmm = dt_dst.strftime("%H:%M")
        local_date = dt_dst.date().isoformat()
        if src_iana == outlet_iana_tz:
            return local_hhmm, local_date, None
        src_abbr = key if key in TIMEZONE_ALIASES else dt_src.tzname() or src_iana
        dst_abbr = IANA_TO_ABBR.get(outlet_iana_tz, dt_dst.tzname() or outlet_iana_tz)
        note = (
            f"{format_12h(norm_hhmm)} {src_abbr} is "
            f"{format_12h(local_hhmm)} {dst_abbr} ({local_hhmm} local outlet time)."
        )
        return local_hhmm, local_date, note
    except (ValueError, KeyError):
        return hhmm, reservation_date, None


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


def _safe_int(value: Any, default: int) -> int:
    if value is None or value == "":
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    text = str(value).strip()
    return text if text else default


def _safe_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    return [str(v) for v in value if v is not None]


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
        outlet_raw = _safe_str(args.get("outlet_id"), "nyc_soho")
        outlet_id = normalize_outlet_id(outlet_raw) or outlet_raw
        outlet_label = OUTLET_DISPLAY_NAMES.get(outlet_id, outlet_id)

        if tool_name == "check_dish_safety":
            assessment = self.ontology.check_dish_safety(
                outlet_id=outlet_id,
                dish_id_or_name=_safe_str(args.get("dish_name"), ""),
                allergens=_safe_list(args.get("allergens")),
                severity=_safe_str(args.get("severity"), "standard"),
                language=_safe_str(args.get("language"), "en"),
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
                allergens=_safe_list(args.get("allergens")),
                category=args.get("category") or None,
                severity=_safe_str(args.get("severity"), "standard"),
                language=_safe_str(args.get("language"), "en"),
                dietary_preference=args.get("dietary_preference") or None,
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
                ambient_status=f"Checking {outlet_label} kitchen menu & safety...",
                ontology_nodes_visited=report.ontology_nodes_visited,
                graph_paths=paths,
                safety_verdict=verdict,
                escalate_to_host=report.escalate_to_host or bool(report.abstained_dishes),
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "browse_menu":
            raw_max = args.get("max_price")
            max_price = float(raw_max) if raw_max not in (None, "") else None
            menu_data = self.ontology.browse_menu(
                outlet_id=outlet_id,
                category=args.get("category") or None,
                dietary_preference=args.get("dietary_preference") or None,
                spice_level=args.get("spice_level") or None,
                kid_friendly=bool(args["kid_friendly"]) if args.get("kid_friendly") is not None else None,
                shareable=bool(args["shareable"]) if args.get("shareable") is not None else None,
                signature_only=bool(args["signature_only"]) if args.get("signature_only") is not None else None,
                alcohol_free=bool(args["alcohol_free"]) if args.get("alcohol_free") is not None else None,
                no_raw=bool(args["no_raw"]) if args.get("no_raw") is not None else None,
                max_price=max_price,
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=menu_data,
                ambient_status=f"Reviewing {outlet_label} seasonal menu...",
                ontology_nodes_visited=menu_data.get("ontology_nodes_visited", []),
                safety_verdict="NOT_APPLICABLE",
                escalate_to_host=False,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "get_outlet_policy":
            policy = self.booking.get_outlet_policy(outlet_id)
            elapsed = (time.perf_counter() - t0) * 1000.0
            if policy:
                pdata = policy.model_dump()
                tz_abbr = IANA_TO_ABBR.get(policy.timezone, policy.timezone)
                pdata["restaurant_phone"] = policy.phone
                pdata["timezone_abbr"] = tz_abbr
                pdata["open_time_local"] = f"{format_12h(policy.open_time)} {tz_abbr}"
                pdata["last_seating_local"] = f"{format_12h(policy.last_seating_time)} {tz_abbr}"
                pdata["close_time_local"] = f"{format_12h(policy.close_time)} {tz_abbr}"
                pdata["private_dining_room_max_seats"] = policy.pdr_capacity
                pdata["private_dining_room_minimum_usd"] = policy.pdr_minimum_usd
            else:
                pdata = {"error": f"Unknown outlet {outlet_id}"}
            return ToolExecutionResult(
                tool_name=tool_name,
                data=pdata,
                ambient_status=f"Consulting {outlet_label} house guide...",
                safety_verdict="NOT_APPLICABLE",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "check_availability":
            policy = self.booking.get_outlet_policy(outlet_id)
            outlet_tz = policy.timezone if policy else "America/New_York"
            tz_abbr = IANA_TO_ABBR.get(outlet_tz, outlet_tz)
            raw_time = _safe_str(args.get("start_time"), "19:30")
            raw_date = _safe_str(args.get("reservation_date"), date.today().isoformat())
            party = _safe_int(args.get("party_size"), 2)
            local_time, local_date, tz_note = convert_time_to_outlet_tz(
                raw_time, raw_date, args.get("source_timezone"), outlet_tz
            )
            avail = self.booking.check_availability(
                outlet_id=outlet_id,
                reservation_date=local_date,
                start_time=local_time,
                party_size=party,
                prefer_pdr=bool(args.get("prefer_pdr", False)),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            adata = avail.model_dump()
            adata["timezone_abbr"] = tz_abbr
            if tz_note:
                adata["timezone_conversion_note"] = tz_note
            return ToolExecutionResult(
                tool_name=tool_name,
                data=adata,
                ambient_status=f"Checking {outlet_label} {party}-top availability at {local_time} {tz_abbr}...",
                safety_verdict="NOT_APPLICABLE",
                escalate_to_host=avail.escalate_to_host,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "create_reservation":
            policy = self.booking.get_outlet_policy(outlet_id)
            outlet_tz = policy.timezone if policy else "America/New_York"
            tz_abbr = IANA_TO_ABBR.get(outlet_tz, outlet_tz)
            raw_time = _safe_str(args.get("start_time"), "19:30")
            raw_date = _safe_str(args.get("reservation_date"), date.today().isoformat())
            party = _safe_int(args.get("party_size"), 2)
            local_time, local_date, tz_note = convert_time_to_outlet_tz(
                raw_time, raw_date, args.get("source_timezone"), outlet_tz
            )
            res = self.booking.create_reservation(
                outlet_id=outlet_id,
                guest_name=_safe_str(args.get("guest_name"), "Valued Guest"),
                guest_contact=_safe_str(args.get("guest_contact"), "guest@mercerandvine.com"),
                reservation_date=local_date,
                start_time=local_time,
                party_size=party,
                special_requests=_safe_str(args.get("special_requests"), ""),
                language=_safe_str(args.get("language"), "en"),
                prefer_pdr=bool(args.get("prefer_pdr", False)),
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            rdata = res.model_dump()
            rdata["timezone_abbr"] = tz_abbr
            if tz_note:
                rdata["timezone_conversion_note"] = tz_note
            status = (
                f"Holding {party}-top at {local_time} {tz_abbr} · {outlet_label}"
                if res.success
                else f"Checking alternative tables at {outlet_label}..."
            )
            return ToolExecutionResult(
                tool_name=tool_name,
                data=rdata,
                ambient_status=status,
                safety_verdict="NOT_APPLICABLE",
                escalate_to_host=res.escalate_to_host,
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "get_reservation":
            code = _safe_str(args.get("confirmation_code"), "")
            rec = self.booking.get_reservation(code) if code else None
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=(
                    rec.model_dump()
                    if rec
                    else {"found": False, "message": "You do not have a confirmed reservation yet."}
                ),
                ambient_status="Looking up reservation record...",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "modify_reservation":
            new_party = (
                _safe_int(args.get("new_party_size"), 0)
                if args.get("new_party_size") is not None
                else None
            )
            res = self.booking.modify_reservation(
                confirmation_code=_safe_str(args.get("confirmation_code"), ""),
                new_date=args.get("new_date") or None,
                new_time=args.get("new_time") or None,
                new_party_size=new_party if new_party else None,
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
            res = self.booking.cancel_reservation(_safe_str(args.get("confirmation_code"), ""))
            elapsed = (time.perf_counter() - t0) * 1000.0
            return ToolExecutionResult(
                tool_name=tool_name,
                data=res.model_dump(),
                ambient_status="Releasing table reservation...",
                latency_ms=round(elapsed, 2),
            )

        if tool_name == "request_host_callback":
            raw_contact = _safe_str(args.get("guest_contact"), "")
            # Normalize 10-digit / 11-digit US phone numbers to XXX-XXX-XXXX so TTS never reads billions
            digits_only = "".join(ch for ch in raw_contact if ch.isdigit())
            if "@" not in raw_contact and len(digits_only) == 10:
                guest_contact = f"{digits_only[:3]}-{digits_only[3:6]}-{digits_only[6:]}"
            elif "@" not in raw_contact and len(digits_only) == 11 and digits_only.startswith("1"):
                guest_contact = f"{digits_only[1:4]}-{digits_only[4:7]}-{digits_only[7:]}"
            else:
                guest_contact = raw_contact

            reason = _safe_str(args.get("reason"), "your dining plans").rstrip(".")
            policy = self.booking.get_outlet_policy(outlet_id)
            rest_phone = policy.phone if policy else ""
            elapsed = (time.perf_counter() - t0) * 1000.0
            if not guest_contact or guest_contact == "guest@mercerandvine.com":
                return ToolExecutionResult(
                    tool_name=tool_name,
                    data={
                        "success": False,
                        "needs_contact": True,
                        "restaurant_phone": rest_phone,
                        "message": (
                            f"I would be delighted to arrange a personal call from our {outlet_label} host desk. "
                            "Whenever you're ready, what is the best phone number or email for them to reach you?"
                        ),
                    },
                    ambient_status=f"Preparing host callback request · {outlet_label}...",
                    escalate_to_host=True,
                    latency_ms=round(elapsed, 2),
                )
            return ToolExecutionResult(
                tool_name=tool_name,
                data={
                    "success": True,
                    "needs_contact": False,
                    "guest_contact": guest_contact,
                    "reason": reason,
                    "restaurant_phone": rest_phone,
                    "message": (
                        f"Of course — I've arranged for our {outlet_label} host desk to call {guest_contact} "
                        f"regarding {reason}."
                    ),
                },
                ambient_status=f"Notifying {outlet_label} host desk for callback...",
                escalate_to_host=True,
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
    def ollama_tool_schemas() -> list[dict[str, Any]]:
        """OpenAI/Ollama-compatible tool schemas for native /api/chat tool calling."""
        return [
            {
                "type": "function",
                "function": {
                    "name": "check_dish_safety",
                    "description": (
                        "REQUIRED for every specific dish allergen, hidden ingredient, or cross-contact check."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "dish_name": {"type": "string"},
                            "allergens": {"type": "array", "items": {"type": "string"}},
                            "severity": {"type": "string", "enum": ["standard", "anaphylaxis"]},
                            "language": {"type": "string", "enum": ["en", "es"]},
                        },
                        "required": ["outlet_id", "dish_name", "allergens"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "find_safe_dishes",
                    "description": (
                        "Find safe, unsafe, and abstained dishes at an outlet for specific allergens "
                        "(e.g. dairy, tree_nuts, shellfish, gluten, peanuts, soy, eggs, sesame, fish) "
                        "and optional dietary_preference (vegetarian, vegan, pescatarian, halal, low_carb)."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "allergens": {"type": "array", "items": {"type": "string"}},
                            "category": {
                                "type": "string",
                                "enum": ["starter", "raw_bar", "main", "side", "dessert"],
                            },
                            "dietary_preference": {
                                "type": "string",
                                "enum": [
                                    "vegetarian",
                                    "vegan",
                                    "pescatarian",
                                    "halal",
                                    "pork_free",
                                    "allium_free",
                                    "low_carb",
                                    "gluten_free",
                                    "dairy_free",
                                    "nut_free",
                                ],
                            },
                            "severity": {"type": "string", "enum": ["standard", "anaphylaxis"]},
                            "language": {"type": "string", "enum": ["en", "es"]},
                        },
                        "required": ["outlet_id", "allergens"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "browse_menu",
                    "description": (
                        "Browse and filter dishes by dietary preference (vegetarian, vegan, pescatarian, "
                        "halal, pork_free, allium_free, low_carb), course category, spice level, "
                        "kid_friendly, shareable, signature_only, alcohol_free, no_raw (pregnancy-safe), "
                        "max_price, calories, and sommelier pairings. Do NOT use for severe allergen checks."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "category": {
                                "type": "string",
                                "enum": ["starter", "raw_bar", "main", "side", "dessert"],
                            },
                            "dietary_preference": {
                                "type": "string",
                                "enum": [
                                    "vegetarian",
                                    "vegan",
                                    "pescatarian",
                                    "halal",
                                    "pork_free",
                                    "allium_free",
                                    "low_carb",
                                    "gluten_free",
                                    "dairy_free",
                                    "nut_free",
                                ],
                            },
                            "spice_level": {
                                "type": "string",
                                "enum": ["none", "mild", "medium", "spicy"],
                            },
                            "kid_friendly": {"type": "boolean"},
                            "shareable": {"type": "boolean"},
                            "signature_only": {"type": "boolean"},
                            "alcohol_free": {"type": "boolean"},
                            "no_raw": {"type": "boolean"},
                            "max_price": {"type": "number"},
                        },
                        "required": ["outlet_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_outlet_policy",
                    "description": (
                        "Get verified operating hours, local timezone, dress code, valet parking, "
                        "corkage fee, and Private Dining Room (PDR) capacity/minimums."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            }
                        },
                        "required": ["outlet_id"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "check_availability",
                    "description": (
                        "Check read-only table availability (does NOT book). Use for questions like "
                        "'Is 12 PM available?' or 'Why can't you book 10 PM?'."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "reservation_date": {
                                "type": "string",
                                "description": "ISO date YYYY-MM-DD",
                            },
                            "start_time": {
                                "type": "string",
                                "description": "24-hour HH:MM time as stated by guest",
                            },
                            "source_timezone": {
                                "type": "string",
                                "description": "Optional timezone stated by guest (e.g. EST, CST, PST)",
                            },
                            "party_size": {"type": "integer"},
                            "prefer_pdr": {"type": "boolean"},
                        },
                        "required": ["outlet_id", "reservation_date", "start_time", "party_size"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "create_reservation",
                    "description": (
                        "Book a table ONLY when the guest explicitly asks to book/reserve/confirm. "
                        "NEVER call for read-only questions like 'Did I make a reservation yet?'."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "guest_name": {"type": "string"},
                            "guest_contact": {"type": "string"},
                            "reservation_date": {
                                "type": "string",
                                "description": "ISO date YYYY-MM-DD",
                            },
                            "start_time": {
                                "type": "string",
                                "description": "24-hour HH:MM time",
                            },
                            "source_timezone": {
                                "type": "string",
                                "description": "Optional timezone stated by guest (e.g. EST, CST, PST)",
                            },
                            "party_size": {"type": "integer"},
                            "special_requests": {"type": "string"},
                            "prefer_pdr": {"type": "boolean"},
                        },
                        "required": ["outlet_id", "reservation_date", "start_time", "party_size"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "get_reservation",
                    "description": (
                        "Look up an existing reservation. Use for 'For what date did you book?' "
                        "or 'Did I make a reservation yet?'."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "confirmation_code": {"type": "string"},
                            "outlet_id": {"type": "string"},
                        },
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "modify_reservation",
                    "description": "Reschedule or change party size on an existing confirmed reservation.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "confirmation_code": {"type": "string"},
                            "new_date": {"type": "string"},
                            "new_time": {"type": "string"},
                            "new_party_size": {"type": "integer"},
                            "special_requests": {"type": "string"},
                        },
                        "required": ["confirmation_code"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "cancel_reservation",
                    "description": "Cancel an existing confirmed reservation.",
                    "parameters": {
                        "type": "object",
                        "properties": {"confirmation_code": {"type": "string"}},
                        "required": ["confirmation_code"],
                    },
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "request_host_callback",
                    "description": (
                        "Log a human host callback request. If guest has not provided a phone number "
                        "or email yet, leave guest_contact empty so the tool asks for it."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "outlet_id": {
                                "type": "string",
                                "enum": ["nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"],
                            },
                            "guest_name": {"type": "string"},
                            "guest_contact": {"type": "string"},
                            "reason": {"type": "string"},
                        },
                        "required": ["outlet_id", "reason"],
                    },
                },
            },
        ]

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
