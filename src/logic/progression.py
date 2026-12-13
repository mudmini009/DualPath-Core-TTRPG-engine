"""Pure-Python XP, Leveling, Bounty, and Class Skill Progression Engine.

All numeric thresholds, XP/gold payouts, HP/stat increments, and class skill
unlocks are deterministic Python tables — never delegated to an LLM.
"""
from typing import Any, Dict, List, Optional, Tuple
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.logic.time_manager import TimeManager

MAX_LEVEL = 10

XP_THRESHOLDS: Dict[int, int] = {
    1: 0,
    2: 100,
    3: 250,
    4: 450,
    5: 700,
    6: 1000,
    7: 1350,
    8: 1750,
    9: 2200,
    10: 2700,
}

ENEMY_REWARDS: Dict[str, Dict[str, int]] = {
    "minion": {"xp": 20, "gold": 8},
    "skirmisher": {"xp": 35, "gold": 14},
    "enemy": {"xp": 30, "gold": 12},
    "monster": {"xp": 30, "gold": 12},
    "brute": {"xp": 55, "gold": 22},
    "boss": {"xp": 120, "gold": 55},
}

DIFFICULTY_REWARD_MULT: Dict[str, float] = {
    "easy": 0.85,
    "normal": 1.0,
    "hard": 1.3,
    "deadly": 1.6,
}

QUEST_BOUNTIES: Dict[str, Dict[str, int]] = {
    "easy": {"xp": 50, "gold": 35},
    "normal": {"xp": 75, "gold": 65},
    "hard": {"xp": 130, "gold": 115},
    "deadly": {"xp": 200, "gold": 180},
}

OFFENSIVE_ABILITIES = {
    "smite",
    "quick slash",
    "aimed shot",
    "power strike",
    "action surge",
    "judgment",
    "arcane surge",
    "meteor shard",
    "radiant burst",
    "divine wrath",
    "backstab",
    "shadowstep",
    "assassinate",
    "volley",
    "rain of arrows",
}

