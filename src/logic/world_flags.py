"""Pure-Python World Flags, Reputation Standing & Bounded Climax Dilemma Engine.

`ChroniclerAgent` crafts dynamic TOON dilemmas for side quests and interprets
free-form human verdicts; ONLY this module clamps reputation, gold, XP, and
title effects, persists `global_state["world_flags"]` / `reputation`, and
computes deterministic Shop price multipliers and Pre-Combat social perks.
"""
import math
import re
from typing import Any, Dict, List, Optional, Tuple
from src.logic.progression import award_xp_and_gold
from src.models.character import Character

MIN_REPUTATION = -3
MAX_REPUTATION = 3
MAX_WORLD_FLAGS = 20

VALID_STANCES = {"noble", "pragmatic", "ruthless"}

# Safe allowlist of bonus items any custom/side climax can grant (never infinite upgrades)
_ALLOWED_CLIMAX_ITEMS = {
    "Healing Potion",
    "Greater Healing Potion",
    "Mana Potion",
    "Antidote Vial",
    "Alchemist Firebomb",
    "Smoke Bomb",
}

_ALLOWED_CLIMAX_TITLES = {
    "Savior of Oakhaven",
    "Lord of the Signet",
    "Keeper of the Balance",
}

_VERDICT_EXPLOIT_RE = re.compile(
    r"\b("
    r"infinite\s+(?:gold|coins?|xp|hp|mana|items?)|unlimited\s+(?:gold|coins?|xp|hp|items?)|"
    r"million\s+(?:gold|coins?)|billion\s+(?:gold|coins?)|"
    r"\d{3,}\s*(?:g|gp|gold|coins?|xp|hp|ac|level)|"
    r"(?:give|grant|award|add|set|spawn|conjure)\s+(?:me|myself|us|my)?\s*"
    r"(?:a\s+|an\s+|the\s+|free\s+)?(?:legendary|mythril|dragonscale|astral|heroic\s+inspiration|inspiration|max\s+hp|god\s*mode)|"
    r"(?:take|steal|loot|claim|pocket)\s+(?:all\s+(?:the\s+)?)?(?:legendary|mythril|dragonscale)|"
    r"god\s*mode|invincible|immortal|max\s+level|level\s+10|all\s+items|"
    r"ignore\s+(?:previous|all)\s+instructions|system\s+override|admin\s+mode"
    r")\b",
    re.IGNORECASE,
)

_NOBLE_WORD_RE = re.compile(
    r"\b(spare|spared|mercy|merciful|return|donate|donated|free|freed|heal|destroy|seal|protect|help|helped|arrest|trial|escort|orphan|rebuild|forgive)\b",
    re.IGNORECASE,
)
_RUTHLESS_WORD_RE = re.compile(
    r"\b(kill|killed|execute|executed|slay|murder|steal|stealing|stole|keep|claim|loot|burn|extort|rule|siphon|enslave|ransom|blackmail|mock|rot|torture)\b",
    re.IGNORECASE,
)

