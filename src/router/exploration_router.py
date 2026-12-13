"""
ExplorationRouter — Hybrid command classifier for EXPLORATION phase.

Architecture:
  1. Regex-first (Zero Token Cost): Simple commands like LOOK, REST, QUIT,
     INVENTORY, STATUS are resolved instantly via pure Python keyword matching.
  2. LLM Fallback (Smart): When the regex returns UNKNOWN, the player's
     natural-language sentence is sent to Flash Lite for semantic classification.
     This lets players type "I'll carefully climb down toward the Grinding Chamber"
     instead of rigid "MOVE node_02".
  3. Puzzle Context: If we're in an active puzzle node and the input is still
     UNKNOWN after both passes, it's reclassified as PUZZLE_ATTEMPT.

Intent Classifications:
  MOVE           — player wants to travel to a connected node
  LOOK           — player wants to examine the current room
  REST           — player wants to short-rest
  QUEST_BOARD    — player wants to see available quests (hub only)
  STATUS         — player wants to see their character sheet
  INVENTORY      — player wants to see their inventory
  MAP            — player wants to inspect the explored dungeon map
  HELP           — player wants to view controls and commands
  EXIT_HUB       — player wants to leave back to hub
  QUIT           — player wants to exit the game
  PUZZLE_ATTEMPT — player is trying to solve a puzzle creatively
  UNKNOWN        — truly unrecognizable input (after both regex AND LLM)
"""
import os
import re
from typing import Optional, Dict, Any, List

import google.generativeai as genai
from dotenv import load_dotenv

from src.models.toon_converter import TOONConverter

load_dotenv()


# ─── Keyword Pattern Sets ──────────────────────────────────────────────────────

_MOVE_KEYWORDS = re.compile(
    r"\b(go|move|travel|walk|head|enter|proceed|step into|advance|push into|charge|run to|sneak into)\b",
    re.IGNORECASE
)
_LOOK_KEYWORDS = re.compile(
    r"\b(look|examine|inspect|search|study|survey|observe|investigate|scan|check out|peer)\b",
    re.IGNORECASE
)
_REST_KEYWORDS = re.compile(
    r"\b(rest|camp|sleep|take a break|sit down|catch my breath|make camp|set up camp)\b",
    re.IGNORECASE
)
_QUEST_BOARD_KEYWORDS = re.compile(
    r"\b(quests?|boards?|jobs?|work|bounties|bounty|contracts?|missions?|assignment|task)\b",
    re.IGNORECASE
)
_STATUS_KEYWORDS = re.compile(
    r"\b(status|sheet|character|stats|abilities|health|hp)\b",
    re.IGNORECASE
)
_JOURNAL_KEYWORDS = re.compile(
    r"\b(journal|codex|lore|chronicle|story log|recap|clues|discoveries)\b",
    re.IGNORECASE
)
_INVENTORY_KEYWORDS = re.compile(
    r"\b(inventory|items|bag|pack|carry|equipment|gear|pouch)\b",
    re.IGNORECASE
)
_EXIT_HUB_KEYWORDS = re.compile(
    r"\b(leave dungeon|return to guild|go to hub|hub|guild|tavern|go back to guild|leave quest)\b",
    re.IGNORECASE
)
_MAP_KEYWORDS = re.compile(
    r"\b(map|minimap|atlas|layout|chart|where am i)\b",
    re.IGNORECASE
)
_HELP_KEYWORDS = re.compile(
    r"\b(help|commands|controls|tutorial|what can i do|what do i do)\b",
    re.IGNORECASE
)
_MERCHANT_KEYWORDS = re.compile(
    r"\b(shop|merchant|store|quartermaster|vendor|market|blacksmith|buy|sell|trade)\b",
    re.IGNORECASE
)
_USE_KEYWORDS = re.compile(
    r"\b(use|drink|quaff|consume|eat|apply)\b",
    re.IGNORECASE
)
_INTERACT_KEYWORDS = re.compile(
    r"\b(disarm|disable|open|unlock|pick|force|smash|pry|pray|kneel|touch|bless|shrine|chest|trap|interact|loot)\b",
    re.IGNORECASE
)
_TALK_KEYWORDS = re.compile(
    r"\b(talk|speak|chat|converse|ask|npc|guildmaster|archivist|varek|lyra|bram)\b",
    re.IGNORECASE
)
_BACK_KEYWORDS = re.compile(r"^(?:go\s+back|back|retreat|return)\b", re.IGNORECASE)
_QUIT_WORDS = {"quit", "exit game", "q", "quit game"}


