"""Pure-Python Lite 5e Pre-Combat Encounter Engine (Ambush, Sneak Past & Parley).

All DCs, scout/reputation bonuses, disposition checks, roll outcomes, XP payouts,
and Surprise Round flags are strictly computed in Python. The Arbiter LLM only
judges free-form custom approaches and supplies clamped parameters.
"""
import re
from typing import Any, Dict, List, Optional, Tuple
from src.logic.dice_roller import roll
from src.logic.progression import award_xp_and_gold, calculate_encounter_rewards
from src.models.character import Character, Condition, Stat

_ALLOWED_OUTCOME_MODES = {"CHARGE", "AMBUSH", "SNEAK", "PARLEY"}
_ALLOWED_CHECK_STATS = {"PHYS", "MENT", "SOC"}
_DIFFICULTY_DC_MOD = {"easy": -1, "normal": 0, "hard": 1, "deadly": 2}

_UNDEAD_KEYWORDS = (
    "skeleton", "boneguard", "zombie", "ghoul", "wight", "wraith",
    "lich", "specter", "undead", "risen", "ash-warden", "ashen sentinel",
)
_BEAST_KEYWORDS = (
    "wolf", "worg", "spider", "bear", "boar", "rat", "hound",
    "beast", "serpent", "bat", "drake",
)

_GOLD_OFFER_RE = re.compile(r"\b(\d+)\s*(?:g|gp|gold\s*coins?|gold|coins?)\b", re.IGNORECASE)

_EXACT_SHORTCUTS: Dict[str, str] = {
    "charge": "CHARGE",
    "charge in": "CHARGE",
    "attack": "CHARGE",
    "fight": "CHARGE",
    "brawl": "CHARGE",
    "engage": "CHARGE",
    "rush": "CHARGE",
    "rush in": "CHARGE",
    "ambush": "AMBUSH",
    "surprise": "AMBUSH",
    "surprise attack": "AMBUSH",
    "strike first": "AMBUSH",
    "sneak": "SNEAK",
    "sneak past": "SNEAK",
    "stealth": "SNEAK",
    "creep past": "SNEAK",
    "slip past": "SNEAK",
    "bypass": "SNEAK",
    "parley": "PARLEY",
    "talk": "PARLEY",
    "negotiate": "PARLEY",
    "persuade": "PARLEY",
    "intimidate": "PARLEY",
    "bluff": "PARLEY",
    "bribe": "PARLEY",
    "diplomacy": "PARLEY",
    "back": "RETREAT",
    "go back": "RETREAT",
    "retreat": "RETREAT",
    "pull back": "RETREAT",
    "fall back": "RETREAT",
    "withdraw": "RETREAT",
    "slip back": "RETREAT",
    "step back": "RETREAT",
}


def classify_encounter_nature(enemies: list, node: Optional[dict] = None) -> Dict[str, Any]:
    """Determines enemy mindset (`intelligent`, `beast`, `undead`) and Boss status."""
    node = node or {}
    is_boss = bool(
        node.get("event_type") == "boss"
        or any(str(getattr(e, "role", "")).strip().lower() == "boss" for e in (enemies or []))
    )

    tokens = [str(node.get("enemy_tag") or "").lower()]
    for e in (enemies or []):
        tokens.append(str(getattr(e, "name", "") or "").lower())
        tokens.append(str(getattr(e, "role", "") or "").lower())
    word_tokens = set(re.findall(r"[a-z]+", " ".join(tokens)))
    phrase_blob = " ".join(tokens)

    if any(tok in word_tokens for tok in _UNDEAD_KEYWORDS) or "ash-warden" in phrase_blob or "ashen sentinel" in phrase_blob:
        nature = "undead"
        disp_label = "Mindless Undead" if not is_boss else "Undead Overlord"
    elif any(tok in word_tokens for tok in _BEAST_KEYWORDS):
        nature = "beast"
        disp_label = "Territorial Beasts" if not is_boss else "Alpha Beast"
    else:
        nature = "intelligent"
        disp_label = "Boss Standoff" if is_boss else "Hostile Foes"

    return {
        "nature": nature,
        "is_boss": is_boss,
        "disposition_label": disp_label,
        "parley_allowed": nature != "undead",
        "sneak_allowed": not is_boss,
    }


