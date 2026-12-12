"""Unit, integration, Surprise Round, Arbiter guardrail, and loop tests for Pre-Combat Choice."""
from collections import deque
from unittest.mock import MagicMock, patch

from src.agents.arbiter_agent import ArbiterAgent
from src.agents.narrator_agent import NarratorAgent
from src.engine.game_loop import start_combat_loop, start_exploration_loop
from src.logic.combat_manager import InitiativeQueue
from src.logic.pre_combat import (
    apply_pre_combat_outcome,
    classify_encounter_nature,
    compute_pre_combat_dcs,
    get_pre_combat_bonus,
    match_pre_combat_shortcut,
    resolve_pre_combat_roll,
)
from src.logic.rules_engine import RulesEngine
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.services.data_manager import DataManager


def _hero(role="Rogue", phys=2, ment=1, soc=1, gold=30, inv=None, title="", hp=17, max_hp=17, xp=0):
    return Character(
        id="player1",
        name="Vex",
        role=role,
        hp=hp,
        max_hp=max_hp,
        ac=14,
        stats={Stat.PHYS: phys, Stat.MENT: ment, Stat.SOC: soc},
        zone=Zone.NEAR,
        inventory=list(inv) if inv is not None else ["Healing Potion", "Smoke Bomb"],
        gold=gold,
        xp=xp,
        title=title,
        abilities=[Ability("Quick Slash", RechargeType.SHORT_REST, 2, 2)],
    )


def _foe(fid="e1", name="Goblin Scout", role="Skirmisher", hp=12, ac=12, phys=1, ment=0, soc=-1, inv=None):
    return Character(
        id=fid,
        name=name,
        role=role,
        hp=hp,
        max_hp=hp,
        ac=ac,
        stats={Stat.PHYS: phys, Stat.MENT: ment, Stat.SOC: soc},
        zone=Zone.NEAR,
        inventory=list(inv) if inv is not None else [],
    )


def test_classify_nature_and_dcs_scaling():
    gob = _foe(name="Goblin Sentry", ment=0, soc=-1)
    wolf = _foe(name="Dire Wolf", role="Skirmisher", ment=1, soc=-2)
    skel = _foe(name="Ashen Skeleton", role="Minion", ment=-2, soc=-2)
    boss = _foe(name="Cinderbound Warlord", role="Boss", ment=2, soc=2)

    n_gob = classify_encounter_nature([gob], {"event_type": "combat", "enemy_tag": "goblin"})
    assert n_gob["nature"] == "intelligent" and n_gob["parley_allowed"] is True and n_gob["sneak_allowed"] is True

    n_wolf = classify_encounter_nature([wolf], {"event_type": "combat", "enemy_tag": "wolf"})
    assert n_wolf["nature"] == "beast" and n_wolf["parley_allowed"] is True

    n_skel = classify_encounter_nature([skel], {"event_type": "combat", "enemy_tag": "skeleton"})
    assert n_skel["nature"] == "undead" and n_skel["parley_allowed"] is False

    n_boss = classify_encounter_nature([boss, gob], {"event_type": "boss", "enemy_tag": "cultist"})
    assert n_boss["is_boss"] is True and n_boss["sneak_allowed"] is False

    d_easy = compute_pre_combat_dcs([gob], quest_data={"difficulty": "easy"}, node={"event_type": "combat"})
    d_hard_multi = compute_pre_combat_dcs([boss, gob], quest_data={"difficulty": "hard"}, node={"event_type": "boss"})
    assert d_easy["ambush_dc"] < d_hard_multi["ambush_dc"]
    assert d_easy["parley_dc"] < d_hard_multi["parley_dc"]
    assert 8 <= d_hard_multi["ambush_dc"] <= 18
    assert 9 <= d_hard_multi["parley_dc"] <= 19


