"""Unit, integration, and TUI tests for #2 Saving Throws & Solo Last Stand / Hub Rescue."""
from collections import deque
from unittest.mock import MagicMock, patch

from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.services.data_manager import DataManager
from src.logic.rules_engine import RulesEngine
from src.logic.enemy_ai import EnemyAI
from src.logic.progression import (
    LAST_STAND_DCS,
    RESCUE_RECOVERY_HOURS,
    apply_hub_rescue,
    get_last_stand_dc,
)
from src.ui.dashboard import render_dashboard
from src.ui.exploration_ui import render_hub_rescue_banner, render_last_stand_banner
from src.ui.theme import strip_ansi, visible_len
from src.engine.game_loop import start_combat_loop, start_hub_loop


def _make_hero(hp: int = 20, max_hp: int = 20, gold: int = 100) -> Character:
    return Character(
        id="player1",
        name="Alden",
        role="Fighter",
        hp=hp,
        max_hp=max_hp,
        ac=15,
        stats={Stat.PHYS: 3, Stat.MENT: 1, Stat.SOC: 0},
        zone=Zone.NEAR,
        inventory=["Longsword", "Healing Potion"],
        abilities=[Ability("Second Wind", RechargeType.SHORT_REST, 1, 1)],
        gold=gold,
    )


def test_saving_throws_across_stats_damage_halving_crits_and_conditions():
    hero = _make_hero(hp=20, max_hp=20)

    # 1. Fail vs DC -> full damage + condition applied
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [5], "modifier": 3, "total": 8, "is_critical": False, "is_fumble": False}):
        res_fail = RulesEngine.resolve_saving_throw(
            hero, Stat.PHYS, dc=13, damage=9, half_on_save=True, on_fail_condition=Condition.PRONE, source_name="Pit Trap"
        )
    assert res_fail["success"] is False
    assert res_fail["damage_taken"] == 9
    assert res_fail["condition_applied"] == "PRONE"
    assert hero.hp == 11 and hero.condition == Condition.PRONE

    # 2. Save with half_on_save=True -> half damage (integer floor) + condition evaded
    hero.condition = Condition.NORMAL
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [14], "modifier": 1, "total": 15, "is_critical": False, "is_fumble": False}):
        res_save = RulesEngine.resolve_saving_throw(
            hero, Stat.MENT, dc=13, damage=7, half_on_save=True, on_fail_condition=Condition.BLINDED, source_name="Rune Trap"
        )
    assert res_save["success"] is True
    assert res_save["damage_taken"] == 3
    assert res_save["condition_applied"] is None
    assert hero.hp == 8 and hero.condition == Condition.NORMAL

    # 3. Save with half_on_save=False -> 0 damage + condition evaded (SOC check too)
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [15], "modifier": 0, "total": 15, "is_critical": False, "is_fumble": False}):
        res_negate = RulesEngine.resolve_saving_throw(
            hero, Stat.SOC, dc=15, damage=12, half_on_save=False, on_fail_condition=Condition.STUNNED, source_name="Siren Ward"
        )
    assert res_negate["success"] is True
    assert res_negate["damage_taken"] == 0
    assert hero.hp == 8 and hero.condition == Condition.NORMAL

    # 4. Natural 20 auto-saves even vs DC 25; Natural 1 auto-fails even with huge bonus
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [20], "modifier": 0, "total": 20, "is_critical": True, "is_fumble": False}):
        crit_save = RulesEngine.resolve_saving_throw(hero, Stat.SOC, dc=25, damage=4, half_on_save=False)
    assert crit_save["success"] is True and crit_save["damage_taken"] == 0

    hero.stats[Stat.PHYS] = 50
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [1], "modifier": 50, "total": 51, "is_critical": False, "is_fumble": True}):
        fumble_save = RulesEngine.resolve_saving_throw(
            hero, Stat.PHYS, dc=5, damage=10, on_fail_condition=Condition.PRONE, source_name="Spike Snare"
        )
    assert fumble_save["success"] is False
    # Fatal damage drops hero UNCONSCIOUS and must NOT be overwritten by PRONE
    assert hero.hp == 0 and hero.condition == Condition.UNCONSCIOUS


