"""Comprehensive tests for Milestone #4 (Interactive Objects & Traps) and #5 (Hub NPCs & Campaign Chains)."""
import random
from collections import deque
from unittest.mock import MagicMock, patch

import pytest

from src.engine.game_loop import (
    _finalize_quest_victory,
    _run_hub_npc_talk,
    start_exploration_loop,
    start_hub_loop,
)
from src.logic.campaign_arcs import (
    CAMPAIGN_CHAPTERS,
    CAMPAIGN_FINALE_GOLD,
    CAMPAIGN_FINALE_TITLE,
    CAMPAIGN_FINALE_XP,
    HUB_NPCS,
    advance_campaign_arc,
    build_campaign_quest_summary,
    ensure_campaign_arc,
    get_active_campaign_chapter,
    is_campaign_quest,
    match_npc,
    record_npc_met,
)
from src.logic.dungeon_generator import DungeonGenerator
from src.logic.dungeon_objects import (
    CHEST_DIFFICULTY_SCALE,
    SHRINE_TEMPLATES,
    TRAP_DIFFICULTY_SCALE,
    build_chest,
    build_shrine,
    build_trap,
    check_trap_on_entry,
    disarm_trap,
    format_temp_buffs,
    interact_chest,
    interact_shrine,
    reveal_room_trap,
)
from src.logic.progression import apply_hub_rescue
from src.logic.rules_engine import RulesEngine
from src.logic.time_manager import TimeManager
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.models.toon_converter import TOONConverter
from src.router.exploration_router import (
    classify_exploration_intent,
    classify_exploration_intent_in_context,
    classify_exploration_intent_smart,
)
from src.services.data_manager import DataManager
from src.services.quest_loader import QuestLoader
from src.ui.dashboard import render_dashboard
from src.ui.exploration_ui import (
    render_campaign_arc_banner,
    render_exploration_dashboard,
    render_help,
    render_hub_dashboard,
    render_object_result_banner,
    render_trap_banner,
)
from src.ui.theme import strip_ansi, visible_len


@pytest.fixture(autouse=True)
def _isolate_campaign_log():
    """Prevents any test from appending to data/active/campaign_log.txt."""
    with patch.object(DataManager, "append_to_log", return_value=None), \
         patch.object(DataManager, "append_phase_header", return_value=None), \
         patch.object(DataManager, "flush_log", return_value=None):
        yield


def _hero(
    role: str = "Fighter",
    hp: int = 24,
    max_hp: int = 24,
    ac: int = 15,
    gold: int = 50,
    phys: int = 3,
    ment: int = 1,
    soc: int = 1,
    inv=None,
    abilities=None,
) -> Character:
    return Character(
        id="p1",
        name="Kaelen",
        role=role,
        hp=hp,
        max_hp=max_hp,
        ac=ac,
        stats={Stat.PHYS: phys, Stat.MENT: ment, Stat.SOC: soc},
        zone=Zone.NEAR,
        inventory=list(inv if inv is not None else ["Longsword", "Healing Potion"]),
        abilities=list(
            abilities
            if abilities is not None
            else [Ability("Second Wind", RechargeType.SHORT_REST, 1, 1)]
        ),
        gold=gold,
        xp=0,
        level=1,
    )


def _assert_uniform_panel_widths(rendered_text: str) -> None:
    assert "\x1b[" in rendered_text
    cur_w = None
    seen_panels = 0
    for line in rendered_text.splitlines():
        plain = strip_ansi(line)
        if plain.startswith("╭"):
            cur_w = visible_len(plain)
            seen_panels += 1
        elif plain.startswith(("│", "├", "╰")):
            assert cur_w is not None
            assert visible_len(plain) == cur_w, f"Width mismatch ({visible_len(plain)} != {cur_w}): {plain!r}"
    assert seen_panels >= 1


# ─── 1. TRAPS ──────────────────────────────────────────────────────────────────