def test_scout_and_title_bonuses_and_shortcuts():
    rogue = _hero(role="Rogue", phys=2, soc=1, title="Champion of the Guild")
    fighter = _hero(role="Fighter", phys=2, soc=1)

    mod_r, label_r = get_pre_combat_bonus(rogue, "PHYS", "AMBUSH")
    assert mod_r == 4 and "Scout" in label_r

    mod_rep, label_rep = get_pre_combat_bonus(rogue, "SOC", "PARLEY")
    assert mod_rep == 2 and "Rep" in label_rep

    mod_f, label_f = get_pre_combat_bonus(fighter, "PHYS", "AMBUSH")
    assert mod_f == 2 and label_f == ""

    assert match_pre_combat_shortcut("1", is_boss=False) == "CHARGE"
    assert match_pre_combat_shortcut("2", is_boss=False) == "AMBUSH"
    assert match_pre_combat_shortcut("3", is_boss=False) == "SNEAK"
    assert match_pre_combat_shortcut("4", is_boss=False) == "PARLEY"
    assert match_pre_combat_shortcut("0", is_boss=False) == "RETREAT"
    assert match_pre_combat_shortcut("3", is_boss=True) == "PARLEY"
    assert match_pre_combat_shortcut("4", is_boss=True) is None
    assert match_pre_combat_shortcut("back", is_boss=True) == "RETREAT"
    # Rich gold/natural sentences fall through to Arbiter (None)
    assert match_pre_combat_shortcut("offer 15 gold to pass", is_boss=False) is None
    assert match_pre_combat_shortcut("drop my Smoke Bomb and strike from shadows", is_boss=False) is None


def test_pre_combat_roll_and_outcome_mutations():
    rogue = _hero(role="Rogue", phys=2, soc=1, gold=30, inv=["Smoke Bomb", "Healing Potion"])

    # Nat 1 always fails even with high bonus
    with patch("src.logic.pre_combat.roll", return_value={"rolls": [1], "modifier": 4, "total": 20, "is_critical": False, "is_fumble": True}):
        fail_r = resolve_pre_combat_roll(rogue, "AMBUSH", "PHYS", 8)
    assert fail_r["success"] is False

    # Nat 20 always succeeds even vs DC 20
    with patch("src.logic.pre_combat.roll", return_value={"rolls": [20], "modifier": -2, "total": 18, "is_critical": True, "is_fumble": False}):
        crit_r = resolve_pre_combat_roll(rogue, "AMBUSH", "PHYS", 20)
    assert crit_r["success"] is True

    # SNEAK success awards 40% XP, clears node, removes enemies, consumes item if spent
    enemies_snk = [_foe(role="Skirmisher")]  # base XP 35 -> 40% = 14 XP
    node_snk = {"node_id": "n2", "event_type": "combat", "cleared": False}
    out_snk = apply_pre_combat_outcome(
        "SNEAK", True, rogue, enemies_snk, node_snk,
        difficulty="normal", consumed_item="Smoke Bomb",
    )
    assert out_snk["next_step"] == "NODE_CLEARED"
    assert out_snk["cleared_by"] == "stealth"
    assert out_snk["xp_gain"] == 14
    assert rogue.xp == 14
    assert node_snk["cleared"] is True and enemies_snk == []
    assert "Smoke Bomb" not in rogue.inventory

    # PARLEY success pacifies enemies, deducts gold bribe, awards 50% XP
    enemies_par = [_foe(role="Brute")]  # base XP 55 -> 50% = 28 XP
    node_par = {"node_id": "n3", "event_type": "combat", "cleared": False}
    out_par = apply_pre_combat_outcome(
        "PARLEY", True, rogue, enemies_par, node_par,
        difficulty="normal", consumed_gold=15,
    )
    assert out_par["next_step"] == "NODE_CLEARED"
    assert out_par["cleared_by"] == "parley"
    assert out_par["spent_gold"] == 15
    assert rogue.gold == 15
    assert node_par["cleared"] is True and enemies_par == []

    # PARLEY fail preserves gold and flags enemy_alerted
    enemies_fail = [_foe()]
    node_fail = {"node_id": "n4", "event_type": "combat", "cleared": False}
    out_fail = apply_pre_combat_outcome("PARLEY", False, rogue, enemies_fail, node_fail, consumed_gold=10)
    assert out_fail["next_step"] == "START_COMBAT"
    assert out_fail["pre_combat_mode"] == "enemy_alerted"
    assert out_fail["spent_gold"] == 0
    assert rogue.gold == 15


