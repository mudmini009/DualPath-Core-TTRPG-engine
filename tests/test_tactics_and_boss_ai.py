"""Tests for Tactical Defense (DEFEND/DODGE), TacticianAgent TOON Boss AI, Telegraphs, Interrupts & Phase-2 Enrage."""
import io
from collections import deque
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

from src.agents.tactician_agent import TacticianAgent
from src.engine.game_loop import start_combat_loop
from src.logic.enemy_ai import EnemyAI
from src.logic.rules_engine import RulesEngine
from src.logic.tactics import (
    DEFEND_AC_BONUS,
    apply_defend_stance,
    can_boss_telegraph,
    check_and_trigger_enrage,
    clear_defend_stance,
    is_defending,
    is_enraged,
    resolve_boss_telegraph_unleash,
    try_interrupt_telegraph,
    validate_boss_plan,
)
from src.models.character import Character, Condition, Stat, Zone
from src.models.toon_converter import TOONConverter
from src.router.creative_handler import handle_creative_intent
from src.router.intents import execute_fixed_action
from src.router.local_intent import local_combat_first_pass, offline_combat_fallback
from src.services.data_manager import DataManager
from src.ui.banners import render_boss_enrage_banner, render_boss_interrupt_banner, render_boss_telegraph_banner
from src.ui.codex_ui import render_help
from src.ui.dashboard import render_dashboard
from src.ui.theme import visible_len


def _hero(hp: int = 24, max_hp: int = 24, ac: int = 14, zone: Zone = Zone.NEAR) -> Character:
    return Character(
        id="player1",
        name="Alden",
        role="Fighter",
        hp=hp,
        max_hp=max_hp,
        ac=ac,
        stats={Stat.PHYS: 3, Stat.MENT: 1, Stat.SOC: 0},
        zone=zone,
        inventory=["Longsword", "Smoke Bomb", "Healing Potion"],
    )


def _boss(hp: int = 40, max_hp: int = 40, zone: Zone = Zone.NEAR, name: str = "Cinderbound Warlord") -> Character:
    return Character(
        id="e1",
        name=name,
        role="Boss",
        hp=hp,
        max_hp=max_hp,
        ac=13,
        stats={Stat.PHYS: 3, Stat.MENT: 2, Stat.SOC: 1},
        zone=zone,
        inventory=["Warlord Crest"],
    )


def test_defend_routing_ac_bonus_and_save_advantage():
    toon = TOONConverter.convert([_hero()], [_boss()])
    # Pass-1 zero-token routing for DEFEND & MOVE+DEFEND
    assert local_combat_first_pass("defend", toon) == {"type": "FIXED", "command": "DEFEND"}
    assert local_combat_first_pass("raise my shield", toon) == {"type": "FIXED", "command": "DEFEND"}
    assert local_combat_first_pass("dodge", toon) == {"type": "FIXED", "command": "DEFEND"}
    assert local_combat_first_pass("move FAR and defend", toon) == {
        "type": "FIXED_COMBO",
        "move_target": "FAR",
        "action_order": ["MOVE", "DEFEND"],
    }
    assert local_combat_first_pass("step back to MID and brace", toon) == {
        "type": "FIXED_COMBO",
        "move_target": "MID",
        "action_order": ["MOVE", "DEFEND"],
    }
    # Anti-false-positive: attacking an enemy named "Ash Guard" must stay ATTACK!
    guard_toon = TOONConverter.convert([_hero()], [Character("e1", "Ash Guard", "Brute", 20, 20, 12, {Stat.PHYS: 2})])
    assert local_combat_first_pass("attack the ash guard", guard_toon)["command"] == "ATTACK"
    assert offline_combat_fallback("hunker down", toon) == {"type": "FIXED", "command": "DEFEND"}

    # Mechanical effect: +4 AC against attack & 2d20 keep-higher Advantage on next Save
    hero = _hero(ac=14)
    foe = _boss()
    ok, _ = execute_fixed_action("DEFEND", {"command": "DEFEND"}, hero, [foe], lambda *a: None)
    assert ok is True and hero.has_acted is True and is_defending(hero) is True
    assert hero.temp_buffs["defend_ac_bonus"] == DEFEND_AC_BONUS

    # Attack roll 12 + 3 = 15 would hit AC 14, but misses defended AC 18!
    with patch("src.logic.dice_roller.random.randint", return_value=12):
        atk = RulesEngine.resolve_attack(foe, hero)
    assert atk["is_hit"] is False and hero.hp == 24

    # Saving Throw rolls 2d20 (4 vs 15), keeps 15 -> succeeds DC 14 with half damage!
    with patch("src.logic.dice_roller.random.randint", side_effect=[4, 15]):
        sv = RulesEngine.resolve_saving_throw(hero, Stat.PHYS, dc=14, damage=10, half_on_save=True, on_fail_condition=Condition.PRONE)
    assert sv["success"] is True and sv["used_defend_advantage"] is True
    assert sv["damage_taken"] == 5 and hero.condition == Condition.NORMAL
    assert "defend_save_adv" not in hero.temp_buffs

    # Next turn clear removes remaining defend_ac_bonus
    assert clear_defend_stance(hero) is True
    assert is_defending(hero) is False


