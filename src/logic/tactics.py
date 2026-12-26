"""Pure-Python Tactical Defense (DEFEND/DODGE), Boss Telegraph, Interrupt & Enrage Core.

`TacticianAgent` proposes themed Boss moves and target zones in TOON; ONLY this
module enforces cooldowns, DC/damage bounds, condition whitelists, interrupts,
DEFEND bonuses (+4 AC & Save Advantage), and Phase-2 Enrage transitions.
"""
import re
from typing import Any, Dict, List, Optional
from src.logic.dice_roller import roll
from src.models.character import Character, Condition, Stat, Zone

DEFEND_AC_BONUS = 4
PHASE1_TELEGRAPH_DC = 13
PHASE2_TELEGRAPH_DC = 14
PHASE1_TELEGRAPH_DICE = "2d6"
PHASE2_TELEGRAPH_DICE = "2d8"
ENRAGE_ATTACK_BONUS = 2

ALLOWED_ZONES = {"NEAR", "MID", "FAR"}
ALLOWED_SAVE_STATS = {"PHYS", "MENT", "SOC"}
ALLOWED_TELEGRAPH_CONDITIONS = {"PRONE", "BLINDED", "RESTRAINED"}
INTERRUPT_CONDITIONS = {
    Condition.STUNNED,
    Condition.PRONE,
    Condition.BLINDED,
    Condition.RESTRAINED,
}

_FALLBACK_THEMES = (
    (("undead", "lich", "bone", "skeleton", "wraith", "regent", "hollow", "shadow"), "Necrotic Wave", "MENT", "BLINDED"),
    (("ember", "cinder", "pyro", "flame", "fire", "ash", "magma", "inferno"), "Cinder Nova", "PHYS", "PRONE"),
    (("cyber", "mech", "drone", "chrome", "neon", "synth", "shogun"), "Plasma Sweep", "PHYS", "BLINDED"),
    (("yaksha", "naga", "asura", "garuda", "thai", "thunder", "storm"), "Vajra Shockwave", "PHYS", "PRONE"),
    (("goblin", "bandit", "orc", "warlord", "captain", "iron", "mine"), "Warlord Cleave", "PHYS", "PRONE"),
)


def is_boss_actor(actor: Optional[Character]) -> bool:
    return actor is not None and str(getattr(actor, "role", "") or "").strip().lower() == "boss"


def is_defending(actor: Optional[Character]) -> bool:
    if actor is None:
        return False
    buffs = getattr(actor, "temp_buffs", None) or {}
    return int(buffs.get("defend_ac_bonus", 0)) > 0 or int(buffs.get("defend_save_adv", 0)) > 0


def is_enraged(actor: Optional[Character]) -> bool:
    if actor is None:
        return False
    buffs = getattr(actor, "temp_buffs", None) or {}
    return int(buffs.get("enraged", 0)) > 0


def apply_defend_stance(actor: Character) -> Dict[str, Any]:
    """Activates DEFEND/DODGE (+4 AC & Advantage on next Saving Throw until next turn)."""
    if actor.condition in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.STUNNED):
        return {
            "ok": False,
            "message": f"{actor.name} is {actor.condition.name} and cannot take a defensive stance!",
        }
    if not isinstance(getattr(actor, "temp_buffs", None), dict):
        actor.temp_buffs = {}
    actor.temp_buffs["defend_ac_bonus"] = DEFEND_AC_BONUS
    actor.temp_buffs["defend_save_adv"] = 1
    actor.has_acted = True
    return {
        "ok": True,
        "ac_bonus": DEFEND_AC_BONUS,
        "message": (
            f"🛡️ {actor.name} raises their guard and braces! "
            f"(+{DEFEND_AC_BONUS} AC & Advantage on next Saving Throw until next turn)"
        ),
    }


def clear_defend_stance(actor: Optional[Character]) -> bool:
    """Clears active DEFEND/DODGE buffs at the start of the hero's next turn or combat end."""
    if actor is None or not isinstance(getattr(actor, "temp_buffs", None), dict):
        return False
    ac = actor.temp_buffs.pop("defend_ac_bonus", 0)
    adv = actor.temp_buffs.pop("defend_save_adv", 0)
    return bool(ac or adv)