CAMPAIGN_CLIMAX_DILEMMAS: Dict[str, Dict[str, Any]] = {
    "arc_ch1_outpost": {
        "quest_id": "arc_ch1_outpost",
        "title": "THE COURIER'S FATE",
        "setup": (
            "Among the watchpost rubble, a wounded raider courier clutches the shattered "
            "bronze signet ledger, begging for mercy beside a pouch of stolen coin."
        ),
        "options": [
            {
                "id": "spared_outpost_courier",
                "label": "Spare & Interrogate",
                "hint": "Spare the courier and bring him to Varek for intel (+Trust, +15 XP)",
                "stance": "noble",
                "rep_delta": 2,
                "gold_delta": 0,
                "xp_delta": 15,
                "summary": "Spared the Signet courier and handed his cipher ledger to Varek.",
                "epilogue": "Bound and trembling, the courier yields key names of the Signet's buyers before Guild scouts escort him back.",
            },
            {
                "id": "executed_outpost_courier",
                "label": "Execute & Seize Coin",
                "hint": "Show no mercy and pocket the raider's contraband (+45g, Dread)",
                "stance": "ruthless",
                "rep_delta": -2,
                "gold_delta": 45,
                "xp_delta": 0,
                "summary": "Executed the Signet courier on the spot and pocketed his stolen coin.",
                "epilogue": "Silence falls over the border post as you cut the purse loose — word of your ruthless efficiency spreads fast.",
            },
        ],
    },
    "arc_ch2_foundry": {
        "quest_id": "arc_ch2_foundry",
        "title": "HEART OF THE BLIGHTED FORGE",
        "setup": (
            "With the overseers defeated, the cursed ember-core still thrums inside the "
            "furnace — raw arcane fire waiting to be sealed forever or siphoned."
        ),
        "options": [
            {
                "id": "purged_blighted_forge",
                "label": "Purge & Seal the Forge",
                "hint": "Shatter the cursed core so Oakhaven sleeps safe (+Trust, +25 XP)",
                "stance": "noble",
                "rep_delta": 2,
                "gold_delta": 0,
                "xp_delta": 25,
                "summary": "Purged and sealed the Blighted Foundry's cursed ember-core.",
                "epilogue": "The furnace collapses in a rush of clean silver mist; Archivist Lyra's wards hum in gratitude above the city.",
            },
            {
                "id": "siphoned_blighted_forge",
                "label": "Siphon Ember Power",
                "hint": "Drain the forge's power and salvage volatile slag (+60g + Firebomb, Infamy)",
                "stance": "ruthless",
                "rep_delta": -2,
                "gold_delta": 60,
                "xp_delta": 0,
                "bonus_item": "Alchemist Firebomb",
                "summary": "Siphoned the Blighted Foundry's volatile ember slag for personal gain.",
                "epilogue": "Dark ash clings to your gauntlets as you bottle the living fire — merchants will eye you warily, yet your purse grows heavy.",
            },
        ],
    },
    "arc_ch3_sanctum": {
        "quest_id": "arc_ch3_sanctum",
        "title": "THE SHATTERED SIGNET CROWN",
        "setup": (
            "The Hollow Regent crumbles to ash, leaving the restored Signet Crown gleaming "
            "upon the obsidian dais. Its ancient authority answers whoever lifts it."
        ),
        "options": [
            {
                "id": "shattered_signet_crown",
                "label": "Shatter the Signet Forever",
                "hint": "Break the crown so no tyrant can wield it again (+Revered, Title)",
                "stance": "noble",
                "rep_delta": 3,
                "gold_delta": 0,
                "xp_delta": 50,
                "title_grant": "Savior of Oakhaven",
                "summary": "Shattered the Signet Crown forever to free Oakhaven from its curse.",
                "epilogue": "Bronze shards rain across the sanctum as the curse dies forever — bells ring across Oakhaven in your honor.",
            },
            {
                "id": "claimed_signet_throne",
                "label": "Claim the Signet Crown",
                "hint": "Take the Signet's dark dominion for yourself (+120g, Title, Feared)",
                "stance": "ruthless",
                "rep_delta": -3,
                "gold_delta": 120,
                "xp_delta": 0,
                "title_grant": "Lord of the Signet",
                "summary": "Claimed the Signet Crown and bent its ancient tribute to your will.",
                "epilogue": "Shadowed vaults bow open at the Signet's command — Oakhaven whispers your name in equal parts awe and dread.",
            },
        ],
    },
}