def test_traps_scaling_entry_spot_trigger_look_and_disarm():
    for diff, spec in TRAP_DIFFICULTY_SCALE.items():
        t = build_trap(diff, rng=random.Random(42))
        assert t["detect_dc"] == spec["detect_dc"]
        assert t["disarm_dc"] == spec["disarm_dc"]
        assert t["save_dc"] == spec["save_dc"]
        assert t["damage_dice"] == spec["damage_dice"]
        assert t["detected"] is False and t["disarmed"] is False and t["triggered"] is False

    hero = _hero(hp=20, max_hp=20, ment=2, phys=2)

    # Passive notice on entry -> spots safely, idempotent on second check
    node_spot = {"node_id": "n2", "name": "Trap Hall", "trap": build_trap("normal", rng=random.Random(1))}
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [15], "modifier": 2, "total": 17, "is_critical": False, "is_fumble": False}):
        ev_spot = check_trap_on_entry(hero, node_spot)
    assert ev_spot is not None and ev_spot["event"] == "spotted"
    assert node_spot["trap"]["detected"] is True and node_spot["trap"]["triggered"] is False
    assert check_trap_on_entry(hero, node_spot) is None

    # Undetected trap on entry -> springs Saving Throw (half-on-save vs fail + condition)
    node_trig = {
        "node_id": "n3",
        "name": "Dart Corridor",
        "trap": {
            "name": "Poisoned Dart Wall",
            "save_stat": "PHYS",
            "detect_dc": 15,
            "disarm_dc": 14,
            "save_dc": 14,
            "damage_dice": "1d6+2",
            "fail_condition": "PRONE",
            "xp_reward": 25,
            "gold_reward": 8,
            "detected": False,
            "disarmed": False,
            "triggered": False,
        },
    }
    spot_miss = {"rolls": [2], "modifier": 2, "total": 4, "is_critical": False, "is_fumble": False}
    dmg_roll = {"rolls": [6], "modifier": 2, "total": 8, "is_critical": False, "is_fumble": False}
    save_pass = {"rolls": [14], "modifier": 2, "total": 16, "is_critical": False, "is_fumble": False}
    with patch("src.logic.dungeon_objects.roll", side_effect=[spot_miss, dmg_roll]), \
         patch("src.logic.rules_engine.roll", return_value=save_pass):
        ev_trig = check_trap_on_entry(hero, node_trig)
    assert ev_trig["event"] == "triggered"
    assert ev_trig["save_result"]["success"] is True
    assert ev_trig["save_result"]["damage_taken"] == 4  # 8 halved on save
    assert hero.hp == 16 and hero.condition == Condition.NORMAL
    assert check_trap_on_entry(hero, node_trig) is None  # Idempotent after trigger

    # LOOK reveal_room_trap exposes hidden trap cleanly; idempotent thereafter
    node_look = {"node_id": "n4", "trap": build_trap("hard", rng=random.Random(3))}
    revealed = reveal_room_trap(node_look)
    assert revealed is not None and node_look["trap"]["detected"] is True
    assert reveal_room_trap(node_look) is None

    # DISARM pass -> awards XP/gold & levels up when threshold crossed
    hero.xp = 90
    node_disarm = {"node_id": "n5", "trap": build_trap("normal", rng=random.Random(4))}
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [16], "modifier": 2, "total": 18, "is_critical": False, "is_fumble": False}):
        d_ok = disarm_trap(hero, node_disarm)
    assert d_ok["ok"] is True and d_ok["outcome"] == "disarmed"
    assert hero.gold == 50 + d_ok["gold"] and hero.level == 2
    assert disarm_trap(hero, node_disarm)["outcome"] == "none"

    # DISARM fail -> springs Saving Throw & marks triggered
    hero2 = _hero(hp=20, max_hp=20, phys=0, ment=0)
    node_fail = {
        "node_id": "n6",
        "trap": {
            "name": "Barbed Tripwire",
            "save_stat": "PHYS",
            "detect_dc": 12,
            "disarm_dc": 15,
            "save_dc": 15,
            "damage_dice": "1d6+2",
            "fail_condition": "RESTRAINED",
            "detected": True,
            "disarmed": False,
            "triggered": False,
        },
    }
    with patch("src.logic.dungeon_objects.roll", side_effect=[
        {"rolls": [3], "modifier": 0, "total": 3, "is_critical": False, "is_fumble": False},
        {"rolls": [5], "modifier": 2, "total": 7, "is_critical": False, "is_fumble": False},
    ]), patch("src.logic.rules_engine.roll", return_value={"rolls": [4], "modifier": 0, "total": 4, "is_critical": False, "is_fumble": False}):
        d_fail = disarm_trap(hero2, node_fail)
    assert d_fail["ok"] is False and d_fail["outcome"] == "triggered"
    assert d_fail["save_result"]["success"] is False
    assert d_fail["save_result"]["damage_taken"] == 7
    assert hero2.hp == 13 and hero2.condition == Condition.RESTRAINED


# ─── 2. LOCKED CHESTS ──────────────────────────────────────────────────────────

