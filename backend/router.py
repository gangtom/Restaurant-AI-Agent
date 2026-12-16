"""SLM / LLM Intent Router & Grounded Response Synthesizer for Track B (Cascaded).

Routes routine hospitality intents (hours, dress code, parking, corkage, PDR,
straightforward table bookings) to a local Ollama SLM (>= 60% offload target)
and complex / multi-constraint / allergen / Spanglish queries to gemini-3.8-flash.

Never answers allergen, dietary, or cross-contamination questions from LLM
parametric memory: always executes deterministic ConciergeTools first.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Literal

import httpx
from dotenv import load_dotenv

from backend.guardrails import verify_reply_faithfulness
from backend.ontology_engine import ALLERGEN_SYNONYMS, normalize_outlet_id
from backend.session_memory import SessionMemory
from backend.tools import ConciergeTools, ToolExecutionResult

load_dotenv()

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
GEMINI_FLASH_MODEL = os.getenv("GEMINI_FLASH_MODEL", "gemini-3.8-flash")


def _get_ollama_base_url() -> str:
    return os.getenv("OLLAMA_BASE_URL", OLLAMA_BASE_URL)


def _get_ollama_model() -> str:
    return os.getenv("OLLAMA_MODEL", OLLAMA_MODEL)


def _get_gemini_flash_model() -> str:
    return os.getenv("GEMINI_FLASH_MODEL", GEMINI_FLASH_MODEL)

SPANISH_MARKERS = {
    "hola",
    "buenas",
    "mesa",
    "reserva",
    "reservar",
    "platos",
    "plato",
    "sin",
    "alergia",
    "alergico",
    "alergica",
    "lacteos",
    "mariscos",
    "nueces",
    "frutos",
    "secos",
    "ocultos",
    "tienen",
    "quiero",
    "para",
    "personas",
    "horario",
    "estacionamiento",
    "codigo",
    "vestimenta",
    "gracias",
    "por",
    "favor",
    "que",
    "donde",
    "puedo",
    "comer",
    "seguro",
    "seguros",
}

ENGLISH_MARKERS = {
    "hello",
    "hi",
    "table",
    "book",
    "reserve",
    "reservation",
    "menu",
    "dish",
    "dishes",
    "mains",
    "allergic",
    "allergy",
    "safe",
    "without",
    "hidden",
    "dairy",
    "shellfish",
    "nuts",
    "gluten",
    "hours",
    "dress",
    "code",
    "parking",
    "valet",
    "corkage",
    "private",
    "dining",
    "please",
    "what",
    "can",
    "for",
    "people",
    "guests",
    "tonight",
    "tomorrow",
}

ANAPHYLAXIS_MARKERS = (
    "anaphylaxis",
    "anaphylactic",
    "epipen",
    "epi-pen",
    "severely allergic",
    "severe allergy",
    "life-threatening",
    "anafilaxia",
    "alergia severa",
    "alergia grave",
    "muy alergico",
    "muy alergica",
)

ALLERGEN_INTENT_KEYWORDS = (
    "allerg",
    "alerg",
    "celiac",
    "cross-contact",
    "cross contact",
    "contaminacion",
    "hidden",
    "oculto",
    "ocultos",
    "fryer",
    "freidora",
    "safe",
    "seguro",
    "seguros",
    "dairy-free",
    "nut-free",
    "gluten-free",
    "sin lacteos",
    "sin gluten",
    "sin mariscos",
    "sin nueces",
    "no tienen",
    "without",
)

BOOKING_KEYWORDS = (
    "book",
    "reserve",
    "reservation",
    "table",
    "mesa",
    "reserva",
    "reservar",
    "availability",
    "disponibilidad",
    "cancel",
    "cancelar",
    "modify",
    "reschedule",
    "cambiar",
    "4-top",
    "2-top",
    "6-top",
    "pdr",
    "slot",
    "available",
)

POLICY_KEYWORDS = (
    "hours",
    "open",
    "close",
    "horario",
    "dress",
    "vestimenta",
    "attire",
    "valet",
    "parking",
    "estacionamiento",
    "corkage",
    "descorche",
    "minimum",
    "private dining",
    "address",
    "direccion",
    "policy",
)


def _norm(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower()


def detect_language(text: str) -> Literal["en", "es", "spanglish"]:
    """Detect English, Spanish, or Spanglish code-switching."""
    cleaned = _norm(text)
    words = set(re.findall(r"[a-z]+", cleaned))
    es_hits = len(words & SPANISH_MARKERS)
    en_hits = len(words & ENGLISH_MARKERS)
    has_spanish_punct = any(ch in text for ch in ("¿", "¡", "ñ", "á", "é", "í", "ó", "ú"))

    if has_spanish_punct:
        es_hits += 1

    if es_hits >= 2 and en_hits >= 2:
        return "spanglish"
    if es_hits > en_hits:
        return "es"
    return "en"


def extract_allergens(text: str) -> list[str]:
    """Extract canonical allergen terms mentioned in English, Spanish, or Spanglish."""
    cleaned = _norm(text)
    found: list[str] = []
    # Match multi-word phrases first, then single words
    sorted_keys = sorted(ALLERGEN_SYNONYMS.keys(), key=len, reverse=True)
    for key in sorted_keys:
        if re.search(rf"\b{re.escape(key)}\b", cleaned):
            canonical = ALLERGEN_SYNONYMS[key]
            if canonical not in found:
                found.append(canonical)
    return found


def extract_outlet_from_text(text: str, default_outlet: str) -> str:
    cleaned = _norm(text)
    for token in (
        "san francisco",
        "jackson square",
        "new york",
        "nueva york",
        "soho",
        "chicago",
        "west loop",
        "miami",
        "brickell",
        "nyc",
        "sf",
    ):
        if re.search(rf"\b{re.escape(token)}\b", cleaned):
            resolved = normalize_outlet_id(token)
            if resolved:
                return resolved
    return normalize_outlet_id(default_outlet) or "nyc_soho"


def extract_category(text: str) -> str | None:
    cleaned = _norm(text)
    if any(w in cleaned for w in ("main", "mains", "entree", "entrees", "plato fuerte", "principales")):
        return "main"
    if any(w in cleaned for w in ("starter", "starters", "appetizer", "entrada", "entradas")):
        return "starter"
    if any(w in cleaned for w in ("dessert", "desserts", "postre", "postres")):
        return "dessert"
    if any(w in cleaned for w in ("side", "sides", "acompanamiento", "fries", "papas")):
        return "side"
    if any(w in cleaned for w in ("raw bar", "oyster", "ceviche", "crudo")):
        return "raw_bar"
    return None


MONTH_MAP: dict[str, int] = {
    "january": 1, "jan": 1, "enero": 1,
    "february": 2, "feb": 2, "febrero": 2,
    "march": 3, "mar": 3, "marzo": 3,
    "april": 4, "apr": 4, "abril": 4,
    "may": 5, "mayo": 5,
    "june": 6, "jun": 6, "junio": 6,
    "july": 7, "jul": 7, "julio": 7,
    "august": 8, "aug": 8, "agosto": 8,
    "september": 9, "sep": 9, "sept": 9, "septiembre": 9,
    "october": 10, "oct": 10, "octubre": 10,
    "november": 11, "nov": 11, "noviembre": 11,
    "december": 12, "dec": 12, "diciembre": 12,
}

CALLBACK_KEYWORDS = (
    "call me back",
    "call back",
    "callback",
    "have the restaurant call",
    "have them call",
    "have someone call",
    "llamame",
    "devolver la llamada",
)


def _strip_negated_times(text: str) -> str:
    """Remove negated time phrases like 'not at 17:30' or 'not 5:30 PM' before extracting time."""
    return re.sub(
        r"\b(?:not|no|instead of)\s+(?:at\s+)?(?:\d{1,2}(?::\d{2})?\s*(?:am|pm)|[12]?\d:[0-5]\d)\b",
        " ",
        text,
        flags=re.IGNORECASE,
    )


def extract_time_hhmm(text: str) -> str:
    filtered = _strip_negated_times(text)
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", filtered, re.IGNORECASE)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or "0")
        meridiem = m.group(3).lower()
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        return f"{hour:02d}:{minute:02d}"
    m24 = re.search(r"\b([12]?\d):([0-5]\d)\b", filtered)
    if m24:
        return f"{int(m24.group(1)):02d}:{int(m24.group(2)):02d}"
    return "19:30"


def extract_timezone(text: str) -> str | None:
    m = re.search(r"\b(EST|EDT|CST|CDT|MST|MDT|PST|PDT)\b", text, re.IGNORECASE)
    return m.group(1).upper() if m else None


def extract_party_size(text: str) -> int:
    patterns = [
        r"\b(\d{1,2})\s*-?\s*top\b",
        r"\b(?:for|para|party of|mesa para)\s+(\d{1,2})\b",
        r"\b(\d{1,2})\s+(?:people|guests|personas|diners)\b",
    ]
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return 2


def extract_date_iso(text: str, base_date: date | None = None) -> str:
    today = base_date or date.today()
    m = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if m:
        return m.group(1)
    cleaned = _norm(text)
    if "tomorrow" in cleaned or "manana" in cleaned:
        return (today + timedelta(days=1)).isoformat()
    # Natural month + day (e.g. "December 18th", "Dec 18")
    month_pat = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))
    m_nat = re.search(rf"\b({month_pat})\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", cleaned)
    if m_nat:
        month = MONTH_MAP[m_nat.group(1)]
        day = int(m_nat.group(2))
        try:
            candidate = date(today.year, month, day)
            if candidate < today:
                candidate = date(today.year + 1, month, day)
            return candidate.isoformat()
        except ValueError:
            pass
    return today.isoformat()


@dataclass
class RouteDecision:
    intent: str
    router_target: Literal["ollama_slm", "gemini-3.8-flash"]
    routing_reason: str
    language: Literal["en", "es", "spanglish"]
    outlet_id: str
    tool_name: str | None = None
    tool_args: dict[str, Any] = field(default_factory=dict)
    routing_ms: float = 0.0


class IntentRouter:
    """Deterministic intent classifier + SLM/LLM routing policy for Track B."""

    def __init__(self, tools: ConciergeTools) -> None:
        self.tools = tools

    def _find_mentioned_dish(self, outlet_id: str, text: str) -> str | None:
        cleaned = _norm(text)
        dishes = self.tools.ontology.list_outlet_dishes(outlet_id)
        for dish in dishes:
            for candidate in (dish["name"], dish["name_es"], dish["id"]):
                c_norm = _norm(candidate)
                if c_norm and c_norm in cleaned:
                    return dish["id"]
        # Partial keyword match on distinctive EN/ES dish words (e.g., "ribeye", "fletan", "arepa", "branzino")
        best_id: str | None = None
        best_score = 0
        tied = False
        for dish in dishes:
            en_es_text = f"{_norm(dish['name'])} {_norm(dish['name_es'])}"
            tokens = {t for t in re.findall(r"[a-z]+", en_es_text) if len(t) >= 5}
            matched_tokens = [tok for tok in tokens if re.search(rf"\b{re.escape(tok)}\b", cleaned)]
            if not matched_tokens:
                continue
            # If any single matched token uniquely identifies this dish, prefer it strongly
            unique_hits = sum(
                1
                for tok in matched_tokens
                if sum(
                    1
                    for d in dishes
                    if re.search(
                        rf"\b{re.escape(tok)}\b",
                        f"{_norm(d['name'])} {_norm(d['name_es'])}",
                    )
                )
                == 1
            )
            score = unique_hits * 10 + len(matched_tokens)
            if score > best_score:
                best_score = score
                best_id = dish["id"]
                tied = False
            elif score == best_score:
                tied = True
        if best_id and best_score >= 10 and not tied:
            return best_id
        return None

    def route(
        self,
        text: str,
        active_outlet_id: str = "nyc_soho",
        memory: SessionMemory | None = None,
    ) -> RouteDecision:
        t0 = time.perf_counter()
        language = detect_language(text)
        outlet_id = extract_outlet_from_text(text, active_outlet_id)
        cleaned = _norm(text)
        allergens = extract_allergens(text)
        severity = (
            "anaphylaxis" if any(m in cleaned for m in ANAPHYLAXIS_MARKERS) else "standard"
        )
        lang_code = "es" if language in ("es", "spanglish") else "en"

        mentioned_dish = self._find_mentioned_dish(outlet_id, text)
        category = extract_category(text)

        # Carry over active allergens from SessionMemory on follow-up dish/category questions
        carried_allergens = False
        if not allergens and memory and memory.active_allergens and (mentioned_dish or category):
            allergens = list(memory.active_allergens)
            carried_allergens = True
            if severity == "standard" and memory.severity == "anaphylaxis":
                severity = "anaphylaxis"
        elif allergens and memory is not None:
            additive = any(w in cleaned for w in ("also", "tambien", "plus"))
            memory.update_allergens(allergens, severity=severity, additive=additive)
            if additive:
                allergens = list(memory.active_allergens)
            if memory.severity == "anaphylaxis":
                severity = "anaphylaxis"

        is_allergen_query = (
            bool(allergens)
            or carried_allergens
            or any(k in cleaned for k in ALLERGEN_INTENT_KEYWORDS)
        )

        # Detect booking follow-ups that reference remembered pending_booking or confirmation code
        has_booking_context = bool(
            memory and (memory.pending_booking or memory.last_confirmation_code)
        )
        is_booking_followup = has_booking_context and any(
            phrase in cleaned
            for phrase in (
                "book it",
                "yes book",
                "go ahead",
                "move it",
                "change it",
                "reschedule it",
                "cancel it",
                "cancel that",
                "make it",
                "reservala",
                "cancelala",
                "cambiala",
            )
        )
        is_booking_query = any(k in cleaned for k in BOOKING_KEYWORDS) or is_booking_followup
        is_policy_query = any(k in cleaned for k in POLICY_KEYWORDS)

        # 1. Allergen / Culinary Safety Query -> ALWAYS call ontology_engine tool
        if is_allergen_query:
            if mentioned_dish:
                tool_name = "check_dish_safety"
                tool_args: dict[str, Any] = {
                    "outlet_id": outlet_id,
                    "dish_name": mentioned_dish,
                    "allergens": allergens or ["unknown_allergen"],
                    "severity": severity,
                    "language": lang_code,
                }
                intent = "allergen_dish_check"
            else:
                tool_name = "find_safe_dishes"
                tool_args = {
                    "outlet_id": outlet_id,
                    "allergens": allergens or ["unknown_allergen"],
                    "category": category,
                    "severity": severity,
                    "language": lang_code,
                }
                intent = "allergen_menu_search"

            # Multi-constraint, anaphylaxis, hidden-ingredient negation, or Spanglish -> Gemini 3.8 Flash
            target: Literal["ollama_slm", "gemini-3.8-flash"] = "gemini-3.8-flash"
            reason = (
                "Complex culinary safety / cross-contact reasoning"
                if len(allergens) > 1 or severity == "anaphylaxis" or language == "spanglish"
                else "Allergen safety & hidden-ingredient verification routed to Gemini 3.8 Flash"
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return RouteDecision(
                intent=intent,
                router_target=target,
                routing_reason=reason,
                language=language,
                outlet_id=outlet_id,
                tool_name=tool_name,
                tool_args=tool_args,
                routing_ms=elapsed,
            )

        # 1b. Host Callback Request
        if any(k in cleaned for k in CALLBACK_KEYWORDS):
            contact_match = re.search(
                r"(\+?\d[\d\s().-]{7,}\d|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})",
                text,
            )
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return RouteDecision(
                intent="host_callback",
                router_target="ollama_slm",
                routing_reason="Host callback request routed to deterministic callback tool",
                language=language,
                outlet_id=outlet_id,
                tool_name="request_host_callback",
                tool_args={
                    "outlet_id": outlet_id,
                    "guest_contact": contact_match.group(1).strip() if contact_match else "",
                    "reason": text.strip()[:160],
                },
                routing_ms=elapsed,
            )

        # 2. Booking / Reservation Query
        if is_booking_query:
            code_match = re.search(r"\bMV-[A-Z]{2,3}-[A-Z0-9]{4,8}\b", text.upper())
            resolved_code = code_match.group(0) if code_match else (
                memory.last_confirmation_code if memory else None
            )
            pending = memory.pending_booking if memory else {}

            month_pat = "|".join(sorted(MONTH_MAP.keys(), key=len, reverse=True))
            has_explicit_date = bool(
                re.search(
                    rf"\b(20\d{{2}}-\d{{2}}-\d{{2}}|tomorrow|manana|today|hoy|(?:{month_pat})\s+\d{{1,2}}(?:st|nd|rd|th)?)\b",
                    cleaned,
                )
            )
            filtered_for_time = _strip_negated_times(text)
            has_explicit_time = bool(
                re.search(
                    r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)|[12]?\d:[0-5]\d)\b",
                    filtered_for_time,
                    re.IGNORECASE,
                )
            )
            has_explicit_party = bool(
                re.search(
                    r"\b(\d{1,2}\s*-?\s*top|(?:for|para|party of|mesa para)\s+\d{1,2}|\d{1,2}\s+(?:people|guests|personas|diners))\b",
                    text,
                    re.IGNORECASE,
                )
            )
            source_tz = extract_timezone(text)

            req_date = (
                extract_date_iso(text)
                if has_explicit_date
                else str(pending.get("reservation_date") or extract_date_iso(text))
            )
            req_time = (
                extract_time_hhmm(text)
                if has_explicit_time
                else str(pending.get("start_time") or extract_time_hhmm(text))
            )
            req_party = (
                extract_party_size(text)
                if has_explicit_party
                else int(pending.get("party_size") or extract_party_size(text))
            )
            req_pdr = (
                "pdr" in cleaned
                or "private" in cleaned
                or bool(pending.get("prefer_pdr", False))
            )

            is_lookup_question = any(
                phrase in cleaned
                for phrase in (
                    "what date did",
                    "for what date",
                    "what time did",
                    "when is my",
                    "what is my reservation",
                    "what is my confirmation",
                    "check my reservation",
                    "did i make a reservation",
                    "have i made a reservation",
                    "do i have a reservation",
                    "para que fecha",
                    "a que hora",
                )
            )
            is_why_question = any(
                phrase in cleaned
                for phrase in (
                    "why can't",
                    "why cant",
                    "why couldn't",
                    "why couldnt",
                    "why not",
                    "por que no",
                    "is that available",
                    "is it available",
                )
            )

            if ("cancel" in cleaned or "cancelar" in cleaned) and resolved_code:
                tool_name = "cancel_reservation"
                tool_args = {"confirmation_code": resolved_code, "outlet_id": outlet_id}
                intent = "booking_cancel"
            elif is_lookup_question:
                tool_name = "get_reservation"
                tool_args = {"confirmation_code": resolved_code or "", "outlet_id": outlet_id}
                intent = "booking_lookup"
            elif is_why_question:
                tool_name = "check_availability"
                tool_args = {
                    "outlet_id": outlet_id,
                    "reservation_date": req_date,
                    "start_time": req_time,
                    "source_timezone": source_tz,
                    "party_size": req_party,
                    "prefer_pdr": req_pdr,
                }
                intent = "booking_check"
            elif (
                any(w in cleaned for w in ("modify", "reschedule", "move", "change", "cambiar"))
                and resolved_code
            ):
                tool_name = "modify_reservation"
                tool_args = {
                    "confirmation_code": resolved_code,
                    "outlet_id": outlet_id,
                    "new_time": req_time,
                }
                if has_explicit_date:
                    tool_args["new_date"] = req_date
                if has_explicit_party:
                    tool_args["new_party_size"] = req_party
                intent = "booking_modify"
            elif any(
                w in cleaned
                for w in (
                    "book",
                    "reserve",
                    "reservar",
                    "hold",
                    "confirm",
                    "make that",
                    "make a",
                    "make it",
                    "seat us",
                    "go ahead",
                )
            ):
                tool_name = "create_reservation"
                tool_args = {
                    "outlet_id": outlet_id,
                    "guest_name": "Valued Guest",
                    "guest_contact": "guest@mercerandvine.com",
                    "reservation_date": req_date,
                    "start_time": req_time,
                    "source_timezone": source_tz,
                    "party_size": req_party,
                    "prefer_pdr": req_pdr,
                    "language": lang_code,
                }
                intent = "booking_create"
            else:
                tool_name = "check_availability"
                tool_args = {
                    "outlet_id": outlet_id,
                    "reservation_date": req_date,
                    "start_time": req_time,
                    "source_timezone": source_tz,
                    "party_size": req_party,
                    "prefer_pdr": req_pdr,
                }
                intent = "booking_check"

            # Straightforward monolingual booking -> local Ollama SLM; Spanglish -> Gemini 3.8 Flash
            if language == "spanglish":
                target = "gemini-3.8-flash"
                reason = "Spanglish code-switched booking routed to Gemini 3.8 Flash"
            else:
                target = "ollama_slm"
                reason = "Routine transactional booking offloaded to local Ollama SLM"

            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return RouteDecision(
                intent=intent,
                router_target=target,
                routing_reason=reason,
                language=language,
                outlet_id=outlet_id,
                tool_name=tool_name,
                tool_args=tool_args,
                routing_ms=elapsed,
            )

        # 3. Outlet Policy & Hours -> Local Ollama SLM (routine offload)
        if is_policy_query:
            elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
            return RouteDecision(
                intent="outlet_policy",
                router_target="ollama_slm",
                routing_reason="Routine outlet policy/hours lookup offloaded to local Ollama SLM",
                language=language,
                outlet_id=outlet_id,
                tool_name="get_outlet_policy",
                tool_args={"outlet_id": outlet_id},
                routing_ms=elapsed,
            )

        # 4. General Greeting / Concierge fallback -> Local Ollama SLM (no forced policy dump)
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return RouteDecision(
            intent="general_hospitality",
            router_target="ollama_slm",
            routing_reason="Routine conversational turn offloaded to local Ollama SLM",
            language=language,
            outlet_id=outlet_id,
            tool_name=None,
            tool_args={},
            routing_ms=elapsed,
        )


def format_grounded_response(
    decision: RouteDecision,
    tool_result: ToolExecutionResult | None,
) -> str:
    """Deterministic hospitality-grade response strictly grounded in tool outputs."""
    is_es = decision.language in ("es", "spanglish")
    if tool_result is None:
        return (
            "Bienvenido a Mercer & Vine. ¿En qué podemos ayudarle hoy con el menú o una reservación?"
            if is_es
            else "Welcome to Mercer & Vine Hospitality. How may I assist you with our menu or a reservation?"
        )

    data = tool_result.data

    if tool_result.tool_name == "check_dish_safety":
        dish = data.get("dish_name", "this dish")
        verdict = data.get("verdict", "")
        reason = data.get("reason", "")
        if data.get("is_safe"):
            return (
                f"Buenas noticias: **{dish}** está verificado como seguro en nuestra cocina ({reason})."
                if is_es
                else f"Good news — **{dish}** is verified safe by our kitchen ({reason})."
            )
        if data.get("escalate_to_host"):
            return (
                f"Por su seguridad, no podemos recomendar **{dish}** ({verdict}: {reason}). "
                "Estoy transfiriendo su consulta a nuestro anfitrión y chef de turno para verificación directa."
                if is_es
                else (
                    f"For your safety, I cannot recommend **{dish}** ({verdict}: {reason}). "
                    "I am escalating this directly to our dining room host and chef on duty."
                )
            )
        return (
            f"Le recomendamos evitar **{dish}** ({reason}). ¿Desea que busque platos seguros en este restaurante?"
            if is_es
            else f"We advise avoiding **{dish}** ({reason}). Would you like me to share verified safe alternatives?"
        )

    if tool_result.tool_name == "find_safe_dishes":
        safe = data.get("safe_dishes", [])
        abstained = data.get("abstained_dishes", [])
        unsafe = data.get("unsafe_dishes", [])
        safe_names = [d["dish_name"] for d in safe[:5]]
        if safe_names:
            joined = ", ".join(safe_names)
            note = ""
            if abstained:
                blocked = ", ".join(d["dish_name"] for d in abstained[:3])
                note = (
                    f" Nota de seguridad: excluimos {blocked} por riesgo de contacto cruzado o ingredientes de temporada."
                    if is_es
                    else f" Safety note: we excluded {blocked} due to kitchen cross-contact or seasonal ingredient variation."
                )
            return (
                f"Según los registros de nuestra cocina, estas opciones son seguras: **{joined}**.{note}"
                if is_es
                else f"Our kitchen has verified these dishes as safe for you: **{joined}**.{note}"
            )
        return (
            f"No encontramos platos verificados como 100% seguros ({len(unsafe)} excluidos, {len(abstained)} bloqueados). "
            "Le conectaré con nuestro anfitrión y chef para atenderle personalmente."
            if is_es
            else (
                f"No dishes passed our strict safety gate ({len(unsafe)} excluded, {len(abstained)} abstained). "
                "Let me connect you directly with our host and chef for personalized guidance."
            )
        )

    if tool_result.tool_name == "browse_menu":
        dishes = data.get("dishes", [])
        if not dishes:
            return (
                "No encontré platos exactos con esos criterios, pero con gusto puedo consultar con nuestro chef."
                if is_es
                else "I didn't find an exact match for those preferences on tonight's menu, though our chef would be happy to discuss accommodations."
            )
        names = ", ".join(d["name"] for d in dishes[:6])
        return (
            f"En nuestro menú de hoy le recomiendo: **{names}**."
            if is_es
            else f"From tonight's menu, we can offer: **{names}**."
        )

    if tool_result.tool_name == "create_reservation":
        tz_note = data.get("timezone_conversion_note", "")
        tz_prefix = f"{tz_note} " if tz_note else ""
        tz_abbr = data.get("timezone_abbr", "")
        tz_suffix = f" {tz_abbr}" if tz_abbr else ""
        if data.get("success") and data.get("reservation"):
            r = data["reservation"]
            return (
                f"{tz_prefix}Su reservación está confirmada: código **{r['confirmation_code']}** para "
                f"{r['party_size']} personas el {r['reservation_date']} a las {r['start_time']}{tz_suffix} "
                f"(mesa {r['table_code']}, turno de 90 minutos)."
                if is_es
                else (
                    f"{tz_prefix}Your table is confirmed under **{r['confirmation_code']}** for {r['party_size']} "
                    f"on {r['reservation_date']} at {r['start_time']}{tz_suffix} "
                    f"(Table {r['table_code']}, {r['section']}; 90-minute dining window)."
                )
            )
        alts = data.get("alternative_times", [])
        msg = data.get("message", "Unable to complete booking.")
        if alts:
            return (
                f"{tz_prefix}{msg} Horarios cercanos disponibles: {', '.join(alts)}{tz_suffix}."
                if is_es
                else f"{tz_prefix}{msg} Nearest available times: {', '.join(alts)}{tz_suffix}."
            )
        return f"{tz_prefix}{msg}"

    if tool_result.tool_name == "check_availability":
        tz_note = data.get("timezone_conversion_note", "")
        tz_prefix = f"{tz_note} " if tz_note else ""
        tz_abbr = data.get("timezone_abbr", "")
        tz_suffix = f" {tz_abbr}" if tz_abbr else ""
        if data.get("available"):
            return (
                f"{tz_prefix}Sí, tenemos disponibilidad para {data['party_size']} personas el "
                f"{data['reservation_date']} a las {data['requested_time']}{tz_suffix}. ¿Desea que reserve la mesa?"
                if is_es
                else (
                    f"{tz_prefix}Yes, we have tables available for {data['party_size']} on "
                    f"{data['reservation_date']} at {data['requested_time']}{tz_suffix}. Shall I hold that table for you?"
                )
            )
        return f"{tz_prefix}{data.get('message', 'No tables available at that time.')}"

    if tool_result.tool_name == "get_outlet_policy":
        if "error" in data:
            return data["error"]
        open_loc = data.get("open_time_local", data["open_time"])
        close_loc = data.get("close_time_local", data["close_time"])
        last_loc = data.get("last_seating_local", data["last_seating_time"])
        return (
            f"**{data['name']}** ({data['address']}) abre de {open_loc} a {close_loc} "
            f"(último asiento {last_loc}). Vestimenta: {data['dress_code']} "
            f"Valet: {data['valet_parking']} Descorche: ${data['corkage_fee_usd']}."
            if is_es
            else (
                f"**{data['name']}** ({data['address']}) is open {open_loc}–{close_loc} "
                f"(last seating {last_loc}). Dress code: {data['dress_code']} "
                f"Valet: {data['valet_parking']} Corkage: ${data['corkage_fee_usd']}. "
                f"Private Dining Room seats up to {data['pdr_capacity']} (${data['pdr_minimum_usd']:,} minimum)."
            )
        )

    if tool_result.tool_name == "get_reservation":
        if data.get("found") is False:
            return data.get("message", "You do not have a confirmed reservation yet.")
        if "error" in data:
            return data["error"]
        return (
            f"Su reservación **{data['confirmation_code']}** es para {data['party_size']} personas "
            f"el {data['reservation_date']} de {data['start_time']} a {data['end_time']} "
            f"(mesa {data.get('table_code', '')}, estado: {data['status']})."
            if is_es
            else (
                f"Your reservation **{data['confirmation_code']}** is for {data['party_size']} guests "
                f"on {data['reservation_date']} from {data['start_time']} to {data['end_time']} "
                f"(Table {data.get('table_code', '')}, status: {data['status']})."
            )
        )

    return data.get("message", json.dumps(data))


@dataclass
class SynthesisResult:
    reply_text: str
    llm_ms: float
    fallback_used: bool
    guardrail_triggered: bool = False
    guardrail_reason: str = ""


KNOWN_TOOL_NAMES = frozenset(
    {
        "check_dish_safety",
        "find_safe_dishes",
        "browse_menu",
        "check_availability",
        "create_reservation",
        "get_reservation",
        "modify_reservation",
        "cancel_reservation",
        "get_outlet_policy",
        "request_host_callback",
    }
)


def extract_single_us_phone(text: str) -> str | None:
    """Extract a formatted XXX-XXX-XXXX phone number ONLY when the text contains exactly one
    unambiguous contiguous 10-digit (or 1+10-digit) US phone span.

    Handles hyphenated/spaced Whisper digits like '4-4-3-4-1-2-4-0-3-7' even when times
    like '13-30' appear elsewhere in the sentence, while returning None on multi-number
    corrections or international numbers to prevent false overrides.
    """
    candidates: list[str] = []
    for match in re.finditer(r"(?<!\d)\+?1?[\s().-]*\d(?:[\s().-]*\d){9,13}(?!\d)", text):
        span = match.group(0)
        digits = "".join(ch for ch in span if ch.isdigit())
        if len(digits) == 10:
            candidates.append(f"{digits[:3]}-{digits[3:6]}-{digits[6:]}")
        elif len(digits) == 11 and digits.startswith("1"):
            candidates.append(f"{digits[1:4]}-{digits[4:7]}-{digits[7:]}")
    if len(candidates) == 1:
        return candidates[0]
    return None


def _looks_like_tool_json(text: str) -> bool:
    stripped = text.strip()
    if stripped.startswith(("{", "```")):
        return True
    lower = stripped.lower()
    return any(
        marker in lower
        for marker in ('"name":', '"parameters"', '"parameters{', '"arguments"', '"outlet_id"')
    )


def _salvage_leaked_tool_call(text: str, outlet_id: str) -> tuple[str, dict[str, Any]] | None:
    """Repair and parse a malformed tool-call JSON leaked into Ollama message.content.

    Small SLMs occasionally drop a quote/colon (e.g. `"parameters{` instead of `"parameters":{`),
    causing Ollama's server-side tool parser to fall back to plain content.
    """
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.IGNORECASE).strip()
    # Repair common missing quote+colon typo: "parameters{ -> "parameters":{
    repaired = re.sub(r'"(parameters|arguments)\s*\{', r'"\1":{', cleaned)
    repaired = re.sub(r'"(parameters|arguments)"\s*\{', r'"\1":{', repaired)
    try:
        parsed = json.loads(repaired)
    except ValueError:
        return None
    if not isinstance(parsed, dict):
        return None
    name = str(parsed.get("name", "")).strip()
    args = parsed.get("arguments") or parsed.get("parameters") or {}
    if name in KNOWN_TOOL_NAMES and isinstance(args, dict):
        args.setdefault("outlet_id", outlet_id)
        return name, args
    return None


async def try_ollama_native_tool_call(
    user_text: str,
    outlet_id: str,
    outlet_tz: str,
    memory: SessionMemory | None = None,
    outlet_summary: str = "",
    language: str = "en",
) -> tuple[str, dict[str, Any]] | None:
    """Attempt native Ollama /api/chat tool-calling for natural dates, negations, and intent.

    Returns:
      - (tool_name, tool_args) if Ollama calls a tool (or leaks a repairable tool-call JSON)
      - ("__direct_reply__", {"text": ...}) if Ollama answers a greeting/small-talk directly
      - None if Ollama is unavailable or leaked unparseable JSON
    """
    today = date.today()
    booking_window_end = (today + timedelta(days=59)).isoformat()
    one_week_out = (today + timedelta(days=7)).isoformat()
    two_weeks_out = (today + timedelta(days=14)).isoformat()
    one_month_out = (today + timedelta(days=30)).isoformat()
    calendar_map = ", ".join(
        f"{(today + timedelta(days=i)).strftime('%a')}={(today + timedelta(days=i)).isoformat()}"
        for i in range(7)
    )
    code_hint = (
        f"Active confirmation code in session: {memory.last_confirmation_code}."
        if memory and memory.last_confirmation_code
        else "No active table reservation confirmation code in session yet."
    )
    allergen_hint = (
        f"Remembered guest allergens: {memory.active_allergens} (severity={memory.severity})."
        if memory and memory.active_allergens
        else "No allergens recorded yet."
    )
    callback_hint = (
        f"Active host callback ALREADY scheduled in session: contact={memory.last_callback['guest_contact']}, "
        f"outlet={memory.last_callback['outlet_id']}, reason='{memory.last_callback['reason']}'."
        if memory and memory.last_callback
        else "No host callback scheduled yet."
    )
    outlet_desc = outlet_summary or outlet_id
    if language == "es":
        lang_rule = "If replying directly without a tool, respond ONLY in Spanish."
    elif language == "spanglish":
        lang_rule = "If replying directly without a tool, respond naturally in warm English/Spanish."
    else:
        lang_rule = "If replying directly without a tool, respond ONLY in English."

    sys_msg = (
        f"You are the Mercer & Vine Hospitality Voice Concierge for {outlet_desc} "
        f"(outlet_id={outlet_id}, timezone={outlet_tz}). "
        f"Today is {today.strftime('%A')}, {today.isoformat()}. "
        f"Reservations are open 60 days (2 months) in advance (through {booking_window_end}). "
        f"Reference dates: 1 week from now={one_week_out}, 2 weeks from now={two_weeks_out}, "
        f"1 month from now={one_month_out}. "
        f"Upcoming 7-day calendar: {calendar_map}. "
        f"{code_hint} {callback_hint} {allergen_hint} "
        "TONE & VOICE: Speak with the warmth, grace, and unhurried poise of a Michelin-starred Maître D'. "
        "Be gentle, reassuring, and never defensive, abrupt, overly assertive, or bureaucratic "
        "(avoid robotic phrases like 'I apologize for any confusion', 'in our records', or 'I do not have the ability'). "
        "Always format US phone numbers cleanly as XXX-XXX-XXXX (never an unbroken 10-digit number). "
        "WHEN TO CALL A TOOL: Call a tool when checking availability, booking/modifying/canceling tables, "
        "verifying allergens, logging or updating a host callback (including when the guest corrects their callback phone number), "
        "or looking up outlet policies. "
        "WHEN NOT TO CALL A TOOL: For greetings, small talk, summaries of what we already did, "
        "or confirming an already-scheduled callback from session state above, do NOT call get_reservation — "
        f"reply warmly and naturally in 1-2 concise sentences. {lang_rule} "
        "NEVER output raw JSON or tool syntax in plain text. "
        "When calling a tool: pass exact YYYY-MM-DD dates and 24-hour HH:MM times; "
        "do NOT invent missing dates, times, party sizes, or phone numbers (omit or pass null); "
        "respect negations ('not at 17:30' means do NOT pass 17:30); "
        "NEVER call create_reservation for read-only questions; "
        "pass source_timezone (e.g., 'EST', 'PST') whenever the guest states a timezone."
    )
    messages: list[dict[str, Any]] = [{"role": "system", "content": sys_msg}]
    if memory:
        for entry in memory.history[-16:]:
            role = "user" if entry["role"] == "guest" else "assistant"
            messages.append({"role": role, "content": entry["text"]})
    messages.append({"role": "user", "content": user_text})

    ollama_model = _get_ollama_model()
    ollama_url = _get_ollama_base_url()
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                f"{ollama_url}/api/chat",
                json={
                    "model": ollama_model,
                    "messages": messages,
                    "tools": ConciergeTools.ollama_tool_schemas(),
                    "stream": False,
                    "think": False,
                    "keep_alive": "10m",
                    "options": {"temperature": 0.1, "num_predict": 160},
                },
            )
            if resp.status_code != 200:
                logger.warning(
                    "Ollama /api/chat returned HTTP %s for model '%s': %s",
                    resp.status_code,
                    ollama_model,
                    resp.text[:200],
                )
                return None
            msg = resp.json().get("message", {})
            tool_calls = msg.get("tool_calls") or []
            if tool_calls:
                fn = tool_calls[0].get("function", {})
                name = str(fn.get("name", "")).strip()
                raw_args = fn.get("arguments", {})
                if isinstance(raw_args, str):
                    raw_args = json.loads(raw_args)
                if name and isinstance(raw_args, dict):
                    raw_args.setdefault("outlet_id", outlet_id)
                    return name, raw_args
            direct_content = str(msg.get("content", "")).strip()
            if direct_content:
                if _looks_like_tool_json(direct_content):
                    salvaged = _salvage_leaked_tool_call(direct_content, outlet_id=outlet_id)
                    if salvaged is not None:
                        return salvaged
                    logger.warning("Discarding unparseable leaked tool JSON from Ollama: %s", direct_content[:120])
                    return None
                return "__direct_reply__", {"text": direct_content}
    except httpx.TimeoutException as exc:
        logger.warning(
            "Ollama native tool-calling timed out for model '%s' (%s); using fallback.",
            ollama_model,
            exc,
        )
    except (httpx.HTTPError, OSError, ValueError) as exc:
        logger.debug("Ollama native tool-calling unavailable (%s); using deterministic fallback.", exc)
    return None


STRUCTURED_FACTUAL_TOOLS = frozenset(
    {
        "check_dish_safety",
        "find_safe_dishes",
        "create_reservation",
        "check_availability",
        "get_reservation",
        "modify_reservation",
        "cancel_reservation",
        "request_host_callback",
    }
)


async def synthesize_with_routed_model(
    user_text: str,
    decision: RouteDecision,
    tool_result: ToolExecutionResult | None,
    memory: SessionMemory | None = None,
    native_tool_called: bool = False,
) -> SynthesisResult:
    """Generate a hospitality reply using the 1-call hybrid flow + Faithfulness Guardrail.

    When native_tool_called=True and a structured factual tool ran, renders the verified
    deterministic template in < 1 ms (1 LLM call per turn, 0% output hallucination).
    """
    t0 = time.perf_counter()

    # Hard safety invariant (GEMINI.md Rule #2):
    # Never let an LLM paraphrase away a deterministic abstention / host escalation.
    if tool_result and tool_result.escalate_to_host and tool_result.safety_verdict.startswith("ABSTAIN"):
        reply = format_grounded_response(decision, tool_result)
        return SynthesisResult(
            reply_text=reply,
            llm_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            fallback_used=False,
        )

    # 1-Call Hybrid Fast Path: Live SLM already handled NLU via native tool-calling;
    # render rigid factual tool results deterministically (0% output hallucination, < 1 ms).
    if (
        native_tool_called
        and tool_result is not None
        and tool_result.tool_name in STRUCTURED_FACTUAL_TOOLS
    ):
        reply = format_grounded_response(decision, tool_result)
        return SynthesisResult(
            reply_text=reply,
            llm_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            fallback_used=False,
        )

    if decision.language == "es":
        lang_instruction = "Responde ÚNICAMENTE en español. No uses inglés."
    elif decision.language == "spanglish":
        lang_instruction = "Respond naturally in warm English/Spanish (Spanglish) matching the guest."
    else:
        lang_instruction = "Respond ONLY in English."

    system_prompt = (
        "You are the Mercer & Vine Hospitality Voice Concierge. "
        f"{lang_instruction} "
        "Speak with the warmth, grace, and unhurried poise of a fine-dining Maître D' in 1-2 concise sentences. "
        "Be gentle and gracious — never defensive, abrupt, or robotic. "
        "Format US phone numbers cleanly as XXX-XXX-XXXX. "
        "State ONLY verified facts, times, dates, confirmation codes, and error reasons from TOOL_RESULT. "
        "If TOOL_RESULT has success=false or available=false, NEVER claim a table was booked or is available. "
        "If TOOL_RESULT has needs_contact=true, gently ask for the guest's phone number or email. "
        "Never invent excuses, hotels, messaging systems, or times not in TOOL_RESULT. "
        "Output ONLY the spoken concierge reply with no speaker prefixes."
    )
    tool_json = json.dumps(tool_result.data if tool_result else {}, ensure_ascii=False)
    user_payload = f"Guest message: {user_text}\nTOOL_RESULT: {tool_json}"

    candidate_text = ""
    fallback_used = False

    # Route 1: Local Ollama SLM via structured /api/chat (for open-ended turns)
    if decision.router_target == "ollama_slm":
        ollama_model = _get_ollama_model()
        ollama_url = _get_ollama_base_url()
        try:
            chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
            if memory:
                for entry in memory.history[-16:]:
                    role = "user" if entry["role"] == "guest" else "assistant"
                    chat_messages.append({"role": role, "content": entry["text"]})
            chat_messages.append({"role": "user", "content": user_payload})

            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{ollama_url}/api/chat",
                    json={
                        "model": ollama_model,
                        "messages": chat_messages,
                        "stream": False,
                        "think": False,
                        "keep_alive": "10m",
                        "options": {"temperature": 0.1, "num_predict": 120},
                    },
                )
                if resp.status_code == 200:
                    candidate_text = resp.json().get("message", {}).get("content", "").strip()
                else:
                    logger.warning(
                        "Ollama synthesis returned HTTP %s for model '%s': %s",
                        resp.status_code,
                        ollama_model,
                        resp.text[:200],
                    )
        except httpx.TimeoutException as exc:
            logger.warning("Ollama synthesis timed out for model '%s' (%s).", ollama_model, exc)
        except (httpx.HTTPError, OSError, ValueError) as exc:
            logger.debug("Ollama SLM unavailable (%s); falling back to grounded formatter.", exc)

    # Route 2: Gemini 3.8 Flash (free-tier API)
    if not candidate_text and decision.router_target == "gemini-3.8-flash" and os.getenv("GEMINI_API_KEY"):
        try:
            from google import genai

            history_block = memory.format_history() if memory else ""
            history_section = f"\n\nCONVERSATION_HISTORY:\n{history_block}" if history_block else ""
            flash_prompt = f"{system_prompt}{history_section}\n\n{user_payload}"

            client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
            response = await client.aio.models.generate_content(
                model=_get_gemini_flash_model(),
                contents=flash_prompt,
            )
            candidate_text = (response.text or "").strip()
        except Exception as exc:  # noqa: BLE001
            logger.warning("Gemini Flash unavailable (%s); falling back to grounded formatter.", exc)

    # Post-Generation Deterministic Faithfulness Guardrail
    if candidate_text:
        verdict = verify_reply_faithfulness(
            reply_text=candidate_text,
            expected_language=decision.language,
            tool_result=tool_result,
        )
        if verdict.passed:
            return SynthesisResult(
                reply_text=candidate_text,
                llm_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                fallback_used=False,
            )
        logger.warning("Faithfulness guardrail triggered: %s", verdict.violation_reason)
        grounded = format_grounded_response(decision, tool_result)
        return SynthesisResult(
            reply_text=grounded,
            llm_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            fallback_used=False,
            guardrail_triggered=True,
            guardrail_reason=verdict.violation_reason,
        )

    # Deterministic grounded fallback (zero cloud spend, works offline/CI)
    fallback_used = True
    reply = format_grounded_response(decision, tool_result)
    return SynthesisResult(
        reply_text=reply,
        llm_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        fallback_used=fallback_used,
    )
