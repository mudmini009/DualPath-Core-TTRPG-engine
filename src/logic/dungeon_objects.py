"""Pure-Python Interactive Dungeon Objects & Traps Engine.

Manages deterministic Traps (passive detection, Disarm checks, and d20 Saving
Throws), Locked Treasure Chests (Pick/Force risk-vs-reward), and Blessing
Shrines (scoped temporary delve buffs). Zero LLM calls; LLMs may only skin
object/trap display names and narrative prose.
"""
import random
from typing import Any, Dict, List, Optional
from src.models.character import Character, Condition, Stat
from src.logic.dice_roller import roll
from src.logic.progression import award_xp_and_gold
from src.logic.rules_engine import RulesEngine


TRAP_DIFFICULTY_SCALE: Dict[str, Dict[str, Any]] = {
    "easy": {"detect_dc": 11, "disarm_dc": 11, "save_dc": 11, "damage_dice": "1d4+1", "xp": 15, "gold": 5},
    "normal": {"detect_dc": 12, "disarm_dc": 12, "save_dc": 12, "damage_dice": "1d6+2", "xp": 25, "gold": 8},
    "hard": {"detect_dc": 13, "disarm_dc": 14, "save_dc": 14, "damage_dice": "1d8+3", "xp": 35, "gold": 12},
    "deadly": {"detect_dc": 14, "disarm_dc": 15, "save_dc": 15, "damage_dice": "2d6+3", "xp": 45, "gold": 15},
}

TRAP_TEMPLATES: List[Dict[str, Any]] = [
    {
        "template_id": "dart_wall",
        "name": "Poisoned Dart Wall",
        "save_stat": "PHYS",
        "fail_condition": "PRONE",
        "description": "Spring-loaded apertures hiss softly behind hairline mortar cracks.",
    },
    {
        "template_id": "snare_wire",
        "name": "Barbed Tripwire",
        "save_stat": "PHYS",
        "fail_condition": "RESTRAINED",
        "description": "A taut steel filament anchors hooked iron weights across the flagstones.",
    },
    {
        "template_id": "spore_vent",
        "name": "Blinding Spore Vent",
        "save_stat": "MENT",
        "fail_condition": "BLINDED",
        "description": "Pressurized fungal nozzles vent glowing saffron dust on disturbance.",
    },
    {
        "template_id": "ward_glyph",
        "name": "Cracked Ward Glyph",
        "save_stat": "MENT",
        "fail_condition": "BLINDED",
        "description": "A flickering sigil etched beneath the lintel pulses with nervous static.",
    },
]

_CHEST_LOOT_POOLS: Dict[str, List[str]] = {
    "easy": ["Healing Potion", "Antidote Vial"],
    "normal": ["Healing Potion", "Mana Potion", "Alchemist Firebomb"],
    "hard": ["Greater Healing Potion", "Mana Potion", "Alchemist Firebomb", "Cult Talisman"],
    "deadly": ["Greater Healing Potion", "Alchemist Firebomb", "Boss Trophy"],
}

CHEST_DIFFICULTY_SCALE: Dict[str, Dict[str, Any]] = {
    "easy": {"lock_dc": 10, "force_dc": 11, "trap_prob": 0.25, "trap_save_dc": 11, "trap_damage": "1d4+1", "gold": (12, 22), "xp": 20},
    "normal": {"lock_dc": 12, "force_dc": 12, "trap_prob": 0.45, "trap_save_dc": 12, "trap_damage": "1d6+2", "gold": (22, 38), "xp": 30},
    "hard": {"lock_dc": 13, "force_dc": 14, "trap_prob": 0.65, "trap_save_dc": 13, "trap_damage": "1d8+2", "gold": (35, 55), "xp": 45},
    "deadly": {"lock_dc": 15, "force_dc": 15, "trap_prob": 0.75, "trap_save_dc": 14, "trap_damage": "2d6+2", "gold": (50, 75), "xp": 60},
}

CHEST_TEMPLATES: List[Dict[str, str]] = [
    {"name": "Ironbound Coffer", "description": "A riveted oak chest bound in dark iron bands."},
    {"name": "Gilded Reliquary Chest", "description": "An ornate bronze-inlaid chest sealed with a tumble lock."},
    {"name": "Smuggler's Lockbox", "description": "A reinforced stash box wedged behind splintered timber."},
    {"name": "Runed Supply Crate", "description": "A stout expedition chest etched with faded Guild wards."},
]