def test_chests_pick_force_trapped_discharge_jam_and_loot():
    for diff, spec in CHEST_DIFFICULTY_SCALE.items():
        ch = build_chest(diff, rng=random.Random(7))
        assert ch["kind"] == "chest"
        assert ch["lock_dc"] == spec["lock_dc"]
        assert ch["force_dc"] == spec["force_dc"]

    # Pick vs Force stat selection & success reward + level up
    mage = _hero(role="Wizard", ment=4, soc=0, phys=0, gold=10)
    mage.xp = 85
    chest_pick = build_chest("normal", rng=random.Random(9))
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [12], "modifier": 4, "total": 16, "is_critical": False, "is_fumble": False}):
        res_p = interact_chest(mage, chest_pick, mode="pick")
    assert res_p["ok"] is True and res_p["stat"] == "MENT"
    assert chest_pick["opened"] is True
    assert mage.gold == 10 + res_p["loot_gold"]
    assert res_p["loot_items"][0] in mage.inventory
    assert res_p["prog"]["leveled_up"] is True
    assert interact_chest(mage, chest_pick, mode="pick")["reason"] == "opened"

    # Force mode uses PHYS; failed trapped attempt discharges trap ONCE, 2nd fail jams forever
    fighter = _hero(role="Fighter", phys=2, hp=25, max_hp=25)
    trapped_chest = {
        "kind": "chest",
        "name": "Ironbound Coffer",
        "lock_dc": 14,
        "force_dc": 15,
        "trapped": True,
        "trap_save_dc": 13,
        "trap_damage": "1d4+2",
        "loot_gold": 30,
        "loot_items": ["Greater Healing Potion"],
        "xp_reward": 30,
        "attempts": 0,
        "opened": False,
        "broken": False,
    }
    fail_pick = {"rolls": [3], "modifier": 2, "total": 5, "is_critical": False, "is_fumble": False}
    trap_dmg = {"rolls": [4], "modifier": 2, "total": 6, "is_critical": False, "is_fumble": False}
    trap_save_fail = {"rolls": [4], "modifier": 2, "total": 6, "is_critical": False, "is_fumble": False}

    with patch("src.logic.dungeon_objects.roll", side_effect=[fail_pick, trap_dmg]), \
         patch("src.logic.rules_engine.roll", return_value=trap_save_fail):
        f1 = interact_chest(fighter, trapped_chest, mode="force")
    assert f1["ok"] is False and f1["stat"] == "PHYS" and f1["jammed"] is False
    assert f1["save_result"] is not None and f1["save_result"]["damage_taken"] == 6
    assert trapped_chest["trapped"] is False and fighter.hp == 19

    # 2nd failure does NOT re-trigger trap, and jams chest
    with patch("src.logic.dungeon_objects.roll", return_value=fail_pick):
        f2 = interact_chest(fighter, trapped_chest, mode="force")
    assert f2["ok"] is False and f2["jammed"] is True and f2["save_result"] is None
    assert interact_chest(fighter, trapped_chest, mode="pick")["reason"] == "broken"


# ─── 3. SHRINES & TEMP DELVE BUFFS ─────────────────────────────────────────────

