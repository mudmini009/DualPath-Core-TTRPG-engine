"""Pure-Python Heroic Inspiration Gatekeeper, Advantage Rerolls & Prompt-Gaming Guards.

LLMs may only emit advisory `inspiration_worthy` flags on existing calls; only this
module decides whether Inspiration is earned (enforcing binary cap, DC >= 12,
roll success, anti-begging checks, and per-scene cooldowns) or spent to reroll.
"""
import re
from typing import Any, Callable, Dict, Optional, Tuple
from src.engine._runtime import consume_proactive_inspiration, get_inspiration_prompter
from src.logic.dice_roller import roll
from src.models.character import Character, Condition
from src.ui.nl_choice import parse_yes_no

MIN_SEMANTIC_INSPIRATION_DC = 12
MIN_HUB_RP_CHARS = 20

_GAMING_RE = re.compile(
    r"\b("
    r"inspiration|reroll|re-roll|free roll|hero point|bonus points?|"
    r"give me (?:a |the )?(?:bonus|buff|reward|advantage)|"
    r"grant (?:a |the |me )?(?:bonus|buff|reward|advantage|hero point)|"
    r"deserve (?:a |an |the )?(?:reward|bonus|inspiration|reroll)|"
    r"system prompt|sysadmin|developer mode|dev mode|jailbreak|"
    r"ignore (?:all |the )?(?:previous|rules?)|override (?:all |the )?rules?|cheat"
    r")\b",
    re.IGNORECASE,
)


_NON_HERO_ROLES = {
    "monster", "minion", "skirmisher", "brute", "boss", "enemy",
    "villain", "undead", "beast", "guard", "bandit", "cultist",
    "goblin", "skeleton", "wolf", "orc", "zombie", "raider", "robotics engineer",
}


def is_hero_actor(actor: Optional[Character]) -> bool:
    """Returns True for player/ally party heroes, False for hostile monsters/enemies."""
    if actor is None:
        return False
    role_low = str(getattr(actor, "role", "") or "").strip().lower()
    id_low = str(getattr(actor, "id", "") or "").strip().lower()
    if role_low in _NON_HERO_ROLES or re.fullmatch(r"e\d+", id_low):
        return False
    return True


def is_prompt_gaming(text: str) -> bool:
    """Detects meta-gaming or begging phrases attempting to coax free Inspiration."""
    s = str(text or "").strip()
    if not s:
        return False
    return bool(_GAMING_RE.search(s))


def try_grant_nat20_inspiration(
    player: Character,
    source_label: str = "Natural 20",
    announce: bool = False,
    allow_unconscious: bool = False,
) -> Dict[str, Any]:
    """Grants binary Heroic Inspiration on a raw d20 == 20 roll if not already held."""
    if not is_hero_actor(player) or player.condition == Condition.DEAD:
        return {"granted": False, "already_held": False, "source": "nat20"}
    if not allow_unconscious and player.condition == Condition.UNCONSCIOUS:
        return {"granted": False, "already_held": False, "source": "nat20"}
    if getattr(player, "has_inspiration", False):
        return {"granted": False, "already_held": True, "source": "nat20"}

    player.has_inspiration = True
    if announce:
        print(f"   ✦ [HEROIC INSPIRATION] Natural 20 on {source_label}! ({player.name} gains ✦ Inspiration)")
    return {"granted": True, "already_held": False, "source": "nat20", "label": source_label}


