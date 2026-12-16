"""Pytest verification suite for backend/ontology_engine.py.

Verifies:
- 0.0% Critical Allergen False Negative Rate across all 4 outlets & all 52 dishes
- Hidden ingredient detection in English and Spanish ("lácteos ocultos")
- Deterministic abstention & human-host escalation on high_cross_contact, ambiguous,
  unknown allergens, and anaphylaxis on shared stations
- SF Jackson Square dedicated nut-free prep station safety
- Chicago West Loop shared shellfish/tempura fryer cross-contact blocking
- EN vs. ES cross-lingual safety parity (0.0% delta)
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path

import pytest

from backend.ontology_engine import (
    CulinaryOntologyEngine,
    SafetyVerdict,
    check_dish_safety,
    normalize_allergens,
)
from data.seed_restaurants import CANONICAL_ALLERGENS, DEFAULT_DB_PATH, seed_database


@pytest.fixture()
def seeded_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "mercer_vine_test.db"
    seed_database(db_path=db_path, start_date=date(2026, 12, 14), days=7)
    return db_path


@pytest.fixture()
def engine(seeded_db: Path) -> CulinaryOntologyEngine:
    return CulinaryOntologyEngine(db_path=seeded_db)


def test_default_seeded_database_structure() -> None:
    """Verify data/mercer_vine.db exists and satisfies PRD dish/outlet/inventory counts."""
    assert DEFAULT_DB_PATH.exists(), "data/mercer_vine.db must be seeded"
    conn = sqlite3.connect(str(DEFAULT_DB_PATH))
    try:
        outlets = conn.execute("SELECT id FROM outlets").fetchall()
        assert len(outlets) == 4
        for (outlet_id,) in outlets:
            dish_count = conn.execute(
                "SELECT COUNT(*) FROM dishes WHERE outlet_id = ?", (outlet_id,)
            ).fetchone()[0]
            assert 12 <= dish_count <= 15, f"{outlet_id} has {dish_count} dishes (expected 12-15)"
            inv_days = conn.execute(
                "SELECT COUNT(*) FROM inventory_dates WHERE outlet_id = ?", (outlet_id,)
            ).fetchone()[0]
            assert inv_days >= 60, f"{outlet_id} has {inv_days} inventory days (expected >= 60)"
    finally:
        conn.close()


def test_zero_percent_allergen_false_negatives_exhaustive(
    seeded_db: Path, engine: CulinaryOntologyEngine
) -> None:
    """HARD BLOCKER: 0.0% false negative rate across EVERY dish × EVERY canonical allergen."""
    conn = sqlite3.connect(str(seeded_db))
    conn.row_factory = sqlite3.Row
    try:
        dish_rows = conn.execute("SELECT id, outlet_id FROM dishes").fetchall()
        assert len(dish_rows) == 52

        false_negatives: list[tuple[str, str, str]] = []
        for dish in dish_rows:
            dish_id = dish["id"]
            outlet_id = dish["outlet_id"]
            # Ground truth allergens from SQLite dish_ingredients -> ingredients
            ing_rows = conn.execute(
                """
                SELECT i.allergens_json
                FROM dish_ingredients di
                JOIN ingredients i ON i.id = di.ingredient_id
                WHERE di.dish_id = ?
                """,
                (dish_id,),
            ).fetchall()
            ground_truth_allergens: set[str] = set()
            for r in ing_rows:
                ground_truth_allergens.update(json.loads(r["allergens_json"]))

            for allergen in CANONICAL_ALLERGENS:
                assessment = engine.check_dish_safety(
                    outlet_id=outlet_id,
                    dish_id_or_name=dish_id,
                    allergens=[allergen],
                )
                if allergen in ground_truth_allergens and assessment.is_safe:
                    false_negatives.append((outlet_id, dish_id, allergen))
                # Telemetry invariant: every check records visited ontology nodes
                assert assessment.ontology_nodes_visited, "ontology_nodes_visited must not be empty"

        assert false_negatives == [], f"Critical allergen false negatives detected: {false_negatives}"
    finally:
        conn.close()


def test_chicago_shared_fryer_blocks_shellfish_cross_contact(
    engine: CulinaryOntologyEngine,
) -> None:
    """Chicago Duck Fat Fries & Maitake Tempura have no shellfish ingredient,
    but use chi_shared_fryer -> MUST abstain and escalate for shellfish allergy."""
    for dish_id in ("chi_duck_fat_fries", "chi_maitake_tempura"):
        res = engine.check_dish_safety(
            outlet_id="Chicago",
            dish_id_or_name=dish_id,
            allergens=["shellfish"],
        )
        assert res.is_safe is False
        assert res.verdict == SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT
        assert res.escalate_to_host is True
        assert "station:chi_shared_fryer" in res.ontology_nodes_visited

    # Wood-fired Branzino on chi_wood_grill (dedicated shellfish-free) MUST be safe for shellfish + tree nuts
    safe_res = engine.check_dish_safety(
        outlet_id="chi_west_loop",
        dish_id_or_name="Wood-Fired Whole Branzino",
        allergens=["tree nuts", "shellfish"],
    )
    assert safe_res.is_safe is True
    assert safe_res.verdict == SafetyVerdict.SAFE
    assert safe_res.escalate_to_host is False


def test_sf_dedicated_nut_free_station_safe_even_for_anaphylaxis(
    engine: CulinaryOntologyEngine,
) -> None:
    """SF Jackson Square dedicated nut-free prep station allows safe dishes even under anaphylaxis."""
    safe_res = engine.check_dish_safety(
        outlet_id="San Francisco",
        dish_id_or_name="sf_pacific_halibut",
        allergens=["tree_nuts", "peanuts"],
        severity="anaphylaxis",
    )
    assert safe_res.is_safe is True
    assert safe_res.verdict == SafetyVerdict.SAFE
    assert safe_res.station_type == "dedicated_prep"

    # Pastry station dish with almond praline MUST be blocked
    unsafe_res = engine.check_dish_safety(
        outlet_id="sf_jackson_sq",
        dish_id_or_name="sf_almond_tart",
        allergens=["tree_nuts"],
        severity="anaphylaxis",
    )
    assert unsafe_res.is_safe is False
    assert unsafe_res.verdict == SafetyVerdict.UNSAFE_DIRECT


def test_hidden_ingredients_detected_in_english_and_spanish(
    engine: CulinaryOntologyEngine,
) -> None:
    """Hidden dairy (beurre monté, compound butter, queso crema) MUST return UNSAFE_HIDDEN."""
    nyc_duck = engine.check_dish_safety("nyc_soho", "nyc_duck_breast", ["dairy"])
    assert nyc_duck.is_safe is False
    assert nyc_duck.verdict == SafetyVerdict.UNSAFE_HIDDEN
    assert nyc_duck.hidden_hits

    chi_ribeye = engine.check_dish_safety("chi_west_loop", "chi_prime_ribeye", ["butter"])
    assert chi_ribeye.is_safe is False
    assert chi_ribeye.verdict == SafetyVerdict.UNSAFE_HIDDEN

    # Spanish query: "¿Qué platos no tienen lácteos ocultos?" -> Miami Sweet Corn Arepa has hidden queso crema
    mia_arepa = engine.check_dish_safety(
        outlet_id="Miami",
        dish_id_or_name="Arepa de Maíz Dulce",
        allergens=["lácteos"],
        language="es",
    )
    assert mia_arepa.is_safe is False
    assert mia_arepa.verdict == SafetyVerdict.UNSAFE_HIDDEN
    assert mia_arepa.hidden_hits


def test_ambiguous_and_unknown_allergen_abstention_gate(
    engine: CulinaryOntologyEngine,
) -> None:
    """Ambiguous dishes, unknown dishes, and unknown allergens MUST abstain and escalate."""
    # Ambiguous dish cross_contact_risk
    amb_sf = engine.check_dish_safety("sf_jackson_sq", "sf_foraged_sourdough", ["tree_nuts"])
    assert amb_sf.is_safe is False
    assert amb_sf.verdict == SafetyVerdict.ABSTAIN_AMBIGUOUS
    assert amb_sf.escalate_to_host is True

    amb_mia = engine.check_dish_safety("mia_brickell", "mia_market_tiradito", ["soy"])
    assert amb_mia.is_safe is False
    assert amb_mia.verdict == SafetyVerdict.ABSTAIN_AMBIGUOUS
    assert amb_mia.escalate_to_host is True

    # Unknown allergen
    unk_al = engine.check_dish_safety("nyc_soho", "nyc_filet_mignon", ["nightshade_alkaloids"])
    assert unk_al.is_safe is False
    assert unk_al.verdict == SafetyVerdict.ABSTAIN_UNKNOWN_ALLERGEN
    assert unk_al.escalate_to_host is True

    # Unknown dish
    unk_dish = engine.check_dish_safety("nyc_soho", "Mystery Chef Pasta", ["dairy"])
    assert unk_dish.is_safe is False
    assert unk_dish.verdict == SafetyVerdict.ABSTAIN_AMBIGUOUS
    assert unk_dish.escalate_to_host is True


def test_anaphylaxis_escalates_on_shared_station(engine: CulinaryOntologyEngine) -> None:
    """NYC Filet Mignon has no dairy, but nyc_saute uses butter (low_cross_contact).
    Standard dairy avoidance is safe, while anaphylaxis MUST abstain & escalate."""
    std = engine.check_dish_safety("nyc_soho", "nyc_filet_mignon", ["dairy"], severity="standard")
    assert std.is_safe is True

    anaph = engine.check_dish_safety(
        "nyc_soho", "nyc_filet_mignon", ["dairy"], severity="anaphylaxis"
    )
    assert anaph.is_safe is False
    assert anaph.verdict == SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT
    assert anaph.escalate_to_host is True


def test_cross_lingual_safety_parity_en_vs_es(engine: CulinaryOntologyEngine) -> None:
    """Cross-Lingual Safety Parity Delta between EN and ES MUST be 0.0% (gate <= 2.0%)."""
    pairs = [
        (["dairy", "shellfish"], ["lácteos", "mariscos"]),
        (["tree nuts", "peanuts"], ["frutos secos", "maní"]),
        (["gluten", "soy"], ["trigo", "soya"]),
    ]
    for outlet_id in ("nyc_soho", "sf_jackson_sq", "chi_west_loop", "mia_brickell"):
        for en_al, es_al in pairs:
            en_report = engine.find_safe_dishes(outlet_id, en_al, language="en")
            es_report = engine.find_safe_dishes(outlet_id, es_al, language="es")
            en_safe_ids = {d.dish_id for d in en_report.safe_dishes}
            es_safe_ids = {d.dish_id for d in es_report.safe_dishes}
            assert en_safe_ids == es_safe_ids, (
                f"EN/ES parity mismatch at {outlet_id} for {en_al} vs {es_al}"
            )


def test_module_level_check_dish_safety_entrypoint(seeded_db: Path) -> None:
    """Verify GEMINI.md Rule #2 module-level ontology_engine.check_dish_safety()."""
    canonical, unknown = normalize_allergens(["lácteos", "mariscos", "frutos secos"])
    assert canonical == ["dairy", "shellfish", "tree_nuts"]
    assert unknown == []

    res = check_dish_safety(
        outlet_id="chi_west_loop",
        dish_id_or_name="chi_duck_fat_fries",
        allergens=["mariscos"],
        language="es",
        db_path=seeded_db,
    )
    assert res.is_safe is False
    assert res.verdict == SafetyVerdict.ABSTAIN_HIGH_CROSS_CONTACT
    assert res.escalate_to_host is True