def check_and_trigger_enrage(boss: Optional[Character]) -> Optional[Dict[str, Any]]:
    """
    Triggers Phase-2 Enrage ONCE when a living Boss drops to <= 50% Max HP.
    Grants +2 Attack/Damage, upgrades upcoming telegraphs (2d8 / DC 14),
    and shakes off PRONE/RESTRAINED once on transition.
    """
    if not is_boss_actor(boss):
        return None
    if boss.hp <= 0 or boss.max_hp <= 0:
        return None
    if boss.condition in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED):
        return None
    if is_enraged(boss):
        return None
    if boss.hp > boss.max_hp * 0.5:
        return None

    if not isinstance(getattr(boss, "temp_buffs", None), dict):
        boss.temp_buffs = {}
    boss.temp_buffs["enraged"] = 1
    boss.temp_buffs["enrage_telegraph_ready"] = 1
    boss.temp_buffs["attack_bonus"] = int(boss.temp_buffs.get("attack_bonus", 0)) + ENRAGE_ATTACK_BONUS

    cleared_cond = None
    if boss.condition in (Condition.PRONE, Condition.RESTRAINED):
        cleared_cond = boss.condition.name
        boss.condition = Condition.NORMAL

    return {
        "triggered": True,
        "boss_name": boss.name,
        "hp": boss.hp,
        "max_hp": boss.max_hp,
        "attack_bonus_added": ENRAGE_ATTACK_BONUS,
        "cleared_condition": cleared_cond,
    }


def _clean_short_text(raw: Any, fallback: str, max_len: int) -> str:
    txt = re.sub(r"[\r\n|]+", " ", str(raw or "")).strip()
    txt = re.sub(r"\s{2,}", " ", txt)
    if not txt:
        return fallback
    return (txt[: max_len - 1].rstrip() + "…") if len(txt) > max_len else txt


def default_boss_telegraph(
    boss: Character,
    party: List[Character],
    target_zone_override: Optional[str] = None,
) -> Dict[str, Any]:
    """Deterministic themed Boss telegraph fallback when offline or unguided."""
    living = [p for p in (party or []) if p.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)]
    if target_zone_override and str(target_zone_override).upper() in ALLOWED_ZONES:
        target_zone = str(target_zone_override).upper()
    elif living:
        target_zone = living[0].zone.name
    else:
        target_zone = boss.zone.name

    name_low = f"{boss.name} {getattr(boss, 'lore', '')}".lower()
    move_name = "Tremor Slam" if target_zone == boss.zone.name else "Dread Pulse"
    save_stat = "PHYS" if target_zone == boss.zone.name else "MENT"
    cond_name = "PRONE" if save_stat == "PHYS" else "BLINDED"
    for keywords, m_name, s_stat, c_name in _FALLBACK_THEMES:
        if any(kw in name_low for kw in keywords):
            move_name, save_stat, cond_name = m_name, s_stat, c_name
            break

    enraged = is_enraged(boss)
    dc = PHASE2_TELEGRAPH_DC if enraged else PHASE1_TELEGRAPH_DC
    dice = PHASE2_TELEGRAPH_DICE if enraged else PHASE1_TELEGRAPH_DICE
    cue = f"{boss.name} draws power and locks {move_name} onto the {target_zone} zone — strike next turn!"
    return {
        "move_name": move_name,
        "target_zone": target_zone,
        "save_stat": save_stat,
        "dc": dc,
        "damage_dice": dice,
        "condition": cond_name,
        "cue": cue,
    }


def can_boss_telegraph(boss: Character, round_number: int) -> bool:
    """Pure-Python fairness cooldown: Boss cannot telegraph on back-to-back turns (except first turn after Enrage)."""
    if not is_boss_actor(boss):
        return False
    if getattr(boss, "telegraph", None):
        return False
    buffs = getattr(boss, "temp_buffs", None) or {}
    if int(buffs.get("enrage_telegraph_ready", 0)) > 0:
        return True
    last_r = int(buffs.get("last_telegraph_round", 0))
    if round_number < 2 and last_r == 0:
        return False
    return (round_number - last_r) >= 2