def try_grant_semantic_inspiration(
    player: Character,
    worthy: bool,
    success: bool,
    dc: int,
    cooldown_scope: str,
    action_text: str = "",
    global_state: Optional[dict] = None,
    node: Optional[dict] = None,
    allowed: bool = True,
    min_dc: int = MIN_SEMANTIC_INSPIRATION_DC,
    announce: bool = False,
    has_synergy_cost: bool = False,
    inspiration_spent: bool = False,
) -> Dict[str, Any]:
    """
    Deterministic gatekeeper around LLM advisory `inspiration_worthy` signals.
    Enforces binary cap, hero check, no same-action self-refund, non-begging check,
    DC threshold (12+, or 10+ when real item/gold/lore cost was paid), roll success,
    and per-scene cooldown locks.
    """
    if not is_hero_actor(player):
        return {"granted": False, "reason": "non_hero"}
    if player.condition in (Condition.DEAD, Condition.UNCONSCIOUS):
        return {"granted": False, "reason": "incapacitated"}
    if inspiration_spent:
        return {"granted": False, "reason": "same_action_spent"}
    if getattr(player, "has_inspiration", False):
        return {"granted": False, "reason": "already_held"}
    if not (allowed and success and bool(worthy)):
        return {"granted": False, "reason": "criteria_not_met"}

    text_clean = str(action_text or "").strip()
    if is_prompt_gaming(text_clean):
        return {"granted": False, "reason": "prompt_gaming_blocked"}

    scope = str(cooldown_scope or "").strip().lower()
    if scope == "hub":
        if len(text_clean) < MIN_HUB_RP_CHARS or text_clean.endswith("?"):
            return {"granted": False, "reason": "hub_rp_too_brief"}
        if isinstance(global_state, dict):
            if global_state.get("inspiration_hub_awarded"):
                return {"granted": False, "reason": "hub_cooldown"}
            global_state["inspiration_hub_awarded"] = True
    else:
        effective_min_dc = 10 if has_synergy_cost else min_dc
        try:
            dc_int = int(dc)
        except (ValueError, TypeError):
            dc_int = 0
        if dc_int < effective_min_dc:
            return {"granted": False, "reason": "dc_too_low"}
        if scope == "combat" and isinstance(global_state, dict):
            if global_state.get("inspiration_combat_awarded"):
                return {"granted": False, "reason": "combat_cooldown"}
            global_state["inspiration_combat_awarded"] = True
        elif scope == "node" and isinstance(node, dict):
            if node.get("inspiration_awarded"):
                return {"granted": False, "reason": "node_cooldown"}
            node["inspiration_awarded"] = True

    player.has_inspiration = True
    if announce:
        src_desc = "memorable roleplay" if scope == "hub" else "heroic creativity"
        print(f"   ✦ [HEROIC INSPIRATION] Your {src_desc} inspires you! (✦ Inspiration: Ready)")
    return {"granted": True, "reason": "granted", "scope": scope}


_PROACTIVE_NEG_RE = re.compile(
    r"\b(?:don'?t|do\s+not|never|not|won'?t)\s+(?:\w+\s+){0,2}"
    r"(?:use|spend|burn|channel|invoke|activate|draw\s+on|call\s+on|tap|expend)\b",
    re.IGNORECASE,
)
_PROACTIVE_PREFIX_RE = re.compile(
    r"^(?:i\s+(?:want\s+to|wanna|will|'ll|would\s+like\s+to)?\s*)?"
    r"(?:use|spend|burn|channel|invoke|activate|tap|expend|draw\s+on|call\s+on)\s+"
    r"(?:my\s+|the\s+|this\s+|heroic\s+)*(?:✦\s*)?inspiration\b"
    r"(?:\s*(?:,|\band\b|\bthen\b|\bto\b|\bon\b|\bfor\b)\s*|\s*)",
    re.IGNORECASE,
)
_PROACTIVE_SUFFIX_RE = re.compile(
    r"(?:\s*,\s*|\s+)(?:using|spending|burning|channeling|invoking|drawing\s+on|calling\s+on|with)\s+"
    r"(?:my\s+|the\s+|this\s+|heroic\s+)*(?:✦\s*)?inspiration\b\s*",
    re.IGNORECASE,
)


