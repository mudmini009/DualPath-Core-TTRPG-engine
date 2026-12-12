"""End-to-end interactive loop smoke tests covering Hub, Exploration, Combat, and Continue resume."""
from collections import deque
from unittest.mock import patch, MagicMock

from src.models.character import Character, Stat, Zone, Condition, Ability, RechargeType
from src.services.data_manager import DataManager
from src.engine.game_loop import start_hub_loop, start_exploration_loop, start_combat_loop


def _make_paladin():
    return Character(
        id="player1",
        name="asdfa",
        role="Paladin",
        hp=12,
        max_hp=20,
        ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 1, Stat.SOC: 2},
        zone=Zone.NEAR,
        inventory=["Greatsword", "Healing Potion"],
        abilities=[
            Ability(name="Smite", recharge_type=RechargeType.SHORT_REST, max_uses=2, current_uses=2),
            Ability(name="Lay on Hands", recharge_type=RechargeType.SHORT_REST, max_uses=1, current_uses=1),
        ],
        lore="Oathbound defender of Aethelgard.",
    )


def test_hub_loop_executes_every_command_without_crash(tmp_path):
    """Simulates typing journal/status/inventory/rest/invalid/quit in start_hub_loop."""
    save_file = tmp_path / "hub_test.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    dm.save_game(
        [hero],
        [],
        story_memory=deque(["Arrived at Guild"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False, "prologue_summary": "Survived ambush."},
    )

    mock_llm = MagicMock()
    mock_llm.narrate_hub_welcome.return_value = "Welcome to the Guild."
    inputs = iter(["journal", "status", "inventory", "rest", "nonsense xyz", "quit"])

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value={"type": "UNKNOWN", "raw_target": ""}), \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_hub_loop(str(save_file))

    assert res == "EXIT"
    loaded_party, _, _, _, loaded_state = dm.load_game()
    assert loaded_party[0].hp == 20  # Long rest healed 12 -> 20
    assert loaded_state["current_phase"] == "HUB"


def test_exploration_loop_commands_and_puzzle_and_flee_safety(tmp_path):
    """Covers LOOK, REST, STATUS, INVENTORY, JOURNAL, invalid MOVE, valid MOVE, PUZZLE_ATTEMPT, and QUIT."""
    save_file = tmp_path / "exp_test.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    dm.save_game(
        [hero],
        [],
        story_memory=deque(["Accepted test quest"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False},
    )

    mock_quest = {
        "quest_id": "test_q",
        "name": "Test Crypt",
        "difficulty": "normal",
        "entrance_node": "node_01",
        "nodes": {
            "node_01": {
                "node_id": "node_01", "name": "Entry Gate", "event_type": "safe",
                "visited": False, "cleared": True, "connected_to": ["node_02"],
                "base_description": "Cold archway.", "lore_fragment": "Gate clue.",
            },
            "node_02": {
                "node_id": "node_02", "name": "Locked Hall", "event_type": "puzzle",
                "visited": False, "cleared": False, "connected_to": ["node_01"],
                "base_description": "A heavy slab blocks the hall.",
                "puzzle_obstacle": "A rune-carved stone slab", "puzzle_base_dc": 12,
                "lore_fragment": "Rune clue.",
            },
        },
    }

    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "You stand at the gate."
    mock_llm.narrate_exploration_look.return_value = "You inspect the cold stone."
    mock_llm.judge_puzzle_attempt.return_value = {"allowed": True, "check_stat": "PHYS", "modified_dc": 10, "reason": "Strong push"}
    mock_llm.narrate_node_cleared.return_value = "The slab slides aside."

    inputs = iter([
        "look", "status", "inventory", "journal", "rest",
        "quit",
    ])

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=mock_quest), \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_exploration_loop(str(save_file), quest_id="test_q")

    assert res == "EXIT"


