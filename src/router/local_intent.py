"""Deterministic Pass-1 combat intent parser, combo rider guard, and offline fallback.

Eliminates LLM routing nondeterminism and API-outage soft-locks for clear Path A
combat commands while leaving creative stunts and social/environmental improvisations
open for Pass-2 Gemini + Arbiter adjudication.
"""
import re
from typing import Dict, List, Optional

_ORDINAL_TO_INDEX = {
    "first": 1, "1st": 1, "one": 1,
    "second": 2, "2nd": 2, "two": 2,
    "third": 3, "3rd": 3, "three": 3,
    "fourth": 4, "4th": 4, "four": 4,
}

_CREATIVE_CUE_RE = re.compile(
    r"\b("
    r"sand|chair|table|chandelier|bookshelf|oil|rope|rug|curtain|pillar|ceiling|wall|"
    r"bribe|gold|coins?|persuade|convince|intimidate|bluff|flirt|taunt|distract|"
    r"trip|shove|push|disarm|knock|pin|restrain|entangle|blind|deafen|pocket|"
    r"steal|negotiate|parley|surrender|pretend|fake|play dead|tie|lash|topple|"
    r"summon|all|everybody|everyone|"
    r"reality|dimension|universe|time|space|teleport|planet|sun|moon|mountain|gods?"
    r")\b",
    re.IGNORECASE,
)

_NEGATION_RE = re.compile(r"\b(don't|do not|never|not|stop|won't|wouldn't|shouldn't)\b", re.IGNORECASE)
_GREEDY_RE = re.compile(r"\b(twice|two times|three times|multiple)\b", re.IGNORECASE)

_FLEE_RE = re.compile(r"\b(flee|escape|run away|retreat from|bolt out)\b", re.IGNORECASE)
_DEFEND_RE = re.compile(
    r"\b(?:defend|dodge|brace|evade|parry|hunker\s+down|take\s+cover|"
    r"raise\s+(?:my\s+|the\s+)?shield|defensive\s+stance|guard\s+(?:up|myself)|on\s+guard)\b|"
    r"^(?:i\s+(?:will\s+|'ll\s+)?)?(?:guard|block)(?:\s+(?:myself|up|now))?$",
    re.IGNORECASE,
)
_CAST_RE = re.compile(
    r"\b(cast|spell|firebolt|fireball|lightning bolt|ice storm|meteor|arcane bolt|magic missile|eldritch|magic)\b",
    re.IGNORECASE,
)
_MAJOR_SPELLS = ("fireball", "lightning bolt", "ice storm", "meteor", "arcane storm", "chain lightning", "cone of cold")
_RANGED_WEAPON_RE = re.compile(r"\b(shoot|bow|longbow|shortbow|crossbow|arrow|arrows|sling|dart|hurl|throw)\b", re.IGNORECASE)
_ATTACK_RE = re.compile(
    r"\b(attack|hit|strike|stab|slash|swing|shoot|fire|throw|hurl|blast|punch|kick|headbutt|smash|cleave|thrust|impale|lunge|chop|slice|cut)\b",
    re.IGNORECASE,
)
_MOVE_RE = re.compile(r"\b(move|advance|retreat|fall back|back up|step|dash|walk|run|reposition)\b", re.IGNORECASE)
_ZONE_RE = re.compile(r"\b(NEAR|MID|FAR)\b", re.IGNORECASE)
_USE_VERB_RE = re.compile(r"\b(drink|sip|quaff|eat|gulp|use|apply|bandage|consume|throw)\b", re.IGNORECASE)
_STANDARD_ITEM_HINTS = (
    "greater healing potion", "healing potion", "health potion", "mana potion",
    "antidote vial", "antidote", "alchemist firebomb", "smoke bomb", "firebomb",
    "potion", "elixir", "bomb", "grenade", "bandage", "ration", "scroll", "redbull",
)

_ATTACK_RIDER_ABILITIES = {"smite"}


def parse_toon_abilities(toon_context: str) -> List[str]:
    """Extracts owned ability names from TOON `players[N]` CSV rows or `abilities:[...]`."""
    if not toon_context:
        return []
    names: List[str] = []
    m = re.search(r"abilities:\[([^\]]*)\]", toon_context)
    if m:
        for part in m.group(1).split("|"):
            cleaned = re.sub(r"\([^)]*\)$", "", part.strip()).strip()
            if cleaned and cleaned not in names:
                names.append(cleaned)
        if names:
            return names

    for m_brk in re.finditer(r"\[([^\]]+)\]", toon_context):
        content = m_brk.group(1)
        if re.search(r"\(\d+/\d+\)", content):
            for part in content.split("|"):
                cleaned = re.sub(r"\([^)]*\)$", "", part.strip()).strip()
                if cleaned and cleaned not in names:
                    names.append(cleaned)
    return names


