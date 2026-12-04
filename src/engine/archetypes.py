"""Hardcoded Python character archetype & bestiary fallback math + premade loaders."""
import json
import os
import re
from src.models.character import Stat

PREMADE_CHAR_DIR = "data/premade/characters"

HARDCODED_ARCHETYPES = {
    "fighter": {
        "hp": 20, "max_hp": 20, "ac": 16,
        "stats": {Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: -1},
        "inventory": ["Longsword", "Chainmail", "Healing Potion"],
        "abilities": [{"name": "Second Wind", "recharge_type": "short_rest", "max_uses": 1, "current_uses": 1}],
    },
    "mage": {
        "hp": 15, "max_hp": 15, "ac": 12,
        "stats": {Stat.PHYS: 0, Stat.MENT: 4, Stat.SOC: 0},
        "inventory": ["Mana Potion", "Arcane Staff"],
        "abilities": [{"name": "Spells", "recharge_type": "long_rest", "max_uses": 2, "current_uses": 2}],
    },
    "rogue": {
        "hp": 17, "max_hp": 17, "ac": 14,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1},
        "inventory": ["Healing Potion", "Smoke Bomb", "Twin Daggers"],
        "abilities": [{"name": "Quick Slash", "recharge_type": "short_rest", "max_uses": 2, "current_uses": 2}],
    },
    "cleric": {
        "hp": 18, "max_hp": 18, "ac": 18,
        "stats": {Stat.PHYS: 1, Stat.MENT: 3, Stat.SOC: 0},
        "inventory": ["Warhammer", "Plate", "Shield", "Holy Symbol"],
        "abilities": [{"name": "Pray", "recharge_type": "short_rest", "max_uses": 99, "current_uses": 99}],
    },
    "ranger": {
        "hp": 17, "max_hp": 17, "ac": 14,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 0},
        "inventory": ["Healing Potion", "Longbow"],
        "abilities": [{"name": "Aimed Shot", "recharge_type": "short_rest", "max_uses": 2, "current_uses": 2}],
    },
    "paladin": {
        "hp": 20, "max_hp": 20, "ac": 16,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1},
        "inventory": ["Healing Potion", "Holy Sword", "Shield"],
        "abilities": [
            {"name": "Smite", "recharge_type": "long_rest", "max_uses": 2, "current_uses": 2},
            {"name": "Lay on Hands", "recharge_type": "long_rest", "max_uses": 1, "current_uses": 1},
        ],
    },
}

HARDCODED_BESTIARY = {
    "goblin":   {"hp": 8,  "max_hp": 8,  "ac": 12, "stats": {Stat.PHYS: 1, Stat.MENT: -1, Stat.SOC: 0},  "inventory": ["Dirty Knife"]},
    "bandit":   {"hp": 12, "max_hp": 12, "ac": 11, "stats": {Stat.PHYS: 2, Stat.MENT: 0,  Stat.SOC: 1},  "inventory": ["Healing Potion", "Iron Sword"]},
    "skeleton": {"hp": 10, "max_hp": 10, "ac": 13, "stats": {Stat.PHYS: 1, Stat.MENT: -2, Stat.SOC: -2}, "inventory": ["Rusty Sword"]},
    "wolf":     {"hp": 11, "max_hp": 11, "ac": 13, "stats": {Stat.PHYS: 2, Stat.MENT: 1,  Stat.SOC: -2}, "inventory": []},
    "cultist":  {"hp": 9,  "max_hp": 9,  "ac": 11, "stats": {Stat.PHYS: 0, Stat.MENT: 2,  Stat.SOC: 1},  "inventory": ["Dagger", "Strange Talisman"]},
}


def _parse_trinkets(raw_trinkets) -> list:
    """Splits trinkets cleanly on commas or semicolons into distinct inventory items."""
    if not raw_trinkets:
        return []
    if isinstance(raw_trinkets, (list, tuple)):
        parts = []
        for entry in raw_trinkets:
            parts.extend(re.split(r"[,;]+", str(entry)))
    else:
        parts = re.split(r"[,;]+", str(raw_trinkets))
    return [p.strip() for p in parts if p and p.strip()]


def _load_archetype_math(archetype: str) -> dict:
    """Always returns safe, hardcoded math. First tries premade JSON, falls back to HARDCODED_ARCHETYPES."""
    json_path = f"{PREMADE_CHAR_DIR}/{archetype}.json"
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        converted = {}
        for k, v in raw.get("stats", {}).items():
            try:
                converted[Stat[k.upper()]] = v
            except KeyError:
                pass
        raw["stats"] = converted
        return raw
    return HARDCODED_ARCHETYPES.get(archetype, HARDCODED_ARCHETYPES["fighter"])