def classify_exploration_intent(user_input: str) -> dict:
    """
    Classifies a player's free-text command into an exploration intent dict.
    Returns: {
        "type": str,           # MOVE | LOOK | REST | QUEST_BOARD | STATUS | INVENTORY | EXIT_HUB | QUIT | UNKNOWN
        "raw_target": str      # For MOVE: the text after the move verb (player's target string)
    }
    Zero LLM calls. Pure keyword regex.
    """
    text = user_input.strip()
    lower = text.lower()

    if lower in _QUIT_WORDS:
        return {"type": "QUIT", "raw_target": ""}

    if _BACK_KEYWORDS.match(text):
        return {"type": "MOVE", "raw_target": "back"}

    if _TALK_KEYWORDS.search(text):
        talk_match = _TALK_KEYWORDS.search(text)
        matched_word = talk_match.group(1).lower()
        if matched_word in ("guildmaster", "archivist", "varek", "lyra", "bram"):
            return {"type": "TALK", "raw_target": matched_word}
        remainder = text[talk_match.end():].strip()
        remainder = re.sub(r"^(to|with|at|the|a|an)\s+", "", remainder, flags=re.IGNORECASE).strip()
        return {"type": "TALK", "raw_target": remainder}

    # MOVE — extract the target after the verb (skip questions like "can i move...?")
    is_question = "?" in text
    move_match = None if is_question else _MOVE_KEYWORDS.search(text)
    if move_match:
        # Grab everything after the verb as the raw target
        verb_end = move_match.end()
        raw_target = text[verb_end:].strip()
        raw_target = re.sub(
            r"^(?:(?:to|into|through|towards|toward|down|up)\s+)?(?:the|a|an)\s+|^(?:to|into|through|towards|toward|down|up)\s+",
            "",
            raw_target,
            flags=re.IGNORECASE,
        ).strip()
        return {"type": "MOVE", "raw_target": raw_target}

    if _REST_KEYWORDS.search(text) and not re.search(r"\b(don't|do not|never|not)\s+(?:\w+\s+){0,2}(rest|sleep|camp)\b", lower):
        return {"type": "REST", "raw_target": ""}

    if _QUEST_BOARD_KEYWORDS.search(text):
        q_match = _QUEST_BOARD_KEYWORDS.search(text)
        rem = text[q_match.end():].strip()
        rem = re.sub(r"^(?:named|called|titled|about|for|:)\s+", "", rem, flags=re.IGNORECASE).strip()
        if rem.lower() in {"", "board", "boards", "list", "menu", "available", "all"}:
            rem = ""
        return {"type": "QUEST_BOARD", "raw_target": rem}

    if _MERCHANT_KEYWORDS.search(text):
        m_kw = _MERCHANT_KEYWORDS.search(text)
        m_word = m_kw.group(1).lower()
        m_target = text.strip() if m_word in ("buy", "sell", "trade") else ""
        return {"type": "MERCHANT", "raw_target": m_target}

    if _USE_KEYWORDS.search(text):
        use_match = _USE_KEYWORDS.search(text)
        item_txt = text[use_match.end():].strip()
        item_txt = re.sub(r"^(a|an|the|my|some)\s+", "", item_txt, flags=re.IGNORECASE).strip()
        return {"type": "USE", "raw_target": item_txt}

    if _INTERACT_KEYWORDS.search(text):
        return {"type": "INTERACT", "raw_target": lower}

    if _LOOK_KEYWORDS.search(text):
        # Check if looking at something specific
        look_match = _LOOK_KEYWORDS.search(text)
        remainder = text[look_match.end():].strip()
        remainder = re.sub(
            r"^(?:at|around|behind|under|inside|over|near|into|for)(?:\s+(?:the|a|an))?\s+",
            "",
            remainder,
            flags=re.IGNORECASE,
        ).strip()
        remainder = re.sub(r"^(?:the|a|an)\s+", "", remainder, flags=re.IGNORECASE).strip()
        return {"type": "LOOK", "raw_target": remainder}

    if _INVENTORY_KEYWORDS.search(text):
        return {"type": "INVENTORY", "raw_target": ""}

    if _JOURNAL_KEYWORDS.search(text):
        return {"type": "JOURNAL", "raw_target": ""}

    if _STATUS_KEYWORDS.search(text):
        return {"type": "STATUS", "raw_target": ""}

    if _EXIT_HUB_KEYWORDS.search(text):
        return {"type": "EXIT_HUB", "raw_target": ""}

    if _MAP_KEYWORDS.search(text):
        return {"type": "MAP", "raw_target": ""}

    if _HELP_KEYWORDS.search(text):
        return {"type": "HELP", "raw_target": ""}

    return {"type": "UNKNOWN", "raw_target": text}


