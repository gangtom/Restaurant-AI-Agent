"""Seed grounded dataset for Mercer & Vine Hospitality into data/mercer_vine.db.

Creates all 4 flagship outlets (NYC SoHo, SF Jackson Square, Chicago West Loop,
Miami Brickell), 13 dishes per outlet (52 total), hidden ingredients, kitchen
station cross-contact rules, and 7 days of table inventory + baseline bookings.

Usage:
    python data/seed_restaurants.py
    python data/seed_restaurants.py --db-path data/mercer_vine.db --start-date 2026-12-14
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "mercer_vine.db"
TURN_TIME_MINUTES = 90

# Canonical allergen vocabulary used across the ontology
CANONICAL_ALLERGENS = (
    "dairy",
    "egg",
    "fish",
    "gluten",
    "peanuts",
    "sesame",
    "shellfish",
    "soy",
    "tree_nuts",
)


def hhmm_to_minutes(hhmm: str) -> int:
    hours, minutes = map(int, hhmm.split(":"))
    return hours * 60 + minutes


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

DROP TABLE IF EXISTS reservations;
DROP TABLE IF EXISTS inventory_dates;
DROP TABLE IF EXISTS tables;
DROP TABLE IF EXISTS dish_ingredients;
DROP TABLE IF EXISTS dishes;
DROP TABLE IF EXISTS ingredients;
DROP TABLE IF EXISTS station_allergen_rules;
DROP TABLE IF EXISTS kitchen_stations;
DROP TABLE IF EXISTS outlets;

CREATE TABLE outlets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    city TEXT NOT NULL,
    neighborhood TEXT NOT NULL,
    cuisine TEXT NOT NULL,
    address TEXT NOT NULL,
    phone TEXT NOT NULL,
    timezone TEXT NOT NULL,
    open_time TEXT NOT NULL,
    last_seating_time TEXT NOT NULL,
    close_time TEXT NOT NULL,
    turn_time_minutes INTEGER NOT NULL DEFAULT 90,
    dress_code TEXT NOT NULL,
    valet_parking TEXT NOT NULL,
    corkage_fee_usd INTEGER NOT NULL,
    pdr_capacity INTEGER NOT NULL DEFAULT 0,
    pdr_minimum_usd INTEGER NOT NULL DEFAULT 0,
    languages_supported TEXT NOT NULL,
    policy_notes TEXT NOT NULL
);

CREATE TABLE kitchen_stations (
    id TEXT PRIMARY KEY,
    outlet_id TEXT NOT NULL REFERENCES outlets(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    station_type TEXT NOT NULL,
    notes TEXT NOT NULL
);

CREATE TABLE station_allergen_rules (
    station_id TEXT NOT NULL REFERENCES kitchen_stations(id) ON DELETE CASCADE,
    allergen TEXT NOT NULL,
    risk_level TEXT NOT NULL CHECK (
        risk_level IN (
            'dedicated_free',
            'low_cross_contact',
            'high_cross_contact',
            'ambiguous',
            'unknown'
        )
    ),
    notes TEXT NOT NULL,
    PRIMARY KEY (station_id, allergen)
);

CREATE TABLE ingredients (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    name_es TEXT NOT NULL,
    allergens_json TEXT NOT NULL
);

CREATE TABLE dishes (
    id TEXT PRIMARY KEY,
    outlet_id TEXT NOT NULL REFERENCES outlets(id) ON DELETE CASCADE,
    station_id TEXT NOT NULL REFERENCES kitchen_stations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    name_es TEXT NOT NULL,
    category TEXT NOT NULL CHECK (
        category IN ('starter', 'raw_bar', 'main', 'side', 'dessert')
    ),
    price_usd REAL NOT NULL,
    description TEXT NOT NULL,
    description_es TEXT NOT NULL,
    dietary_tags_json TEXT NOT NULL,
    cross_contact_risk TEXT NOT NULL CHECK (
        cross_contact_risk IN (
            'none',
            'low_cross_contact',
            'high_cross_contact',
            'ambiguous',
            'unknown'
        )
    ),
    spice_level TEXT NOT NULL DEFAULT 'none' CHECK (
        spice_level IN ('none', 'mild', 'medium', 'spicy')
    ),
    is_kid_friendly INTEGER NOT NULL DEFAULT 0,
    is_shareable INTEGER NOT NULL DEFAULT 0,
    is_signature INTEGER NOT NULL DEFAULT 0,
    contains_raw INTEGER NOT NULL DEFAULT 0,
    alcohol_free INTEGER NOT NULL DEFAULT 1,
    calories INTEGER NOT NULL DEFAULT 480,
    flavor_profile TEXT NOT NULL DEFAULT 'savory',
    pairing_note TEXT NOT NULL DEFAULT '',
    available INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE dish_ingredients (
    dish_id TEXT NOT NULL REFERENCES dishes(id) ON DELETE CASCADE,
    ingredient_id TEXT NOT NULL REFERENCES ingredients(id) ON DELETE CASCADE,
    is_hidden INTEGER NOT NULL DEFAULT 0,
    removable INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (dish_id, ingredient_id)
);

CREATE TABLE tables (
    id TEXT PRIMARY KEY,
    outlet_id TEXT NOT NULL REFERENCES outlets(id) ON DELETE CASCADE,
    table_code TEXT NOT NULL,
    section TEXT NOT NULL,
    min_party_size INTEGER NOT NULL,
    max_party_size INTEGER NOT NULL,
    is_pdr INTEGER NOT NULL DEFAULT 0,
    UNIQUE (outlet_id, table_code)
);

CREATE TABLE inventory_dates (
    outlet_id TEXT NOT NULL REFERENCES outlets(id) ON DELETE CASCADE,
    service_date TEXT NOT NULL,
    is_open INTEGER NOT NULL DEFAULT 1,
    open_time TEXT NOT NULL,
    last_seating_time TEXT NOT NULL,
    close_time TEXT NOT NULL,
    PRIMARY KEY (outlet_id, service_date)
);

CREATE TABLE reservations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    confirmation_code TEXT NOT NULL UNIQUE,
    outlet_id TEXT NOT NULL REFERENCES outlets(id) ON DELETE CASCADE,
    table_id TEXT NOT NULL REFERENCES tables(id) ON DELETE CASCADE,
    guest_name TEXT NOT NULL,
    guest_contact TEXT NOT NULL,
    reservation_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    start_minutes INTEGER NOT NULL,
    end_minutes INTEGER NOT NULL,
    party_size INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'confirmed' CHECK (status IN ('confirmed', 'cancelled')),
    special_requests TEXT NOT NULL DEFAULT '',
    language TEXT NOT NULL DEFAULT 'en',
    created_at TEXT NOT NULL
);

CREATE INDEX idx_reservations_lookup
    ON reservations (outlet_id, reservation_date, table_id, status, start_minutes, end_minutes);
"""


