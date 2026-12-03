"""Pure-Python Guildhall NPCs & Persistent Campaign Quest Chain Engine.

Owns all campaign chain state transitions, chapter progression, finale payouts,
and NPC roster metadata deterministically. The LLM only voices NPC dialogue
grounded on TOON snapshots and `story_memory`.
"""
import difflib
from typing import Any, Dict, List, Optional
from src.models.character import Character
from src.logic.progression import award_xp_and_gold


CAMPAIGN_ARC_ID = "shattered_signet"
CAMPAIGN_ARC_NAME = "The Shattered Signet Conspiracy"
CAMPAIGN_FINALE_XP = 200
CAMPAIGN_FINALE_GOLD = 150
CAMPAIGN_FINALE_TITLE = "Champion of the Guild"

HUB_NPCS: List[Dict[str, str]] = [
    {
        "id": "guildmaster",
        "name": "Guildmaster Varek",
        "icon": "👑",
        "role": "Commander of the Adventurer's Guild",
        "specialty": "Main Campaign Chapters, bounties, and Guild strategy",
        "personality": "Gruff, seasoned veteran commander who tracks every scar and triumph in the Guild ledger.",
    },
    {
        "id": "quartermaster",
        "name": "Quartermaster Bram",
        "icon": "🪙",
        "role": "Master of Arms & Apothecary",
        "specialty": "Gear upgrades, potions, and salvaging dungeon loot (Type SHOP to trade)",
        "personality": "Sharp-eyed dwarf artificer who judges steel by its balance and respects earned gold.",
    },
    {
        "id": "archivist",
        "name": "Archivist Lyra",
        "icon": "📖",
        "role": "Guild Lorekeeper & Chronicler",
        "specialty": "World lore, dungeon clues, blessing shrines, and ancient wards",
        "personality": "Composed scholar-mage piecing together fragments from every expedition report.",
    },
]

CAMPAIGN_CHAPTERS: List[Dict[str, Any]] = [
    {
        "stage": 0,
        "quest_id": "arc_ch1_outpost",
        "name": "Ch. I: The Whispering Outpost",
        "description": "Guild scouts vanished near a border watchpost after uncovering a shattered bronze signet. Reclaim their ledger before raiders scatter the evidence.",
        "theme": "reconnaissance",
        "difficulty": "easy",
        "enemy_tags": ["goblin", "wolf"],
        "num_nodes": 4,
    },
    {
        "stage": 1,
        "quest_id": "arc_ch2_foundry",
        "name": "Ch. II: The Blighted Foundry",
        "description": "The recovered ledger implicates an illicit subterranean smithy forging cursed armaments for the Shattered Signet. Shut down the furnace works.",
        "theme": "conspiracy",
        "difficulty": "normal",
        "enemy_tags": ["bandit", "cultist"],
        "num_nodes": 5,
    },
    {
        "stage": 2,
        "quest_id": "arc_ch3_sanctum",
        "name": "Ch. III: Sanctum of the Hollow Regent",
        "description": "Beneath the city seals, the Hollow Regent prepares to unleash ancient ash-wardens. Breach the inner sanctum and break the Shattered Signet forever.",
        "theme": "reckoning",
        "difficulty": "hard",
        "enemy_tags": ["skeleton", "cultist"],
        "num_nodes": 7,
    },
]


