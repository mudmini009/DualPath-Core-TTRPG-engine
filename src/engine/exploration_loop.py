"""Point-Crawl Dungeon Exploration Loop (navigation, traps/chests/shrines, puzzles & combat handoff)."""
import random
from typing import Optional
from src.engine._runtime import _INSPIRATION_PROMPTER, debug_print, is_debug_mode, resolve, set_debug_mode, set_proactive_inspiration
from src.engine.combat_loop import start_combat_loop as _default_start_combat
from src.engine.pre_combat_loop import run_pre_combat_encounter as _default_run_pre_combat
from src.engine.shared import (
    _handle_out_of_combat_use as _default_ooc_use,
    _inject_enemy_from_bestiary as _default_inject_bestiary,
    _parse_ascii_int,
    _print_inventory_panel as _default_print_inv,
    _print_status_panel as _default_print_status,
)
from src.logic.dungeon_objects import (
    check_trap_on_entry,
    disarm_trap,
    interact_chest,
    interact_shrine,
    reveal_room_trap,
)
from src.logic.enemy_factory import EnemyFactory
from src.logic.inspiration import (
    prepare_proactive_inspiration,
    prompt_inspiration_cli,
    resolve_d20_with_inspiration,
    try_grant_semantic_inspiration,
)
from src.logic.progression import (
    award_xp_and_gold,
    calculate_puzzle_reward,
    get_last_stand_dc,
)
from src.logic.rules_engine import RulesEngine
from src.logic.time_manager import TimeManager
from src.models.character import Condition, RechargeType, Stat, Zone
from src.router.exploration_router import (
    classify_exploration_intent_smart as _default_classify_explore,
    get_move_rejection_message,
    get_rest_rejection_message,
)
from src.services.data_manager import DataManager as _DefaultDataManager
from src.services.llm_service import LLMService as _DefaultLLMService
from src.services.quest_loader import QuestLoader as _DefaultQuestLoader
from src.ui.exploration_ui import (
    render_dungeon_map,
    render_exploration_dashboard,
    render_help,
    render_journal,
    render_last_stand_banner,
    render_level_up_banner,
    render_object_result_banner,
    render_trap_banner,
)
from src.ui.theme import STANDARD_PANEL_WIDTH, c, clear_status_line, diff_badge, dm_speech, panel, wrap_lines


def _pick_interactable(candidates: list, query_low: str, is_active_fn) -> Optional[dict]:
    """Selects the named chest/shrine matching `query_low`, defaulting to first active."""
    if not candidates:
        return None
    active = [obj for obj in candidates if is_active_fn(obj)] or candidates
    for obj in active:
        nm = str(obj.get("name", "")).strip().lower()
        if nm and nm in query_low:
            return obj
    stop = {"of", "the", "a", "an", "and", "to", "at", "in", "shrine", "chest", "coffer", "lockbox", "crate", "open", "pick", "force", "smash", "pray"}
    q_tokens = set(query_low.split()) - stop
    if q_tokens:
        scored = []
        for obj in active:
            o_tokens = set(str(obj.get("name", "")).lower().split()) - stop
            overlap = len(q_tokens & o_tokens)
            if overlap > 0:
                scored.append((overlap, obj))
        if scored:
            scored.sort(key=lambda pair: pair[0], reverse=True)
            return scored[0][1]
    return active[0]


