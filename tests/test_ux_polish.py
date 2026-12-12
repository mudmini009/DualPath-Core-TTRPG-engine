"""Regression tests for the 4 UX & polish improvements from playtest feedback."""
import io
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

from src.agents.character_agent import CharacterAgent
from src.engine import startup
from src.engine.game_loop import start_combat_loop
from src.logic.merchant import get_catalog
from src.logic.pre_combat import compute_pre_combat_dcs
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.services.data_manager import DataManager
from src.ui.character_sheet import render_character_sheet, render_world_lore_preview
from src.ui.dashboard import render_dashboard
from src.ui.exploration_ui import (
    render_exploration_dashboard,
    render_help,
    render_hub_dashboard,
    render_journal,
    render_merchant_shop,
    render_pre_combat_panel,
    render_pre_combat_result_banner,
)
from src.ui.theme import STANDARD_PANEL_WIDTH, dm_speech, strip_ansi, visible_len


# ─── 1. ONBOARDING / NAMING FLOW ────────────────────────────────────────────────

def test_custom_character_inline_rename_does_not_reroll_or_reprompt(tmp_path):
    """[2] Rename Hero updates the sheet inline with 0 extra LLM calls, and custom flow skips _get_character_name."""
    llm = MagicMock()
    llm.generate_narrative_profile.side_effect = lambda *a, **k: {
        "archetype_tag": "rogue",
        "name": "Silas",
        "dynamic_title": "The Gutter Phantom",
        "lore": "A quick-fingered infiltrator surviving the undercity.",
        "stat_justification": "Agility and cunning mark you as a Rogue.",
        "flavor_trinkets": "Grease-stained lockpicks, A half-empty vial of volatile fluid",
    }
    llm.generate_prologue.return_value = {"prologue": "Kaelen steps into the Guild."}

    # Simulate: Bio -> [2] Rename -> "" (rejected) -> "Kaelen" -> [1] Accept
    inputs = iter(["A swift alley thief.", "2", "", "Kaelen", "1"])
    buf = io.StringIO()
    with patch("builtins.input", lambda *a: next(inputs)), \
         patch("src.engine.startup.clear_screen"), \
         redirect_stdout(buf):
        base_stats, archetype, profile = startup._generate_custom_character(llm)

    assert archetype == "rogue"
    assert profile["name"] == "Kaelen"
    assert llm.generate_narrative_profile.call_count == 1
    out = strip_ansi(buf.getvalue())
    assert "CHARACTER SHEET — SILAS" in out
    assert "CHARACTER SHEET — KAELEN" in out
    assert "Starting Purse: 25g" in out

    # Now verify full initialize_new_game skips _get_character_name & second sheet render
    llm.generate_narrative_profile.reset_mock()
    save_file = str(tmp_path / "active.json")
    lore_file = str(tmp_path / "lore.txt")
    # Sequence: "2" (Custom) -> bio -> "1" (Accept Silas) -> "1" (Preset World) -> "1" (World 1) -> "1" (Use) -> "" (Enter)
    full_inputs = iter(["2", "A swift alley thief.", "1", "1", "1", "1", ""])
    full_buf = io.StringIO()
    with patch("builtins.input", lambda *a: next(full_inputs)), \
         patch("src.engine.startup.clear_screen"), \
         patch("src.engine.startup.ACTIVE_FILE", save_file), \
         patch("src.engine.startup.ACTIVE_LORE_FILE", lore_file), \
         patch("src.engine.startup.DataManager.clear_log"), \
         patch("src.engine.startup.DataManager.append_to_log"), \
         patch("src.engine.startup._get_character_name", side_effect=AssertionError("Should not re-prompt name!")), \
         patch("src.engine.startup.render_character_sheet", wraps=render_character_sheet) as spy_sheet, \
         redirect_stdout(full_buf):
        ok = startup.initialize_new_game(llm)

    assert ok is True
    assert spy_sheet.call_count == 1
    party, _, _, _, _ = DataManager(save_file).load_game()
    assert party[0].name == "Silas"


# ─── 2. NO DUPLICATE COMBAT DASHBOARD ───────────────────────────────────────────