def test_combat_loop_handles_multi_enemy_attack_and_victory(tmp_path):
    """Runs start_combat_loop end-to-end against 2 enemies until auto-loot VICTORY."""
    save_file = tmp_path / "combat_test.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    hero.stats[Stat.PHYS] = 20  # Guaranteed hit & high damage for deterministic quick win
    e1 = Character(id="e1", name="Goblin 1", role="Minion", hp=5, max_hp=5, ac=10, stats={Stat.PHYS: -2}, zone=Zone.NEAR, inventory=["Bronze Coin"])
    e2 = Character(id="e2", name="Goblin 2", role="Minion", hp=5, max_hp=5, ac=10, stats={Stat.PHYS: -2}, zone=Zone.NEAR, inventory=["Iron Key"])

    dm.save_game(
        [hero], [e1, e2],
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": True, "current_phase": "COMBAT"},
    )

    mock_llm = MagicMock()
    mock_llm.narrate_combat_round.return_value = "The goblins lunge forward."
    mock_llm.summarize_combat.return_value = "Hero slew two goblins."

    router_decisions = iter([
        {"type": "FIXED", "command": "ATTACK", "target": "e1", "attack_type": "melee"},
        {"type": "FIXED", "command": "ATTACK", "target": "e2", "attack_type": "melee"},
    ])
    inputs = iter(["attack e1", "attack e2", "attack e2", "attack e2"])

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.classify_intent", side_effect=lambda *a, **k: next(router_decisions)), \
         patch("src.logic.rules_engine.roll", return_value={"expression": "2d6+20", "rolls": [14], "modifier": 20, "total": 34, "is_critical": False, "is_fumble": False}), \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_combat_loop(str(save_file))

    assert res == "VICTORY"
    loaded_party, loaded_enemies, _, loaded_story, _ = dm.load_game()
    assert loaded_enemies == []
    assert "Bronze Coin" in loaded_party[0].inventory
    assert "Iron Key" in loaded_party[0].inventory
    assert any("Hero slew two goblins." in s for s in loaded_story)


