"""Regression test suite covering all 6-agent QA audit bugfixes and balance rules."""
import json
from collections import deque
from unittest.mock import MagicMock, patch

from src.agents.arbiter_agent import ArbiterAgent
from src.engine.game_loop import _finalize_quest_victory, _parse_ascii_int, resume_from_save, start_combat_loop, start_exploration_loop
from src.logic.combat_manager import InitiativeQueue
from src.logic.dungeon_generator import DungeonGenerator
from src.logic.enemy_ai import EnemyAI
from src.logic.merchant import buy_item, get_effective_price, get_sell_price
from src.logic.progression import CLASS_PROGRESSION, QUEST_BOUNTIES
from src.logic.rules_engine import RulesEngine
from src.logic.time_manager import TimeManager
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.models.toon_converter import TOONConverter
from src.router.exploration_router import classify_exploration_intent, classify_exploration_intent_smart
from src.router.intent_router import _enforce_valid_targets, classify_intent
from src.router.intents import execute_fixed_action, handle_creative_intent
from src.services.data_manager import DataManager
from src.services.quest_loader import QuestLoader
from src.ui.exploration_ui import _format_party_line
from src.ui.theme import dm_speech, panel, visible_len


def _hero(role="Fighter", hp=20, max_hp=20, gold=100, inv=None, abilities=None):
    return Character(
        id="p1",
        name="Aldric",
        role=role,
        hp=hp,
        max_hp=max_hp,
        ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 2, Stat.SOC: 1},
        gold=gold,
        level=2,
        zone=Zone.NEAR,
        inventory=list(inv or []),
        abilities=list(abilities or []),
    )


def test_p0_initiative_queue_all_down_and_resume_recovery(tmp_path):
    h_down = _hero(hp=0, max_hp=20, gold=80)
    h_down.condition = Condition.UNCONSCIOUS
    h_down.used_last_stand = True
    e_alive = Character("e1", "Goblin", "Minion", hp=10, max_hp=10, ac=10, stats={})

    q_all_down = InitiativeQueue([h_down], [Character("e1", "Dead", "Minion", hp=0, max_hp=10, ac=10, stats={}, condition=Condition.DEAD)])
    assert q_all_down.get_current_actor() is None

    # Save corrupted defeat state (0 HP UNCONSCIOUS + leftover enemy) -> resume_from_save recovers cleanly to Hub
    save_file = tmp_path / "corrupt_qb.json"
    dm = DataManager(str(save_file))
    dm.save_game(
        [h_down],
        [e_alive],
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 2, "is_in_combat": True, "current_phase": "COMBAT"},
    )
    mock_llm = MagicMock()
    mock_llm.narrate_hub_welcome.return_value = "Welcome back, survivor."
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("builtins.input", side_effect=["quit"]):
        res = resume_from_save(str(save_file))
    assert res == "EXIT"
    p_after, e_after, _, _, gs_after = dm.load_game()
    assert p_after[0].hp == 10 and p_after[0].condition == Condition.NORMAL and p_after[0].used_last_stand is False
    assert e_after == [] and gs_after["current_phase"] == "HUB"


def test_unicode_digits_null_json_and_empty_quest_loader(tmp_path):
    assert _parse_ascii_int("12") == 12
    assert _parse_ascii_int("²") is None
    assert _parse_ascii_int("³") is None
    assert TOONConverter.decode("dc:²|x:5") == {"dc": "²", "x": 5}

    # Null fields in save JSON do not discard party/inventory
    null_save = tmp_path / "null_fields.json"
    null_save.write_text(json.dumps({
        "party": [{"id": "p1", "name": "Kael", "role": "Mage", "hp": 15, "max_hp": 15, "ac": 12, "stats": None, "zone": None, "level": None, "inventory": None}],
        "enemies": None,
        "global_state": None,
    }))
    p, e, _, _, gs = DataManager(str(null_save)).load_game()
    assert len(p) == 1 and p[0].name == "Kael" and p[0].level == 1 and gs["current_phase"] == "HUB"

    # Empty 0-byte quest JSON returns None safely
    empty_q = tmp_path / "empty_quest.json"
    empty_q.write_text("")
    with patch("src.services.quest_loader.QUEST_DIR", str(tmp_path)):
        assert QuestLoader.load_quest("empty_quest") is None


