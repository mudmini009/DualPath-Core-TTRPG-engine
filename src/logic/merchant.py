"""Pure-Python Hub Quartermaster Merchant Inventory, Pricing, and Upgrade Guards.

All stock items, gold prices, level requirements, and permanent stat bonuses
live exclusively in Python. The LLM may only voice the Quartermaster in flavor
text without inventing prices, discounts, or items.
"""
from typing import Any, Dict, List, Optional
from src.models.character import Character

MERCHANT_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "healing_potion",
        "name": "Healing Potion",
        "category": "consumable",
        "price": 20,
        "min_level": 1,
        "tier": 0,
        "upgrade_group": None,
        "effect_summary": "Restores +10 HP in combat",
        "description": "Standard crimson tonic.",
    },
    {
        "id": "greater_healing_potion",
        "name": "Greater Healing Potion",
        "category": "consumable",
        "price": 45,
        "min_level": 1,
        "tier": 0,
        "upgrade_group": None,
        "effect_summary": "Restores +25 HP in combat",
        "description": "Distilled alchemical draught.",
    },
    {
        "id": "antidote_vial",
        "name": "Antidote Vial",
        "category": "consumable",
        "price": 25,
        "min_level": 1,
        "tier": 0,
        "upgrade_group": None,
        "effect_summary": "Cures Blinded, Restrained, Prone",
        "description": "Sharp herbal elixir.",
    },
    {
        "id": "alchemist_bomb",
        "name": "Alchemist Firebomb",
        "category": "consumable",
        "price": 35,
        "min_level": 1,
        "tier": 0,
        "upgrade_group": None,
        "effect_summary": "15 AoE fire damage to target zone",
        "description": "Volatile glass flask for packed foes.",
    },
    {
        "id": "mana_potion",
        "name": "Mana Potion",
        "category": "consumable",
        "price": 30,
        "min_level": 1,
        "tier": 0,
        "upgrade_group": None,
        "effect_summary": "Restores +1 Ability or Spell charge",
        "description": "Distilled cerulean arcane draught.",
    },
    {
        "id": "tempered_weapon_1",
        "name": "Tempered Weapon (+1)",
        "category": "upgrade",
        "price": 60,
        "min_level": 1,
        "tier": 1,
        "upgrade_group": "weapon",
        "bonus_value": 1,
        "effect_summary": "+1 Attack Hit & Weapon Damage",
        "description": "Balanced guild-forged edge.",
    },
    {
        "id": "runed_focus_1",
        "name": "Runed Arcane Focus (+1)",
        "category": "upgrade",
        "price": 60,
        "min_level": 1,
        "tier": 1,
        "upgrade_group": "focus",
        "bonus_value": 1,
        "effect_summary": "+1 Spell Hit & Arcane/Holy Dmg",
        "description": "Etched quartz channeling conduit.",
    },
    {
        "id": "reinforced_armor_1",
        "name": "Reinforced Armor (+1 AC)",
        "category": "upgrade",
        "price": 70,
        "min_level": 1,
        "tier": 1,
        "upgrade_group": "armor",
        "bonus_value": 1,
        "effect_summary": "+1 AC (Permanent)",
        "description": "Riveted mail plates & leather padding.",
    },
    {
        "id": "vitality_amulet",
        "name": "Amulet of Vitality (+5 Max HP)",
        "category": "upgrade",
        "price": 95,
        "min_level": 2,
        "tier": 1,
        "upgrade_group": "relic_hp",
        "bonus_value": 5,
        "effect_summary": "+5 Max HP (Permanent)",
        "description": "Warm garnet talisman of endurance.",
    },
    {
        "id": "masterwork_weapon_2",
        "name": "Masterwork Weapon (+2)",
        "category": "upgrade",
        "price": 140,
        "min_level": 3,
        "tier": 2,
        "upgrade_group": "weapon",
        "bonus_value": 2,
        "effect_summary": "+2 Attack Hit & Weapon Damage",
        "description": "folded mithril-steel guild blade.",
    },
    {
        "id": "archmage_focus_2",
        "name": "Archmage Focus (+2)",
        "category": "upgrade",
        "price": 140,
        "min_level": 3,
        "tier": 2,
        "upgrade_group": "focus",
        "bonus_value": 2,
        "effect_summary": "+2 Spell Hit & Arcane/Holy Dmg",
        "description": "Star-core astral sigil.",
    },
    {
        "id": "aegis_plate_2",
        "name": "Aegis Ward Armor (+2 AC)",
        "category": "upgrade",
        "price": 160,
        "min_level": 3,
        "tier": 2,
        "upgrade_group": "armor",
        "bonus_value": 2,
        "effect_summary": "+2 AC (Permanent)",
        "description": "Runed steel breastplate.",
    },
    {
        "id": "heartstone_amulet",
        "name": "Heartstone Amulet (+10 Max HP)",
        "category": "upgrade",
        "price": 280,
        "min_level": 5,
        "tier": 2,
        "upgrade_group": "relic_hp",
        "bonus_value": 10,
        "effect_summary": "+10 Max HP (Permanent)",
        "description": "Ruby-bound elder relic of fortification.",
    },
    {
        "id": "legendary_weapon_3",
        "name": "Mythril Edge (+3)",
        "category": "upgrade",
        "price": 360,
        "min_level": 6,
        "tier": 3,
        "upgrade_group": "weapon",
        "bonus_value": 3,
        "effect_summary": "+3 Attack Hit & Weapon Damage",
        "description": "Master-tempered astrally folded edge.",
    },
    {
        "id": "astral_focus_3",
        "name": "Astral Conduit (+3)",
        "category": "upgrade",
        "price": 360,
        "min_level": 6,
        "tier": 3,
        "upgrade_group": "focus",
        "bonus_value": 3,
        "effect_summary": "+3 Spell Hit & Arcane/Holy Dmg",
        "description": "Prismatic starlight focus.",
    },
    {
        "id": "dragonscale_armor_3",
        "name": "Dragonscale Ward (+3 AC)",
        "category": "upgrade",
        "price": 400,
        "min_level": 6,
        "tier": 3,
        "upgrade_group": "armor",
        "bonus_value": 3,
        "effect_summary": "+3 AC (Permanent)",
        "description": "Scale-forged guild champion plate.",
    },
]

