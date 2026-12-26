"""
LLMService — backward-compatible façade over the specialized agent layer.

All callers (evaluation_runner.py, intents.py, intent_router.py, game_loop.py, startup.py)
import this class unchanged. Internally it delegates every method to the correct agent.

Architecture:
  LLMService
    ├── ArbiterAgent   → get_creative_judgment, categorize_item
    ├── NarratorAgent  → narrate_result, narrate_combat_round, summarize_combat
    ├── CampaignAgent  → generate_recap, generate_prologue
    └── CharacterAgent → generate_narrative_profile, expand_world_lore
"""
from typing import List, Dict, Any, Deque, Optional
from src.models.character import Character
from src.agents.arbiter_agent import ArbiterAgent
from src.agents.narrator_agent import NarratorAgent
from src.agents.campaign_agent import CampaignAgent
from src.agents.character_agent import CharacterAgent
from src.agents.quest_architect_agent import QuestArchitectAgent
from src.agents.quest_cartographer_agent import QuestCartographerAgent
from src.agents.tactician_agent import TacticianAgent
from src.agents.chronicler_agent import ChroniclerAgent


class LLMService:
    """
    Public façade — identical interface to the original monolith.
    Instantiates all four agents with the same settings object,
    then delegates each method call to the appropriate agent.
    """

    def __init__(self, settings: Optional[Dict[str, Any]] = None):
        self._arbiter = ArbiterAgent(settings=settings)
        self._narrator = NarratorAgent(settings=settings)
        self._campaign = CampaignAgent(settings=settings)
        self._character = CharacterAgent(settings=settings)
        self._quest_architect = QuestArchitectAgent(settings=settings)
        self._quest_cartographer = QuestCartographerAgent(settings=settings)
        self._tactician = TacticianAgent(settings=settings)
        self._chronicler = ChroniclerAgent(settings=settings)

    # ─── Arbiter ─────────────────────────────────────────────
    def get_creative_judgment(
        self,
        party_state: List[Character],
        enemies_state: List[Character],
        active_player: Character,
        action_description: str,
        combat_memory: Optional[Deque[str]] = None,
        story_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        world_lore: str = "",
        active_clues: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        return self._arbiter.get_creative_judgment(
            party_state, enemies_state, active_player,
            action_description, combat_memory, story_memory,
            global_state=global_state,
            world_lore=world_lore,
            active_clues=active_clues,
        )

    def categorize_item(self, item_name: str) -> Dict[str, Any]:
        return self._arbiter.categorize_item(item_name)

    # ─── Narrator ────────────────────────────────────────────
    def narrate_result(self, action_text: str, roll_result: int, dc: int, is_success: bool) -> str:
        return self._narrator.narrate_result(action_text, roll_result, dc, is_success)

    def narrate_combat_round(
        self,
        action_log: str,
        combat_context: str,
        combat_memory: Optional[Deque[str]] = None,
        story_memory: Optional[Deque[str]] = None,
        world_lore: str = "",
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_combat_round(
            action_log, combat_context, combat_memory, story_memory, world_lore,
            active_clues=active_clues, global_state=global_state
        )

    def summarize_combat(self, combat_memory: Deque[str]) -> str:
        return self._narrator.summarize_combat(combat_memory)

    # ─── Campaign ────────────────────────────────────────────
    def generate_recap(
        self,
        log_lines: Optional[List[str]] = None,
        story_memory=None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._campaign.generate_recap(log_lines, story_memory=story_memory, global_state=global_state)

    def generate_prologue(self, character_toon: str, world_lore: str) -> Dict[str, str]:
        return self._campaign.generate_prologue(character_toon, world_lore)

    # ─── Character ───────────────────────────────────────────
    def generate_narrative_profile(self, bio: str, edit_instructions: str = "") -> Dict[str, Any]:
        return self._character.generate_narrative_profile(bio, edit_instructions)

    def expand_world_lore(self, concept: str, edit_instructions: str = "") -> str:
        return self._character.expand_world_lore(concept, edit_instructions)

    # ─── Exploration Narrator ────────────────────────────────────
    def narrate_room_entry(
        self, node: dict, world_lore: str = "", story_memory=None,
        quest_data: dict = None, active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_room_entry(
            node, world_lore, story_memory, quest_data=quest_data,
            active_clues=active_clues, global_state=global_state,
        )

    def narrate_exploration_look(
        self, node: dict, world_lore: str = "", quest_data: dict = None,
        story_memory=None, active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        focus_target: str = "",
    ) -> str:
        return self._narrator.narrate_exploration_look(
            node, world_lore, quest_data=quest_data,
            story_memory=story_memory, active_clues=active_clues,
            global_state=global_state, focus_target=focus_target,
        )

    def judge_pre_combat_approach(
        self,
        player: Character,
        enemies: List[Character],
        node: dict,
        action_description: str,
        dcs: Optional[Dict[str, Any]] = None,
        world_lore: str = "",
        story_memory: Optional[Deque[str]] = None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._arbiter.judge_pre_combat_approach(
            player, enemies, node, action_description,
            dcs=dcs, world_lore=world_lore, story_memory=story_memory,
            active_clues=active_clues, global_state=global_state,
        )

    def narrate_encounter_start(
        self, node: dict, enemy_name: str, world_lore: str = "",
        story_memory=None, active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        approach_outcome: str = "charge",
    ) -> str:
        return self._narrator.narrate_encounter_start(
            node, enemy_name, world_lore,
            story_memory=story_memory, active_clues=active_clues,
            global_state=global_state, approach_outcome=approach_outcome,
        )

    def narrate_node_cleared(
        self, node: dict, world_lore: str = "", cleared_by: str = "combat",
        story_memory=None, active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_node_cleared(
            node, world_lore, cleared_by=cleared_by,
            story_memory=story_memory, active_clues=active_clues, global_state=global_state,
        )

    def narrate_hub_welcome(
        self, player_name: str, world_lore: str = "", story_memory=None,
        prologue_text: str = "", global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_hub_welcome(
            player_name, world_lore, story_memory, prologue_text, global_state=global_state
        )

    def narrate_merchant_voice(
        self, player, event_type: str = "greeting", item_name: str = "",
        world_lore: str = "", global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_merchant_voice(
            player, event_type=event_type, item_name=item_name,
            world_lore=world_lore, global_state=global_state,
        )

    def narrate_npc_dialogue(
        self, player, npc_spec: Dict[str, Any], player_prompt: str = "",
        world_lore: str = "", story_memory=None,
        global_state: Optional[Dict[str, Any]] = None,
        active_chapter: Optional[Dict[str, Any]] = None,
    ) -> str:
        return self._narrator.narrate_npc_dialogue(
            player, npc_spec, player_prompt=player_prompt,
            world_lore=world_lore, story_memory=story_memory,
            global_state=global_state, active_chapter=active_chapter,
        )

    def consume_last_npc_rp_worthy(self) -> bool:
        return self._narrator.consume_last_npc_rp_worthy()

    # ─── Quest Generation ───────────────────────────────────
    def generate_quest_board(
        self, character_toon: str, world_lore: str, bestiary_tags: List[str],
        num_quests: int = 3, existing_quest_ids: List[str] = None,
        story_memory=None, global_state: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        return self._quest_architect.generate_quest_board(
            character_toon, world_lore, bestiary_tags, num_quests, existing_quest_ids,
            story_memory=story_memory, global_state=global_state,
        )

    def generate_quest_map(self, quest_summary: Dict[str, Any], world_lore: str,
                           bestiary_tags: List[str]) -> Dict[str, Any]:
        return self._quest_cartographer.generate_quest_map(
            quest_summary, world_lore, bestiary_tags
        )

    # ─── Puzzle Judgment ────────────────────────────────────
    def judge_puzzle_attempt(
        self, player, puzzle_obstacle: str, base_dc: int,
        action_description: str, world_lore: str = "",
        story_memory=None, active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._arbiter.judge_puzzle_attempt(
            player, puzzle_obstacle, base_dc, action_description,
            world_lore, story_memory, active_clues=active_clues, global_state=global_state
        )

    # ─── Boss Tactician ─────────────────────────────────────
    def plan_boss_turn(
        self,
        boss: Character,
        party: List[Character],
        enemies: List[Character],
        round_number: int = 1,
        world_lore: str = "",
        combat_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        can_telegraph: bool = True,
        enraged: bool = False,
    ) -> Dict[str, Any]:
        return self._tactician.plan_boss_turn(
            boss, party, enemies, round_number=round_number,
            world_lore=world_lore, combat_memory=combat_memory,
            global_state=global_state, can_telegraph=can_telegraph, enraged=enraged,
        )

    def generate_boss_enrage_cry(
        self,
        boss: Character,
        world_lore: str = "",
        combat_memory: Optional[Deque[str]] = None,
    ) -> str:
        return self._tactician.generate_boss_enrage_cry(
            boss, world_lore=world_lore, combat_memory=combat_memory,
        )

    # ─── World Chronicler (Climax Moral Choices) ────────────
    def generate_climax_dilemma(
        self,
        player: Character,
        quest_name: str,
        boss_name: str = "",
        world_lore: str = "",
        story_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._chronicler.generate_climax_dilemma(
            player, quest_name, boss_name=boss_name, world_lore=world_lore,
            story_memory=story_memory, global_state=global_state,
        )

    def resolve_custom_verdict(
        self,
        player: Character,
        quest_name: str,
        dilemma_setup: str,
        player_verdict: str,
        world_lore: str = "",
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        return self._chronicler.resolve_custom_verdict(
            player, quest_name, dilemma_setup, player_verdict,
            world_lore=world_lore, global_state=global_state,
        )
