"""Architecture & facade parity regression tests for modularized codebase."""
from pathlib import Path

from src.engine import (
    _runtime,
    archetypes,
    character_wizard,
    combat_loop,
    exploration_loop,
    game_loop,
    hub_loop,
    pre_combat_loop,
    shared,
    startup,
    world_wizard,
)
from src.logic import abilities, items, pre_combat, rules_engine
from src.router import creative_handler, intents, target_matching
from src.ui import banners, codex_ui, exploration_ui, hub_ui


def test_dead_rag_stub_removed_and_game_loop_is_facade():
    root = Path(__file__).resolve().parent.parent
    assert not (root / "src" / "services" / "rag_service.py").exists()

    game_loop_lines = (root / "src" / "engine" / "game_loop.py").read_text(encoding="utf-8").splitlines()
    assert len(game_loop_lines) < 150


def test_engine_runtime_debug_flag_sync():
    prev = game_loop.DEBUG_MODE
    try:
        _runtime.set_debug_mode(True)
        assert game_loop.DEBUG_MODE is True
        assert _runtime.is_debug_mode() is True
        _runtime.set_debug_mode(False)
        assert game_loop.DEBUG_MODE is False
    finally:
        _runtime.set_debug_mode(prev)


def test_engine_loop_facade_exports():
    assert game_loop.start_combat_loop is combat_loop.start_combat_loop
    assert game_loop.start_exploration_loop is exploration_loop.start_exploration_loop
    assert game_loop.run_pre_combat_encounter is pre_combat_loop.run_pre_combat_encounter
    assert game_loop.start_hub_loop is hub_loop.start_hub_loop
    assert game_loop._run_hub_merchant is hub_loop._run_hub_merchant
    assert game_loop._run_hub_npc_talk is hub_loop._run_hub_npc_talk
    assert game_loop._launch_quest_from_hub is hub_loop._launch_quest_from_hub
    assert game_loop._parse_ascii_int is shared._parse_ascii_int
    assert game_loop._print_status_panel is shared._print_status_panel
    assert game_loop._print_inventory_panel is shared._print_inventory_panel
    assert game_loop._handle_out_of_combat_use is shared._handle_out_of_combat_use
    assert game_loop.ensure_quick_battle_enemies is shared.ensure_quick_battle_enemies
    assert game_loop._inject_enemy_from_bestiary is shared._inject_enemy_from_bestiary
    assert game_loop._finalize_quest_victory is shared._finalize_quest_victory
    assert game_loop._handle_hub_rescue is shared._handle_hub_rescue
    assert callable(exploration_loop._pick_interactable)


def test_startup_facade_exports():
    assert startup.PREMADE_CHAR_DIR == archetypes.PREMADE_CHAR_DIR
    assert startup.HARDCODED_ARCHETYPES is archetypes.HARDCODED_ARCHETYPES
    assert startup.HARDCODED_BESTIARY is archetypes.HARDCODED_BESTIARY
    assert startup._parse_trinkets is archetypes._parse_trinkets
    assert startup._load_archetype_math is archetypes._load_archetype_math
    assert startup._select_premade_character is character_wizard._select_premade_character
    assert startup._generate_custom_character is character_wizard._generate_custom_character
    assert startup._get_character_name is character_wizard._get_character_name
    assert startup.PREMADE_LORE_DIR == world_wizard.PREMADE_LORE_DIR
    assert startup._select_world_lore is world_wizard._select_world_lore
    assert startup._select_premade_lore is world_wizard._select_premade_lore
    assert startup._generate_custom_lore is world_wizard._generate_custom_lore


def test_logic_router_and_ui_facade_exports():
    assert callable(items.use_item)
    assert callable(items.resolve_item)
    assert callable(abilities.apply_heal_and_cure)
    assert callable(abilities.apply_damage_ability)
    assert callable(abilities.apply_aoe_ability)
    assert callable(abilities.resolve_ability)
    assert callable(rules_engine.RulesEngine.resolve_ability)
    assert callable(rules_engine.RulesEngine.resolve_item)
    assert callable(rules_engine.RulesEngine.use_item)

    assert intents._ORDINAL_WORDS is target_matching._ORDINAL_WORDS
    assert intents._find_target is target_matching._find_target
    assert intents._match_inventory_item is target_matching._match_inventory_item
    assert intents._ALLOWED_CREATIVE_CONDITIONS is creative_handler._ALLOWED_CREATIVE_CONDITIONS
    assert intents.handle_creative_intent is creative_handler.handle_creative_intent

    assert exploration_ui.render_level_up_banner is banners.render_level_up_banner
    assert exploration_ui.render_last_stand_banner is banners.render_last_stand_banner
    assert exploration_ui.render_hub_rescue_banner is banners.render_hub_rescue_banner
    assert exploration_ui.render_trap_banner is banners.render_trap_banner
    assert exploration_ui.render_object_result_banner is banners.render_object_result_banner
    assert exploration_ui.render_pre_combat_panel is banners.render_pre_combat_panel
    assert exploration_ui.render_pre_combat_result_banner is banners.render_pre_combat_result_banner
    assert callable(pre_combat.compute_pre_combat_dcs)
    assert callable(pre_combat.resolve_pre_combat_roll)
    assert exploration_ui.render_campaign_arc_banner is banners.render_campaign_arc_banner
    assert exploration_ui._SHOP_SHORT_SUMMARIES is hub_ui._SHOP_SHORT_SUMMARIES
    assert exploration_ui.render_hub_dashboard is hub_ui.render_hub_dashboard
    assert exploration_ui.render_merchant_shop is hub_ui.render_merchant_shop
    assert exploration_ui.render_journal is codex_ui.render_journal
    assert exploration_ui.render_help is codex_ui.render_help
