"""Regression suite verifying all QA & DeepSeek audit fixes across router, arbiter, engine, UI, and persistence."""
import json
from collections import deque
from unittest.mock import MagicMock, patch

import pytest

from src.agents.arbiter_agent import ArbiterAgent
from src.engine.archetypes import HARDCODED_ARCHETYPES
from src.engine.combat_loop import start_combat_loop
from src.engine.exploration_loop import start_exploration_loop
from src.engine.pre_combat_loop import run_pre_combat_encounter
from src.engine.shared import ensure_quick_battle_enemies
from src.engine.startup import _RESERVED_STARTING_TITLES
from src.logic.abilities import resolve_ability
from src.logic.items import use_item
from src.logic.merchant import buy_item
from src.logic.pre_combat import apply_pre_combat_outcome, classify_encounter_nature, spend_action_costs
from src.logic.rules_engine import RulesEngine
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.router.creative_handler import handle_creative_intent
from src.router.exploration_router import classify_exploration_intent_smart
from src.router.intent_router import classify_intent
from src.router.intents import execute_fixed_action
from src.router.local_intent import attach_combo_riders, local_combat_first_pass, offline_combat_fallback
from src.services.data_manager import DataManager
from src.services.quest_loader import QuestLoader
from src.models.toon_converter import TOONConverter


def _hero(role="Fighter", hp=15, max_hp=20, gold=100, inv=None, abilities=None, stats=None, zone=Zone.NEAR):
    return Character(
        id="player1",
        name="Aldric",
        role=role,
        stats=stats or {Stat.PHYS: 3, Stat.MENT: 2, Stat.SOC: 2},
        hp=hp,
        max_hp=max_hp,
        ac=15,
        zone=zone,
        gold=gold,
        inventory=list(inv or []),
        abilities=list(abilities or []),
    )


def _foe(name="Goblin", role="Monster", hp=12, max_hp=12, zone=Zone.NEAR, cond=Condition.NORMAL):
    return Character(
        id="e1",
        name=name,
        role=role,
        stats={Stat.PHYS: 1, Stat.MENT: 0, Stat.SOC: 0},
        hp=hp,
        max_hp=max_hp,
        ac=12,
        zone=zone,
        condition=cond,
    )


def test_p0_1_local_combat_pass_zero_llm_and_combo_rider_and_503_fallback():
    hero = _hero(
        role="Paladin",
        inv=["Holy Sword", "Healing Potion", "Alchemist Firebomb"],
        abilities=[
            Ability("Smite", RechargeType.LONG_REST, 2, 2),
            Ability("Second Wind", RechargeType.SHORT_REST, 1, 1),
        ],
    )
    foe = _foe(name="Skeleton", role="Undead")
    toon = TOONConverter.convert([hero], [foe])

    # Clear Path A commands resolve cleanly at Pass 1 without touching LLM
    assert local_combat_first_pass("I stab the skeleton.", toon)["command"] == "ATTACK"
    assert local_combat_first_pass("I fire an arrow from afar.", toon) == {
        "type": "FIXED", "command": "ATTACK", "attack_type": "ranged", "target": "e1",
    }
    assert local_combat_first_pass("I throw a dagger at the skeleton.", toon) == {
        "type": "FIXED", "command": "ATTACK", "attack_type": "ranged", "target": "e1",
    }
    assert local_combat_first_pass("I blast the skeleton with magic.", toon)["command"] == "CAST"
    assert local_combat_first_pass("I drink my healing potion.", toon) == {
        "type": "FIXED", "command": "USE", "item_name": "healing potion", "target": "player1",
    }
    assert local_combat_first_pass("I use second wind.", toon)["command"] == "ABILITY"
    assert local_combat_first_pass("I run away from the fight.", toon)["command"] == "FLEE"
    assert local_combat_first_pass("I move from NEAR to MID.", toon) == {"type": "FIXED", "command": "MOVE", "target": "MID"}
    assert local_combat_first_pass("I throw the bomb.", toon) == {
        "type": "FIXED", "command": "USE", "item_name": "bomb", "target": "e1",
    }
    smite_res = local_combat_first_pass("I smite the skeleton.", toon)
    assert smite_res["command"] == "ATTACK" and smite_res["ability_name"] == "Smite"

    # Creative/impossible stunts and multi-clause combos intentionally fall through to Pass 2
    assert local_combat_first_pass("I throw sand into the goblin's eyes.", toon) is None
    assert local_combat_first_pass("I punch a hole in the fabric of reality.", toon) is None
    assert local_combat_first_pass("I move to NEAR and smite the skeleton.", toon) is None

    # attach_combo_riders restores Smite when LLM drops ability_name
    llm_combo = {"type": "FIXED_COMBO", "move_target": "NEAR", "attack_target": "e1", "action_order": ["MOVE", "ATTACK"]}
    repaired = attach_combo_riders(llm_combo, "I move to NEAR and smite the skeleton.", toon)
    assert repaired["ability_name"] == "Smite"

    # API 503 outage falls back cleanly instead of returning ERROR soft-lock
    with patch("src.router.intent_router.genai.GenerativeModel", side_effect=RuntimeError("503 UNAVAILABLE")):
        res = classify_intent("I move to NEAR and smite the skeleton.", toon)
    assert res["type"] == "FIXED_COMBO" and res["ability_name"] == "Smite"
    assert offline_combat_fallback("I throw sand in its eyes", toon)["type"] == "UNKNOWN"


