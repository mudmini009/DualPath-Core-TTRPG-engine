"""Unit, integration, and TUI tests for #1 XP, Leveling Up, Hub Merchant, and 5-Quest Board."""
import json
import os
from collections import deque
from unittest.mock import MagicMock, patch

from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.models.toon_converter import TOONConverter
from src.services.data_manager import DataManager
from src.services.quest_loader import QuestLoader
from src.logic.progression import (
    CLASS_PROGRESSION,
    MAX_LEVEL,
    XP_THRESHOLDS,
    award_xp_and_gold,
    calculate_encounter_rewards,
    calculate_puzzle_reward,
    calculate_quest_bounty,
    xp_for_next_level,
)
from src.logic.merchant import (
    KNOWN_MERCHANT_CONSUMABLES,
    buy_item,
    get_catalog,
    get_sell_price,
    is_upgrade_owned,
    list_sellable_items,
    sell_item,
)
from src.logic.rules_engine import RulesEngine
from src.logic.dungeon_generator import DungeonGenerator
from src.agents.quest_cartographer_agent import QuestCartographerAgent
from src.router.intent_router import _enforce_valid_targets
from src.router.intents import execute_fixed_action
from src.router.exploration_router import classify_exploration_intent
from src.engine.game_loop import _print_status_panel, start_combat_loop, start_hub_loop


def _make_hero(role: str = "Fighter", level: int = 1, gold: int = 0) -> Character:
    starters = {
        "Fighter": [Ability("Second Wind", RechargeType.SHORT_REST, 1, 1)],
        "Paladin": [
            Ability("Smite", RechargeType.LONG_REST, 2, 2),
            Ability("Lay on Hands", RechargeType.LONG_REST, 1, 1),
        ],
        "Mage": [Ability("Spells", RechargeType.LONG_REST, 2, 2)],
        "Cleric": [Ability("Pray", RechargeType.SHORT_REST, 99, 99)],
        "Rogue": [],
        "Ranger": [],
    }
    return Character(
        id="player1",
        name="TestHero",
        role=role,
        hp=15,
        max_hp=20,
        ac=15,
        stats={Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 0},
        zone=Zone.NEAR,
        inventory=["Rusty Blade", "Obsidian Seal", "Healing Potion"],
        abilities=list(starters.get(role, [])),
        level=level,
        xp=0,
        gold=gold,
    )


def test_xp_thresholds_multi_level_max_cap_and_all_6_classes():
    assert xp_for_next_level(1) == 100
    assert xp_for_next_level(MAX_LEVEL) is None

    expected_lv5_skills = {
        "Fighter": {"Second Wind", "Power Strike", "Action Surge"},
        "Paladin": {"Smite", "Lay on Hands", "Sacred Shield", "Judgment"},
        "Mage": {"Spells", "Arcane Surge", "Meteor Shard"},
        "Cleric": {"Pray", "Radiant Burst", "Sanctuary Heal", "Divine Wrath"},
        "Rogue": {"Backstab", "Shadowstep", "Assassinate"},
        "Ranger": {"Volley", "Hunter's Mend", "Rain of Arrows"},
    }

    for role, expected_abs in expected_lv5_skills.items():
        hero = _make_hero(role=role)
        # Spend starter charges before leveling to confirm level-up restores full HP & charges
        for a in hero.abilities:
            a.current_uses = 0
        hero.hp = 5

        res = award_xp_and_gold(hero, XP_THRESHOLDS[5], 120)
        assert res["leveled_up"] is True
        assert hero.level == 5
        assert hero.gold == 120
        assert hero.hp == hero.max_hp  # Full heal
        assert all(a.current_uses == a.max_uses for a in hero.abilities)
        names = {a.name for a in hero.abilities}
        assert expected_abs.issubset(names)

        # Upgraded use counts on Lv.3 milestones
        if role == "Fighter":
            sw = next(a for a in hero.abilities if a.name == "Second Wind")
            assert sw.max_uses == 2
        elif role == "Paladin":
            sm = next(a for a in hero.abilities if a.name == "Smite")
            assert sm.max_uses == 3
        elif role == "Mage":
            sp = next(a for a in hero.abilities if a.name == "Spells")
            assert sp.max_uses == 3

        # Leveling past MAX_LEVEL caps cleanly with no duplicate abilities
        count_before = len(hero.abilities)
        award_xp_and_gold(hero, 99999, 50)
        assert hero.level == MAX_LEVEL
        assert xp_for_next_level(hero.level) is None
        assert len(hero.abilities) == count_before

    assert set(CLASS_PROGRESSION.keys()) == {"fighter", "paladin", "mage", "cleric", "rogue", "ranger"}