def validate_boss_plan(
    raw_plan: Optional[Dict[str, Any]],
    boss: Character,
    party: List[Character],
    round_number: int = 1,
) -> Dict[str, Any]:
    """
    Validates and clamps TacticianAgent's TOON decision into safe, bounded Lite 5e rules.
    Returns `{"decision": "TELEGRAPH"|"ATTACK", "telegraph": dict|None, "cue": str}`.
    """
    plan = raw_plan if isinstance(raw_plan, dict) else {}
    raw_dec = str(plan.get("decision") or "").strip().upper()
    allow_tele = can_boss_telegraph(boss, round_number)
    buffs = getattr(boss, "temp_buffs", None) or {}
    force_enrage_tele = int(buffs.get("enrage_telegraph_ready", 0)) > 0

    if not allow_tele:
        decision = "ATTACK"
    elif force_enrage_tele:
        decision = "TELEGRAPH"
    elif raw_dec in ("TELEGRAPH", "CHARGE", "SPECIAL"):
        decision = "TELEGRAPH"
    elif raw_dec in ("ATTACK", "STRIKE"):
        decision = "ATTACK"
    else:
        # Deterministic cadence when offline / malformed: charge on even rounds >= 2
        decision = "TELEGRAPH" if (round_number >= 2 and round_number % 2 == 0) else "ATTACK"

    if decision != "TELEGRAPH":
        cue = _clean_short_text(plan.get("cue"), "", 140)
        return {"decision": "ATTACK", "telegraph": None, "cue": cue}

    # Build sanitized & strictly clamped Telegraph payload
    living = [p for p in (party or []) if p.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)]
    raw_zone = str(plan.get("target_zone") or "").strip().upper()
    if raw_zone not in ALLOWED_ZONES:
        raw_zone = living[0].zone.name if living else boss.zone.name

    fallback = default_boss_telegraph(boss, party, target_zone_override=raw_zone)

    raw_stat = str(plan.get("save_stat") or "").strip().upper()
    save_stat = raw_stat if raw_stat in ALLOWED_SAVE_STATS else fallback["save_stat"]

    raw_cond = str(plan.get("condition") or "").strip().upper()
    cond_name = raw_cond if raw_cond in ALLOWED_TELEGRAPH_CONDITIONS else fallback["condition"]

    enraged = is_enraged(boss)
    dc = PHASE2_TELEGRAPH_DC if enraged else PHASE1_TELEGRAPH_DC
    damage_dice = PHASE2_TELEGRAPH_DICE if enraged else PHASE1_TELEGRAPH_DICE
    move_name = _clean_short_text(plan.get("move_name"), fallback["move_name"], 28)
    cue = _clean_short_text(
        plan.get("cue"),
        f"{boss.name} winds up {move_name} targeting [{raw_zone}] — next turn!",
        140,
    )

    telegraph = {
        "move_name": move_name,
        "target_zone": raw_zone,
        "save_stat": save_stat,
        "dc": dc,
        "damage_dice": damage_dice,
        "condition": cond_name,
        "cue": cue,
    }
    return {"decision": "TELEGRAPH", "telegraph": telegraph, "cue": cue}


