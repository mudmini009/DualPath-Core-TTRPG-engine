"""
test_memory_and_lore.py — Unit tests for expanded memory limits, pinned prologue,
scoped active-quest lore clues, JOURNAL routing, and prompt context injection.
"""
import copy
import os
import sys
from collections import deque
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
os.chdir(project_root)
sys.path.insert(0, project_root)

from src.models.character import Character, Stat, Zone
from src.router.exploration_router import classify_exploration_intent
from src.services.data_manager import DataManager
from src.services.quest_loader import QuestLoader


def test_settings_expanded_memory_limits():
    settings = DataManager.load_settings()
    assert settings["memory"]["max_combat_events"] >= 25
    assert settings["memory"]["max_story_events"] >= 30


def test_pinned_prologue_survives_story_wrap():
    long_history = deque([f"[PROLOGUE] Born in Neo-Bangkok slums."] + [f"Beat {i}" for i in range(40)], maxlen=30)
    global_state = {"prologue_summary": "Born in Neo-Bangkok slums."}

    ctx = DataManager.build_story_context(long_history, global_state=global_state, recent_limit=10)
    assert "CAMPAIGN ORIGIN (PROLOGUE):\nBorn in Neo-Bangkok slums." in ctx
    assert "Beat 39" in ctx
    assert ctx.count("Born in Neo-Bangkok slums.") == 1


def test_format_lore_and_clues_removes_500_char_cliff():
    long_world_lore = ("Himmapan Lore Section. " * 40) + "UNIQUE_END_SECRET"
    clues = ["Main Shaft: Serpent sigil carved on the iron gate."]

    formatted = DataManager.format_lore_and_clues(long_world_lore, clues, lore_char_limit=1500)
    assert "UNIQUE_END_SECRET" in formatted
    assert "Main Shaft: Serpent sigil carved on the iron gate." in formatted


def test_get_discovered_lore_scoped_to_visited_nodes():
    quest = {
        "quest_id": "test_q",
        "entrance_node": "n1",
        "nodes": {
            "n1": {"node_id": "n1", "name": "Gate", "visited": True, "lore_fragment": "Clue A"},
            "n2": {"node_id": "n2", "name": "Vault", "visited": False, "lore_fragment": "Secret Unseen"},
            "n3": {"node_id": "n3", "name": "Altar", "visited": True, "lore_fragment": "Clue B"},
        },
    }
    clues = QuestLoader.get_discovered_lore(quest)
    assert any("Gate: Clue A" in c for c in clues)
    assert any("Altar: Clue B" in c for c in clues)
    assert not any("Secret Unseen" in c for c in clues)


def test_journal_router_without_hijacking_creative_inputs():
    assert classify_exploration_intent("journal")["type"] == "JOURNAL"
    assert classify_exploration_intent("check my codex")["type"] == "JOURNAL"
    assert classify_exploration_intent("read lore")["type"] == "JOURNAL"
    assert classify_exploration_intent("look around")["type"] == "LOOK"
    assert classify_exploration_intent("inventory")["type"] == "INVENTORY"
    assert classify_exploration_intent("I tell the statue a story")["type"] == "UNKNOWN"