OUTLETS: list[dict[str, Any]] = [
    {
        "id": "nyc_soho",
        "name": "Mercer & Vine — New York (SoHo)",
        "city": "New York",
        "neighborhood": "SoHo",
        "cuisine": "Contemporary American",
        "address": "142 Mercer Street, New York, NY 10012",
        "phone": "+1 (212) 555-0142",
        "timezone": "America/New_York",
        "open_time": "17:00",
        "last_seating_time": "21:30",
        "close_time": "23:00",
        "turn_time_minutes": 90,
        "dress_code": "Strict smart-elegant attire required; jackets encouraged, no athletic wear, shorts, or flip-flops.",
        "valet_parking": "Evening valet available on Mercer Street ($35); nearby garage on Greene Street.",
        "corkage_fee_usd": 65,
        "pdr_capacity": 18,
        "pdr_minimum_usd": 4500,
        "languages_supported": "en,es",
        "policy_notes": "15-minute grace period; cancellations within 24 hours incur a $50/guest fee. 18-seat Private Dining Room requires $4,500 food & beverage minimum.",
    },
    {
        "id": "sf_jackson_sq",
        "name": "Mercer & Vine — San Francisco (Jackson Square)",
        "city": "San Francisco",
        "neighborhood": "Jackson Square",
        "cuisine": "Coastal Californian Tasting & À La Carte",
        "address": "468 Jackson Street, San Francisco, CA 94111",
        "phone": "+1 (415) 555-0168",
        "timezone": "America/Los_Angeles",
        "open_time": "17:00",
        "last_seating_time": "21:30",
        "close_time": "23:00",
        "turn_time_minutes": 90,
        "dress_code": "Smart casual to cocktail attire.",
        "valet_parking": "Complimentary valet for tasting menu guests; $25 standard valet on Jackson Street.",
        "corkage_fee_usd": 55,
        "pdr_capacity": 12,
        "pdr_minimum_usd": 3200,
        "languages_supported": "en,es",
        "policy_notes": "Features a certified dedicated nut-free prep station for coastal mains and crudo. Pastry station handles tree nuts.",
    },
    {
        "id": "chi_west_loop",
        "name": "Mercer & Vine — Chicago (West Loop)",
        "city": "Chicago",
        "neighborhood": "West Loop",
        "cuisine": "Wood-Fired Steakhouse & Raw Bar",
        "address": "824 W Fulton Market, Chicago, IL 60607",
        "phone": "+1 (312) 555-0184",
        "timezone": "America/Chicago",
        "open_time": "17:00",
        "last_seating_time": "21:30",
        "close_time": "23:00",
        "turn_time_minutes": 90,
        "dress_code": "Upscale casual; collared shirts preferred, no sportswear.",
        "valet_parking": "Valet parking on Fulton Market ($22); validated garage 1 block east.",
        "corkage_fee_usd": 50,
        "pdr_capacity": 14,
        "pdr_minimum_usd": 3500,
        "languages_supported": "en,es",
        "policy_notes": "Fryer station is shared for shellfish and tempura (high shellfish and gluten cross-contact). Wood grill is maintained shellfish-free.",
    },
    {
        "id": "mia_brickell",
        "name": "Mercer & Vine — Miami (Brickell)",
        "city": "Miami",
        "neighborhood": "Brickell",
        "cuisine": "Latin-Inspired Coastal Fine Dining",
        "address": "901 Brickell Bay Drive, Miami, FL 33131",
        "phone": "+1 (305) 555-0191",
        "timezone": "America/New_York",
        "open_time": "17:00",
        "last_seating_time": "22:00",
        "close_time": "23:30",
        "turn_time_minutes": 90,
        "dress_code": "Resort elegant / cocktail chic; no beachwear.",
        "valet_parking": "Valet parking at Brickell Bay Drive porte-cochère ($28).",
        "corkage_fee_usd": 60,
        "pdr_capacity": 16,
        "pdr_minimum_usd": 4000,
        "languages_supported": "en,es",
        "policy_notes": "Bilingual English & Spanish hospitality team. Raw bar shares prep surfaces for shellfish and finfish ceviche.",
    },
]


KITCHEN_STATIONS: list[dict[str, Any]] = [
    # NYC SoHo
    {
        "id": "nyc_saute",
        "outlet_id": "nyc_soho",
        "name": "SoHo Sauté & Hearth",
        "station_type": "saute",
        "notes": "Main hot line using butter finishes and aged stocks.",
    },
    {
        "id": "nyc_garde_manger",
        "outlet_id": "nyc_soho",
        "name": "SoHo Garde Manger",
        "station_type": "garde_manger",
        "notes": "Cold starters and seasonal salads; occasional tree nut garnishes.",
    },
    {
        "id": "nyc_fryer",
        "outlet_id": "nyc_soho",
        "name": "SoHo Shared Fryer",
        "station_type": "shared_fryer",
        "notes": "Shared oil for gluten batters and shellfish arancini.",
    },
    {
        "id": "nyc_pastry",
        "outlet_id": "nyc_soho",
        "name": "SoHo Pastry Atelier",
        "station_type": "pastry",
        "notes": "Handles dairy, eggs, wheat flour, and tree nuts.",
    },
    # SF Jackson Square
    {
        "id": "sf_nut_free_prep",
        "outlet_id": "sf_jackson_sq",
        "name": "Jackson Square Dedicated Nut-Free Prep",
        "station_type": "dedicated_prep",
        "notes": "Certified isolated prep and cooking line free of tree nuts and peanuts.",
    },
    {
        "id": "sf_saute",
        "outlet_id": "sf_jackson_sq",
        "name": "Jackson Square Coastal Sauté",
        "station_type": "saute",
        "notes": "Coastal reductions, dashi broths, and butter emulsions.",
    },
    {
        "id": "sf_pastry",
        "outlet_id": "sf_jackson_sq",
        "name": "Jackson Square Pastry",
        "station_type": "pastry",
        "notes": "Artisanal desserts; active tree nuts, dairy, gluten, eggs.",
    },
    # Chicago West Loop
    {
        "id": "chi_wood_grill",
        "outlet_id": "chi_west_loop",
        "name": "West Loop Wood-Fired Grill",
        "station_type": "wood_grill",
        "notes": "Dedicated oak-and-hickory grill; kept free of shellfish and tree nuts.",
    },
    {
        "id": "chi_shared_fryer",
        "outlet_id": "chi_west_loop",
        "name": "West Loop Shared Shellfish/Tempura Fryer",
        "station_type": "shared_fryer",
        "notes": "Shared fryer used for jumbo prawns, calamari, and wheat tempura.",
    },
    {
        "id": "chi_raw_bar",
        "outlet_id": "chi_west_loop",
        "name": "West Loop Raw Bar",
        "station_type": "raw_bar",
        "notes": "Oysters, chilled lobster, and crudo on shared chilled marble.",
    },
    {
        "id": "chi_pastry",
        "outlet_id": "chi_west_loop",
        "name": "West Loop Pastry & Sides",
        "station_type": "pastry",
        "notes": "Steakhouse sides and desserts; dairy, gluten, egg, tree nuts.",
    },
    # Miami Brickell
    {
        "id": "mia_plancha",
        "outlet_id": "mia_brickell",
        "name": "Brickell Wood Plancha & Grill",
        "station_type": "wood_grill",
        "notes": "Latin wood-fired plancha; citrus mojos and olive oil finishes.",
    },
    {
        "id": "mia_raw_bar",
        "outlet_id": "mia_brickell",
        "name": "Brickell Ceviche & Crudo Bar",
        "station_type": "raw_bar",
        "notes": "Shared chilled prep for shrimp, lobster, and finfish ceviches.",
    },
    {
        "id": "mia_saute",
        "outlet_id": "mia_brickell",
        "name": "Brickell Braise & Sauté",
        "station_type": "saute",
        "notes": "Braised meats, plantain glazes, and arepa finishes.",
    },
    {
        "id": "mia_pastry",
        "outlet_id": "mia_brickell",
        "name": "Brickell Pastry",
        "station_type": "pastry",
        "notes": "Tropical desserts; dairy, eggs, coconut, tree nuts, gluten.",
    },
]


STATION_ALLERGEN_RULES: list[tuple[str, str, str, str]] = [
    # NYC SoHo
    ("nyc_saute", "dairy", "low_cross_contact", "Butter finished on hot line."),
    ("nyc_garde_manger", "tree_nuts", "low_cross_contact", "Toasted nuts plated on adjacent cold rail."),
    ("nyc_fryer", "shellfish", "high_cross_contact", "Shared fryer oil with lobster arancini."),
    ("nyc_fryer", "gluten", "high_cross_contact", "Shared fryer oil with wheat-battered items."),
    ("nyc_pastry", "tree_nuts", "high_cross_contact", "Hazelnuts and pistachios processed daily."),
    ("nyc_pastry", "dairy", "high_cross_contact", "Butter and cream used across all pastry benches."),
    ("nyc_pastry", "gluten", "high_cross_contact", "Airborne wheat flour in pastry atelier."),
    # SF Jackson Square
    ("sf_nut_free_prep", "tree_nuts", "dedicated_free", "Certified dedicated nut-free prep station."),
    ("sf_nut_free_prep", "peanuts", "dedicated_free", "Certified dedicated peanut-free prep station."),
    ("sf_saute", "dairy", "low_cross_contact", "Beurre monté used on sauté pans."),
    ("sf_saute", "fish", "low_cross_contact", "Bonito dashi stocks held on station."),
    ("sf_pastry", "tree_nuts", "high_cross_contact", "Almond and pistachio tarts baked on station."),
    ("sf_pastry", "gluten", "high_cross_contact", "Wheat pastry flour active on station."),
    # Chicago West Loop
    ("chi_wood_grill", "shellfish", "dedicated_free", "Wood grill kept strictly shellfish-free."),
    ("chi_wood_grill", "tree_nuts", "dedicated_free", "No tree nuts on wood grill station."),
    ("chi_wood_grill", "dairy", "low_cross_contact", "Compound butter plated on selected steaks."),
    ("chi_shared_fryer", "shellfish", "high_cross_contact", "Shared fryer for shellfish and tempura."),
    ("chi_shared_fryer", "gluten", "high_cross_contact", "Tempura wheat batter in shared fryer oil."),
    ("chi_raw_bar", "shellfish", "high_cross_contact", "Oysters, crab, and lobster shucked on shared marble."),
    ("chi_raw_bar", "fish", "high_cross_contact", "Finfish crudo sliced on raw bar."),
    ("chi_pastry", "dairy", "high_cross_contact", "Cream and butter in all desserts."),
    ("chi_pastry", "tree_nuts", "high_cross_contact", "Pecans and walnuts used in pastry."),
    # Miami Brickell
    ("mia_plancha", "tree_nuts", "dedicated_free", "Plancha line is free of tree nuts."),
    ("mia_plancha", "dairy", "low_cross_contact", "Occasional queso finishes on separate pans."),
    ("mia_raw_bar", "shellfish", "high_cross_contact", "Shrimp and lobster ceviches prepped on shared chilled line."),
    ("mia_raw_bar", "fish", "high_cross_contact", "Finfish crudo prepared continuously."),
    ("mia_saute", "soy", "low_cross_contact", "Soy-citrus reductions held on braise line."),
    ("mia_pastry", "tree_nuts", "high_cross_contact", "Almond and macadamia garnishes in pastry."),
    ("mia_pastry", "dairy", "high_cross_contact", "Tres leches and cream bases."),
]


