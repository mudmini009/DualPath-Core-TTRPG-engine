"""Adventurer's Guild Hub Loop (Quartermaster shop, NPC conversations, Quest Board & launch)."""
import re
from typing import Optional
from src.engine._runtime import resolve
from src.engine.exploration_loop import start_exploration_loop as _default_start_explore
from src.engine.shared import (
    _finalize_quest_victory as _default_finalize_victory,
    _handle_hub_rescue as _default_hub_rescue,
    _handle_out_of_combat_use as _default_ooc_use,
    _print_inventory_panel as _default_print_inv,
    _print_status_panel as _default_print_status,
)
from src.logic.campaign_arcs import (
    HUB_NPCS,
    build_campaign_quest_summary,
    ensure_campaign_arc,
    get_active_campaign_chapter,
    is_campaign_quest,
    match_npc,
    record_npc_met,
)
from src.logic.inspiration import try_grant_semantic_inspiration
from src.logic.merchant import buy_item, get_catalog, list_sellable_items, sell_item
from src.logic.progression import calculate_quest_bounty
from src.logic.time_manager import TimeManager
from src.models.character import Character
from src.models.toon_converter import TOONConverter
from src.router.exploration_router import classify_exploration_intent_smart as _default_classify_explore
from src.services.data_manager import DataManager as _DefaultDataManager
from src.services.llm_service import LLMService as _DefaultLLMService
from src.services.quest_loader import QuestLoader as _DefaultQuestLoader
from src.ui.exploration_ui import render_help, render_hub_dashboard, render_journal, render_merchant_shop
from src.ui.nl_choice import is_cancel_phrase, match_numbered_choice, parse_yes_no
from src.ui.theme import STANDARD_PANEL_WIDTH, c, clear_status_line, diff_badge, dm_speech, pad_right, panel, wrap_lines


