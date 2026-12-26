"""Campaign Engine Facade — `resume_from_save()` + clean re-exports for modular loops."""
import random

from src.engine._runtime import debug_print, resolve
from src.engine.combat_loop import start_combat_loop
from src.engine.exploration_loop import start_exploration_loop
from src.engine.pre_combat_loop import run_pre_combat_encounter
from src.engine.hub_loop import (
    _launch_quest_from_hub,
    _run_hub_merchant,
    _run_hub_npc_talk,
    start_hub_loop,
)
from src.engine.shared import (
    _finalize_quest_victory,
    _handle_hub_rescue,
    _handle_out_of_combat_use,
    _inject_enemy_from_bestiary,
    _parse_ascii_int,
    _print_inventory_panel,
    _print_status_panel,
    ensure_quick_battle_enemies,
)
from src.logic.enemy_ai import EnemyAI
from src.models.character import Condition
from src.router.exploration_router import classify_exploration_intent_smart
from src.router.intent_router import classify_intent
from src.services.data_manager import DataManager
from src.services.llm_service import LLMService
from src.services.quest_loader import QuestLoader
from src.ui.dashboard import render_dashboard
from src.ui.exploration_ui import render_help

DEBUG_MODE = False


def resume_from_save(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Resumes a saved campaign at its exact saved phase (`HUB`, `EXPLORATION`, or `COMBAT`)
    without resetting an in-progress quest or active battle back to the Hub.
    """
    DataManagerCls = resolve("DataManager", DataManager)
    QuestLoaderCls = resolve("QuestLoader", QuestLoader)
    start_combat_fn = resolve("start_combat_loop", start_combat_loop)
    start_explore_fn = resolve("start_exploration_loop", start_exploration_loop)
    start_hub_fn = resolve("start_hub_loop", start_hub_loop)
    finalize_victory_fn = resolve("_finalize_quest_victory", _finalize_quest_victory)
    hub_rescue_fn = resolve("_handle_hub_rescue", _handle_hub_rescue)

    data_manager = DataManagerCls(data_path)
    settings = data_manager.load_settings()
    party, enemies, _, _, global_state = data_manager.load_game(settings=settings)
    if not party:
        print("   ❌ No character found in save file. Please start a New Game.")
        return "EXIT"

    # Guard against corrupted/unrecovered 0 HP / UNCONSCIOUS saves
    if all(p.condition in (Condition.DEAD, Condition.UNCONSCIOUS) or p.hp <= 0 for p in party):
        hub_rescue_fn("the dungeon", data_manager, settings)
        return start_hub_fn(data_path=data_path)

    phase = str(global_state.get("current_phase") or "HUB").upper()
    quest_id = global_state.get("current_quest_id")
    node_id = global_state.get("current_node_id")
    in_combat = bool(global_state.get("is_in_combat", False) and enemies)

    has_active_quest = bool(quest_id and quest_id != "hub")
    if has_active_quest and (in_combat or phase in ("COMBAT", "EXPLORATION")):
        saved_q = data_manager.load_quest_state(quest_id) or QuestLoaderCls.load_quest(quest_id)
        if saved_q:
            q_name = saved_q.get("name", quest_id)
            if not in_combat and global_state.get("_climax_choice_pending"):
                finalize_victory_fn(quest_id, q_name, data_manager, settings)
                return start_hub_fn(data_path=data_path)
            res = start_explore_fn(
                data_path=data_path,
                quest_id=quest_id,
                starting_node_id=node_id,
                resume_in_combat=in_combat,
            )
            if res == "EXIT":
                return "EXIT"
            if res == "DEFEAT":
                hub_rescue_fn(q_name, data_manager, settings)
                return start_hub_fn(data_path=data_path)
            if res == "VICTORY":
                finalize_victory_fn(quest_id, q_name, data_manager, settings)
            return start_hub_fn(data_path=data_path)

    if in_combat or phase == "COMBAT":
        res = start_combat_fn(data_path=data_path)
        if res in ("EXIT", "DEFEAT"):
            return res
        return start_hub_fn(data_path=data_path)

    return start_hub_fn(data_path=data_path)