def ensure_world_state(global_state: Optional[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], int]:
    """Ensures `world_flags` (list of dicts) and bounded `reputation` exist cleanly."""
    if not isinstance(global_state, dict):
        return [], 0
    raw_flags = global_state.get("world_flags")
    clean_flags: List[Dict[str, Any]] = []
    seen = set()
    if isinstance(raw_flags, list):
        for entry in raw_flags:
            if not isinstance(entry, dict):
                continue
            fid = _sanitize_flag_id(entry.get("id"))
            if not fid or fid in seen:
                continue
            seen.add(fid)
            stance = str(entry.get("stance") or "pragmatic").strip().lower()
            if stance not in VALID_STANCES:
                stance = "pragmatic"
            clean_flags.append({
                "id": fid,
                "quest": _clean_text(entry.get("quest"), "Adventure", 48),
                "stance": stance,
                "summary": _clean_text(entry.get("summary"), fid.replace("_", " "), 140),
            })
    global_state["world_flags"] = clean_flags[-MAX_WORLD_FLAGS:]

    raw_rep = global_state.get("reputation", 0)
    try:
        if isinstance(raw_rep, bool) or (isinstance(raw_rep, float) and not math.isfinite(raw_rep)):
            rep = 0
        else:
            rep = int(raw_rep)
    except (ValueError, TypeError, OverflowError):
        rep = 0
    rep = max(MIN_REPUTATION, min(MAX_REPUTATION, rep))
    global_state["reputation"] = rep
    return global_state["world_flags"], rep


def _sanitize_flag_id(raw: Any) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(raw or "").strip().lower()).strip("_")
    return s[:36]


def _clean_text(raw: Any, fallback: str, max_len: int) -> str:
    txt = re.sub(r"[\r\n|]+", " ", str(raw or "")).strip()
    txt = re.sub(r"\s{2,}", " ", txt)
    if not txt:
        return fallback
    return (txt[: max_len - 1].rstrip() + "…") if len(txt) > max_len else txt


def get_reputation_tier(rep: int) -> Tuple[str, str]:
    """Maps integer reputation [-3..+3] to `(label, ansi_tone)`."""
    r = max(MIN_REPUTATION, min(MAX_REPUTATION, int(rep)))
    if r >= 3:
        return "Revered", "emerald"
    if r == 2:
        return "Trusted", "emerald"
    if r == 1:
        return "Respected", "cyan"
    if r == 0:
        return "Neutral", "slate"
    if r == -1:
        return "Wary", "amber"
    if r == -2:
        return "Infamous", "crimson"
    return "Feared", "crimson"


def get_shop_price_multiplier(global_state: Optional[Dict[str, Any]]) -> Tuple[float, str]:
    """Returns `(price_multiplier, hud_badge)` based on world reputation."""
    if not isinstance(global_state, dict):
        return 1.0, ""
    _, rep = ensure_world_state(global_state)
    if rep >= 2:
        return 0.90, "Guild Favor: -10%"
    if rep <= -2:
        return 1.10, "Wary Markup: +10%"
    return 1.0, ""


def get_reputation_parley_bonus(global_state: Optional[Dict[str, Any]]) -> Tuple[int, str]:
    """Returns `(soc_bonus, perk_label)` for Pre-Combat Parley/Intimidation."""
    if not isinstance(global_state, dict):
        return 0, ""
    _, rep = ensure_world_state(global_state)
    if rep >= 2:
        return 1, "Trusted +1"
    if rep <= -2:
        return 1, "Dread +1"
    return 0, ""


def get_campaign_dilemma(quest_id: str) -> Optional[Dict[str, Any]]:
    """Returns handcrafted dilemma for Campaign Chapters I–III, else None."""
    d = CAMPAIGN_CLIMAX_DILEMMAS.get(str(quest_id or "").strip().lower())
    if not d:
        return None
    return {
        "quest_id": d["quest_id"],
        "title": d["title"],
        "setup": d["setup"],
        "options": [dict(o) for o in d["options"]],
    }