def compute_pre_combat_dcs(
    enemies: list,
    quest_data: Optional[dict] = None,
    node: Optional[dict] = None,
) -> Dict[str, Any]:
    """Calculates deterministic Ambush, Sneak Past, and Parley DCs from room & foes."""
    q = quest_data or {}
    diff = str(q.get("difficulty") or q.get("_meta", {}).get("difficulty") or "normal").strip().lower()
    diff_mod = _DIFFICULTY_DC_MOD.get(diff, 0)

    max_ment = max((int(e.stats.get(Stat.MENT, 0)) for e in (enemies or [])), default=0)
    max_soc = max((int(e.stats.get(Stat.SOC, 0)) for e in (enemies or [])), default=0)
    crowd_mod = 1 if len(enemies or []) >= 2 else 0

    info = classify_encounter_nature(enemies, node=node)
    boss_mod = 2 if info["is_boss"] else 0

    ambush_dc = max(8, min(18, 11 + max(0, max_ment) + crowd_mod + boss_mod + diff_mod))
    sneak_dc = max(8, min(17, 10 + max(0, max_ment) + crowd_mod + diff_mod))
    parley_dc = max(
        9,
        min(
            19,
            12
            + max(0, max_soc)
            + (3 if info["is_boss"] else 0)
            + (1 if info["nature"] == "beast" else 0)
            + diff_mod,
        ),
    )

    return {
        "ambush_dc": ambush_dc,
        "sneak_dc": sneak_dc,
        "parley_dc": parley_dc,
        "difficulty": diff,
        **info,
    }


def get_pre_combat_bonus(
    player: Character,
    check_stat: str,
    outcome_mode: str,
    global_state: Optional[Dict[str, Any]] = None,
) -> Tuple[int, str]:
    """Returns `(total_modifier, perk_note)` combining base stat, class/title, and world-standing perks."""
    from src.logic.world_flags import get_reputation_parley_bonus

    stat_key = str(check_stat or "PHYS").strip().upper()
    stat_enum = Stat.MENT if stat_key == "MENT" else (Stat.SOC if stat_key == "SOC" else Stat.PHYS)
    base_mod = int(player.stats.get(stat_enum, 0))

    role_low = str(getattr(player, "role", "") or "").strip().lower()
    title_low = str(getattr(player, "title", "") or "").strip().lower()

    perk_bonus = 0
    notes = []
    if outcome_mode in ("AMBUSH", "SNEAK") and stat_enum == Stat.PHYS and role_low in ("rogue", "ranger"):
        perk_bonus += 2
        notes.append("Scout +2")
    elif outcome_mode == "PARLEY" and stat_enum == Stat.SOC:
        if "champion of the guild" in title_low:
            perk_bonus += 1
            notes.append("Guild Rep +1")
        rep_b, rep_lbl = get_reputation_parley_bonus(global_state)
        if rep_b > 0 and rep_lbl:
            perk_bonus += rep_b
            notes.append(rep_lbl)

    return base_mod + perk_bonus, ", ".join(notes)


def match_pre_combat_shortcut(user_input: str, is_boss: bool = False) -> Optional[str]:
    """Zero-token Pass-1 classifier for numbered options & bare Pre-Combat commands."""
    raw = str(user_input or "").strip()
    if not raw:
        return None

    # Allow rich gold/item natural language to fall through to Pass 2 Arbiter
    if _GOLD_OFFER_RE.search(raw):
        return None

    clean = re.sub(r"[?!.]+$", "", raw.lower()).strip()
    if clean == "1":
        return "CHARGE"
    if clean == "2":
        return "AMBUSH"
    if clean == "3":
        return "PARLEY" if is_boss else "SNEAK"
    if clean == "4":
        return None if is_boss else "PARLEY"
    if clean == "0":
        return "RETREAT"

    return _EXACT_SHORTCUTS.get(clean)