def test_encounter_puzzle_and_bounty_rewards_and_gear_combat_math():
    hero = _make_hero(role="Fighter", level=1)
    hero.attack_bonus = 2
    hero.spell_bonus = 2

    e_minion = Character("e1", "Goblin", "Minion", hp=10, max_hp=10, ac=10, stats={}, zone=Zone.NEAR)
    e_boss = Character("e2", "Warlord", "Boss", hp=30, max_hp=30, ac=14, stats={}, zone=Zone.FAR)

    xp_norm, g_norm = calculate_encounter_rewards([e_minion, e_boss], "normal")
    xp_hard, g_hard = calculate_encounter_rewards([e_minion, e_boss], "hard")
    assert xp_hard > xp_norm and g_hard > g_norm

    p_xp, p_gold = calculate_puzzle_reward(14)
    assert p_xp == 45 and p_gold == 18

    b_easy = calculate_quest_bounty("easy")
    b_deadly = calculate_quest_bounty("deadly")
    assert b_deadly[0] > b_easy[0] and b_deadly[1] > b_easy[1]

    # Gear bonuses add into resolve_attack & resolve_spell
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [12], "total": 16, "is_critical": False}):
        atk = RulesEngine.resolve_attack(hero, e_minion, attack_type="melee")
        assert atk["is_hit"] is True and atk["damage"] > 0
        spl = RulesEngine.resolve_spell(hero, e_minion, "Bolt")
        assert spl["is_hit"] is True and spl["damage"] > 0


def test_unlocked_skills_rules_engine_aoe_and_auto_targeting():
    gob1 = Character("e1", "Goblin 1", "Minion", hp=30, max_hp=30, ac=10, stats={}, zone=Zone.NEAR)
    gob2 = Character("e2", "Goblin 2", "Minion", hp=30, max_hp=30, ac=10, stats={}, zone=Zone.NEAR)
    gob_far = Character("e3", "Goblin Far", "Minion", hp=30, max_hp=30, ac=10, stats={}, zone=Zone.FAR)
    enemies = [gob1, gob2, gob_far]

    mage = _make_hero(role="Mage", level=5)
    mage.abilities.append(Ability("Meteor Shard", RechargeType.LONG_REST, 1, 1))
    mage.spell_bonus = 2

    # Auto-target offensive skill in execute_fixed_action when target omitted or "self"
    ok, log = execute_fixed_action(
        "ABILITY",
        {"type": "FIXED", "command": "ABILITY", "ability_name": "Meteor Shard", "target": "self"},
        mage,
        enemies,
        lambda *a: None,
    )
    assert ok is True
    assert "Meteor Shard" in log
    # Both NEAR enemies took damage; FAR enemy stayed untouched at 30 HP
    assert gob1.hp < 30 and gob2.hp < 30 and gob_far.hp == 30

    # Healing + condition cleanse skills
    pal = _make_hero(role="Paladin", level=2)
    pal.hp = 10
    pal.condition = Condition.BLINDED
    shield_res = RulesEngine.resolve_ability(pal, pal, "Sacred Shield")
    assert shield_res["is_hit"] is True
    assert pal.hp > 10 and pal.condition == Condition.NORMAL

    # Shadowstep clears RESTRAINED and hits target
    rogue = _make_hero(role="Rogue", level=3)
    rogue.condition = Condition.RESTRAINED
    sh_res = RulesEngine.resolve_ability(rogue, gob_far, "Shadowstep")
    assert sh_res["is_hit"] is True and rogue.condition == Condition.NORMAL and gob_far.hp < 30

    # Router anti-hallucination guard on ABILITY keeps phantom targets un-coerced
    toon = TOONConverter.convert([mage], enemies)
    d_bad = _enforce_valid_targets(
        {"type": "FIXED", "command": "ABILITY", "ability_name": "Meteor Shard", "target": "e99"},
        toon,
    )
    assert d_bad["target"] == "e99"
    d_ok = _enforce_valid_targets(
        {"type": "FIXED", "command": "ABILITY", "ability_name": "Meteor Shard", "target": "goblin 2"},
        toon,
    )
    assert d_ok["target"] == "e2"