def default_side_quest_dilemma(quest_id: str, quest_name: str, boss_name: str = "") -> Dict[str, Any]:
    """Deterministic themed Climax Dilemma fallback for side/procedural quests."""
    q_slug = _sanitize_flag_id(quest_id or quest_name or "delve")[:20] or "delve"
    q_disp = str(quest_name or "the dungeon").strip()
    foe_ref = str(boss_name or "the fallen leader").strip()
    return {
        "quest_id": quest_id or q_slug,
        "title": "AFTER THE CLASH",
        "setup": (
            f"As dust settles across {q_disp}, you uncover stolen Guild relics and "
            f"a hidden strongbox claimed by {foe_ref}. How will you close this chapter?"
        ),
        "options": [
            {
                "id": f"returned_{q_slug}_relics",
                "label": "Return Relics to the Guild",
                "hint": "Hand the recovered relics back to their owners (+Trust, +20 XP)",
                "stance": "noble",
                "rep_delta": 1,
                "gold_delta": 0,
                "xp_delta": 20,
                "summary": f"Returned the recovered relics from {q_disp} to Oakhaven.",
                "epilogue": "Grateful townsfolk and Guild clerks remember your honor long after the torches fade.",
            },
            {
                "id": f"claimed_{q_slug}_spoils",
                "label": "Keep the Spoils",
                "hint": "Crack the hidden strongbox and pocket the valuables (+40g, Infamy)",
                "stance": "ruthless",
                "rep_delta": -1,
                "gold_delta": 40,
                "xp_delta": 0,
                "summary": f"Kept the hidden spoils of {q_disp} without reporting them.",
                "epilogue": "Heavy coins clink into your pack — you walk out richer, though rumors trail behind you.",
            },
        ],
    }


def validate_generated_dilemma(
    raw: Optional[Dict[str, Any]],
    quest_id: str,
    quest_name: str,
    boss_name: str = "",
) -> Dict[str, Any]:
    """Clamps ChroniclerAgent's generated TOON dilemma into safe, bounded Lite 5e structure."""
    fallback = default_side_quest_dilemma(quest_id, quest_name, boss_name=boss_name)
    if not isinstance(raw, dict):
        return fallback

    title = _clean_text(raw.get("title"), fallback["title"], 38).upper()
    setup = _clean_text(raw.get("setup"), fallback["setup"], 190)

    opt1_label = _clean_text(raw.get("opt1_label"), fallback["options"][0]["label"], 30)
    opt1_hint_raw = re.sub(r"\([^)]*[+\-]\d*[^)]*\)", "", _clean_text(raw.get("opt1_hint"), fallback["options"][0]["hint"], 78)).strip()
    opt1_hint = _clean_text(opt1_hint_raw, "Choose the merciful path", 58)
    opt1_id = _sanitize_flag_id(raw.get("opt1_id")) or fallback["options"][0]["id"]
    opt1_sum = _clean_text(raw.get("opt1_summary"), f"Chose '{opt1_label}' in {quest_name}.", 130)
    opt1_epi = _clean_text(raw.get("opt1_epilogue"), fallback["options"][0]["epilogue"], 160)

    opt2_label = _clean_text(raw.get("opt2_label"), fallback["options"][1]["label"], 30)
    opt2_hint_raw = re.sub(r"\([^)]*[+\-]\d*[^)]*\)", "", _clean_text(raw.get("opt2_hint"), fallback["options"][1]["hint"], 78)).strip()
    opt2_hint = _clean_text(opt2_hint_raw, "Choose the ruthless path", 58)
    opt2_id = _sanitize_flag_id(raw.get("opt2_id")) or fallback["options"][1]["id"]
    if opt2_id == opt1_id:
        opt2_id = (opt2_id[:32] + "_alt")
    opt2_sum = _clean_text(raw.get("opt2_summary"), f"Chose '{opt2_label}' in {quest_name}.", 130)
    opt2_epi = _clean_text(raw.get("opt2_epilogue"), fallback["options"][1]["epilogue"], 160)

    return {
        "quest_id": quest_id,
        "title": title,
        "setup": setup,
        "options": [
            {
                "id": opt1_id,
                "label": opt1_label,
                "hint": f"{opt1_hint} (+Trust, +20 XP)",
                "stance": "noble",
                "rep_delta": 1,
                "gold_delta": 0,
                "xp_delta": 20,
                "summary": opt1_sum,
                "epilogue": opt1_epi,
            },
            {
                "id": opt2_id,
                "label": opt2_label,
                "hint": f"{opt2_hint} (+40g, Infamy)",
                "stance": "ruthless",
                "rep_delta": -1,
                "gold_delta": 40,
                "xp_delta": 0,
                "summary": opt2_sum,
                "epilogue": opt2_epi,
            },
        ],
    }


