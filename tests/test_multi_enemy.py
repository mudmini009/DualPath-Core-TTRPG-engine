"""Tests for multi-enemy encounters, anti-hallucination short ID routing, and zone-based AoE throwables."""
import pytest
from unittest.mock import patch, MagicMock

from src.models.character import Character, Stat, Zone, Condition
from src.models.toon_converter import TOONConverter
from src.logic.dungeon_generator import DungeonGenerator
from src.logic.enemy_factory import EnemyFactory
from src.logic.combat_manager import InitiativeQueue
from src.logic.rules_engine import RulesEngine
from src.router.intent_router import _parse_valid_enemies_from_toon, _enforce_valid_targets
from src.router.intents import execute_fixed_action, handle_creative_intent


def _make_player(zone=Zone.NEAR, inventory=None):
    return Character(
        id="p1",
        name="Aldric",
        role="Fighter",
        hp=24,
        max_hp=24,
        ac=16,
        stats={Stat.PHYS: 4, Stat.MENT: 1, Stat.SOC: 0},
        zone=zone,
        inventory=list(inventory if inventory is not None else ["Bomb", "Health Potion"]),
    )


def test_dungeon_generator_creates_boss_plus_minions_on_normal_and_hard():
    """Normal/Hard/Deadly bosses and Hard/Deadly combats include valid extra_enemies & zones."""
    player = _make_player()
    for diff in ("normal", "hard", "deadly"):
        quest = DungeonGenerator.generate(
            quest_id=f"pack_{diff}",
            quest_name=f"Pack Vault {diff}",
            description="Test multi-enemy encounters.",
            difficulty=diff,
            enemy_tags=["goblin", "skeleton"],
            seed=7,
        )
        assert DungeonGenerator.verify_playability(quest) == []
        boss_nodes = [n for n in quest["nodes"].values() if n["event_type"] == "boss"]
        assert len(boss_nodes) == 1
        boss_node = boss_nodes[0]
        assert len(boss_node.get("extra_enemies", [])) >= 1

        encounter = EnemyFactory.create_encounter(boss_node, player, quest_data=quest)
        assert len(encounter) >= 2
        assert [e.id for e in encounter] == [f"e{i+1}" for i in range(len(encounter))]
        assert len({e.name for e in encounter}) == len(encounter)


def test_toon_valid_enemy_ids_and_router_anti_hallucination():
    """TOON exports valid_enemy_ids and Router forces targets onto e1/e2 or keeps phantoms for rejection."""
    player = _make_player()
    e1 = EnemyFactory.create("brute", player, enemy_name="Goblin Brute", enemy_index=1, zone=Zone.MID)
    e2 = EnemyFactory.create("minion", player, enemy_name="Goblin Scout", enemy_index=2, zone=Zone.NEAR)
    e3 = EnemyFactory.create("minion", player, enemy_name="Fallen Rat", enemy_index=3, zone=Zone.NEAR)
    e3.condition = Condition.DEAD

    toon = TOONConverter.convert([player], [e1, e2, e3])
    assert "valid_enemy_ids: e1:Goblin Brute|e2:Goblin Scout" in toon
    assert "Fallen Rat" not in toon.split("valid_enemy_ids:")[1]

    valid_map = _parse_valid_enemies_from_toon(toon)
    assert valid_map == {"e1": "Goblin Brute", "e2": "Goblin Scout"}

    # LLM replies with enemy name instead of ID -> coerced to exact short ID
    d_name = _enforce_valid_targets({"type": "FIXED", "command": "ATTACK", "target": "Goblin Scout"}, toon)
    assert d_name["target"] == "e2"

    # LLM replies with ordinal phrase -> coerced to matching e2
    d_ord = _enforce_valid_targets(
        {"type": "FIXED", "command": "ATTACK", "target": "goblin 2"},
        toon,
        user_input="attack goblin 2",
    )
    assert d_ord["target"] == "e2"

    # LLM replies with un-listed creature ("dragon") -> NOT silently rewritten to e1!
    d_phantom = _enforce_valid_targets(
        {"type": "FIXED", "command": "ATTACK", "target": "dragon"},
        toon,
        user_input="I attack the dragon",
    )
    assert d_phantom["target"] == "dragon"

    # Python engine rejects phantom target cleanly instead of hitting Goblin Brute
    ok, msg = execute_fixed_action("ATTACK", d_phantom, player, [e1, e2], lambda *a: None)
    assert ok is False
    assert "does not exist" in msg
    assert e1.hp == e1.max_hp