def test_merchant_catalog_upgrades_and_selling():
    hero = _make_hero(role="Fighter", level=1, gold=300)
    gs = {"purchased_upgrades": []}
    catalog = get_catalog()
    assert len(catalog) == 16

    # Insufficient gold & level gate checks
    poor = _make_hero(role="Fighter", level=1, gold=10)
    r_broke = buy_item(poor, "healing_potion", global_state=gs)
    assert r_broke["ok"] is False and r_broke["reason"] == "insufficient_gold"

    r_lvl = buy_item(hero, "masterwork_weapon_2", global_state=gs)
    assert r_lvl["ok"] is False and r_lvl["reason"] == "level_locked"

    # Buy Tier 1 weapon & duplicate guard
    r_w1 = buy_item(hero, "tempered_weapon_1", global_state=gs)
    assert r_w1["ok"] is True and hero.attack_bonus == 1 and "Tempered Weapon (+1)" in hero.inventory
    r_w1_dup = buy_item(hero, "tempered_weapon_1", global_state=gs)
    assert r_w1_dup["ok"] is False and r_w1_dup["reason"] == "already_owned"

    # Buy Tier 1 armor -> level up to 3 -> upgrade to Tier 2 armor (net +2 AC total, NOT +3!)
    base_ac = hero.ac
    assert buy_item(hero, "reinforced_armor_1", global_state=gs)["ok"] is True
    assert hero.ac == base_ac + 1
    hero.level = 3
    hero.gold = 500
    assert buy_item(hero, "aegis_plate_2", global_state=gs)["ok"] is True
    assert hero.ac == base_ac + 2
    assert "Reinforced Armor (+1 AC)" not in hero.inventory
    assert "Aegis Ward Armor (+2 AC)" in hero.inventory
    assert is_upgrade_owned(hero, {"id": "reinforced_armor_1", "category": "upgrade", "upgrade_group": "armor", "tier": 1, "name": "Reinforced Armor (+1 AC)"}, gs)

    # Tier 2 weapon replaces Tier 1 cleanly
    assert buy_item(hero, "masterwork_weapon_2", global_state=gs)["ok"] is True
    assert hero.attack_bonus == 2
    assert "Tempered Weapon (+1)" not in hero.inventory

    # Merchant consumables run deterministically at 0 LLM calls
    assert buy_item(hero, "alchemist_bomb", global_state=gs)["ok"] is True
    foe = Character("e1", "Orc", "Brute", hp=20, max_hp=20, ac=10, stats={}, zone=Zone.MID)
    with patch("src.services.llm_service.LLMService.categorize_item", side_effect=AssertionError("Should not call LLM for merchant consumable")):
        assert "alchemist firebomb" in KNOWN_MERCHANT_CONSUMABLES
        ok_use, _ = execute_fixed_action("USE", {"type": "FIXED", "command": "USE", "item_name": "Alchemist Firebomb", "target": "e1"}, hero, [foe], lambda *a: None)
    assert ok_use is True and foe.hp == 5

    # Selling loot works; quest keys & upgrades cannot be sold
    assert get_sell_price("Obsidian Seal") == 0
    assert get_sell_price("Aegis Ward Armor (+2 AC)") == 0
    sellables = list_sellable_items(hero)
    assert any(s["name"] == "Rusty Blade" for s in sellables)
    gold_before = hero.gold
    s_ok = sell_item(hero, "Rusty Blade")
    assert s_ok["ok"] is True and hero.gold == gold_before + get_sell_price("Rusty Blade")
    assert sell_item(hero, "Obsidian Seal")["ok"] is False