def test_arbiter_pre_combat_guardrails_and_narrator_prompts():
    hero = _hero(gold=25, inv=["Smoke Bomb"])
    boss = _foe(name="Hollow Regent", role="Boss")
    node = {"node_id": "n5", "name": "Sanctum", "event_type": "boss"}

    arb = ArbiterAgent.__new__(ArbiterAgent)
    arb.model = MagicMock()

    # 1. Boss SNEAK gets coerced to AMBUSH; DC clamped 0 -> 5; offered gold auto-extracted
    arb.model.generate_content.return_value.text = (
        "allowed:true|outcome_mode:SNEAK|check_stat:PHYS|dc:0|consumed_item:null|consumed_gold:null|reason:Creep past guards"
    )
    j1 = arb.judge_pre_combat_approach(hero, [boss], node, "I creep around the pillars quietly", dcs={"is_boss": True})
    assert j1["outcome_mode"] == "AMBUSH"
    assert j1["dc"] == 5

    # 2. Over-budget gold bribe blocked by Python even if LLM says allowed:true
    arb.model.generate_content.return_value.text = (
        "allowed:true|outcome_mode:PARLEY|check_stat:SOC|dc:8|consumed_item:null|consumed_gold:100|reason:Bribed!"
    )
    j2 = arb.judge_pre_combat_approach(hero, [boss], node, "I offer 100 gold coins to spare me", dcs={"is_boss": True})
    assert j2["allowed"] is False and j2["consumed_gold"] == 0

    # 3. Unowned item blocked by Python
    arb.model.generate_content.return_value.text = (
        "allowed:true|outcome_mode:AMBUSH|check_stat:PHYS|dc:9|consumed_item:Invisibility Cloak|consumed_gold:0|reason:Cloaked!"
    )
    j3 = arb.judge_pre_combat_approach(hero, [boss], node, "I put on my Invisibility Cloak", dcs={"is_boss": False})
    assert j3["allowed"] is False

    # 4. Auto-extract valid gold bribe even if LLM left consumed_gold null
    arb.model.generate_content.return_value.text = (
        "allowed:true|outcome_mode:PARLEY|check_stat:SOC|dc:10|consumed_item:null|consumed_gold:null|reason:Tempted by coin"
    )
    j4 = arb.judge_pre_combat_approach(hero, [boss], node, "I toss 15g and offer a truce", dcs={"is_boss": True})
    assert j4["allowed"] is True and j4["consumed_gold"] == 15

    # 5. Offline error fallback stays valid
    arb.model.generate_content.side_effect = RuntimeError("Timeout")
    j5 = arb.judge_pre_combat_approach(hero, [boss], node, "distract them", dcs={"ambush_dc": 13, "is_boss": True})
    assert j5["allowed"] is True and j5["outcome_mode"] == "AMBUSH" and j5["dc"] == 13

    # 6. Narrator handles stealth/parley clear & surprise encounter prompts
    nar = NarratorAgent.__new__(NarratorAgent)
    nar.narrator_model = MagicMock()
    nar.narrator_model.generate_content.return_value.text = "Quietly slipped past."
    txt = nar.narrate_node_cleared(node, cleared_by="stealth")
    assert txt == "Quietly slipped past."
    prompt_arg = nar.narrator_model.generate_content.call_args[0][0]
    assert "SNUCK PAST" in prompt_arg


