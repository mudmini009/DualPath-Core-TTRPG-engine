"""
test_dungeon_generator.py — Pure-Python verification of DungeonGenerator,
difficulty scaling, key-lock solvability, full-split Cartographer protection,
and simulated end-to-end dungeon playability.
"""
import copy
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.chdir(project_root)
sys.path.insert(0, project_root)

from src.logic.dungeon_generator import (
    DIFFICULTY_PROFILES,
    DungeonGenerator,
    get_difficulty_profile,
    normalize_difficulty,
)
from src.logic.enemy_factory import EnemyFactory
from src.models.character import Character, Stat, Zone
from src.services.quest_loader import QuestLoader
from src.agents.quest_cartographer_agent import QuestCartographerAgent


def _simulate_playable_clear(quest_data: dict) -> bool:
    """
    Simulates an actual player walking room-by-room using QuestLoader helpers:
    picks up grants_item on first visit, respects required_item gates,
    uses QuestLoader.resolve_move_target by display name, clears puzzles/combats,
    and confirms QuestLoader.is_quest_complete() becomes True.
    """
    q = copy.deepcopy(quest_data)
    entrance = QuestLoader.get_entrance_node_id(q)
    inventory = []
    visited_order = []

    # Explore reachable graph iteratively via QuestLoader navigation semantics
    for _ in range(len(q["nodes"]) * 4):
        progressed = False
        # Walk BFS over currently unlocked nodes checking resolve_move_target
        seen = {entrance}
        queue = [entrance]
        while queue:
            cur_id = queue.pop(0)
            cur_node = QuestLoader.get_node(q, cur_id)
            if cur_node and not cur_node.get("visited"):
                QuestLoader.mark_visited(q, cur_id)
                visited_order.append(cur_id)
                granted = cur_node.get("grants_item")
                if granted and granted not in inventory:
                    inventory.append(granted)
                if cur_node.get("event_type") in ("combat", "boss", "puzzle") and not cur_node.get("cleared"):
                    QuestLoader.mark_cleared(q, cur_id)
                progressed = True

            for nid in cur_node.get("connected_to", []):
                nxt = QuestLoader.get_node(q, nid)
                if not nxt:
                    continue
                req = nxt.get("required_item")
                if req and req not in inventory:
                    continue
                # Ensure QuestLoader.resolve_move_target resolves by room display name
                resolved = QuestLoader.resolve_move_target(nxt["name"], cur_node, q)
                assert resolved is not None, f"Failed to resolve move from {cur_id} -> {nxt['name']}"
                if resolved not in seen:
                    seen.add(resolved)
                    queue.append(resolved)
        if not progressed:
            break

    return QuestLoader.is_quest_complete(q) and len(visited_order) == len(q["nodes"])


def test_100_random_dungeons_across_all_difficulties_are_playable():
    bestiary_tags = QuestLoader.list_bestiary_tags()
    player = Character(
        id="p1", name="Tester", role="Fighter", hp=20, max_hp=20, ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: -1}, zone=Zone.NEAR, inventory=[],
    )

    for diff in ("easy", "normal", "hard", "deadly"):
        profile = DIFFICULTY_PROFILES[diff]
        for seed in range(25):
            quest = DungeonGenerator.generate(
                quest_id=f"gen_{diff}_{seed}",
                quest_name=f"Delve {diff.title()} #{seed}",
                difficulty=diff,
                enemy_tags=bestiary_tags[:3],
                seed=seed + 1000,
            )
            assert quest["difficulty"] == diff
            assert profile["min_nodes"] <= len(quest["nodes"]) <= profile["max_nodes"]

            # Formal verifier + Cartographer schema verifier must both pass with 0 errors
            errors = DungeonGenerator.verify_playability(quest, require_bidirectional=True)
            assert errors == [], f"{diff} seed={seed} errors: {errors}"
            schema_errors = QuestCartographerAgent._validate_quest_schema(quest, bestiary_tags)
            assert schema_errors == [], f"{diff} seed={seed} schema errors: {schema_errors}"

            # Every enemy node must instantiate cleanly with difficulty scaling
            for node in quest["nodes"].values():
                if node["event_type"] in ("combat", "boss"):
                    enemy = EnemyFactory.create(
                        archetype=node["enemy_archetype"],
                        player=player,
                        enemy_name=node["enemy_name"],
                        attack_flavor=node["enemy_attack_flavor"],
                        difficulty_mult=node["difficulty_mult"],
                        ac_offset=node["ac_offset"],
                    )
                    assert enemy.hp >= 6
                    assert enemy.ac >= 8

            # End-to-end simulated traversal + completion
            assert _simulate_playable_clear(quest) is True