def test_agents_receive_world_lore_clues_and_pinned_story():
    player = Character(
        id="p1",
        name="Kael",
        role="Mage",
        hp=15,
        max_hp=15,
        ac=12,
        stats={Stat.PHYS: 0, Stat.MENT: 4, Stat.SOC: 0},
        zone=Zone.NEAR,
        inventory=["Spellbook"],
        title="The Storm Scholar",
        lore="Master of quick-hacks and lightning.",
    )
    enemy = Character(
        id="e1", name="Corp Guard", role="Enemy", hp=10, max_hp=10, ac=12,
        stats={Stat.PHYS: 1}, zone=Zone.NEAR, inventory=[]
    )
    story = deque(["Solved Gate Puzzle", "Defeated Drone"], maxlen=30)
    gstate = {"prologue_summary": "Escaped Zaibatsu Tower."}
    clues = ["Server Room: Overrides respond to Neo-Monk cipher."]
    long_world = ("A" * 600) + " NEO_BANGKOK_QUICKHACK_RULE"

    with patch.dict(os.environ, {"GEMINI_API_KEY": "test_dummy_key"}):
        from src.agents.arbiter_agent import ArbiterAgent
        from src.agents.narrator_agent import NarratorAgent
        from src.agents.quest_architect_agent import QuestArchitectAgent

        arbiter = ArbiterAgent()
        arbiter.model = MagicMock()
        arbiter.model.generate_content.return_value = SimpleNamespace(
            text="allowed:true|check_stat:MENT|modified_dc:9|reason:Lore synergy"
        )
        res_puzzle = arbiter.judge_puzzle_attempt(
            player, "Locked Terminal", 14, "I apply the Neo-Monk cipher",
            world_lore=long_world, story_memory=story, active_clues=clues, global_state=gstate,
        )
        puzzle_prompt = arbiter.model.generate_content.call_args[0][0]
        assert res_puzzle["modified_dc"] == 9
        assert "NEO_BANGKOK_QUICKHACK_RULE" in puzzle_prompt
        assert "Neo-Monk cipher" in puzzle_prompt
        assert "Escaped Zaibatsu Tower." in puzzle_prompt

        arbiter.model.generate_content.return_value = SimpleNamespace(
            text="allowed:true|reason:Shocked|check_stat:MENT|dc:11|on_success_condition:STUNNED|target_name_guess:Corp Guard|consumed_item:null"
        )
        arbiter.get_creative_judgment(
            [player], [enemy], player, "I overload his cyber-optics",
            combat_memory=deque(["Turn 1: Moved NEAR"], maxlen=25),
            story_memory=story, global_state=gstate, world_lore=long_world, active_clues=clues,
        )
        combat_prompt = arbiter.model.generate_content.call_args[0][0]
        assert "NEO_BANGKOK_QUICKHACK_RULE" in combat_prompt
        assert "Escaped Zaibatsu Tower." in combat_prompt

        narrator = NarratorAgent()
        narrator.narrator_model = MagicMock()
        narrator.narrator_model.generate_content.return_value = SimpleNamespace(text="Dramatic narration.")
        narrator.narrate_encounter_start(
            {"name": "Vault", "base_description": "Dark steel."}, "Boss",
            world_lore=long_world, story_memory=story, active_clues=clues, global_state=gstate,
        )
        enc_prompt = narrator.narrator_model.generate_content.call_args[0][0]
        assert "Defeated Drone" in enc_prompt
        assert "Neo-Monk cipher" in enc_prompt

        architect = QuestArchitectAgent()
        architect.model = MagicMock()
        architect.model.generate_content.return_value = SimpleNamespace(
            text="quest_id:q1|name:Neon Revenge|description:Strike back|theme:cyber|enemy_tags:[goblin]|num_nodes:3"
        )
        architect.generate_quest_board(
            "p1,Kael", long_world, ["goblin"], num_quests=1, story_memory=story, global_state=gstate
        )
        arch_prompt = architect.model.generate_content.call_args[0][0]
        assert "Escaped Zaibatsu Tower." in arch_prompt
        assert "Defeated Drone" in arch_prompt


def test_save_game_clear_quest_states_and_condition_persistence(tmp_path):
    save_file = tmp_path / "campaign_test.json"
    dm = DataManager(str(save_file))
    hero = Character(
        id="p1", name="Nok", role="Fighter", hp=0, max_hp=20, ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: -1}, zone=Zone.NEAR, inventory=[]
    )
    hero.take_damage(5)  # sets UNCONSCIOUS at 0 HP
    dm.save_game([hero], [], global_state={"current_phase": "HUB"})
    dm.save_quest_state("old_quest", {"quest_id": "old_quest", "nodes": {}})

    # New game save clears stale quest_states
    dm.save_game([hero], [], global_state={"current_phase": "HUB"}, clear_quest_states=True)
    assert dm.load_quest_state("old_quest") is None

    # Condition persists across load_game rather than resetting to NORMAL
    loaded_party, _, _, _, _ = dm.load_game()
    assert loaded_party[0].condition.name == "UNCONSCIOUS"