def test_surprise_round_initiative_rules_and_combat_loop(tmp_path):
    slow_hero = _hero(role="Fighter", phys=-2, hp=20, max_hp=20)
    slow_hero.temp_buffs = {"attack_bonus": 1, "surprise_advantage": 1}
    fast_enemy = _foe(name="Swift Assassin", role="Skirmisher", phys=8, hp=15, ac=15)

    # 1. Surprise Initiative puts hero ahead of much faster enemy
    with patch("src.logic.combat_manager.random.randint", return_value=10):
        q = InitiativeQueue([slow_hero], [fast_enemy], surprise_party=True)
    assert q.get_current_actor() is slow_hero

    # 2. RulesEngine resolve_attack & resolve_spell receive +5 Hit Advantage & +3 Strike Damage
    with patch("src.logic.rules_engine.roll", side_effect=[
        {"rolls": [12], "modifier": 4, "total": 16, "is_critical": False, "is_fumble": False},
        {"rolls": [5], "modifier": 2, "total": 7, "is_critical": False, "is_fumble": False},
    ]) as mock_roll:
        res_atk = RulesEngine.resolve_attack(slow_hero, fast_enemy, attack_type="melee")
    hit_expr = mock_roll.call_args_list[0][0][0]
    dmg_expr = mock_roll.call_args_list[1][0][0]
    assert hit_expr == "1d20+4"  # PHYS(-2) + shrine(1) + surprise(+5)
    assert dmg_expr == "1d8+2"  # PHYS(-2) + shrine(1) + surprise(+3)
    assert res_atk["is_hit"] is True and res_atk["is_crit"] is False

    # 3. End-to-end start_combat_loop: Ambush surprise -> Hero strikes Turn 1, Enemy skips Turn 1, surprise clears after Turn 1, Shrine stays
    save_file = tmp_path / "surprise_combat.json"
    dm = DataManager(str(save_file))
    ambusher = _hero(role="Rogue", phys=0, hp=17, max_hp=17)
    ambusher.temp_buffs = {"attack_bonus": 2}
    foe = _foe(name="Tunnel Sentry", role="Skirmisher", hp=20, ac=12, phys=6)
    dm.save_game(
        [ambusher],
        [foe],
        global_state={
            "time": {"day": 1, "hour": 8, "phase": "Morning"},
            "turn_counter": 0,
            "is_in_combat": True,
            "current_phase": "COMBAT",
            "pre_combat_mode": "ambush_surprise",
        },
    )

    mock_llm = MagicMock()
    mock_llm.narrate_combat_round.return_value = "The sentry recovers and slashes back."
    mock_llm.summarize_combat.return_value = "Ambushed the sentry."

    # Hero casts Quick Slash Turn 1 -> Enemy skips Turn 1 -> Round 2 Hero quits so we can inspect Round 2 EnemyAI call count!
    inputs = iter(["quick slash e1", "quit"])
    decisions = iter([{"type": "FIXED", "command": "ABILITY", "ability_name": "Quick Slash", "target": "e1"}])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.classify_intent", side_effect=lambda *a, **k: next(decisions)), \
         patch("src.engine.game_loop.EnemyAI.take_single_turn", wraps=lambda *a, **k: ["Missed."]) as spy_ai, \
         patch("builtins.input", side_effect=lambda *a: next(inputs)):
        res = start_combat_loop(str(save_file))

    assert res == "EXIT"
    assert spy_ai.call_count == 0  # Enemy was surprised on Turn 1 and skipped!
    p_after, e_after, _, _, _ = dm.load_game()
    assert "surprise_advantage" not in p_after[0].temp_buffs  # Expired cleanly after Turn 1
    assert p_after[0].temp_buffs.get("attack_bonus") == 2  # Shrine buff preserved!
    assert "surprised" not in e_after[0].temp_buffs  # Enemy recovered for Round 2
    assert e_after[0].hp < 20  # Quick Slash +3 Surprise damage hit cleanly