def ensure_campaign_arc(global_state: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Ensures `global_state['campaign_arc']` has the complete persistent schema."""
    default_arc: Dict[str, Any] = {
        "arc_id": CAMPAIGN_ARC_ID,
        "arc_name": CAMPAIGN_ARC_NAME,
        "current_stage": 0,
        "completed_stages": [],
        "completed": False,
        "npc_met": [],
    }
    if not isinstance(global_state, dict):
        return default_arc
    raw = global_state.get("campaign_arc")
    if not isinstance(raw, dict):
        global_state["campaign_arc"] = default_arc
        return default_arc
    for key, val in default_arc.items():
        if key not in raw or raw[key] is None:
            raw[key] = list(val) if isinstance(val, list) else val
    if not isinstance(raw.get("completed_stages"), list):
        raw["completed_stages"] = []
    if not isinstance(raw.get("npc_met"), list):
        raw["npc_met"] = []
    raw["current_stage"] = max(0, min(len(CAMPAIGN_CHAPTERS), int(raw.get("current_stage", 0))))
    return raw


def get_active_campaign_chapter(global_state: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Returns a copy of the currently unlocked Campaign Chapter, or None if arc completed."""
    arc = ensure_campaign_arc(global_state)
    if arc.get("completed") or arc.get("current_stage", 0) >= len(CAMPAIGN_CHAPTERS):
        return None
    return dict(CAMPAIGN_CHAPTERS[int(arc["current_stage"])])


def is_campaign_quest(quest_id: Optional[str]) -> bool:
    """Checks whether `quest_id` belongs to the persistent Campaign Quest Chain."""
    qlow = str(quest_id or "").strip().lower()
    return any(ch["quest_id"] == qlow for ch in CAMPAIGN_CHAPTERS)


def build_campaign_quest_summary(chapter: Dict[str, Any]) -> Dict[str, Any]:
    """Converts a campaign chapter definition into QuestCartographer summary format."""
    return {
        "quest_id": chapter["quest_id"],
        "name": chapter["name"],
        "description": chapter["description"],
        "enemy_tags": list(chapter.get("enemy_tags", ["goblin"])),
        "num_nodes": int(chapter.get("num_nodes", 4)),
        "theme": chapter.get("theme", "conspiracy"),
        "difficulty": chapter.get("difficulty", "normal"),
    }


def advance_campaign_arc(
    global_state: Optional[Dict[str, Any]],
    completed_quest_id: str,
    player: Optional[Character] = None,
) -> Dict[str, Any]:
    """
    Advances the persistent Campaign Quest Chain if `completed_quest_id` matches
    the active chapter. Grants finale XP/gold and persistent Guild title on Stage III clear.
    """
    arc = ensure_campaign_arc(global_state)
    qid = str(completed_quest_id or "").strip().lower()
    if arc.get("completed"):
        return {"advanced": False, "arc_completed": False, "prog": None, "next_chapter": None, "title_granted": None}

    stage_idx = int(arc.get("current_stage", 0))
    if stage_idx >= len(CAMPAIGN_CHAPTERS):
        arc["completed"] = True
        return {"advanced": False, "arc_completed": False, "prog": None, "next_chapter": None, "title_granted": None}

    active = CAMPAIGN_CHAPTERS[stage_idx]
    if active["quest_id"] != qid:
        return {"advanced": False, "arc_completed": False, "prog": None, "next_chapter": None, "title_granted": None}

    if qid not in arc["completed_stages"]:
        arc["completed_stages"].append(qid)
    arc["current_stage"] = stage_idx + 1

    if arc["current_stage"] >= len(CAMPAIGN_CHAPTERS):
        arc["completed"] = True
        prog = award_xp_and_gold(player, CAMPAIGN_FINALE_XP, CAMPAIGN_FINALE_GOLD) if player else None
        title_granted = None
        if player is not None:
            existing_title = str(getattr(player, "title", "") or "").strip()
            if not existing_title:
                player.title = CAMPAIGN_FINALE_TITLE
                title_granted = CAMPAIGN_FINALE_TITLE
            elif CAMPAIGN_FINALE_TITLE.lower() not in existing_title.lower():
                player.title = f"{existing_title} · {CAMPAIGN_FINALE_TITLE}"
                title_granted = CAMPAIGN_FINALE_TITLE
        return {
            "advanced": True,
            "arc_completed": True,
            "completed_chapter": dict(active),
            "next_chapter": None,
            "finale_xp": CAMPAIGN_FINALE_XP,
            "finale_gold": CAMPAIGN_FINALE_GOLD,
            "title_granted": title_granted,
            "prog": prog,
        }

    return {
        "advanced": True,
        "arc_completed": False,
        "completed_chapter": dict(active),
        "next_chapter": dict(CAMPAIGN_CHAPTERS[arc["current_stage"]]),
        "finale_xp": 0,
        "finale_gold": 0,
        "title_granted": None,
        "prog": None,
    }


def record_npc_met(global_state: Optional[Dict[str, Any]], npc_id: str) -> None:
    arc = ensure_campaign_arc(global_state)
    if npc_id and npc_id not in arc["npc_met"]:
        arc["npc_met"].append(npc_id)


def match_npc(raw_query: str) -> Optional[Dict[str, str]]:
    """Resolves a number [1..3], NPC ID, full name, or partial nickname cleanly."""
    cleaned = str(raw_query or "").strip()
    if not cleaned:
        return None
    if cleaned.isascii() and cleaned.isdigit():
        idx = int(cleaned)
        if 1 <= idx <= len(HUB_NPCS):
            return dict(HUB_NPCS[idx - 1])
        return None
    low = cleaned.lower()
    for npc in HUB_NPCS:
        if low == npc["id"] or low in npc["name"].lower() or npc["id"] in low:
            return dict(npc)
    names = {npc["name"].lower(): npc for npc in HUB_NPCS}
    first_names = {npc["name"].split()[-1].lower(): npc for npc in HUB_NPCS}
    for lookup in (names, first_names):
        m = difflib.get_close_matches(low, list(lookup.keys()), n=1, cutoff=0.6)
        if m:
            return dict(lookup[m[0]])
    return None