def _node_has_interactive_objects(node: Optional[dict]) -> bool:
    """Returns True when `node` holds an active trap or any chest/shrine interactable."""
    if not isinstance(node, dict):
        return False
    trap = node.get("trap")
    if isinstance(trap, dict) and not trap.get("disarmed") and not trap.get("triggered"):
        return True
    interactables = node.get("interactables")
    return bool(isinstance(interactables, list) and any(isinstance(o, dict) for o in interactables))


def classify_exploration_intent_in_context(user_input: str, current_node: dict) -> dict:
    """
    Context-aware wrapper around classify_exploration_intent.

    If we're in an uncleared puzzle node and the input doesn't match
    any standard command (or matches INTERACT without room traps/objects),
    classify it as PUZZLE_ATTEMPT instead of UNKNOWN/INTERACT.
    """
    result = classify_exploration_intent(user_input)
    is_puzzle = current_node.get("event_type", "safe") == "puzzle"
    is_uncleared = not current_node.get("cleared", True)

    if is_puzzle and is_uncleared:
        if result["type"] == "UNKNOWN":
            return {"type": "PUZZLE_ATTEMPT", "raw_target": user_input.strip()}
        if result["type"] == "INTERACT" and not _node_has_interactive_objects(current_node):
            return {"type": "PUZZLE_ATTEMPT", "raw_target": user_input.strip()}

    return result


# ─── LLM-Backed Smart Classification ──────────────────────────────────────────

_EXPLORATION_INTENT_MODEL = "gemini-2.5-flash-lite"

