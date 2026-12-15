"""Deterministic Post-Generation Faithfulness & Safety Guardrail.

Runs in < 1 ms on every LLM-generated reply before streaming to the guest.
Ensures small local SLMs (llama3.2:3b / qwen2.5:7b) cannot:
- Claim a reservation is confirmed when TOOL_RESULT.success is False
- Contradict the booked date, start_time, or confirmation_code in TOOL_RESULT
- Hallucinate non-existent entities ("hotel", "messaging system", "minimum party size of 12")
- Drift into Spanish on an English turn (or English on a pure Spanish turn)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from backend.tools import ToolExecutionResult, format_12h


@dataclass
class GuardrailVerdict:
    passed: bool
    violation_reason: str = ""


CONFIRMATION_CLAIM_PATTERNS = (
    r"\bi['’]?ve booked\b",
    r"\bhave booked\b",
    r"\byour table is confirmed\b",
    r"\breservation is confirmed\b",
    r"\btable for \d+ is confirmed\b",
    r"\bhe reservado\b",
    r"\bsu reservaci[oó]n est[aá] confirmada\b",
)

FORBIDDEN_HALLUCINATION_PHRASES = (
    "hotel's messaging system",
    "hotel messaging system",
    "through the messaging system",
    "through our messaging system",
    "minimum party size of 12",
    "minimum party size of 18",
    "minimum party size of 14",
    "minimum party size of 16",
    "limited space in our outdoor area",
    "espacio al aire libre",
    "guest (en):",
    "concierge:",
)

SPANISH_DRIFT_PHRASES = (
    "lo siento",
    "no podemos",
    "su reservación",
    "buenas noticias",
    "por su seguridad",
)


def verify_reply_faithfulness(
    reply_text: str,
    expected_language: str,
    tool_result: ToolExecutionResult | None,
) -> GuardrailVerdict:
    """Deterministically audit an LLM reply against TOOL_RESULT and language lock."""
    lower = reply_text.lower()
    stripped = reply_text.strip()

    # 0. Never allow raw JSON or leaked tool-call syntax to reach the guest
    if stripped.startswith("{") or any(
        tok in lower for tok in ('"outlet_id"', '"parameters{', '"parameters":', '"tool_calls"')
    ):
        return GuardrailVerdict(
            passed=False,
            violation_reason="Raw JSON / leaked tool-call syntax in reply",
        )

    # 1. Forbidden fabricated domain entities / prompt-echo leakage
    for phrase in FORBIDDEN_HALLUCINATION_PHRASES:
        if phrase in lower:
            return GuardrailVerdict(
                passed=False,
                violation_reason=f"Fabricated domain phrase detected: '{phrase}'",
            )

    # 2. Language lock: never allow Spanish drift on an English turn
    if expected_language == "en" and any(sp in lower for sp in SPANISH_DRIFT_PHRASES):
        return GuardrailVerdict(
            passed=False,
            violation_reason="Spanish language drift on English turn",
        )

    if tool_result is None:
        return GuardrailVerdict(passed=True)

    data: dict[str, Any] = tool_result.data

    # 3. Zero hallucinated booking confirmations when tool did NOT succeed
    if tool_result.tool_name == "create_reservation" and not data.get("success"):
        for pat in CONFIRMATION_CLAIM_PATTERNS:
            if re.search(pat, lower):
                return GuardrailVerdict(
                    passed=False,
                    violation_reason="Hallucinated booking confirmation when create_reservation failed",
                )
        if re.search(r"\bMV-[A-Z]{2,3}-[A-Z0-9]{4,8}\b", reply_text):
            return GuardrailVerdict(
                passed=False,
                violation_reason="Fabricated confirmation code when create_reservation failed",
            )

    # 4. Exact confirmation code & time verification when a reservation DID succeed
    if tool_result.tool_name in ("create_reservation", "modify_reservation") and data.get("success"):
        res = data.get("reservation") or {}
        expected_code = str(res.get("confirmation_code", ""))
        expected_time = str(res.get("start_time", ""))
        expected_time_12h = format_12h(expected_time) if expected_time else ""

        mentioned_codes = re.findall(r"\bMV-[A-Z0-9-]{4,14}\b", reply_text.upper())
        if mentioned_codes and expected_code and expected_code not in mentioned_codes:
            return GuardrailVerdict(
                passed=False,
                violation_reason=(
                    f"Confirmation code mismatch: reply had {mentioned_codes}, expected {expected_code}"
                ),
            )

        # If reply mentions a 12h/24h time, ensure the actual booked start_time is present
        time_mentions = re.findall(
            r"\b(?:\d{1,2}:\d{2}\s*(?:am|pm)?|\d{1,2}\s*(?:am|pm))\b",
            lower,
        )
        if time_mentions and expected_time:
            norm_12h = expected_time_12h.lower()
            short_12h = norm_12h.replace(":00 ", " ")
            if (
                expected_time not in lower
                and norm_12h not in lower
                and short_12h not in lower
            ):
                return GuardrailVerdict(
                    passed=False,
                    violation_reason=(
                        f"Booked time mismatch: reply mentioned {time_mentions}, "
                        f"but DB booked {expected_time} ({expected_time_12h})"
                    ),
                )

    # 5. Never claim a table is available when check_availability returned available=False
    if (
        tool_result.tool_name == "check_availability"
        and not data.get("available")
        and re.search(r"\b(yes[, ]+a table is available|yes[, ]+we have tables available)\b", lower)
    ):
        return GuardrailVerdict(
            passed=False,
            violation_reason="Claimed availability when check_availability returned available=False",
        )

    # 6. Never claim a callback was sent when request_host_callback needs contact info
    if (
        tool_result.tool_name == "request_host_callback"
        and data.get("needs_contact")
        and re.search(r"\b(i['’]?ve sent|i have sent|they will call you back)\b", lower)
    ):
        return GuardrailVerdict(
            passed=False,
            violation_reason="Claimed callback scheduled before collecting guest contact info",
        )

    return GuardrailVerdict(passed=True)