def test_rules_combat_math_enemy_dice_mage_ranged_and_guards():
    # Dead/Unconscious guards on Saving Throw & Last Stand
    dead_hero = _hero(hp=0, max_hp=20)
    dead_hero.condition = Condition.DEAD
    assert RulesEngine.resolve_saving_throw(dead_hero, Stat.PHYS, 10, damage=12)["damage_taken"] == 0
    assert RulesEngine.resolve_last_stand(dead_hero, dc=10)["triggered"] is False

    # Enemy role dice & Mage ranged spell_bonus
    mage = _hero(role="Mage", hp=18, max_hp=18)
    mage.stats[Stat.MENT] = 4
    mage.spell_bonus = 2
    target = Character("e1", "Dummy", "Brute", hp=50, max_hp=50, ac=10, stats={}, zone=Zone.MID)
    with patch("src.logic.rules_engine.roll", side_effect=[{"rolls": [10], "total": 16, "is_critical": False}, {"rolls": [5], "total": 11}]):
        r_atk = RulesEngine.resolve_attack(mage, target, attack_type="ranged")
    assert r_atk["is_hit"] is True and r_atk["total_bonus"] == 6 and r_atk["attack_stat"] == "MENT"

    minion = Character("e2", "Rat", "Minion", hp=10, max_hp=10, ac=10, stats={Stat.PHYS: 0}, zone=Zone.NEAR)
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [18], "total": 18, "is_critical": False}) as mock_roll:
        RulesEngine.resolve_attack(minion, mage, attack_type="melee")
    assert any("1d4" in str(c.args[0]) for c in mock_roll.call_args_list)

    # All 6 classes have 9 stat milestones (including Lv.7), and Easy bounty grants 50 XP
    for cls_name, cfg in CLASS_PROGRESSION.items():
        assert len(cfg["stat_milestones"]) == 9, f"{cls_name} missing stat milestones"
        assert 7 in cfg["stat_milestones"], f"{cls_name} missing Lv.7 stat milestone"
    assert QUEST_BOUNTIES["easy"]["xp"] == 50

    # Stunned enemy clears condition after skipping 1 turn
    stunned_foe = Character("e3", "Orc", "Brute", hp=20, max_hp=20, ac=10, stats={}, condition=Condition.STUNNED)
    logs = EnemyAI.take_single_turn(stunned_foe, [mage])
    assert any("STUNNED" in lg for lg in logs) and stunned_foe.condition == Condition.NORMAL


def test_fixed_combo_cast_target_mana_potion_full_hp_and_creative_names():
    # FIXED_COMBO MOVE + CAST hits e2 instead of e1
    mage = _hero(role="Mage", hp=12, max_hp=18, inv=["Mana Potion", "Arcane Staff", "Healing Potion"], abilities=[Ability("Spells", RechargeType.LONG_REST, 2, 1)])
    e1 = Character("e1", "Goblin 1", "Minion", hp=20, max_hp=20, ac=5, stats={}, zone=Zone.MID)
    e2 = Character("e2", "Goblin 2", "Minion", hp=20, max_hp=20, ac=5, stats={}, zone=Zone.MID)

    toon = TOONConverter.convert([mage], [e1, e2])
    assert ",gold," in toon and ",100g," in toon
    assert classify_intent("", toon)["type"] == "UNKNOWN"

    decision = _enforce_valid_targets({"type": "FIXED_COMBO", "move_target": "FAR", "attack_target": "e2", "attack_type": "magic", "action_order": ["MOVE", "CAST"]}, toon)
    assert decision["attack_target"] == "e2"
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [15], "total": 19, "is_critical": False}):
        ok_m, _ = execute_fixed_action("MOVE", decision, mage, [e1, e2], lambda *a: None)
        ok_c, _ = execute_fixed_action("CAST", decision, mage, [e1, e2], lambda *a: None)
    assert ok_m and ok_c and e1.hp == 20 and e2.hp < 20

    # Mana Potion restores Spells charge; Arcane Staff is non-consumable (0 LLM calls)
    mage.reset_turn()
    ok_mana, _ = execute_fixed_action("USE", {"type": "FIXED", "command": "USE", "item_name": "Mana Potion", "target": "player1"}, mage, [e1, e2], lambda *a: None)
    assert ok_mana and mage.abilities[0].current_uses == 2 and "Mana Potion" not in mage.inventory

    arb = ArbiterAgent.__new__(ArbiterAgent)
    assert arb.categorize_item("Arcane Staff") == {"is_consumable": False, "effect_type": "NONE"}

    # Healing Potion refused & NOT consumed at full HP
    mage.hp = mage.max_hp
    mage.reset_turn()
    ok_full, _ = execute_fixed_action("USE", {"type": "FIXED", "command": "USE", "item_name": "Healing Potion", "target": "player1"}, mage, [e1, e2], lambda *a: None)
    assert ok_full is False and mage.has_acted is False and "Healing Potion" in mage.inventory

    # Creative narration replaces raw e1 ID with natural name
    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {"allowed": True, "reason": "Clever", "check_stat": "PHYS", "dc": 5, "on_success_condition": "BLINDED", "target_name_guess": "e1", "consumed_item": None}
    mock_llm.narrate_result.return_value = "Sand blinds Goblin 1."
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [18], "total": 21}):
        handle_creative_intent({"type": "CREATIVE", "description": "kick sand in e1's face"}, "kick sand in e1's face", mage, [mage], [e1], mock_llm, lambda *a: None)
    assert "Goblin 1" in mock_llm.narrate_result.call_args[0][0]
    assert "e1" not in mock_llm.narrate_result.call_args[0][0]