def test_exploration_pre_combat_retreat_sneak_parley_ambush_and_quit(tmp_path):
    """End-to-end Pre-Combat tests inside start_exploration_loop."""
    save_file = tmp_path / "pre_explore.json"
    dm = DataManager(str(save_file))

    def _base_quest(ev_type="combat", tag="goblin", name="Goblin Sentry"):
        return {
            "quest_id": "pre_q",
            "name": "Watchtower",
            "difficulty": "normal",
            "entrance_node": "n1",
            "nodes": {
                "n1": {"node_id": "n1", "name": "Gatehouse", "event_type": "safe", "visited": True, "cleared": True, "connected_to": ["n2"]},
                "n2": {"node_id": "n2", "name": "Guardroom", "event_type": ev_type, "visited": False, "cleared": False, "connected_to": ["n1"], "enemy_tag": tag, "enemy_archetype": "skirmisher", "enemy_name": name},
            },
        }

    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Torches flicker inside."
    mock_llm.narrate_node_cleared.return_value = "You slip past unseen."
    mock_llm.narrate_encounter_start.return_value = "Strike first!"

    # A. [0] Pull Back withdraws cleanly to Gatehouse without clearing Guardroom; then Quit in Pre-Combat restores Gatehouse
    hero = _hero(role="Rogue", gold=30)
    dm.save_game([hero], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    cmds_a = iter(["1", "0", "1", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=_base_quest()), \
         patch("builtins.input", side_effect=lambda *a: next(cmds_a)):
        res_a = start_exploration_loop(str(save_file), quest_id="pre_q")
    assert res_a == "EXIT"
    _, enemies_a, _, _, gs_a = dm.load_game()
    assert gs_a["current_node_id"] == "n1" and gs_a["is_in_combat"] is False and enemies_a == []
    assert dm.load_quest_state("pre_q")["nodes"]["n2"]["cleared"] is False

    # B. [3] Sneak Past clears final non-boss combat room -> VICTORY + 40% XP + cleared_by="stealth"
    save_b = tmp_path / "pre_sneak.json"
    dm_b = DataManager(str(save_b))
    dm_b.save_game([_hero(role="Rogue", xp=0)], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    cmds_b = iter(["1", "3"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=_base_quest()), \
         patch("src.logic.pre_combat.roll", return_value={"rolls": [16], "modifier": 4, "total": 20, "is_critical": False, "is_fumble": False}), \
         patch("builtins.input", side_effect=lambda *a: next(cmds_b)):
        res_b = start_exploration_loop(str(save_b), quest_id="pre_q")
    assert res_b == "VICTORY"
    p_b, _, _, sm_b, _ = dm_b.load_game()
    assert p_b[0].xp == 14  # 40% of 35 XP skirmisher
    assert dm_b.load_quest_state("pre_q")["nodes"]["n2"]["cleared_by"] == "stealth"
    assert any("[SNEAK]" in s for s in sm_b)

    # C. Natural-language Bribe ("offer 15g to let me pass") routes through Arbiter -> deducts gold & parleys!
    save_c = tmp_path / "pre_parley.json"
    dm_c = DataManager(str(save_c))
    dm_c.save_game([_hero(role="Fighter", gold=25, xp=0)], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    mock_llm.judge_pre_combat_approach.return_value = {
        "allowed": True, "outcome_mode": "PARLEY", "check_stat": "SOC",
        "dc": 10, "consumed_item": None, "consumed_gold": 15,
        "reason": "The goblin lowers its spear at the glint of gold.",
    }
    cmds_c = iter(["1", "offer 15g to let me pass"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=_base_quest()), \
         patch("src.logic.pre_combat.roll", return_value={"rolls": [14], "modifier": 1, "total": 15, "is_critical": False, "is_fumble": False}), \
         patch("builtins.input", side_effect=lambda *a: next(cmds_c)):
        res_c = start_exploration_loop(str(save_c), quest_id="pre_q")
    assert res_c == "VICTORY"
    p_c, _, _, _, _ = dm_c.load_game()
    assert p_c[0].gold == 10
    assert p_c[0].xp == 18  # 50% of 35 XP rounded
    assert dm_c.load_quest_state("pre_q")["nodes"]["n2"]["cleared_by"] == "parley"

    # D. Undead rejects bare [4] Parley cleanly, then [2] Ambush -> Surprise Combat passes `ambush_surprise`
    save_d = tmp_path / "pre_undead.json"
    dm_d = DataManager(str(save_d))
    dm_d.save_game([_hero(role="Rogue")], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    captured = {}

    def _capture_combat(data_path=None):
        _, _, _, _, gs_cap = dm_d.load_game()
        captured["pre_combat_mode"] = gs_cap.get("pre_combat_mode")
        return "EXIT"

    cmds_d = iter(["1", "4", "2"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=_base_quest(tag="skeleton", name="Ashen Skeleton")), \
         patch("src.logic.pre_combat.roll", return_value={"rolls": [18], "modifier": 4, "total": 22, "is_critical": False, "is_fumble": False}), \
         patch("src.engine.game_loop.start_combat_loop", side_effect=_capture_combat), \
         patch("builtins.input", side_effect=lambda *a: next(cmds_d)):
        res_d = start_exploration_loop(str(save_d), quest_id="pre_q")
    assert res_d == "EXIT"
    assert captured["pre_combat_mode"] == "ambush_surprise"
    mock_llm.narrate_encounter_start.assert_called()
    assert mock_llm.narrate_encounter_start.call_args.kwargs.get("approach_outcome") == "ambush_surprise"


def test_polish_fixes_progression_hp_save_preview_and_roll_banner(tmp_path, capsys):
    from src.logic.progression import award_xp_and_gold
    from src.ui.exploration_ui import render_pre_combat_result_banner
    from src.ui.menu import _load_save_preview
    from src.ui.theme import strip_ansi

    # 1. Level-up reports exact hp_gained
    hero = _hero(role="Rogue", xp=90)
    prog = award_xp_and_gold(hero, 20, 0)
    assert prog["leveled_up"] is True and prog["hp_gained"] == 4

    # 2. _load_save_preview resolves quest title instead of falling back on Campaign Chapter KeyError
    save_p = tmp_path / "preview.json"
    dm = DataManager(str(save_p))
    dm.save_game([hero], [], global_state={"current_phase": "EXPLORATION", "current_quest_id": "sample_dungeon"})
    preview_txt = strip_ansi(_load_save_preview(str(save_p)))
    assert "Bounty:" in preview_txt or "Bounty:…" in preview_txt
    assert "sample_d" not in preview_txt

    # 3. Result banner keeps '(Scout +2)' unbroken on the roll line
    render_pre_combat_result_banner(
        "AMBUSH",
        {"success": True, "roll": 12, "modifier": 5, "total": 17, "dc": 12, "stat": "PHYS", "perk_note": "Scout +2"},
        {"nature": "intelligent"},
    )
    out = strip_ansi(capsys.readouterr().out)
    assert "17 vs DC 12 (Scout +2)" in out