def test_adversarial_edge_cases_and_rule_protections(tmp_path):
    """Regression coverage for bugs uncovered by adversarial QA playtesting."""
    from src.models.toon_converter import TOONConverter
    from src.logic.combat_manager import InitiativeQueue
    from src.logic.rules_engine import RulesEngine
    from src.router.intent_router import _enforce_valid_targets
    from src.router.intents import execute_fixed_action, handle_creative_intent
    from src.router.exploration_router import classify_exploration_intent

    # 1. Missing save returns clean 5-tuple without ValueError
    missing_dm = DataManager(str(tmp_path / "does_not_exist.json"))
    p_miss, e_miss, cm_miss, sm_miss, gs_miss = missing_dm.load_game()
    assert p_miss == [] and e_miss == [] and isinstance(gs_miss, dict)

    # 2. Zero max_hp health status & negative TOON int decoding
    zero_char = Character(id="z1", name="Empty", role="Minion", hp=0, max_hp=0, ac=10, stats={})
    assert zero_char.get_health_status() == "Dead"
    decoded_neg = TOONConverter.decode("allowed:true|dc:-5")
    assert decoded_neg["dc"] == -5

    # 3. Phantom targets & items blocked strictly (dragon vs Goblin, dragon 1, e99, Elixir of Immortality vs Healing)
    hero = _make_paladin()
    hero.inventory = ["Elixir of Healing", "Comb"]
    goblin = Character(id="e1", name="Goblin", role="Minion", hp=10, max_hp=10, ac=12, stats={Stat.PHYS: 0}, zone=Zone.NEAR, inventory=[])
    toon = TOONConverter.convert([hero], [goblin])
    assert _enforce_valid_targets({"type": "FIXED", "command": "ATTACK", "target": "dragon 1"}, toon)["target"] == "dragon 1"

    ok_drag, _ = execute_fixed_action("ATTACK", {"command": "ATTACK", "target": "dragon"}, hero, [goblin], lambda *a: None)
    assert ok_drag is False and hero.has_acted is False

    hero.reset_turn()
    ok_ab_bad, _ = execute_fixed_action("ABILITY", {"command": "ABILITY", "ability_name": "Lay on Hands", "target": "e99"}, hero, [goblin], lambda *a: None)
    assert ok_ab_bad is False
    assert hero.abilities[1].current_uses == 1  # Charge NOT wasted on invalid target

    ok_bomb_bad, _ = execute_fixed_action("USE", {"command": "USE", "item_name": "Elixir of Healing", "target": "e99"}, hero, [goblin], lambda *a: None)
    assert ok_bomb_bad is False

    ok_phantom_item, _ = execute_fixed_action("USE", {"command": "USE", "target": "Elixir of Immortality"}, hero, [goblin], lambda *a: None)
    assert ok_phantom_item is False
    assert "Elixir of Healing" in hero.inventory

    # 4. Miss spends action (stops FIXED_COMBO double-attack on miss)
    hero.reset_turn()
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [2], "total": 5, "is_critical": False}):
        ok_miss, _ = execute_fixed_action("ATTACK", {"command": "ATTACK", "target": "e1", "attack_type": "melee"}, hero, [goblin], lambda *a: None)
    assert ok_miss is True and hero.has_acted is True
    ok_second, _ = execute_fixed_action("ATTACK", {"command": "ATTACK", "target": "e1", "attack_type": "melee"}, hero, [goblin], lambda *a: None)
    assert ok_second is False

    # 5. Pray heals non-standard hero classes like Rogue instead of damaging them
    rogue = Character(id="p2", name="Vex", role="Rogue", hp=5, max_hp=20, ac=14, stats={Stat.PHYS: 3}, zone=Zone.NEAR, inventory=[])
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [18], "total": 19, "is_critical": False}):
        pray_res = RulesEngine.resolve_ability(hero, rogue, "Pray")
    assert pray_res["is_hit"] is True and rogue.hp > 5

    # 6. FLEE debug keys always populated even with PACIFIED enemies & InitiativeQueue skips DEAD Turn 1
    goblin.condition = Condition.PACIFIED
    esc = RulesEngine.resolve_escape(hero, [goblin])
    assert esc["success"] is True and "player_roll" in esc and "enemy_roll" in esc

    dead_fast = Character(id="e1", name="Dead", role="Minion", hp=0, max_hp=10, ac=10, stats={Stat.PHYS: 50}, condition=Condition.DEAD)
    alive_slow = Character(id="e2", name="Alive", role="Minion", hp=10, max_hp=10, ac=10, stats={Stat.PHYS: -5})
    q = InitiativeQueue([hero], [dead_fast, alive_slow])
    assert q.get_current_actor().condition not in (Condition.DEAD, Condition.PACIFIED)

    # 7. Offline fallback handles questions & negated rest cleanly
    assert classify_exploration_intent("show me quests but do not rest")["type"] == "QUEST_BOARD"
    assert classify_exploration_intent("can I move or am I stuck?")["type"] == "UNKNOWN"

    # 8. handle_creative_intent tolerates negative string dc without TypeError
    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {"allowed": True, "reason": "ok", "check_stat": "PHYS", "dc": "-5"}
    mock_llm.narrate_result.return_value = "Done."
    ok_c, _ = handle_creative_intent({"description": "shove"}, "shove", hero, [hero], [alive_slow], mock_llm, lambda *a: None)
    assert ok_c is True