def test_merchant_trade_in_starter_protection_and_toon_sanitization():
    hero = _hero(role="Fighter", gold=300, inv=["Longsword", "Chainmail", "Rusty Blade"])
    hero.level = 3
    gs = {"purchased_upgrades": []}

    # Starter weapons/armor cannot be sold for exploit gold; salvage still sells
    assert get_sell_price("Longsword") == 0
    assert get_sell_price("Chainmail") == 0
    assert get_sell_price("Rusty Blade") == 8

    # Tier-1 purchase gives full trade-in credit toward Tier-2
    assert buy_item(hero, "tempered_weapon_1", global_state=gs)["ok"] is True  # -60g -> 240g
    assert get_effective_price(hero, {"id": "masterwork_weapon_2", "category": "upgrade", "tier": 2, "upgrade_group": "weapon", "price": 140}, gs) == 80
    assert buy_item(hero, "masterwork_weapon_2", global_state=gs)["ok"] is True  # -80g -> 160g
    assert hero.gold == 160 and hero.attack_bonus == 2

    # TOON sanitizes commas, pipes, and newlines in hero & item fields
    hero.name = "Aldric, the Bold"
    hero.inventory = ["Rope|10ft"]
    toon = TOONConverter.convert([hero], [])
    assert "Aldric; the Bold" in toon and "Rope/10ft" in toon