def _parse_valid_enemy_map(toon_context: str) -> Dict[str, str]:
    valid: Dict[str, str] = {}
    if not toon_context:
        return valid
    for line in toon_context.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("valid_enemy_ids:"):
            for entry in stripped.split(":", 1)[1].split("|"):
                if ":" in entry:
                    eid, ename = entry.split(":", 1)
                    if eid.strip():
                        valid[eid.strip().lower()] = ename.strip()
            if valid:
                return valid
    in_enemies = False
    for line in toon_context.splitlines():
        stripped = line.strip()
        if stripped.startswith("enemies["):
            in_enemies = True
            continue
        if in_enemies:
            if not stripped or ":" in stripped:
                break
            parts = [p.strip() for p in stripped.split(",")]
            if len(parts) >= 2:
                cond = parts[-1].upper() if len(parts) >= 5 else "NORMAL"
                if parts[0].strip() and cond not in ("DEAD", "UNCONSCIOUS", "PACIFIED"):
                    valid[parts[0].strip().lower()] = parts[1].strip()
    return valid


def _extract_target_phrase(user_input: str, valid_map: Dict[str, str]) -> Optional[str]:
    """Resolves explicit short ID, matching enemy name/ordinal, or unlisted monster noun cleanly."""
    low = (user_input or "").lower()
    if not valid_map:
        m = re.search(r"\b(?:the|a|an)\s+([a-z][a-z_-]{2,})\b", low)
        return m.group(1) if m else None

    # 1. Explicit enemy short ID (`e1`, `e2`)
    id_m = re.search(r"\b(e\d+)\b", low)
    if id_m:
        return id_m.group(1)

    # 2. Exact / substring match against active enemy names (+ ordinal like `goblin 2` / `second goblin`)
    for ord_word, idx in _ORDINAL_TO_INDEX.items():
        m_ord = re.search(rf"\b{ord_word}\s+([a-z][a-z_-]{{2,}})\b", low)
        if m_ord:
            noun = m_ord.group(1)
            matched = [eid for eid, nm in valid_map.items() if noun in nm.lower()]
            if 1 <= idx <= len(matched):
                return matched[idx - 1]
            return f"{ord_word} {noun}"

    for eid, nm in valid_map.items():
        nm_low = nm.lower()
        m_num = re.search(rf"\b{re.escape(nm_low)}\s+#?(\d+)\b", low)
        if m_num:
            return f"{nm} {m_num.group(1)}"

    for eid, nm in valid_map.items():
        nm_low = nm.lower()
        if re.search(rf"\b{re.escape(nm_low)}\b", low):
            return eid
        # Match distinct word in multi-word enemy name (e.g. "ambusher" -> "Goblin Ambusher")
        for tok in re.findall(r"[a-z]{3,}", nm_low):
            if re.search(rf"\b{re.escape(tok)}\b", low):
                return eid

    # 3. Check if player named an explicit unlisted creature (e.g. "dragon") -> preserve for engine DENY
    stripped_gear = re.sub(
        r"\b(?:(?:my|the|an?)\s+)?(?:sword|bow|longbow|shortbow|crossbow|arrow|arrows|bolt|bolts|dart|darts|greatsword|dagger|blade|warhammer|staff|axe|magic|spell|fist|fists|feet|face|bomb|firebomb|flask|grenade|potion|ration|bandage|scroll)\b",
        "",
        low,
    )
    m_prep = re.search(
        r"\b(?:at|on|against|toward|towards)\s+(?:an?|the\s+)?([a-z][a-z_-]{2,})\b|\b(?:the|an?)\s+([a-z][a-z_-]{2,})\b",
        stripped_gear,
    )
    generic_nouns = {"enemy", "foe", "monster", "creature", "target", "opponent", "him", "her", "them", "zone", "near", "mid", "far", "afar"}
    if m_prep:
        noun = m_prep.group(1) or m_prep.group(2)
        if noun and noun not in generic_nouns and noun not in ("with", "from", "into", "using"):
            # Could be an ordinal like "dragon 1"
            m_drag = re.search(rf"\b{re.escape(noun)}\s+\d+\b", low)
            return m_drag.group(0) if m_drag else noun

    return next(iter(valid_map.keys()))


def _extract_item_phrase(user_input: str) -> str:
    low = (user_input or "").lower().strip()
    for known in _STANDARD_ITEM_HINTS:
        if re.search(rf"\b{re.escape(known)}\b", low):
            return known
    m = re.search(r"\b(?:drink|sip|quaff|eat|gulp|use|apply|consume|throw|read)\s+(?:my\s+|the\s+|a\s+|an\s+)?([a-z][a-z\s_-]{1,30}?)(?:\s+(?:at|on|to)\b|[.!?]|$)", low)
    if m:
        return m.group(1).strip()
    return low