def test_boss_and_brute_even_round_saving_throw_specials_and_r1_compat():
    hero = _make_hero(hp=40, max_hp=40)
    boss = Character("e1", "Ash Overlord", "Boss", hp=50, max_hp=50, ac=14, stats={Stat.PHYS: 2, Stat.MENT: 2}, zone=Zone.FAR)
    brute = Character("e2", "Iron Brute", "Brute", hp=30, max_hp=30, ac=12, stats={Stat.PHYS: 3}, zone=Zone.NEAR)

    # Default 2-arg / round 1 call stays compatible (moves/melees only, no saving throw)
    logs_r1 = EnemyAI.take_single_turn(boss, [hero])
    assert all("[SAVING THROW]" not in lg for lg in logs_r1)

    # Reset to FAR so Round 2 move leaves boss at MID (distance == 1 > 0) and triggers Dread Pulse
    boss.zone = Zone.FAR

    # Round 2 at FAR/MID: Boss fires Dread Pulse (MENT Save)
    with patch("src.logic.enemy_ai.roll", return_value={"rolls": [4], "modifier": 0, "total": 4, "is_critical": False, "is_fumble": False}), \
         patch("src.logic.rules_engine.roll", return_value={"rolls": [3], "modifier": 1, "total": 4, "is_critical": False, "is_fumble": False}):
        logs_boss_far = EnemyAI.take_single_turn(boss, [hero], round_number=2)
    assert any("🎲 [SAVING THROW]" in lg and "Dread Pulse" in lg for lg in logs_boss_far)
    assert hero.condition == Condition.BLINDED

    # Round 2 at NEAR: Boss fires Tremor Slam (PHYS Save), Brute fires Crushing Sweep (PHYS Save)
    hero.condition = Condition.NORMAL
    boss.zone = Zone.NEAR
    with patch("src.logic.enemy_ai.roll", return_value={"rolls": [5], "modifier": 0, "total": 5, "is_critical": False, "is_fumble": False}), \
         patch("src.logic.rules_engine.roll", return_value={"rolls": [2], "modifier": 3, "total": 5, "is_critical": False, "is_fumble": False}):
        logs_boss_near = EnemyAI.take_single_turn(boss, [hero], round_number=2)
        assert any("Tremor Slam" in lg for lg in logs_boss_near)
        hero.condition = Condition.NORMAL
        logs_brute = EnemyAI.take_single_turn(brute, [hero], round_number=4)
        assert any("Crushing Sweep" in lg for lg in logs_brute)


def test_last_stand_once_per_combat_persistence_and_hub_rescue(tmp_path):
    assert get_last_stand_dc("easy") == LAST_STAND_DCS["easy"] == 10
    assert get_last_stand_dc("hard") == 12
    assert get_last_stand_dc("deadly") == 13

    hero = _make_hero(hp=0, max_hp=20, gold=100)
    hero.condition = Condition.UNCONSCIOUS

    # First Last Stand succeeds (roll 11 >= DC 10) -> rallies at 1 HP
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [11], "modifier": 0, "total": 11, "is_critical": False, "is_fumble": False}):
        r1 = RulesEngine.resolve_last_stand(hero, dc=10)
    assert r1["triggered"] is True and r1["success"] is True
    assert hero.hp == 1 and hero.condition == Condition.NORMAL and hero.used_last_stand is True

    # Dropping to 0 HP a second time in same combat cannot trigger Last Stand again
    hero.take_damage(5)
    assert hero.hp == 0 and hero.condition == Condition.UNCONSCIOUS
    r2 = RulesEngine.resolve_last_stand(hero, dc=10)
    assert r2["triggered"] is False and r2["already_used"] is True and hero.hp == 0

    # Save & reload must preserve used_last_stand=True (anti save-scum)
    save_file = tmp_path / "ls_save.json"
    dm = DataManager(str(save_file))
    dm.save_game([hero], [], global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 2, "is_in_combat": True, "current_phase": "COMBAT"})
    p_loaded, _, _, _, gs_loaded = dm.load_game()
    assert p_loaded[0].used_last_stand is True

    # Apply Hub Rescue: deducts 25% capped [10..75], restores max_hp // 2, resets used_last_stand, advances 4h
    gs_loaded["time"] = {"day": 1, "hour": 22, "phase": "Night"}
    rescue = apply_hub_rescue(p_loaded, gs_loaded)
    assert rescue["gold_lost"] == 25 and p_loaded[0].gold == 75
    assert p_loaded[0].hp == 10 and p_loaded[0].condition == Condition.NORMAL and p_loaded[0].used_last_stand is False
    assert gs_loaded["time"]["day"] == 2 and gs_loaded["time"]["hour"] == (22 + RESCUE_RECOVERY_HOURS) % 24
    assert gs_loaded["current_phase"] == "HUB" and gs_loaded["current_quest_id"] == "hub"

    # Broke hero (0g) pays 0g fee; capped rich hero (1000g) pays max 75g
    broke = _make_hero(hp=0, max_hp=20, gold=0)
    broke.condition = Condition.UNCONSCIOUS
    assert apply_hub_rescue([broke])["gold_lost"] == 0 and broke.gold == 0
    rich = _make_hero(hp=0, max_hp=20, gold=1000)
    rich.condition = Condition.UNCONSCIOUS
    assert apply_hub_rescue([rich])["gold_lost"] == 75 and rich.gold == 925


