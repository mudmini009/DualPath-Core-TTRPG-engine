"""Regression tests for all P0-P3 & 80-col beauty fixes from the 7-agent live playtest."""
import io
import json
import os
from collections import deque
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import main as game_main
from src.engine.game_loop import start_combat_loop, start_hub_loop
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.router import intent_router
from src.router.exploration_router import classify_exploration_intent
from src.router.intents import execute_fixed_action
from src.services.data_manager import DataManager
from src.ui.dashboard import render_dashboard
from src.ui.exploration_ui import (
    render_campaign_arc_banner,
    render_dungeon_map,
    render_exploration_dashboard,
    render_hub_dashboard,
    render_journal,
)
from src.ui.menu import main_menu, recap_menu
from src.ui.theme import STANDARD_PANEL_WIDTH, dm_speech, strip_ansi, visible_len


def _assert_box_le_76(rendered: str, label: str = "box"):
    lines = [strip_ansi(ln) for ln in rendered.splitlines() if ln.strip()]
    assert lines, f"Expected output for {label}"
    widths = [visible_len(ln) for ln in lines]
    assert max(widths) <= STANDARD_PANEL_WIDTH + 2, (
        f"{label} exceeded 76 cols ({max(widths)}): {lines[widths.index(max(widths))]!r}"
    )
    frame_lines = [ln for ln in lines if ln.startswith(("╭", "╰", "│", "├"))]
    if frame_lines:
        assert len({visible_len(ln) for ln in frame_lines}) == 1, f"Unaligned frame in {label}"


# ─── 1. P0 PALADIN SMITE, FULL-HP GUARD & CONSUMABLE-IN-ABILITY ────────────────

def test_smite_ability_full_hp_guard_and_consumable_redirect():
    pal = Character(
        "player1", "Seraphina", "Paladin", hp=20, max_hp=20, ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 1, Stat.SOC: 2}, zone=Zone.NEAR,
        inventory=["Healing Potion", "Greatsword"],
        abilities=[
            Ability("Smite", RechargeType.LONG_REST, 2, 2),
            Ability("Lay on Hands", RechargeType.LONG_REST, 1, 1),
            Ability("Sacred Shield", RechargeType.SHORT_REST, 1, 1),
        ],
    )
    gob = Character("e1", "Ashen Sentinel", "Brute", hp=30, max_hp=30, ac=12, stats={Stat.PHYS: 1}, zone=Zone.NEAR)

    # 1a. Smite out of melee range refunds charge + preserves turn
    pal.zone = Zone.FAR
    ok_far, _ = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Smite", "target": "e1"}, pal, [gob], lambda *a: None)
    assert ok_far is False and pal.abilities[0].current_uses == 2 and pal.has_acted is False

    # 1b. Smite miss in melee refunds charge
    pal.zone = Zone.NEAR
    with patch("src.logic.dice_roller.random.randint", return_value=2):
        ok_miss, msg_miss = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Smite", "target": "e1"}, pal, [gob], lambda *a: None)
    assert ok_miss is True and "misses" in msg_miss and pal.abilities[0].current_uses == 2

    # 1c. Smite hit deals weapon + 2d8 radiant & spends 1 charge
    pal.reset_turn()
    with patch("src.logic.dice_roller.random.randint", return_value=12):
        ok_hit, msg_hit = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Smite", "target": "e1"}, pal, [gob], lambda *a: None)
    assert ok_hit is True and "Unknown ability" not in msg_hit and "Divine Smite strikes" in msg_hit
    assert pal.abilities[0].current_uses == 1 and gob.hp < 30

    # 1d. Lay on Hands at full HP refuses without spending charge or turn
    pal.reset_turn()
    ok_lh, msg_lh = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Lay on Hands", "target": "player1"}, pal, [gob], lambda *a: None)
    assert ok_lh is False and "already at full HP" in msg_lh and pal.abilities[1].current_uses == 1 and pal.has_acted is False

    # 1e. Cleanse heal skill (Sacred Shield) at full HP WITH debuff still cleanses
    pal.condition = Condition.BLINDED
    ok_ss, _ = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Sacred Shield", "target": "player1"}, pal, [gob], lambda *a: None)
    assert ok_ss is True and pal.condition == Condition.NORMAL and pal.abilities[2].current_uses == 0

    # 1f. ABILITY misrouted with inventory item ("Healing Potion") redirects cleanly to USE
    pal.reset_turn()
    pal.hp = 10
    ok_use, _ = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Healing Potion", "target": "player1"}, pal, [gob], lambda *a: None)
    assert ok_use is True and pal.hp == 20 and "Healing Potion" not in pal.inventory


