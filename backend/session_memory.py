"""Per-session multi-turn conversation memory for Mercer & Vine Voice Concierge.

Retains rolling transcript history, guest allergens/severity, pending booking
slots, and the latest reservation confirmation code across turns in a single
WebSocket session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MAX_HISTORY_TURNS = 12


@dataclass
class SessionMemory:
    """Lightweight state retained across turns within a WebSocket session."""

    last_outlet_id: str = "nyc_soho"
    history: list[dict[str, str]] = field(default_factory=list)
    active_allergens: list[str] = field(default_factory=list)
    severity: str = "standard"
    pending_booking: dict[str, Any] = field(default_factory=dict)
    last_confirmation_code: str | None = None
    last_callback: dict[str, str] | None = None

    def add_turn(self, user_text: str, assistant_text: str) -> None:
        if user_text.strip():
            self.history.append({"role": "guest", "text": user_text.strip()})
        if assistant_text.strip():
            self.history.append({"role": "concierge", "text": assistant_text.strip()})
        max_entries = MAX_HISTORY_TURNS * 2
        if len(self.history) > max_entries:
            self.history = self.history[-max_entries:]

    def format_history(self, max_turns: int = 8) -> str:
        if not self.history:
            return ""
        recent = self.history[-(max_turns * 2) :]
        return "\n".join(
            f"{entry['role'].upper()}: {entry['text']}" for entry in recent
        )

    def update_allergens(
        self,
        new_allergens: list[str],
        severity: str = "standard",
        additive: bool = False,
    ) -> None:
        if new_allergens:
            if additive:
                for al in new_allergens:
                    if al not in self.active_allergens:
                        self.active_allergens.append(al)
            else:
                self.active_allergens = list(new_allergens)
        if severity == "anaphylaxis":
            self.severity = "anaphylaxis"

    def update_from_tool_result(
        self,
        tool_name: str | None,
        tool_args: dict[str, Any],
        tool_data: dict[str, Any],
    ) -> None:
        if not tool_name:
            return
        if tool_args.get("outlet_id"):
            self.last_outlet_id = str(tool_args["outlet_id"])

        if tool_name in ("check_availability", "create_reservation"):
            for key in ("reservation_date", "start_time", "party_size", "prefer_pdr"):
                if key in tool_args and tool_args[key] is not None:
                    self.pending_booking[key] = tool_args[key]

        if tool_name in ("create_reservation", "modify_reservation"):
            res = tool_data.get("reservation")
            if isinstance(res, dict) and res.get("confirmation_code"):
                self.last_confirmation_code = str(res["confirmation_code"])
                self.pending_booking["reservation_date"] = res.get("reservation_date")
                self.pending_booking["start_time"] = res.get("start_time")
                self.pending_booking["party_size"] = res.get("party_size")

        if tool_name == "cancel_reservation" and tool_data.get("success"):
            self.last_confirmation_code = None

        if tool_name == "request_host_callback" and tool_data.get("success"):
            self.last_callback = {
                "outlet_id": str(tool_args.get("outlet_id") or self.last_outlet_id),
                "guest_contact": str(tool_data.get("guest_contact", "")),
                "reason": str(tool_data.get("reason", "")),
            }