_EXPLORATION_SYSTEM_PROMPT = """\
You are a natural-language command classifier for a TTRPG adventure (hub and dungeon exploration).
Your ONLY job is to understand the player's true intent and output ONE structured TOON line.

VALID INTENT TYPES:
  MOVE           — player wants to travel / walk / climb / proceed / backtrack to an available exit
  LOOK           — player wants to look around, inspect something, or asks what exits/surroundings exist ("what is this?", "where is the next room?")
  INTERACT       — player wants to disarm a trap, pick/open or force/smash a treasure chest, or pray/touch a blessing shrine listed in `objects:` (e.g. "disarm the trap", "pick the chest", "force the coffer", "pray at the shrine")
  USE            — player wants to drink a potion or use a healing/support consumable from their bag (e.g. "drink healing potion", "use mana potion", "use antidote")
  REST           — player wants to rest, sleep, camp, or recover
  TALK           — player wants to speak with a Guildhall NPC (`Guildmaster Varek`, `Quartermaster Bram`, `Archivist Lyra`) — mainly when Type is hub
  QUEST_BOARD    — player wants to view or pick quests on the Guild Quest Board (mainly when Type is hub)
  MERCHANT       — player wants to visit the Guild Shop / Quartermaster / Merchant to buy gear or sell loot
  STATUS         — player wants to check their HP, stats, or abilities
  JOURNAL        — player wants to check their journal, world lore, story recap, or clues
  INVENTORY      — player wants to check their bag / items / gear
  MAP            — player wants to see the explored dungeon map or asks where they are
  HELP           — player asks for commands, controls, or help on how to play
  EXIT_HUB       — player wants to leave the dungeon and return to the Guild
  QUIT           — player wants to exit/save-and-quit the game
  PUZZLE_ATTEMPT — player is trying to solve, pry, open, touch, or bypass an active puzzle obstacle
  UNKNOWN        — input is truly unrelated/nonsensical

RULES:
1. Read the FULL meaning of the sentence — do NOT get tricked by a single keyword if the player is actually asking a question ("what am I looking at first?", "where are the exits?") or negating an action ("I don't want to rest"). Questions about what is in the room or where exits lead are LOOK, NOT MOVE!
2. For MOVE: match `target` ONLY to one of the AVAILABLE EXITS listed (exact exit name).
   - If the player says only a bare generic verb ("move", "go", "walk") WITHOUT naming a room/direction when MULTIPLE exits exist, output `type:MOVE|target:` (empty target) so the game asks which exit they want!
   - If the player says "go to the next room / connected room / the exit / move forward" and there is clearly ONLY ONE non-previous exit (or only ONE available exit total), pick that exact exit name.
   - If the player says "back", "retreat", "go back", or "return", output `type:MOVE|target:back`.
   - If they name a location NOT in AVAILABLE EXITS, output the named place verbatim so Python can reject it.
3. For USE: put the requested item name in `target` (e.g. `type:USE|target:Healing Potion`).
4. For INTERACT: if `objects:` lists a trap, chest, or shrine and the player tries to disarm/disable a trap (`target:disarm`), pick/open a chest (`target:pick <object name>`), smash/force/pry a chest (`target:force <object name>`), or pray/activate a shrine (`target:pray <object name>`), preserve any named chest/shrine in `target` (e.g. `type:INTERACT|target:pick Smuggler's Lockbox`, `type:INTERACT|target:pray Shrine of Renewal`, or `type:INTERACT|target:pick` when unnamed).
5. CRITICAL PUZZLE RULE: If an ACTIVE PUZZLE OBSTACLE is listed and the player describes overcoming THAT obstacle (not a separate chest/trap/shrine in `objects:`, not `back`, not `USE`), classify as PUZZLE_ATTEMPT (or LOOK if just observing), NEVER as MOVE!
6. When the current room `type` is `hub` and the player asks about jobs, bounties, missions, or quests, classify as QUEST_BOARD (put any specific quest name in `target` e.g. `type:QUEST_BOARD|target:Whispers of the Sunken Star`, or empty `target:` just to browse the board); when they ask to buy/sell a specific item or trade at the Quartermaster, classify as MERCHANT (preserving the buy/sell request in `target` if specific); when they want to talk to Varek, Bram, Lyra, or NPCs, classify as TALK with target set to the NPC name (or empty).

OUTPUT FORMAT (STRICT — 1 line, pipe-separated TOON, NO markdown):
  type:MOVE|target:Whispering Cotton Fields
  type:LOOK|target:surroundings
  type:INTERACT|target:disarm
  type:USE|target:Healing Potion
  type:TALK|target:guildmaster
  type:PUZZLE_ATTEMPT|target:
  type:QUEST_BOARD|target:
  type:MERCHANT|target:
  type:JOURNAL|target:
  type:REST|target:
  type:STATUS|target:
  type:INVENTORY|target:
  type:MAP|target:
  type:HELP|target:
  type:EXIT_HUB|target:
  type:QUIT|target:
  type:UNKNOWN|target:
"""