INGREDIENTS: list[tuple[str, str, str, list[str]]] = [
    # (id, name_en, name_es, allergens)
    ("olive_oil", "Extra Virgin Olive Oil", "Aceite de oliva virgen extra", []),
    ("sea_salt", "Flaky Sea Salt", "Sal marina en escamas", []),
    ("citrus_juice", "Fresh Citrus Juice", "Jugo de cítricos frescos", []),
    ("herbs", "Garden Herbs", "Hierbas frescas", []),
    ("shallots", "Charred Shallots", "Chalotes asados", []),
    ("heirloom_tomato", "Heirloom Tomatoes", "Tomates heirloom", []),
    ("avocado", "Hass Avocado", "Aguacate Hass", []),
    ("yuca", "Crispy Yuca Root", "Yuca crujiente", []),
    ("plantain", "Sweet Plantain", "Plátano maduro", []),
    ("corn_masa", "Heirloom Corn Masa", "Masa de maíz", []),
    ("maitake", "Wild Maitake Mushrooms", "Hongos maitake silvestres", []),
    ("asparagus", "Charred Asparagus", "Espárragos a la brasa", []),
    ("fingerling_potato", "Fingerling Potatoes", "Papas fingerling", []),
    ("duck_fat", "Rendered Duck Fat", "Grasa de pato", []),
    ("duck_breast", "Dry-Aged Duck Breast", "Pechuga de pato madurada", []),
    ("prime_ribeye", "USDA Prime Dry-Aged Ribeye", "Ribeye Prime madurado", []),
    ("filet_mignon", "USDA Prime Filet Mignon", "Filet Mignon Prime", []),
    ("short_rib", "Braised Beef Short Rib", "Costilla de res braseada", []),
    ("beef_tenderloin", "Hand-Cut Beef Tenderloin", "Lomo de res picado a mano", []),
    ("chicken_jus", "Roasted Chicken Jus", "Jugo de pollo rostizado", []),
    ("halibut", "Wild Pacific Halibut", "Fletán salvaje del Pacífico", ["fish"]),
    ("branzino", "Mediterranean Branzino", "Lubina mediterránea", ["fish"]),
    ("king_salmon", "Wild King Salmon", "Salmón rey salvaje", ["fish"]),
    ("red_snapper", "Florida Red Snapper", "Pargo rojo de Florida", ["fish"]),
    ("cobia", "Local Cobia Fillet", "Filete de cobia local", ["fish"]),
    ("bluefin_tuna", "Bluefin Tuna", "Atún aleta azul", ["fish"]),
    ("oysters", "East & West Coast Oysters", "Ostras frescas", ["shellfish"]),
    ("jumbo_prawns", "Jumbo Gulf Prawns", "Camarones gigantes del Golfo", ["shellfish"]),
    ("maine_lobster", "Maine Lobster Tail", "Cola de langosta de Maine", ["shellfish"]),
    ("octopus", "Charred Spanish Octopus", "Pulpo español a la brasa", ["shellfish"]),
    ("sea_scallops", "Diver Sea Scallops", "Vieiras frescas", ["shellfish"]),
    ("beurre_monte", "Beurre Monté (Emulsified Butter)", "Beurre monté (mantequilla emulsionada)", ["dairy"]),
    ("compound_butter", "Bone Marrow Compound Butter", "Mantequilla compuesta de tuétano", ["dairy"]),
    ("parmesan", "Aged Parmigiano-Reggiano", "Queso Parmigiano-Reggiano", ["dairy"]),
    ("queso_crema", "Whipped Queso Crema", "Queso crema batido", ["dairy"]),
    ("heavy_cream", "Cultured Heavy Cream", "Crema espesa cultivada", ["dairy"]),
    ("condensed_milk", "Sweetened Condensed Milk", "Leche condensada", ["dairy"]),
    ("brioche", "Artisanal Brioche Bread", "Pan brioche artesanal", ["gluten", "dairy", "egg"]),
    ("wheat_tempura", "Wheat Tempura Batter", "Rebozado tempura de trigo", ["gluten"]),
    ("sourdough", "Artisanal Sourdough", "Pan de masa madre", ["gluten"]),
    ("pasta_semolina", "House Semolina Pasta", "Pasta artesanal de sémola", ["gluten", "egg"]),
    ("egg_yolk", "Cured Farm Egg Yolk", "Yema de huevo curada", ["egg"]),
    ("meringue", "Crisp Egg White Meringue", "Merengue de clara de huevo", ["egg"]),
    ("anchovy_emulsion", "White Anchovy Emulsion", "Emulsión de anchoa blanca", ["fish", "egg"]),
    ("worcestershire", "Aged Worcestershire Reduction", "Reducción de salsa inglesa", ["fish", "soy"]),
    ("dashi_broth", "Smoked Bonito Dashi Broth", "Caldo dashi de bonito ahumado", ["fish"]),
    ("soy_mojo_glaze", "Tamari-Soy Citrus Mojo Glaze", "Glaseado mojo de soya y cítricos", ["soy", "gluten"]),
    ("toasted_sesame", "Toasted Black Sesame Oil", "Aceite de sésamo negro tostado", ["sesame"]),
    ("pistachio_oil", "Cold-Pressed Pistachio Oil", "Aceite de pistacho prensado en frío", ["tree_nuts"]),
    ("roasted_hazelnuts", "Piedmont Roasted Hazelnuts", "Avellanas tostadas del Piamonte", ["tree_nuts"]),
    ("toasted_pecans", "Candied Texas Pecans", "Nueces pecanas caramelizadas", ["tree_nuts"]),
    ("almond_praline", "Roasted Almond Praline", "Praliné de almendras tostadas", ["tree_nuts"]),
    ("peanut_salsa_macha", "Smoky Peanut Salsa Macha", "Salsa macha ahumada de maní", ["peanuts", "sesame"]),
    ("dark_chocolate", "70% Single-Origin Dark Chocolate", "Chocolate amargo 70%", []),
    ("mango_sorbet", "Alphonso Mango Sorbet", "Sorbete de mango", []),
    ("truffle", "Black Périgord Truffle", "Trufa negra de Périgord", []),
    ("arborio_rice", "Carnaroli Risotto Rice", "Arroz Carnaroli", []),
]