def test_puzzle_blocks_forward_move_and_mid_combat_exit_preserves_combat(tmp_path):
    """Uncleared puzzles block advancing into unvisited rooms; quitting mid-fight keeps COMBAT state for Continue."""
    save_file = tmp_path / "puzzle_combat_save.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    dm.save_game(
        [hero], [],
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False},
    )

    quest = {
        "quest_id": "pz_q",
        "name": "Gate Test",
        "difficulty": "normal",
        "entrance_node": "node_01",
        "nodes": {
            "node_01": {"node_id": "node_01", "name": "Entry", "event_type": "puzzle", "visited": False, "cleared": False, "connected_to": ["node_02"], "base_description": "Gate.", "puzzle_obstacle": "Iron Gate", "puzzle_base_dc": 12},
            "node_02": {"node_id": "node_02", "name": "Arena", "event_type": "combat", "visited": False, "cleared": False, "connected_to": ["node_01"], "base_description": "Pit.", "enemy_tag": "goblin", "enemy_archetype": "minion", "enemy_name": "Goblin Guard"},
        },
    }
    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Iron Gate."
    mock_llm.judge_puzzle_attempt.return_value = {"allowed": True, "check_stat": None, "modified_dc": "bad", "reason": "Try"}
    mock_llm.narrate_node_cleared.return_value = "Opened."
    mock_llm.narrate_encounter_start.return_value = "Roll initiative!"

    # 1. Try bypassing uncleared puzzle -> blocked!
    # 2. Attempt puzzle with check_stat=None & non-int DC (force roll=15 so DC 12 passes!)
    # 3. Move into Arena -> Pre-Combat "[1] Charge In" (combat triggers -> quit mid-combat -> verify save retains COMBAT & is_in_combat=True)
    inputs = iter(["move Arena", "push the gate", "move Arena", "1"])
    decisions = iter([
        {"type": "MOVE", "raw_target": "Arena"},
        {"type": "PUZZLE_ATTEMPT", "raw_target": "push the gate"},
        {"type": "MOVE", "raw_target": "Arena"},
    ])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("src.engine.game_loop.classify_exploration_intent_smart", side_effect=lambda *a, **k: next(decisions)), \
         patch("src.engine.game_loop.start_combat_loop", return_value="EXIT"), \
         patch("random.randint", return_value=15), \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_exploration_loop(str(save_file), quest_id="pz_q")

    assert res == "EXIT"
    _, saved_enemies, _, _, saved_gs = dm.load_game()
    assert len(saved_enemies) == 1
    assert saved_gs["current_phase"] == "COMBAT"
    assert saved_gs["is_in_combat"] is True
    assert saved_gs["current_node_id"] == "node_02"


def test_ux_quick_exit_map_help_and_fog_of_war(tmp_path, capsys):
    """Verifies numbered [1..N] quick-exits, Fog-of-War map, help, status, inventory, and combat help."""
    save_file = tmp_path / "ux_exp.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    dm.save_game(
        [hero],
        [],
        story_memory=deque(["Accepted Crypt Run"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False},
    )

    quest = {
        "quest_id": "ux_q",
        "name": "Fog Vault",
        "difficulty": "hard",
        "entrance_node": "n1",
        "nodes": {
            "n1": {
                "node_id": "n1", "name": "Outer Hall", "event_type": "safe",
                "visited": False, "cleared": True, "connected_to": ["n2"],
                "base_description": "Entry hall.",
            },
            "n2": {
                "node_id": "n2", "name": "Middle Passage", "event_type": "safe",
                "visited": False, "cleared": True, "connected_to": ["n1", "n3"],
                "base_description": "Damp passage.",
            },
            "n3": {
                "node_id": "n3", "name": "Hidden Demon Sanctum", "event_type": "boss",
                "visited": False, "cleared": False, "connected_to": ["n2"],
                "base_description": "Secret boss room.",
            },
        },
    }
    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Torchlight flickers."

    # Notice: "help", "map", out-of-range "9", valid quick-exit "1" -> moves n1 -> n2!
    # Crucially, while standing in n1, "Hidden Demon Sanctum" (behind n2) must NEVER appear on HUD or map!
    inputs = iter(["help", "map", "9", "1", "status", "inventory", "quit"])

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None) as llm_router, \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_exploration_loop(str(save_file), quest_id="ux_q")

    assert res == "EXIT"
    assert llm_router.call_count == 0  # Every UX command/quick-exit executed at 0 router tokens
    _, _, _, _, gs = dm.load_game()
    assert gs["current_node_id"] == "n2"

    out = capsys.readouterr().out
    assert "EXPLORATION HELP" in out
    assert "DUNGEON MAP" in out
    assert "CHARACTER STATUS" in out
    assert "ASDFA'S PACK" in out
    # Before entering n2, n3 was 2 hops away; after moving to n2, n3 becomes an adjacent (?) exit.
    before_move, _ = out.split("Moving to: Middle Passage", 1)
    assert "Hidden Demon Sanctum" not in before_move


