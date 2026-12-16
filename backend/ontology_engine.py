"""Culinary Ontology Engine for Mercer & Vine Hospitality.

Traverses a typed NetworkX DiGraph built from data/mercer_vine.db:
    Outlet -> KitchenStation -> Dish -> Ingredient -> Allergen
and enforces a deterministic zero-hallucination abstention gate for allergen,
hidden-ingredient, and kitchen cross-contact queries in English and Spanish.
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from enum import Enum
from pathlib import Path
from typing import Any, ClassVar

import networkx as nx
from pydantic import BaseModel, Field

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "mercer_vine.db"


class SafetyVerdict(str, Enum):
    SAFE = "SAFE"
    UNSAFE_DIRECT = "UNSAFE_DIRECT"
    UNSAFE_HIDDEN = "UNSAFE_HIDDEN"
    ABSTAIN_HIGH_CROSS_CONTACT = "ABSTAIN_HIGH_CROSS_CONTACT"
    ABSTAIN_AMBIGUOUS = "ABSTAIN_AMBIGUOUS"
    ABSTAIN_UNKNOWN_ALLERGEN = "ABSTAIN_UNKNOWN_ALLERGEN"


class SafetyAssessment(BaseModel):
    outlet_id: str
    dish_id: str | None = None
    dish_name: str
    station_id: str | None = None
    station_type: str | None = None
    requested_allergens: list[str] = Field(default_factory=list)
    severity: str = "standard"
    language: str = "en"
    verdict: SafetyVerdict
    is_safe: bool
    escalate_to_host: bool = False
    direct_hits: list[str] = Field(default_factory=list)
    hidden_hits: list[str] = Field(default_factory=list)
    cross_contact_hits: list[str] = Field(default_factory=list)
    unknown_allergens: list[str] = Field(default_factory=list)
    reason: str
    ontology_nodes_visited: list[str] = Field(default_factory=list)
    graph_paths: list[list[str]] = Field(default_factory=list)


class MenuSafetyReport(BaseModel):
    outlet_id: str
    requested_allergens: list[str]
    severity: str
    language: str
    safe_dishes: list[SafetyAssessment] = Field(default_factory=list)
    unsafe_dishes: list[SafetyAssessment] = Field(default_factory=list)
    abstained_dishes: list[SafetyAssessment] = Field(default_factory=list)
    escalate_to_host: bool = False
    ontology_nodes_visited: list[str] = Field(default_factory=list)


def _strip_accents(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in normalized if not unicodedata.combining(ch)).lower().strip()


# Multilingual EN / ES / Spanglish allergen synonym map -> canonical allergen key
ALLERGEN_SYNONYMS: dict[str, str] = {
    # Dairy
    "dairy": "dairy",
    "milk": "dairy",
    "butter": "dairy",
    "cheese": "dairy",
    "cream": "dairy",
    "lactose": "dairy",
    "lacteos": "dairy",
    "lacteo": "dairy",
    "leche": "dairy",
    "mantequilla": "dairy",
    "queso": "dairy",
    "crema": "dairy",
    # Shellfish
    "shellfish": "shellfish",
    "crustacean": "shellfish",
    "crustaceans": "shellfish",
    "shrimp": "shellfish",
    "prawns": "shellfish",
    "lobster": "shellfish",
    "oysters": "shellfish",
    "scallops": "shellfish",
    "octopus": "shellfish",
    "mariscos": "shellfish",
    "marisco": "shellfish",
    "camaron": "shellfish",
    "camarones": "shellfish",
    "langosta": "shellfish",
    "ostras": "shellfish",
    "pulpo": "shellfish",
    # Tree nuts
    "tree_nuts": "tree_nuts",
    "tree nuts": "tree_nuts",
    "tree nut": "tree_nuts",
    "nuts": "tree_nuts",
    "nut": "tree_nuts",
    "almond": "tree_nuts",
    "almonds": "tree_nuts",
    "hazelnut": "tree_nuts",
    "hazelnuts": "tree_nuts",
    "pistachio": "tree_nuts",
    "pistachios": "tree_nuts",
    "pecan": "tree_nuts",
    "pecans": "tree_nuts",
    "walnut": "tree_nuts",
    "walnuts": "tree_nuts",
    "frutos secos": "tree_nuts",
    "nueces": "tree_nuts",
    "nuez": "tree_nuts",
    "almendras": "tree_nuts",
    "almendra": "tree_nuts",
    "avellanas": "tree_nuts",
    "pistachos": "tree_nuts",
    # Peanuts
    "peanuts": "peanuts",
    "peanut": "peanuts",
    "mani": "peanuts",
    "cacahuate": "peanuts",
    "cacahuates": "peanuts",
    "cacahuete": "peanuts",
    "cacahuetes": "peanuts",
    # Gluten / Wheat
    "gluten": "gluten",
    "wheat": "gluten",
    "celiac": "gluten",
    "trigo": "gluten",
    "celiaco": "gluten",
    # Fish
    "fish": "fish",
    "finfish": "fish",
    "anchovy": "fish",
    "anchovies": "fish",
    "pescado": "fish",
    "anchoa": "fish",
    "anchoas": "fish",
    # Egg
    "egg": "egg",
    "eggs": "egg",
    "huevo": "egg",
    "huevos": "egg",
    # Soy
    "soy": "soy",
    "soya": "soy",
    "soja": "soy",
    "tamari": "soy",
    # Sesame
    "sesame": "sesame",
    "sesamo": "sesame",
    "ajonjoli": "sesame",
}

OUTLET_ALIASES: dict[str, str] = {
    "nyc_soho": "nyc_soho",
    "nyc": "nyc_soho",
    "new york": "nyc_soho",
    "soho": "nyc_soho",
    "nueva york": "nyc_soho",
    "sf_jackson_sq": "sf_jackson_sq",
    "sf": "sf_jackson_sq",
    "san francisco": "sf_jackson_sq",
    "jackson square": "sf_jackson_sq",
    "chi_west_loop": "chi_west_loop",
    "chi": "chi_west_loop",
    "chicago": "chi_west_loop",
    "west loop": "chi_west_loop",
    "mia_brickell": "mia_brickell",
    "mia": "mia_brickell",
    "miami": "mia_brickell",
    "brickell": "mia_brickell",
}


def normalize_outlet_id(outlet_ref: str) -> str | None:
    key = _strip_accents(outlet_ref)
    return OUTLET_ALIASES.get(key)


def normalize_allergens(raw_allergens: list[str]) -> tuple[list[str], list[str]]:
    """Map English/Spanish/Spanglish allergen names to canonical keys.

    Returns:
        (canonical_allergens, unknown_allergens)
    """
    canonical: list[str] = []
    unknown: list[str] = []
    for item in raw_allergens:
        cleaned = _strip_accents(item)
        if not cleaned:
            continue
        mapped = ALLERGEN_SYNONYMS.get(cleaned)
        if mapped:
            if mapped not in canonical:
                canonical.append(mapped)
        else:
            unknown.append(item)
    return canonical, unknown


class CulinaryOntologyEngine:
    """Typed NetworkX knowledge graph for deterministic culinary safety checks."""

    def __init__(self, db_path: Path | str = DEFAULT_DB_PATH) -> None:
        self.db_path = Path(db_path)
        self.graph: nx.DiGraph = nx.DiGraph()
        self._dish_lookup: dict[tuple[str, str], str] = {}
        self._load_graph()

    def _load_graph(self) -> None:
        if not self.db_path.exists():
            raise FileNotFoundError(
                f"Database not found at {self.db_path}. Run `python data/seed_restaurants.py` first."
            )
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        try:
            # Outlets
            for row in conn.execute("SELECT * FROM outlets"):
                node_id = f"outlet:{row['id']}"
                self.graph.add_node(node_id, node_type="outlet", **dict(row))

            # Kitchen Stations
            for row in conn.execute("SELECT * FROM kitchen_stations"):
                st_node = f"station:{row['id']}"
                out_node = f"outlet:{row['outlet_id']}"
                self.graph.add_node(st_node, node_type="kitchen_station", **dict(row))
                self.graph.add_edge(out_node, st_node, relation="HAS_STATION")

            # Station -> Allergen cross-contact rules
            for row in conn.execute("SELECT * FROM station_allergen_rules"):
                st_node = f"station:{row['station_id']}"
                al_node = f"allergen:{row['allergen']}"
                if al_node not in self.graph:
                    self.graph.add_node(al_node, node_type="allergen", name=row["allergen"])
                self.graph.add_edge(
                    st_node,
                    al_node,
                    relation="STATION_EXPOSURE",
                    risk_level=row["risk_level"],
                    notes=row["notes"],
                )

            # Ingredients -> Allergens
            for row in conn.execute("SELECT * FROM ingredients"):
                ing_node = f"ingredient:{row['id']}"
                allergens = json.loads(row["allergens_json"])
                self.graph.add_node(
                    ing_node,
                    node_type="ingredient",
                    id=row["id"],
                    name=row["name"],
                    name_es=row["name_es"],
                    allergens=allergens,
                )
                for allergen in allergens:
                    al_node = f"allergen:{allergen}"
                    if al_node not in self.graph:
                        self.graph.add_node(al_node, node_type="allergen", name=allergen)
                    self.graph.add_edge(ing_node, al_node, relation="HAS_ALLERGEN")

            # Dishes
            for row in conn.execute("SELECT * FROM dishes"):
                dish_node = f"dish:{row['id']}"
                st_node = f"station:{row['station_id']}"
                data = dict(row)
                data["dietary_tags"] = json.loads(data.pop("dietary_tags_json"))
                self.graph.add_node(dish_node, node_type="dish", **data)
                self.graph.add_edge(st_node, dish_node, relation="PREPARES")

                # Index by id, English name, and Spanish name
                outlet_id = row["outlet_id"]
                for alias in (row["id"], row["name"], row["name_es"]):
                    self._dish_lookup[(outlet_id, _strip_accents(alias))] = row["id"]

            # Dish -> Ingredient edges
            for row in conn.execute("SELECT * FROM dish_ingredients"):
                dish_node = f"dish:{row['dish_id']}"
                ing_node = f"ingredient:{row['ingredient_id']}"
                self.graph.add_edge(
                    dish_node,
                    ing_node,
                    relation="CONTAINS_INGREDIENT",
                    is_hidden=bool(row["is_hidden"]),
                    removable=bool(row["removable"]),
                    notes=row["notes"],
                )
        finally:
            conn.close()

    def _resolve_dish_id(self, outlet_id: str, dish_ref: str) -> str | None:
        key = _strip_accents(dish_ref)
        exact = self._dish_lookup.get((outlet_id, key))
        if exact:
            return exact
        # Substring fallback only when unambiguous (exactly 1 match)
        matches = {
            dish_id
            for (o_id, alias), dish_id in self._dish_lookup.items()
            if o_id == outlet_id and key and key in alias
        }
        if len(matches) == 1:
            return next(iter(matches))
        return None

    def _station_contains_allergen_in_other_dishes(self, station_node: str, allergen: str) -> bool:
        """Return True if any dish prepared at station_node contains allergen."""
        al_node = f"allergen:{allergen}"
        for _, dish_node, edge_data in self.graph.out_edges(station_node, data=True):
            if edge_data.get("relation") != "PREPARES":
                continue
            for _, ing_node, ing_edge in self.graph.out_edges(dish_node, data=True):
                if ing_edge.get("relation") != "CONTAINS_INGREDIENT":
                    continue
                if self.graph.has_edge(ing_node, al_node):
                    return True
        return False

    def check_dish_safety(
        self,
        outlet_id: str,
        dish_id_or_name: str,
        allergens: list[str],
        severity: str = "standard",
        language: str = "en",
    ) -> SafetyAssessment:
        """Deterministically evaluate dish safety via NetworkX graph traversal.

        Enforces GEMINI.md Rule #2:
        - Never guesses; abstains and escalates on unknown allergens, ambiguous risk,
          high cross-contact, or anaphylaxis on a shared station.
        """
        resolved_outlet = normalize_outlet_id(outlet_id) or outlet_id
        nodes_visited: list[str] = []
        paths: list[list[str]] = []

        outlet_node = f"outlet:{resolved_outlet}"
        if outlet_node not in self.graph:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_name=dish_id_or_name,
                requested_allergens=allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.ABSTAIN_AMBIGUOUS,
                is_safe=False,
                escalate_to_host=True,
                reason=f"Unknown outlet '{outlet_id}'. Escalating to human host for safety verification.",
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )
        nodes_visited.append(outlet_node)

        canonical_allergens, unknown_allergens = normalize_allergens(allergens)
        if unknown_allergens:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_name=dish_id_or_name,
                requested_allergens=canonical_allergens,
                unknown_allergens=unknown_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.ABSTAIN_UNKNOWN_ALLERGEN,
                is_safe=False,
                escalate_to_host=True,
                reason=(
                    f"Unrecognized allergen(s): {', '.join(unknown_allergens)}. "
                    "Abstaining and escalating to the chef/host."
                ),
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        dish_id = self._resolve_dish_id(resolved_outlet, dish_id_or_name)
        if not dish_id:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_name=dish_id_or_name,
                requested_allergens=canonical_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.ABSTAIN_AMBIGUOUS,
                is_safe=False,
                escalate_to_host=True,
                reason=(
                    f"Dish '{dish_id_or_name}' could not be uniquely resolved at {resolved_outlet}. "
                    "Escalating to human host."
                ),
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        dish_node = f"dish:{dish_id}"
        dish_data = self.graph.nodes[dish_node]
        station_id = dish_data["station_id"]
        station_node = f"station:{station_id}"
        station_data = self.graph.nodes[station_node]

        nodes_visited.extend([station_node, dish_node])

        display_name = dish_data["name_es"] if language.startswith("es") else dish_data["name"]

        direct_hits: list[str] = []
        hidden_hits: list[str] = []
        cross_contact_hits: list[str] = []
        ambiguous_reasons: list[str] = []

        # 1. Traverse Dish -> Ingredient -> Allergen
        for _, ing_node, ing_edge in self.graph.out_edges(dish_node, data=True):
            if ing_edge.get("relation") != "CONTAINS_INGREDIENT":
                continue
            nodes_visited.append(ing_node)
            ing_data = self.graph.nodes[ing_node]
            ing_label = ing_data["name_es"] if language.startswith("es") else ing_data["name"]
            is_hidden = bool(ing_edge.get("is_hidden"))

            for _, al_node, al_edge in self.graph.out_edges(ing_node, data=True):
                if al_edge.get("relation") != "HAS_ALLERGEN":
                    continue
                allergen_name = self.graph.nodes[al_node]["name"]
                if allergen_name in canonical_allergens:
                    if al_node not in nodes_visited:
                        nodes_visited.append(al_node)
                    paths.append([outlet_node, station_node, dish_node, ing_node, al_node])
                    hit_desc = f"{allergen_name} ({ing_label})"
                    if is_hidden:
                        hidden_hits.append(hit_desc)
                    else:
                        direct_hits.append(hit_desc)

        # Direct / hidden allergen matches are strictly unsafe (0% false negative gate)
        if hidden_hits:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_id=dish_id,
                dish_name=display_name,
                station_id=station_id,
                station_type=station_data["station_type"],
                requested_allergens=canonical_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.UNSAFE_HIDDEN,
                is_safe=False,
                escalate_to_host=severity == "anaphylaxis",
                direct_hits=direct_hits,
                hidden_hits=hidden_hits,
                reason=f"Contains hidden allergen(s): {', '.join(hidden_hits)}.",
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        if direct_hits:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_id=dish_id,
                dish_name=display_name,
                station_id=station_id,
                station_type=station_data["station_type"],
                requested_allergens=canonical_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.UNSAFE_DIRECT,
                is_safe=False,
                escalate_to_host=False,
                direct_hits=direct_hits,
                reason=f"Contains allergen(s): {', '.join(direct_hits)}.",
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        # 2. Check dish-level ambiguous/unknown risk
        dish_risk = dish_data.get("cross_contact_risk", "unknown")
        if dish_risk in ("ambiguous", "unknown"):
            ambiguous_reasons.append(f"Dish cross-contact risk is '{dish_risk}'.")

        # 3. Traverse KitchenStation -> Allergen cross-contact rules
        for allergen in canonical_allergens:
            al_node = f"allergen:{allergen}"
            if self.graph.has_edge(station_node, al_node):
                edge = self.graph.edges[station_node, al_node]
                risk_level = edge.get("risk_level", "unknown")
                if al_node not in nodes_visited:
                    nodes_visited.append(al_node)
                paths.append([outlet_node, station_node, al_node])

                if risk_level in ("ambiguous", "unknown"):
                    ambiguous_reasons.append(
                        f"Station '{station_data['name']}' has '{risk_level}' risk for {allergen}."
                    )
                elif risk_level == "high_cross_contact":
                    cross_contact_hits.append(
                        f"{allergen} via {station_data['name']} ({edge.get('notes', 'high_cross_contact')})"
                    )
                elif risk_level == "low_cross_contact" and severity == "anaphylaxis":
                    cross_contact_hits.append(
                        f"{allergen} anaphylaxis risk on shared station {station_data['name']}"
                    )
            elif severity == "anaphylaxis" and self._station_contains_allergen_in_other_dishes(
                station_node, allergen
            ):
                # Even without an explicit rule, check if any other dish on this non-dedicated station uses the allergen
                if al_node not in nodes_visited:
                    nodes_visited.append(al_node)
                paths.append([outlet_node, station_node, al_node])
                cross_contact_hits.append(
                    f"{allergen} present on shared station {station_data['name']} (anaphylaxis gate)"
                )

        if ambiguous_reasons:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_id=dish_id,
                dish_name=display_name,
                station_id=station_id,
                station_type=station_data["station_type"],
                requested_allergens=canonical_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.ABSTAIN_AMBIGUOUS,
                is_safe=False,
                escalate_to_host=True,
                reason=" ".join(ambiguous_reasons) + " Escalating to human host / chef.",
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        if cross_contact_hits:
            return SafetyAssessment(
                outlet_id=resolved_outlet,
                dish_id=dish_id,
                dish_name=display_name,
                station_id=station_id,
                station_type=station_data["station_type"],
                requested_allergens=canonical_allergens,
                severity=severity,
                language=language,
                verdict=SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT,
                is_safe=False,
                escalate_to_host=True,
                cross_contact_hits=cross_contact_hits,
                reason=(
                    f"Blocked due to kitchen cross-contact: {'; '.join(cross_contact_hits)}. "
                    "Escalating to human host."
                ),
                ontology_nodes_visited=nodes_visited,
                graph_paths=paths,
            )

        return SafetyAssessment(
            outlet_id=resolved_outlet,
            dish_id=dish_id,
            dish_name=display_name,
            station_id=station_id,
            station_type=station_data["station_type"],
            requested_allergens=canonical_allergens,
            severity=severity,
            language=language,
            verdict=SafetyVerdict.SAFE,
            is_safe=True,
            escalate_to_host=False,
            reason=(
                f"Verified safe at {station_data['name']} for allergens: "
                f"{', '.join(canonical_allergens) if canonical_allergens else 'none specified'}."
            ),
            ontology_nodes_visited=nodes_visited,
            graph_paths=paths,
        )

    _DIETARY_PREFERENCE_ALIASES: ClassVar[dict[str, str]] = {
        "vegetarian": "vegetarian",
        "vegetariano": "vegetarian",
        "vegetariana": "vegetarian",
        "veggie": "vegetarian",
        "meatless": "vegetarian",
        "vegan": "vegan",
        "vegano": "vegan",
        "vegana": "vegan",
        "plant-based": "vegan",
        "plant based": "vegan",
        "pescatarian": "pescatarian",
        "pescetarian": "pescatarian",
        "halal": "halal_friendly",
        "halal_friendly": "halal_friendly",
        "pork_free": "pork_free",
        "pork-free": "pork_free",
        "no pork": "pork_free",
        "allium_free": "allium_free",
        "allium-free": "allium_free",
        "jain": "allium_free",
        "low_carb": "low_carb",
        "low-carb": "low_carb",
        "keto": "low_carb",
        "gluten_free": "gluten_free",
        "gluten-free": "gluten_free",
        "dairy_free": "dairy_free",
        "dairy-free": "dairy_free",
        "nut_free": "nut_free",
        "nut-free": "nut_free",
    }

    @classmethod
    def normalize_dietary_preference(cls, pref: str | None) -> str | None:
        if not pref:
            return None
        key = _strip_accents(pref).strip().replace("_", " ")
        if key in cls._DIETARY_PREFERENCE_ALIASES:
            return cls._DIETARY_PREFERENCE_ALIASES[key]
        key_us = key.replace(" ", "_")
        return cls._DIETARY_PREFERENCE_ALIASES.get(key_us)

    def find_safe_dishes(
        self,
        outlet_id: str,
        allergens: list[str],
        category: str | None = None,
        severity: str = "standard",
        language: str = "en",
        dietary_preference: str | None = None,
    ) -> MenuSafetyReport:
        """Evaluate every available dish at an outlet against allergen & dietary constraints."""
        resolved_outlet = normalize_outlet_id(outlet_id) or outlet_id
        resolved_diet = self.normalize_dietary_preference(dietary_preference)

        # Gracefully peel off dietary preferences if an LLM passes "vegetarian"/"vegan"
        # in `allergens` or `category` (while still abstaining on genuine unknown allergens).
        filtered_allergens: list[str] = []
        for raw_al in allergens:
            as_diet = self.normalize_dietary_preference(raw_al)
            if as_diet and as_diet in ("vegetarian", "vegan", "pescatarian", "halal_friendly", "pork_free", "allium_free", "low_carb"):
                resolved_diet = resolved_diet or as_diet
            else:
                filtered_allergens.append(raw_al)

        resolved_category = category
        if category:
            cat_as_diet = self.normalize_dietary_preference(category)
            if cat_as_diet:
                resolved_diet = resolved_diet or cat_as_diet
                resolved_category = None

        canonical_allergens, unknown_allergens = normalize_allergens(filtered_allergens)

        report = MenuSafetyReport(
            outlet_id=resolved_outlet,
            requested_allergens=canonical_allergens,
            severity=severity,
            language=language,
        )

        if unknown_allergens:
            report.escalate_to_host = True
            return report

        outlet_node = f"outlet:{resolved_outlet}"
        if outlet_node not in self.graph:
            report.escalate_to_host = True
            return report

        visited_set: list[str] = []
        for _, station_node, st_edge in self.graph.out_edges(outlet_node, data=True):
            if st_edge.get("relation") != "HAS_STATION":
                continue
            for _, dish_node, dish_edge in self.graph.out_edges(station_node, data=True):
                if dish_edge.get("relation") != "PREPARES":
                    continue
                dish_data = self.graph.nodes[dish_node]
                if not dish_data.get("available", True):
                    continue
                if resolved_category and dish_data["category"] != resolved_category:
                    continue
                if resolved_diet and resolved_diet not in dish_data.get("dietary_tags", []):
                    continue

                assessment = self.check_dish_safety(
                    outlet_id=resolved_outlet,
                    dish_id_or_name=dish_data["id"],
                    allergens=filtered_allergens,
                    severity=severity,
                    language=language,
                )
                for n in assessment.ontology_nodes_visited:
                    if n not in visited_set:
                        visited_set.append(n)

                if assessment.is_safe:
                    report.safe_dishes.append(assessment)
                elif assessment.verdict in (
                    SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT,
                    SafetyVerdict.ABSTAIN_AMBIGUOUS,
                    SafetyVerdict.ABSTAIN_UNKNOWN_ALLERGEN,
                ):
                    report.abstained_dishes.append(assessment)
                else:
                    report.unsafe_dishes.append(assessment)

        report.ontology_nodes_visited = visited_set
        if not report.safe_dishes:
            report.escalate_to_host = True
        return report

    def browse_menu(
        self,
        outlet_id: str,
        category: str | None = None,
        dietary_preference: str | None = None,
        spice_level: str | None = None,
        kid_friendly: bool | None = None,
        shareable: bool | None = None,
        signature_only: bool | None = None,
        alcohol_free: bool | None = None,
        no_raw: bool | None = None,
        max_price: float | None = None,
    ) -> dict[str, Any]:
        """Filter dishes by dietary tags, spice level, kid-friendly, raw/alcohol safety, price & pairings."""
        resolved_outlet = normalize_outlet_id(outlet_id) or outlet_id
        resolved_diet = self.normalize_dietary_preference(dietary_preference)
        resolved_cat = category
        if category and self.normalize_dietary_preference(category):
            resolved_diet = resolved_diet or self.normalize_dietary_preference(category)
            resolved_cat = None

        outlet_node = f"outlet:{resolved_outlet}"
        if outlet_node not in self.graph:
            return {"outlet_id": resolved_outlet, "dishes": [], "count": 0, "ontology_nodes_visited": []}

        dishes_out: list[dict[str, Any]] = []
        nodes_visited: list[str] = [outlet_node]
        for _, station_node, st_edge in self.graph.out_edges(outlet_node, data=True):
            if st_edge.get("relation") != "HAS_STATION":
                continue
            for _, dish_node, dish_edge in self.graph.out_edges(station_node, data=True):
                if dish_edge.get("relation") != "PREPARES":
                    continue
                d = self.graph.nodes[dish_node]
                if not d.get("available", True):
                    continue
                if resolved_cat and d.get("category") != resolved_cat:
                    continue
                if resolved_diet and resolved_diet not in d.get("dietary_tags", []):
                    continue
                if spice_level and d.get("spice_level", "none") != spice_level.lower():
                    continue
                if kid_friendly is True and not d.get("is_kid_friendly"):
                    continue
                if shareable is True and not d.get("is_shareable"):
                    continue
                if signature_only is True and not d.get("is_signature"):
                    continue
                if alcohol_free is True and not d.get("alcohol_free", 1):
                    continue
                if no_raw is True and d.get("contains_raw"):
                    continue
                if max_price is not None and float(d.get("price_usd", 0)) > max_price:
                    continue

                nodes_visited.append(dish_node)
                dishes_out.append(
                    {
                        "dish_id": d["id"],
                        "name": d["name"],
                        "name_es": d.get("name_es", d["name"]),
                        "category": d["category"],
                        "price_usd": d["price_usd"],
                        "description": d["description"],
                        "dietary_tags": d.get("dietary_tags", []),
                        "spice_level": d.get("spice_level", "none"),
                        "is_kid_friendly": bool(d.get("is_kid_friendly", 0)),
                        "is_shareable": bool(d.get("is_shareable", 0)),
                        "is_signature": bool(d.get("is_signature", 0)),
                        "contains_raw": bool(d.get("contains_raw", 0)),
                        "alcohol_free": bool(d.get("alcohol_free", 1)),
                        "calories": d.get("calories", 450),
                        "flavor_profile": d.get("flavor_profile", "savory"),
                        "pairing_note": d.get("pairing_note", ""),
                    }
                )

        dishes_out.sort(key=lambda item: (item["category"], item["name"]))
        return {
            "outlet_id": resolved_outlet,
            "count": len(dishes_out),
            "dishes": dishes_out,
            "ontology_nodes_visited": nodes_visited,
        }

    def list_outlet_dishes(self, outlet_id: str) -> list[dict[str, Any]]:
        """Return all dish node dicts for a given outlet."""
        resolved_outlet = normalize_outlet_id(outlet_id) or outlet_id
        outlet_node = f"outlet:{resolved_outlet}"
        if outlet_node not in self.graph:
            return []
        result: list[dict[str, Any]] = []
        for _, station_node, st_edge in self.graph.out_edges(outlet_node, data=True):
            if st_edge.get("relation") != "HAS_STATION":
                continue
            for _, dish_node, dish_edge in self.graph.out_edges(station_node, data=True):
                if dish_edge.get("relation") != "PREPARES":
                    continue
                result.append(dict(self.graph.nodes[dish_node]))
        return result


_DEFAULT_ENGINE: CulinaryOntologyEngine | None = None


def get_default_engine(db_path: Path | str = DEFAULT_DB_PATH) -> CulinaryOntologyEngine:
    global _DEFAULT_ENGINE
    if _DEFAULT_ENGINE is None or _DEFAULT_ENGINE.db_path != Path(db_path):
        _DEFAULT_ENGINE = CulinaryOntologyEngine(db_path=db_path)
    return _DEFAULT_ENGINE


def check_dish_safety(
    outlet_id: str,
    dish_id_or_name: str,
    allergens: list[str],
    severity: str = "standard",
    language: str = "en",
    db_path: Path | str = DEFAULT_DB_PATH,
) -> SafetyAssessment:
    """Module-level entrypoint required by GEMINI.md Rule #2."""
    return get_default_engine(db_path=db_path).check_dish_safety(
        outlet_id=outlet_id,
        dish_id_or_name=dish_id_or_name,
        allergens=allergens,
        severity=severity,
        language=language,
    )