def test_boss_telegraph_guardrails_dodge_and_enrage():
    hero = _hero(zone=Zone.FAR)
    boss = _boss(hp=40, max_hp=40, zone=Zone.NEAR)

    # Round 1 cannot telegraph yet (prevents instant Round 1 charge spam)
    assert can_boss_telegraph(boss, round_number=1) is False
    p_r1 = validate_boss_plan({"decision": "TELEGRAPH", "move_name": "Apocalypse", "target_zone": "FAR"}, boss, [hero], round_number=1)
    assert p_r1["decision"] == "ATTACK"

    # Round 2 allows telegraph, strictly clamping illegal LLM fields (bad zone/stat/condition/DC!)
    p_r2 = validate_boss_plan(
        {
            "decision": "TELEGRAPH",
            "move_name": "Cinder Cataclysm of Doom and Infinite Flame",
            "target_zone": "ORBIT",
            "save_stat": "LUCK",
            "condition": "DEAD",
            "dc": 99,
            "damage_dice": "20d20",
            "cue": "Flames gather across FAR!",
        },
        boss,
        [hero],
        round_number=2,
    )
    assert p_r2["decision"] == "TELEGRAPH"
    tele = p_r2["telegraph"]
    assert tele["target_zone"] == "FAR"  # defaulted to living hero's zone
    assert tele["save_stat"] in ("PHYS", "MENT", "SOC")
    assert tele["condition"] in ("PRONE", "BLINDED", "RESTRAINED")
    assert tele["dc"] == 13 and tele["damage_dice"] == "2d6"
    assert len(tele["move_name"]) <= 28

    # Turn N: Boss charges telegraph on FAR
    logs_charge = EnemyAI.take_single_turn(boss, [hero], round_number=2, tactician_plan=p_r2["telegraph"] | {"decision": "TELEGRAPH"}, telegraph_mode=True)
    assert any("[TELEGRAPH]" in lg for lg in logs_charge)
    assert isinstance(boss.telegraph, dict) and boss.telegraph["target_zone"] == "FAR"

    # Hero moves out of FAR -> MID -> Boss unleashes on FAR for 0 damage!
    hero.zone = Zone.MID
    logs_unleash = EnemyAI.take_single_turn(boss, [hero], round_number=3, telegraph_mode=True)
    assert any("[DODGED TELEGRAPH]" in lg for lg in logs_unleash)
    assert hero.hp == 24 and boss.telegraph is None

    # Cooldown prevents immediate Round 4 telegraph (last_telegraph_round == 3)
    assert can_boss_telegraph(boss, round_number=4) is False

    # Dropping Boss <= 50% HP triggers Phase-2 Enrage ONCE, shakes off PRONE, unlocks telegraph (+2 atk, 2d8 / DC 14)
    boss.condition = Condition.PRONE
    boss.take_damage(20)  # 40 -> 20 (50%)
    enr = check_and_trigger_enrage(boss)
    assert enr is not None and enr["triggered"] is True and enr["cleared_condition"] == "PRONE"
    assert is_enraged(boss) is True and boss.condition == Condition.NORMAL
    assert boss.temp_buffs["attack_bonus"] == 2
    assert can_boss_telegraph(boss, round_number=4) is True  # enrage unlocks immediate telegraph
    assert check_and_trigger_enrage(boss) is None  # never triggers twice

    # Phase 2 telegraph upgrades to 2d8 / DC 14 and strikes hero staying in MID
    p_enr = validate_boss_plan({"decision": "TELEGRAPH", "move_name": "Inferno Nova", "target_zone": "MID", "save_stat": "PHYS", "condition": "PRONE"}, boss, [hero], round_number=4)
    assert p_enr["telegraph"]["dc"] == 14 and p_enr["telegraph"]["damage_dice"] == "2d8"
    boss.telegraph = p_enr["telegraph"]
    with patch("src.logic.tactics.roll", return_value={"rolls": [5, 5], "modifier": 0, "total": 10, "is_critical": False, "is_fumble": False}), \
         patch("src.logic.dice_roller.random.randint", return_value=2):
        u_res = resolve_boss_telegraph_unleash(boss, [hero], round_number=5)
    assert u_res["evaded_all"] is False and hero.hp < 24 and hero.condition == Condition.PRONE