def test_combat_dashboard_printed_once_per_player_turn(tmp_path):
    """When enemy wins initiative and misses, dashboard prints once at player's turn (and not again on '?')."""
    save_file = str(tmp_path / "combat.json")
    hero = Character(
        "player1", "Silas", "Rogue", hp=17, max_hp=17, ac=14,
        stats={Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1}, zone=Zone.NEAR,
        inventory=["Healing Potion", "Smoke Bomb", "Twin Daggers"],
        abilities=[Ability("Quick Slash", RechargeType.SHORT_REST, 2, 2)],
    )
    goblin = Character(
        "e1", "Scavenger Rat", "Minion", hp=10, max_hp=10, ac=12,
        stats={Stat.PHYS: 1}, zone=Zone.NEAR,
    )
    dm = DataManager(save_file)
    dm.save_game([hero], [goblin], global_state={"is_in_combat": True, "current_quest_id": "sample_dungeon"})

    fake_llm = MagicMock()
    fake_llm.narrate_combat_round.return_value = "The rat lunges wildly and misses."

    # Force goblin to win initiative (roll 20 vs hero roll 1)
    init_rolls = iter([1, 20])
    cmds = iter(["?", "quit"])

    buf = io.StringIO()
    with patch("src.logic.dice_roller.random.randint", lambda a, b: next(init_rolls)), \
         patch("src.engine.game_loop.LLMService", return_value=fake_llm), \
         patch("src.engine.game_loop.EnemyAI.take_single_turn", return_value=["Scavenger Rat misses Silas (MISS!)"]), \
         patch("src.engine.game_loop.DataManager.append_to_log"), \
         patch("src.engine.game_loop.render_dashboard", wraps=render_dashboard) as spy_dash, \
         patch("src.engine.game_loop.render_help"), \
         patch("builtins.input", lambda *a: next(cmds)), \
         redirect_stdout(buf):
        res = start_combat_loop(data_path=save_file)

    assert res == "EXIT"
    assert spy_dash.call_count == 1
    out = strip_ansi(buf.getvalue())
    assert out.count("COMBAT DASHBOARD") == 1
    assert "[Scavenger Rat's Turn]" in out
    assert "[Silas's Turn]" in out


# ─── 3. TRINKET SPLITTING & NORMALIZATION ───────────────────────────────────────

def test_trinkets_split_into_separate_inventory_items():
    assert startup._parse_trinkets("Grease-stained lockpicks; A half-empty vial of volatile fluid") == [
        "Grease-stained lockpicks",
        "A half-empty vial of volatile fluid",
    ]
    assert startup._parse_trinkets(["Item A; Item B", "Item C"]) == ["Item A", "Item B", "Item C"]

    agent = CharacterAgent.__new__(CharacterAgent)
    agent.model = MagicMock()
    agent.model.generate_content.return_value = MagicMock(
        text="archetype_tag:rogue|name:Silas|dynamic_title:Shadow|lore:Street survivor.|stat_justification:Quick.|flavor_trinkets:Grease-stained lockpicks; A half-empty vial of volatile fluid"
    )
    prof = agent.generate_narrative_profile("street thief")
    assert prof["flavor_trinkets"] == "Grease-stained lockpicks, A half-empty vial of volatile fluid"

    hero = Character(
        "player1", "Silas", "Rogue", hp=17, max_hp=17, ac=14,
        stats={Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1}, zone=Zone.NEAR,
        inventory=["Healing Potion", "Smoke Bomb", "Twin Daggers"] + startup._parse_trinkets(prof["flavor_trinkets"]),
    )
    gob = Character("e1", "Goblin", "Minion", hp=8, max_hp=8, ac=12, stats={}, zone=Zone.NEAR)
    buf = io.StringIO()
    with redirect_stdout(buf):
        render_dashboard([hero], [gob])
    out = strip_ansi(buf.getvalue())
    assert "Grease-stained lockpicks | A half-empty vial" in out
    assert "lockpicks; A half-empty" not in out


# ─── 4. WORLD LORE STYLING & UNIFORM BOX WIDTHS (<= 76 COLS) ───────────────────

def _assert_uniform_box(rendered: str, max_outer_width: int = STANDARD_PANEL_WIDTH + 2):
    lines = [strip_ansi(ln) for ln in rendered.splitlines() if ln.strip()]
    assert lines, "Expected non-empty box output"
    widths = [visible_len(ln) for ln in lines]
    assert max(widths) <= max_outer_width, f"Line exceeded {max_outer_width} cols ({max(widths)}): {lines[widths.index(max(widths))]!r}"
    # Check outer frame lines match top & bottom
    frame_lines = [ln for ln in lines if ln.startswith(("╭", "╰", "│", "├")) or ln.lstrip().startswith(("╔", "╚", "║"))]
    if frame_lines:
        assert len({visible_len(ln) for ln in frame_lines if not ln.lstrip().startswith("║")}) == 1