def test_shrines_rules_engine_buffs_roundtrip_and_clear_conditions(tmp_path):
    assert len(SHRINE_TEMPLATES) >= 4
    hero = _hero(hp=10, max_hp=24, ac=15, ment=2, soc=1, abilities=[Ability("Second Wind", RechargeType.SHORT_REST, 1, 0)])
    hero.condition = Condition.BLINDED

    # Full Renewal shrine blessing -> +2 save_bonus, heals 50% (12 HP), cleanses debuff, +15 XP
    shrine_ren = {
        "kind": "shrine",
        "template_id": "renewal",
        "name": "Shrine of Renewal",
        "dc": 10,
        "buffs": {"save_bonus": 2},
        "heal_half": True,
        "restore_charge": False,
        "xp_reward": 15,
        "used": False,
    }
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [12], "modifier": 2, "total": 14, "is_critical": False, "is_fumble": False}):
        sr = interact_shrine(hero, shrine_ren)
    assert sr["ok"] is True and sr["outcome"] == "blessing"
    assert hero.hp == 22 and hero.condition == Condition.NORMAL
    assert hero.temp_buffs["save_bonus"] == 2
    assert interact_shrine(hero, shrine_ren)["reason"] == "used"

    # Non-fumble failure grants minor blessing (+1)
    shrine_val = {
        "kind": "shrine",
        "template_id": "valor",
        "name": "Shrine of Valor",
        "dc": 15,
        "buffs": {"attack_bonus": 2},
        "heal_half": False,
        "restore_charge": False,
        "xp_reward": 15,
        "used": False,
    }
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [5], "modifier": 2, "total": 7, "is_critical": False, "is_fumble": False}):
        sr_min = interact_shrine(hero, shrine_val)
    assert sr_min["ok"] is True and sr_min["outcome"] == "minor_blessing"
    assert hero.temp_buffs["attack_bonus"] == 1

    # Verify Clarity shrine restores +1 ability charge
    clarity_hero = _hero(ment=3, abilities=[Ability("Second Wind", RechargeType.SHORT_REST, 1, 0)])
    clarity_shrine = {
        "kind": "shrine",
        "template_id": "clarity",
        "name": "Shrine of Clarity",
        "dc": 10,
        "buffs": {"save_bonus": 2},
        "heal_half": False,
        "restore_charge": True,
        "xp_reward": 15,
        "used": False,
    }
    with patch("src.logic.dungeon_objects.roll", return_value={"rolls": [12], "modifier": 3, "total": 15, "is_critical": False, "is_fumble": False}):
        cl_res = interact_shrine(clarity_hero, clarity_shrine)
    assert cl_res["ok"] and clarity_hero.abilities[0].current_uses == 1
    assert clarity_hero.temp_buffs["save_bonus"] == 2

    # Nat 1 fumble triggers psychic backlash (MENT save)
    shrine_back = {
        "kind": "shrine",
        "template_id": "clarity",
        "name": "Shrine of Clarity",
        "dc": 10,
        "buffs": {"save_bonus": 2},
        "heal_half": False,
        "restore_charge": True,
        "xp_reward": 15,
        "used": False,
    }
    with patch("src.logic.dungeon_objects.roll", side_effect=[
        {"rolls": [1], "modifier": 2, "total": 3, "is_critical": False, "is_fumble": True},
        {"rolls": [3], "modifier": 0, "total": 3, "is_critical": False, "is_fumble": False},
    ]), patch("src.logic.rules_engine.roll", return_value={"rolls": [3], "modifier": 2, "total": 5, "is_critical": False, "is_fumble": False}):
        sr_bk = interact_shrine(hero, shrine_back)
    assert sr_bk["ok"] is False and sr_bk["outcome"] == "backlash"
    assert hero.hp == 19

    # Verify RulesEngine integrates temp_buffs across Attack, Spell, Defense AC, and Saving Throws
    hero.temp_buffs = {"attack_bonus": 2, "ac_bonus": 2, "save_bonus": 2}
    assert "+2 ATK/MAG" in format_temp_buffs(hero) and "+2 AC" in format_temp_buffs(hero)
    target = Character("e1", "Goblin", "Minion", hp=30, max_hp=30, ac=15, stats={Stat.PHYS: 1}, zone=Zone.NEAR)

    # Melee attack: d20=10 + 3 PHYS + 2 temp attack_bonus = 15 (hits AC 15!)
    with patch("src.logic.dice_roller.random.randint", side_effect=[10, 4]):
        atk_res = RulesEngine.resolve_attack(hero, target, attack_type="melee")
    assert atk_res["is_hit"] is True and atk_res["total"] == 15

    # Spell attack: d20=10 + 2 MENT + 2 temp attack_bonus = 14 (hits AC 14!)
    target.ac = 14
    with patch("src.logic.dice_roller.random.randint", side_effect=[10, 4]):
        spl_res = RulesEngine.resolve_spell(hero, target, "Arcane Bolt")
    assert spl_res["is_hit"] is True and spl_res["total"] == 14

    # Enemy attack against buffed hero faces ac + ac_bonus (15 + 2 = 17); d20=15 + 1 PHYS = 16 -> miss!
    with patch("src.logic.dice_roller.random.randint", return_value=15):
        def_res = RulesEngine.resolve_attack(target, hero, attack_type="melee")
    assert def_res["total"] == 16 and def_res["is_hit"] is False

    # Saving throw uses +2 save_bonus (d20=10 + 3 PHYS + 2 save_bonus = 15 vs DC 15 -> pass!)
    with patch("src.logic.dice_roller.random.randint", return_value=10):
        sv_res = RulesEngine.resolve_saving_throw(hero, Stat.PHYS, dc=15, damage=4)
    assert sv_res["total"] == 15 and sv_res["success"] is True

    # DataManager save/load roundtrip preserves temp_buffs & campaign_arc
    save_p = tmp_path / "buff_save.json"
    dm = DataManager(str(save_p))
    dm.save_game([hero], [], global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})
    p_loaded, _, _, _, gs_loaded = dm.load_game()
    assert p_loaded[0].temp_buffs == {"attack_bonus": 2, "ac_bonus": 2, "save_bonus": 2}
    assert gs_loaded["campaign_arc"]["arc_id"] == "shattered_signet"

    # Short Rest keeps temp_buffs; Long Rest and Hub Rescue clear them; Victory clears them
    TimeManager.apply_short_rest(p_loaded, gs_loaded)
    assert p_loaded[0].temp_buffs == {"attack_bonus": 2, "ac_bonus": 2, "save_bonus": 2}
    TimeManager.apply_long_rest(p_loaded, gs_loaded)
    assert p_loaded[0].temp_buffs == {}

    p_loaded[0].temp_buffs = {"attack_bonus": 2}
    apply_hub_rescue(p_loaded, gs_loaded)
    assert p_loaded[0].temp_buffs == {}