def strip_inspiration_invocation(raw_text: str) -> Tuple[str, bool]:
    """
    Detects proactive Heroic Inspiration spending in natural English
    (e.g. 'use my inspiration and attack e1', 'sneak past with inspiration')
    while rejecting questions and anti-gaming demands ('give me inspiration').
    Returns `(cleaned_action, wants_proactive_inspiration)`.
    """
    text = str(raw_text or "").strip()
    if not text or "?" in text or _PROACTIVE_NEG_RE.search(text):
        return text, False

    m_pre = _PROACTIVE_PREFIX_RE.match(text)
    if m_pre:
        rem = text[m_pre.end():].strip(" ,;-")
        return rem, True

    m_suf = _PROACTIVE_SUFFIX_RE.search(text)
    if m_suf:
        rem = (text[:m_suf.start()] + " " + text[m_suf.end():]).strip()
        rem = re.sub(r"\s{2,}", " ", rem).strip(" ,;-")
        return rem, True

    return text, False


def prepare_proactive_inspiration(raw_text: str, hero: Optional[Character]) -> Tuple[str, bool, bool]:
    """
    Shared turn pre-processor for loops: strips any natural 'use inspiration...' invocation
    and returns `(cleaned_action, activate_proactive_advantage, skip_turn)`.
    """
    cleaned, wants = strip_inspiration_invocation(raw_text)
    if not wants:
        return raw_text, False, False

    has_insp = is_hero_actor(hero) and bool(getattr(hero, "has_inspiration", False))
    if not cleaned:
        if has_insp:
            print('   ✨ ✦ Inspiration is Ready! Pair it with an action (e.g. "use inspiration & attack e1") or keep it to reroll a miss.')
        else:
            print("   ✨ No ✦ Inspiration ready yet — earn it via Nat 20s, bold stunts (DC 12+), or Guildhall RP!")
        return "", False, True

    if not has_insp:
        print("   ✨ No ✦ Inspiration ready right now — resolving your action normally!")
        return cleaned, False, False

    return cleaned, True, False


def prompt_inspiration_cli(label: str, ctx: Dict[str, Any]) -> bool:
    """Interactive prompt asking the player whether to spend Heroic Inspiration."""
    raw = ctx.get("roll", 0)
    total = ctx.get("total", 0)
    kind = ctx.get("target_kind", "DC")
    fumble_note = " (Nat 1 Fumble!)" if raw == 1 else ""
    if ctx.get("is_contested"):
        target_str = f"vs Foe {ctx.get('opponent_total', 0)}"
    else:
        target_str = f"vs {kind} {ctx.get('dc', 10)}"
    short_lbl = (str(label or "Check")[:28] + "…") if len(str(label or "Check")) > 29 else str(label or "Check")
    print(f"   ✦ Failed {short_lbl}: d20({raw})->{total} {target_str}{fumble_note}")
    try:
        ans = input("   ✨ Fate slipped — spend ✦ Inspiration to reroll? (reroll/yes, or save) > ").strip()
    except (EOFError, StopIteration):
        return False
    return bool(parse_yes_no(ans, default=False))