def resolve_pre_combat_roll(
    player: Character,
    outcome_mode: str,
    check_stat: str,
    dc: int,
    global_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Rolls `1d20 + Stat (+ perks)` against clamped DC using Lite 5e Nat 1/20 rules."""
    mode = str(outcome_mode or "AMBUSH").strip().upper()
    if mode not in _ALLOWED_OUTCOME_MODES:
        mode = "AMBUSH"
    stat_key = str(check_stat or "PHYS").strip().upper()
    if stat_key not in _ALLOWED_CHECK_STATS:
        stat_key = "PHYS"
    safe_dc = max(5, min(20, int(dc)))

    total_mod, perk_note = get_pre_combat_bonus(player, stat_key, mode, global_state=global_state)
    from src.logic.inspiration import resolve_d20_with_inspiration
    r = roll(f"1d20{total_mod:+}")
    insp_res = resolve_d20_with_inspiration(
        player, r, total_mod, safe_dc, label=f"Pre-Combat {mode}",
    )

    return {
        "outcome_mode": mode,
        "stat": stat_key,
        "roll": insp_res["roll"],
        "modifier": total_mod,
        "perk_note": perk_note,
        "total": insp_res["total"],
        "dc": safe_dc,
        "is_crit": insp_res["is_crit"],
        "is_fumble": insp_res["is_fumble"],
        "success": insp_res["success"],
        "inspiration_spent": insp_res["inspiration_spent"],
        "inspiration_granted": insp_res["inspiration_granted"],
    }


def spend_action_costs(
    player: Character,
    consumed_item: Optional[str] = None,
    consumed_gold: int = 0,
    spend_gold: bool = True,
    settings: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    Shared pure-Python cost enforcer for Path B creative stunts and Pre-Combat approaches.
    Consumes validated inventory items and/or gold without ever going negative.
    """
    spent_item = None
    if consumed_item and getattr(player, "inventory", None):
        from src.router.target_matching import _match_inventory_item

        matched = _match_inventory_item(str(consumed_item), player.inventory, settings=settings)
        if matched and matched in player.inventory:
            player.inventory.remove(matched)
            spent_item = matched

    try:
        req_gold = max(0, int(consumed_gold or 0))
    except (ValueError, TypeError):
        req_gold = 0
    cur_gold = max(0, int(getattr(player, "gold", 0)))
    if req_gold > cur_gold:
        return {"affordable": False, "spent_item": spent_item, "spent_gold": 0, "required_gold": req_gold}

    spent_gold = 0
    if req_gold > 0 and spend_gold:
        player.gold = cur_gold - req_gold
        spent_gold = req_gold

    return {"affordable": True, "spent_item": spent_item, "spent_gold": spent_gold, "required_gold": req_gold}


def apply_pre_combat_outcome(
    outcome_mode: str,
    success: bool,
    player: Character,
    enemies: list,
    node: dict,
    difficulty: str = "normal",
    consumed_item: Optional[str] = None,
    consumed_gold: int = 0,
) -> Dict[str, Any]:
    """Applies deterministic Python state mutations after a Pre-Combat resolution."""
    mode = str(outcome_mode or "CHARGE").strip().upper()
    if mode not in _ALLOWED_OUTCOME_MODES:
        mode = "CHARGE"

    # Defense-in-depth: an unaffordable PARLEY bribe can NEVER clear a node
    try:
        req_gold = max(0, int(consumed_gold or 0))
    except (ValueError, TypeError):
        req_gold = 0
    cur_gold = max(0, int(getattr(player, "gold", 0)))
    if mode == "PARLEY" and success and req_gold > cur_gold:
        success = False

    costs = spend_action_costs(
        player,
        consumed_item=consumed_item,
        consumed_gold=consumed_gold,
        spend_gold=(mode != "PARLEY" or success),
    )
    spent_item = costs["spent_item"]
    spent_gold = costs["spent_gold"]

    if mode == "CHARGE":
        return {
            "next_step": "START_COMBAT",
            "pre_combat_mode": "charge",
            "cleared_by": None,
            "xp_gain": 0,
            "prog": None,
            "spent_item": spent_item,
            "spent_gold": spent_gold,
        }

    if mode == "AMBUSH":
        return {
            "next_step": "START_COMBAT",
            "pre_combat_mode": "ambush_surprise" if success else "enemy_alerted",
            "cleared_by": None,
            "xp_gain": 0,
            "prog": None,
            "spent_item": spent_item,
            "spent_gold": spent_gold,
        }

    # SNEAK or PARLEY failure launches combat with alerted enemies
    if not success:
        return {
            "next_step": "START_COMBAT",
            "pre_combat_mode": "enemy_alerted",
            "cleared_by": None,
            "xp_gain": 0,
            "prog": None,
            "spent_item": spent_item,
            "spent_gold": spent_gold,
        }

    # SNEAK or PARLEY success resolves the encounter without combat
    base_xp, _ = calculate_encounter_rewards(enemies, difficulty=difficulty)
    if mode == "PARLEY":
        cleared_by = "parley"
        xp_gain = max(8, int(round(base_xp * 0.50)))
        for e in enemies:
            if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS):
                e.condition = Condition.PACIFIED
    else:
        cleared_by = "stealth"
        xp_gain = max(5, int(round(base_xp * 0.40)))

    prog = award_xp_and_gold(player, xp_gain, 0)
    node["cleared"] = True
    node["cleared_by"] = cleared_by
    enemies.clear()

    return {
        "next_step": "NODE_CLEARED",
        "pre_combat_mode": f"{cleared_by}_success",
        "cleared_by": cleared_by,
        "xp_gain": xp_gain,
        "prog": prog,
        "spent_item": spent_item,
        "spent_gold": spent_gold,
    }