# ─── 2. DEBUG OFF, FAST COMMANDS, NO PREMATURE ROUND N+1 & DEFEAT CLEAR ─────────

def test_debug_off_fast_combat_cmds_no_premature_round_and_defeat_clear(tmp_path):
    with open("data/config/settings.json", "r", encoding="utf-8") as f:
        cfg = json.load(f)
    assert cfg["engine"]["debug_mode"] is False
    assert intent_router.DEBUG_MODE is False or os.getenv("DEBUG_MODE", "").lower() == "true"

    # Fast commands ("what do I do?", "check my bag", "status") do not call classify_intent or spend turn
    save_file = str(tmp_path / "combat.json")
    hero = Character("player1", "Garrick", "Fighter", hp=20, max_hp=20, ac=16, stats={Stat.PHYS: 3}, zone=Zone.NEAR, inventory=["Healing Potion"])
    gob = Character("e1", "Goblin", "Minion", hp=5, max_hp=5, ac=10, stats={Stat.PHYS: 0}, zone=Zone.NEAR)
    DataManager(save_file).save_game([hero], [gob], global_state={"is_in_combat": True, "current_quest_id": "sample_dungeon"})

    fake_llm = MagicMock()
    fake_llm.summarize_combat.return_value = "Garrick felled the goblin swiftly."
    rolls = iter([20, 1, 15, 8])  # init hero 20, gob 1, atk hit 15, dmg 8
    cmds = iter(["what do I do?", "check my bag", "status", "attack e1"])
    buf = io.StringIO()
    with patch("src.logic.dice_roller.random.randint", lambda a, b: next(rolls)), \
         patch("src.engine.game_loop.LLMService", return_value=fake_llm), \
         patch("src.engine.game_loop.classify_intent", return_value={"type": "FIXED", "command": "ATTACK", "target": "e1", "attack_type": "melee"}) as spy_ci, \
         patch("src.engine.game_loop.DataManager.append_to_log"), \
         patch("builtins.input", lambda *a: next(cmds)), \
         redirect_stdout(buf):
        res = start_combat_loop(data_path=save_file)

    assert res == "VICTORY"
    assert spy_ci.call_count == 1  # only "attack e1" hit the LLM router
    out = strip_ansi(buf.getvalue())
    assert "ROUND 2" not in out
    assert "Dead (UNCONSCIOUS)" not in out
    assert "(DEFEATED)" in out
    assert "LLM Arbiter Online" not in out

    # Defeat clears combat_memory so next combat summary never hallucinates prior defeat
    save_defeat = str(tmp_path / "defeat.json")
    hero2 = Character("player1", "Seraphina", "Paladin", hp=1, max_hp=20, ac=10, stats={Stat.PHYS: 0}, zone=Zone.NEAR)
    hero2.used_last_stand = True
    ogre = Character("e1", "Ogre", "Brute", hp=25, max_hp=25, ac=12, stats={Stat.PHYS: 3}, zone=Zone.NEAR)
    DataManager(save_defeat).save_game(
        [hero2], [ogre],
        combat_memory=deque(["Seraphina collapsed."], maxlen=25),
        global_state={"is_in_combat": True, "current_quest_id": "sample_dungeon"},
    )
    rolls2 = iter([1, 20])  # ogre wins init
    with patch("src.logic.dice_roller.random.randint", lambda a, b: next(rolls2)), \
         patch("src.engine.game_loop.LLMService", return_value=fake_llm), \
         patch("src.engine.game_loop.EnemyAI.take_single_turn", side_effect=lambda e, p, **k: (setattr(p[0], "hp", 0), setattr(p[0], "condition", Condition.UNCONSCIOUS), ["Ogre crushed Seraphina!"])[2]), \
         patch("src.engine.game_loop.DataManager.append_to_log"), \
         redirect_stdout(io.StringIO()):
        res_def = start_combat_loop(data_path=save_defeat)
    assert res_def == "DEFEAT"
    _, _, cm_after, sm_after, gs_after = DataManager(save_defeat).load_game()
    assert list(cm_after) == []
    assert gs_after["is_in_combat"] is False
    assert any("DEFEAT" in s for s in sm_after)


