"""Tests for natural-language menu choices, confirmations, Quest Board, and Shop flows."""
import io
from collections import deque
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

from src.engine.game_loop import start_hub_loop, _run_hub_merchant
from src.logic.inspiration import prompt_inspiration_cli
from src.models.character import Character, Stat
from src.router.exploration_router import classify_exploration_intent
from src.services.data_manager import DataManager
from src.ui.menu import main_menu, recap_menu
from src.ui.nl_choice import is_cancel_phrase, match_numbered_choice, parse_yes_no
from src.ui.theme import visible_len


def _hero(level: int = 1, gold: int = 100) -> Character:
    return Character(
        id="player1",
        name="Alden",
        role="Fighter",
        level=level,
        hp=20,
        max_hp=20,
        ac=16,
        gold=gold,
        stats={Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: -1},
        inventory=["Longsword", "Rusty Blade", "Healing Potion"],
    )


def test_parse_yes_no_natural_language_and_negation():
    assert parse_yes_no("y") is True
    assert parse_yes_no("sure, let's do it") is True
    assert parse_yes_no("reroll please") is True
    assert parse_yes_no("why not") is True
    assert parse_yes_no("yeah spend it") is True

    assert parse_yes_no("n") is False
    assert parse_yes_no("no, keep it") is False
    assert parse_yes_no("don't spend it") is False
    assert parse_yes_no("save it for later") is False
    assert parse_yes_no("skip") is False

    assert parse_yes_no("", default=False) is False
    assert parse_yes_no("", default=None) is None
    assert is_cancel_phrase("nevermind i'll go back") is True
    assert is_cancel_phrase("whispers of the sunken star") is False


def test_match_numbered_choice_quests_and_ambiguity():
    quests = [
        {"id": "arc_ch1_outpost", "name": "Ch. I: The Whispering Outpost"},
        {"id": "crypt_of_embers", "name": "The Crypt of Embers"},
        {"id": "dust_devil", "name": "The Dust Devil's Lair"},
        {"id": "syndicate", "name": "Syndicate Smuggling Route"},
        {"id": "sample_dungeon", "name": "Bounty: The Smuggler's Mine"},
        {"id": "sunken_star", "name": "Whispers of the Sunken Star"},
    ]
    # Exact user transcript phrase
    m = match_numbered_choice("i do quest whisper of the sunken star", quests)
    assert m == {"status": "match", "index": 5}

    assert match_numbered_choice("chapter 1", quests) == {"status": "match", "index": 0}
    assert match_numbered_choice("take the second quest", quests) == {"status": "match", "index": 1}
    assert match_numbered_choice("crypt of embers", quests) == {"status": "match", "index": 1}
    assert match_numbered_choice("#6", quests) == {"status": "match", "index": 5}
    assert match_numbered_choice("nevermind", quests) == {"status": "cancel"}
    assert match_numbered_choice("99", quests) == {"status": "out_of_range", "number": 99}

    # Ambiguous shop query vs exact shop query
    catalog = [
        {"name": "Healing Potion"},
        {"name": "Greater Healing Potion"},
        {"name": "Mana Potion"},
    ]
    amb = match_numbered_choice("potion", catalog)
    assert amb["status"] == "ambiguous"
    assert match_numbered_choice("buy a healing potion", catalog) == {"status": "match", "index": 0}


def test_prompt_inspiration_and_menus_accept_natural_human_input():
    with patch("builtins.input", return_value="sure, reroll!"):
        assert prompt_inspiration_cli("Attack", {"roll": 3, "total": 6, "dc": 15, "target_kind": "AC"}) is True
    with patch("builtins.input", return_value="keep it for later"):
        assert prompt_inspiration_cli("Attack", {"roll": 3, "total": 6, "dc": 15, "target_kind": "AC"}) is False
    with patch("builtins.input", return_value=""):
        assert prompt_inspiration_cli("Attack", {"roll": 3, "total": 6, "dc": 15, "target_kind": "AC"}) is False

    with patch("src.ui.menu.clear_screen"), patch("builtins.input", return_value="hear the recap please"):
        assert recap_menu() is True
    with patch("src.ui.menu.clear_screen"), patch("builtins.input", return_value="skip"):
        assert recap_menu() is False
    with patch("src.ui.menu.clear_screen"), patch("src.ui.menu.os.path.exists", return_value=True), \
         patch("src.ui.menu._load_save_preview", return_value="Saved"), \
         patch("builtins.input", side_effect=["continue"]):
        assert main_menu() == "continue"


