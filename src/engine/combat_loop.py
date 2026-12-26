"""Turn-based DualPath Combat Loop (Path A Fixed Rules & Path B Creative Arbiter)."""
import re
from src.engine._runtime import _INSPIRATION_PROMPTER, debug_print, is_debug_mode, resolve, set_debug_mode, set_proactive_inspiration
from src.engine.shared import _print_inventory_panel as _default_print_inv
from src.engine.shared import _print_status_panel as _default_print_status
from src.logic.combat_manager import InitiativeQueue
from src.logic.enemy_ai import EnemyAI as _DefaultEnemyAI
from src.logic.inspiration import prepare_proactive_inspiration, prompt_inspiration_cli
from src.logic.progression import award_xp_and_gold, calculate_encounter_rewards, get_last_stand_dc
from src.logic.rules_engine import RulesEngine
from src.logic.tactics import (
    can_boss_telegraph,
    check_and_trigger_enrage,
    clear_defend_stance,
    is_boss_actor,
    is_enraged,
)
from src.logic.time_manager import TimeManager
from src.models.character import Condition
from src.models.toon_converter import TOONConverter
from src.router.intent_router import classify_intent as _default_classify_intent
from src.router.intents import execute_fixed_action, handle_creative_intent
from src.services.data_manager import DataManager as _DefaultDataManager
from src.services.llm_service import LLMService as _DefaultLLMService
from src.services.quest_loader import QuestLoader as _DefaultQuestLoader
from src.ui.banners import render_boss_enrage_banner, render_boss_telegraph_banner
from src.ui.dashboard import render_dashboard as _default_render_dashboard
from src.ui.exploration_ui import (
    render_help as _default_render_help,
    render_last_stand_banner,
    render_level_up_banner,
)
from src.ui.theme import STANDARD_PANEL_WIDTH, c, clear_status_line, dm_speech, panel, wrap_lines