# Deterministic fast-paths for standard/merchant consumables (0 LLM calls)
KNOWN_MERCHANT_CONSUMABLES: Dict[str, Dict[str, Any]] = {
    "healing potion": {"is_consumable": True, "effect_type": "SMALL_HEAL"},
    "health potion": {"is_consumable": True, "effect_type": "SMALL_HEAL"},
    "greater healing potion": {"is_consumable": True, "effect_type": "BIG_HEAL"},
    "mana potion": {"is_consumable": True, "effect_type": "RESTORE_ABILITY"},
    "antidote vial": {"is_consumable": True, "effect_type": "CURE"},
    "antidote": {"is_consumable": True, "effect_type": "CURE"},
    "alchemist firebomb": {"is_consumable": True, "effect_type": "DAMAGE"},
    "smoke bomb": {"is_consumable": True, "effect_type": "SMOKE"},
}

_PROTECTED_SELL_KEYWORDS = ("key", "seal", "signet", "passkey", "charm", "sigil", "holy symbol", "spellbook")
_PROTECTED_STARTER_GEAR = {
    "longsword", "chainmail", "arcane staff", "quarterstaff", "robes",
    "twin daggers", "warhammer", "plate", "shield", "longbow", "holy sword", "greatsword",
}
_UPGRADE_NAMES = {it["name"].lower() for it in MERCHANT_CATALOG if it["category"] == "upgrade"}
_EXACT_SELL_PRICES: Dict[str, int] = {
    "boss trophy": 30,
    "cult talisman": 20,
    "strange talisman": 20,
    "greater healing potion": 22,
    "alchemist firebomb": 17,
    "smoke bomb": 12,
    "smoke pellet": 10,
    "healing potion": 10,
    "mana potion": 10,
    "heavy weapon": 15,
    "stolen guild blade": 15,
    "iron sword": 15,
    "bronze coin": 10,
    "gold coin": 12,
    "rusty blade": 8,
    "rusty sword": 8,
    "rusty dagger": 8,
    "dirty knife": 6,
    "dagger": 8,
}


def get_catalog() -> List[Dict[str, Any]]:
    """Returns a shallow copy of the quartermaster's hardcoded stock list."""
    return [dict(item) for item in MERCHANT_CATALOG]