def local_combat_first_pass(user_input: str, toon_context: str) -> Optional[dict]:
    """
    Fast deterministic Pass-1 classifier for standard single-action combat commands.
    Returns None for creative/ambiguous/compound prompts so Gemini + Arbiter handle them.
    """
    text = (user_input or "").strip()
    if not text:
        return None
    low = text.lower()

    if _NEGATION_RE.search(low) or _GREEDY_RE.search(low):
        return None
    if _CREATIVE_CUE_RE.search(low):
        return None
    # Fast deterministic MOVE + DEFEND combo (`"move FAR and defend"`, `"step back to MID and brace"`)
    if _DEFEND_RE.search(low) and _MOVE_RE.search(low) and _ZONE_RE.search(text) and not _ATTACK_RE.search(low) and not _CAST_RE.search(low):
        zones_c = _ZONE_RE.findall(text)
        dest_c = re.search(r"\b(?:to|toward|towards|into)\s+(?:the\s+)?(NEAR|MID|FAR)\b", text, re.IGNORECASE)
        m_zone = (dest_c.group(1) if dest_c else zones_c[-1]).upper()
        return {"type": "FIXED_COMBO", "move_target": m_zone, "action_order": ["MOVE", "DEFEND"]}

    # Leave explicit multi-clause combos (`and` / `then`) for Pass-2 FIXED_COMBO + rider guard
    if re.search(r"\b(and|then)\b", low) or "," in low:
        return None

    valid_map = _parse_valid_enemy_map(toon_context)
    owned_abilities = parse_toon_abilities(toon_context)

    # 1. FLEE
    if _FLEE_RE.search(low) and "far" not in low:
        return {"type": "FIXED", "command": "FLEE"}

    # 1b. DEFEND / DODGE
    if _DEFEND_RE.search(low) and not _ATTACK_RE.search(low) and not _CAST_RE.search(low):
        return {"type": "FIXED", "command": "DEFEND"}

    # 2. Owned class abilities BEFORE generic USE (`"use Second Wind"` != `USE`)
    for ab_name in owned_abilities:
        ab_low = ab_name.lower()
        if ab_low == "spells":
            continue
        if re.search(rf"\b{re.escape(ab_low)}\b", low):
            if ab_low in _ATTACK_RIDER_ABILITIES:
                return {
                    "type": "FIXED",
                    "command": "ATTACK",
                    "target": _extract_target_phrase(text, valid_map) or "e1",
                    "attack_type": "melee",
                    "ability_name": ab_name,
                }
            tgt = _extract_target_phrase(text, valid_map)
            # Check explicit self/ally words for heal/utility skills
            if re.search(r"\b(me|myself|self|ally|friend|companion|partner)\b", low) or ab_low in (
                "second wind", "sacred shield", "sanctuary heal", "hunter's mend", "lay on hands"
            ):
                tgt = "player1"
            elif ab_low == "pray" and not re.search(r"\b(at|on|enemy|e\d+|goblin|orc|cultist|bandit|undead|skeleton|boss)\b", low):
                tgt = "player1"
            return {
                "type": "FIXED",
                "command": "ABILITY",
                "ability_name": ab_name,
                "target": tgt or "player1",
            }

    # 3. MOVE (pure positioning — prefer destination after "to/toward/into", else last mentioned zone)
    zones_found = _ZONE_RE.findall(text)
    if _MOVE_RE.search(low) and zones_found and not _ATTACK_RE.search(low) and not _CAST_RE.search(low):
        dest_m = re.search(r"\b(?:to|toward|towards|into)\s+(?:the\s+)?(NEAR|MID|FAR)\b", text, re.IGNORECASE)
        target_zone = (dest_m.group(1) if dest_m else zones_found[-1]).upper()
        return {"type": "FIXED", "command": "MOVE", "target": target_zone}

    # 4. CAST (spells / magic)
    if _CAST_RE.search(low):
        tgt = _extract_target_phrase(text, valid_map) or "e1"
        spell_name = "Arcane Bolt"
        for kw in ("firebolt", "fireball", "lightning bolt", "ice storm", "arcane bolt", "magic missile"):
            if kw in low:
                spell_name = kw.title()
                break
        res = {"type": "FIXED", "command": "CAST", "spell_name": spell_name, "target": tgt}
        if any(sp in low for sp in _MAJOR_SPELLS) and any(a.lower() == "spells" for a in owned_abilities):
            res["ability_name"] = "Spells"
        return res

    # 5. USE (consumables & bombs; note "throw dagger" is an ATTACK, "throw bomb" is USE)
    is_bomb = bool(re.search(r"\b(bomb|grenade|flask|smoke bomb)\b", low))
    is_consumable_phrase = is_bomb or (
        bool(_USE_VERB_RE.search(low) or "read" in low)
        and any(re.search(rf"\b{re.escape(h)}\b", low) for h in _STANDARD_ITEM_HINTS)
    )
    if is_consumable_phrase:
        item_name = _extract_item_phrase(text)
        has_prep_tgt = bool(re.search(r"\b(at|on|against|toward|towards)\b", low))
        if is_bomb:
            if has_prep_tgt or any(re.search(rf"\b{re.escape(nm.lower())}\b", low) for nm in valid_map.values()):
                tgt = _extract_target_phrase(text, valid_map)
            else:
                tgt = next(iter(valid_map.keys()), "player1")
        else:
            tgt = _extract_target_phrase(text, valid_map) if (" at " in low or " on " in low) else "player1"
            if tgt and tgt not in valid_map:
                tgt = "player1"
        return {
            "type": "FIXED",
            "command": "USE",
            "item_name": item_name,
            "target": tgt or "player1",
        }

    # 6. ATTACK (melee / ranged weapon strikes)
    if _ATTACK_RE.search(low):
        is_ranged = bool(_RANGED_WEAPON_RE.search(low))
        atk_type = "ranged" if is_ranged else "melee"
        return {
            "type": "FIXED",
            "command": "ATTACK",
            "attack_type": atk_type,
            "target": _extract_target_phrase(text, valid_map) or "e1",
        }

    return None


