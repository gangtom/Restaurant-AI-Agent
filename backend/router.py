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

from backend.ontology_engine import ALLERGEN_SYNONYMS, normalize_outlet_id
from backend.session_memory import SessionMemory
from backend.tools import ConciergeTools, ToolExecutionResult

logger = logging.getLogger(__name__)

OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:3b")
GEMINI_FLASH_MODEL = os.getenv("GEMINI_FLASH_MODEL", "gemini-3.8-flash")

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


def extract_time_hhmm(text: str) -> str:
    # Match 7:30 PM, 7pm, 19:30, 8:00 pm
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.IGNORECASE)
    if m:
        hour = int(m.group(1))
        minute = int(m.group(2) or "0")
        meridiem = m.group(3).lower()
        if meridiem == "pm" and hour != 12:
            hour += 12
        elif meridiem == "am" and hour == 12:
            hour = 0
        return f"{hour:02d}:{minute:02d}"
    m24 = re.search(r"\b([12]?\d):([0-5]\d)\b", text)
    if m24:
        return f"{int(m24.group(1)):02d}:{int(m24.group(2)):02d}"
    return "19:30"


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

        # 2. Booking / Reservation Query
        if is_booking_query:
            code_match = re.search(r"\bMV-[A-Z]{2,3}-[A-Z0-9]{4,8}\b", text.upper())
            resolved_code = code_match.group(0) if code_match else (
                memory.last_confirmation_code if memory else None
            )
            pending = memory.pending_booking if memory else {}

            has_explicit_date = bool(
                re.search(r"\b(20\d{2}-\d{2}-\d{2}|tomorrow|manana|today|hoy)\b", cleaned)
            )
            has_explicit_time = bool(
                re.search(r"\b(\d{1,2}(?::\d{2})?\s*(?:am|pm)|[12]?\d:[0-5]\d)\b", text, re.IGNORECASE)
            )
            has_explicit_party = bool(
                re.search(
                    r"\b(\d{1,2}\s*-?\s*top|(?:for|para|party of|mesa para)\s+\d{1,2}|\d{1,2}\s+(?:people|guests|personas|diners))\b",
                    text,
                    re.IGNORECASE,
                )
            )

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
                    "para que fecha",
                    "a que hora",
                )
            )
            is_why_question = any(
                phrase in cleaned
                for phrase in ("why can't", "why cant", "why couldn't", "why couldnt", "why not", "por que no")
            )

            if ("cancel" in cleaned or "cancelar" in cleaned) and resolved_code:
                tool_name = "cancel_reservation"
                tool_args = {"confirmation_code": resolved_code, "outlet_id": outlet_id}
                intent = "booking_cancel"
            elif is_lookup_question and resolved_code:
                tool_name = "get_reservation"
                tool_args = {"confirmation_code": resolved_code, "outlet_id": outlet_id}
                intent = "booking_lookup"
            elif is_why_question:
                tool_name = "check_availability"
                tool_args = {
                    "outlet_id": outlet_id,
                    "reservation_date": req_date,
                    "start_time": req_time,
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

        # 4. General Greeting / Concierge fallback -> Local Ollama SLM
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        return RouteDecision(
            intent="general_hospitality",
            router_target="ollama_slm",
            routing_reason="Routine concierge greeting offloaded to local Ollama SLM",
            language=language,
            outlet_id=outlet_id,
            tool_name="get_outlet_policy",
            tool_args={"outlet_id": outlet_id},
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
                else f"Good news — **{dish}** is verified safe by our kitchen ontology ({reason})."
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
                    f" Nota de seguridad: bloqueamos {blocked} por riesgo de contacto cruzado o ingredientes ambiguos."
                    if is_es
                    else f" Safety note: we excluded {blocked} due to kitchen cross-contact or ambiguous risk."
                )
            return (
                f"Según nuestra ontología culinaria, estas opciones son seguras: **{joined}**.{note}"
                if is_es
                else f"Based on our kitchen ontology, these dishes are verified safe: **{joined}**.{note}"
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

    if tool_result.tool_name == "create_reservation":
        if data.get("success") and data.get("reservation"):
            r = data["reservation"]
            return (
                f"Su reservación está confirmada: código **{r['confirmation_code']}** para "
                f"{r['party_size']} personas el {r['reservation_date']} a las {r['start_time']} "
                f"(mesa {r['table_code']}, turno de 90 minutos)."
                if is_es
                else (
                    f"Your table is confirmed under **{r['confirmation_code']}** for {r['party_size']} "
                    f"on {r['reservation_date']} at {r['start_time']} "
                    f"(Table {r['table_code']}, {r['section']}; 90-minute dining window)."
                )
            )
        alts = data.get("alternative_times", [])
        msg = data.get("message", "Unable to complete booking.")
        if alts:
            return (
                f"{msg} Horarios cercanos disponibles: {', '.join(alts)}."
                if is_es
                else f"{msg} Nearest available times: {', '.join(alts)}."
            )
        return msg

    if tool_result.tool_name == "check_availability":
        if data.get("available"):
            return (
                f"Sí, tenemos disponibilidad para {data['party_size']} personas el "
                f"{data['reservation_date']} a las {data['requested_time']}. ¿Desea que reserve la mesa?"
                if is_es
                else (
                    f"Yes, we have tables available for {data['party_size']} on "
                    f"{data['reservation_date']} at {data['requested_time']}. Shall I hold that table for you?"
                )
            )
        return data.get("message", "No tables available at that time.")

    if tool_result.tool_name == "get_outlet_policy":
        if "error" in data:
            return data["error"]
        return (
            f"**{data['name']}** ({data['address']}) abre de {data['open_time']} a {data['close_time']} "
            f"(último asiento {data['last_seating_time']}). Vestimenta: {data['dress_code']} "
            f"Valet: {data['valet_parking']} Descorche: ${data['corkage_fee_usd']}."
            if is_es
            else (
                f"**{data['name']}** ({data['address']}) is open {data['open_time']}–{data['close_time']} "
                f"(last seating {data['last_seating_time']}). Dress code: {data['dress_code']} "
                f"Valet: {data['valet_parking']} Corkage: ${data['corkage_fee_usd']}. "
                f"PDR seats up to {data['pdr_capacity']} (${data['pdr_minimum_usd']:,} minimum)."
            )
        )

    if tool_result.tool_name == "get_reservation":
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


async def synthesize_with_routed_model(
    user_text: str,
    decision: RouteDecision,
    tool_result: ToolExecutionResult | None,
    memory: SessionMemory | None = None,
) -> tuple[str, float, bool]:
    """Generate a natural hospitality reply using the routed SLM/LLM, with grounded fallback.

    Returns:
        (reply_text, llm_ms, fallback_used)
    """
    t0 = time.perf_counter()

    # Hard safety invariant (GEMINI.md Rule #2):
    # Never let an LLM paraphrase away a deterministic abstention / host escalation.
    if tool_result and tool_result.escalate_to_host and tool_result.safety_verdict.startswith("ABSTAIN"):
        reply = format_grounded_response(decision, tool_result)
        return reply, round((time.perf_counter() - t0) * 1000.0, 2), False

    if decision.language == "es":
        lang_instruction = "Responde ÚNICAMENTE en español. No uses inglés."
    elif decision.language == "spanglish":
        lang_instruction = "Respond naturally in warm English/Spanish (Spanglish) matching the guest."
    else:
        lang_instruction = "Respond ONLY in English."

    system_prompt = (
        "You are the Mercer & Vine Hospitality Voice Concierge. "
        f"{lang_instruction} "
        "Reply warmly in 1-2 concise sentences. "
        "State ONLY verified facts, times, dates, confirmation codes, and error reasons from TOOL_RESULT. "
        "Never invent excuses (such as outdoor space), dishes, prices, or times not in TOOL_RESULT. "
        "Output ONLY the spoken concierge reply with no speaker prefixes."
    )
    tool_json = json.dumps(tool_result.data if tool_result else {}, ensure_ascii=False)
    user_payload = f"Guest message: {user_text}\nTOOL_RESULT: {tool_json}"

    # Route 1: Local Ollama SLM via structured /api/chat (prevents prompt-echo & language drift)
    if decision.router_target == "ollama_slm":
        try:
            chat_messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
            if memory:
                for entry in memory.history[-6:]:
                    role = "user" if entry["role"] == "guest" else "assistant"
                    chat_messages.append({"role": role, "content": entry["text"]})
            chat_messages.append({"role": "user", "content": user_payload})

            async with httpx.AsyncClient(timeout=4.0) as client:
                resp = await client.post(
                    f"{OLLAMA_BASE_URL}/api/chat",
                    json={
                        "model": OLLAMA_MODEL,
                        "messages": chat_messages,
                        "stream": False,
                        "options": {"temperature": 0.1},
                    },
                )
                if resp.status_code == 200:
                    text = resp.json().get("message", {}).get("content", "").strip()
                    if text:
                        return text, round((time.perf_counter() - t0) * 1000.0, 2), False
        except (httpx.HTTPError, OSError, ValueError) as exc:
            logger.debug("Ollama SLM unavailable (%s); falling back to grounded formatter.", exc)

    # Route 2: Gemini 3.8 Flash (free-tier API)
    if decision.router_target == "gemini-3.8-flash" and os.getenv("GEMINI_API_KEY"):
        try:
            from google import genai

            history_block = memory.format_history() if memory else ""
            history_section = f"\n\nCONVERSATION_HISTORY:\n{history_block}" if history_block else ""
            flash_prompt = f"{system_prompt}{history_section}\n\n{user_payload}"

            client = genai.Client(api_key=os.getenv("GEMINI_API_KEY"))
            response = await client.aio.models.generate_content(
                model=GEMINI_FLASH_MODEL,
                contents=flash_prompt,
            )
            text = (response.text or "").strip()
            if text:
                return text, round((time.perf_counter() - t0) * 1000.0, 2), False
        except (RuntimeError, OSError, ValueError) as exc:
            logger.debug("Gemini Flash unavailable (%s); falling back to grounded formatter.", exc)

    # Deterministic grounded fallback (zero cloud spend, works offline/CI)
    reply = format_grounded_response(decision, tool_result)
    return reply, round((time.perf_counter() - t0) * 1000.0, 2), True