def test_combat_last_stand_rally_and_hub_rescue_on_quest_defeat(tmp_path, capsys, monkeypatch):
    # 1. In start_combat_loop: enemy knocks hero to 0 HP -> Last Stand succeeds -> hero rallies to 1 HP & wins!
    c_save = tmp_path / "rally_combat.json"
    dm = DataManager(str(c_save))
    hero = _make_hero(hp=2, max_hp=20, gold=50)
    hero.stats[Stat.PHYS] = 20  # guarantees winning strike once hero acts
    enemy = Character("e1", "Goblin Raider", "Minion", hp=5, max_hp=5, ac=10, stats={Stat.PHYS: 30}, zone=Zone.NEAR)
    dm.save_game([hero], [enemy], global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": True, "current_phase": "COMBAT"})

    mock_llm = MagicMock()
    mock_llm.narrate_combat_round.return_value = "A fierce exchange!"
    mock_llm.summarize_combat.return_value = "Hero rallied from the brink to slay the raider."

    # Force enemy init > player init on Queue creation, then roll 15 for Last Stand + lethal hits
    import random as _py_random
    orig_randint = _py_random.randint
    init_rolls = iter([1, 20])
    cmds = iter(["attack e1", "attack e1"])
    orig_roll = __import__("src.logic.rules_engine", fromlist=["roll"]).roll

    def deterministic_roll(expr: str):
        if expr == "1d20" or expr.startswith(("1d20+", "1d20-")):
            mod = int(expr[4:]) if len(expr) > 4 else 0
            return {"rolls": [15], "modifier": mod, "total": 15 + mod, "is_critical": False, "is_fumble": False}
        return orig_roll(expr)

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.logic.combat_manager.random.randint", side_effect=lambda a, b: next(init_rolls, orig_randint(a, b))), \
         patch("src.logic.rules_engine.roll", side_effect=deterministic_roll), \
         patch("src.engine.game_loop.classify_intent", return_value={"type": "FIXED", "command": "ATTACK", "target": "e1", "attack_type": "melee"}), \
         patch("builtins.input", side_effect=lambda *a: next(cmds)):
        res = start_combat_loop(str(c_save))

    assert res == "VICTORY"
    p_after, _, _, _, _ = dm.load_game()
    assert p_after[0].condition == Condition.NORMAL and p_after[0].used_last_stand is False

    # 2. In start_hub_loop: quest returning "DEFEAT" triggers Guild Rescue instead of Game Over!
    h_save = tmp_path / "rescue_hub.json"
    h_dm = DataManager(str(h_save))
    hero_defeat = _make_hero(hp=0, max_hp=20, gold=80)
    hero_defeat.condition = Condition.UNCONSCIOUS
    h_dm.save_game(
        [hero_defeat], [],
        story_memory=deque(["Entered the dungeon"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "HUB"}, "turn_counter": 0, "is_in_combat": False},
    )
    mock_llm.narrate_hub_welcome.return_value = "Welcome back."
    mock_llm.generate_quest_map.return_value = {
        "quest_id": "arc_ch1_outpost",
        "name": "Ch. I: The Whispering Outpost",
        "difficulty": "easy",
        "entrance_node": "node_01",
        "nodes": {"node_01": {"node_id": "node_01", "name": "Entry", "event_type": "safe", "visited": True, "cleared": True, "connected_to": []}},
    }

    def fake_defeat_exploration(*args, **kwargs):
        # Simulate combat clearing to DEFEAT in saved state before returning DEFEAT
        p, _, cm, sm, gs = h_dm.load_game()
        p[0].hp = 0
        p[0].condition = Condition.UNCONSCIOUS
        p[0].used_last_stand = True
        h_dm.save_game(p, [], combat_memory=cm, story_memory=sm, global_state=gs)
        return "DEFEAT"

    hub_cmds = iter(["quest", "1", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None), \
         patch("src.engine.game_loop.start_exploration_loop", side_effect=fake_defeat_exploration), \
         patch("builtins.input", side_effect=lambda *a: next(hub_cmds)):
        hub_res = start_hub_loop(str(h_save))

    assert hub_res == "EXIT"
    p_rescued, _, _, sm_rescued, gs_rescued = h_dm.load_game()
    assert p_rescued[0].hp == 10 and p_rescued[0].condition == Condition.NORMAL
    assert p_rescued[0].gold == 60  # 80 - 25% (20g)
    assert p_rescued[0].used_last_stand is False
    assert gs_rescued["current_phase"] == "HUB"
    assert any("[RESCUED]" in s for s in sm_rescued)

    # 3. ANSI / Unicode box alignment across Last Stand, Hub Rescue, and Dashboard Ready/Spent badges
    monkeypatch.setenv("FORCE_COLOR", "1")
    capsys.readouterr()
    render_last_stand_banner(hero, {"success": True, "roll": 18, "dc": 12, "is_crit": False})
    render_last_stand_banner(hero, {"success": False, "roll": 4, "dc": 12, "is_crit": False})
    render_hub_rescue_banner(hero, {"gold_lost": 20, "gold_left": 60, "hp_restored_to": 10, "max_hp": 20, "hours_passed": 4}, quest_name="Crypt of Embers")
    hero.hp = 14
    hero.condition = Condition.NORMAL
    hero.used_last_stand = False
    render_dashboard([hero], [enemy])
    hero.used_last_stand = True
    render_dashboard([hero], [enemy])

    rendered = capsys.readouterr().out
    assert "\x1b[" in rendered
    assert "Last Stand: Ready" in rendered and "Last Stand: Spent" in rendered
    cur_w = None
    for line in rendered.splitlines():
        plain = strip_ansi(line)
        if plain.startswith("╭"):
            cur_w = visible_len(plain)
        elif plain.startswith(("│", "├", "╰")):
            assert visible_len(plain) == cur_w