def test_exploration_back_puzzle_loot_rest_cap_and_use_potion(tmp_path):
    assert classify_exploration_intent_smart("", {"event_type": "puzzle", "cleared": False}) == {"type": "UNKNOWN", "raw_target": ""}
    assert classify_exploration_intent("back") == {"type": "MOVE", "raw_target": "back"}
    assert classify_exploration_intent("use healing potion") == {"type": "USE", "raw_target": "healing potion"}

    save_file = tmp_path / "exp_qa.json"
    dm = DataManager(str(save_file))
    hero = _hero(role="Fighter", hp=10, max_hp=20, inv=["Healing Potion"], abilities=[Ability("Second Wind", RechargeType.SHORT_REST, 1, 0)])
    dm.save_game([hero], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})

    quest = {
        "quest_id": "qa_crypt",
        "name": "QA Crypt",
        "difficulty": "hard",
        "entrance_node": "node_01",
        "nodes": {
            "node_01": {"node_id": "node_01", "name": "Entry", "event_type": "safe", "visited": False, "cleared": True, "connected_to": ["node_02"]},
            "node_02": {"node_id": "node_02", "name": "Searing Vault", "event_type": "puzzle", "visited": False, "cleared": False, "connected_to": ["node_01"], "puzzle_obstacle": "A locked grate", "puzzle_base_dc": 10, "grants_item": "Ember Sigil"},
        },
    }
    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Dark stone."
    mock_llm.narrate_exploration_look.return_value = "You inspect the walls."
    mock_llm.judge_puzzle_attempt.return_value = {"allowed": True, "check_stat": "PHYS", "modified_dc": 10, "reason": "Strong push"}
    mock_llm.narrate_node_cleared.return_value = "Cleared."

    # Sequence 1: use potion in exploration (10 -> 20/20, Second Wind still 0/1) ->
    # enter [1] Searing Vault (Ember Sigil NOT granted yet) ->
    # type 'back' (retreats without solving puzzle) -> rest #1 recharges Second Wind (2 -> 1) ->
    # rest #2 blocked because HP & abilities are now full (stays 1) ->
    # 'pry open grate' in safe Entry rejected -> quit
    cmds1 = iter(["use healing potion", "1", "back", "rest", "rest", "pry open grate", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("builtins.input", side_effect=lambda *a: next(cmds1)):
        res1 = start_exploration_loop(str(save_file), quest_id="qa_crypt")
    assert res1 == "EXIT"
    p_mid, _, _, _, _ = dm.load_game()
    assert p_mid[0].hp == 20 and "Healing Potion" not in p_mid[0].inventory
    assert p_mid[0].abilities[0].current_uses == 1
    assert "Ember Sigil" not in p_mid[0].inventory
    assert dm.load_quest_state("qa_crypt")["short_rests_remaining"] == 1

    # Sequence 2: move [1] into Searing Vault -> look target -> solve puzzle -> claim Ember Sigil!
    cmds2 = iter(["1", "look behind tapestry", "pry open grate", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("src.engine.game_loop.random.randint", return_value=18), \
         patch("builtins.input", side_effect=lambda *a: next(cmds2)):
        res2 = start_exploration_loop(str(save_file), quest_id="qa_crypt")
    assert res2 == "VICTORY"
    p_end, _, _, _, _ = dm.load_game()
    assert "Ember Sigil" in p_end[0].inventory
    mock_llm.narrate_exploration_look.assert_called()
    assert "tapestry" in (mock_llm.narrate_exploration_look.call_args.kwargs.get("focus_target") or "").lower()

    # Short rest heals 50% and clears UNCONSCIOUS (never DEAD); Long rest heals 100%
    gs_time = {"time": {"day": 1, "hour": 8, "phase": "Morning"}}
    h_down = _hero(hp=0, max_hp=20)
    h_down.condition = Condition.UNCONSCIOUS
    h_dead = _hero(hp=0, max_hp=20)
    h_dead.condition = Condition.DEAD
    TimeManager.apply_short_rest([h_down, h_dead], gs_time)
    assert h_down.hp == 10 and h_down.condition == Condition.NORMAL
    assert h_dead.hp == 0 and h_dead.condition == Condition.DEAD

    # _finalize_quest_victory deletes quest_states cleanly
    dm.save_quest_state("qa_crypt", quest)
    _finalize_quest_victory("qa_crypt", "QA Crypt", dm, {})
    assert dm.load_quest_state("qa_crypt") is None


def test_ui_panel_alignment_and_dungeon_bestiary_verification():
    # Generator body + very long title produce uniform visible widths
    gen_lines = (f"Line {i}" for i in range(3))
    out = panel("VERY LONG DUNGEON TITLE THAT EXCEEDS WIDTH 40 CLEANLY", gen_lines, width=40, tone="gold")
    widths = {visible_len(ln) for ln in out.splitlines()}
    assert len(widths) == 1 and next(iter(widths)) >= 55

    # Warning HP icon matches normal/critical emoji column width (width 2)
    h_ok = _hero(hp=20, max_hp=20)
    h_warn = _hero(hp=10, max_hp=20)
    assert visible_len(_format_party_line(h_ok)) == visible_len(_format_party_line(h_warn))

    # dm_speech works with wide emoji label without error
    dm_speech("A torch flickers.", label="🪙 GUILD QUARTERMASTER")

    # DungeonGenerator validates valid_bestiary_tags when provided
    q = DungeonGenerator.generate("tag_test", difficulty="normal", enemy_tags=["goblin"], seed=42)
    assert DungeonGenerator.verify_playability(q, valid_bestiary_tags={"goblin"}) == []
    bad_errs = DungeonGenerator.verify_playability(q, valid_bestiary_tags={"dragon"})
    assert any("unknown bestiary enemy_tag" in err for err in bad_errs)