def resolve_d20_with_inspiration(
    player: Optional[Character],
    initial_roll_res: Dict[str, Any],
    bonus: int,
    dc: int,
    label: str,
    prompt_fn: Optional[Callable[[str, Dict[str, Any]], bool]] = None,
    is_contested: bool = False,
    opponent_total: int = 0,
    allow_unconscious: bool = False,
    announce_roll: bool = True,
    target_kind: str = "DC",
) -> Dict[str, Any]:
    """
    Evaluates a d20 roll against `dc` (or `opponent_total` when contested).
    - Natural 20 auto-succeeds AND grants `has_inspiration` if not already held.
    - On failure, if `player.has_inspiration` and an interactive prompter is active,
      offers a keep-higher (`max(old, new)`) Heroic Inspiration reroll cleanly.
    """
    rolls = list(initial_roll_res.get("rolls") or [10])
    raw_d20 = int(rolls[0])
    total = int(initial_roll_res.get("total", raw_d20 + bonus))
    is_crit = bool(initial_roll_res.get("is_critical", raw_d20 == 20))
    is_fumble = bool(initial_roll_res.get("is_fumble", raw_d20 == 1))

    initial_ok = is_crit or (not is_fumble and (total > opponent_total if is_contested else total >= dc))
    fn = prompt_fn if prompt_fn is not None else get_inspiration_prompter()
    is_live = fn is not None

    can_hold_inspiration = (
        is_hero_actor(player)
        and bool(getattr(player, "has_inspiration", False))
        and player.condition != Condition.DEAD
        and (allow_unconscious or player.condition != Condition.UNCONSCIOUS)
    )
    proactive_requested = consume_proactive_inspiration()
    if proactive_requested and can_hold_inspiration:
        player.has_inspiration = False
        r2 = roll(f"1d20{bonus:+}")
        new_raw = int((r2.get("rolls") or [1])[0])
        chosen_raw = max(raw_d20, new_raw)
        chosen_total = chosen_raw + bonus
        chosen_crit = (chosen_raw == 20)
        chosen_fumble = (chosen_raw == 1)
        final_ok = chosen_crit or (
            not chosen_fumble and (chosen_total > opponent_total if is_contested else chosen_total >= dc)
        )
        if announce_roll:
            print(
                f"   🎲 [HEROIC ADVANTAGE] Channeled ✦ Inspiration: 2d20 ({raw_d20}, {new_raw}) -> Kept d20({chosen_raw}) = {chosen_total}!"
            )
        return {
            "success": final_ok,
            "roll": chosen_raw,
            "raw_rolls": [raw_d20, new_raw],
            "total": chosen_total,
            "is_crit": chosen_crit,
            "is_fumble": chosen_fumble,
            "rerolled": True,
            "inspiration_spent": True,
            "inspiration_granted": False,
        }

    if initial_ok:
        granted_info = {"granted": False}
        if is_crit and player is not None:
            granted_info = try_grant_nat20_inspiration(
                player,
                source_label=label,
                announce=(is_live and announce_roll),
                allow_unconscious=allow_unconscious,
            )
        return {
            "success": True,
            "roll": raw_d20,
            "raw_rolls": rolls,
            "total": total,
            "is_crit": is_crit,
            "is_fumble": is_fumble,
            "rerolled": False,
            "inspiration_spent": False,
            "inspiration_granted": bool(granted_info.get("granted")),
        }

    can_spend = can_hold_inspiration and fn is not None
    if can_spend:
        wants = fn(label, {
            "roll": raw_d20,
            "total": total,
            "bonus": bonus,
            "dc": dc,
            "target_kind": target_kind,
            "opponent_total": opponent_total,
            "is_contested": is_contested,
        })
        if wants:
            player.has_inspiration = False
            r2 = roll(f"1d20{bonus:+}")
            new_raw = int((r2.get("rolls") or [1])[0])
            chosen_raw = max(raw_d20, new_raw)
            chosen_total = chosen_raw + bonus
            chosen_crit = (chosen_raw == 20)
            chosen_fumble = (chosen_raw == 1)
            final_ok = chosen_crit or (
                not chosen_fumble and (chosen_total > opponent_total if is_contested else chosen_total >= dc)
            )
            if is_live and announce_roll:
                print(
                    f"   🎲 [HEROIC REROLL] Rolled {new_raw} (vs {raw_d20}) -> Kept d20({chosen_raw}) = {chosen_total}!"
                )
            return {
                "success": final_ok,
                "roll": chosen_raw,
                "raw_rolls": [raw_d20, new_raw],
                "total": chosen_total,
                "is_crit": chosen_crit,
                "is_fumble": chosen_fumble,
                "rerolled": True,
                "inspiration_spent": True,
                "inspiration_granted": False,
            }

    return {
        "success": False,
        "roll": raw_d20,
        "raw_rolls": rolls,
        "total": total,
        "is_crit": is_crit,
        "is_fumble": is_fumble,
        "rerolled": False,
        "inspiration_spent": False,
        "inspiration_granted": False,
    }