# ─── 3. EXPLORATION ROUTER & HUB CONTINUITY ─────────────────────────────────────

def test_exploration_help_and_hub_welcome_skips_stale_prologue(tmp_path):
    assert classify_exploration_intent("what do I do?")["type"] == "HELP"

    save_file = str(tmp_path / "hub.json")
    hero = Character("player1", "Roland", "Fighter", hp=20, max_hp=20, ac=16, stats={Stat.PHYS: 3}, zone=Zone.NEAR)
    sm = deque(["[PROLOGUE] Alley brawl.", "Roland cleared Smuggler's Mine."], maxlen=30)
    DataManager(save_file).save_game(
        [hero], [], story_memory=sm,
        global_state={"current_phase": "HUB", "current_quest_id": "hub", "prologue_summary": "Alley brawl."},
    )
    fake_llm = MagicMock()
    fake_llm.narrate_hub_welcome.return_value = "Welcome back from the mine, Roland."
    with patch("src.engine.game_loop.LLMService", return_value=fake_llm), \
         patch("src.engine.game_loop.DataManager.append_phase_header"), \
         patch("src.engine.game_loop.DataManager.append_to_log"), \
         patch("builtins.input", side_effect=["quit"]), \
         redirect_stdout(io.StringIO()):
        start_hub_loop(data_path=save_file)
    # Must pass empty prologue_text when non-prologue story beats already exist!
    _, args, kwargs = fake_llm.mock_calls[0]
    assert args[3] == ""


# ─── 4. STRICT <= 76-COL VISUAL BEAUTY & MARKDOWN STRIPPING ─────────────────────