def test_telegraph_interrupts_crit_smoke_bomb_and_creative_stunt():
    # 1. Critical Hit interrupts active Boss telegraph
    hero = _hero(zone=Zone.NEAR)
    boss = _boss(zone=Zone.NEAR)
    boss.telegraph = {"move_name": "Necrotic Wave", "target_zone": "NEAR", "save_stat": "MENT", "dc": 13, "damage_dice": "2d6", "condition": "BLINDED"}
    with patch("src.logic.dice_roller.random.randint", side_effect=[20, 4, 4]):
        res = RulesEngine.resolve_attack(hero, boss)
    assert res["is_crit"] is True and res["telegraph_interrupted"] is not None
    assert boss.telegraph is None

    # 2. Smoke Bomb blinding interrupts active Boss telegraph
    hero2 = _hero(zone=Zone.NEAR)
    boss2 = _boss(zone=Zone.NEAR)
    boss2.telegraph = {"move_name": "Cinder Nova", "target_zone": "NEAR", "save_stat": "PHYS", "dc": 13, "damage_dice": "2d6", "condition": "PRONE"}
    ok, log = execute_fixed_action("USE", {"item_name": "Smoke Bomb", "target": "e1"}, hero2, [boss2], lambda *a: None)
    assert ok is True and boss2.condition == Condition.BLINDED and boss2.telegraph is None
    assert "Interrupted" in (log or "")

    # 3. Path-B Creative interrupt shatters telegraph AND grants Heroic Inspiration!
    hero3 = _hero(zone=Zone.NEAR)
    boss3 = _boss(zone=Zone.NEAR)
    boss3.telegraph = {"move_name": "Vajra Slam", "target_zone": "NEAR", "save_stat": "PHYS", "dc": 13, "damage_dice": "2d6", "condition": "PRONE"}
    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {
        "allowed": True, "reason": "Clever sweep disrupts the windup", "check_stat": "PHYS",
        "dc": 11, "on_success_condition": "PRONE", "on_success_damage": 2, "target_name_guess": "e1",
        "consumed_item": None, "consumed_gold": 0, "inspiration_worthy": True,
    }
    mock_llm.narrate_result.return_value = "You sweep its legs mid-swing!"
    gs = {}
    with patch("src.logic.dice_roller.random.randint", return_value=14), redirect_stdout(io.StringIO()):
        ok_c, log_c = handle_creative_intent(
            {"description": "trip boss to interrupt charge"},
            "I kick its ankle to interrupt the charge",
            hero3, [hero3], [boss3], mock_llm, lambda *a: None, global_state=gs,
        )
    assert ok_c is True and boss3.telegraph is None and hero3.has_inspiration is True
    assert "Interrupted" in (log_c or "")