def try_interrupt_telegraph(
    target: Optional[Character],
    condition_applied: Optional[Condition] = None,
    is_crit: bool = False,
    force_interrupt: bool = False,
    source_label: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Shatters an active Boss telegraph when the hero lands a Crit, applies an
    interrupting condition (STUNNED/PRONE/BLINDED/RESTRAINED), drops/pacifies
    the Boss, or succeeds an explicit interrupt stunt.
    """
    if target is None or not isinstance(getattr(target, "telegraph", None), dict):
        return None

    down_or_pacified = target.condition in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED)
    cond_hit = condition_applied in INTERRUPT_CONDITIONS or target.condition in INTERRUPT_CONDITIONS
    if not (force_interrupt or is_crit or cond_hit or down_or_pacified):
        return None

    tele = target.telegraph
    target.telegraph = None
    if down_or_pacified:
        return None  # Boss already defeated/pacified; no separate interrupt fanfare needed

    if is_crit:
        cause = "Critical Hit"
    elif condition_applied in INTERRUPT_CONDITIONS:
        cause = condition_applied.name
    elif force_interrupt:
        cause = source_label or "Tactical Stunt"
    else:
        cause = target.condition.name

    staggered = False
    if target.condition == Condition.NORMAL and target.hp > 0:
        target.condition = Condition.PRONE
        staggered = True

    return {
        "interrupted": True,
        "boss_name": target.name,
        "move_name": tele.get("move_name", "Heavy Attack"),
        "target_zone": tele.get("target_zone", target.zone.name),
        "cause": cause,
        "staggered": staggered,
    }


def resolve_boss_telegraph_unleash(
    boss: Character,
    party: List[Character],
    round_number: int = 1,
) -> Dict[str, Any]:
    """
    Unleashes a Boss's locked telegraphed attack on its target zone.
    Heroes who moved out of `target_zone` cleanly evade for 0 damage!
    """
    from src.logic.rules_engine import RulesEngine

    tele = getattr(boss, "telegraph", None)
    if not isinstance(tele, dict):
        return {"unleashed": False, "logs": []}

    boss.telegraph = None
    if not isinstance(getattr(boss, "temp_buffs", None), dict):
        boss.temp_buffs = {}
    boss.temp_buffs["last_telegraph_round"] = int(round_number)
    if str(tele.get("damage_dice") or "") == PHASE2_TELEGRAPH_DICE:
        boss.temp_buffs.pop("enrage_telegraph_ready", None)

    move_name = str(tele.get("move_name") or "Heavy Strike")
    t_zone_name = str(tele.get("target_zone") or boss.zone.name).upper()
    if t_zone_name not in ALLOWED_ZONES:
        t_zone_name = boss.zone.name
    target_zone = Zone[t_zone_name]

    stat_name = str(tele.get("save_stat") or "PHYS").upper()
    save_stat = Stat[stat_name] if stat_name in ALLOWED_SAVE_STATS else Stat.PHYS

    cond_name = str(tele.get("condition") or "").upper()
    fail_cond = Condition[cond_name] if cond_name in ALLOWED_TELEGRAPH_CONDITIONS else None

    enraged = is_enraged(boss)
    dc = max(10, min(18, int(tele.get("dc") or (PHASE2_TELEGRAPH_DC if enraged else PHASE1_TELEGRAPH_DC))))
    dice_expr = str(tele.get("damage_dice") or (PHASE2_TELEGRAPH_DICE if enraged else PHASE1_TELEGRAPH_DICE))
    if dice_expr not in (PHASE1_TELEGRAPH_DICE, PHASE2_TELEGRAPH_DICE):
        dice_expr = PHASE2_TELEGRAPH_DICE if enraged else PHASE1_TELEGRAPH_DICE

    victims = [
        p for p in (party or [])
        if p.condition not in (Condition.DEAD, Condition.UNCONSCIOUS) and p.zone == target_zone
    ]

    logs: List[str] = []
    if not victims:
        logs.append(
            f"💨 [DODGED TELEGRAPH] {boss.name} unleashes {move_name} across [{t_zone_name}], "
            f"blasting empty stone — you slipped clear for 0 damage!"
        )
        return {
            "unleashed": True,
            "evaded_all": True,
            "move_name": move_name,
            "target_zone": t_zone_name,
            "logs": logs,
        }

    stat_mod = int(boss.stats.get(save_stat, 0))
    enrage_bonus = int((getattr(boss, "temp_buffs", None) or {}).get("attack_bonus", 0))
    for hero in victims:
        dmg = max(2, roll(dice_expr)["total"] + stat_mod + enrage_bonus)
        save_res = RulesEngine.resolve_saving_throw(
            hero,
            save_stat,
            dc=dc,
            damage=dmg,
            half_on_save=True,
            on_fail_condition=fail_cond,
            source_name=f"{boss.name}'s {move_name}",
        )
        cond_txt = f" and became {save_res['condition_applied']}" if save_res.get("condition_applied") else ""
        adv_txt = " [Defend Adv!]" if save_res.get("used_defend_advantage") else ""
        verb = "braced through" if save_res["success"] else "was hammered by"
        logs.append(
            f"🎲 [SAVING THROW] {boss.name} unleashes {move_name} in [{t_zone_name}]! "
            f"{save_res['target_name']} {verb} it ({save_res['stat']} Save "
            f"{save_res['total']} vs DC {save_res['dc']}{adv_txt}) for {save_res['damage_taken']} damage{cond_txt}."
        )
        if hero.condition in (Condition.DEAD, Condition.UNCONSCIOUS):
            logs.append(f"   ⚠️ {hero.name} has fallen!")

    return {
        "unleashed": True,
        "evaded_all": False,
        "move_name": move_name,
        "target_zone": t_zone_name,
        "logs": logs,
    }