SHRINE_TEMPLATES: List[Dict[str, Any]] = [
    {
        "template_id": "valor",
        "name": "Shrine of Valor",
        "description": "A brazier-lit war altar echoing with battle-oaths.",
        "buffs": {"attack_bonus": 2},
        "heal_half": False,
        "restore_charge": False,
        "summary": "+2 Attack & Spell Hit/Dmg for this delve",
    },
    {
        "template_id": "aegis",
        "name": "Shrine of Aegis",
        "description": "A pale marble pedestal humming with protective wards.",
        "buffs": {"ac_bonus": 2},
        "heal_half": False,
        "restore_charge": False,
        "summary": "+2 AC for this delve",
    },
    {
        "template_id": "clarity",
        "name": "Shrine of Clarity",
        "description": "A crystal basin reflecting silver starlight across still water.",
        "buffs": {"save_bonus": 2},
        "heal_half": False,
        "restore_charge": True,
        "summary": "+2 Saving Throws & +1 Ability Charge",
    },
    {
        "template_id": "renewal",
        "name": "Shrine of Renewal",
        "description": "A moss-draped basin emitting warm golden mist.",
        "buffs": {"save_bonus": 2},
        "heal_half": True,
        "restore_charge": False,
        "summary": "Restores 50% HP, cleanses debuffs & +2 Saving Throws",
    },
]


def _norm_diff(difficulty: Optional[str]) -> str:
    low = str(difficulty or "normal").strip().lower()
    return low if low in TRAP_DIFFICULTY_SCALE else "normal"