def test_tactician_agent_toon_persistence_combat_loop_and_ui_widths(tmp_path):
    # 1. TacticianAgent parses 1-line TOON cleanly and falls back safely on error
    ta = TacticianAgent.__new__(TacticianAgent)
    ta.model = MagicMock()
    ta.model.generate_content.return_value = MagicMock(
        text="decision:TELEGRAPH|move_name:Plasma Sweep|target_zone:FAR|save_stat:PHYS|condition:BLINDED|cue:Vents hiss neon crimson!"
    )
    hero = _hero(zone=Zone.FAR)
    boss = _boss(hp=18, max_hp=40, zone=Zone.NEAR, name="Cyber Shogun")
    plan = ta.plan_boss_turn(boss, [hero], [boss], round_number=2, world_lore="Neon cyberpunk city", can_telegraph=True, enraged=True)
    assert plan["decision"] == "TELEGRAPH" and plan["move_name"] == "Plasma Sweep" and plan["target_zone"] == "FAR"

    ta.model.generate_content.side_effect = RuntimeError("API offline")
    assert ta.plan_boss_turn(boss, [hero], [boss], round_number=2) == {}
    assert "Phase 2" in ta.generate_boss_enrage_cry(boss)

    # 2. TOON includes boss_telegraph & defending_heroes ONLY when active + persistence roundtrip preserves telegraph
    apply_defend_stance(hero)
    boss.telegraph = {"move_name": "Plasma Sweep", "target_zone": "FAR", "save_stat": "PHYS", "dc": 14, "damage_dice": "2d8", "condition": "BLINDED"}
    boss.temp_buffs["enraged"] = 1
    toon = TOONConverter.convert([hero], [boss])
    assert "boss_telegraph:" in toon and "Plasma Sweep" in toon and "defending_heroes: player1" in toon

    save_f = tmp_path / "boss_tele.json"
    dm = DataManager(str(save_f))
    dm.save_game([hero], [boss], global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "is_in_combat": True, "current_phase": "COMBAT"})
    lp, le, _, _, _ = dm.load_game()
    assert le[0].telegraph["move_name"] == "Plasma Sweep" and lp[0].temp_buffs["defend_ac_bonus"] == DEFEND_AC_BONUS

    # 3. Combat loop end-to-end: hero drops boss <= 50% -> Enrage banner -> Boss telegraphs -> hero defends & quits -> all panels <= 76 cols
    hero_l = _hero(hp=30, max_hp=30, zone=Zone.NEAR)
    hero_l.stats[Stat.PHYS] = 10
    boss_l = _boss(hp=26, max_hp=40, zone=Zone.NEAR, name="Hollow Regent")
    save_loop = tmp_path / "boss_loop.json"
    dm_l = DataManager(str(save_loop))
    dm_l.save_game([hero_l], [boss_l], story_memory=deque(maxlen=5), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": True, "current_phase": "COMBAT"})
    mock_llm = MagicMock()
    mock_llm.generate_boss_enrage_cry.return_value = "The seals shatter—kneel before the Regent!"
    mock_llm.plan_boss_turn.return_value = {
        "decision": "TELEGRAPH", "move_name": "Necrotic Wave", "target_zone": "NEAR",
        "save_stat": "MENT", "condition": "BLINDED", "cue": "Dark energy coils around NEAR!",
    }
    mock_llm.narrate_combat_round.return_value = "Shadows gather ominously around the Regent."
    cmds = iter(["attack e1", "move MID and defend", "quit"])
    buf = io.StringIO()
    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.logic.dice_roller.random.randint", side_effect=[20, 1, 12, 8, 12, 12]), \
         patch("builtins.input", side_effect=lambda *a: next(cmds)), \
         redirect_stdout(buf):
        res_l = start_combat_loop(str(save_loop))
    assert res_l == "EXIT"
    out_l = buf.getvalue()
    assert "BOSS ENRAGED" in out_l
    assert "CHARGING: Necrotic Wave" in out_l
    assert "raises their guard and braces" in out_l
    assert "[DODGED TELEGRAPH]" in out_l
    # Turn 3 dashboard must NOT leak DEFENDING from Turn 2!
    assert "DEFENDING" not in out_l.split("ROUND 3")[-1]

    # Strict <= 76-col check across worst-case Boss HUD, Enrage Banner, and Combat Help
    worst_hero = Character(
        id="p1", name="Alexandrius the Unbroken", role="Barbarian", level=12, hp=120, max_hp=120,
        ac=22, stats={Stat.PHYS: 5, Stat.MENT: 4, Stat.SOC: 5}, zone=Zone.NEAR,
        condition=Condition.UNCONSCIOUS, has_inspiration=True,
        temp_buffs={"ac_bonus": 2, "defend_ac_bonus": 4, "defend_save_adv": 1},
    )
    worst_boss = Character(
        id="e1", name="Cinderbound Warlord of Ash", role="Boss", hp=20, max_hp=60, ac=16,
        stats={}, zone=Zone.FAR, condition=Condition.RESTRAINED,
        temp_buffs={"enraged": 1},
        telegraph={"move_name": "Cataclysmic Inferno", "target_zone": "NEAR", "save_stat": "PHYS", "dc": 14},
    )
    for fn in (
        lambda: render_dashboard([worst_hero], [worst_boss]),
        lambda: render_boss_enrage_banner(worst_boss, {"cleared_condition": "RESTRAINED"}, "Burn to cinders, mortal!"),
        lambda: render_boss_telegraph_banner(worst_boss, worst_boss.telegraph, hero_zone="NEAR"),
        lambda: render_boss_interrupt_banner({"boss_name": worst_boss.name, "move_name": "Cataclysmic Inferno", "cause": "Critical Hit", "staggered": True}),
        lambda: render_help("combat"),
    ):
        b = io.StringIO()
        with redirect_stdout(b):
            fn()
        for ln in [l for l in b.getvalue().splitlines() if l.startswith(("╭", "│", "├", "╰"))]:
            assert visible_len(ln) <= 76, f"Panel overflow ({visible_len(ln)}): {ln}"


def test_audit_regressions_clear_defend_cooldown_wrong_target_and_skills():
    # 1. P0: clear_defend_stance clears BOTH defend_ac_bonus AND defend_save_adv even when no save rolled
    h = _hero()
    apply_defend_stance(h)
    assert h.temp_buffs["defend_ac_bonus"] == DEFEND_AC_BONUS and h.temp_buffs["defend_save_adv"] == 1
    assert clear_defend_stance(h) is True
    assert "defend_ac_bonus" not in h.temp_buffs and "defend_save_adv" not in h.temp_buffs and is_defending(h) is False

    # 2. P1: offline_combat_fallback respects negation & rejects object phrases ("block the doorway", "guard the prisoner")
    toon = TOONConverter.convert([h], [_boss()])
    assert offline_combat_fallback("don't defend", toon)["type"] == "UNKNOWN"
    assert offline_combat_fallback("do not dodge", toon)["type"] == "UNKNOWN"
    assert local_combat_first_pass("block the doorway", toon) is None
    assert local_combat_first_pass("guard the prisoner", toon) is None

    # 3. P1: Creative stunt tripping minion e2 must NOT interrupt unrelated Boss e1 in FAR
    boss_far = _boss(zone=Zone.FAR)
    boss_far.telegraph = {"move_name": "Dread Wave", "target_zone": "NEAR", "save_stat": "MENT", "dc": 13, "damage_dice": "2d6", "condition": "BLINDED"}
    minion = Character(id="e2", name="Goblin", role="Minion", hp=10, max_hp=10, ac=11, stats={Stat.PHYS: 0}, zone=Zone.NEAR)
    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {
        "allowed": True, "reason": "Tripped minion", "check_stat": "PHYS", "dc": 11,
        "on_success_condition": "PRONE", "on_success_damage": 0, "target_name_guess": "e2",
        "consumed_item": None, "consumed_gold": 0, "inspiration_worthy": False,
    }
    mock_llm.narrate_result.return_value = "Goblin falls flat."
    with patch("src.logic.dice_roller.random.randint", return_value=15), redirect_stdout(io.StringIO()):
        handle_creative_intent(
            {"description": "trip goblin to stop it"},
            "I trip the goblin e2 to stop it",
            h, [h], [boss_far, minion], mock_llm, lambda *a: None, global_state={},
        )
    assert minion.condition == Condition.PRONE
    assert boss_far.telegraph is not None and boss_far.telegraph["move_name"] == "Dread Wave"

    # 4. P2: Interrupted boss cannot immediately re-telegraph next turn; Enrage during Phase-1 charge preserves Phase-2 charge unlock
    boss_cd = _boss(hp=40, max_hp=40, zone=Zone.NEAR)
    EnemyAI.take_single_turn(
        boss_cd, [h], round_number=2,
        tactician_plan={"decision": "TELEGRAPH", "move_name": "Tremor Slam", "target_zone": "NEAR", "save_stat": "PHYS", "condition": "PRONE"},
        telegraph_mode=True,
    )
    assert boss_cd.telegraph is not None
    intr_cd = try_interrupt_telegraph(boss_cd, is_crit=True)
    assert intr_cd is not None and intr_cd["staggered"] is True and boss_cd.condition == Condition.PRONE
    assert can_boss_telegraph(boss_cd, round_number=3) is False  # cooldown respected!

    # Enrage during active Phase-1 charge keeps enrage_telegraph_ready intact after Phase-1 unleashes
    boss_enr = _boss(hp=40, max_hp=40, zone=Zone.NEAR)
    boss_enr.telegraph = {"move_name": "Tremor Slam", "target_zone": "FAR", "save_stat": "PHYS", "dc": 13, "damage_dice": "2d6", "condition": "PRONE"}
    boss_enr.take_damage(22)
    assert check_and_trigger_enrage(boss_enr) is not None
    resolve_boss_telegraph_unleash(boss_enr, [h], round_number=3)
    assert can_boss_telegraph(boss_enr, round_number=4) is True  # Phase-2 signature charge unlocked!

    # 5. P2: Hostile Pray Nat 20 interrupts Boss telegraph and ABILITY branch logs it
    from src.models.character import Ability, RechargeType
    cleric = Character(
        id="p1", name="Mira", role="Cleric", hp=20, max_hp=20, ac=16,
        stats={Stat.PHYS: 1, Stat.MENT: 3, Stat.SOC: 2}, zone=Zone.NEAR,
        abilities=[Ability("Pray", RechargeType.SHORT_REST, 4, 4)],
    )
    boss_p = _boss(zone=Zone.NEAR)
    boss_p.telegraph = {"move_name": "Cinder Cleave", "target_zone": "NEAR", "save_stat": "PHYS", "dc": 13, "damage_dice": "2d6", "condition": "PRONE"}
    with patch("src.logic.dice_roller.random.randint", side_effect=[20, 6]), redirect_stdout(io.StringIO()):
        ok_p, log_p = execute_fixed_action("ABILITY", {"ability_name": "Pray", "target": "e1"}, cleric, [boss_p], lambda *a: None)
    assert ok_p is True and boss_p.telegraph is None and "Interrupted" in (log_p or "")