def test_p0_2_and_p1_1_creative_gold_spend_and_damage_clamping(tmp_path):
    hero = _hero(role="Rogue", gold=30, inv=["Grease-stained lockpicks"])
    foe = _foe(name="Goblin", role="Monster", hp=12, max_hp=12)
    dm = DataManager(str(tmp_path / "save.json"))

    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {
        "allowed": True,
        "check_stat": "SOC",
        "dc": 10,
        "state_mutation": "NONE",
        "consumed_item": None,
        "consumed_gold": 15,
        "on_success_damage": 5,
        "reason": "Bribe with distracted lunge",
    }
    mock_llm.narrate_result.return_value = "You flick fifteen coins past his visor and nick him!"

    # Arbiter clamp sanity check (> 8 clamped down, offline mock)
    raw = "allowed:true|reason:Huge slam|check_stat:PHYS|dc:12|on_success_condition:PRONE|on_success_damage:99|target_name_guess:e1|consumed_item:null|consumed_gold:10"
    arbiter = ArbiterAgent.__new__(ArbiterAgent)
    arbiter.model = MagicMock()
    arbiter.model.generate_content.return_value = MagicMock(text=raw)
    parsed = arbiter.get_creative_judgment([hero], [foe], hero, "slam him and toss 10g")
    assert parsed["on_success_damage"] == 8 and parsed["consumed_gold"] == 10

    intent = {"type": "CREATIVE", "command": "CREATIVE", "reason": "Toss gold and slash"}
    with patch("src.router.creative_handler.RulesEngine.resolve_check", return_value={"success": True, "total": 18, "is_critical": False, "is_fumble": False, "raw_rolls": [16]}):
        ok, msg = handle_creative_intent(
            intent, "I bribe him with 15 gold and slice", hero, [hero], [foe], mock_llm, lambda *a: None
        )
    assert ok is True
    assert hero.gold == 15
    assert foe.hp == 7
    assert "15g" in msg