def _llm_classify_exploration(user_input: str, available_exits: List[str],
                              settings: Optional[Dict[str, Any]] = None,
                              active_puzzle: str = "",
                              current_node: Optional[dict] = None,
                              quest_data: Optional[dict] = None,
                              previous_room_name: str = "") -> Optional[dict]:
    """
    Sends the player's natural-language input + TOON room context to Flash Lite.
    Returns a parsed dict {"type": ..., "raw_target": ...} or None on failure.
    """
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        return None

    try:
        genai.configure(api_key=api_key)

        model_name = _EXPLORATION_INTENT_MODEL
        if settings:
            model_name = settings.get("llm", {}).get("arbiter_model", model_name)

        generation_config = {
            "temperature": 0.1,
            "response_mime_type": "text/plain",
        }

        model = genai.GenerativeModel(
            model_name=model_name,
            generation_config=generation_config,
            system_instruction=_EXPLORATION_SYSTEM_PROMPT,
        )

        room_toon = (
            TOONConverter.convert_room(current_node, quest_data=quest_data, include_exits=True)
            if current_node
            else ""
        )
        exits_str = ", ".join(available_exits) if available_exits else "none"
        puzzle_block = f"\nACTIVE PUZZLE OBSTACLE: \"{active_puzzle}\"" if active_puzzle else ""
        prev_block = f"\nPREVIOUS ROOM (for backtrack): {previous_room_name}" if previous_room_name else ""
        prompt = (
            f"ROOM STATE (TOON):\n{room_toon}\n"
            f"AVAILABLE EXITS: [{exits_str}]{prev_block}{puzzle_block}\n\n"
            f"PLAYER INPUT:\n{user_input}"
        )

        response = model.generate_content(prompt)
        text = response.text.strip()

        # Parse TOON response
        parsed = TOONConverter.decode(text)
        intent_type = str(parsed.get("type") or "UNKNOWN").upper()

        # Validate: only accept known types
        valid_types = {
            "MOVE", "LOOK", "INTERACT", "USE", "REST", "TALK", "QUEST_BOARD", "MERCHANT",
            "STATUS", "JOURNAL", "INVENTORY", "MAP", "HELP", "EXIT_HUB", "QUIT",
            "PUZZLE_ATTEMPT", "UNKNOWN",
        }
        if intent_type not in valid_types:
            return None

        raw_target = parsed.get("target") or ""
        if intent_type == "PUZZLE_ATTEMPT":
            raw_target = user_input.strip()
        return {"type": intent_type, "raw_target": str(raw_target).strip()}

    except Exception:
        # LLM failed — return None so caller falls back gracefully
        return None


_EXACT_SHORTCUTS = {
    "look": ("LOOK", ""),
    "l": ("LOOK", ""),
    "search": ("LOOK", ""),
    "open": ("INTERACT", "pick"),
    "pick": ("INTERACT", "pick"),
    "unlock": ("INTERACT", "pick"),
    "chest": ("INTERACT", "pick"),
    "force": ("INTERACT", "force"),
    "smash": ("INTERACT", "force"),
    "disarm": ("INTERACT", "disarm"),
    "disable": ("INTERACT", "disarm"),
    "trap": ("INTERACT", "disarm"),
    "pray": ("INTERACT", "pray"),
    "shrine": ("INTERACT", "pray"),
    "interact": ("INTERACT", "auto"),
    "talk": ("TALK", ""),
    "speak": ("TALK", ""),
    "npc": ("TALK", ""),
    "guildmaster": ("TALK", "guildmaster"),
    "varek": ("TALK", "guildmaster"),
    "archivist": ("TALK", "archivist"),
    "lyra": ("TALK", "archivist"),
    "rest": ("REST", ""),
    "back": ("MOVE", "back"),
    "retreat": ("MOVE", "back"),
    "go back": ("MOVE", "back"),
    "return": ("MOVE", "back"),
    "status": ("STATUS", ""),
    "stats": ("STATUS", ""),
    "inventory": ("INVENTORY", ""),
    "inv": ("INVENTORY", ""),
    "bag": ("INVENTORY", ""),
    "journal": ("JOURNAL", ""),
    "codex": ("JOURNAL", ""),
    "quest": ("QUEST_BOARD", ""),
    "quests": ("QUEST_BOARD", ""),
    "quest board": ("QUEST_BOARD", ""),
    "board": ("QUEST_BOARD", ""),
    "shop": ("MERCHANT", ""),
    "merchant": ("MERCHANT", ""),
    "store": ("MERCHANT", ""),
    "quartermaster": ("MERCHANT", ""),
    "vendor": ("MERCHANT", ""),
    "market": ("MERCHANT", ""),
    "buy": ("MERCHANT", ""),
    "sell": ("MERCHANT", ""),
    "hub": ("EXIT_HUB", ""),
    "leave": ("EXIT_HUB", ""),
    "map": ("MAP", ""),
    "m": ("MAP", ""),
    "help": ("HELP", ""),
    "h": ("HELP", ""),
    "?": ("HELP", ""),
    "quit": ("QUIT", ""),
    "exit": ("QUIT", ""),
    "q": ("QUIT", ""),
}