# ─── 4. GENERATOR & CRYPT OF EMBERS ───────────────────────────────────────────

def test_dungeon_generator_and_crypt_of_embers_objects_playable():
    for seed in range(40):
        diff = ("easy", "normal", "hard", "deadly")[seed % 4]
        q = DungeonGenerator.generate(
            quest_id=f"gen_obj_{seed}",
            quest_name="Generated Delve",
            difficulty=diff,
            enemy_tags=["goblin", "skeleton"],
            num_nodes=6,
            seed=seed + 100,
        )
        assert DungeonGenerator.verify_playability(q) == []
        ent_node = q["nodes"][q["entrance_node"]]
        assert not ent_node.get("trap")
        assert not ent_node.get("interactables")

    crypt = QuestLoader.load_quest("crypt_of_embers")
    assert crypt is not None
    assert DungeonGenerator.verify_playability(crypt) == []
    names_found = set()
    for node in crypt["nodes"].values():
        if isinstance(node.get("trap"), dict):
            names_found.add(node["trap"]["name"])
        for obj in node.get("interactables") or []:
            if isinstance(obj, dict):
                names_found.add(obj["name"])
    assert {"Ashen Strongbox", "Scorching Floor Vent", "Shrine of Valor"}.issubset(names_found)


# ─── 5. EXPLORATION LOOP INTEGRATION ──────────────────────────────────────────