def test_world_lore_strips_markdown_hashes_and_all_boxes_uniform_width():
    lore = (
        "### Atmosphere & Setting\n"
        "A rain-slicked metropolis of brass towers and drowned alleys.\n\n"
        "### Key Factions\n"
        "The Clockwork Guild and the Ember Syndicate vie for control."
    )
    buf_lore = io.StringIO()
    with patch("src.ui.character_sheet.clear_screen"), redirect_stdout(buf_lore):
        render_world_lore_preview(lore)
    lore_out = strip_ansi(buf_lore.getvalue())
    assert "### " not in lore_out
    assert "✦ ATMOSPHERE & SETTING" in lore_out
    assert "✦ KEY FACTIONS" in lore_out
    _assert_uniform_box(lore_out)

    hero = Character(
        "player1", "Silas", "Rogue", hp=17, max_hp=17, ac=14,
        stats={Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1}, zone=Zone.NEAR,
        inventory=["Healing Potion", "Smoke Bomb", "Twin Daggers", "Grease-stained lockpicks", "Vial of volatile fluid"],
        abilities=[Ability("Quick Slash", RechargeType.SHORT_REST, 2, 2)],
        gold=80,
    )
    gs = {"time": {"day": 1, "hour": 8, "phase": "Morning"}, "campaign_arc": {"current_stage": 0}}
    enemy = Character("e1", "Clockwork Bruiser", "Brute", hp=18, max_hp=18, ac=13, stats={}, zone=Zone.FAR)
    node = {
        "name": "Clockwork Foundry",
        "event_type": "puzzle",
        "cleared": False,
        "puzzle_obstacle": "A pair of sparking brass pistons slams across the narrow catwalk.",
        "puzzle_base_dc": 13,
        "connected_to": ["n2"],
        "trap": {"name": "Arc Wire Snare", "detected": True, "disarm_dc": 12, "save_stat": "PHYS", "save_dc": 12},
        "interactables": [
            {"kind": "chest", "name": "Reinforced Iron Coffer", "lock_dc": 13, "force_dc": 14},
            {"kind": "shrine", "name": "Shrine of Valor", "summary": "+2 Attack & Spell Hit/Dmg"},
        ],
    }
    qdata = {"name": "Foundry Heist", "nodes": {"n1": node, "n2": {"name": "Boiler Core", "visited": False}}}

    dcs_combat = compute_pre_combat_dcs([enemy], quest_data={"difficulty": "hard"}, node={"name": "Foundry Hall", "event_type": "combat"})
    boss_foe = Character("b1", "Clockwork Overseer", "Boss", hp=40, max_hp=40, ac=15, stats={})
    dcs_boss = compute_pre_combat_dcs([boss_foe], quest_data={"difficulty": "deadly"}, node={"name": "Core Sanctum", "event_type": "boss"})

    renders = []
    for fn in [
        lambda: render_hub_dashboard([hero], gs, available_quests=[{"id": "sample_dungeon", "name": "Smuggler Mine"}]),
        lambda: render_merchant_shop(hero, get_catalog(), global_state=gs),
        lambda: render_dashboard([hero], [enemy]),
        lambda: render_exploration_dashboard([hero], node, gs, quest_name="Foundry Heist", quest_data=qdata),
        lambda: render_character_sheet("Silas", "rogue", {"hp": 17, "max_hp": 17, "ac": 14, "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1}, "inventory": hero.inventory, "abilities": [{"name": "Quick Slash", "max_uses": 2, "recharge_type": "short_rest"}]}, lore="A swift thief."),
        lambda: render_journal(world_lore=lore, story_memory=["Entered the Guildhall."], global_state={"prologue_summary": "Rain falls on brass."}),
        lambda: render_help("combat"),
        lambda: render_help("hub"),
        lambda: render_help("exploration"),
        lambda: dm_speech("A long atmospheric narration about brass gears, volatile fluids, and lurking shadows."),
        lambda: render_pre_combat_panel(hero, [enemy], {"name": "Foundry Hall", "event_type": "combat"}, dcs_combat, previous_room_name="Outer Catwalk With Long Name"),
        lambda: render_pre_combat_panel(hero, [boss_foe], {"name": "Core Sanctum", "event_type": "boss"}, dcs_boss, previous_room_name="Boiler Core"),
        lambda: render_pre_combat_result_banner("AMBUSH", {"success": True, "roll": 16, "modifier": 4, "total": 20, "dc": 12, "stat": "PHYS", "perk_note": "Scout +2"}, {"spent_item": "Smoke Bomb"}),
        lambda: render_pre_combat_result_banner("PARLEY", {"success": True, "roll": 14, "modifier": 2, "total": 16, "dc": 13, "stat": "SOC", "perk_note": "Guild Rep +1"}, {"spent_gold": 15, "xp_gain": 25}),
    ]:
        b = io.StringIO()
        with redirect_stdout(b):
            fn()
        renders.append(b.getvalue())

    for out in renders:
        _assert_uniform_box(out)
    assert "### " not in strip_ansi(renders[5])
    assert "✦ ATMOSPHERE & SETTING" in strip_ansi(renders[5])