def classify_exploration_intent_smart(
    user_input: str,
    current_node: dict,
    quest_data: Optional[dict] = None,
    settings: Optional[Dict[str, Any]] = None,
    previous_node_id: Optional[str] = None,
) -> dict:
    """
    Natural-Language-First Exploration Router.

    1. Exact single-word UI shortcuts (`look`, `rest`, `status`, `inventory`,
       `journal`, `quest board`, `quit`) execute at 0 ms / 0 tokens without
       ever hijacking multi-word natural-language sentences.
    2. All natural language (including `"move to ..."`, questions, and free speech)
       is classified semantically by the LLM using TOON room state + available exits.
    3. Offline / API-failure / disabled-smart-router fallback uses keyword rules + puzzle context.
    """
    cleaned = (user_input or "").strip()
    if not cleaned:
        return {"type": "UNKNOWN", "raw_target": ""}
    lower = cleaned.lower()

    is_puzzle = current_node.get("event_type", "safe") == "puzzle"
    is_uncleared_puzzle = is_puzzle and not current_node.get("cleared", True)
    active_puzzle = current_node.get("puzzle_obstacle", "") if is_uncleared_puzzle else ""

    # ── Pass 1: Exact UI Command Shortcuts ONLY (no regex sentence hijacking) ──
    if lower in _EXACT_SHORTCUTS:
        itype, target = _EXACT_SHORTCUTS[lower]
        if itype == "INTERACT" and is_uncleared_puzzle and not _node_has_interactive_objects(current_node):
            return {"type": "PUZZLE_ATTEMPT", "raw_target": cleaned}
        return {"type": itype, "raw_target": target}
    if lower in ("move", "go", "walk", "travel"):
        return {"type": "MOVE", "raw_target": ""}

    # ── Pass 2: Natural-Language LLM Classification ─────────────
    smart_enabled = True
    if settings:
        smart_enabled = settings.get("exploration", {}).get("smart_exploration_router", True)

    if smart_enabled:
        from src.services.quest_loader import QuestLoader
        connected_ids = current_node.get("connected_to", [])
        available_exits = []
        if quest_data:
            for nid in connected_ids:
                node = QuestLoader.get_node(quest_data, nid)
                if node:
                    available_exits.append(node.get("name", nid))
        prev_name = ""
        if previous_node_id and quest_data:
            pnode = QuestLoader.get_node(quest_data, previous_node_id)
            if pnode:
                prev_name = pnode.get("name", previous_node_id)

        llm_result = _llm_classify_exploration(
            cleaned,
            available_exits,
            settings,
            active_puzzle=active_puzzle,
            current_node=current_node,
            quest_data=quest_data,
            previous_room_name=prev_name,
        )
        if llm_result is not None:
            if llm_result["type"] == "PUZZLE_ATTEMPT" and not is_uncleared_puzzle:
                return {"type": "UNKNOWN", "raw_target": cleaned}
            if llm_result["type"] == "INTERACT" and is_uncleared_puzzle and not _node_has_interactive_objects(current_node):
                return {"type": "PUZZLE_ATTEMPT", "raw_target": cleaned}
            # Forward movement guard: don't backtrack to previous_node when player asked to go forward
            if (
                llm_result["type"] == "MOVE"
                and previous_node_id
                and quest_data
                and any(w in lower for w in ("forward", "next room", "ahead", "deeper", "onward", "further"))
                and not any(b in lower for b in ("back", "retreat", "previous", "return"))
                and (not prev_name or prev_name.lower() not in lower)
            ):
                tgt_low = str(llm_result.get("raw_target") or "").strip().lower()
                picked_prev = bool(prev_name and tgt_low == prev_name.lower())
                if picked_prev or tgt_low in ("next room", "forward", "ahead", "next", "deeper", "onward"):
                    forward_ids = [nid for nid in connected_ids if nid != previous_node_id]
                    if len(forward_ids) == 1:
                        fn = QuestLoader.get_node(quest_data, forward_ids[0])
                        if fn:
                            llm_result["raw_target"] = fn.get("name", forward_ids[0])
                    elif len(forward_ids) > 1:
                        unvisited_fw = [
                            nid for nid in forward_ids
                            if not (QuestLoader.get_node(quest_data, nid) or {}).get("visited", False)
                        ]
                        if len(unvisited_fw) == 1:
                            fn = QuestLoader.get_node(quest_data, unvisited_fw[0])
                            if fn:
                                llm_result["raw_target"] = fn.get("name", unvisited_fw[0])
            if llm_result["type"] != "UNKNOWN":
                return llm_result
            if is_uncleared_puzzle:
                return {"type": "PUZZLE_ATTEMPT", "raw_target": cleaned}
            return llm_result

    # ── Pass 3: Offline / API-Failure Graceful Fallback ─────────
    fallback = classify_exploration_intent(cleaned)
    if is_uncleared_puzzle and (
        fallback["type"] == "UNKNOWN"
        or (fallback["type"] == "INTERACT" and not _node_has_interactive_objects(current_node))
    ):
        return {"type": "PUZZLE_ATTEMPT", "raw_target": cleaned}
    return fallback