def start_combat_loop(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Main Combat Loop.
    Returns: "RESTART", "VICTORY", "DEFEAT", or "EXIT".
    """
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    LLMServiceCls = resolve("LLMService", _DefaultLLMService)
    QuestLoaderCls = resolve("QuestLoader", _DefaultQuestLoader)
    EnemyAICls = resolve("EnemyAI", _DefaultEnemyAI)
    classify_intent_fn = resolve("classify_intent", _default_classify_intent)
    render_dashboard_fn = resolve("render_dashboard", _default_render_dashboard)
    render_help_fn = resolve("render_help", _default_render_help)
    print_status_fn = resolve("_print_status_panel", _default_print_status)
    print_inv_fn = resolve("_print_inventory_panel", _default_print_inv)
    dbg = resolve("debug_print", debug_print)

    print("\n" + panel(
        "🔱 COMBAT ENCOUNTER",
        [c(ln, "slate") for ln in wrap_lines("Fight your way — use shortcuts OR describe any combo or creative stunt in plain English! ('?' for help)", width=68)],
        width=STANDARD_PANEL_WIDTH,
        tone="crimson",
    ))

    data_manager = DataManagerCls(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    set_debug_mode(settings.get("engine", {}).get("debug_mode", False))

    active_qid = global_state.get("current_quest_id")
    active_qdata = data_manager.load_quest_state(active_qid) if active_qid and active_qid != "hub" else None
    active_clues = QuestLoaderCls.get_discovered_lore(active_qdata) if active_qdata else []

    try:
        llm_service = LLMServiceCls(settings=settings)
        dbg("✅ LLM Arbiter Online")
    except Exception as e:
        print(f"❌ Failed to load LLM Service: {e}")
        return "EXIT"

    if not party:
        print(f"❌ Error: No party data found in {data_path}")
        return "EXIT"

    pre_mode = str(global_state.pop("pre_combat_mode", "") or "").lower()
    surprise_party = (pre_mode == "ambush_surprise") or any(
        int((getattr(p, "temp_buffs", None) or {}).get("surprise_advantage", 0)) > 0
        for p in party
    )
    enemy_init_bonus = 3 if pre_mode == "enemy_alerted" else 0
    if pre_mode == "ambush_surprise":
        for p in party:
            if p.condition not in (Condition.DEAD, Condition.UNCONSCIOUS):
                p.temp_buffs = dict(getattr(p, "temp_buffs", None) or {})
                p.temp_buffs["surprise_advantage"] = 1
        for e in enemies:
            if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED):
                e.temp_buffs = dict(getattr(e, "temp_buffs", None) or {})
                e.temp_buffs["surprised"] = 1
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    queue = InitiativeQueue(
        party,
        enemies,
        surprise_party=surprise_party,
        enemy_init_bonus=enemy_init_bonus,
    )
    dashboard_shown_for_turn = False
    if not global_state.get("is_in_combat"):
        global_state["inspiration_combat_awarded"] = False
    global_state["is_in_combat"] = True

    def _finalize_victory() -> str:
        looted_items = []
        pacified_enemies = [e for e in enemies if e.condition == Condition.PACIFIED]
        defeated_enemies = [e for e in enemies if e.condition != Condition.PACIFIED]
        all_pacified = bool(enemies) and not defeated_enemies

        for e in defeated_enemies:
            if getattr(e, "inventory", None):
                looted_items.extend(e.inventory)
                e.inventory = []

        if all_pacified:
            victory_lines = [c("All remaining foes stand down peacefully!", "emerald", "bold")]
            panel_title = "🕊️ VICTORY — ENEMIES PACIFIED"
            global_state["last_combat_cleared_by"] = "parley"
        else:
            victory_lines = [c("All enemies in the encounter have been defeated!", "emerald", "bold")]
            panel_title = "🏆 VICTORY — ENEMIES DEFEATED"
            global_state["last_combat_cleared_by"] = "combat"

        if looted_items and party:
            party[0].inventory.extend(looted_items)
            victory_lines.append(f"💰 Auto-Looted: {', '.join(looted_items)}")

        prog = None
        if party and enemies:
            main_player = party[0]
            q_source = active_qdata or (
                QuestLoaderCls.load_quest(active_qid) if active_qid and active_qid != "hub" else {}
            ) or {}
            q_diff = q_source.get("difficulty") or q_source.get("_meta", {}).get("difficulty", "normal")
            def_xp, def_gold = calculate_encounter_rewards(defeated_enemies, difficulty=q_diff) if defeated_enemies else (0, 0)
            if pacified_enemies:
                raw_pac_xp, _ = calculate_encounter_rewards(pacified_enemies, difficulty=q_diff)
                pac_xp = max(8, int(round(raw_pac_xp * 0.50))) if all_pacified else int(round(raw_pac_xp * 0.50))
            else:
                pac_xp = 0
            xp_gain = def_xp + pac_xp
            gold_gain = def_gold
            prog = award_xp_and_gold(main_player, xp_gain, gold_gain)
            victory_lines.append(
                f"✨ Earned: {c(f'+{xp_gain} XP', 'cyan', 'bold')}   ·   🪙 {c(f'+{gold_gain}g', 'gold', 'bold')} (Total: {main_player.gold}g)"
            )
            DataManagerCls.append_to_log(f"[REWARD] +{xp_gain} XP, +{gold_gain}g")
            if prog["leveled_up"]:
                story_memory.append(f"[LEVEL UP] {main_player.name} reached Level {main_player.level}.")
                DataManagerCls.append_to_log(
                    f"[LEVEL UP] {main_player.name} reached Level {main_player.level} ({', '.join(prog['level_events'])})"
                )
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

        if enemies:
            print("\n" + panel(panel_title, victory_lines, width=STANDARD_PANEL_WIDTH, tone="emerald") + "\n")
            if prog and prog["leveled_up"] and party:
                render_level_up_banner(party[0], prog)

        if combat_memory:
            print("\n   [System] Summarizing combat for Story Memory...")
            summary = llm_service.summarize_combat(combat_memory)
            for idx, s_ln in enumerate(wrap_lines(summary, width=52)):
                pref = "   📖 [STORY MEMORY] " if idx == 0 else "                      "
                print(f"{pref}{s_ln}")
            DataManagerCls.append_to_log(f"\n[STORY SUMMARY] {summary}\n")
            story_memory.append(summary)
            combat_memory.clear()

        for p in party:
            p.reset_turn()
            p.used_last_stand = False
            clear_defend_stance(p)
            if isinstance(getattr(p, "temp_buffs", None), dict):
                p.temp_buffs.pop("surprise_advantage", None)
        enemies.clear()
        global_state["is_in_combat"] = False
        global_state["inspiration_combat_awarded"] = False
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        return "VICTORY"

    _insp_tok = _INSPIRATION_PROMPTER.set(prompt_inspiration_cli) if _INSPIRATION_PROMPTER.get() is None else None
    try:
     while True:
        set_proactive_inspiration(False)
        try:
            if queue.is_combat_over():
                living_players = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
                if not living_players:
                    return "DEFEAT"
                return _finalize_victory()

            current_actor = queue.get_current_actor()

            if not current_actor:
                print("   ⚠️ Error: No active actors in queue!")
                break

            turn_start_debuff = current_actor.condition in (Condition.PRONE, Condition.BLINDED, Condition.RESTRAINED)

            # --- TURN LOGIC ---
            if current_actor in party:
                if current_actor.condition == Condition.STUNNED:
                    clear_defend_stance(current_actor)
                    print(f"   ⚡ {current_actor.name} is STUNNED and loses their turn (recovers afterwards)!")
                    DataManagerCls.append_to_log(f"[SYSTEM] {current_actor.name} is STUNNED and skipped turn (recovered).")
                    current_actor.condition = Condition.NORMAL
                    queue.advance_turn()
                    dashboard_shown_for_turn = False
                    TimeManager.advance_turn(global_state)
                    continue

                if not dashboard_shown_for_turn:
                    clear_defend_stance(current_actor)
                    render_dashboard_fn(party, enemies)
                    turn_banner = f"[{current_actor.name}'s Turn]"
                    print(f"  {c(turn_banner, 'cyan', 'bold')}  {c('(Type naturally in plain English, or ? for help)', 'slate')}")
                    if int((getattr(current_actor, "temp_buffs", None) or {}).get("surprise_advantage", 0)) > 0:
                        print(f"  {c('⚡ [SURPRISE ROUND] +5 Hit Advantage & +3 Dmg on opening attack!', 'gold', 'bold')}")
                    dashboard_shown_for_turn = True

                print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
                user_input = input()

                cmd_lower = user_input.lower().strip()
                cmd_clean = re.sub(r"[?!.]+$", "", cmd_lower).strip()
                if cmd_lower == 'debug':
                    set_debug_mode(not is_debug_mode())
                    print(f"   🔧 Debug Mode is now {'ON' if is_debug_mode() else 'OFF'}")
                    continue
                if cmd_lower in ['help', 'h', '?'] or cmd_clean in ('what do i do', 'what can i do', 'controls', 'commands'):
                    render_help_fn("combat")
                    continue
                if cmd_clean in ('inventory', 'inv', 'bag', 'pack', 'items', 'check bag', 'check my bag', 'open bag', 'my items'):
                    print_inv_fn(current_actor)
                    continue
                if cmd_clean in ('status', 'stats', 'sheet', 'character', 'hp'):
                    print_status_fn(current_actor)
                    continue
                if cmd_lower == 'restart':
                    if global_state.get("current_quest_id") not in (None, "", "hub"):
                        print(f"   {c('🛑 [SYSTEM] You cannot restart a dungeon encounter — fight, use a skill, or type flee!', 'amber')}")
                        continue
                    return "RESTART"
                if cmd_lower in ['exit', 'quit', 'q']:
                    return "EXIT"
                if not user_input.strip():
                    continue

                user_input, use_proactive_insp, skip_turn = prepare_proactive_inspiration(user_input, current_actor)
                if skip_turn or not user_input.strip():
                    continue
                set_proactive_inspiration(use_proactive_insp)

                DataManagerCls.append_to_log(f"[{current_actor.name}] {user_input}")

                print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)

                current_toon_state = TOONConverter.convert(party, enemies, global_state)
                decision = classify_intent_fn(user_input, current_toon_state)

                clear_status_line()
                dbg(f"🤖 Intent: {decision.get('type', 'ERROR').ljust(10)} | Command: {decision.get('command', 'N/A')}")

                # 2. PATH A: FIXED RULES
                escaped = False
                if decision.get('type') == 'FIXED':
                    if decision.get('command') == 'FLEE':
                        result = RulesEngine.resolve_escape(current_actor, enemies)
                        if result['success']:
                            print("   💨 [SYSTEM] You successfully outran the enemies!")
                            combat_memory.append(f"{current_actor.name} successfully fled from combat.")
                            DataManagerCls.append_to_log(f"   [SYSTEM] {current_actor.name} successfully fled from combat.")
                            dbg(f"      [Math] Escaped: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                            escaped = True
                        else:
                            current_actor.has_acted = True
                            print("   🛑 [SYSTEM] The enemy cuts off your escape!")
                            msg = result.get('message', '')
                            print(f"   {msg}")
                            combat_memory.append(f"{current_actor.name} failed to flee from combat.")
                            DataManagerCls.append_to_log(f"   [SYSTEM] {current_actor.name} failed to flee from combat.")
                            dbg(f"      [Math] Failed Escape: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                    elif decision.get('command') == 'REST':
                        if global_state.get('is_in_combat', False):
                            msg = "🛑 [SYSTEM] You cannot rest while in active combat!"
                            print(f"   {msg}")
                            combat_memory.append(msg)
                            DataManagerCls.append_to_log(f"   [SYSTEM] {msg}")
                        else:
                            print("   💤 [SYSTEM] You rest.")
                    else:
                        success, log_msg = execute_fixed_action(decision.get('command'), decision, current_actor, enemies, dbg, settings=settings)
                        if log_msg:
                            combat_memory.append(log_msg)
                            DataManagerCls.append_to_log(f"   [SYSTEM] {log_msg}")
                        if not success and not current_actor.has_acted and not current_actor.has_moved:
                            continue

                elif decision.get('type') == 'FIXED_COMBO':
                    action_order = [str(a).upper() for a in decision.get('action_order', ['MOVE', 'ATTACK'])]
                    if 'FLEE' in action_order and 'MOVE' in action_order:
                        action_order = ['FLEE']
                        print(f"   {c('⚠️ Fleeing takes your full turn — attempting to escape from your current zone!', 'amber')}")
                    for action in action_order:
                        if action == 'FLEE':
                            if current_actor.has_acted:
                                print(f"   ⚠️ {current_actor.name} has already taken an action this turn and cannot flee too!")
                                break
                            result = RulesEngine.resolve_escape(current_actor, enemies)
                            if result['success']:
                                print("   💨 [SYSTEM] You successfully outran the enemies!")
                                combat_memory.append(f"{current_actor.name} successfully fled from combat.")
                                DataManagerCls.append_to_log(f"   [SYSTEM] {current_actor.name} successfully fled from combat.")
                                dbg(f"      [Math] Escaped: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                                escaped = True
                                break
                            else:
                                current_actor.has_acted = True
                                print("   🛑 [SYSTEM] The enemy cuts off your escape!")
                                combat_memory.append(f"{current_actor.name} failed to flee from combat.")
                                DataManagerCls.append_to_log(f"   [SYSTEM] {current_actor.name} failed to flee from combat.")
                                dbg(f"      [Math] Failed Escape: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                        else:
                            success, log_msg = execute_fixed_action(action, decision, current_actor, enemies, dbg, settings=settings)
                            if log_msg:
                                combat_memory.append(log_msg)
                                DataManagerCls.append_to_log(f"   [SYSTEM] {log_msg}")
                            if not success:
                                break
                    if not escaped and not current_actor.has_acted and not current_actor.has_moved:
                        continue

                if escaped:
                    print("   🔄 Extricating from combat...")
                    for p in party:
                        p.reset_turn()
                        p.used_last_stand = False
                        clear_defend_stance(p)
                        if isinstance(getattr(p, "temp_buffs", None), dict):
                            p.temp_buffs.pop("surprise_advantage", None)
                    if combat_memory:
                        print("   [System] Summarizing combat for Story Memory...")
                        summary = llm_service.summarize_combat(combat_memory)
                        print(f"   📖 [STORY MEMORY] {summary}")
                        DataManagerCls.append_to_log(f"[STORY SUMMARY] {summary}\n")
                        story_memory.append(summary)
                        combat_memory.clear()
                    global_state["inspiration_combat_awarded"] = False
                    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                    return "FLED"

                # 3. PATH B: CREATIVE
                elif decision.get('type') == 'CREATIVE':
                    consume_name = decision.get('consume_ability')
                    ability_blocked = False
                    if consume_name:
                        ability_found = False
                        for ability in current_actor.abilities:
                            if ability.name.lower() == consume_name.lower():
                                ability_found = True
                                if ability.current_uses <= 0:
                                    msg = f"⚠️ You have no uses of {ability.name} left! You need a {ability.recharge_type.value.replace('_', ' ')}."
                                    print(f"   {msg}")
                                    ability_blocked = True
                                    break
                                ability.current_uses -= 1
                                dbg(f"   🎟️ Consumed 1 charge of {ability.name}. ({ability.current_uses}/{ability.max_uses} left)")
                                break

                        if not ability_found:
                            msg = f"⚠️ {current_actor.name} does not have the ability: {consume_name}."
                            print(f"   {msg}")
                            ability_blocked = True

                    if ability_blocked:
                        continue

                    success, log_msg = handle_creative_intent(
                        decision, user_input, current_actor, party, enemies, llm_service, dbg,
                        combat_memory=combat_memory, story_memory=story_memory, settings=settings,
                        global_state=global_state, world_lore=world_lore, active_clues=active_clues,
                    )
                    if log_msg:
                        combat_memory.append(log_msg)
                        DataManagerCls.append_to_log(f"   [CREATIVE] {log_msg}")

                elif decision.get('type') == 'ERROR':
                    print(f"   ❌ Error: {decision.get('message')}")
                    continue
                elif decision.get('type') not in ('FIXED', 'FIXED_COMBO', 'CREATIVE'):
                    print("   🤔 Not sure what action to take. Type '?' for combat controls or describe a clear action.")
                    continue

                # Check Phase-2 Boss Enrage immediately after hero's action lands!
                for foe in enemies:
                    enr = check_and_trigger_enrage(foe)
                    if enr:
                        raw_cry = ""
                        if hasattr(llm_service, "generate_boss_enrage_cry"):
                            try:
                                raw_cry = llm_service.generate_boss_enrage_cry(
                                    foe, world_lore=world_lore, combat_memory=combat_memory
                                )
                            except Exception:
                                raw_cry = ""
                        cry = raw_cry if isinstance(raw_cry, str) and raw_cry.strip() else f"{foe.name} roars in fury — Phase 2 begins!"
                        render_boss_enrage_banner(foe, enr, cry)
                        combat_memory.append(f"[BOSS ENRAGED] {foe.name} entered Phase 2 ({cry})")
                        DataManagerCls.append_to_log(f"[BOSS ENRAGED] {foe.name} entered Phase 2: {cry}")

            else:
                # --- 4. ENEMY TURN ---
                if current_actor.condition in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                    if getattr(current_actor, "telegraph", None):
                        current_actor.telegraph = None
                    dbg(f"   [SYSTEM] Skipping non-active enemy {current_actor.name} ({current_actor.condition.name}).")
                elif isinstance(getattr(current_actor, "temp_buffs", None), dict) and current_actor.temp_buffs.pop("surprised", 0):
                    print(f"\n  {c(f'⚡ {current_actor.name} is SURPRISED from your ambush and misses their opening turn!', 'gold', 'bold')}")
                    DataManagerCls.append_to_log(f"   [SURPRISE] {current_actor.name} is surprised and loses Turn 1.")
                    combat_memory.append(f"{current_actor.name} was surprised by the ambush and lost their opening turn.")
                else:
                    turn_header = f"⚔️ [{current_actor.name}'s Turn]"
                    print(f"\n  {c(turn_header, 'crimson', 'bold')}")

                    tactician_plan = None
                    if (
                        is_boss_actor(current_actor)
                        and not getattr(current_actor, "telegraph", None)
                        and hasattr(llm_service, "plan_boss_turn")
                    ):
                        can_tele = can_boss_telegraph(current_actor, queue.round_number)
                        if can_tele:
                            print(f"   {c('🧠 Boss reading the battlefield...', 'slate')}", end="\r", flush=True)
                            try:
                                raw_plan = llm_service.plan_boss_turn(
                                    current_actor, party, enemies,
                                    round_number=queue.round_number,
                                    world_lore=world_lore,
                                    combat_memory=combat_memory,
                                    global_state=global_state,
                                    can_telegraph=can_tele,
                                    enraged=is_enraged(current_actor),
                                )
                                if isinstance(raw_plan, dict):
                                    tactician_plan = raw_plan
                            except Exception:
                                tactician_plan = None
                            clear_status_line()

                    try:
                        enemy_logs = EnemyAICls.take_single_turn(
                            current_actor, party,
                            round_number=queue.round_number,
                            tactician_plan=tactician_plan,
                            telegraph_mode=True,
                        )
                    except TypeError:
                        enemy_logs = EnemyAICls.take_single_turn(current_actor, party, round_number=queue.round_number)

                    if not enemy_logs:
                        dbg("   (No active targets)")
                    else:
                        full_event_log = ""
                        for log in enemy_logs:
                            if log.startswith("🎲 [SAVING THROW]"):
                                for ln in wrap_lines(log, width=72):
                                    print(f"   {c(ln, 'amber')}")
                            elif log.startswith("⚠️ [TELEGRAPH]"):
                                tele_dict = getattr(current_actor, "telegraph", None)
                                if isinstance(tele_dict, dict):
                                    hz = party[0].zone.name if party else ""
                                    render_boss_telegraph_banner(current_actor, tele_dict, hero_zone=hz)
                                else:
                                    for ln in wrap_lines(log, width=72):
                                        print(f"   {c(ln, 'crimson', 'bold')}")
                            elif log.startswith("💨 [DODGED TELEGRAPH]"):
                                for ln in wrap_lines(log, width=72):
                                    print(f"   {c(ln, 'emerald', 'bold')}")
                            else:
                                dbg(f"   [SYSTEM] {log}")
                            full_event_log += log + " "
                            DataManagerCls.append_to_log(f"   [SYSTEM] {log}")

                        print(f"   {c('🎲 Resolving enemy turn...', 'slate')}", end="\r", flush=True)

                        toon_context = TOONConverter.convert(party, enemies, global_state)
                        player_context = ""
                        if party:
                            p = party[0]
                            if p.title:
                                player_context += f"\nPLAYER TITLE: {p.title}"
                            if p.lore:
                                player_context += f"\nPLAYER BACKSTORY: {p.lore}"
                        combined_lore = (world_lore + player_context).strip()
                        narration = llm_service.narrate_combat_round(
                            full_event_log, toon_context, combat_memory=combat_memory,
                            story_memory=story_memory, world_lore=combined_lore,
                            active_clues=active_clues, global_state=global_state,
                        )

                        clear_status_line()
                        dm_speech(narration, label=f"DM — {current_actor.name}'s Turn")
                        DataManagerCls.append_to_log(f"[DM] ({current_actor.name}'s Turn) {narration}\n")
                        combat_memory.append(f"Enemy phase: {full_event_log.strip()}")

            # --- 4.4 SOLO LAST STAND SAVE (1x per combat at 0 HP) ---
            q_src_ls = active_qdata or (
                QuestLoaderCls.load_quest(active_qid) if active_qid and active_qid != "hub" else {}
            ) or {}
            ls_diff = q_src_ls.get("difficulty") or q_src_ls.get("_meta", {}).get("difficulty", "normal")
            ls_dc = get_last_stand_dc(ls_diff)
            for p in party:
                if p.hp <= 0 and p.condition == Condition.UNCONSCIOUS and not getattr(p, "used_last_stand", False):
                    ls_res = RulesEngine.resolve_last_stand(p, dc=ls_dc)
                    render_last_stand_banner(p, ls_res)
                    combat_memory.append(f"Last Stand ({p.name}): {ls_res['message']}")
                    DataManagerCls.append_to_log(f"[LAST STAND] {ls_res['message']}")

            # 1-turn debuff decay & Surprise Advantage cleanup
            if current_actor in party and isinstance(getattr(current_actor, "temp_buffs", None), dict):
                current_actor.temp_buffs.pop("surprise_advantage", None)
            if turn_start_debuff and current_actor.condition in (Condition.PRONE, Condition.BLINDED, Condition.RESTRAINED) and current_actor.hp > 0:
                old_debuff = current_actor.condition.name
                current_actor.condition = Condition.NORMAL
                print(f"   ✨ {current_actor.name} recovers from {old_debuff}.")

            # --- 5. CHECK WIN/LOSS CONDITIONS BEFORE ADVANCING ROUND ---
            active_players = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
            active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]]

            if not active_players:
                for p in party:
                    clear_defend_stance(p)
                if story_memory is not None and party:
                    story_memory.append(f"[DEFEAT] {party[0].name} fell unconscious in battle.")
                combat_memory.clear()
                global_state["is_in_combat"] = False
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                print("\n" + panel(
                    "💀 DEFEAT — THE PARTY HAS FALLEN",
                    [
                        c("Darkness closes in as the last hero collapses.", "crimson"),
                        c("Your campaign progress remains safely recorded.", "slate"),
                    ],
                    width=STANDARD_PANEL_WIDTH,
                    tone="crimson",
                ) + "\n")
                return "DEFEAT"

            if not active_enemies:
                return _finalize_victory()

            queue.advance_turn()
            dashboard_shown_for_turn = False
            TimeManager.advance_turn(global_state)
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

        except KeyboardInterrupt:
            print("\nShutting down...")
            break

     return "EXIT"
    finally:
        set_proactive_inspiration(False)
        if _insp_tok is not None:
            _INSPIRATION_PROMPTER.reset(_insp_tok)