def test_persistence_migration_settings_and_crypt_of_embers(tmp_path):
    # load_settings must preserve exploration.quest_board_size == 5
    settings = DataManager.load_settings()
    assert settings["exploration"]["quest_board_size"] == 5

    # Old save migration without level/xp/gold/bonuses/purchased_upgrades
    legacy_path = tmp_path / "legacy.json"
    legacy_payload = {
        "party": [{
            "id": "player1", "name": "OldHero", "role": "Fighter",
            "hp": 20, "max_hp": 20, "ac": 16,
            "stats": {"PHYS": 3, "MENT": 0, "SOC": -1},
            "zone": "NEAR", "inventory": ["Longsword"], "condition": "NORMAL", "abilities": [],
        }],
        "enemies": [],
        "combat_memory": [],
        "story_memory": [],
        "global_state": {"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False},
    }
    legacy_path.write_text(json.dumps(legacy_payload), encoding="utf-8")

    dm = DataManager(str(legacy_path))
    party, _, _, _, gs = dm.load_game(settings=settings)
    assert party[0].level == 1 and party[0].xp == 0 and party[0].gold == 0
    assert party[0].attack_bonus == 0 and party[0].spell_bonus == 0
    assert gs["purchased_upgrades"] == []

    # Roundtrip persistence with upgraded stats
    party[0].level, party[0].xp, party[0].gold = 3, 280, 145
    party[0].attack_bonus, party[0].spell_bonus = 2, 1
    gs["purchased_upgrades"] = ["masterwork_weapon_2"]
    dm.save_game(party, [], global_state=gs)

    p2, _, _, _, gs2 = dm.load_game(settings=settings)
    assert (p2[0].level, p2[0].xp, p2[0].gold) == (3, 280, 145)
    assert (p2[0].attack_bonus, p2[0].spell_bonus) == (2, 1)
    assert gs2["purchased_upgrades"] == ["masterwork_weapon_2"]

    # Second handcrafted quest validation & protection
    assert "crypt_of_embers" in QuestLoader._PROTECTED_QUESTS
    with open(os.path.join("data", "quests", "crypt_of_embers.json"), "r", encoding="utf-8") as f:
        crypt = json.load(f)
    assert QuestCartographerAgent._validate_quest_schema(crypt, QuestLoader.list_bestiary_tags()) == []
    assert DungeonGenerator.verify_playability(crypt, require_bidirectional=True) == []


def test_hub_merchant_combat_progression_and_ansi_box_alignment(tmp_path, capsys, monkeypatch):
    # 1. Combat victory grants XP & gold and triggers Level Up cleanly
    c_save = tmp_path / "combat_prog.json"
    dm = DataManager(str(c_save))
    hero = _make_hero(role="Fighter", level=1, gold=10)
    hero.xp = 90  # 10 XP away from Lv.2!
    hero.stats[Stat.PHYS] = 20
    foe = Character("e1", "Goblin Scout", "Skirmisher", hp=4, max_hp=4, ac=10, stats={Stat.PHYS: -2}, zone=Zone.NEAR, inventory=["Bronze Coin"])
    dm.save_game([hero], [foe], global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": True, "current_phase": "COMBAT"})

    mock_llm = MagicMock()
    mock_llm.narrate_combat_round.return_value = "Swift strike."
    mock_llm.summarize_combat.return_value = "Hero won."
    c_inputs = iter(["attack e1", "attack e1"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.classify_intent", return_value={"type": "FIXED", "command": "ATTACK", "target": "e1", "attack_type": "melee"}), \
         patch("builtins.input", side_effect=lambda *a: next(c_inputs)):
        res = start_combat_loop(str(c_save))

    assert res == "VICTORY"
    p_after, _, _, _, _ = dm.load_game()
    assert p_after[0].level == 2 and p_after[0].xp >= 125 and p_after[0].gold > 10
    assert any(a.name == "Power Strike" for a in p_after[0].abilities)

    # 2. Interactive Hub Shop & Quest Board loop
    assert classify_exploration_intent("visit the merchant shop")["type"] == "MERCHANT"
    h_save = tmp_path / "hub_shop.json"
    h_dm = DataManager(str(h_save))
    shopper = _make_hero(role="Fighter", level=1, gold=100)
    h_dm.save_game(
        [shopper], [],
        story_memory=deque(["Arrived"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False, "purchased_upgrades": []},
    )
    mock_llm.narrate_hub_welcome.return_value = "Welcome to Guildhall."
    mock_llm.narrate_merchant_voice.return_value = "\"Fine steel, friend.\""

    # shop -> [1] buy Healing Potion (20g) -> [6] buy Tempered Weapon (+1) (60g) -> [S] Sell -> [1] Rusty Blade -> [0] leave -> quest -> [0] cancel -> status -> quit
    h_inputs = iter(["shop", "1", "6", "s", "1", "0", "quest", "0", "status", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None), \
         patch("builtins.input", side_effect=lambda *a: next(h_inputs)):
        res_h = start_hub_loop(str(h_save))

    assert res_h == "EXIT"
    p_shop, _, _, _, gs_shop = h_dm.load_game()
    assert p_shop[0].attack_bonus == 1
    assert p_shop[0].gold == 28  # 100 - 20 - 60 + 8 (Rusty Blade)
    assert "tempered_weapon_1" in gs_shop["purchased_upgrades"]

    # 3. ANSI box alignment check across merchant, level-up, hub, and status views
    from src.ui.theme import strip_ansi, visible_len
    from src.ui.exploration_ui import render_hub_dashboard, render_level_up_banner, render_merchant_shop

    monkeypatch.setenv("FORCE_COLOR", "1")
    capsys.readouterr()  # flush earlier output
    render_hub_dashboard([p_after[0]], gs_shop, QuestLoader.list_available_quests())
    render_level_up_banner(p_after[0], {"old_level": 1, "level_events": ["Lv.2: +5 Max HP", "Lv.2: Unlocked Skill 'Power Strike'"]})
    render_merchant_shop(p_shop[0], get_catalog(), global_state=gs_shop)
    _print_status_panel(p_shop[0])

    rendered = capsys.readouterr().out
    assert "\x1b[" in rendered
    cur_width = None
    for line in rendered.splitlines():
        plain = strip_ansi(line)
        if plain.startswith("╭"):
            cur_width = visible_len(plain)
        elif plain.startswith(("│", "├", "╰")):
            assert visible_len(plain) == cur_width