def build_trap(difficulty: str = "normal", rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Builds a deterministic dungeon room trap dict scaled by difficulty."""
    r = rng or random.Random()
    diff = _norm_diff(difficulty)
    spec = TRAP_DIFFICULTY_SCALE[diff]
    tpl = r.choice(TRAP_TEMPLATES)
    return {
        "name": tpl["name"],
        "description": tpl["description"],
        "save_stat": tpl["save_stat"],
        "detect_dc": spec["detect_dc"],
        "disarm_dc": spec["disarm_dc"],
        "save_dc": spec["save_dc"],
        "damage_dice": spec["damage_dice"],
        "fail_condition": tpl["fail_condition"],
        "xp_reward": spec["xp"],
        "gold_reward": spec["gold"],
        "detected": False,
        "disarmed": False,
        "triggered": False,
    }


def build_chest(difficulty: str = "normal", rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Builds a deterministic locked chest interactable with loot and optional trap."""
    r = rng or random.Random()
    diff = _norm_diff(difficulty)
    spec = CHEST_DIFFICULTY_SCALE[diff]
    tpl = r.choice(CHEST_TEMPLATES)
    lo_g, hi_g = spec["gold"]
    loot_item = r.choice(_CHEST_LOOT_POOLS[diff])
    return {
        "kind": "chest",
        "name": tpl["name"],
        "description": tpl["description"],
        "lock_dc": spec["lock_dc"],
        "force_dc": spec["force_dc"],
        "trapped": r.random() < spec["trap_prob"],
        "trap_save_dc": spec["trap_save_dc"],
        "trap_damage": spec["trap_damage"],
        "loot_gold": r.randint(lo_g, hi_g),
        "loot_items": [loot_item],
        "xp_reward": spec["xp"],
        "attempts": 0,
        "opened": False,
        "broken": False,
    }


def build_shrine(difficulty: str = "normal", rng: Optional[random.Random] = None) -> Dict[str, Any]:
    """Builds a deterministic delve blessing shrine interactable."""
    r = rng or random.Random()
    tpl = r.choice(SHRINE_TEMPLATES)
    return {
        "kind": "shrine",
        "template_id": tpl["template_id"],
        "name": tpl["name"],
        "description": tpl["description"],
        "dc": 10,
        "buffs": dict(tpl["buffs"]),
        "heal_half": bool(tpl["heal_half"]),
        "restore_charge": bool(tpl["restore_charge"]),
        "summary": tpl["summary"],
        "xp_reward": 15,
        "used": False,
    }


def _stat_from_str(stat_name: str, default: Stat = Stat.PHYS) -> Stat:
    key = str(stat_name or default.name).strip().upper()
    return Stat[key] if key in Stat.__members__ else default


def _condition_from_str(cond_name: Optional[str]) -> Optional[Condition]:
    if not cond_name:
        return None
    key = str(cond_name).strip().upper()
    return Condition[key] if key in Condition.__members__ else None


def check_trap_on_entry(player: Character, node: dict) -> Optional[Dict[str, Any]]:
    """
    Checks a room's trap upon entry:
      - Skips if already disarmed, triggered, or previously detected.
      - Passive perception check (1d20 + MENT vs detect_dc): if passed, reveals safely.
      - Otherwise springs immediately via RulesEngine.resolve_saving_throw().
    """
    if not isinstance(node, dict):
        return None
    trap = node.get("trap")
    if not isinstance(trap, dict):
        return None
    if trap.get("disarmed") or trap.get("triggered") or trap.get("detected"):
        return None

    ment = player.stats.get(Stat.MENT, 0)
    is_scout = str(getattr(player, "role", "") or "").strip().lower() in ("rogue", "ranger")
    notice_bonus = (max(ment, player.stats.get(Stat.PHYS, 0)) + 1) if is_scout else ment
    detect_dc = max(5, min(25, int(trap.get("detect_dc", 12))))
    spot = roll(f"1d20{notice_bonus:+}")
    spotted = spot["is_critical"] or (not spot["is_fumble"] and spot["total"] >= detect_dc)
    if spot["is_critical"]:
        from src.engine._runtime import get_inspiration_prompter
        from src.logic.inspiration import try_grant_nat20_inspiration
        try_grant_nat20_inspiration(
            player, source_label="Trap Perception", announce=bool(get_inspiration_prompter())
        )

    trap["detected"] = True
    if spotted:
        return {
            "event": "spotted",
            "trap": trap,
            "roll": spot["rolls"][0],
            "total": spot["total"],
            "dc": detect_dc,
        }

    save_stat = _stat_from_str(trap.get("save_stat", "PHYS"))
    save_dc = max(5, min(25, int(trap.get("save_dc", 12))))
    dmg = max(1, int(roll(str(trap.get("damage_dice", "1d6+1")))["total"]))
    fail_cond = _condition_from_str(trap.get("fail_condition"))

    save_res = RulesEngine.resolve_saving_throw(
        player,
        save_stat,
        dc=save_dc,
        damage=dmg,
        half_on_save=True,
        on_fail_condition=fail_cond,
        source_name=str(trap.get("name", "Dungeon Trap")),
    )
    trap["triggered"] = True
    return {
        "event": "triggered",
        "trap": trap,
        "spot_roll": spot["rolls"][0],
        "spot_total": spot["total"],
        "detect_dc": detect_dc,
        "save_result": save_res,
    }


def reveal_room_trap(node: dict) -> Optional[Dict[str, Any]]:
    """Reveals an undetected, active trap in `node` (used by Exploration LOOK/SEARCH)."""
    if not isinstance(node, dict):
        return None
    trap = node.get("trap")
    if not isinstance(trap, dict):
        return None
    if trap.get("disarmed") or trap.get("triggered") or trap.get("detected"):
        return None
    trap["detected"] = True
    return trap


def disarm_trap(player: Character, node: dict) -> Dict[str, Any]:
    """Attempts to disarm a room's active trap (1d20 + max(PHYS, MENT) vs disarm_dc)."""
    trap = node.get("trap") if isinstance(node, dict) else None
    if not isinstance(trap, dict) or trap.get("disarmed") or trap.get("triggered"):
        return {"ok": False, "outcome": "none", "message": "There is no active trap here to disarm."}

    bonus = max(player.stats.get(Stat.PHYS, 0), player.stats.get(Stat.MENT, 0))
    disarm_dc = max(5, min(25, int(trap.get("disarm_dc", 12))))
    from src.logic.inspiration import resolve_d20_with_inspiration
    r = roll(f"1d20{bonus:+}")
    insp_res = resolve_d20_with_inspiration(player, r, bonus, disarm_dc, label=f"Disarm {trap.get('name', 'Trap')}")
    success = insp_res["success"]

    trap["detected"] = True
    if success:
        trap["disarmed"] = True
        xp = max(0, int(trap.get("xp_reward", 20)))
        gold = max(0, int(trap.get("gold_reward", 5)))
        prog = award_xp_and_gold(player, xp, gold)
        return {
            "ok": True,
            "outcome": "disarmed",
            "roll": insp_res["roll"],
            "total": insp_res["total"],
            "dc": disarm_dc,
            "xp": xp,
            "gold": gold,
            "prog": prog,
            "trap": trap,
        }

    save_stat = _stat_from_str(trap.get("save_stat", "PHYS"))
    save_dc = max(5, min(25, int(trap.get("save_dc", 12))))
    dmg = max(1, int(roll(str(trap.get("damage_dice", "1d6+1")))["total"]))
    fail_cond = _condition_from_str(trap.get("fail_condition"))
    save_res = RulesEngine.resolve_saving_throw(
        player,
        save_stat,
        dc=save_dc,
        damage=dmg,
        half_on_save=True,
        on_fail_condition=fail_cond,
        source_name=str(trap.get("name", "Dungeon Trap")),
    )
    trap["triggered"] = True
    return {
        "ok": False,
        "outcome": "triggered",
        "roll": insp_res["roll"],
        "total": insp_res["total"],
        "dc": disarm_dc,
        "save_result": save_res,
        "trap": trap,
    }


def interact_chest(player: Character, chest: dict, mode: str = "pick") -> Dict[str, Any]:
    """
    Attempts to pick (`max(MENT, SOC)` vs `lock_dc`) or force (`PHYS` vs `force_dc`)
    a locked treasure chest. Up to 2 failed attempts before the lock jams (`broken=True`).
    """
    if not isinstance(chest, dict) or chest.get("kind") != "chest":
        return {"ok": False, "reason": "invalid", "message": "There is no chest here."}
    if chest.get("opened"):
        return {"ok": False, "reason": "opened", "message": f"'{chest.get('name', 'Chest')}' has already been looted."}
    if chest.get("broken"):
        return {"ok": False, "reason": "broken", "message": f"The mechanism of '{chest.get('name', 'Chest')}' is jammed shut."}

    mode_key = "force" if str(mode).strip().lower() in ("force", "smash", "pry", "break") else "pick"
    if mode_key == "force":
        bonus = player.stats.get(Stat.PHYS, 0)
        stat_lbl = "PHYS"
        dc = max(5, min(25, int(chest.get("force_dc", 12))))
    else:
        ment_b = player.stats.get(Stat.MENT, 0)
        soc_b = player.stats.get(Stat.SOC, 0)
        is_rogue = str(getattr(player, "role", "") or "").strip().lower() == "rogue"
        if is_rogue:
            phys_b = player.stats.get(Stat.PHYS, 0)
            bonus = max(phys_b, ment_b, soc_b)
            if phys_b >= ment_b and phys_b >= soc_b:
                stat_lbl = "PHYS"
            else:
                stat_lbl = "MENT" if ment_b >= soc_b else "SOC"
        else:
            bonus = max(ment_b, soc_b)
            stat_lbl = "MENT" if ment_b >= soc_b else "SOC"
        dc = max(5, min(25, int(chest.get("lock_dc", 12))))

    from src.logic.inspiration import resolve_d20_with_inspiration
    r = roll(f"1d20{bonus:+}")
    insp_res = resolve_d20_with_inspiration(
        player, r, bonus, dc, label=f"{mode_key.title()} {chest.get('name', 'Chest')}",
    )
    success = insp_res["success"]
    if success:
        chest["opened"] = True
        loot_items = list(chest.get("loot_items") or [])
        loot_gold = max(0, int(chest.get("loot_gold", 15)))
        xp = max(0, int(chest.get("xp_reward", 20)))
        player.inventory = list(getattr(player, "inventory", []) or [])
        player.inventory.extend(loot_items)
        prog = award_xp_and_gold(player, xp, loot_gold)
        return {
            "ok": True,
            "mode": mode_key,
            "stat": stat_lbl,
            "roll": insp_res["roll"],
            "total": insp_res["total"],
            "dc": dc,
            "loot_items": loot_items,
            "loot_gold": loot_gold,
            "xp": xp,
            "prog": prog,
            "chest": chest,
        }

    chest["attempts"] = int(chest.get("attempts", 0)) + 1
    save_res = None
    if chest.get("trapped"):
        trap_dc = max(5, min(25, int(chest.get("trap_save_dc", 12))))
        dmg = max(1, int(roll(str(chest.get("trap_damage", "1d6+1")))["total"]))
        save_res = RulesEngine.resolve_saving_throw(
            player,
            Stat.PHYS,
            dc=trap_dc,
            damage=dmg,
            half_on_save=True,
            source_name=f"{chest.get('name', 'Chest')} Trap",
        )
        chest["trapped"] = False  # Trap discharges once
    if chest["attempts"] >= 2:
        chest["broken"] = True

    return {
        "ok": False,
        "mode": mode_key,
        "stat": stat_lbl,
        "roll": insp_res["roll"],
        "total": insp_res["total"],
        "dc": dc,
        "jammed": bool(chest.get("broken")),
        "attempts": chest["attempts"],
        "save_result": save_res,
        "chest": chest,
    }


def interact_shrine(player: Character, shrine: dict) -> Dict[str, Any]:
    """
    Prays/interacts with a Blessing Shrine (`1d20 + max(MENT, SOC)` vs `DC 10`).
      - Success: full delve buffs + optional half-heal / +1 ability charge + 15 XP.
      - Non-fumble failure: minor blessing (+1 buff or +5 HP) + 5 XP.
      - Nat 1 fumble: psychic backlash (`1d4` MENT save, full damage on fail).
    """
    if not isinstance(shrine, dict) or shrine.get("kind") != "shrine":
        return {"ok": False, "reason": "invalid", "message": "There is no shrine here."}
    if shrine.get("used"):
        return {"ok": False, "reason": "used", "message": f"'{shrine.get('name', 'Shrine')}' has already bestowed its blessing."}

    shrine["used"] = True
    ment_b = player.stats.get(Stat.MENT, 0)
    soc_b = player.stats.get(Stat.SOC, 0)
    bonus = max(ment_b, soc_b)
    stat_lbl = "MENT" if ment_b >= soc_b else "SOC"
    dc = max(5, min(20, int(shrine.get("dc", 10))))

    r = roll(f"1d20{bonus:+}")
    raw_d20 = r["rolls"][0]
    shrine_buffs = shrine.get("buffs") or {}
    applied_effects: List[str] = []

    if r["is_fumble"]:
        dmg = max(1, int(roll("1d4")["total"]))
        save_res = RulesEngine.resolve_saving_throw(
            player,
            Stat.MENT,
            dc=10,
            damage=dmg,
            half_on_save=False,
            source_name=f"{shrine.get('name', 'Shrine')} Backlash",
        )
        return {
            "ok": False,
            "outcome": "backlash",
            "stat": stat_lbl,
            "roll": raw_d20,
            "total": r["total"],
            "dc": dc,
            "save_result": save_res,
            "effects": [],
            "xp": 0,
            "prog": None,
            "shrine": shrine,
        }

    player.temp_buffs = dict(getattr(player, "temp_buffs", None) or {})
    is_full = r["is_critical"] or r["total"] >= dc
    scale = 1 if is_full else 0

    for key, val in shrine_buffs.items():
        grant_val = max(1, int(val)) if is_full else 1
        player.temp_buffs[key] = max(int(player.temp_buffs.get(key, 0)), grant_val)
        label_map = {"attack_bonus": "ATK/MAG", "ac_bonus": "AC", "save_bonus": "Saves"}
        applied_effects.append(f"+{grant_val} {label_map.get(key, key)} (this delve)")

    if shrine.get("heal_half"):
        heal_amt = max(1, int(player.max_hp) // 2) if is_full else 5
        old_hp = player.hp
        player.hp = min(player.max_hp, player.hp + heal_amt)
        healed = player.hp - old_hp
        cleansed = False
        if is_full and player.condition in (Condition.PRONE, Condition.BLINDED, Condition.RESTRAINED):
            player.condition = Condition.NORMAL
            applied_effects.append("Debuffs cleansed")
            cleansed = True
        if healed > 0:
            applied_effects.append(f"+{healed} HP")
        elif not cleansed:
            applied_effects.append("Already at full HP")

    if shrine.get("restore_charge") and is_full:
        depleted = [a for a in (getattr(player, "abilities", []) or []) if a.current_uses < a.max_uses]
        if depleted:
            depleted[0].current_uses += 1
            applied_effects.append(f"+1 {depleted[0].name} charge")

    xp = max(0, int(shrine.get("xp_reward", 15))) if is_full else 5
    prog = award_xp_and_gold(player, xp, 0)
    return {
        "ok": True,
        "outcome": "blessing" if scale else "minor_blessing",
        "stat": stat_lbl,
        "roll": raw_d20,
        "total": r["total"],
        "dc": dc,
        "effects": applied_effects,
        "xp": xp,
        "prog": prog,
        "shrine": shrine,
    }


def format_temp_buffs(player: Character) -> str:
    """Formats active delve temporary buffs cleanly for TUI badges."""
    buffs = getattr(player, "temp_buffs", None) or {}
    parts = []
    if buffs.get("attack_bonus", 0) > 0:
        parts.append(f"+{int(buffs['attack_bonus'])} ATK/MAG")
    if buffs.get("ac_bonus", 0) > 0:
        parts.append(f"+{int(buffs['ac_bonus'])} AC")
    if buffs.get("save_bonus", 0) > 0:
        parts.append(f"+{int(buffs['save_bonus'])} Saves")
    return " · ".join(parts)