def test_difficulty_scaling_increases_boss_strength():
    player = Character(
        id="p1", name="Hero", role="Fighter", hp=20, max_hp=20, ac=16,
        stats={Stat.PHYS: 3}, zone=Zone.NEAR, inventory=[],
    )
    easy_q = DungeonGenerator.generate("e1", difficulty="easy", seed=42)
    deadly_q = DungeonGenerator.generate("d1", difficulty="deadly", seed=42)

    easy_boss_node = [n for n in easy_q["nodes"].values() if n["event_type"] == "boss"][0]
    deadly_boss_node = [n for n in deadly_q["nodes"].values() if n["event_type"] == "boss"][0]

    easy_boss = EnemyFactory.create(
        easy_boss_node["enemy_archetype"], player,
        difficulty_mult=easy_boss_node["difficulty_mult"], ac_offset=easy_boss_node["ac_offset"],
    )
    deadly_boss = EnemyFactory.create(
        deadly_boss_node["enemy_archetype"], player,
        difficulty_mult=deadly_boss_node["difficulty_mult"], ac_offset=deadly_boss_node["ac_offset"],
    )
    assert deadly_boss.max_hp > easy_boss.max_hp
    assert deadly_boss.ac > easy_boss.ac
    assert normalize_difficulty("Standard") == "normal"
    assert get_difficulty_profile("hard")["hp_mult"] == 1.2


def test_verifier_catches_key_behind_locked_door_and_one_way_traps():
    deadlock_quest = {
        "quest_id": "bad_lock",
        "entrance_node": "node_01",
        "nodes": {
            "node_01": {
                "node_id": "node_01", "name": "Entry", "base_description": "Entry.",
                "connected_to": ["node_02"], "event_type": "safe", "grants_item": None, "required_item": None,
            },
            "node_02": {
                "node_id": "node_02", "name": "Locked Vault", "base_description": "Locked.",
                "connected_to": ["node_01"], "event_type": "boss",
                "enemy_tag": "goblin", "enemy_archetype": "boss",
                "grants_item": "Vault Key", "required_item": "Vault Key",
            },
        },
    }
    errs = DungeonGenerator.verify_playability(deadlock_quest, require_bidirectional=True)
    assert any("Unsolvable" in e for e in errs)

    one_way_quest = copy.deepcopy(deadlock_quest)
    one_way_quest["nodes"]["node_02"]["required_item"] = None
    one_way_quest["nodes"]["node_02"]["connected_to"] = []  # One-way trap!
    errs_oneway = DungeonGenerator.verify_playability(one_way_quest, require_bidirectional=True)
    assert any("one-way" in e for e in errs_oneway)


def test_cartographer_protects_python_skeleton_from_poisoned_llm_flesh():
    summary = {
        "quest_id": "poison_test",
        "name": "Cursed Ruins",
        "description": "Clear the ruins.",
        "difficulty": "hard",
        "enemy_tags": ["skeleton"],
        "num_nodes": 6,
    }
    poisoned_response = (
        "node:node_01|name:Hacked Gate|base_description:Dark archway.|connected_to:[node_99]|event_type:boss|required_item:God Key\n"
        "node:node_02|name:Hall of Bones|base_description:Skulls everywhere.|enemy_name:Bone Sentinel|enemy_archetype:god_mode|enemy_attack_flavor:Bone Slash|puzzle_base_dc:99\n"
    )
    with patch.dict(os.environ, {"GEMINI_API_KEY": "test_dummy_key"}):
        agent = QuestCartographerAgent()
        agent.model = MagicMock()
        agent.model.generate_content.return_value = SimpleNamespace(text=poisoned_response)

        quest = agent.generate_quest_map(summary, "Dark Fantasy", ["skeleton"])
        assert DungeonGenerator.verify_playability(quest, require_bidirectional=True) == []
        assert quest["nodes"]["node_01"]["name"] == "Hacked Gate"
        # Locked Python skeleton fields MUST NOT be poisoned by LLM response
        assert quest["nodes"]["node_01"]["event_type"] == "safe"
        assert "node_99" not in quest["nodes"]["node_01"]["connected_to"]
        assert quest["nodes"]["node_01"]["required_item"] is None

        # Offline fallback if Gemini fails completely
        agent.model.generate_content.side_effect = RuntimeError("Network timeout")
        offline_quest = agent.generate_quest_map(summary, "Dark Fantasy", ["skeleton"])
        assert DungeonGenerator.verify_playability(offline_quest, require_bidirectional=True) == []