def test_exploration_loop_traps_chests_shrines_exit_hub_and_puzzle_guard(tmp_path):
    # A. Move trap spot -> disarm; Look reveals trap; Open/Force chest; Pray shrine; EXIT_HUB clears temp_buffs
    save_file = tmp_path / "exp_obj.json"
    dm = DataManager(str(save_file))
    hero = _hero(hp=20, max_hp=20, ment=2, phys=2, gold=40)
    dm.save_game([hero], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})

    quest = {
        "quest_id": "obj_delve",
        "name": "Vault of Relics",
        "difficulty": "normal",
        "entrance_node": "node_01",
        "nodes": {
            "node_01": {
                "node_id": "node_01",
                "name": "Outer Arch",
                "event_type": "safe",
                "visited": True,
                "cleared": True,
                "connected_to": ["node_02"],
            },
            "node_02": {
                "node_id": "node_02",
                "name": "Relic Chamber",
                "event_type": "safe",
                "visited": False,
                "cleared": True,
                "connected_to": ["node_01"],
                "trap": {
                    "name": "Poisoned Dart Wall",
                    "save_stat": "PHYS",
                    "detect_dc": 10,
                    "disarm_dc": 10,
                    "save_dc": 12,
                    "damage_dice": "1d4+1",
                    "xp_reward": 20,
                    "gold_reward": 5,
                    "detected": False,
                    "disarmed": False,
                    "triggered": False,
                },
                "interactables": [
                    {
                        "kind": "chest",
                        "name": "Ironbound Coffer",
                        "lock_dc": 10,
                        "force_dc": 10,
                        "trapped": False,
                        "loot_gold": 25,
                        "loot_items": ["Greater Healing Potion"],
                        "xp_reward": 20,
                        "attempts": 0,
                        "opened": False,
                        "broken": False,
                    },
                    {
                        "kind": "shrine",
                        "template_id": "aegis",
                        "name": "Shrine of Aegis",
                        "dc": 10,
                        "buffs": {"ac_bonus": 2},
                        "heal_half": False,
                        "restore_charge": False,
                        "summary": "+2 AC for this delve",
                        "xp_reward": 15,
                        "used": False,
                    },
                ],
            },
        },
    }
    mock_llm = MagicMock()
    mock_llm.narrate_room_entry.return_value = "Torchlight flickers over relics."
    mock_llm.narrate_exploration_look.return_value = "You spot scorch marks near the door."

    # Also check offline puzzle guard: room without objects still routes 'pry open grate' -> PUZZLE_ATTEMPT
    puzzle_only = {"event_type": "puzzle", "cleared": False}
    assert classify_exploration_intent_in_context("pry open grate", puzzle_only)["type"] == "PUZZLE_ATTEMPT"
    assert classify_exploration_intent_smart("pry open grate", puzzle_only, settings={"exploration": {"smart_exploration_router": False}})["type"] == "PUZZLE_ATTEMPT"

    cmds = iter(["1", "disarm", "open", "pray", "1", "hub"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest), \
         patch("src.logic.dungeon_objects.roll", return_value={"rolls": [15], "modifier": 2, "total": 17, "is_critical": False, "is_fumble": False}), \
         patch("builtins.input", side_effect=lambda *a: next(cmds)):
        res = start_exploration_loop(str(save_file), quest_id="obj_delve")
    assert res == "HUB"
    p_after, _, _, _, gs_after = dm.load_game()
    assert gs_after["current_phase"] == "HUB"
    assert p_after[0].gold == 40 + 5 + 25  # Disarm +5g + Chest +25g
    assert "Greater Healing Potion" in p_after[0].inventory
    assert p_after[0].temp_buffs == {}  # Cleared cleanly on EXIT_HUB!

    # B. LOOK reveals undetected trap + fatal entry trap triggers Last Stand failure -> "DEFEAT"
    save_fatal = tmp_path / "fatal_trap.json"
    dm_f = DataManager(str(save_fatal))
    fragile = _hero(hp=4, max_hp=20, phys=0, ment=0, gold=60)
    dm_f.save_game([fragile], [], story_memory=deque(maxlen=20), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False})

    quest_fatal = {
        "quest_id": "fatal_delve",
        "name": "Doom Vault",
        "difficulty": "normal",
        "entrance_node": "n1",
        "nodes": {
            "n1": {
                "node_id": "n1",
                "name": "Entry",
                "event_type": "safe",
                "visited": True,
                "cleared": True,
                "connected_to": ["n2"],
                "trap": {
                    "name": "Hidden Glyph",
                    "save_stat": "MENT",
                    "detect_dc": 15,
                    "disarm_dc": 12,
                    "save_dc": 12,
                    "damage_dice": "1d4",
                    "detected": False,
                    "disarmed": False,
                    "triggered": False,
                },
            },
            "n2": {
                "node_id": "n2",
                "name": "Crushing Pit",
                "event_type": "safe",
                "visited": False,
                "cleared": True,
                "connected_to": ["n1"],
                "trap": {
                    "name": "Falling Slab",
                    "save_stat": "PHYS",
                    "detect_dc": 18,
                    "disarm_dc": 15,
                    "save_dc": 18,
                    "damage_dice": "2d6+4",
                    "detected": False,
                    "disarmed": False,
                    "triggered": False,
                },
            },
        },
    }
    cmds_f = iter(["look", "1"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.load_quest", return_value=quest_fatal), \
         patch("src.logic.dungeon_objects.roll", side_effect=[
             {"rolls": [2], "modifier": 0, "total": 2, "is_critical": False, "is_fumble": False},   # Miss spot
             {"rolls": [4, 4], "modifier": 4, "total": 12, "is_critical": False, "is_fumble": False}, # 12 dmg
         ]), \
         patch("src.logic.rules_engine.roll", side_effect=[
             {"rolls": [2], "modifier": 0, "total": 2, "is_critical": False, "is_fumble": False},   # Fail PHYS save
             {"rolls": [2], "modifier": 0, "total": 2, "is_critical": False, "is_fumble": False},   # Fail Last Stand
         ]), \
         patch("builtins.input", side_effect=lambda *a: next(cmds_f)):
        res_f = start_exploration_loop(str(save_fatal), quest_id="fatal_delve")
    assert res_f == "DEFEAT"
    saved_qf = dm_f.load_quest_state("fatal_delve")
    assert saved_qf["nodes"]["n1"]["trap"]["detected"] is True  # LOOK revealed n1 trap


# ─── 6. CAMPAIGN CHAINS, HUB NPCS, TOON & ROUTER ──────────────────────────────