def test_exploration_smart_router_passes_active_puzzle_context():
    from src.router.exploration_router import classify_exploration_intent_smart
    quest_data = {
        "nodes": {
            "node_02": {"name": "Main Shaft", "event_type": "puzzle", "cleared": False, "connected_to": ["node_04"], "puzzle_obstacle": "A rusted iron gate blocks access."},
            "node_04": {"name": "Ambush Chamber", "event_type": "combat", "cleared": False, "connected_to": ["node_02"]},
        }
    }
    current_node = quest_data["nodes"]["node_02"]
    with patch("src.router.exploration_router._llm_classify_exploration", return_value={"type": "PUZZLE_ATTEMPT", "raw_target": "pry open the rusted iron gate"}) as mock_llm:
        res = classify_exploration_intent_smart(
            "I brace my shield and pry open the rusted iron gate",
            current_node,
            quest_data=quest_data,
            settings={"exploration": {"smart_exploration_router": True}},
        )
    assert res["type"] == "PUZZLE_ATTEMPT"
    assert mock_llm.call_args[1]["active_puzzle"] == "A rusted iron gate blocks access."


def test_use_item_prefers_item_name_over_self_target():
    from src.router.intents import execute_fixed_action
    player = Character(
        id="p1", name="Vaelen", role="Paladin", hp=15, max_hp=20, ac=16,
        stats={Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1}, zone=Zone.NEAR,
        inventory=["Greatsword", "Chainmail", "Holy Symbol"],
    )
    decision = {"type": "FIXED", "command": "USE", "target": "p1", "item_name": "Elixir of Godhood"}
    ok, _ = execute_fixed_action("USE", decision, player, [], lambda *a, **k: None)
    assert ok is False
    assert player.hp == 15
    assert player.has_acted is False


def test_toon_room_puzzle_and_compact_recap_inputs():
    from src.models.toon_converter import TOONConverter

    quest_data = {
        "nodes": {
            "node_01": {"name": "Entrance", "event_type": "safe", "cleared": True, "connected_to": ["node_02"], "base_description": "Cold air."},
            "node_02": {"name": "Goblin Armory", "event_type": "combat", "cleared": False, "connected_to": ["node_01"], "base_description": "Rusted blades line the walls."},
        }
    }
    room_toon = TOONConverter.convert_room(quest_data["nodes"]["node_01"], quest_data=quest_data)
    assert "room{name,type,cleared,exits}:" in room_toon
    assert "Entrance,safe,True,[Goblin Armory]" in room_toon
    assert "scene: Cold air." in room_toon

    player = Character(
        id="p1", name="Kael", role="Mage", hp=16, max_hp=16, ac=13,
        stats={Stat.PHYS: 0, Stat.MENT: 4, Stat.SOC: 1}, zone=Zone.NEAR,
        inventory=["Arcane Focus"], lore="Former tower scholar.",
    )
    with patch.dict(os.environ, {"GEMINI_API_KEY": "test_dummy_key"}):
        from src.agents.arbiter_agent import ArbiterAgent
        from src.agents.narrator_agent import NarratorAgent
        from src.agents.campaign_agent import CampaignAgent

        arbiter = ArbiterAgent()
        arbiter.model = MagicMock()
        arbiter.model.generate_content.return_value = SimpleNamespace(
            text="allowed:true|check_stat:MENT|modified_dc:10|reason:Scholar synergy"
        )
        arbiter.judge_puzzle_attempt(player, "Runic Door", 14, "Decipher runes")
        p_prompt = arbiter.model.generate_content.call_args[0][0]
        assert "PLAYER STATE (TOON Format):" in p_prompt
        assert "players[1]{id,name,role,hp,zone,phys,ment,soc,gold,title,abilities,items}:" in p_prompt
        assert "player_lore: Former tower scholar." in p_prompt

        narrator = NarratorAgent()
        narrator.narrator_model = MagicMock()
        narrator.narrator_model.generate_content.return_value = SimpleNamespace(text="Room text.")
        narrator.narrate_room_entry(quest_data["nodes"]["node_01"], quest_data=quest_data)
        n_prompt = narrator.narrator_model.generate_content.call_args[0][0]
        assert "room{name,type,cleared,exits}:" in n_prompt
        assert "Entrance,safe,True,[Goblin Armory]" in n_prompt

        campaign = CampaignAgent()
        campaign.narrator_model = MagicMock()
        campaign.narrator_model.generate_content.return_value = SimpleNamespace(text="Previously...")
        campaign.generate_recap(
            log_lines=["==========", "NOISY RAW LOG LINE"],
            story_memory=deque(["Cleared Goblin Shrine"], maxlen=30),
            global_state={"prologue_summary": "Survived the ambush."},
        )
        r_prompt = campaign.narrator_model.generate_content.call_args[0][0]
        assert "Survived the ambush." in r_prompt
        assert "Cleared Goblin Shrine" in r_prompt
        assert "NOISY RAW LOG LINE" not in r_prompt