def attach_combo_riders(decision: dict, user_input: str, toon_context: str) -> dict:
    """Restores dropped ability riders (e.g. `Smite`, leveled `Spells`) onto `FIXED_COMBO`."""
    if not isinstance(decision, dict) or decision.get("type") != "FIXED_COMBO":
        return decision
    low = (user_input or "").lower()
    owned = parse_toon_abilities(toon_context)

    if not decision.get("ability_name"):
        for ab in owned:
            ab_low = ab.lower()
            if ab_low == "spells":
                if any(sp in low for sp in _MAJOR_SPELLS):
                    decision["ability_name"] = "Spells"
                    break
            elif re.search(rf"\b{re.escape(ab_low)}\b", low):
                decision["ability_name"] = ab
                if ab_low not in _ATTACK_RIDER_ABILITIES:
                    order = [str(x).upper() for x in (decision.get("action_order") or ["MOVE", "ABILITY"])]
                    if "ABILITY" not in order and "ATTACK" in order:
                        decision["action_order"] = ["ABILITY" if x == "ATTACK" else x for x in order]
                break
    return decision


def offline_combat_fallback(user_input: str, toon_context: str) -> dict:
    """Non-LLM emergency combat router used when Gemini throws an exception."""
    local = local_combat_first_pass(user_input, toon_context)
    if local is not None:
        return local

    text = (user_input or "").strip()
    low = text.lower()
    if _NEGATION_RE.search(low) or _GREEDY_RE.search(low) or _CREATIVE_CUE_RE.search(low):
        return {"type": "UNKNOWN", "message": "Offline fallback could not parse that creative combat input."}
    valid_map = _parse_valid_enemy_map(toon_context)
    zone_m = _ZONE_RE.search(text)

    if zone_m and (_ATTACK_RE.search(low) or _CAST_RE.search(low) or "smite" in low):
        cmd2 = "CAST" if _CAST_RE.search(low) else "ATTACK"
        combo = {
            "type": "FIXED_COMBO",
            "move_target": zone_m.group(1).upper(),
            "attack_target": _extract_target_phrase(text, valid_map) or "e1",
            "attack_type": "ranged" if _RANGED_WEAPON_RE.search(low) else "melee",
            "action_order": ["MOVE", cmd2],
        }
        return attach_combo_riders(combo, text, toon_context)

    if _FLEE_RE.search(low):
        return {"type": "FIXED", "command": "FLEE"}
    if _DEFEND_RE.search(low) and not _ATTACK_RE.search(low) and not _CAST_RE.search(low):
        if zone_m and _MOVE_RE.search(low):
            return {"type": "FIXED_COMBO", "move_target": zone_m.group(1).upper(), "action_order": ["MOVE", "DEFEND"]}
        return {"type": "FIXED", "command": "DEFEND"}
    if _MOVE_RE.search(low) and zone_m:
        return {"type": "FIXED", "command": "MOVE", "target": zone_m.group(1).upper()}
    if "potion" in low or "elixir" in low or "antidote" in low or "bomb" in low:
        return {"type": "FIXED", "command": "USE", "item_name": _extract_item_phrase(text), "target": "player1"}
    if _ATTACK_RE.search(low):
        return {"type": "FIXED", "command": "ATTACK", "attack_type": "ranged" if _RANGED_WEAPON_RE.search(low) else "melee", "target": _extract_target_phrase(text, valid_map) or "e1"}

    return {"type": "UNKNOWN", "message": "Offline fallback could not parse that combat input."}