def start_exploration_loop(
    data_path: str = "data/active/campaign_active.json",
    quest_id: str = "sample_dungeon",
    starting_node_id: str = None,
    resume_in_combat: bool = False,
) -> str:
    """
    Point-Crawl Exploration Loop.

    Handles MOVE, LOOK, REST, INTERACT, USE, STATUS, INVENTORY, JOURNAL, MAP, QUIT
    via natural-language routing + pure-Python guardrails.
    Combat is delegated to start_combat_loop().

    Returns: 'VICTORY' | 'DEFEAT' | 'EXIT' | 'HUB'
    """
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    LLMServiceCls = resolve("LLMService", _DefaultLLMService)
    QuestLoaderCls = resolve("QuestLoader", _DefaultQuestLoader)
    classify_explore_fn = resolve("classify_exploration_intent_smart", _default_classify_explore)
    start_combat_fn = resolve("start_combat_loop", _default_start_combat)
    pre_combat_fn = resolve("run_pre_combat_encounter", _default_run_pre_combat)
    inject_bestiary_fn = resolve("_inject_enemy_from_bestiary", _default_inject_bestiary)
    ooc_use_fn = resolve("_handle_out_of_combat_use", _default_ooc_use)
    print_status_fn = resolve("_print_status_panel", _default_print_status)
    print_inv_fn = resolve("_print_inventory_panel", _default_print_inv)
    dbg = resolve("debug_print", debug_print)

    data_manager = DataManagerCls(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    if not party:
        print("   ❌ No party data found.")
        return "EXIT"

    try:
        llm_service = LLMServiceCls(settings=settings)
    except Exception as e:
        print(f"   ❌ LLM Service failed: {e}")
        return "EXIT"

    saved_instance = data_manager.load_quest_state(quest_id)
    quest_data = saved_instance if saved_instance else QuestLoaderCls.load_quest(quest_id)
    if not quest_data:
        print(f"   ❌ Quest '{quest_id}' could not be loaded.")
        return "HUB"
    q_diff_init = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
    default_max_rests = 3 if str(q_diff_init).strip().lower() == "deadly" else 2
    quest_data.setdefault("short_rests_max", default_max_rests)
    quest_data.setdefault("short_rests_remaining", default_max_rests)

    nodes_dict = quest_data.get("nodes", {})
    was_active_quest = global_state.get("current_quest_id") == quest_id
    saved_node = global_state.get("current_node_id") if was_active_quest else None
    candidate_node = starting_node_id or saved_node or QuestLoaderCls.get_entrance_node_id(quest_data)
    current_node_id = candidate_node if candidate_node in nodes_dict else QuestLoaderCls.get_entrance_node_id(quest_data)
    global_state["current_quest_id"] = quest_id
    global_state["current_node_id"] = current_node_id
    global_state["current_phase"] = "COMBAT" if (resume_in_combat and enemies) else "EXPLORATION"
    global_state["is_in_combat"] = bool(resume_in_combat and enemies)

    set_debug_mode(settings.get("engine", {}).get("debug_mode", False))

    quest_name = quest_data.get("name", quest_id)
    player = party[0]

    def _apply_combat_resolution(combat_res: str, active_node_id: str, prev_node_id: str):
        nonlocal party, player, enemies, combat_memory, story_memory, global_state, world_lore
        party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
        if party:
            player = party[0]
        global_state["current_node_id"] = active_node_id
        global_state["current_quest_id"] = quest_id

        if combat_res == "EXIT":
            global_state["current_phase"] = "COMBAT"
            global_state["is_in_combat"] = bool(enemies)
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "EXIT"
        if combat_res == "DEFEAT":
            global_state["current_phase"] = "COMBAT"
            global_state["is_in_combat"] = False
            enemies = []
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "DEFEAT"
        if combat_res == "RESTART":
            global_state["current_phase"] = "EXPLORATION"
            global_state["is_in_combat"] = False
            for p in party:
                p.zone = Zone.NEAR
                p.reset_turn()
            return None

        global_state["current_phase"] = "EXPLORATION"
        global_state["is_in_combat"] = False
        for p in party:
            p.zone = Zone.NEAR
            p.reset_turn()
            p.used_last_stand = False

        resolved_node = QuestLoaderCls.get_node(quest_data, active_node_id) or {}
        if combat_res == "VICTORY":
            enemies = []
            cleared_by = str(global_state.pop("last_combat_cleared_by", "") or "combat")
            QuestLoaderCls.mark_cleared(quest_data, active_node_id)
            if resolved_node:
                resolved_node["cleared_by"] = cleared_by
            data_manager.save_quest_state(quest_id, quest_data)

            world_lore = data_manager.load_lore()
            clues = QuestLoaderCls.get_discovered_lore(quest_data)
            print("   Narrating aftermath...", end="\r")
            cleared_narration = llm_service.narrate_node_cleared(
                resolved_node, world_lore, cleared_by=cleared_by,
                story_memory=story_memory, active_clues=clues, global_state=global_state,
            )
            clear_status_line()
            dm_speech(cleared_narration, label="DM — ROOM CLEARED")
            DataManagerCls.append_to_log(f"[CLEARED] {resolved_node.get('name', active_node_id)}\n[DM] {cleared_narration}\n")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            if QuestLoaderCls.is_quest_complete(quest_data):
                global_state["_climax_choice_pending"] = True
                if resolved_node and resolved_node.get("event_type") == "boss":
                    b_tag = resolved_node.get("enemy_tag") or resolved_node.get("name", "")
                    if b_tag:
                        global_state["last_quest_boss"] = str(b_tag).replace("_", " ").title()
                print("\n" + panel(
                    "🏆 QUEST COMPLETE",
                    [
                        c(quest_name, "gold", "bold"),
                        c("All objectives cleared! Returning to the Adventurer's Guild...", "slate"),
                    ],
                    width=STANDARD_PANEL_WIDTH,
                    tone="emerald",
                ) + "\n")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "VICTORY"
        elif combat_res == "FLED":
            enemies = []
            retreat_id = prev_node_id or QuestLoaderCls.get_entrance_node_id(quest_data) or active_node_id
            global_state["current_node_id"] = retreat_id
            retreat_node = QuestLoaderCls.get_node(quest_data, retreat_id)
            retreat_name = retreat_node.get("name", retreat_id) if retreat_node else retreat_id
            print(f"   💨 [SYSTEM] You escaped back to {retreat_name}. Catch your breath or choose another route.")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        return None

    def _resolve_exploration_ko(source_label: str) -> Optional[str]:
        nonlocal party, enemies, combat_memory, story_memory, global_state
        if player.hp > 0 and player.condition not in (Condition.UNCONSCIOUS, Condition.DEAD):
            return None
        q_diff_ls = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
        ls_dc = get_last_stand_dc(q_diff_ls)
        if player.condition == Condition.UNCONSCIOUS and not getattr(player, "used_last_stand", False):
            ls_res = RulesEngine.resolve_last_stand(player, dc=ls_dc)
            render_last_stand_banner(player, ls_res)
            story_memory.append(f"[LAST STAND] {ls_res['message']} ({source_label})")
            DataManagerCls.append_to_log(f"[LAST STAND] {ls_res['message']} ({source_label})")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        if player.hp <= 0 or player.condition in (Condition.UNCONSCIOUS, Condition.DEAD):
            global_state["is_in_combat"] = False
            enemies = []
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            data_manager.save_quest_state(quest_id, quest_data)
            return "DEFEAT"
        return None

    def _handle_exploration_interact(active_node: dict, interact_query: str) -> Optional[str]:
        low = str(interact_query or "").lower()
        trap = active_node.get("trap") if isinstance(active_node.get("trap"), dict) else None
        objs = [o for o in (active_node.get("interactables") or []) if isinstance(o, dict)]
        chests = [o for o in objs if o.get("kind") == "chest"]
        shrines = [o for o in objs if o.get("kind") == "shrine"]

        trap_active = bool(trap and not trap.get("disarmed") and not trap.get("triggered"))
        active_chest = _pick_interactable(chests, low, lambda o: not o.get("opened") and not o.get("broken"))
        active_shrine = _pick_interactable(shrines, low, lambda o: not o.get("used"))

        wants_trap = any(w in low for w in ("disarm", "disable", "defuse", "trap", "wire", "vent", "glyph", "dart"))
        if trap and str(trap.get("name", "")).lower() in low:
            wants_trap = True
        wants_shrine = any(w in low for w in ("shrine", "pray", "kneel", "bless", "altar", "touch"))
        if shrines and any(str(s.get("name", "")).lower() in low for s in shrines):
            wants_shrine = True
        wants_chest = any(w in low for w in ("chest", "coffer", "lockbox", "crate", "reliquary", "strongbox", "open", "unlock", "pick", "force", "smash", "pry", "loot"))
        if chests and any(str(ch.get("name", "")).lower() in low for ch in chests):
            wants_chest = True

        action_kind = None
        if wants_trap:
            action_kind = "trap"
        elif wants_shrine:
            action_kind = "shrine"
        elif wants_chest:
            action_kind = "chest"
        elif trap_active and trap.get("detected"):
            action_kind = "trap"
        elif active_chest and not active_chest.get("opened") and not active_chest.get("broken"):
            action_kind = "chest"
        elif active_shrine and not active_shrine.get("used"):
            action_kind = "shrine"
        elif chests:
            action_kind = "chest"
        elif shrines:
            action_kind = "shrine"
        elif trap:
            action_kind = "trap"

        if action_kind == "trap":
            d_res = disarm_trap(player, active_node)
            if d_res.get("outcome") == "none":
                print(f"   💥 {c(d_res.get('message', 'There is no active trap here.'), 'slate')}")
                return None
            if d_res["outcome"] == "disarmed":
                dxp_txt = f"+{d_res['xp']} XP"
                dgld_txt = f"+{d_res['gold']}g"
                body = [
                    f"Trap     : {c(d_res['trap'].get('name', 'Dungeon Trap'), 'white', 'bold')}",
                    f"Roll     : 1d20({d_res['roll']}) -> {c(str(d_res['total']), 'emerald', 'bold')} vs DC {d_res['dc']}",
                    f"Reward   : {c(dxp_txt, 'cyan', 'bold')}  ·  🪙 {c(dgld_txt, 'gold', 'bold')} (Purse: {player.gold}g)",
                ]
                render_object_result_banner("💥 TRAP DISARMED", body, tone="emerald")
                DataManagerCls.append_to_log(f"[TRAP DISARMED] {d_res['trap'].get('name', 'Trap')} (+{d_res['xp']} XP, +{d_res['gold']}g)")
                story_memory.append(f"[TRAP] Disarmed {d_res['trap'].get('name', 'trap')} in {active_node.get('name', 'room')}.")
                if d_res.get("prog") and d_res["prog"].get("leveled_up"):
                    render_level_up_banner(player, d_res["prog"])
                    story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                data_manager.save_quest_state(quest_id, quest_data)
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return None

            render_trap_banner(player, d_res["trap"], {**d_res, "event": "triggered"})
            sr = d_res.get("save_result") or {}
            DataManagerCls.append_to_log(
                f"[TRAP TRIGGERED] Failed disarm of {d_res['trap'].get('name', 'Trap')} (-{sr.get('damage_taken', 0)} HP)"
            )
            story_memory.append(f"[TRAP] Failed to disarm {d_res['trap'].get('name', 'trap')} in {active_node.get('name', 'room')}.")
            data_manager.save_quest_state(quest_id, quest_data)
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return _resolve_exploration_ko(d_res["trap"].get("name", "Dungeon Trap"))

        if action_kind == "chest":
            if not active_chest:
                print(f"   🧰 {c('There is no treasure chest in this room.', 'slate')}")
                return None
            mode = "force" if any(w in low for w in ("force", "smash", "pry", "break")) else "pick"
            c_res = interact_chest(player, active_chest, mode=mode)
            if c_res.get("reason") in ("opened", "broken", "invalid"):
                print(f"   🧰 {c(c_res.get('message', 'Chest cannot be opened.'), 'slate')}")
                return None
            chest_name = active_chest.get("name", "Treasure Chest")
            if c_res["ok"]:
                loot_str = ", ".join(c_res["loot_items"]) if c_res["loot_items"] else "None"
                cgld_txt = f"+{c_res['loot_gold']}g"
                cxp_txt = f"+{c_res['xp']} XP"
                body = [
                    f"Action   : {mode.upper()} ({c_res['stat']}) · 1d20({c_res['roll']}) -> {c(str(c_res['total']), 'emerald', 'bold')} vs DC {c_res['dc']}",
                    f"Loot     : 🎁 {c(loot_str, 'white', 'bold')}",
                    f"Treasure : 🪙 {c(cgld_txt, 'gold', 'bold')}  ·  {c(cxp_txt, 'cyan', 'bold')} (Purse: {player.gold}g)",
                ]
                render_object_result_banner(f"🧰 {chest_name.upper()} OPENED", body, tone="gold")
                DataManagerCls.append_to_log(f"[CHEST OPENED] {chest_name}: {loot_str}, +{c_res['loot_gold']}g, +{c_res['xp']} XP")
                story_memory.append(f"[LOOT] Unlocked {chest_name} in {active_node.get('name', 'room')} (+{c_res['loot_gold']}g).")
                if c_res.get("prog") and c_res["prog"].get("leveled_up"):
                    render_level_up_banner(player, c_res["prog"])
                    story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                data_manager.save_quest_state(quest_id, quest_data)
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return None

            body = [
                f"Attempt  : {mode.upper()} ({c_res['stat']}) · 1d20({c_res['roll']}) -> {c(str(c_res['total']), 'crimson', 'bold')} vs DC {c_res['dc']}",
            ]
            sr = c_res.get("save_result")
            if sr:
                save_tag = c("SAVED (Half Dmg)", "emerald") if sr.get("success") else c("FAILED SAVE", "crimson", "bold")
                body.append(
                    f"💥 Trap  : {save_tag} · {sr.get('stat', 'PHYS')} Save {sr.get('total', 0)} vs DC {sr.get('dc', 12)} (-{sr.get('damage_taken', 0)} HP, HP: {player.hp}/{player.max_hp})"
                )
            if c_res.get("jammed"):
                body.append(c("🔒 The lock mechanism jams shut permanently!", "crimson", "bold"))
            else:
                body.append(c(f"Attempts used: {c_res['attempts']}/2 — try 'pick' or 'force' again.", "amber"))
            tone = "crimson" if (sr or c_res.get("jammed")) else "amber"
            render_object_result_banner(f"🧰 {chest_name.upper()} — FAILED", body, tone=tone)
            DataManagerCls.append_to_log(f"[CHEST FAILED] {chest_name} via {mode} ({c_res['total']} vs DC {c_res['dc']})")
            data_manager.save_quest_state(quest_id, quest_data)
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            if sr:
                return _resolve_exploration_ko(f"{chest_name} Trap")
            return None

        if action_kind == "shrine":
            if not active_shrine:
                print(f"   🔮 {c('There is no blessing shrine in this chamber.', 'slate')}")
                return None
            s_res = interact_shrine(player, active_shrine)
            if s_res.get("reason") in ("used", "invalid"):
                print(f"   🔮 {c(s_res.get('message', 'Shrine already used.'), 'slate')}")
                return None
            shrine_name = active_shrine.get("name", "Shrine")
            if s_res["outcome"] == "backlash":
                sr = s_res.get("save_result") or {}
                body = [
                    f"Communion : {s_res['stat']} check 1d20({s_res['roll']}) -> Critical Fumble!",
                    f"Backlash  : MENT Save {sr.get('total', 0)} vs DC {sr.get('dc', 10)} (-{sr.get('damage_taken', 0)} HP, HP: {player.hp}/{player.max_hp})",
                ]
                render_object_result_banner(f"🔮 {shrine_name.upper()} — BACKLASH", body, tone="crimson")
                DataManagerCls.append_to_log(f"[SHRINE BACKLASH] {shrine_name} (-{sr.get('damage_taken', 0)} HP)")
                data_manager.save_quest_state(quest_id, quest_data)
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return _resolve_exploration_ko(shrine_name)

            eff_str = " · ".join(s_res["effects"]) if s_res["effects"] else active_shrine.get("summary", "Divine Favor")
            title_lbl = "✨ SHRINE BLESSING BESTOWED" if s_res["outcome"] == "blessing" else "✨ MINOR SHRINE FAVOR"
            sxp_txt = f"+{s_res['xp']} XP"
            body = [
                f"Shrine    : {c(shrine_name, 'white', 'bold')}",
                f"Devotion  : {s_res['stat']} 1d20({s_res['roll']}) -> {c(str(s_res['total']), 'emerald', 'bold')} vs DC {s_res['dc']}",
                f"Blessings : {c(eff_str, 'violet', 'bold')}  ·  {c(sxp_txt, 'cyan', 'bold')}",
            ]
            render_object_result_banner(title_lbl, body, tone="violet")
            DataManagerCls.append_to_log(f"[SHRINE] {shrine_name}: {eff_str} (+{s_res['xp']} XP)")
            story_memory.append(f"[SHRINE] Received {shrine_name}'s blessing ({eff_str}).")
            if s_res.get("prog") and s_res["prog"].get("leveled_up"):
                render_level_up_banner(player, s_res["prog"])
                story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
            data_manager.save_quest_state(quest_id, quest_data)
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return None

        print(f"   🤔 {c('There are no interactive traps, chests, or shrines to use here.', 'slate')}")
        return None

    q_diff = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
    mode_tag = "RESUMING QUEST" if was_active_quest else "ENTERING DUNGEON"
    print("\n" + panel(
        f"🧭 {mode_tag}",
        [f"{c(quest_name, 'white', 'bold')}  {diff_badge(q_diff)}"],
        width=STANDARD_PANEL_WIDTH,
        tone="cyan",
    ))

    DataManagerCls.append_phase_header("EXPLORATION", quest_name)
    previous_node_id = None

    if resume_in_combat and enemies:
        combat_result = start_combat_fn(data_path=data_path)
        outcome = _apply_combat_resolution(combat_result, current_node_id, previous_node_id)
        if outcome:
            return outcome
    else:
        current_node = QuestLoaderCls.get_node(quest_data, current_node_id)
        if current_node and not current_node.get("visited", False):
            QuestLoaderCls.mark_visited(quest_data, current_node_id)
            data_manager.save_quest_state(quest_id, quest_data)
            if current_node.get("lore_fragment"):
                for ln in wrap_lines(f"📜 [CODEX] Discovered lore clue in {current_node.get('name', current_node_id)}! (Type 'journal' to review.)", width=70):
                    print(f"   {ln}")

        active_clues = QuestLoaderCls.get_discovered_lore(quest_data)
        if current_node:
            print(f"   {c('✨ Narrating room...', 'slate')}", end="\r", flush=True)
            narration = llm_service.narrate_room_entry(
                current_node, world_lore, story_memory, quest_data=quest_data,
                active_clues=active_clues, global_state=global_state,
            )
            clear_status_line()
            dm_speech(narration, label=f"DM — {current_node.get('name', 'Entrance')}")
            DataManagerCls.append_to_log(f"[EXPLORATION] Entered: {current_node.get('name')}\n[DM] {narration}\n")

        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    _insp_tok = _INSPIRATION_PROMPTER.set(prompt_inspiration_cli) if _INSPIRATION_PROMPTER.get() is None else None
    try:
     while True:
        set_proactive_inspiration(False)
        try:
            if party:
                player = party[0]
            current_node = QuestLoaderCls.get_node(quest_data, global_state["current_node_id"])
            if not current_node:
                print(f"   ❌ Node '{global_state['current_node_id']}' not found in quest data.")
                return "EXIT"

            render_exploration_dashboard(
                party,
                current_node,
                global_state,
                quest_name,
                quest_data=quest_data,
                previous_node_id=previous_node_id,
            )
            print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
            user_input = input()

            if not user_input.strip():
                continue

            DataManagerCls.append_to_log(f"[{player.name}] {user_input}")

            user_input, use_proactive_insp, skip_turn = prepare_proactive_inspiration(user_input, player)
            if skip_turn or not user_input.strip():
                continue
            set_proactive_inspiration(use_proactive_insp)

            stripped = user_input.strip()
            if stripped.lower() == 'debug':
                set_debug_mode(not is_debug_mode())
                print(f"   🔧 Debug Mode is now {'ON' if is_debug_mode() else 'OFF'}")
                continue

            choice_num = _parse_ascii_int(stripped)
            if choice_num is not None:
                connected = current_node.get("connected_to", [])
                entrance_id = QuestLoaderCls.get_entrance_node_id(quest_data)
                if choice_num == 0 and global_state.get("current_node_id") == entrance_id:
                    intent = {"type": "EXIT_HUB", "raw_target": ""}
                elif 1 <= choice_num <= len(connected):
                    intent = {"type": "MOVE", "raw_target": connected[choice_num - 1]}
                else:
                    if connected:
                        print(f"   ⚠️  Enter an exit number between 1 and {len(connected)}, or type 'help'.")
                    else:
                        print("   ⚠️  No numbered exits available here. Type 'help' to see commands.")
                    continue
            else:
                low_clean = stripped.lower().rstrip("?!.")
                _instant_cmds = {
                    "look", "l", "rest", "camp", "sleep", "quest", "quests", "status", "stats",
                    "sheet", "inventory", "inv", "bag", "pack", "items", "journal", "codex",
                    "lore", "map", "m", "help", "h", "?", "what do i do", "what can i do",
                    "hub", "leave dungeon", "return to guild", "quit", "exit", "q",
                    "disarm", "open", "pick", "force", "smash", "pray", "back", "go back",
                }
                if low_clean not in _instant_cmds:
                    print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)
                intent = classify_explore_fn(
                    user_input,
                    current_node,
                    quest_data=quest_data,
                    settings=settings,
                    previous_node_id=previous_node_id,
                )
                clear_status_line()
            intent_type = intent["type"]
            dbg(f"   🤖 [Router] type:{intent_type} | target:{intent.get('raw_target', '')}")

            if intent_type == "QUIT" or stripped.lower() in ["exit", "quit", "q"]:
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "EXIT"

            if intent_type == "EXIT_HUB" or stripped.lower() in ["hub", "return to guild", "leave"]:
                entrance = QuestLoaderCls.get_entrance_node_id(quest_data)
                if global_state["current_node_id"] == entrance:
                    print("   🏠 [SYSTEM] You head back to the Adventurer's Guild.")
                    global_state["current_phase"] = "HUB"
                    global_state["current_quest_id"] = "hub"
                    global_state["current_node_id"] = "hub_main"
                    global_state.pop("_climax_choice_pending", None)
                    for p in party:
                        p.temp_buffs = {}
                        p.used_last_stand = False
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                    return "HUB"
                print("   🛑 [SYSTEM] You can't leave from here — find your way back to the entrance first.")
                continue

            elif intent_type == "LOOK":
                revealed_trap = reveal_room_trap(current_node)
                if revealed_trap:
                    data_manager.save_quest_state(quest_id, quest_data)
                    print(
                        f"   💥 {c('[PERCEPTION]', 'amber', 'bold')} Your search uncovers a hidden trap: "
                        f"{c(revealed_trap.get('name', 'Dungeon Trap'), 'white', 'bold')} "
                        f"(Disarm DC {revealed_trap.get('disarm_dc', 12)} · type 'disarm' or watch your step)!"
                    )
                    DataManagerCls.append_to_log(f"[TRAP SPOTTED] Search revealed {revealed_trap.get('name', 'Trap')} in {current_node.get('name', '')}")
                print(f"   {c('🔍 Examining surroundings...', 'slate')}", end="\r", flush=True)
                world_lore = data_manager.load_lore()
                active_clues = QuestLoaderCls.get_discovered_lore(quest_data)
                narration = llm_service.narrate_exploration_look(
                    current_node, world_lore, quest_data=quest_data,
                    story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                    focus_target=intent.get("raw_target", ""),
                )
                clear_status_line()
                dm_speech(narration, label=f"DM — {current_node.get('name', 'Inspect')}")
                DataManagerCls.append_to_log(f"[LOOK] {narration}")

            elif intent_type == "INTERACT":
                interact_query = f"{intent.get('raw_target', '')} {stripped}".strip()
                interact_res = _handle_exploration_interact(current_node, interact_query)
                if interact_res == "DEFEAT":
                    return "DEFEAT"

            elif intent_type == "USE":
                ooc_use_fn(
                    player, intent.get("raw_target", ""), data_manager,
                    party, enemies, combat_memory, story_memory, global_state, settings,
                    llm_service=llm_service,
                )

            elif intent_type == "REST":
                rejection = get_rest_rejection_message(current_node)
                if rejection:
                    print(f"   {rejection}")
                    DataManagerCls.append_to_log(f"[SYSTEM] REST blocked: {rejection}")
                else:
                    max_r = int(quest_data.get("short_rests_max", 2))
                    rests_left = int(quest_data.get("short_rests_remaining", max_r))
                    needs_rest = any(
                        p.condition == Condition.UNCONSCIOUS
                        or (p.condition != Condition.DEAD and (p.hp < p.max_hp or p.condition != Condition.NORMAL))
                        or any(a.recharge_type == RechargeType.SHORT_REST and a.current_uses < a.max_uses for a in (getattr(p, "abilities", []) or []))
                        for p in party
                    )
                    if not needs_rest:
                        print("   💤 [SYSTEM] You are already at full strength — camp supply was NOT spent.")
                    elif rests_left <= 0:
                        msg = f"🛑 [SYSTEM] No camp supplies left for this delve ({max_r}/{max_r} Short Rests used). Drink potions, use skills, or return to the Guild for a Long Rest."
                        print(f"   {msg}")
                        DataManagerCls.append_to_log(f"[SYSTEM] {msg}")
                    else:
                        quest_data["short_rests_remaining"] = rests_left - 1
                        data_manager.save_quest_state(quest_id, quest_data)
                        rest_log = TimeManager.apply_short_rest(party, global_state)
                        for idx, r_ln in enumerate(wrap_lines(f"{rest_log} (Short Rests left: {quest_data['short_rests_remaining']}/{max_r})", width=68)):
                            pref = "   💤 [SYSTEM] " if idx == 0 else "               "
                            print(f"{pref}{r_ln}")
                        depleted_lr = [a.name for a in getattr(player, "abilities", []) if a.recharge_type == RechargeType.LONG_REST and a.current_uses < a.max_uses]
                        if depleted_lr:
                            print(f"   {c('💡 Note: Long Rest skills (' + ', '.join(depleted_lr) + ') recharge at the Guildhall.', 'slate')}")
                        DataManagerCls.append_to_log(f"[SYSTEM] {rest_log} (Rests left: {quest_data['short_rests_remaining']}/{max_r})")
                        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            elif intent_type == "STATUS":
                print_status_fn(player)

            elif intent_type == "INVENTORY":
                print_inv_fn(player)

            elif intent_type == "JOURNAL":
                world_lore = data_manager.load_lore()
                clues = QuestLoaderCls.get_discovered_lore(quest_data, limit=0)
                render_journal(
                    world_lore=world_lore,
                    story_memory=story_memory,
                    global_state=global_state,
                    discovered_clues=clues,
                )

            elif intent_type == "MAP":
                render_dungeon_map(quest_data, global_state["current_node_id"])

            elif intent_type == "HELP":
                render_help("exploration")

            elif intent_type == "MERCHANT":
                print("   🪙 [SYSTEM] The Guild Quartermaster only operates back at the Adventurer's Guildhall.")

            elif intent_type == "MOVE":
                raw_target = intent.get("raw_target", "").strip()
                if not raw_target:
                    connected = current_node.get("connected_to", [])
                    exits_hint = " | ".join(
                        (QuestLoaderCls.get_node(quest_data, nid) or {}).get("name", nid)
                        for nid in connected
                    )
                    print(f"   ⚠️  Where do you want to go? Exits: {exits_hint or 'None'}")
                    continue

                if raw_target.lower() in ("back", "previous", "previous room", "return") and previous_node_id:
                    target_node_id = previous_node_id
                else:
                    target_node_id = QuestLoaderCls.resolve_move_target(raw_target, current_node, quest_data)

                if not target_node_id:
                    rejection_msg = get_move_rejection_message(raw_target, current_node, quest_data=quest_data)
                    print(f"   {rejection_msg}")
                    DataManagerCls.append_to_log(f"[SYSTEM] Invalid MOVE blocked: '{raw_target}'")
                    continue

                target_node_data = QuestLoaderCls.get_node(quest_data, target_node_id)
                is_current_puzzle = current_node.get("event_type") == "puzzle" and not current_node.get("cleared", True)
                is_backtrack = (target_node_id == previous_node_id) or bool((target_node_data or {}).get("visited", False))
                if is_current_puzzle and not is_backtrack:
                    obs = current_node.get("puzzle_obstacle", "The obstacle")
                    for idx, p_ln in enumerate(wrap_lines(f"🧩 [SYSTEM] You can't push forward yet — overcome '{obs}' first (or retreat back).", width=72)):
                        print(f"   {p_ln}")
                    DataManagerCls.append_to_log(f"[SYSTEM] MOVE forward blocked by uncleared puzzle: {obs}")
                    continue

                required_item = (target_node_data or {}).get("required_item")
                if required_item and required_item not in (player.inventory or []):
                    print(f"   🔒 [SYSTEM] This path requires '{required_item}'. Check your inventory.")
                    DataManagerCls.append_to_log(f"[SYSTEM] MOVE blocked: missing '{required_item}'")
                    continue

                new_node = QuestLoaderCls.get_node(quest_data, target_node_id)
                if not new_node:
                    print(f"   ❌ [SYSTEM] Node data missing for '{target_node_id}'.")
                    continue

                previous_node_id = current_node.get("node_id", global_state["current_node_id"])
                global_state["current_node_id"] = target_node_id
                print(f"   🚶 [SYSTEM] Moving to: {new_node['name']}...")

                if not new_node.get("visited", False):
                    QuestLoaderCls.mark_visited(quest_data, target_node_id)
                    data_manager.save_quest_state(quest_id, quest_data)
                    if new_node.get("lore_fragment"):
                        for ln in wrap_lines(f"📜 [CODEX] Discovered lore clue in {new_node['name']}! (Type 'journal' to review.)", width=70):
                            print(f"   {ln}")

                    granted = new_node.get("grants_item")
                    is_locked_behind_puzzle = new_node.get("event_type") == "puzzle" and not new_node.get("cleared", False)
                    if granted and not is_locked_behind_puzzle and granted not in (player.inventory or []):
                        player.inventory = player.inventory or []
                        player.inventory.append(granted)
                        print(f"   🎁 [SYSTEM] You found: {granted}")
                        DataManagerCls.append_to_log(f"[ITEM] Found: {granted}")
                        story_memory.append(f"[ITEM] Found '{granted}' in {new_node['name']}.")

                print(f"   {c('✨ Narrating room...', 'slate')}", end="\r", flush=True)
                active_clues = QuestLoaderCls.get_discovered_lore(quest_data)
                room_narration = llm_service.narrate_room_entry(
                    new_node, world_lore, story_memory, quest_data=quest_data,
                    active_clues=active_clues, global_state=global_state,
                )
                clear_status_line()
                dm_speech(room_narration, label=f"DM — {new_node.get('name', 'Room')}")
                DataManagerCls.append_to_log(f"[MOVE] -> {new_node['name']}\n[DM] {room_narration}\n")

                trap_res = check_trap_on_entry(player, new_node)
                if trap_res:
                    render_trap_banner(player, trap_res["trap"], trap_res)
                    data_manager.save_quest_state(quest_id, quest_data)
                    if trap_res["event"] == "spotted":
                        DataManagerCls.append_to_log(
                            f"[TRAP SPOTTED] {trap_res['trap'].get('name', 'Trap')} in {new_node['name']}"
                        )
                    elif trap_res["event"] == "triggered":
                        sr = trap_res.get("save_result") or {}
                        DataManagerCls.append_to_log(
                            f"[TRAP TRIGGERED] {trap_res['trap'].get('name', 'Trap')} in {new_node['name']} (-{sr.get('damage_taken', 0)} HP)"
                        )
                        story_memory.append(
                            f"[TRAP] Triggered {trap_res['trap'].get('name', 'trap')} in {new_node['name']}."
                        )
                        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                        ko_res = _resolve_exploration_ko(trap_res["trap"].get("name", "Dungeon Trap"))
                        if ko_res == "DEFEAT":
                            return "DEFEAT"

                event_type = new_node.get("event_type", "safe")
                is_combat_node = event_type in ("combat", "boss")
                is_puzzle_node = event_type == "puzzle"
                is_uncleared = not new_node.get("cleared", True)

                if is_puzzle_node and is_uncleared:
                    obstacle = new_node.get("puzzle_obstacle", "An obstacle blocks your path.")
                    default_puzzle_dc = settings.get("exploration", {}).get("default_puzzle_dc", 14)
                    base_dc = new_node.get("puzzle_base_dc", default_puzzle_dc)
                    print(panel(
                        "🧩 OBSTACLE DETECTED",
                        wrap_lines(obstacle, width=64) + ["---"] + [
                            c(ln, "amber") for ln in wrap_lines(
                                f"Describe how you overcome it (Roll Check DC {base_dc}). Type 'back' or [exit#] to retreat.",
                                width=66,
                            )
                        ],
                        width=STANDARD_PANEL_WIDTH,
                        tone="amber",
                    ))
                    DataManagerCls.append_to_log(f"[PUZZLE] Encountered: {obstacle}")
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                elif is_combat_node and is_uncleared:
                    enemies = EnemyFactory.create_encounter(
                        new_node,
                        player,
                        quest_data=quest_data,
                        bestiary_fallback_fn=inject_bestiary_fn,
                    )

                    if not enemies:
                        print("   ⚠️  No valid enemy found — skipping combat.")
                        continue

                    if len(enemies) > 1:
                        minion_names = ", ".join(e.name for e in enemies[1:])
                        display_name = f"{enemies[0].name} (with {minion_names})"
                    else:
                        display_name = enemies[0].name

                    approach_outcome = "charge"
                    if settings.get("exploration", {}).get("pre_combat_encounter", True):
                        pre_res = pre_combat_fn(
                            player=player,
                            enemies=enemies,
                            node=new_node,
                            quest_data=quest_data,
                            data_manager=data_manager,
                            llm_service=llm_service,
                            party=party,
                            combat_memory=combat_memory,
                            story_memory=story_memory,
                            global_state=global_state,
                            world_lore=world_lore,
                            active_clues=active_clues,
                            previous_node_id=previous_node_id,
                            settings=settings,
                        )
                        pre_status = pre_res.get("status")
                        if pre_status == "EXIT":
                            global_state["current_node_id"] = previous_node_id or target_node_id
                            global_state["current_phase"] = "EXPLORATION"
                            global_state["is_in_combat"] = False
                            enemies = []
                            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                            return "EXIT"
                        if pre_status == "RETREAT":
                            retreat_id = previous_node_id or QuestLoaderCls.get_entrance_node_id(quest_data) or target_node_id
                            global_state["current_node_id"] = retreat_id
                            enemies = []
                            retreat_node = QuestLoaderCls.get_node(quest_data, retreat_id) or {}
                            retreat_name = retreat_node.get("name", retreat_id)
                            print(f"   ↩ [SYSTEM] Pulled back quietly to {retreat_name}.")
                            DataManagerCls.append_to_log(f"[PRE-COMBAT RETREAT] Withdrew from {new_node['name']} to {retreat_name}")
                            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                            continue
                        if pre_status == "NODE_CLEARED":
                            cleared_by = pre_res.get("cleared_by", "stealth")
                            QuestLoaderCls.mark_cleared(quest_data, target_node_id)
                            new_node["cleared_by"] = cleared_by
                            data_manager.save_quest_state(quest_id, quest_data)
                            if pre_res.get("prog") and pre_res["prog"].get("leveled_up"):
                                render_level_up_banner(player, pre_res["prog"])
                                story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                            print(f"   {c('✨ Narrating aftermath...', 'slate')}", end="\r", flush=True)
                            cleared_narration = llm_service.narrate_node_cleared(
                                new_node, world_lore, cleared_by=cleared_by,
                                story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                            )
                            clear_status_line()
                            lbl = "DM — SLIPPED PAST UNSEEN" if cleared_by == "stealth" else "DM — PARLEY SETTLED"
                            dm_speech(cleared_narration, label=lbl)
                            DataManagerCls.append_to_log(f"[CLEARED:{cleared_by.upper()}] {new_node['name']}\n[DM] {cleared_narration}\n")
                            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                            if QuestLoaderCls.is_quest_complete(quest_data):
                                global_state["_climax_choice_pending"] = True
                                if new_node and new_node.get("event_type") == "boss":
                                    b_tag = new_node.get("enemy_tag") or new_node.get("name", "")
                                    if b_tag:
                                        global_state["last_quest_boss"] = str(b_tag).replace("_", " ").title()
                                print("\n" + panel(
                                    "🏆 QUEST COMPLETE",
                                    [
                                        c(quest_name, "gold", "bold"),
                                        c("All objectives resolved! Returning to the Adventurer's Guild...", "slate"),
                                    ],
                                    width=STANDARD_PANEL_WIDTH,
                                    tone="emerald",
                                ) + "\n")
                                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                                return "VICTORY"
                            continue
                        approach_outcome = pre_res.get("pre_combat_mode", "charge")

                    print(f"   {c('⚔️  Rolling initiative...', 'slate')}", end="\r", flush=True)
                    try:
                        encounter_narration = llm_service.narrate_encounter_start(
                            new_node, display_name, world_lore,
                            story_memory=story_memory, active_clues=active_clues,
                            global_state=global_state, approach_outcome=approach_outcome,
                        )
                    except TypeError:
                        encounter_narration = llm_service.narrate_encounter_start(
                            new_node, display_name, world_lore,
                            story_memory=story_memory, active_clues=active_clues,
                            global_state=global_state,
                        )
                    clear_status_line()
                    dm_speech(encounter_narration, label=f"⚔️ ENCOUNTER — {display_name}")
                    DataManagerCls.append_to_log(f"[ENCOUNTER] {display_name} in {new_node['name']}\n[DM] {encounter_narration}\n")

                    spent_ls_on_entry = bool(trap_res and trap_res.get("event") == "triggered" and player.used_last_stand)
                    for p in party:
                        p.zone = Zone.NEAR
                        p.reset_turn()
                        if p is player and spent_ls_on_entry:
                            p.used_last_stand = True
                        else:
                            p.used_last_stand = False
                    global_state["current_phase"] = "COMBAT"
                    global_state["is_in_combat"] = True
                    global_state["pre_combat_mode"] = approach_outcome
                    DataManagerCls.append_phase_header("COMBAT", display_name)
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                    combat_result = start_combat_fn(data_path=data_path)

                    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
                    if party:
                        player = party[0]
                    global_state["current_phase"] = "EXPLORATION"
                    global_state["is_in_combat"] = False
                    global_state["current_node_id"] = target_node_id
                    global_state["current_quest_id"] = quest_id
                    for p in party:
                        p.zone = Zone.NEAR
                        p.reset_turn()

                    outcome = _apply_combat_resolution(combat_result, target_node_id, previous_node_id)
                    if outcome:
                        return outcome
                else:
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            elif intent_type == "PUZZLE_ATTEMPT":
                if current_node.get("event_type") != "puzzle" or current_node.get("cleared", True):
                    print("   🤔 There is no active puzzle obstacle in this room.")
                    continue
                puzzle_obstacle = current_node.get("puzzle_obstacle", "An obstacle blocks your path.")
                default_puzzle_dc = settings.get("exploration", {}).get("default_puzzle_dc", 14)
                base_dc = current_node.get("puzzle_base_dc", default_puzzle_dc)
                action_desc = intent.get("raw_target", user_input)
                DataManagerCls.append_phase_header("PUZZLE", puzzle_obstacle[:40])

                print("   🎲 [SYSTEM] The Arbiter evaluates your approach...", end="\r")
                world_lore = data_manager.load_lore()
                active_clues = QuestLoaderCls.get_discovered_lore(quest_data)
                judgment = llm_service.judge_puzzle_attempt(
                    player, puzzle_obstacle, base_dc, action_desc,
                    world_lore, story_memory, active_clues=active_clues, global_state=global_state,
                )
                print(" " * 50, end="\r")

                allowed = str(judgment.get("allowed", "true")).lower() in ("true", "1", "yes")
                reason = str(judgment.get("reason") or "")
                check_stat = str(judgment.get("check_stat") or "PHYS").strip().upper()
                try:
                    raw_mod_dc = judgment.get("modified_dc", base_dc)
                    modified_dc = max(5, min(20, int(raw_mod_dc if raw_mod_dc is not None else base_dc)))
                except (ValueError, TypeError):
                    modified_dc = base_dc

                if not allowed:
                    print(f"   ❌ [ARBITER] {reason}")
                    print("   💡 Try a different approach!")
                    DataManagerCls.append_to_log(f"[PUZZLE] Attempt rejected: {action_desc} — {reason}")
                else:
                    stat_key = Stat.PHYS
                    if check_stat == "MENT":
                        stat_key = Stat.MENT
                    elif check_stat == "SOC":
                        stat_key = Stat.SOC

                    modifier = player.stats.get(stat_key, 0)
                    roll_val = resolve("random", random).randint(1, 20)
                    raw_res = {
                        "rolls": [roll_val],
                        "total": roll_val + modifier,
                        "is_critical": (roll_val == 20),
                        "is_fumble": (roll_val == 1),
                    }

                    for idx, a_ln in enumerate(wrap_lines(f'"{reason}"', width=58)):
                        pref = "\n   🎯 [ARBITER] " if idx == 0 else "                "
                        print(f"{pref}{a_ln}")

                    insp_pz = resolve_d20_with_inspiration(
                        player, raw_res, modifier, modified_dc, label=f"Puzzle ({check_stat})",
                    )
                    total = insp_pz["total"]
                    print(f"   🎲 Roll: d20({insp_pz['roll']}) + {check_stat}({modifier}) = {total}  vs  DC {modified_dc}")

                    puzzle_ok = insp_pz["success"]
                    if puzzle_ok:
                        print("   ✅ SUCCESS! You overcome the obstacle!")
                        try_grant_semantic_inspiration(
                            player,
                            worthy=bool(judgment.get("inspiration_worthy", False)),
                            success=True,
                            dc=modified_dc,
                            cooldown_scope="node",
                            action_text=action_desc,
                            node=current_node,
                            allowed=True,
                            announce=True,
                            has_synergy_cost=(int(base_dc or 0) >= 13),
                            inspiration_spent=bool(insp_pz.get("inspiration_spent", False)),
                        )
                        QuestLoaderCls.mark_cleared(quest_data, current_node.get("node_id", global_state["current_node_id"]))
                        data_manager.save_quest_state(quest_id, quest_data)

                        granted_puzzle_item = current_node.get("grants_item")
                        if granted_puzzle_item and granted_puzzle_item not in (player.inventory or []):
                            player.inventory = player.inventory or []
                            player.inventory.append(granted_puzzle_item)
                            print(f"   🎁 [SYSTEM] With the obstacle cleared, you claim: {granted_puzzle_item}")
                            DataManagerCls.append_to_log(f"[ITEM] Found: {granted_puzzle_item}")
                            story_memory.append(f"[ITEM] Found '{granted_puzzle_item}' in {current_node.get('name', 'room')}.")

                        pz_xp, pz_gold = calculate_puzzle_reward(base_dc)
                        pz_prog = award_xp_and_gold(player, pz_xp, pz_gold)
                        print(f"   ✨ [REWARD] {c(f'+{pz_xp} XP', 'cyan', 'bold')}  ·  🪙 {c(f'+{pz_gold}g', 'gold', 'bold')}")
                        DataManagerCls.append_to_log(f"[REWARD] Puzzle +{pz_xp} XP, +{pz_gold}g")
                        if pz_prog["leveled_up"]:
                            render_level_up_banner(player, pz_prog)
                            story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                            DataManagerCls.append_to_log(f"[LEVEL UP] {player.name} reached Level {player.level}")

                        puzzle_short = puzzle_obstacle if len(puzzle_obstacle) <= 75 else puzzle_obstacle[:72].rsplit(" ", 1)[0] + "..."
                        story_memory.append(
                            f"[PUZZLE] Solved '{puzzle_short}' in {current_node.get('name', 'room')}."
                        )
                        active_clues = QuestLoaderCls.get_discovered_lore(quest_data)
                        narration = llm_service.narrate_node_cleared(
                            current_node, world_lore, cleared_by="puzzle",
                            story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                        )
                        dm_speech(narration, label="DM — OBSTACLE CLEARED")
                        DataManagerCls.append_to_log(f"[PUZZLE SOLVED] {action_desc} (Roll:{total} vs DC:{modified_dc})\n[DM] {narration}")

                        if QuestLoaderCls.is_quest_complete(quest_data):
                            global_state["_climax_choice_pending"] = True
                            print("\n" + panel(
                                "🏆 QUEST COMPLETE",
                                [
                                    c(quest_name, "gold", "bold"),
                                    c("All objectives cleared! Returning to the Adventurer's Guild...", "slate"),
                                ],
                                width=STANDARD_PANEL_WIDTH,
                                tone="emerald",
                            ) + "\n")
                            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                            return "VICTORY"
                    else:
                        print("   ❌ FAILED. The obstacle remains. Try a different approach!")
                        DataManagerCls.append_to_log(f"[PUZZLE FAILED] {action_desc} (Roll:{total} vs DC:{modified_dc})")

                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            else:
                print(
                    f"   {c('🤔 [SYSTEM]', 'amber')} Not sure how to interpret that here.\n"
                    f"      Try {c('LOOK', 'white')}, {c('[1..N] exit', 'white')}, {c('DISARM/OPEN/PRAY', 'white')}, "
                    f"{c('MAP', 'white')}, {c('JOURNAL', 'white')}, {c('REST', 'white')}, or {c('HELP', 'white')}."
                )

        except KeyboardInterrupt:
            print("\n   Saving and shutting down...")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "EXIT"

     return "EXIT"
    finally:
        set_proactive_inspiration(False)
        if _insp_tok is not None:
            _INSPIRATION_PROMPTER.reset(_insp_tok)