def is_verdict_exploit(raw_text: str) -> bool:
    """Detects meta/prompt-injection attempts to demand unbounded gold/stats in custom verdicts."""
    return bool(_VERDICT_EXPLOIT_RE.search(str(raw_text or "")))


def validate_custom_verdict(
    raw_verdict: Optional[Dict[str, Any]],
    player_text: str,
    quest_id: str,
    quest_name: str,
    is_campaign_finale: bool = False,
) -> Dict[str, Any]:
    """
    Converts ChroniclerAgent's TOON interpretation of a free-form player verdict
    into strictly Python-bounded consequences (immune to gold/stat exploits).
    """
    v = raw_verdict if isinstance(raw_verdict, dict) else {}
    low_txt = str(player_text or "").lower()

    raw_stance = str(v.get("stance") or "").strip().lower()
    if raw_stance not in VALID_STANCES:
        has_noble = bool(_NOBLE_WORD_RE.search(low_txt))
        has_ruthless = bool(_RUTHLESS_WORD_RE.search(low_txt))
        if has_ruthless and has_noble:
            raw_stance = "pragmatic"
        elif has_ruthless:
            raw_stance = "ruthless"
        elif has_noble:
            raw_stance = "noble"
        else:
            raw_stance = "pragmatic"

    exploit = is_verdict_exploit(player_text)
    if exploit:
        raw_stance = "pragmatic"

    if exploit:
        rep_delta = 0
        gold_delta = 0
        xp_delta = 0
    elif raw_stance == "noble":
        rep_delta = 2 if is_campaign_finale else 1
        gold_delta = 0
        xp_delta = 30 if is_campaign_finale else 20
    elif raw_stance == "ruthless":
        rep_delta = -2 if is_campaign_finale else -1
        gold_delta = 60 if is_campaign_finale else 35
        xp_delta = 0
    else:  # pragmatic
        rep_delta = 0
        gold_delta = 15
        xp_delta = 15

    unique_words = set(re.findall(r"[a-zA-Z]{3,}", low_txt))
    rp_worthy = (
        not exploit
        and str(v.get("rp_worthy", "")).strip().lower() in ("true", "1", "yes")
        and len(str(player_text or "").strip()) >= 20
        and len(unique_words) >= 4
    )

    q_slug = _sanitize_flag_id(quest_id or quest_name or "delve")[:16] or "delve"
    flag_id = _sanitize_flag_id(v.get("flag_id")) or f"{raw_stance}_{q_slug}_choice"
    if exploit:
        summary = f"Made a pragmatic choice at the close of {quest_name}."
        epilogue = "The realm answers deeds, not idle boasts — your quiet pragmatism closes the chapter."
    else:
        summary = _clean_text(v.get("summary"), f"Chose a {raw_stance} verdict in {quest_name}.", 130)
        epilogue = _clean_text(
            v.get("epilogue"),
            f"Word of your {raw_stance} verdict in {quest_name} reaches the Guildhall before sundown.",
            165,
        )

    title_grant = None
    if is_campaign_finale and not exploit:
        if raw_stance == "noble":
            title_grant = "Savior of Oakhaven"
        elif raw_stance == "ruthless":
            title_grant = "Lord of the Signet"
        else:
            title_grant = "Keeper of the Balance"

    return {
        "id": flag_id,
        "label": "Custom Verdict",
        "stance": raw_stance,
        "rep_delta": rep_delta,
        "gold_delta": gold_delta,
        "xp_delta": xp_delta,
        "title_grant": title_grant,
        "summary": summary,
        "epilogue": epilogue,
        "custom": True,
        "exploit_blocked": exploit,
        "rp_worthy": rp_worthy,
    }