def test_campaign_chain_three_stages_npcs_toon_and_hub_integration(tmp_path):
    # Legacy migration
    legacy_gs = {"time": {"day": 1, "hour": 8, "phase": "Morning"}}
    arc = ensure_campaign_arc(legacy_gs)
    assert arc["current_stage"] == 0 and arc["completed"] is False
    assert is_campaign_quest("arc_ch1_outpost") and not is_campaign_quest("random_q")

    hero = _hero(gold=50)
    assert len(CAMPAIGN_CHAPTERS) == 3

    # Stage 1 -> Stage 2 -> Stage 3 Finale (+200 XP, +150g, Champion of the Guild)
    a1 = advance_campaign_arc(legacy_gs, "arc_ch1_outpost", player=hero)
    assert a1["advanced"] and not a1["arc_completed"]
    assert get_active_campaign_chapter(legacy_gs)["quest_id"] == "arc_ch2_foundry"

    a2 = advance_campaign_arc(legacy_gs, "arc_ch2_foundry", player=hero)
    assert a2["advanced"] and get_active_campaign_chapter(legacy_gs)["quest_id"] == "arc_ch3_sanctum"

    a3 = advance_campaign_arc(legacy_gs, "arc_ch3_sanctum", player=hero)
    assert a3["advanced"] and a3["arc_completed"]
    assert a3["finale_xp"] == CAMPAIGN_FINALE_XP and a3["finale_gold"] == CAMPAIGN_FINALE_GOLD
    assert a3["title_granted"] == CAMPAIGN_FINALE_TITLE
    assert CAMPAIGN_FINALE_TITLE in hero.title
    assert hero.gold == 50 + CAMPAIGN_FINALE_GOLD
    assert get_active_campaign_chapter(legacy_gs) is None

    # NPC matching & tracking
    assert len(HUB_NPCS) == 3
    assert match_npc("1")["id"] == "guildmaster"
    assert match_npc("lyra")["id"] == "archivist"
    assert match_npc("Bram")["id"] == "quartermaster"
    assert match_npc("archivist")["id"] == "archivist"
    record_npc_met(legacy_gs, "guildmaster")
    assert "guildmaster" in legacy_gs["campaign_arc"]["npc_met"]

    # Exploration Router regexes for INTERACT & TALK
    assert classify_exploration_intent("disarm the trap")["type"] == "INTERACT"
    talk_varek = classify_exploration_intent("talk to Guildmaster Varek")
    assert talk_varek["type"] == "TALK" and match_npc(talk_varek["raw_target"])["id"] == "guildmaster"
    assert classify_exploration_intent("guildmaster") == {"type": "TALK", "raw_target": "guildmaster"}
    assert classify_exploration_intent("ask Lyra")["type"] == "TALK"

    # TOONConverter room objects + NPC context
    node_with_objs = {
        "name": "Sunless Vault",
        "event_type": "safe",
        "cleared": True,
        "connected_to": [],
        "trap": {"name": "Dart Wall", "detected": True, "disarmed": False, "triggered": False},
        "interactables": [
            {"kind": "chest", "name": "Coffer", "opened": False, "broken": False},
            {"kind": "shrine", "name": "Altar", "used": False},
        ],
    }
    room_toon = TOONConverter.convert_room(node_with_objs)
    assert "objects: [trap:Dart Wall|chest:Coffer|shrine:Altar]" in room_toon

    fresh_gs = {"campaign_arc": {"arc_id": "shattered_signet", "arc_name": "The Shattered Signet Conspiracy", "current_stage": 0, "completed_stages": [], "completed": False, "npc_met": []}}
    npc_toon = TOONConverter.convert_npc_context(hero, HUB_NPCS[0], global_state=fresh_gs, active_chapter=CAMPAIGN_CHAPTERS[0])
    assert "campaign{arc,stage,total,active_quest,completed}:" in npc_toon
    assert "Ch. I: The Whispering Outpost" in npc_toon

    # _run_hub_npc_talk follow-up Q&A -> START_CAMPAIGN (Varek) & OPEN_SHOP (Bram)
    save_hub = tmp_path / "hub_npc.json"
    dm = DataManager(str(save_hub))
    dm.save_game([hero], [], story_memory=deque(["[QUINT] Cleared the Smuggler Mine"], maxlen=20), global_state=fresh_gs)
    mock_llm = MagicMock()
    mock_llm.narrate_npc_dialogue.return_value = "Varek eyes the shattered bronze seal on his map."

    inputs_varek = iter(["1", "What happened to the scouts?", "start"])
    with patch("builtins.input", side_effect=lambda *a: next(inputs_varek)):
        res_v = _run_hub_npc_talk(hero, "", dm, mock_llm, [hero], [], deque(), deque(), fresh_gs, "Lore")
    assert res_v == "START_CAMPAIGN"
    assert "guildmaster" in fresh_gs["campaign_arc"]["npc_met"]
    assert mock_llm.narrate_npc_dialogue.call_count == 2

    inputs_bram = iter(["shop"])
    with patch("builtins.input", side_effect=lambda *a: next(inputs_bram)):
        res_b = _run_hub_npc_talk(hero, "bram", dm, mock_llm, [hero], [], deque(), deque(), fresh_gs, "Lore")
    assert res_b == "OPEN_SHOP"

    # Hub Loop: talking to Varek -> 'start' launches Ch.1 Campaign quest & Victory advances stage to 1!
    save_camp = tmp_path / "hub_camp.json"
    dm_c = DataManager(str(save_camp))
    hero_c = _hero(gold=20)
    hero_c.temp_buffs = {"attack_bonus": 2, "ac_bonus": 2}
    dm_c.save_game(
        [hero_c],
        [],
        story_memory=deque(maxlen=20),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "current_phase": "HUB"},
    )
    mock_llm.narrate_hub_welcome.return_value = "Welcome."
    mock_llm.generate_quest_map.return_value = {
        "quest_id": "arc_ch1_outpost",
        "name": "Ch. I: The Whispering Outpost",
        "difficulty": "easy",
        "entrance_node": "n1",
        "nodes": {"n1": {"node_id": "n1", "name": "Entry", "event_type": "safe", "visited": True, "cleared": True, "connected_to": []}},
    }

    hub_inputs = iter(["guildmaster", "start", "quit"])
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None), \
         patch("src.engine.game_loop.start_exploration_loop", return_value="VICTORY"), \
         patch("builtins.input", side_effect=lambda *a: next(hub_inputs)):
        res_h = start_hub_loop(str(save_camp))
    assert res_h == "EXIT"
    p_fin, _, _, sm_fin, gs_fin = dm_c.load_game()
    assert gs_fin["campaign_arc"]["current_stage"] == 1
    assert "arc_ch1_outpost" in gs_fin["campaign_arc"]["completed_stages"]
    assert any("[CAMPAIGN]" in beat for beat in sm_fin)
    assert p_fin[0].temp_buffs == {}