def test_multi_enemy_melee_zone_targeting_and_initiative_queue():
    """Player attacks specific targets by ID/ordinal; InitiativeQueue skips dead minions cleanly."""
    player = _make_player(zone=Zone.NEAR)
    e1 = EnemyFactory.create("minion", player, enemy_name="Ash Goblin", enemy_index=1, zone=Zone.FAR)
    e2 = EnemyFactory.create("minion", player, enemy_name="Ash Goblin 2", enemy_index=2, zone=Zone.NEAR)

    # Melee attack vs FAR e1 preserves turn (no wasted action); NEAR e2 succeeds
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [18], "total": 22, "is_critical": False}):
        ok_far, msg_far = execute_fixed_action(
            "ATTACK", {"command": "ATTACK", "target": "e1", "attack_type": "melee"}, player, [e1, e2], lambda *a: None
        )
        assert ok_far is False
        assert player.has_acted is False
        assert "out of melee range" in msg_far.lower()
        assert e1.hp == e1.max_hp

        # Auto-advances 1 zone when attacking adjacent MID enemy
        e_mid = EnemyFactory.create("minion", player, enemy_name="Mid Goblin", enemy_index=3, zone=Zone.MID)
        ok_mid, _ = execute_fixed_action(
            "ATTACK", {"command": "ATTACK", "target": "e3", "attack_type": "melee"}, player, [e1, e2, e_mid], lambda *a: None
        )
        assert ok_mid is True and player.zone == Zone.MID and player.has_moved is True

        player.zone = Zone.NEAR
        player.reset_turn()
        ok_near, _ = execute_fixed_action(
            "ATTACK", {"command": "ATTACK", "target": "goblin 2", "attack_type": "melee"}, player, [e1, e2], lambda *a: None
        )
        assert ok_near is True
        assert e2.hp < e2.max_hp

    # InitiativeQueue team victory detection with EnemyFactory roles
    q = InitiativeQueue([player], [e1, e2])
    assert q.is_combat_over() is False
    e1.condition = Condition.DEAD
    e2.condition = Condition.DEAD
    q.advance_turn()
    assert q.is_combat_over() is True


def test_throwable_bomb_zone_aoe_and_creative_id_targeting():
    """Explosive USE (A-19 style) hits all living enemies in the targeted zone; Path B honors IDs."""
    player = _make_player(zone=Zone.NEAR, inventory=["Bomb", "Oil Flask"])
    e1 = EnemyFactory.create("minion", player, enemy_name="Goblin Scout", enemy_index=1, zone=Zone.MID)
    e2 = EnemyFactory.create("minion", player, enemy_name="Goblin Flanker", enemy_index=2, zone=Zone.MID)
    e3 = EnemyFactory.create("boss", player, enemy_name="Goblin Overlord", enemy_index=3, zone=Zone.FAR)

    with patch("src.services.llm_service.LLMService.categorize_item", return_value={"is_consumable": True, "effect_type": "DAMAGE"}):
        ok, msg = execute_fixed_action(
            "USE",
            {"type": "FIXED", "command": "USE", "item_name": "Bomb", "target": "e2"},
            player,
            [e1, e2, e3],
            lambda *a: None,
        )
    assert ok is True
    assert "MID zone" in msg
    assert e1.hp == 0 and e1.condition in (Condition.DEAD, Condition.UNCONSCIOUS)
    assert e2.hp == 0 and e2.condition in (Condition.DEAD, Condition.UNCONSCIOUS)
    assert e3.hp == e3.max_hp  # FAR overlord untouched by MID blast
    assert "Bomb" not in player.inventory

    # Path B targeting via short ID (`target_name_guess: "e3"`)
    mock_llm = MagicMock()
    mock_llm.get_creative_judgment.return_value = {
        "allowed": True,
        "reason": "Oil blinds the boss",
        "check_stat": "PHYS",
        "dc": 10,
        "on_success_condition": "BLINDED",
        "target_name_guess": "e3",
        "consumed_item": "Oil Flask",
    }
    mock_llm.narrate_result.return_value = "Burning oil splatters into the Overlord's eyes!"
    with patch("src.logic.rules_engine.roll", return_value={"rolls": [15], "total": 19, "is_critical": False}):
        ok_b, _ = handle_creative_intent(
            {"type": "CREATIVE", "description": "throw oil at e3"},
            "I throw oil at e3",
            player,
            [player],
            [e1, e2, e3],
            mock_llm,
            lambda *a: None,
        )
    assert ok_b is True
    assert e3.condition == Condition.BLINDED
    assert "Oil Flask" not in player.inventory