def _get_item_by_id(catalog_id: str) -> Optional[Dict[str, Any]]:
    target = str(catalog_id or "").strip().lower()
    for item in MERCHANT_CATALOG:
        if item["id"].lower() == target:
            return item
    return None


_FOCUS_CAPABLE_ROLES = {"mage", "cleric", "paladin"}


def is_upgrade_owned(
    player: Character,
    item: Dict[str, Any],
    global_state: Optional[Dict[str, Any]] = None,
) -> bool:
    """Checks whether a permanent upgrade (or a higher tier in its group) is already owned."""
    if item.get("category") != "upgrade":
        return False
    purchased = set(global_state.get("purchased_upgrades", [])) if isinstance(global_state, dict) else set()
    inv = list(getattr(player, "inventory", []) or [])
    inv_low = {str(x).lower() for x in inv}
    group = item.get("upgrade_group")
    tier = int(item.get("tier", 1))

    if item["id"] in purchased or item["name"].lower() in inv_low:
        return True
    for other in MERCHANT_CATALOG:
        if other.get("upgrade_group") == group and int(other.get("tier", 0)) >= tier:
            if other["id"] in purchased or other["name"].lower() in inv_low:
                return True
    if group == "weapon" and getattr(player, "attack_bonus", 0) >= int(item.get("bonus_value", 0)):
        return True
    if group == "focus" and getattr(player, "spell_bonus", 0) >= int(item.get("bonus_value", 0)):
        return True
    return False


def get_effective_price(
    player: Character,
    item: Dict[str, Any],
    global_state: Optional[Dict[str, Any]] = None,
) -> int:
    """Computes gold cost, crediting owned lower-tier gear and world reputation standing."""
    from src.logic.world_flags import get_shop_price_multiplier

    base_price = int(item["price"])
    tier = int(item.get("tier", 1))
    net_price = base_price
    if item.get("category") == "upgrade" and tier >= 2:
        group = item.get("upgrade_group")
        purchased = set(global_state.get("purchased_upgrades", [])) if isinstance(global_state, dict) else set()
        inv_low = {str(x).lower() for x in (getattr(player, "inventory", []) or [])}
        best_credit = 0
        for other in MERCHANT_CATALOG:
            if other.get("upgrade_group") == group and int(other.get("tier", 0)) < tier:
                if other["id"] in purchased or other["name"].lower() in inv_low:
                    best_credit = max(best_credit, int(other["price"]))
        if best_credit > 0:
            net_price = max(10, base_price - best_credit)

    mult, _ = get_shop_price_multiplier(global_state)
    if mult != 1.0:
        return max(10, int(round(net_price * mult)))
    return net_price