# ─── 7. FORCE_COLOR=1 ANSI BOX ALIGNMENT ──────────────────────────────────────

def test_force_color_ansi_panel_widths_across_new_ui_components(capsys, monkeypatch):
    monkeypatch.setenv("FORCE_COLOR", "1")
    hero = _hero(hp=18, max_hp=24, ac=16, gold=120)
    hero.title = CAMPAIGN_FINALE_TITLE
    hero.temp_buffs = {"attack_bonus": 2, "ac_bonus": 2, "save_bonus": 2}
    enemy = Character("e1", "Ash Guard", "Warrior", hp=15, max_hp=15, ac=12, stats={Stat.PHYS: 2}, zone=Zone.NEAR)
    gs = {
        "time": {"day": 2, "hour": 14, "phase": "Afternoon"},
        "campaign_arc": {
            "arc_id": "shattered_signet",
            "arc_name": "The Shattered Signet Conspiracy",
            "current_stage": 1,
            "completed_stages": ["arc_ch1_outpost"],
            "completed": False,
            "npc_met": ["guildmaster"],
        },
    }
    node = {
        "name": "Cinder Hall",
        "event_type": "safe",
        "visited": True,
        "cleared": True,
        "connected_to": ["n2"],
        "trap": {"name": "Poisoned Dart Wall", "detect_dc": 12, "disarm_dc": 12, "save_stat": "PHYS", "save_dc": 12, "detected": True, "disarmed": False, "triggered": False},
        "interactables": [
            {"kind": "chest", "name": "Ironbound Coffer", "lock_dc": 12, "force_dc": 12, "opened": False, "broken": False},
            {"kind": "shrine", "name": "Shrine of Valor", "summary": "+2 Attack & Spell Hit/Dmg", "used": False},
        ],
    }
    qdata = {"short_rests_remaining": 2, "nodes": {"n2": {"name": "Sanctum", "visited": False, "cleared": False, "event_type": "boss"}}}

    capsys.readouterr()
    render_hub_dashboard([hero], gs, available_quests=[{"id": "sample_dungeon", "name": "Smuggler Mine"}])
    render_exploration_dashboard([hero], node, gs, "The Crypt of Embers", quest_data=qdata)
    render_dashboard([hero], [enemy])
    render_trap_banner(hero, node["trap"], {"event": "spotted", "total": 16, "dc": 12})
    render_trap_banner(hero, node["trap"], {"event": "triggered", "save_result": {"success": False, "stat": "PHYS", "total": 7, "dc": 12, "damage_taken": 5, "condition_applied": "PRONE"}})
    render_object_result_banner("🧰 IRONBOUND COFFER OPENED", ["Loot: Healing Potion", "+30g · +30 XP"], tone="gold")
    render_campaign_arc_banner(gs["campaign_arc"], {"advanced": True, "arc_completed": False, "next_chapter": CAMPAIGN_CHAPTERS[1]})
    render_campaign_arc_banner(gs["campaign_arc"], {"advanced": True, "arc_completed": True, "finale_xp": 200, "finale_gold": 150, "title_granted": CAMPAIGN_FINALE_TITLE})
    render_help("hub")
    render_help("exploration")
    render_help("combat")

    out = capsys.readouterr().out
    _assert_uniform_panel_widths(out)