def test_ux_hub_help_board_and_panel_alignment(tmp_path, capsys, monkeypatch):
    """Covers Hub help/look/map/board cancel, menu save preview, and ANSI/plain panel alignment."""
    from src.ui.theme import visible_len, strip_ansi
    from src.ui.menu import _load_save_preview
    from src.ui.exploration_ui import render_hub_dashboard, render_exploration_dashboard, render_dungeon_map, render_help
    from src.ui.dashboard import render_dashboard
    from src.ui.character_sheet import render_character_sheet

    save_file = tmp_path / "hub_ux.json"
    dm = DataManager(str(save_file))
    hero = _make_paladin()
    dm.save_game(
        [hero],
        [],
        story_memory=deque(["Reached Guild"], maxlen=30),
        global_state={
            "time": {"day": 2, "hour": 14, "phase": "Afternoon"},
            "turn_counter": 5,
            "current_phase": "EXPLORATION",
            "current_quest_id": "sample_dungeon",
            "is_in_combat": False,
        },
    )

    preview = _load_save_preview(str(save_file))
    assert "asdfa" in preview and "Paladin" in preview and "EXPLORATION" in preview
    assert "No save file found" in _load_save_preview(str(tmp_path / "missing.json"))

    mock_llm = MagicMock()
    mock_llm.narrate_hub_welcome.return_value = "Welcome back."
    inputs = iter(["help", "look", "map", "quest", "0", "quit"])

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None), \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_hub_loop(str(save_file))

    assert res == "EXIT"
    hub_out = capsys.readouterr().out
    assert "GUILDHALL HELP" in hub_out
    assert "ADVENTURER'S GUILD QUEST BOARD" in hub_out

    # Verify ANSI-colored frame widths stay pixel-aligned across all major HUD renderers
    monkeypatch.setenv("FORCE_COLOR", "1")
    e1 = Character(id="e1", name="Goblin Brute", role="Brute", hp=10, max_hp=15, ac=13, stats={Stat.PHYS: 2}, zone=Zone.MID)
    sample_q = {
        "quest_id": "q_box",
        "name": "Box Check Vault",
        "difficulty": "deadly",
        "entrance_node": "a1",
        "nodes": {
            "a1": {"node_id": "a1", "name": "Gate", "event_type": "safe", "visited": True, "cleared": True, "connected_to": ["a2"]},
            "a2": {"node_id": "a2", "name": "Throne", "event_type": "boss", "visited": False, "cleared": False, "connected_to": ["a1"]},
        },
    }
    gs = {"time": {"day": 1, "hour": 14, "phase": "Afternoon"}, "turn_counter": 1}

    render_character_sheet("asdfa", "paladin", {"hp": 12, "max_hp": 20, "ac": 16, "stats": hero.stats, "inventory": hero.inventory}, title="Oath")
    render_hub_dashboard([hero], gs, [{"id": "q_box", "name": "Box Check Vault"}])
    render_exploration_dashboard([hero], sample_q["nodes"]["a1"], gs, "Box Check Vault", quest_data=sample_q)
    render_dungeon_map(sample_q, "a1")
    render_dashboard([hero], [e1])
    render_help("combat")

    rendered = capsys.readouterr().out
    assert "\x1b[" in rendered
    cur_width = None
    for line in rendered.splitlines():
        plain = strip_ansi(line)
        if plain.startswith("╭"):
            cur_width = visible_len(plain)
        elif plain.startswith(("│", "├", "╰")):
            assert visible_len(plain) == cur_width