def test_p0_3_creative_pacified_victory_awards_parley_xp_no_loot(tmp_path):
    save_file = tmp_path / "pacify_combat.json"
    hero = _hero(role="Bard", hp=18, max_hp=20, gold=10)
    hero.xp = 0
    foe = _foe(name="Bandit", role="Monster", hp=12, max_hp=12)
    foe.inventory = ["Stolen Guild Blade"]
    dm = DataManager(str(save_file))
    dm.save_game(
        [hero], [foe],
        combat_memory=deque(maxlen=10),
        story_memory=deque(maxlen=10),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": True, "current_phase": "COMBAT"},
    )

    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {
        "allowed": True, "check_stat": "SOC", "dc": 8, "on_success_condition": "PACIFIED",
        "target_name_guess": "e1", "consumed_item": None, "consumed_gold": 0, "on_success_damage": 0, "reason": "Persuaded",
    }
    mock_llm.narrate_result.return_value = "The bandit drops his blade and agrees to walk away."
    mock_llm.narrate_combat_round.return_value = "The bandit hesitates."
    mock_llm.summarize_combat.return_value = "Bandit pacified."
    mock_llm.narrate_battle_end.return_value = "Peace wins the day."

    cmds = iter(["I convince the bandit to lay down his arms and leave"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.classify_intent", return_value={"type": "CREATIVE"}), \
         patch("src.router.creative_handler.RulesEngine.resolve_check", return_value={"success": True, "total": 18, "is_critical": False, "is_fumble": False, "raw_rolls": [16]}), \
         patch("builtins.input", side_effect=lambda *a: next(cmds)):
        res = start_combat_loop(str(save_file))

    assert res == "VICTORY"
    p_after, e_after, _, _, gs_after = dm.load_game()
    assert e_after == []
    assert p_after[0].xp == 15  # 50% of monster 30 XP -> 15 XP (Parley parity)
    assert p_after[0].gold == 10  # 0 gold looted from pacified foes
    assert "Stolen Guild Blade" not in p_after[0].inventory
    assert gs_after.get("last_combat_cleared_by") == "parley"


def test_p0_4_and_p2_7_pray_hostile_smite_and_heal_blocks():
    cleric = _hero(role="Cleric", hp=20, max_hp=20, stats={Stat.PHYS: 1, Stat.MENT: 3, Stat.SOC: 0})
    cultist = _foe(name="Dark Cultist", role="Monster", hp=12, max_hp=12)
    bandit = _foe(name="Goblin Bandit", role="Monster", hp=12, max_hp=12)

    with patch("src.logic.dice_roller.random.randint", return_value=14):
        r_cult = resolve_ability(cleric, cultist, "Pray", enemies=[cultist])
        r_band = resolve_ability(cleric, bandit, "Pray", enemies=[bandit])
    assert r_cult["damage"] > 0 and cultist.hp < 12
    assert r_band["damage"] > 0 and bandit.hp < 12

    # Engine-level hostile-heal and full-HP heal blocks
    paladin = _hero(role="Paladin", hp=20, max_hp=20)
    r_loh_foe = resolve_ability(paladin, cultist, "Lay on Hands", enemies=[cultist])
    r_sw_full = resolve_ability(cleric, cleric, "Second Wind", enemies=[])
    r_pot_full = use_item(cleric, "Healing Potion", "SMALL_HEAL", target=cleric, enemies=[])
    r_cure_clean = use_item(cleric, "Antidote Vial", "CURE", target=cleric, enemies=[])
    assert r_loh_foe["is_hit"] is False and r_loh_foe.get("refund_charge") is True
    assert r_sw_full["is_hit"] is False
    assert r_pot_full["success"] is False
    assert r_cure_clean["success"] is False


def test_p1_2_p2_5_p2_11_p2_12_pre_combat_fixes(tmp_path):
    # Word-boundary classification never misclassifies Pirate/Battlemage as Beast
    assert classify_encounter_nature([_foe(name="Dread Pirate", role="Monster")])["nature"] == "intelligent"
    assert classify_encounter_nature([_foe(name="Shadow Battlemage", role="Monster")])["nature"] == "intelligent"
    assert classify_encounter_nature([_foe(name="Bearded Sentinel", role="Monster")])["nature"] == "intelligent"

    # Unaffordable Parley bribe refused deterministically
    broke = _hero(role="Rogue", gold=2, inv=["Twin Daggers"])
    foes = [_foe(name="Mercenary", role="Monster")]
    assert spend_action_costs(broke, consumed_gold=15, spend_gold=True)["affordable"] is False
    parley_fail = apply_pre_combat_outcome(
        "PARLEY", True, broke, foes, {"cleared": False}, consumed_gold=15
    )
    assert parley_fail["next_step"] == "START_COMBAT" and broke.gold == 2

    # CHARGE creative gambit DOES spend gold/items; Boss rejects option '4'; no invalid 5+ crash
    rich = _hero(role="Rogue", gold=40, inv=["Smoke Bomb"])
    boss = _foe(name="Dread Pirate Captain", role="Boss")
    mock_llm = MagicMock()
    mock_llm.judge_pre_combat_approach.return_value = {
        "allowed": True, "mode": "CHARGE", "check_stat": "PHYS", "dc": 10,
        "consumed_item": "Smoke Bomb", "consumed_gold": 5, "reason": "Flash entry",
    }
    mock_llm.narrate_pre_combat_outcome.return_value = "You hurl smoke as you rush in!"
    cmds = iter(["4", "9", "throw my smoke bomb and bribe 5g while charging"])
    with patch("builtins.input", side_effect=lambda *a: next(cmds)):
        outcome = run_pre_combat_encounter(
            rich, [boss], {"name": "Deck", "event_type": "boss", "cleared": False},
            {"difficulty": "hard"}, DataManager(str(tmp_path / "pc.json")), mock_llm,
            [rich], deque(maxlen=10), deque(maxlen=10), {"turn_counter": 1},
        )
    assert outcome["status"] == "START_COMBAT"
    assert "Smoke Bomb" not in rich.inventory
    assert rich.gold == 35


def test_p1_3_p2_1_p2_2_p2_4_p2_6_p2_8_p2_9_p2_10_rules_and_mechanics(tmp_path):
    # P2-4: Cleric Pray is 4/short_rest (archetype + JSON premade)
    assert HARDCODED_ARCHETYPES["cleric"]["abilities"][0]["max_uses"] == 4
    with open("data/premade/characters/cleric.json", "r", encoding="utf-8") as f:
        cleric_json = json.load(f)
    assert cleric_json["abilities"][0]["max_uses"] == 4

    # P2-6: Focus upgrades gated to Mage, Cleric, Paladin
    fighter = _hero(role="Fighter", gold=200)
    mage = _hero(role="Mage", gold=200)
    assert buy_item(fighter, "runed_focus_1")["reason"] == "class_locked"
    assert buy_item(mage, "runed_focus_1")["ok"] is True

    # P2-8: Unconscious vs Dead status
    foe_down = _foe(hp=0, cond=Condition.UNCONSCIOUS)
    foe_dead = _foe(hp=0, cond=Condition.DEAD)
    assert foe_down.get_health_status() == "Unconscious"
    assert foe_dead.get_health_status() == "Dead"

    # P2-9: Same-zone MOVE returns False without burning has_moved
    hero = _hero(zone=Zone.NEAR)
    ok_move, _ = execute_fixed_action("MOVE", {"command": "MOVE", "target": "NEAR"}, hero, [foe_down], lambda *a: None)
    assert ok_move is False and hero.has_moved is False

    # P2-2: resolve_spell rolls at Disadvantage at Far distance (>= 2 zones away)
    caster = _hero(role="Mage", zone=Zone.NEAR, stats={Stat.PHYS: 0, Stat.MENT: 3, Stat.SOC: 0})
    far_foe = _foe(zone=Zone.FAR)
    with patch("src.logic.dice_roller.random.randint", side_effect=[19, 3]):
        spell_res = RulesEngine.resolve_spell(caster, far_foe, "Firebolt")
    assert spell_res["disadvantage"] is True and spell_res["roll"] == 3

    # P2-1: resolve_check Natural 20 always succeeds & Natural 1 always fails
    weak = _hero(stats={Stat.PHYS: -3, Stat.MENT: -3, Stat.SOC: -3})
    with patch("src.logic.dice_roller.random.randint", return_value=20):
        assert RulesEngine.resolve_check(weak, Stat.PHYS, dc=30)["success"] is True
    strong = _hero(stats={Stat.PHYS: 10, Stat.MENT: 10, Stat.SOC: 10})
    with patch("src.logic.dice_roller.random.randint", return_value=1):
        assert RulesEngine.resolve_check(strong, Stat.PHYS, dc=2)["success"] is False

    # P1-3 & P2-10: Cleared puzzle permits REST, and full-strength REST preserves short_rests_remaining
    assert classify_exploration_intent_smart("rest", {"event_type": "puzzle", "cleared": True})["type"] == "REST"
    save_file = tmp_path / "full_rest.json"
    dm = DataManager(str(save_file))
    full_hero = _hero(hp=20, max_hp=20, abilities=[Ability("Second Wind", RechargeType.SHORT_REST, 1, 1)])
    dm.save_game([full_hero], [], story_memory=deque(maxlen=10), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    quest = {
        "quest_id": "puz_rest",
        "name": "Vault",
        "entrance_node": "n1",
        "nodes": {"n1": {"node_id": "n1", "name": "Solved Vault", "event_type": "puzzle", "visited": False, "cleared": True, "connected_to": []}},
    }
    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Calm air."
    cmds = iter(["rest", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("builtins.input", side_effect=lambda *a: next(cmds)):
        assert start_exploration_loop(str(save_file), quest_id="puz_rest") == "EXIT"
    assert dm.load_quest_state("puz_rest")["short_rests_remaining"] == 2


def test_p1_4_p1_6_p2_13_p2_17_isolation_scaling_titles_and_templates(tmp_path):
    # P1-4: DataManager(tmp_path/save.json) flushes campaign log to tmp_path/campaign_log.txt ONLY
    dm = DataManager(str(tmp_path / "isolated_save.json"))
    DataManager.clear_log(dm.log_path)
    DataManager.append_to_log("ISOLATION_SENTINEL_12345")
    dm.save_game([_hero()], [])
    assert (tmp_path / "campaign_log.txt").exists()
    assert "ISOLATION_SENTINEL_12345" in (tmp_path / "campaign_log.txt").read_text(encoding="utf-8")

    # P1-6: Quick Battle scales up across Lv.1–10
    qb_save = str(tmp_path / "qb.json")
    qb_dm = DataManager(qb_save)
    lv10 = _hero(hp=80, max_hp=80)
    lv10.level = 10
    qb_dm.save_game([lv10], [])
    assert ensure_quick_battle_enemies(qb_save) is True
    _, spawned, _, _, _ = qb_dm.load_game()
    assert len(spawned) == 3 and any(e.role.lower() == "boss" for e in spawned)

    # P2-13: Reserved guild-champion titles blocked from starting lore
    assert "champion of the guild" in _RESERVED_STARTING_TITLES

    # P2-17: Protected quest templates cannot be overwritten via save_generated_quest
    assert QuestLoader.save_generated_quest("sample_dungeon", {"quest_id": "sample_dungeon"}) is False
    assert QuestLoader.save_generated_quest("../evil", {"quest_id": "evil"}) is False