CLASS_PROGRESSION: Dict[str, Dict[str, Any]] = {
    "fighter": {
        "hp_per_level": 5,
        "stat_milestones": {
            2: "PHYS", 3: "SOC", 4: "PHYS", 5: "MENT",
            6: "PHYS", 7: "SOC", 8: "PHYS", 9: "MENT", 10: "PHYS",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Power Strike", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "upgrade", "name": "Second Wind", "add_uses": 1},
            5: {"action": "unlock", "name": "Action Surge", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Power Strike", "add_uses": 1},
            9: {"action": "upgrade", "name": "Action Surge", "add_uses": 1},
        },
    },
    "paladin": {
        "hp_per_level": 5,
        "stat_milestones": {
            2: "PHYS", 3: "SOC", 4: "PHYS", 5: "MENT",
            6: "SOC", 7: "MENT", 8: "PHYS", 9: "SOC", 10: "PHYS",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Sacred Shield", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "upgrade", "name": "Smite", "add_uses": 1},
            5: {"action": "unlock", "name": "Judgment", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Lay on Hands", "add_uses": 1},
            9: {"action": "upgrade", "name": "Judgment", "add_uses": 1},
        },
    },
    "mage": {
        "hp_per_level": 3,
        "stat_milestones": {
            2: "MENT", 3: "SOC", 4: "MENT", 5: "PHYS",
            6: "SOC", 7: "MENT", 8: "MENT", 9: "SOC", 10: "MENT",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Arcane Surge", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "upgrade", "name": "Spells", "add_uses": 1},
            5: {"action": "unlock", "name": "Meteor Shard", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Spells", "add_uses": 1},
            9: {"action": "upgrade", "name": "Meteor Shard", "add_uses": 1},
        },
    },
    "cleric": {
        "hp_per_level": 4,
        "stat_milestones": {
            2: "MENT", 3: "PHYS", 4: "MENT", 5: "SOC",
            6: "PHYS", 7: "SOC", 8: "MENT", 9: "PHYS", 10: "MENT",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Radiant Burst", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "unlock", "name": "Sanctuary Heal", "recharge_type": "short_rest", "max_uses": 2},
            5: {"action": "unlock", "name": "Divine Wrath", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Radiant Burst", "add_uses": 1},
            9: {"action": "upgrade", "name": "Divine Wrath", "add_uses": 1},
        },
    },
    "rogue": {
        "hp_per_level": 4,
        "stat_milestones": {
            2: "PHYS", 3: "SOC", 4: "PHYS", 5: "MENT",
            6: "SOC", 7: "MENT", 8: "PHYS", 9: "SOC", 10: "PHYS",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Backstab", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "unlock", "name": "Shadowstep", "recharge_type": "short_rest", "max_uses": 2},
            5: {"action": "unlock", "name": "Assassinate", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Backstab", "add_uses": 1},
            9: {"action": "upgrade", "name": "Assassinate", "add_uses": 1},
        },
    },
    "ranger": {
        "hp_per_level": 4,
        "stat_milestones": {
            2: "PHYS", 3: "MENT", 4: "PHYS", 5: "SOC",
            6: "MENT", 7: "SOC", 8: "PHYS", 9: "MENT", 10: "PHYS",
        },
        "skill_unlocks": {
            2: {"action": "unlock", "name": "Volley", "recharge_type": "short_rest", "max_uses": 2},
            3: {"action": "unlock", "name": "Hunter's Mend", "recharge_type": "short_rest", "max_uses": 2},
            5: {"action": "unlock", "name": "Rain of Arrows", "recharge_type": "long_rest", "max_uses": 1},
            7: {"action": "upgrade", "name": "Volley", "add_uses": 1},
            9: {"action": "upgrade", "name": "Rain of Arrows", "add_uses": 1},
        },
    },
}


def xp_for_next_level(level: int) -> Optional[int]:
    """Returns cumulative XP required for level+1, or None if already at MAX_LEVEL."""
    cur = max(1, int(level))
    if cur >= MAX_LEVEL:
        return None
    return XP_THRESHOLDS.get(cur + 1)


def _norm_diff(difficulty: Optional[str]) -> str:
    low = str(difficulty or "normal").strip().lower()
    return low if low in DIFFICULTY_REWARD_MULT else "normal"


def calculate_encounter_rewards(enemies: List[Character], difficulty: str = "normal") -> Tuple[int, int]:
    """Computes deterministic XP and gold from defeated/pacified encounter foes."""
    if not enemies:
        return 0, 0
    mult = DIFFICULTY_REWARD_MULT[_norm_diff(difficulty)]
    base_xp = 0
    base_gold = 0
    for enemy in enemies:
        role_key = str(getattr(enemy, "role", "enemy") or "enemy").strip().lower()
        reward = ENEMY_REWARDS.get(role_key, ENEMY_REWARDS["enemy"])
        base_xp += reward["xp"]
        base_gold += reward["gold"]
    total_xp = max(10, int(round(base_xp * mult)))
    total_gold = max(4, int(round(base_gold * mult)))
    return total_xp, total_gold


def calculate_puzzle_reward(base_dc: int) -> Tuple[int, int]:
    """Computes deterministic XP and gold for overcoming an exploration obstacle."""
    extra = max(0, int(base_dc) - 10)
    return 25 + extra * 5, 10 + extra * 2


def calculate_quest_bounty(difficulty: str = "normal") -> Tuple[int, int]:
    """Returns Guild completion bounty (xp, gold) keyed strictly by difficulty."""
    entry = QUEST_BOUNTIES[_norm_diff(difficulty)]
    return entry["xp"], entry["gold"]


def award_xp_and_gold(player: Character, xp_gain: int, gold_gain: int) -> Dict[str, Any]:
    """Applies XP/gold and processes any resulting level-ups deterministically."""
    safe_xp = max(0, int(xp_gain))
    safe_gold = max(0, int(gold_gain))
    player.level = max(1, min(MAX_LEVEL, int(getattr(player, "level", 1))))
    player.xp = max(0, int(getattr(player, "xp", 0))) + safe_xp
    player.gold = max(0, int(getattr(player, "gold", 0))) + safe_gold

    old_level = player.level
    events: List[str] = []
    cls_key = str(getattr(player, "role", "fighter") or "fighter").strip().lower()
    cfg = CLASS_PROGRESSION.get(cls_key, CLASS_PROGRESSION["fighter"])

    total_hp_gained = 0
    while player.level < MAX_LEVEL:
        req = XP_THRESHOLDS.get(player.level + 1)
        if req is None or player.xp < req:
            break
        player.level += 1
        lvl = player.level

        hp_gain = int(cfg.get("hp_per_level", 4))
        total_hp_gained += hp_gain
        player.max_hp += hp_gain
        player.hp = player.max_hp
        for ability in getattr(player, "abilities", []):
            ability.current_uses = ability.max_uses
        events.append(f"Lv.{lvl}: +{hp_gain} Max HP (full heal & abilities refreshed)")

        stat_key = cfg.get("stat_milestones", {}).get(lvl)
        if stat_key and stat_key in Stat.__members__:
            st_enum = Stat[stat_key]
            player.stats[st_enum] = int(player.stats.get(st_enum, 0)) + 1
            events.append(f"Lv.{lvl}: +1 {stat_key} (now {player.stats[st_enum]:+d})")

        skill_spec = cfg.get("skill_unlocks", {}).get(lvl)
        if skill_spec:
            ab_name = skill_spec["name"]
            existing = next(
                (a for a in player.abilities if a.name.lower() == ab_name.lower()),
                None,
            )
            if skill_spec.get("action") == "upgrade" and existing is not None:
                add_uses = int(skill_spec.get("add_uses", 1))
                existing.max_uses += add_uses
                existing.current_uses = existing.max_uses
                events.append(f"Lv.{lvl}: Upgraded {existing.name} (+{add_uses} use)")
            elif existing is None:
                rt_str = skill_spec.get("recharge_type", "short_rest")
                rt = RechargeType(rt_str) if rt_str in ("short_rest", "long_rest") else RechargeType.SHORT_REST
                uses = int(skill_spec.get("max_uses", 1))
                player.abilities.append(Ability(name=ab_name, recharge_type=rt, max_uses=uses, current_uses=uses))
                events.append(f"Lv.{lvl}: Unlocked Skill '{ab_name}' ({uses}/{rt_str.replace('_', ' ')})")

    return {
        "xp_gained": safe_xp,
        "gold_gained": safe_gold,
        "hp_gained": total_hp_gained,
        "leveled_up": player.level > old_level,
        "old_level": old_level,
        "new_level": player.level,
        "level_events": events,
        "xp_to_next": xp_for_next_level(player.level),
    }


LAST_STAND_DCS: Dict[str, int] = {
    "easy": 10,
    "normal": 10,
    "hard": 12,
    "deadly": 13,
}

RESCUE_GOLD_RATE = 0.25
RESCUE_MIN_FEE = 10
RESCUE_MAX_FEE = 75
RESCUE_RECOVERY_HOURS = 4


def get_last_stand_dc(difficulty: Optional[str] = "normal") -> int:
    """Returns the solo Last Stand DC (10+) scaled by dungeon difficulty."""
    return LAST_STAND_DCS[_norm_diff(difficulty)]


def apply_hub_rescue(
    party: List[Character],
    global_state: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Revives a fallen solo hero back at the Guildhall, charging a bounded gold rescue fee."""
    gold_lost = 0
    gold_left = 0
    hp_restored_to = 0
    max_hp = 0

    if party:
        hero = party[0]
        cur_gold = max(0, int(getattr(hero, "gold", 0)))
        if cur_gold > 0:
            raw_fee = int(round(cur_gold * RESCUE_GOLD_RATE))
            gold_lost = min(cur_gold, min(RESCUE_MAX_FEE, max(RESCUE_MIN_FEE, raw_fee)))
            hero.gold = cur_gold - gold_lost
        gold_left = max(0, int(getattr(hero, "gold", 0)))

        for p in party:
            p.hp = max(1, int(p.max_hp) // 2)
            p.condition = Condition.NORMAL
            p.zone = Zone.NEAR
            p.used_last_stand = False
            p.temp_buffs = {}
            p.reset_turn()

        hp_restored_to = hero.hp
        max_hp = hero.max_hp

    if isinstance(global_state, dict):
        TimeManager.advance_hours(global_state, RESCUE_RECOVERY_HOURS)
        global_state["current_phase"] = "HUB"
        global_state["current_quest_id"] = "hub"
        global_state["current_node_id"] = "hub_main"
        global_state["is_in_combat"] = False
        global_state["inspiration_hub_awarded"] = False
        global_state["inspiration_combat_awarded"] = False

    return {
        "gold_lost": gold_lost,
        "gold_left": gold_left,
        "hp_restored_to": hp_restored_to,
        "max_hp": max_hp,
        "hours_passed": RESCUE_RECOVERY_HOURS,
    }