def test_hub_quest_board_and_merchant_natural_flow(tmp_path):
    save_file = tmp_path / "nl_hub.json"
    dm = DataManager(str(save_file))
    hero = _hero(level=1, gold=80)
    dm.save_game(
        [hero], [],
        story_memory=deque(["Arrived"], maxlen=30),
        global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "turn_counter": 0, "is_in_combat": False},
    )

    mock_llm = MagicMock()
    mock_llm.narrate_hub_welcome.return_value = "Welcome to the Guild."
    mock_llm.narrate_merchant_voice.return_value = "Fair trade, friend."
    mock_llm.generate_quest_map.return_value = {
        "quest_id": "arc_ch1_outpost",
        "name": "Ch. I: The Whispering Outpost",
        "difficulty": "easy",
        "entrance_node": "n1",
        "nodes": {"n1": {"node_id": "n1", "name": "Entry", "event_type": "safe", "visited": True, "cleared": True, "connected_to": []}},
    }

    fake_quests = [
        {"id": "crypt_of_embers", "name": "The Crypt of Embers", "description": "Ash cultists"},
        {"id": "sample_dungeon", "name": "Bounty: The Smuggler's Mine", "description": "Goblins"},
    ]

    # 1. User opens quest board -> mistypes -> picks Lv.4+ "crypt of embers" at Lv.1 -> declines danger prompt -> stays on board -> picks "whispering outpost" -> victory -> quits
    cmds = iter([
        "quest",
        "something totally unknown",
        "i do quest crypt of embers",
        "no, pick another",
        "take the whispering outpost",
        "quit",
    ])
    buf = io.StringIO()
    prompts_seen = []
    def _fake_input(*a):
        if a:
            prompts_seen.append(str(a[0]))
        return next(cmds)

    with patch("src.engine.game_loop.LLMService", return_value=mock_llm), \
         patch("src.engine.game_loop.QuestLoader.list_available_quests", return_value=fake_quests), \
         patch("src.router.exploration_router._llm_classify_exploration", return_value=None), \
         patch("src.engine.game_loop.start_exploration_loop", return_value="VICTORY"), \
         patch("builtins.input", side_effect=_fake_input), \
         redirect_stdout(buf):
        res = start_hub_loop(str(save_file))

    assert res == "EXIT"
    out = buf.getvalue()
    assert "Didn’t recognize that contract" in out
    assert any("recommends Lv.4+" in p for p in prompts_seen)
    assert "Accepting quest: Ch. I: The Whispering Outpost" in out
    for ln in [l for l in out.splitlines() if l.startswith(("╭", "│", "├", "╰"))]:
        assert visible_len(ln) <= 76, f"Hub/Quest panel exceeded 76 cols ({visible_len(ln)}): {ln}"

    # 2. Natural-language Quartermaster buy + inline sell + conversational leave
    shop_cmds = iter(["buy a healing potion", "sell my rusty blade", "no thanks, i'm good"])
    p_shop = _hero(level=1, gold=100)
    dm.save_game([p_shop], [], story_memory=deque(["At guild"], maxlen=30), global_state={"time": {"day": 1, "hour": 8, "phase": "Morning"}, "purchased_upgrades": []})
    with patch("builtins.input", side_effect=lambda *a: next(shop_cmds)), redirect_stdout(io.StringIO()):
        _run_hub_merchant(
            p_shop, dm, mock_llm, [p_shop], [], deque(maxlen=5), deque(["At guild"], maxlen=30),
            {"time": {"day": 1, "hour": 8, "phase": "Morning"}, "purchased_upgrades": []}, "World lore",
        )
    # 100 - 20 (Healing Potion) + 8 (Rusty Blade) = 88g
    assert p_shop.gold == 88
    assert "Rusty Blade" not in p_shop.inventory
    assert p_shop.inventory.count("Healing Potion") == 2

    # 3. Exploration router extracts direct quest target when named
    r_direct = classify_exploration_intent("do quest Whispers of the Sunken Star")
    assert r_direct["type"] == "QUEST_BOARD"
    assert "sunken star" in r_direct["raw_target"].lower()