def test_all_previously_overflowing_screens_stay_within_76_cols():
    for ln in game_main.BANNER.splitlines():
        assert visible_len(ln) <= STANDARD_PANEL_WIDTH + 2, f"BANNER line > 76: {ln!r}"

    # dm_speech strips **bold** / *italics* and avoids double emojis
    buf_dm = io.StringIO()
    with redirect_stdout(buf_dm):
        dm_speech("You step into **The Smog-Choked Alley** amid *Saiyasart* sparks.", label="🪙 GUILD QUARTERMASTER")
    dm_out = strip_ansi(buf_dm.getvalue())
    assert "**" not in dm_out and "*Saiyasart*" not in dm_out
    assert "🎭 🪙" not in dm_out
    _assert_box_le_76(dm_out, "dm_speech")

    # Main Menu + Continue Recap with very long hero + quest names
    orig_cwd = os.getcwd()
    try:
        # Use a temp copy of data/active inside a temp cwd
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "data", "active"), exist_ok=True)
            hero = Character(
                "player1", "Seraphina Stormweaver", "Paladin", hp=28, max_hp=28, ac=18,
                stats={Stat.PHYS: 3, Stat.MENT: 2, Stat.SOC: 2}, zone=Zone.NEAR,
                level=5, xp=750, gold=250, attack_bonus=2, spell_bonus=2,
                abilities=[
                    Ability("Smite", RechargeType.LONG_REST, 2, 2),
                    Ability("Lay on Hands", RechargeType.LONG_REST, 1, 1),
                    Ability("Sacred Shield", RechargeType.SHORT_REST, 1, 1),
                    Ability("Judgment", RechargeType.SHORT_REST, 2, 2),
                ],
            )
            DataManager(os.path.join(td, "data", "active", "campaign_active.json")).save_game(
                [hero], [], global_state={"current_phase": "EXPLORATION", "current_quest_id": "arc_ch2_foundry"}
            )
            os.chdir(td)
            for fn, lbl in [
                (lambda: main_menu(), "main_menu"),
                (lambda: recap_menu(), "recap_menu"),
            ]:
                b = io.StringIO()
                with patch("src.ui.menu.clear_screen"), patch("builtins.input", return_value="4" if lbl == "main_menu" else "n"), redirect_stdout(b):
                    fn()
                _assert_box_le_76(b.getvalue(), lbl)
    finally:
        os.chdir(orig_cwd)

    # Hub Dashboard with ATK+MAG & 4 abilities
    gs = {"time": {"day": 1, "hour": 8, "phase": "Morning"}, "campaign_arc": {"current_stage": 1}}
    b_hub = io.StringIO()
    with redirect_stdout(b_hub):
        render_hub_dashboard([hero], gs, available_quests=[{"id": "sample_dungeon", "name": "Mine"}])
    _assert_box_le_76(b_hub.getvalue(), "render_hub_dashboard")

    # Combat Dashboard with 3 long-named enemies all in NEAR
    enemies = [
        Character("e1", "Ashen Sentinel Captain", "Brute", hp=20, max_hp=20, ac=13, stats={}, zone=Zone.NEAR),
        Character("e2", "Ashen Boneguard Elite", "Skirmisher", hp=15, max_hp=15, ac=12, stats={}, zone=Zone.NEAR),
        Character("e3", "Hobgoblin War-Captain of Iron", "Boss", hp=35, max_hp=35, ac=14, stats={}, zone=Zone.NEAR),
    ]
    b_cd = io.StringIO()
    with redirect_stdout(b_cd):
        render_dashboard([hero], enemies)
    _assert_box_le_76(b_cd.getvalue(), "render_dashboard_multi_near")

    # Campaign Arc Unlock Banner
    b_arc = io.StringIO()
    with redirect_stdout(b_arc):
        render_campaign_arc_banner(
            {"arc_name": "The Shattered Signet Conspiracy"},
            {"next_chapter": {"name": "Ch. II: The Blighted Foundry", "difficulty": "hard"}},
        )
    _assert_box_le_76(b_arc.getvalue(), "render_campaign_arc_banner")

    # Dungeon Map with multi-room exits + Exploration Cleared puzzle counter + Journal raw ### clue stripping
    qdata = {
        "name": "Ch. I: The Whispering Outpost",
        "entrance_node": "n1",
        "nodes": {
            "n1": {"name": "The Crumbling Watchpost", "event_type": "safe", "visited": True, "cleared": True, "connected_to": ["n2", "n3"]},
            "n2": {"name": "The Scout's Last Stand", "event_type": "puzzle", "visited": True, "cleared": True, "connected_to": ["n1"]},
            "n3": {"name": "The Raider's Cache", "event_type": "combat", "visited": False, "cleared": False, "connected_to": ["n1"]},
        },
    }
    b_map = io.StringIO()
    with redirect_stdout(b_map):
        render_dungeon_map(qdata, "n1")
    _assert_box_le_76(b_map.getvalue(), "render_dungeon_map")

    b_exp = io.StringIO()
    with redirect_stdout(b_exp):
        render_exploration_dashboard([hero], qdata["nodes"]["n1"], gs, quest_name=qdata["name"], quest_data=qdata)
    exp_out = strip_ansi(b_exp.getvalue())
    assert "Cleared: 1/2" in exp_out
    assert "[0] Return to Guildhall" in exp_out
    _assert_box_le_76(exp_out, "render_exploration_dashboard")

    b_j = io.StringIO()
    with redirect_stdout(b_j):
        render_journal(discovered_clues=["Ashen Antechamber: ### The Sealed Crypt\nCenturies ago, **Guild** paladins sealed the gate."])
    j_out = strip_ansi(b_j.getvalue())
    assert "###" not in j_out and "**" not in j_out
    _assert_box_le_76(j_out, "render_journal")