def buy_item(
    player: Character,
    catalog_id: str,
    global_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Deterministically validates level, duplicate upgrade ownership, and gold before mutating state."""
    item = _get_item_by_id(catalog_id)
    if item is None:
        return {"ok": False, "reason": "not_found", "message": "That item is not carried by the Quartermaster.", "gold_left": getattr(player, "gold", 0)}

    cur_level = max(1, int(getattr(player, "level", 1)))
    if cur_level < int(item.get("min_level", 1)):
        return {
            "ok": False,
            "reason": "level_locked",
            "item": item,
            "message": f"Requires Hero Level {item['min_level']} (you are Level {cur_level}).",
            "gold_left": getattr(player, "gold", 0),
        }

    if item.get("upgrade_group") == "focus":
        role_low = str(getattr(player, "role", "") or "").strip().lower()
        if role_low not in _FOCUS_CAPABLE_ROLES:
            return {
                "ok": False,
                "reason": "class_locked",
                "item": item,
                "message": f"{item['name']} can only be attuned by spellcasters (Mage, Cleric, or Paladin).",
                "gold_left": getattr(player, "gold", 0),
            }

    if is_upgrade_owned(player, item, global_state=global_state):
        return {
            "ok": False,
            "reason": "already_owned",
            "item": item,
            "message": f"You already own {item['name']} (or a stronger tier).",
            "gold_left": getattr(player, "gold", 0),
        }

    cur_gold = max(0, int(getattr(player, "gold", 0)))
    price = get_effective_price(player, item, global_state=global_state)
    if cur_gold < price:
        return {
            "ok": False,
            "reason": "insufficient_gold",
            "item": item,
            "message": f"Not enough gold! Need {price}g (short by {price - cur_gold}g).",
            "gold_left": cur_gold,
        }

    player.gold = cur_gold - price
    player.inventory = list(getattr(player, "inventory", []) or [])

    if item["category"] == "consumable":
        player.inventory.append(item["name"])
    else:
        group = item.get("upgrade_group")
        purchased_list: List[str] = []
        if isinstance(global_state, dict):
            purchased_list = list(global_state.get("purchased_upgrades") or [])
        prior_tier_names = {
            other["name"].lower() for other in MERCHANT_CATALOG
            if other.get("upgrade_group") == group and int(other.get("tier", 0)) < int(item.get("tier", 1))
        }
        inv_low = {str(x).lower() for x in player.inventory}
        prior_owned_bonus = max(
            [
                int(other.get("bonus_value", 0))
                for other in MERCHANT_CATALOG
                if other.get("upgrade_group") == group
                and int(other.get("tier", 0)) < int(item.get("tier", 1))
                and (other["id"] in purchased_list or other["name"].lower() in inv_low)
            ],
            default=0,
        )
        player.inventory = [x for x in player.inventory if str(x).lower() not in prior_tier_names]
        player.inventory.append(item["name"])

        if group == "weapon":
            player.attack_bonus = max(int(getattr(player, "attack_bonus", 0)), int(item["bonus_value"]))
        elif group == "focus":
            player.spell_bonus = max(int(getattr(player, "spell_bonus", 0)), int(item["bonus_value"]))
        elif group == "armor":
            delta_ac = max(0, int(item["bonus_value"]) - prior_owned_bonus)
            player.ac += delta_ac
        elif group == "relic_hp":
            hp_add = max(0, int(item["bonus_value"]) - prior_owned_bonus)
            player.max_hp += hp_add
            player.hp = min(player.max_hp, player.hp + hp_add)

        if isinstance(global_state, dict):
            if item["id"] not in purchased_list:
                purchased_list.append(item["id"])
            global_state["purchased_upgrades"] = purchased_list

    return {
        "ok": True,
        "reason": "ok",
        "item": item,
        "message": f"Purchased {item['name']} for {price}g ({item['effect_summary']}).",
        "gold_left": player.gold,
    }


def get_sell_price(item_name: str) -> int:
    """Returns deterministic resale gold value (0 for quest keys, upgrades, and starter weapons/armor)."""
    low = str(item_name or "").strip().lower()
    if not low or low in _UPGRADE_NAMES or low in _PROTECTED_STARTER_GEAR:
        return 0
    if any(kw in low for kw in _PROTECTED_SELL_KEYWORDS):
        return 0
    if low in _EXACT_SELL_PRICES:
        return _EXACT_SELL_PRICES[low]
    return 6


def list_sellable_items(player: Character) -> List[Dict[str, Any]]:
    """Lists inventory items that can be sold back to the Quartermaster."""
    sellables: List[Dict[str, Any]] = []
    for idx, item_name in enumerate(getattr(player, "inventory", []) or []):
        val = get_sell_price(item_name)
        if val > 0:
            sellables.append({"inv_index": idx, "name": item_name, "price": val})
    return sellables


def sell_item(player: Character, item_name: str) -> Dict[str, Any]:
    """Removes one matching sellable item from inventory and grants deterministic gold."""
    inv = list(getattr(player, "inventory", []) or [])
    target_low = str(item_name or "").strip().lower()
    match = next((x for x in inv if x.lower() == target_low), None)
    if match is None:
        return {"ok": False, "message": f"'{item_name}' is not in your inventory.", "gold_left": getattr(player, "gold", 0)}
    val = get_sell_price(match)
    if val <= 0:
        return {"ok": False, "message": f"'{match}' cannot be sold.", "gold_left": getattr(player, "gold", 0)}
    inv.remove(match)
    player.inventory = inv
    player.gold = max(0, int(getattr(player, "gold", 0))) + val
    return {
        "ok": True,
        "sold_item": match,
        "gold_earned": val,
        "message": f"Sold '{match}' for {val}g.",
        "gold_left": player.gold,
    }