# Dish tuple structure:
# dict with id, outlet_id, station_id, name, name_es, category, price_usd,
# description, description_es, dietary_tags, cross_contact_risk, ingredients: list[(ing_id, is_hidden, removable, notes)]
DISHES: list[dict[str, Any]] = [
    # ===================== NYC SOHO (13 dishes) =====================
    {
        "id": "nyc_truffle_brioche",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_pastry",
        "name": "Black Truffle Brioche",
        "name_es": "Brioche de Trufa Negra",
        "category": "starter",
        "price_usd": 22.0,
        "description": "Warm laminated brioche glazed with cultured butter and shaved Périgord truffle.",
        "description_es": "Brioche tibio laminado glaseado con mantequilla cultivada y trufa negra.",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "low_cross_contact",
        "ingredients": [
            ("brioche", 0, 0, ""),
            ("beurre_monte", 1, 0, "Hidden butter glaze brushed before serving."),
            ("truffle", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_beef_tartare",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_garde_manger",
        "name": "Hand-Cut Beef Tartare",
        "name_es": "Tartar de Res Cortado a Mano",
        "category": "starter",
        "price_usd": 28.0,
        "description": "Prime tenderloin with charred shallots, cured yolk, and house seasoning.",
        "description_es": "Lomo prime con chalotes asados, yema curada y aderezo de la casa.",
        "dietary_tags": ["dairy_free", "gluten_free"],
        "cross_contact_risk": "low_cross_contact",
        "ingredients": [
            ("beef_tenderloin", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("egg_yolk", 0, 1, ""),
            ("worcestershire", 1, 0, "Hidden Worcestershire reduction folded into dressing (fish, soy)."),
        ],
    },
    {
        "id": "nyc_heirloom_crudo",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_garde_manger",
        "name": "Heirloom Tomato & Avocado Salad",
        "name_es": "Ensalada de Tomate Heirloom y Aguacate",
        "category": "starter",
        "price_usd": 21.0,
        "description": "Peak-season tomatoes, Hass avocado, garden herbs, and cold-pressed finishing oil.",
        "description_es": "Tomates de temporada, aguacate Hass, hierbas frescas y aceite aromático.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free"],
        "cross_contact_risk": "low_cross_contact",
        "ingredients": [
            ("heirloom_tomato", 0, 0, ""),
            ("avocado", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("pistachio_oil", 1, 1, "Hidden cold-pressed pistachio oil drizzle (tree nuts)."),
        ],
    },
    {
        "id": "nyc_lobster_arancini",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_fryer",
        "name": "Maine Lobster Arancini",
        "name_es": "Arancini de Langosta de Maine",
        "category": "starter",
        "price_usd": 29.0,
        "description": "Crisp Carnaroli rice croquettes folded with Maine lobster and citrus aioli.",
        "description_es": "Croquetas crujientes de arroz Carnaroli con langosta de Maine y alioli cítrico.",
        "dietary_tags": [],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("maine_lobster", 0, 0, ""),
            ("arborio_rice", 0, 0, ""),
            ("parmesan", 1, 0, "Hidden Parmigiano-Reggiano folded into rice."),
            ("wheat_tempura", 0, 0, ""),
            ("egg_yolk", 1, 0, "Hidden egg yolk in citrus aioli."),
        ],
    },
    {
        "id": "nyc_duck_breast",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Dry-Aged Hudson Valley Duck Breast",
        "name_es": "Pechuga de Pato Madurada del Valle de Hudson",
        "category": "main",
        "price_usd": 49.0,
        "description": "Crisp-skinned duck breast with charred shallots and roasted jus.",
        "description_es": "Pechuga de pato crujiente con chalotes asados y jugo rostizado.",
        "dietary_tags": ["gluten_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("duck_breast", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("chicken_jus", 0, 0, ""),
            ("beurre_monte", 1, 0, "Hidden beurre monté mounted into jus (dairy)."),
        ],
    },
    {
        "id": "nyc_seared_halibut",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Pan-Seared Pacific Halibut",
        "name_es": "Fletán del Pacífico Sellado",
        "category": "main",
        "price_usd": 48.0,
        "description": "Wild halibut seared in extra virgin olive oil with charred asparagus and citrus.",
        "description_es": "Fletán salvaje sellado en aceite de oliva con espárragos y cítricos.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("halibut", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("asparagus", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_mushroom_risotto",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Wild Maitake & Black Truffle Risotto",
        "name_es": "Risotto de Hongos Maitake y Trufa Negra",
        "category": "main",
        "price_usd": 42.0,
        "description": "Slow-simmered Carnaroli rice with roasted maitake and shaved black truffle.",
        "description_es": "Arroz Carnaroli cocido lentamente con maitake asado y trufa negra.",
        "dietary_tags": ["vegetarian", "gluten_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("arborio_rice", 0, 0, ""),
            ("maitake", 0, 0, ""),
            ("truffle", 0, 0, ""),
            ("parmesan", 1, 0, "Hidden aged parmesan folded at finish (dairy)."),
            ("beurre_monte", 1, 0, "Hidden butter emulsion (dairy)."),
        ],
    },
    {
        "id": "nyc_filet_mignon",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Herb-Roasted Filet Mignon",
        "name_es": "Filet Mignon Rostizado con Hierbas",
        "category": "main",
        "price_usd": 58.0,
        "description": "8oz center-cut prime filet roasted with garden herbs and olive oil.",
        "description_es": "Filete prime de 8oz rostizado con hierbas frescas y aceite de oliva.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("filet_mignon", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_diver_scallops",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Caramelized Diver Sea Scallops",
        "name_es": "Vieiras Caramelizadas",
        "category": "main",
        "price_usd": 52.0,
        "description": "Pan-roasted scallops over silky parsnip cream and herb oil.",
        "description_es": "Vieiras doradas sobre crema sedosa y aceite de hierbas.",
        "dietary_tags": ["gluten_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("sea_scallops", 0, 0, ""),
            ("heavy_cream", 1, 0, "Hidden cultured cream in puree (dairy)."),
            ("herbs", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_semolina_tagliatelle",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "House Semolina Tagliatelle",
        "name_es": "Tagliatelle Artesanal de Sémola",
        "category": "main",
        "price_usd": 38.0,
        "description": "Hand-cut pasta tossed in roasted tomato and basil olive oil.",
        "description_es": "Pasta artesanal con tomate rostizado y aceite de oliva con albahaca.",
        "dietary_tags": ["vegetarian", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("pasta_semolina", 0, 0, ""),
            ("heirloom_tomato", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_charred_asparagus",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_saute",
        "name": "Charred Asparagus & Lemon",
        "name_es": "Espárragos a la Brasa con Limón",
        "category": "side",
        "price_usd": 17.0,
        "description": "Blistered green asparagus finished with flaky sea salt and fresh lemon.",
        "description_es": "Espárragos verdes asados con sal marina y limón fresco.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("asparagus", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "nyc_hazelnut_torte",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_pastry",
        "name": "Dark Chocolate & Piedmont Hazelnut Torte",
        "name_es": "Tarta de Chocolate Amargo y Avellanas",
        "category": "dessert",
        "price_usd": 19.0,
        "description": "Rich 70% dark chocolate ganache layered with roasted Piedmont hazelnuts.",
        "description_es": "Ganache de chocolate amargo 70% con avellanas tostadas del Piamonte.",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("dark_chocolate", 0, 0, ""),
            ("roasted_hazelnuts", 0, 0, ""),
            ("heavy_cream", 0, 0, ""),
            ("egg_yolk", 1, 0, "Hidden egg yolk in chocolate custard."),
        ],
    },
    {
        "id": "nyc_mango_sorbet",
        "outlet_id": "nyc_soho",
        "station_id": "nyc_garde_manger",
        "name": "Alphonso Mango & Citrus Sorbet",
        "name_es": "Sorbete de Mango Alphonso y Cítricos",
        "category": "dessert",
        "price_usd": 15.0,
        "description": "Chilled seasonal mango sorbet plated with fresh garden mint.",
        "description_es": "Sorbete frío de mango de temporada con menta fresca.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("mango_sorbet", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("herbs", 0, 0, ""),
        ],
    },
    # ===================== SF JACKSON SQUARE (13 dishes) =====================
    {
        "id": "sf_tomato_tartare",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Sonoma Heirloom Tomato Tartare",
        "name_es": "Tartar de Tomate Heirloom de Sonoma",
        "category": "starter",
        "price_usd": 22.0,
        "description": "Prepared on our dedicated nut-free line with avocado, herbs, and olive oil.",
        "description_es": "Preparado en nuestra estación libre de frutos secos con aguacate y hierbas.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("heirloom_tomato", 0, 0, ""),
            ("avocado", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "sf_bluefin_crudo",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Pacific Bluefin Tuna Crudo",
        "name_es": "Crudo de Atún Aleta Azul del Pacífico",
        "category": "raw_bar",
        "price_usd": 29.0,
        "description": "Line-caught bluefin dressed in Meyer lemon and cold-pressed olive oil on our nut-free line.",
        "description_es": "Atún aleta azul con limón Meyer y aceite de oliva en estación libre de frutos secos.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("bluefin_tuna", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "sf_coastal_oysters",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Tomales Bay Oysters",
        "name_es": "Ostras de Tomales Bay",
        "category": "raw_bar",
        "price_usd": 28.0,
        "description": "Half-dozen local oysters with charred shallot mignonette.",
        "description_es": "Media docena de ostras locales con mignonette de chalote.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("oysters", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    {
        "id": "sf_foraged_sourdough",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_saute",
        "name": "Foraged Seaweed & Rotating Artisanal Sourdough",
        "name_es": "Masa Madre Artesanal Rotativa con Algas",
        "category": "starter",
        "price_usd": 18.0,
        "description": "Daily rotating local bakery loaf with seasonal foraged butter (supplier allergens vary daily).",
        "description_es": "Pan artesanal rotativo diario con mantequilla de temporada (alérgenos de proveedor varían).",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "ambiguous",
        "ingredients": [
            ("sourdough", 0, 0, ""),
            ("beurre_monte", 1, 0, "Hidden cultured butter spread."),
        ],
    },
    {
        "id": "sf_pacific_halibut",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Olive-Oil Poached Pacific Halibut",
        "name_es": "Fletán del Pacífico Confitado en Aceite de Oliva",
        "category": "main",
        "price_usd": 51.0,
        "description": "Prepared on our dedicated nut-free station with blistered asparagus and citrus.",
        "description_es": "Preparado en estación dedicada libre de nueces con espárragos y cítricos.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("halibut", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("asparagus", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    {
        "id": "sf_king_salmon",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Wild King Salmon & Fingerling Potatoes",
        "name_es": "Salmón Rey Salvaje con Papas Fingerling",
        "category": "main",
        "price_usd": 49.0,
        "description": "Crisp-seared wild salmon on our dedicated nut-free line with herb oil.",
        "description_es": "Salmón salvaje sellado en estación libre de nueces con aceite de hierbas.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("king_salmon", 0, 0, ""),
            ("fingerling_potato", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
        ],
    },
    {
        "id": "sf_roasted_maitake",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Charred Wild Maitake & Heirloom Corn",
        "name_es": "Maitake Silvestre a la Brasa y Maíz",
        "category": "main",
        "price_usd": 36.0,
        "description": "Roasted coastal maitake prepared on our certified nut-free prep station.",
        "description_es": "Maitake rostizado preparado en estación certificada libre de frutos secos.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("maitake", 0, 0, ""),
            ("corn_masa", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
        ],
    },
    {
        "id": "sf_umami_risotto",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_saute",
        "name": "Coastal Mushroom & Seaweed Risotto",
        "name_es": "Risotto Costero de Hongos y Algas",
        "category": "main",
        "price_usd": 40.0,
        "description": "Creamy Carnaroli rice simmered in smoky coastal stock with roasted maitake.",
        "description_es": "Arroz Carnaroli cremoso cocido en caldo costero ahumado con maitake.",
        "dietary_tags": ["gluten_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("arborio_rice", 0, 0, ""),
            ("maitake", 0, 0, ""),
            ("dashi_broth", 1, 0, "Hidden smoked bonito dashi stock (fish)."),
            ("parmesan", 1, 0, "Hidden Parmigiano-Reggiano (dairy)."),
        ],
    },
    {
        "id": "sf_liberty_duck",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_saute",
        "name": "Sonoma Liberty Duck Breast",
        "name_es": "Pechuga de Pato Liberty de Sonoma",
        "category": "main",
        "price_usd": 52.0,
        "description": "Roasted duck breast glazed with black sesame and shallots.",
        "description_es": "Pechuga de pato rostizada con sésamo negro y chalotes.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("duck_breast", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("toasted_sesame", 1, 0, "Hidden toasted black sesame oil in glaze (sesame)."),
        ],
    },
    {
        "id": "sf_filet_herbs",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Marin Grass-Fed Filet Mignon",
        "name_es": "Filet Mignon de Pastura de Marin",
        "category": "main",
        "price_usd": 57.0,
        "description": "Seared filet on our dedicated nut-free station with rosemary olive oil.",
        "description_es": "Filete sellado en estación libre de frutos secos con aceite de romero.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("filet_mignon", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "sf_fingerlings",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "Crisp Herb Fingerling Potatoes",
        "name_es": "Papas Fingerling Crujientes con Hierbas",
        "category": "side",
        "price_usd": 16.0,
        "description": "Roasted in extra virgin olive oil with flaky sea salt on our nut-free line.",
        "description_es": "Rostizadas en aceite de oliva con sal marina en estación libre de nueces.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("fingerling_potato", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "sf_almond_tart",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_pastry",
        "name": "Meyer Lemon & Almond Praline Tart",
        "name_es": "Tarta de Limón Meyer y Praliné de Almendras",
        "category": "dessert",
        "price_usd": 18.0,
        "description": "Crisp pastry shell filled with Meyer lemon curd and roasted almond praline.",
        "description_es": "Masa crujiente con crema de limón Meyer y praliné de almendras.",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("almond_praline", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("egg_yolk", 0, 0, ""),
            ("beurre_monte", 0, 0, ""),
            ("sourdough", 0, 0, ""),
        ],
    },
    {
        "id": "sf_mango_sorbet",
        "outlet_id": "sf_jackson_sq",
        "station_id": "sf_nut_free_prep",
        "name": "California Citrus & Mango Sorbet",
        "name_es": "Sorbete de Cítricos y Mango de California",
        "category": "dessert",
        "price_usd": 15.0,
        "description": "Refreshing dairy-free, nut-free sorbet plated on our dedicated nut-free station.",
        "description_es": "Sorbete refrescante libre de lácteos y frutos secos.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("mango_sorbet", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    # ===================== CHICAGO WEST LOOP (13 dishes) =====================
    {
        "id": "chi_raw_oysters",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_raw_bar",
        "name": "Raw Bar East Coast Oysters",
        "name_es": "Ostras de la Costa Este",
        "category": "raw_bar",
        "price_usd": 27.0,
        "description": "Chilled half-dozen oysters served over crushed ice with shallot mignonette.",
        "description_es": "Media docena de ostras frescas sobre hielo con mignonette de chalote.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("oysters", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    {
        "id": "chi_jumbo_prawns",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_shared_fryer",
        "name": "Crispy Tempura Jumbo Gulf Prawns",
        "name_es": "Camarones Gigantes del Golfo en Tempura",
        "category": "starter",
        "price_usd": 31.0,
        "description": "Lightly battered Gulf prawns fried in our shared shellfish/tempura fryer.",
        "description_es": "Camarones del Golfo rebozados en nuestra freidora compartida de mariscos y tempura.",
        "dietary_tags": ["dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("jumbo_prawns", 0, 0, ""),
            ("wheat_tempura", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    {
        "id": "chi_maitake_tempura",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_shared_fryer",
        "name": "Crispy Maitake Tempura",
        "name_es": "Tempura Crujiente de Hongos Maitake",
        "category": "starter",
        "price_usd": 20.0,
        "description": "Wild maitake mushrooms fried in our shared shellfish/tempura fryer.",
        "description_es": "Hongos maitake fritos en nuestra freidora compartida de mariscos y tempura.",
        "dietary_tags": ["vegetarian", "dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("maitake", 0, 0, ""),
            ("wheat_tempura", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_steak_tartare",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_raw_bar",
        "name": "Prime Steakhouse Tartare",
        "name_es": "Tartar de Carne Prime",
        "category": "starter",
        "price_usd": 26.0,
        "description": "Hand-chopped tenderloin with charred shallots and cured farm egg yolk.",
        "description_es": "Lomo picado a mano con chalotes asados y yema de huevo curada.",
        "dietary_tags": ["dairy_free", "gluten_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("beef_tenderloin", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("egg_yolk", 0, 0, ""),
            ("anchovy_emulsion", 1, 0, "Hidden white anchovy emulsion (fish, egg)."),
        ],
    },
    {
        "id": "chi_prime_ribeye",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "45-Day Dry-Aged Prime Ribeye",
        "name_es": "Ribeye Prime Madurado 45 Días",
        "category": "main",
        "price_usd": 74.0,
        "description": "16oz bone-in ribeye seared over oak and hickory embers with roasted shallots.",
        "description_es": "Ribeye con hueso de 16oz a la brasa de roble con chalotes asados.",
        "dietary_tags": ["gluten_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("prime_ribeye", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("compound_butter", 1, 1, "Hidden bone marrow compound butter melted at rest (dairy)."),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_filet_mignon",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "Wood-Fired Prime Filet Mignon",
        "name_es": "Filet Mignon Prime a la Leña",
        "category": "main",
        "price_usd": 62.0,
        "description": "8oz center-cut prime filet grilled over white oak with flaky sea salt and olive oil.",
        "description_es": "Filet mignon de 8oz a la leña de roble con sal marina y aceite de oliva.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("filet_mignon", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_wood_branzino",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "Wood-Fired Whole Branzino",
        "name_es": "Lubina Entera a la Leña",
        "category": "main",
        "price_usd": 49.0,
        "description": "Charred over oak embers with Meyer lemon, herbs, and olive oil on our shellfish-free grill.",
        "description_es": "Asada sobre brasas de roble con limón, hierbas y aceite de oliva en parrilla libre de mariscos.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("branzino", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("herbs", 0, 0, ""),
        ],
    },
    {
        "id": "chi_wood_duck",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "Oak-Grilled Duck Breast",
        "name_es": "Pechuga de Pato a la Parrilla de Roble",
        "category": "main",
        "price_usd": 48.0,
        "description": "Wood-fired duck breast finished with roasted chicken jus and thyme.",
        "description_es": "Pechuga de pato a la leña con jugo rostizado y tomillo.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("duck_breast", 0, 0, ""),
            ("chicken_jus", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_lobster_tail",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_raw_bar",
        "name": "Chilled Maine Lobster Tail",
        "name_es": "Cola de Langosta de Maine Fría",
        "category": "raw_bar",
        "price_usd": 54.0,
        "description": "Poached Maine lobster served chilled with citrus and tarragon butter.",
        "description_es": "Langosta de Maine servida fría con cítricos y mantequilla de estragón.",
        "dietary_tags": ["gluten_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("maine_lobster", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("beurre_monte", 1, 1, "Hidden tarragon butter drizzle (dairy)."),
        ],
    },
    {
        "id": "chi_duck_fat_fries",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_shared_fryer",
        "name": "Hand-Cut Duck Fat Fries",
        "name_es": "Papas Fritas Cortadas a Mano en Grasa de Pato",
        "category": "side",
        "price_usd": 16.0,
        "description": "Crisp hand-cut potatoes fried in our shared West Loop fryer with rosemary salt.",
        "description_es": "Papas cortadas a mano fritas en nuestra freidora compartida con sal de romero.",
        "dietary_tags": ["dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("fingerling_potato", 0, 0, ""),
            ("duck_fat", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_wood_asparagus",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "Wood-Grilled Asparagus",
        "name_es": "Espárragos a la Leña",
        "category": "side",
        "price_usd": 17.0,
        "description": "Charred over white oak with extra virgin olive oil and sea salt.",
        "description_es": "Asados sobre roble blanco con aceite de oliva y sal marina.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("asparagus", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "chi_pecan_chocolate_cake",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_pastry",
        "name": "Warm Dark Chocolate & Pecan Torte",
        "name_es": "Pastel Tibio de Chocolate y Nuez Pecana",
        "category": "dessert",
        "price_usd": 19.0,
        "description": "Molten dark chocolate cake topped with candied pecans and cultured cream.",
        "description_es": "Pastel tibio de chocolate amargo con nueces pecanas caramelizadas y crema.",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("dark_chocolate", 0, 0, ""),
            ("toasted_pecans", 0, 0, ""),
            ("heavy_cream", 0, 0, ""),
            ("egg_yolk", 1, 0, "Hidden egg in cake batter."),
            ("sourdough", 1, 0, "Hidden wheat flour in torte base (gluten)."),
        ],
    },
    {
        "id": "chi_sorbet_trio",
        "outlet_id": "chi_west_loop",
        "station_id": "chi_wood_grill",
        "name": "Seasonal Mango & Citrus Sorbet",
        "name_es": "Sorbete de Mango y Cítricos de Temporada",
        "category": "dessert",
        "price_usd": 15.0,
        "description": "House-churned fruit sorbet served cleanly without nuts or dairy.",
        "description_es": "Sorbete artesanal de fruta sin lácteos ni frutos secos.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("mango_sorbet", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
    # ===================== MIAMI BRICKELL (13 dishes) =====================
    {
        "id": "mia_snapper_crudo",
        "outlet_id": "mia_brickell",
        "station_id": "mia_raw_bar",
        "name": "Florida Red Snapper Crudo",
        "name_es": "Crudo de Pargo Rojo de Florida",
        "category": "raw_bar",
        "price_usd": 27.0,
        "description": "Local red snapper with key lime leche de tigre, avocado, and sea salt.",
        "description_es": "Pargo rojo local con leche de tigre de limón verde, aguacate y sal marina.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("red_snapper", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("avocado", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "mia_shrimp_ceviche",
        "outlet_id": "mia_brickell",
        "station_id": "mia_raw_bar",
        "name": "Brickell Citrus Shrimp Ceviche",
        "name_es": "Ceviche Cítrico de Camarón",
        "category": "raw_bar",
        "price_usd": 28.0,
        "description": "Gulf prawns cured in key lime, charred shallots, and avocado.",
        "description_es": "Camarones del Golfo curados en limón verde, chalotes y aguacate.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("jumbo_prawns", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("avocado", 0, 0, ""),
        ],
    },
    {
        "id": "mia_sweet_corn_arepa",
        "outlet_id": "mia_brickell",
        "station_id": "mia_saute",
        "name": "Heirloom Sweet Corn Arepa",
        "name_es": "Arepa de Maíz Dulce",
        "category": "starter",
        "price_usd": 19.0,
        "description": "Griddled heirloom corn cake topped with avocado and fresh herbs.",
        "description_es": "Arepa de maíz a la plancha con aguacate y hierbas frescas.",
        "dietary_tags": ["vegetarian", "gluten_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("corn_masa", 0, 0, ""),
            ("avocado", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("queso_crema", 1, 0, "Hidden whipped queso crema folded inside the corn masa (dairy)."),
        ],
    },
    {
        "id": "mia_market_tiradito",
        "outlet_id": "mia_brickell",
        "station_id": "mia_raw_bar",
        "name": "Chef's Market Catch Tiradito",
        "name_es": "Tiradito de Pesca del Día del Chef",
        "category": "raw_bar",
        "price_usd": 30.0,
        "description": "Daily rotating local catch with chef's nightly spice infusion (ingredients vary nightly).",
        "description_es": "Pesca local rotativa del día con infusión de especias del chef (ingredientes varían).",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "ambiguous",
        "ingredients": [
            ("cobia", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
        ],
    },
    {
        "id": "mia_plancha_cobia",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Plancha-Seared Local Cobia",
        "name_es": "Cobia Local a la Plancha",
        "category": "main",
        "price_usd": 47.0,
        "description": "Crisp-skinned Florida cobia over sweet plantain purée with citrus mojo.",
        "description_es": "Cobia de Florida a la plancha sobre puré de plátano maduro con mojo cítrico.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("cobia", 0, 0, ""),
            ("plantain", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
        ],
    },
    {
        "id": "mia_charred_octopus",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Wood-Charred Spanish Octopus",
        "name_es": "Pulpo Español a la Brasa",
        "category": "main",
        "price_usd": 44.0,
        "description": "Tender grilled octopus with fingerling potatoes and smoky salsa macha.",
        "description_es": "Pulpo tierno a la brasa con papas fingerling y salsa macha ahumada.",
        "dietary_tags": ["gluten_free", "dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("octopus", 0, 0, ""),
            ("fingerling_potato", 0, 0, ""),
            ("peanut_salsa_macha", 1, 1, "Hidden peanut & sesame salsa macha glaze (peanuts, sesame)."),
        ],
    },
    {
        "id": "mia_mojo_short_rib",
        "outlet_id": "mia_brickell",
        "station_id": "mia_saute",
        "name": "24-Hour Mojo Braised Short Rib",
        "name_es": "Costilla Braseada 24 Horas en Mojo",
        "category": "main",
        "price_usd": 51.0,
        "description": "Slow-braised beef short rib with charred shallots and crispy yuca.",
        "description_es": "Costilla de res braseada lentamente con chalotes asados y yuca crujiente.",
        "dietary_tags": ["dairy_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("short_rib", 0, 0, ""),
            ("yuca", 0, 0, ""),
            ("shallots", 0, 0, ""),
            ("soy_mojo_glaze", 1, 0, "Hidden soy-citrus mojo glaze (soy, gluten)."),
        ],
    },
    {
        "id": "mia_plancha_filet",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Chimichurri Prime Filet Mignon",
        "name_es": "Filet Mignon Prime con Chimichurri",
        "category": "main",
        "price_usd": 59.0,
        "description": "Wood-grilled prime filet topped with bright herb chimichurri and olive oil.",
        "description_es": "Filet mignon prime a la brasa con chimichurri fresco de hierbas y aceite de oliva.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("filet_mignon", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "mia_plancha_branzino",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Key Lime Wood-Fired Branzino",
        "name_es": "Lubina a la Leña con Limón Verde",
        "category": "main",
        "price_usd": 48.0,
        "description": "Whole branzino roasted on the plancha with citrus, herbs, and olive oil.",
        "description_es": "Lubina entera asada a la plancha con cítricos, hierbas y aceite de oliva.",
        "dietary_tags": ["gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("branzino", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("herbs", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
        ],
    },
    {
        "id": "mia_crispy_yuca",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Crispy Yuca & Citrus Herb Mojo",
        "name_es": "Yuca Crujiente con Mojo de Cítricos",
        "category": "side",
        "price_usd": 15.0,
        "description": "Golden seared yuca batons tossed with garlic-free citrus olive oil and sea salt.",
        "description_es": "Bastones dorados de yuca con mojo cítrico de aceite de oliva y sal marina.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("yuca", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "mia_sweet_plantains",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Caramelized Sweet Plantains",
        "name_es": "Plátanos Maduros Caramelizados",
        "category": "side",
        "price_usd": 14.0,
        "description": "Griddled ripe plantains finished with flaky sea salt and lime zest.",
        "description_es": "Plátanos maduros a la plancha con sal marina y ralladura de limón.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("plantain", 0, 0, ""),
            ("olive_oil", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
            ("sea_salt", 0, 0, ""),
        ],
    },
    {
        "id": "mia_tres_leches",
        "outlet_id": "mia_brickell",
        "station_id": "mia_pastry",
        "name": "Artisanal Tres Leches Cake",
        "name_es": "Pastel Artesanal de Tres Leches",
        "category": "dessert",
        "price_usd": 17.0,
        "description": "Sponge cake soaked in three milks with toasted meringue.",
        "description_es": "Bizcocho bañado en tres leches con merengue tostado.",
        "dietary_tags": ["vegetarian"],
        "cross_contact_risk": "high_cross_contact",
        "ingredients": [
            ("condensed_milk", 0, 0, ""),
            ("heavy_cream", 0, 0, ""),
            ("meringue", 0, 0, ""),
            ("brioche", 1, 0, "Hidden wheat sponge base (gluten, dairy, egg)."),
        ],
    },
    {
        "id": "mia_mango_sorbet",
        "outlet_id": "mia_brickell",
        "station_id": "mia_plancha",
        "name": "Tropical Mango & Key Lime Sorbet",
        "name_es": "Sorbete Tropical de Mango y Limón Verde",
        "category": "dessert",
        "price_usd": 15.0,
        "description": "Dairy-free, nut-free house mango sorbet with fresh key lime.",
        "description_es": "Sorbete de mango sin lácteos ni frutos secos con limón verde.",
        "dietary_tags": ["vegan", "gluten_free", "dairy_free", "nut_free"],
        "cross_contact_risk": "none",
        "ingredients": [
            ("mango_sorbet", 0, 0, ""),
            ("citrus_juice", 0, 0, ""),
        ],
    },
]


def build_tables() -> list[tuple[str, str, str, str, int, int, int]]:
    """Return realistic dining tables for all 4 outlets."""
    layouts: dict[str, list[tuple[str, str, int, int, int]]] = {
        "nyc_soho": [
            ("T1", "main_dining", 1, 2, 0),
            ("T2", "main_dining", 1, 2, 0),
            ("T3", "main_dining", 2, 4, 0),
            ("T4", "main_dining", 2, 4, 0),
            ("T5", "main_dining", 4, 6, 0),
            ("T6", "main_dining", 6, 8, 0),
            ("PDR1", "private_dining", 8, 18, 1),
        ],
        "sf_jackson_sq": [
            ("T1", "main_dining", 1, 2, 0),
            ("T2", "main_dining", 1, 2, 0),
            ("T3", "main_dining", 2, 4, 0),
            ("T4", "courtyard", 2, 4, 0),
            ("T5", "main_dining", 4, 6, 0),
            ("PDR1", "private_dining", 6, 12, 1),
        ],
        "chi_west_loop": [
            ("T1", "main_dining", 1, 2, 0),
            ("T2", "raw_bar", 1, 2, 0),
            ("T3", "main_dining", 2, 4, 0),
            ("T4", "main_dining", 2, 4, 0),
            ("T5", "main_dining", 4, 6, 0),
            ("T6", "main_dining", 6, 8, 0),
            ("PDR1", "private_dining", 8, 14, 1),
        ],
        "mia_brickell": [
            ("T1", "main_dining", 1, 2, 0),
            ("T2", "terrace", 1, 2, 0),
            ("T3", "main_dining", 2, 4, 0),
            ("T4", "terrace", 2, 4, 0),
            ("T5", "main_dining", 4, 6, 0),
            ("T6", "terrace", 6, 8, 0),
            ("PDR1", "private_dining", 8, 16, 1),
        ],
    }
    rows: list[tuple[str, str, str, str, int, int, int]] = []
    for outlet_id, specs in layouts.items():
        for code, section, min_p, max_p, is_pdr in specs:
            table_id = f"{outlet_id}_{code.lower()}"
            rows.append((table_id, outlet_id, code, section, min_p, max_p, is_pdr))
    return rows


def _derive_dish_categorizations(dish: dict[str, Any]) -> dict[str, Any]:
    """Deterministically derive grounded culinary categorizations from each dish's recipe."""
    name_l = dish["name"].lower()
    desc_l = dish["description"].lower()
    text = f"{name_l} {desc_l}"
    cat = dish["category"]
    ing_ids = {ing_id for ing_id, _, _, _ in dish["ingredients"]}
    removable_ings = {ing_id for ing_id, _, rem, _ in dish["ingredients"] if rem}
    tags = set(dish.get("dietary_tags", []))

    # Raw / undercooked check (pregnancy & immunocompromised safety)
    contains_raw = int(
        (
            cat == "raw_bar"
            or any(
                kw in text
                for kw in ("crudo", "oyster", "tartare", "ceviche", "tiradito", "raw ", "carpaccio")
            )
        )
        and "tomato tartare" not in name_l
    )

    # Alcohol check (wine / cognac / sherry reductions & glazes)
    has_alcohol = any(
        kw in text
        for kw in ("wine", "cognac", "sherry", "champagne", "bourbon", "rum", "brandy", "vermouth")
    )
    alcohol_free = 0 if has_alcohol else 1

    # Spice level
    if any(
        kw in text
        for kw in ("habanero", "chile", "chili", "spicy", "jalapeno", "jalapeño", "aji amarillo", "ají")
    ):
        spice_level = "medium" if "mild" not in text else "mild"
    elif any(kw in text for kw in ("peppercorn", "ginger", "wasabi", "horseradish", "mojo", "chimichurri")):
        spice_level = "mild"
    else:
        spice_level = "none"

    # Protein / religious / lifestyle tags derived strictly from ingredients
    joined_ings = " ".join(ing_ids)
    has_pork = any(
        kw in text or kw in joined_ings
        for kw in ("pork", "bacon", "pancetta", "chorizo", "prosciutto", "lardon")
    )
    has_meat = has_pork or any(
        kw in text or kw in joined_ings
        for kw in (
            "beef",
            "steak",
            "filet",
            "ribeye",
            "strip",
            "wagyu",
            "duck",
            "chicken",
            "lamb",
            "veal",
            "bone_marrow",
            "duck_fat",
        )
    )
    has_seafood = any(
        kw in text or kw in joined_ings
        for kw in (
            "fish",
            "halibut",
            "salmon",
            "tuna",
            "branzino",
            "snapper",
            "scallop",
            "oyster",
            "lobster",
            "shrimp",
            "crab",
            "octopus",
            "caviar",
            "anchovy",
            "dashi",
            "sea_bass",
            "bonito",
        )
    )
    has_allium = any(
        kw in text or kw in joined_ings
        for kw in ("shallot", "onion", "garlic", "chive", "scallion", "leek")
    )

    if not has_pork:
        tags.add("pork_free")
    if not has_meat and not has_seafood and "vegetarian" not in tags and "vegan" not in tags:
        tags.add("vegetarian")
    if "vegan" in tags:
        tags.add("vegetarian")
    if not has_meat:
        tags.add("pescatarian")
    if not has_pork and alcohol_free and ("vegetarian" in tags or has_seafood):
        tags.add("halal_friendly")
    if not has_allium:
        tags.add("allium_free")
    if cat in ("main", "raw_bar") and not any(
        kw in text
        for kw in (
            "risotto",
            "pasta",
            "brioche",
            "potato",
            "fries",
            "arepa",
            "corn",
            "bread",
            "tart",
            "cake",
            "sorbet",
        )
    ):
        tags.add("low_carb")
    if any(i in removable_ings for i in ("beurre_monte", "parmesan", "butter", "cream")):
        tags.add("modifiable_dairy_free")

    # Kid-friendly, shareable, signature flags
    is_kid_friendly = int(
        spice_level == "none"
        and not contains_raw
        and bool(alcohol_free)
        and (
            cat in ("side", "dessert")
            or any(
                kw in name_l
                for kw in (
                    "fries",
                    "potato",
                    "risotto",
                    "filet",
                    "halibut",
                    "salmon",
                    "arepa",
                    "sorbet",
                    "brioche",
                    "corn",
                    "chicken",
                )
            )
        )
    )
    is_shareable = int(
        cat in ("side", "raw_bar")
        or any(
            kw in name_l
            for kw in ("whole ", "for two", "tomahawk", "porterhouse", "platter", "brioche", "fries", "oysters", "tower")
        )
    )
    is_signature = int(
        dish["price_usd"] >= 46
        or any(
            kw in name_l
            for kw in ("duck breast", "pacific halibut", "wagyu", "branzino", "filet mignon", "truffle risotto")
        )
    )

    # Realistic culinary calorie estimate
    cal_by_cat = {"starter": 320, "raw_bar": 240, "main": 610, "side": 290, "dessert": 380}
    calories = cal_by_cat.get(cat, 450)
    if "vegan" in tags or "sorbet" in name_l:
        calories -= 110
    elif any(kw in name_l for kw in ("ribeye", "wagyu", "duck", "risotto", "tart", "brioche")):
        calories += 140

    # Flavor profile & sommelier pairing (including zero-proof option)
    if cat == "dessert":
        flavor_profile = (
            "bright & sweet" if any(k in name_l for k in ("citrus", "lemon", "mango", "sorbet")) else "rich & sweet"
        )
        pairing_note = "Sauternes or Zero-Proof Yuzu Tonic"
    elif cat == "raw_bar" or "crudo" in name_l or "ceviche" in name_l or "tiradito" in name_l:
        flavor_profile = "bright & delicate"
        pairing_note = "Blanc de Blancs Champagne or Zero-Proof Verjus Spritz"
    elif any(k in text for k in ("wood-fired", "charred", "smoky", "hearth", "ribeye", "steak", "wagyu")):
        flavor_profile = "smoky & rich"
        pairing_note = "Napa Valley Cabernet Sauvignon or Smoked Rosemary Zero-Proof Old Fashioned"
    elif has_seafood:
        flavor_profile = "delicate & coastal"
        pairing_note = "Sonoma Coast Chardonnay or Zero-Proof Meyer Lemon Botanical"
    elif "vegetarian" in tags or "vegan" in tags:
        flavor_profile = "earthy & vibrant"
        pairing_note = "Willamette Valley Pinot Noir or Zero-Proof White Tea Infusion"
    else:
        flavor_profile = "savory & rich"
        pairing_note = "Côte-Rôtie Syrah or Zero-Proof Spiced Hibiscus Cooler"

    return {
        "dietary_tags": sorted(tags),
        "spice_level": spice_level,
        "is_kid_friendly": is_kid_friendly,
        "is_shareable": is_shareable,
        "is_signature": is_signature,
        "contains_raw": contains_raw,
        "alcohol_free": alcohol_free,
        "calories": calories,
        "flavor_profile": flavor_profile,
        "pairing_note": pairing_note,
    }


def seed_database(
    db_path: Path | str = DEFAULT_DB_PATH,
    start_date: date | None = None,
    days: int = 60,
) -> dict[str, int]:
    """Create and populate the Mercer & Vine SQLite database idempotently."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    base_date = start_date or date.today()

    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(SCHEMA_SQL)

        # 1. Outlets
        conn.executemany(
            """
            INSERT INTO outlets (
                id, name, city, neighborhood, cuisine, address, phone, timezone,
                open_time, last_seating_time, close_time, turn_time_minutes,
                dress_code, valet_parking, corkage_fee_usd, pdr_capacity,
                pdr_minimum_usd, languages_supported, policy_notes
            ) VALUES (
                :id, :name, :city, :neighborhood, :cuisine, :address, :phone, :timezone,
                :open_time, :last_seating_time, :close_time, :turn_time_minutes,
                :dress_code, :valet_parking, :corkage_fee_usd, :pdr_capacity,
                :pdr_minimum_usd, :languages_supported, :policy_notes
            )
            """,
            OUTLETS,
        )

        # 2. Kitchen stations & cross-contact rules
        conn.executemany(
            """
            INSERT INTO kitchen_stations (id, outlet_id, name, station_type, notes)
            VALUES (:id, :outlet_id, :name, :station_type, :notes)
            """,
            KITCHEN_STATIONS,
        )
        conn.executemany(
            """
            INSERT INTO station_allergen_rules (station_id, allergen, risk_level, notes)
            VALUES (?, ?, ?, ?)
            """,
            STATION_ALLERGEN_RULES,
        )

        # 3. Ingredients
        conn.executemany(
            """
            INSERT INTO ingredients (id, name, name_es, allergens_json)
            VALUES (?, ?, ?, ?)
            """,
            [(i, n, nes, json.dumps(al)) for i, n, nes, al in INGREDIENTS],
        )

        # 4. Dishes & Dish-Ingredients
        for dish in DISHES:
            meta = _derive_dish_categorizations(dish)
            conn.execute(
                """
                INSERT INTO dishes (
                    id, outlet_id, station_id, name, name_es, category, price_usd,
                    description, description_es, dietary_tags_json, cross_contact_risk,
                    spice_level, is_kid_friendly, is_shareable, is_signature,
                    contains_raw, alcohol_free, calories, flavor_profile, pairing_note, available
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (
                    dish["id"],
                    dish["outlet_id"],
                    dish["station_id"],
                    dish["name"],
                    dish["name_es"],
                    dish["category"],
                    dish["price_usd"],
                    dish["description"],
                    dish["description_es"],
                    json.dumps(meta["dietary_tags"]),
                    dish["cross_contact_risk"],
                    meta["spice_level"],
                    meta["is_kid_friendly"],
                    meta["is_shareable"],
                    meta["is_signature"],
                    meta["contains_raw"],
                    meta["alcohol_free"],
                    meta["calories"],
                    meta["flavor_profile"],
                    meta["pairing_note"],
                ),
            )
            for ing_id, is_hidden, removable, notes in dish["ingredients"]:
                conn.execute(
                    """
                    INSERT INTO dish_ingredients (dish_id, ingredient_id, is_hidden, removable, notes)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (dish["id"], ing_id, is_hidden, removable, notes),
                )

        # 5. Tables
        tables = build_tables()
        conn.executemany(
            """
            INSERT INTO tables (id, outlet_id, table_code, section, min_party_size, max_party_size, is_pdr)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            tables,
        )

        # 6. 7 days of service inventory dates
        inventory_rows: list[tuple[str, str, int, str, str, str]] = []
        for outlet in OUTLETS:
            for offset in range(days):
                svc_date = (base_date + timedelta(days=offset)).isoformat()
                inventory_rows.append(
                    (
                        outlet["id"],
                        svc_date,
                        1,
                        outlet["open_time"],
                        outlet["last_seating_time"],
                        outlet["close_time"],
                    )
                )
        conn.executemany(
            """
            INSERT INTO inventory_dates (outlet_id, service_date, is_open, open_time, last_seating_time, close_time)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            inventory_rows,
        )

        # 7. Seed realistic baseline peak-hour reservations on day 0 & day 1
        now_iso = datetime.now(UTC).isoformat()
        day0 = base_date.isoformat()
        day1 = (base_date + timedelta(days=1)).isoformat()
        seed_bookings = [
            ("MV-NYC-1001", "nyc_soho", "nyc_soho_t3", "Eleanor Vance", "eleanor@example.com", day0, "19:00", 4, "Anniversary table", "en"),
            ("MV-SF-1002", "sf_jackson_sq", "sf_jackson_sq_t1", "Marcus Chen", "marcus@example.com", day0, "18:30", 2, "Severe tree nut allergy", "en"),
            ("MV-CHI-1003", "chi_west_loop", "chi_west_loop_t3", "Claire Bennett", "claire@example.com", day0, "19:30", 4, "Window booth if possible", "en"),
            ("MV-MIA-1004", "mia_brickell", "mia_brickell_t4", "Sofía Morales", "sofia@example.com", day0, "20:00", 4, "Terraza preferida", "es"),
            ("MV-NYC-1005", "nyc_soho", "nyc_soho_t1", "Julian Park", "julian@example.com", day1, "19:30", 2, "", "en"),
        ]
        for code, outlet_id, table_id, guest, contact, res_date, start_hhmm, party, req, lang in seed_bookings:
            s_min = hhmm_to_minutes(start_hhmm)
            conn.execute(
                """
                INSERT INTO reservations (
                    confirmation_code, outlet_id, table_id, guest_name, guest_contact,
                    reservation_date, start_time, start_minutes, end_minutes,
                    party_size, status, special_requests, language, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'confirmed', ?, ?, ?)
                """,
                (
                    code,
                    outlet_id,
                    table_id,
                    guest,
                    contact,
                    res_date,
                    start_hhmm,
                    s_min,
                    s_min + TURN_TIME_MINUTES,
                    party,
                    req,
                    lang,
                    now_iso,
                ),
            )

        conn.commit()
        return {
            "outlets": len(OUTLETS),
            "stations": len(KITCHEN_STATIONS),
            "dishes": len(DISHES),
            "ingredients": len(INGREDIENTS),
            "tables": len(tables),
            "inventory_days": len(inventory_rows),
            "seed_reservations": len(seed_bookings),
        }
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed Mercer & Vine Hospitality SQLite database.")
    parser.add_argument("--db-path", type=Path, default=DEFAULT_DB_PATH, help="Output SQLite DB path")
    parser.add_argument("--start-date", type=str, default=None, help="YYYY-MM-DD start date for 60-day inventory")
    parser.add_argument("--days", type=int, default=60, help="Number of inventory days to seed (default: 60)")
    args = parser.parse_args()

    parsed_date = date.fromisoformat(args.start_date) if args.start_date else None
    summary = seed_database(db_path=args.db_path, start_date=parsed_date, days=args.days)
    print(f"Seeded {args.db_path}: {json.dumps(summary)}")


if __name__ == "__main__":
    main()