def test_resume_from_save_restores_exploration_and_combat(tmp_path):
    from src.engine.game_loop import resume_from_save

    save_file = tmp_path / "resume_save.json"
    dm = DataManager(str(save_file))
    hero = Character(
        id="p1", name="Hero", role="Fighter", hp=20, max_hp=20, ac=16,
        stats={Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: 0}, zone=Zone.NEAR, inventory=[],
    )
    enemy = Character(
        id="e1", name="Goblin", role="Minion", hp=10, max_hp=10, ac=10,
        stats={Stat.PHYS: 0}, zone=Zone.NEAR, inventory=[],
    )

    # 1. Saved mid-exploration -> resumes start_exploration_loop directly (does NOT jump straight to hub)
    dm.save_game(
        [hero], [],
        global_state={"current_phase": "EXPLORATION", "current_quest_id": "test_q", "current_node_id": "node_02", "is_in_combat": False},
    )
    dm.save_quest_state("test_q", {"quest_id": "test_q", "name": "Test Quest", "entrance_node": "node_01", "nodes": {"node_01": {}, "node_02": {}}})

    with patch("src.engine.game_loop.start_exploration_loop", return_value="EXIT") as mock_exp:
        res = resume_from_save(str(save_file))
    assert res == "EXIT"
    mock_exp.assert_called_once_with(
        data_path=str(save_file),
        quest_id="test_q",
        starting_node_id="node_02",
        resume_in_combat=False,
    )

    # 2. Saved mid-combat in a quest -> resumes start_exploration_loop(..., resume_in_combat=True)
    dm.save_game(
        [hero], [enemy],
        global_state={"current_phase": "COMBAT", "current_quest_id": "test_q", "current_node_id": "node_02", "is_in_combat": True},
    )
    with patch("src.engine.game_loop.start_exploration_loop", return_value="VICTORY") as mock_exp, \
         patch("src.engine.game_loop._finalize_quest_victory") as mock_fin, \
         patch("src.engine.game_loop.start_hub_loop", return_value="EXIT") as mock_hub:
        res2 = resume_from_save(str(save_file))
    assert res2 == "EXIT"
    mock_exp.assert_called_once_with(
        data_path=str(save_file),
        quest_id="test_q",
        starting_node_id="node_02",
        resume_in_combat=True,
    )
    mock_fin.assert_called_once()
    mock_hub.assert_called_once_with(data_path=str(save_file))