def _execute_merchant_sell(
    chosen_sell: dict,
    player: Character,
    data_manager,
    llm_service,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> bool:
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    s_res = sell_item(player, chosen_sell["name"])
    if s_res["ok"]:
        print(f"   {c('✅ ' + s_res['message'], 'emerald', 'bold')}  🪙 Purse: {s_res['gold_left']}g")
        DataManagerCls.append_to_log(f"[MERCHANT] {s_res['message']}")
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        voice = llm_service.narrate_merchant_voice(
            player, event_type="sell", item_name=chosen_sell["name"],
            world_lore=world_lore, global_state=global_state,
        )
        dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
        return True
    print(f"   {c('⚠️ ' + s_res['message'], 'amber')}")
    return False


def _execute_merchant_buy(
    chosen_item: dict,
    player: Character,
    data_manager,
    llm_service,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> bool:
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    b_res = buy_item(player, chosen_item["id"], global_state=global_state)
    if b_res["ok"]:
        for l_idx, p_ln in enumerate(wrap_lines(f"{b_res['message']}  🪙 Purse left: {b_res['gold_left']}g", width=66)):
            pref = "   ✅ " if l_idx == 0 else "      "
            print(f"{pref}{c(p_ln, 'emerald', 'bold')}")
        DataManagerCls.append_to_log(f"[MERCHANT] {b_res['message']}")
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        voice = llm_service.narrate_merchant_voice(
            player, event_type="buy", item_name=chosen_item["name"],
            world_lore=world_lore, global_state=global_state,
        )
        dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
        return True
    tone = "crimson" if b_res.get("reason") == "insufficient_gold" else "amber"
    print(f"   {c('⚠️ ' + b_res['message'], tone)}")
    if b_res.get("reason") == "insufficient_gold":
        voice = llm_service.narrate_merchant_voice(
            player, event_type="cannot_afford", item_name=chosen_item["name"],
            world_lore=world_lore, global_state=global_state,
        )
        dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
    return False


def _run_merchant_sell_flow(
    player: Character,
    data_manager,
    llm_service,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
    inline_query: str = "",
) -> bool:
    """Runs natural or numbered loot selling; returns True if an item was sold (redraw needed)."""
    sellables = list_sellable_items(player)
    if not sellables:
        print(f"   {c('🎒 You have no salvage or extra items to sell right now.', 'amber')}")
        return False

    q_clean = re.sub(
        r"^(?:i\s+(?:want\s+to|wanna|would\s+like\s+to|'ll|will|can)?\s*)?sell\s*(?:my|the|a|an|some|this)?\s*",
        "", inline_query.strip(), flags=re.IGNORECASE,
    ).strip()
    if q_clean and q_clean.lower() not in ("loot", "salvage", "items", "item", "stuff", "gear"):
        direct = match_numbered_choice(q_clean, sellables, label_fn=lambda x: x["name"])
        if direct["status"] == "match":
            return _execute_merchant_sell(
                sellables[direct["index"]], player, data_manager, llm_service,
                party, enemies, combat_memory, story_memory, global_state, world_lore,
            )

    sell_lines = []
    for idx, entry in enumerate(sellables, 1):
        price_lbl = f"+{entry['price']}g"
        sell_lines.append(
            f"  {c(f'[{idx}]', 'cyan', 'bold')} {pad_right(entry['name'], 32)} {c(price_lbl, 'gold', 'bold')}"
        )
    sell_lines.extend(["---", f"  {c('[0]', 'slate', 'bold')} Cancel — nevermind"])
    print("\n" + panel("🪙 SELL LOOT & SALVAGE", sell_lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))
    while True:
        sel_in = input(f"   {c('Sell which item? (name, #1-N, or back) >', 'cyan', 'bold')} ").strip()
        m_sell = match_numbered_choice(sel_in, sellables, label_fn=lambda x: x["name"])
        if m_sell["status"] in ("cancel", "empty"):
            return False
        if m_sell["status"] == "match":
            return _execute_merchant_sell(
                sellables[m_sell["index"]], player, data_manager, llm_service,
                party, enemies, combat_memory, story_memory, global_state, world_lore,
            )
        if m_sell["status"] == "ambiguous":
            opts = ", ".join(f"[{i+1}] {sellables[i]['name']}" for i in m_sell["indices"])
            print(f"   {c(f'🤔 Did you mean: {opts}?', 'amber')}")
            continue
        print(f"   {c('⚠️ Name an item to sell, enter its number, or say back.', 'amber')}")


def _run_hub_merchant(
    player: Character,
    data_manager,
    llm_service,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
    raw_target: str = "",
) -> None:
    """Interactive Hub Quartermaster shop loop (pure Python prices/stock + LLM voice)."""
    print(f"   {c('🪙 Approaching the Guild Quartermaster...', 'slate')}", end="\r", flush=True)
    greeting = llm_service.narrate_merchant_voice(
        player, event_type="greeting", world_lore=world_lore, global_state=global_state
    )
    clear_status_line()
    dm_speech(greeting, label="🪙 GUILD QUARTERMASTER")

    pending_input = str(raw_target or "").strip()
    needs_redraw = True
    while True:
        catalog = get_catalog()
        if needs_redraw:
            render_merchant_shop(player, catalog, global_state=global_state)

        if pending_input:
            raw = pending_input
            pending_input = ""
        else:
            raw = input(f"   {c('What would you like? (item name, \"sell\", #1-N, or leave) >', 'gold', 'bold')} ").strip()
        low = raw.lower()

        if not raw:
            needs_redraw = False
            continue
        if is_cancel_phrase(raw):
            farewell = llm_service.narrate_merchant_voice(
                player, event_type="leave", world_lore=world_lore, global_state=global_state
            )
            dm_speech(farewell, label="🪙 GUILD QUARTERMASTER")
            break

        if low in ("s", "sell") or re.match(r"^(?:i\s+(?:want\s+to|wanna|would\s+like\s+to|'ll|will|can)?\s*)?sell\b", low):
            needs_redraw = _run_merchant_sell_flow(
                player, data_manager, llm_service, party, enemies,
                combat_memory, story_memory, global_state, world_lore,
                inline_query="" if low in ("s", "sell") else raw,
            )
            continue

        m_buy = match_numbered_choice(
            raw,
            catalog,
            label_fn=lambda x: x["name"],
            extra_fn=lambda x: [x["id"].replace("_", " "), x.get("effect_summary", "")],
        )
        if m_buy["status"] == "match":
            needs_redraw = _execute_merchant_buy(
                catalog[m_buy["index"]], player, data_manager, llm_service,
                party, enemies, combat_memory, story_memory, global_state, world_lore,
            )
            continue
        if m_buy["status"] == "ambiguous":
            opts = ", ".join(f"[{i+1}] {catalog[i]['name']}" for i in m_buy["indices"])
            print(f"   {c(f'🤔 Did you mean: {opts}?', 'amber')}")
            needs_redraw = False
            continue
        if m_buy["status"] == "out_of_range":
            print(f"   {c(f'⚠️ Enter 1-{len(catalog)}, an item name, \"sell\", or \"leave\".', 'amber')}")
            needs_redraw = False
            continue

        print(f"   {c(f'⚠️ Name an item to buy (1-{len(catalog)}), say \"sell\", or say \"leave\".', 'amber')}")
        needs_redraw = False


def _run_hub_npc_talk(
    player: Character,
    raw_target: str,
    data_manager,
    llm_service,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> Optional[str]:
    """
    Interactive Guildhall NPC conversation hub grounded in story_memory & active campaign arc.
    Returns 'OPEN_SHOP' | 'START_CAMPAIGN' | None.
    """
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    arc_state = ensure_campaign_arc(global_state)
    active_chapter = get_active_campaign_chapter(global_state)

    npc = match_npc(raw_target) if str(raw_target or "").strip() else None
    if npc is None:
        roster_lines = []
        met_ids = set(arc_state.get("npc_met", []))
        for idx, entry in enumerate(HUB_NPCS, 1):
            badge = c("Spoken", "emerald") if entry["id"] in met_ids else c("New", "gold")
            role_label = f"({entry['role']})"
            roster_lines.append(
                f"  {c(f'[{idx}]', 'cyan', 'bold')} {entry['icon']} {c(entry['name'], 'white', 'bold')} "
                f"{c(role_label, 'slate')}  [{badge}]"
            )
            for sp_ln in wrap_lines(entry['specialty'], width=62):
                roster_lines.append(f"      {c(sp_ln, 'slate')}")
        if active_chapter:
            roster_lines.extend([
                "---",
                f"  👑 {c('Active Campaign:', 'gold', 'bold')} {active_chapter['name']} {diff_badge(active_chapter['difficulty'])}",
            ])
        roster_lines.extend(["---", f"  {c('[0]', 'slate', 'bold')} Step away"])
        print("\n" + panel("💬 GUILDHALL RESIDENTS", roster_lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))
        pick = input(f"   {c('Who would you like to speak with? (name, #1-3, or leave) >', 'emerald', 'bold')} ").strip()
        if not pick or is_cancel_phrase(pick):
            return None
        npc = match_npc(pick)
        if npc is None:
            print(f"   {c('⚠️ No Guildhall resident matched that name.', 'amber')}")
            return None

    record_npc_met(global_state, npc["id"])
    print(f"   {c(npc['icon'] + ' Approaching ' + npc['name'] + '...', 'slate')}", end="\r", flush=True)
    opening = llm_service.narrate_npc_dialogue(
        player, npc, player_prompt="", world_lore=world_lore,
        story_memory=story_memory, global_state=global_state, active_chapter=active_chapter,
    )
    clear_status_line()
    dm_speech(opening, label=f"{npc['icon']} {npc['name'].upper()}")
    DataManagerCls.append_to_log(f"[NPC:{npc['name']}] {opening}")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    while True:
        hint = "ask"
        if npc["id"] == "guildmaster" and active_chapter:
            hint += ", 'start' for Campaign"
        elif npc["id"] == "quartermaster":
            hint += ", 'shop' to trade"
        talk_prompt_lbl = f"Talk to {npc['name']} ({hint}, 0 leave) >"
        prompt_str = input(f"   {c(talk_prompt_lbl, 'cyan', 'bold')} ").strip()
        low = prompt_str.lower()
        if not prompt_str or low in ("0", "back", "leave", "exit", "quit", "q", "bye", "goodbye"):
            break

        if npc["id"] == "quartermaster" and low in ("shop", "trade", "buy", "sell", "merchant"):
            return "OPEN_SHOP"

        if npc["id"] == "guildmaster" and active_chapter and any(
            kw in low for kw in ("start", "accept", "embark", "begin", "ready")
        ):
            has_negation = bool(re.search(r"\b(not|don't|dont|never|wait|later|hold|no|nope|can't|cant|won't)\b", low))
            is_question = ("?" in prompt_str) or any(q in low for q in ("tell", "what", "why", "who", "about", "explain", "ask"))
            if not is_question and not has_negation:
                return "START_CAMPAIGN"

        print(f"   {c(npc['icon'] + ' ' + npc['name'] + ' thinks...', 'slate')}", end="\r", flush=True)
        reply = llm_service.narrate_npc_dialogue(
            player, npc, player_prompt=prompt_str, world_lore=world_lore,
            story_memory=story_memory, global_state=global_state, active_chapter=active_chapter,
        )
        clear_status_line()
        dm_speech(reply, label=f"{npc['icon']} {npc['name'].upper()}")
        DataManagerCls.append_to_log(f"[{player.name} -> {npc['name']}] {prompt_str}\n[NPC:{npc['name']}] {reply}")
        consume_worthy = getattr(llm_service, "consume_last_npc_rp_worthy", None)
        rp_worthy = callable(consume_worthy) and (consume_worthy() is True)
        if rp_worthy:
            gain = try_grant_semantic_inspiration(
                player,
                worthy=True,
                success=True,
                dc=15,
                cooldown_scope="hub",
                action_text=prompt_str,
                global_state=global_state,
                allowed=True,
                announce=True,
            )
            if gain.get("granted"):
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

        if npc["id"] == "guildmaster" and active_chapter and any(
            w in low for w in ("mission", "campaign", "chapter", "signet", "report")
        ):
            print(f"   {c('💡 Tip: Type', 'slate')} {c('start', 'gold', 'bold')} {c('to embark on ' + active_chapter['name'] + ' directly!', 'slate')}")

    return None


def _launch_quest_from_hub(
    chosen: dict,
    data_manager,
    llm_service,
    settings: dict,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> Optional[str]:
    """Accepts a quest board or campaign chapter entry, builds its dungeon map if needed, and runs exploration."""
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    QuestLoaderCls = resolve("QuestLoader", _DefaultQuestLoader)
    start_explore_fn = resolve("start_exploration_loop", _default_start_explore)
    finalize_victory_fn = resolve("_finalize_quest_victory", _default_finalize_victory)
    hub_rescue_fn = resolve("_handle_hub_rescue", _default_hub_rescue)

    chosen_id = chosen["id"]
    print(f"\n   ✦ Accepting quest: {chosen['name']}")
    DataManagerCls.append_to_log(f"[QUEST ACCEPTED] {chosen['name']}")
    story_memory.append(f"[QUEST] Accepted: {chosen['name']}")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    data_manager.delete_quest_state(chosen_id)

    if chosen.get("_is_campaign") or is_campaign_quest(chosen_id):
        ch = chosen.get("_chapter") or get_active_campaign_chapter(global_state)
        if ch:
            quest_summary = build_campaign_quest_summary(ch)
            print("   🗺️  [SYSTEM] Forging Campaign Chapter map...", end="\r")
            try:
                bestiary_tags = QuestLoaderCls.list_bestiary_tags()
                full_map = llm_service.generate_quest_map(quest_summary, world_lore, bestiary_tags)
                if not isinstance(full_map, dict) or not isinstance(full_map.get("nodes"), dict):
                    raise ValueError("Invalid generated quest map")
                data_manager.save_quest_state(chosen_id, full_map)
                clear_status_line()
            except Exception as e:
                clear_status_line()
                print(f"   ❌ Map generation failed: {e}")
                return None
    else:
        quest_file = QuestLoaderCls.load_quest(chosen_id)
        is_stub = not quest_file.get("nodes") if quest_file else True
        if is_stub:
            meta = quest_file.get("_meta", {}) if quest_file else {}
            quest_summary = {
                "quest_id": chosen_id,
                "name": chosen["name"],
                "description": chosen.get("description", ""),
                "enemy_tags": meta.get("enemy_tags", ["goblin"]),
                "num_nodes": meta.get("num_nodes", 4),
                "theme": meta.get("theme", "adventure"),
                "difficulty": meta.get("difficulty", "normal"),
            }
            print("   🗺️  [SYSTEM] Generating dungeon map...", end="\r")
            try:
                bestiary_tags = QuestLoaderCls.list_bestiary_tags()
                full_map = llm_service.generate_quest_map(quest_summary, world_lore, bestiary_tags)
                if not isinstance(full_map, dict) or not isinstance(full_map.get("nodes"), dict):
                    raise ValueError("Invalid generated quest map")
                QuestLoaderCls.save_generated_quest(chosen_id, full_map)
                clear_status_line()
            except Exception as e:
                clear_status_line()
                print(f"   ❌ Map generation failed: {e}")
                return None

    result = start_explore_fn(
        data_path=data_manager.data_path,
        quest_id=chosen_id,
        starting_node_id=None,
    )
    if result == "EXIT":
        return "EXIT"
    if result == "DEFEAT":
        hub_rescue_fn(chosen["name"], data_manager, settings)
    elif result == "VICTORY":
        finalize_victory_fn(chosen_id, chosen["name"], data_manager, settings)
    return None


def start_hub_loop(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Hub Loop — The Adventurer's Guild safe zone.
    Presents quest board, NPCs, Quartermaster shop, rest, status, and inventory.
    Returns: 'EXIT' | 'DEFEAT'
    """
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    LLMServiceCls = resolve("LLMService", _DefaultLLMService)
    QuestLoaderCls = resolve("QuestLoader", _DefaultQuestLoader)
    classify_explore_fn = resolve("classify_exploration_intent_smart", _default_classify_explore)
    ooc_use_fn = resolve("_handle_out_of_combat_use", _default_ooc_use)
    print_status_fn = resolve("_print_status_panel", _default_print_status)
    print_inv_fn = resolve("_print_inventory_panel", _default_print_inv)

    data_manager = DataManagerCls(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    if not party:
        print("   ❌ No character found. Please start a New Game.")
        return "EXIT"

    try:
        llm_service = LLMServiceCls(settings=settings)
    except Exception as e:
        print(f"   ❌ LLM Service failed: {e}")
        return "EXIT"

    player = party[0]

    global_state["current_phase"] = "HUB"
    global_state["current_quest_id"] = "hub"
    global_state["current_node_id"] = "hub_main"
    global_state["is_in_combat"] = False

    print(f"   {c('✨ Entering Guildhall...', 'slate')}", end="\r", flush=True)
    prologue_text = str(global_state.get("prologue_summary", "") or "").strip()
    if not prologue_text and story_memory:
        for entry in list(story_memory):
            if str(entry).startswith("[PROLOGUE] "):
                prologue_text = str(entry)[len("[PROLOGUE] "):].strip()
                global_state["prologue_summary"] = prologue_text
                break

    has_prior_beats = any(not str(e).startswith("[PROLOGUE] ") for e in (story_memory or []))
    welcome = llm_service.narrate_hub_welcome(
        player.name, world_lore, story_memory, "" if has_prior_beats else prologue_text, global_state=global_state
    )
    clear_status_line()
    dm_speech(welcome, label="DM — ADVENTURER'S GUILD")
    DataManagerCls.append_phase_header("HUB")
    DataManagerCls.append_to_log(f"  🗣️ DM: {welcome}")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    while True:
        try:
            party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
            world_lore = data_manager.load_lore()
            player = party[0] if party else player

            available_quests = QuestLoaderCls.list_available_quests()

            exploration_cfg = settings.get("exploration", {})
            quest_board_size = exploration_cfg.get("quest_board_size", 5)
            auto_generate = exploration_cfg.get("auto_generate_quests", True)
            if auto_generate and len(available_quests) < quest_board_size:
                needed = quest_board_size - len(available_quests)
                print(f"   ✨ [SYSTEM] Generating {needed} new quest(s) for the board...", end="\r")
                try:
                    character_toon = TOONConverter.convert([player], [])
                    bestiary_tags = QuestLoaderCls.list_bestiary_tags()
                    existing_ids = [q["id"] for q in available_quests]
                    new_quests = llm_service.generate_quest_board(
                        character_toon, world_lore, bestiary_tags,
                        num_quests=needed, existing_quest_ids=existing_ids,
                        story_memory=story_memory, global_state=global_state,
                    )
                    for nq in new_quests:
                        stub = {
                            "quest_id": nq["quest_id"],
                            "name": nq["name"],
                            "description": nq["description"],
                            "entrance_node": "node_01",
                            "nodes": {},
                            "_meta": {
                                "generated": True,
                                "theme": nq.get("theme", ""),
                                "difficulty": nq.get("difficulty", "normal"),
                                "enemy_tags": nq.get("enemy_tags", []),
                                "num_nodes": nq.get("num_nodes", 4),
                            },
                        }
                        QuestLoaderCls.save_generated_quest(nq["quest_id"], stub)
                    available_quests = QuestLoaderCls.list_available_quests()
                    print(" " * 60, end="\r")
                except Exception as e:
                    print(f"   ⚠️ Quest board generation error: {e}")

            render_hub_dashboard(party, global_state, available_quests)

            print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
            user_input = input().strip()

            if not user_input:
                continue

            lower = user_input.lower()
            stripped_hub = user_input.strip().lower().rstrip("?!.")
            _instant_hub_cmds = {
                "look", "l", "rest", "camp", "sleep", "quest", "quests", "quest board", "board",
                "status", "stats", "sheet", "inventory", "inv", "bag", "pack", "items",
                "journal", "codex", "lore", "help", "h", "?", "what do i do", "what can i do",
                "shop", "merchant", "store", "talk", "speak", "quit", "exit", "q",
            }
            if stripped_hub not in _instant_hub_cmds:
                print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)
            hub_intent = classify_explore_fn(
                user_input,
                {"name": "The Adventurer's Guild", "event_type": "hub", "connected_to": [], "cleared": True},
                quest_data=None,
                settings=settings,
            )
            clear_status_line()
            hub_type = hub_intent["type"]
            DataManagerCls.append_to_log(f"[{player.name}] (Hub) {user_input}")

            if hub_type == "QUIT" or lower in ["quit", "exit", "q"]:
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "EXIT"

            elif hub_type == "REST":
                rest_log = TimeManager.apply_long_rest(party, global_state)
                global_state["inspiration_combat_awarded"] = False
                print(f"   💤 [SYSTEM] {rest_log}")
                DataManagerCls.append_to_log(f"[SYSTEM] {rest_log}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            elif hub_type == "STATUS":
                print_status_fn(player)

            elif hub_type == "INVENTORY":
                print_inv_fn(player)

            elif hub_type == "JOURNAL":
                render_journal(
                    world_lore=world_lore,
                    story_memory=story_memory,
                    global_state=global_state,
                )

            elif hub_type == "HELP":
                render_help("hub")

            elif hub_type == "MAP":
                print(f"   🗺️  You are in the Adventurer's Guild Safe Haven. Open the {c('QUEST BOARD', 'gold', 'bold')} to embark on a dungeon!")

            elif hub_type == "LOOK":
                look_tgt = str(hub_intent.get("raw_target", "") or "").strip()
                total_q = len(available_quests) + (1 if get_active_campaign_chapter(global_state) else 0)
                if look_tgt and look_tgt.lower() not in ("around", "room", "surroundings", "guild", "guildhall"):
                    dm_speech(
                        f"You inspect '{look_tgt}' inside the Adventurer's Guildhall. Everything here is orderly under the "
                        f"Quartermaster's watchful eye, with the Quest Board ({total_q} active posting(s)) nearby.",
                        label="DM — GUILDHALL",
                    )
                else:
                    dm_speech(
                        f"You survey the Adventurer's Guildhall — sturdy tables, guild banners, the Quartermaster's counter, "
                        f"and the Quest Board displaying {total_q} active posting(s).",
                        label="DM — GUILDHALL",
                    )

            elif hub_type == "USE":
                ooc_use_fn(
                    player, hub_intent.get("raw_target", ""), data_manager,
                    party, enemies, combat_memory, story_memory, global_state, settings,
                    llm_service=llm_service,
                )

            elif hub_type == "TALK":
                talk_res = _run_hub_npc_talk(
                    player, hub_intent.get("raw_target", ""),
                    data_manager, llm_service, party, enemies,
                    combat_memory, story_memory, global_state, world_lore,
                )
                if talk_res == "OPEN_SHOP":
                    _run_hub_merchant(
                        player, data_manager, llm_service, party, enemies,
                        combat_memory, story_memory, global_state, world_lore,
                    )
                elif talk_res == "START_CAMPAIGN":
                    active_ch = get_active_campaign_chapter(global_state)
                    if active_ch:
                        chosen_camp = {
                            "id": active_ch["quest_id"],
                            "name": active_ch["name"],
                            "description": active_ch["description"],
                            "_is_campaign": True,
                            "_chapter": active_ch,
                        }
                        launch_res = _launch_quest_from_hub(
                            chosen_camp, data_manager, llm_service, settings,
                            party, enemies, combat_memory, story_memory, global_state, world_lore,
                        )
                        if launch_res == "EXIT":
                            return "EXIT"

            elif hub_type == "MERCHANT":
                _run_hub_merchant(
                    player, data_manager, llm_service, party, enemies,
                    combat_memory, story_memory, global_state, world_lore,
                    raw_target=str(hub_intent.get("raw_target", "") or ""),
                )

            elif hub_type == "QUEST_BOARD":
                ensure_campaign_arc(global_state)
                active_ch = get_active_campaign_chapter(global_state)
                board_entries = []
                if active_ch:
                    board_entries.append({
                        "id": active_ch["quest_id"],
                        "name": active_ch["name"],
                        "description": active_ch["description"],
                        "_is_campaign": True,
                        "_chapter": active_ch,
                        "_difficulty": active_ch.get("difficulty", "normal"),
                    })
                for q in available_quests:
                    if active_ch and q["id"] == active_ch["quest_id"]:
                        continue
                    q_meta = QuestLoaderCls.load_quest(q["id"]) or {}
                    q_copy = dict(q)
                    q_copy["_difficulty"] = q_meta.get("difficulty") or q_meta.get("_meta", {}).get("difficulty", "normal")
                    board_entries.append(q_copy)

                if not board_entries:
                    print("   📋 No quests available right now.")
                    continue

                def _confirm_quest_level(q_entry: dict) -> bool:
                    rec_lv = {"easy": 1, "normal": 2, "hard": 4, "deadly": 6}.get(
                        str(q_entry.get("_difficulty", "normal")).strip().lower(), 2
                    )
                    hero_lv = int(getattr(player, "level", 1))
                    if hero_lv >= rec_lv - 1:
                        return True
                    d_lbl = str(q_entry.get("_difficulty", "hard")).upper()
                    q_name = q_entry["name"]
                    try:
                        ans = input(
                            f"   {c(f'⚠️ Danger: {q_name} [{d_lbl}] recommends Lv.{rec_lv}+ (you are Lv.{hero_lv}). Embark anyway? (yes / pick another) >', 'amber', 'bold')} "
                        ).strip()
                    except (EOFError, StopIteration):
                        return False
                    return bool(parse_yes_no(ans, default=False))

                direct_q = str(hub_intent.get("raw_target", "") or "").strip()
                chosen_quest = None
                if direct_q and direct_q.lower() not in ("board", "boards", "list", "quests", "jobs", "bounties", "available", "work", "contracts", "around"):
                    direct_match = match_numbered_choice(
                        direct_q,
                        board_entries,
                        label_fn=lambda q: q["name"],
                        extra_fn=lambda q: ([q["id"].replace("_", " "), "campaign"] if q.get("_is_campaign") else [q["id"].replace("_", " ")]),
                    )
                    if direct_match["status"] == "match":
                        cand = board_entries[direct_match["index"]]
                        print(f"\n   📋 {c('Matched contract:', 'cyan')} {c(cand['name'], 'white', 'bold')}")
                        if _confirm_quest_level(cand):
                            chosen_quest = cand

                if chosen_quest is None:
                    board_lines = []
                    for i, q in enumerate(board_entries, 1):
                        if q.get("_is_campaign"):
                            ch = q["_chapter"]
                            diff = ch.get("difficulty", "normal")
                            stage_num = int(ch.get("stage", 0)) + 1
                            tag = f"👑 Campaign Ch.{stage_num}/3"
                            tag_col = "violet"
                        else:
                            diff = q.get("_difficulty", "normal")
                            tag = "⭐ Pre-made" if q["id"] in QuestLoaderCls._PROTECTED_QUESTS else "✨ Generated"
                            tag_col = "slate"
                        _lvl_rec = {"easy": "Lv.1+", "normal": "Lv.2+", "hard": "Lv.4+", "deadly": "Lv.6+"}
                        rec_lbl = _lvl_rec.get(str(diff or "normal").strip().lower(), "Lv.2+")
                        b_xp, b_gold = calculate_quest_bounty(diff)
                        board_lines.append(
                            f"{c(f'[{i}]', 'cyan', 'bold')} {c(q['name'], 'white', 'bold')}  {diff_badge(diff)} {c(rec_lbl, 'slate')}"
                        )
                        board_lines.append(
                            f"    {c(tag, tag_col)}  ·  {c(f'Bounty: +{b_xp} XP / +{b_gold}g', 'gold')}"
                        )
                        for d_line in wrap_lines(q.get("description", ""), width=66):
                            board_lines.append(f"    {c(d_line, 'slate')}")
                        if i < len(board_entries):
                            board_lines.append("")
                    board_lines.extend([
                        "---",
                        f"{c('[0]', 'slate', 'bold')} Return to Guildhall  {c('·  Type a quest name, #1-' + str(len(board_entries)) + ', or \"back\"', 'cyan')}",
                    ])
                    print("\n" + panel("📋 ADVENTURER'S GUILD QUEST BOARD", board_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))

                    while True:
                        try:
                            choice = input(f"\n   {c('Which contract will you take? (quest name, #1-' + str(len(board_entries)) + ', or back) >', 'emerald', 'bold')} ").strip()
                        except (EOFError, StopIteration):
                            chosen_quest = None
                            break
                        m_q = match_numbered_choice(
                            choice,
                            board_entries,
                            label_fn=lambda q: q["name"],
                            extra_fn=lambda q: ([q["id"].replace("_", " "), "campaign"] if q.get("_is_campaign") else [q["id"].replace("_", " ")]),
                        )
                        if m_q["status"] == "cancel":
                            chosen_quest = None
                            break
                        if m_q["status"] == "empty":
                            print(f"   {c('⚠️ Name a quest contract, pick #1–' + str(len(board_entries)) + ', or say back.', 'amber')}")
                            continue
                        if m_q["status"] == "out_of_range":
                            print(f"   {c('⚠️ No quest #' + str(m_q['number']) + ' on the board (choose 1–' + str(len(board_entries)) + ' or say back).', 'amber')}")
                            continue
                        if m_q["status"] == "ambiguous":
                            opts = ", ".join(f"[{idx+1}] {board_entries[idx]['name']}" for idx in m_q["indices"])
                            print(f"   {c(f'🤔 Several contracts match that — did you mean {opts}?', 'amber')}")
                            continue
                        if m_q["status"] != "match":
                            print(f"   {c('⚠️ Didn’t recognize that contract — type part of its name, #1–' + str(len(board_entries)) + ', or say back.', 'amber')}")
                            continue
                        cand = board_entries[m_q["index"]]
                        if _confirm_quest_level(cand):
                            chosen_quest = cand
                            break

                if chosen_quest is None:
                    continue

                launch_res = _launch_quest_from_hub(
                    chosen_quest, data_manager, llm_service, settings,
                    party, enemies, combat_memory, story_memory, global_state, world_lore,
                )
                if launch_res == "EXIT":
                    return "EXIT"

            else:
                print(
                    f"   {c('🤔 [HUB]', 'amber')} Try: {c('QUEST', 'white')} | {c('TALK', 'white')} | {c('SHOP', 'white')} | {c('REST', 'white')} |\n"
                    f"             {c('STATUS', 'white')} | {c('BAG', 'white')} | {c('JOURNAL', 'white')} | {c('HELP', 'white')} | {c('QUIT', 'white')}"
                )

        except KeyboardInterrupt:
            print("\n   Saving and shutting down...")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "EXIT"

    return "EXIT"
