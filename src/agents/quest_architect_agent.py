"""
QuestArchitectAgent — generates quest board entries from world lore and character context.

Outputs a JSON array of quest summaries (title, description, theme, enemy_tags).
Uses the Arbiter model (low temp) for structured output reliability.
Python validates the schema before returning.
"""
import json
import re
from typing import List, Dict, Any, Optional
from src.agents.base import BaseLLMProvider
from src.logic.dungeon_generator import normalize_difficulty
from src.models.toon_converter import TOONConverter
from src.services.data_manager import DataManager


# Hardcoded fallback board entries for when LLM fails
_FALLBACK_BOARD = [
    {
        "quest_id": "rat_cellar",
        "name": "Trouble in the Cellar",
        "description": "The Guild's own cellar has been overrun by unusually aggressive goblins and cellar beasts. "
                       "Clear them out before they ruin the supply stores.",
        "theme": "vermin",
        "difficulty": "easy",
        "enemy_tags": ["goblin"],
        "num_nodes": 3,
    },
    {
        "quest_id": "wolf_hollow",
        "name": "Shadows in Timber Hollow",
        "description": "Pack alpha wolves have been cornering Guild couriers along the pine ridge. "
                       "Track the pack to its den and reopen the trail.",
        "theme": "beasts",
        "difficulty": "normal",
        "enemy_tags": ["wolf"],
        "num_nodes": 5,
    },
    {
        "quest_id": "bandit_road",
        "name": "Bandit Ambush on the King's Road",
        "description": "Merchant caravans have reported armed bandits blocking the eastern road. "
                       "The Guild needs someone to clear the route.",
        "theme": "bandit",
        "difficulty": "hard",
        "enemy_tags": ["bandit"],
        "num_nodes": 6,
    },
    {
        "quest_id": "cult_sanctum",
        "name": "Bells of the Ash Sanctum",
        "description": "Dark acolytes have raised bone-wardens beneath an abandoned belltower. "
                       "Breach their inner sanctum and stop the ritual.",
        "theme": "undead",
        "difficulty": "deadly",
        "enemy_tags": ["cultist", "skeleton"],
        "num_nodes": 7,
    },
]


class QuestArchitectAgent(BaseLLMProvider):

    def generate_quest_board(
        self,
        character_toon: str,
        world_lore: str,
        bestiary_tags: List[str],
        num_quests: int = 3,
        existing_quest_ids: List[str] = None,
        story_memory=None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """
        Generates quest board summaries that match the world lore, character, and story beats.

        Returns a list of dicts, each with:
          quest_id, name, description, theme, enemy_tags, num_nodes

        Falls back to hardcoded entries if LLM fails or returns invalid JSON.
        """
        existing_ids = existing_quest_ids or []
        existing_clause = ""
        if existing_ids:
            existing_clause = (
                f"\nALREADY ON THE BOARD (do NOT duplicate these): {', '.join(existing_ids)}\n"
            )

        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=10)
        story_clause = f"\nCAMPAIGN HISTORY:\n{story_block}\n" if story_block else ""

        from src.logic.world_flags import format_world_flags_toon
        wf_toon = format_world_flags_toon(global_state, limit=6)
        wf_clause = (
            f"\nWORLD REPUTATION & PAST CHOICES (TOON — weave 1 follow-up contract reacting to these consequences if fitting):\n{wf_toon}\n"
            if wf_toon
            else ""
        )

        tags_str = json.dumps(bestiary_tags)

        prompt = f"""You are a quest designer for a dark-fantasy TTRPG.
Generate exactly {num_quests} quest board postings for an Adventurer's Guild.

CHARACTER CONTEXT:
{character_toon}

WORLD LORE:
{world_lore[:1500]}
{story_clause}{wf_clause}{existing_clause}
AVAILABLE ENEMY TYPES (you MUST only use tags from this list):
{tags_str}

OUTPUT FORMAT (TOON SYNTAX ONLY - STRICT):
You MUST NOT output JSON or XML. You must output exactly {num_quests} lines of pipe-separated key:value pairs.
Each line must represent a single quest posting with the following keys:
- quest_id: a unique snake_case identifier (e.g. "haunted_chapel")
- name: a short quest title (e.g. "The Haunted Chapel")
- description: 1-2 sentence hook for the quest board
- theme: one word theme (e.g. "undead", "bandits", "beasts")
- difficulty: choose one of easy | normal | hard | deadly (when generating multiple quests, provide a balanced difficulty mix)
- enemy_tags: array of 1-2 tags from the AVAILABLE ENEMY TYPES list above inside brackets (e.g. [skeleton,cultist])
- num_nodes: integer between 3 and 8 (matching difficulty scale)

CRITICAL: Output EXACTLY {num_quests} lines. Do NOT write any code fences, introduction, or explanations. Use only pipe (|) delimiters.

EXAMPLE OUTPUT:
quest_id:burned_chapel|name:The Burned Chapel|description:Strange lights flicker in the ruins of the old chapel on Gallows Hill.|theme:undead|difficulty:normal|enemy_tags:[skeleton,cultist]|num_nodes:5
"""

        for attempt in range(2):
            try:
                response = self.model.generate_content(prompt)
                raw = response.text.strip()

                # Parse TOON lines
                lines = [line.strip() for line in raw.split('\n') if line.strip()]
                # Strip ``` if present
                lines = [line for line in lines if not line.startswith("```")]

                quests = []
                for line in lines:
                    q = TOONConverter.decode(line)
                    if q:
                        quests.append(q)

                if not isinstance(quests, list):
                    raise ValueError("Response is not a list of quests")

                # Validate each quest entry
                validated = []
                for idx, q in enumerate(quests, 1):
                    if not all(k in q for k in ("quest_id", "name", "description", "enemy_tags", "num_nodes")):
                        continue
                    # Strict path-safe slug for quest_id (prevents ../ traversal)
                    raw_qid = re.sub(r"[^a-z0-9_]", "_", str(q["quest_id"]).lower())
                    raw_qid = re.sub(r"_+", "_", raw_qid).strip("_")
                    if not raw_qid or raw_qid.startswith("_"):
                        raw_qid = f"quest_{idx}"
                    q["quest_id"] = raw_qid
                    # Enforce enemy_tags against bestiary
                    if not isinstance(q["enemy_tags"], list):
                        q["enemy_tags"] = [str(q["enemy_tags"])]
                    q["enemy_tags"] = [t for t in q["enemy_tags"] if t in bestiary_tags]
                    if not q["enemy_tags"]:
                        q["enemy_tags"] = [bestiary_tags[0]]  # fallback to first tag
                    # Clamp num_nodes safely per entry without aborting the batch
                    try:
                        parsed_nodes = int(q.get("num_nodes", 4))
                    except (ValueError, TypeError):
                        parsed_nodes = 4
                    q["num_nodes"] = max(3, min(10, parsed_nodes))
                    # Normalize difficulty tier
                    q["difficulty"] = normalize_difficulty(q.get("difficulty", "normal"))
                    # Set theme default
                    if "theme" not in q or not q["theme"]:
                        q["theme"] = "adventure"
                    validated.append(q)

                if len(validated) >= 1:
                    return validated[:num_quests]

                # If nothing validated, retry
                if attempt == 0:
                    continue

            except Exception as e:
                if attempt == 0:
                    continue
                print(f"   ⚠️ Quest board generation failed: {e}")

        # Fallback
        print("   📋 [SYSTEM] Using fallback quest board.")
        return _FALLBACK_BOARD[:num_quests]