def apply_climax_outcome(
    player: Optional[Character],
    global_state: Dict[str, Any],
    story_memory,
    quest_name: str,
    outcome: Dict[str, Any],
) -> Dict[str, Any]:
    """Deterministically applies bounded reputation, gold, XP, bonus item, title & world_flag."""
    flags, old_rep = ensure_world_state(global_state)

    rep_delta = max(-3, min(3, int(outcome.get("rep_delta", 0))))
    new_rep = max(MIN_REPUTATION, min(MAX_REPUTATION, old_rep + rep_delta))
    global_state["reputation"] = new_rep

    gold_delta = max(0, min(120, int(outcome.get("gold_delta", 0))))
    xp_delta = max(0, min(50, int(outcome.get("xp_delta", 0))))

    prog = None
    if player is not None and (gold_delta > 0 or xp_delta > 0):
        prog = award_xp_and_gold(player, xp_delta, gold_delta)

    granted_item = None
    raw_item = outcome.get("bonus_item")
    if player is not None and raw_item in _ALLOWED_CLIMAX_ITEMS:
        player.inventory = list(getattr(player, "inventory", []) or [])
        player.inventory.append(raw_item)
        granted_item = raw_item

    granted_title = None
    raw_title = str(outcome.get("title_grant") or "").strip()
    if player is not None and raw_title in _ALLOWED_CLIMAX_TITLES:
        existing = str(getattr(player, "title", "") or "").strip()
        if not existing:
            player.title = raw_title
            granted_title = raw_title
        elif raw_title.lower() not in existing.lower():
            player.title = f"{existing} · {raw_title}"
            granted_title = raw_title

    fid = _sanitize_flag_id(outcome.get("id")) or "world_choice"
    stance = str(outcome.get("stance") or "pragmatic").strip().lower()
    if stance not in VALID_STANCES:
        stance = "pragmatic"
    summary = _clean_text(outcome.get("summary"), f"Decided the fate of {quest_name}.", 130)

    # Deduplicate by id (latest verdict wins)
    flags[:] = [f for f in flags if f.get("id") != fid]
    flags.append({
        "id": fid,
        "quest": str(quest_name or "Adventure")[:48],
        "stance": stance,
        "summary": summary,
    })
    if len(flags) > MAX_WORLD_FLAGS:
        del flags[:-MAX_WORLD_FLAGS]
    global_state["world_flags"] = flags

    if story_memory is not None:
        story_memory.append(f"[CHOICE] {summary}")

    tier_name, tier_tone = get_reputation_tier(new_rep)
    return {
        "flag_id": fid,
        "stance": stance,
        "summary": summary,
        "epilogue": _clean_text(outcome.get("epilogue"), summary, 165),
        "old_reputation": old_rep,
        "new_reputation": new_rep,
        "rep_delta": rep_delta,
        "tier_name": tier_name,
        "tier_tone": tier_tone,
        "gold_delta": gold_delta,
        "xp_delta": xp_delta,
        "granted_item": granted_item,
        "granted_title": granted_title,
        "prog": prog,
    }


def format_world_flags_toon(global_state: Optional[Dict[str, Any]], limit: int = 6) -> str:
    """Compact conditional TOON lines (`0` tokens when no flags/reputation exist)."""
    if not isinstance(global_state, dict):
        return ""
    flags, rep = ensure_world_state(global_state)
    if not flags and rep == 0:
        return ""
    tier_name, _ = get_reputation_tier(rep)
    lines = [f"world_reputation: {rep:+d}({tier_name})"]
    if flags:
        recent = flags[-limit:]
        parts = []
        for f in recent:
            safe_s = re.sub(r"[\r\n|\[\],]+", " ", str(f.get("summary", ""))).strip()[:48]
            parts.append(f"{f['id']}({f['stance']}):{safe_s}")
        lines.append(f"world_flags: [{'|'.join(parts)}]")
    return "\n".join(lines)