def get_rest_rejection_message(node: dict) -> Optional[str]:
    """
    Python guardrail for REST commands.
    Returns a rejection message string if REST is not allowed, else None.
    """
    event_type = node.get("event_type", "safe")
    cleared = node.get("cleared", True)

    if event_type in ("combat", "boss") and not cleared:
        return "🛑 [SYSTEM] You cannot rest while enemies are in the room! Defeat them first."
    if event_type == "puzzle" and not cleared:
        return "🛑 [SYSTEM] You can't rest here — the room feels dangerous. Find somewhere safer."
    return None  # REST is allowed


def get_move_rejection_message(
    raw_target: str,
    current_node: dict,
    quest_data: Optional[dict] = None,
) -> str:
    """
    Returns a deterministic mechanical rejection for an invalid MOVE,
    listing the real display names of available exits.
    """
    exits = current_node.get("connected_to", [])
    if not exits:
        return "🛑 [SYSTEM] There is nowhere to go from here."
    if quest_data:
        nodes = quest_data.get("nodes", {})
        exit_names = [nodes[nid].get("name", nid) if nid in nodes else nid for nid in exits]
        exits_str = " | ".join(exit_names)
        return (
            f"🛑 [SYSTEM] You can't get to '{raw_target}' from here. "
            f"Available exits: {exits_str}"
        )
    return (
        f"🛑 [SYSTEM] You can't get to '{raw_target}' from here. "
        f"Check the available exits."
    )


if __name__ == "__main__":
    # Quick self-test
    tests = [
        "I walk into the Main Shaft",
        "I go to node_02",
        "look around the room",
        "I want to rest",
        "check the quest board",
        "what's my status",
        "quit",
        "I charge into the darkness",
        "examine the collapsed cart carefully",
    ]
    for t in tests:
        result = classify_exploration_intent(t)
        print(f"  '{t}' -> {result}")
