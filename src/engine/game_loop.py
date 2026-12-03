import os
import json
import random
from src.models.character import Condition, Character, Stat, Zone
from src.services.llm_service import LLMService
from src.services.data_manager import DataManager
from src.models.toon_converter import TOONConverter
from src.logic.combat_manager import InitiativeQueue
from src.logic.enemy_ai import EnemyAI
from src.logic.enemy_factory import EnemyFactory
from src.ui.dashboard import render_dashboard
from src.router.intent_router import classify_intent
from src.router.intents import execute_fixed_action, handle_creative_intent
from src.logic.rules_engine import RulesEngine
from src.logic.time_manager import TimeManager
from src.logic.progression import (
    apply_hub_rescue,
    award_xp_and_gold,
    calculate_encounter_rewards,
    calculate_puzzle_reward,
    calculate_quest_bounty,
    get_last_stand_dc,
    xp_for_next_level,
)
from src.logic.merchant import (
    buy_item,
    get_catalog,
    list_sellable_items,
    sell_item,
)
from src.services.quest_loader import QuestLoader
from src.router.exploration_router import (
    classify_exploration_intent,
    classify_exploration_intent_in_context,
    classify_exploration_intent_smart,
    get_rest_rejection_message,
    get_move_rejection_message,
)
from src.ui.exploration_ui import (
    render_dungeon_map,
    render_exploration_dashboard,
    render_help,
    render_hub_dashboard,
    render_hub_rescue_banner,
    render_journal,
    render_last_stand_banner,
    render_level_up_banner,
    render_merchant_shop,
)
from src.ui.theme import (
    c,
    clear_status_line,
    diff_badge,
    dm_speech,
    hp_bar,
    pad_right,
    panel,
    wrap_lines,
)

DEBUG_MODE = False

def debug_print(*args, **kwargs):
    if DEBUG_MODE:
        print(*args, **kwargs)


def _print_status_panel(player) -> None:
    """Renders a compact, scannable character status box in Hub/Exploration."""
    lvl = getattr(player, "level", 1)
    xp_val = getattr(player, "xp", 0)
    next_xp = xp_for_next_level(lvl)
    xp_txt = f"{xp_val}/{next_xp}" if next_xp is not None else f"{xp_val} (MAX)"
    gold_val = getattr(player, "gold", 0)
    atk_b = getattr(player, "attack_bonus", 0)
    spl_b = getattr(player, "spell_bonus", 0)

    lines = [
        f"{c(player.name, 'white', 'bold')}  {c(f'[Lv.{lvl} {player.role}]', 'cyan')}   🪙 Gold: {c(f'{gold_val}g', 'gold', 'bold')}",
        f"HP  {hp_bar(player.hp, player.max_hp)} {player.hp}/{player.max_hp}   |   AC  {c(str(player.ac), 'white', 'bold')}   |   XP  {c(xp_txt, 'cyan')}",
        "---",
        c("STATS", "slate", "bold") + "  " + "  |  ".join(
            f"{(k.name if hasattr(k, 'name') else str(k).upper()[:4])}: {'+' if v >= 0 else ''}{v}"
            for k, v in (player.stats or {}).items()
        ),
    ]
    if atk_b > 0 or spl_b > 0:
        gear_parts = []
        if atk_b > 0:
            gear_parts.append(f"Weapon Attack/Dmg: +{atk_b}")
        if spl_b > 0:
            gear_parts.append(f"Focus Spell Hit/Dmg: +{spl_b}")
        lines.append(c("GEAR", "slate", "bold") + "   " + c("  |  ".join(gear_parts), "emerald"))
    if player.abilities:
        lines.append(
            c("SKILLS", "slate", "bold") + "  " + "  |  ".join(
                f"{a.name} ({a.current_uses}/{a.max_uses})" for a in player.abilities
            )
        )
    if player.inventory:
        lines.extend(wrap_lines(f"BAG     {', '.join(player.inventory)}", width=64))
    else:
        lines.append(c("BAG     (Empty)", "slate"))
    print("\n" + panel("👤 CHARACTER STATUS", lines, width=68, tone="cyan") + "\n")


def _print_inventory_panel(player) -> None:
    """Renders the player's backpack items and gold purse cleanly."""
    gold_val = getattr(player, "gold", 0)
    lines = [f"🪙 Gold Purse: {c(f'{gold_val}g', 'gold', 'bold')}", "---"]
    if player.inventory:
        lines.extend(f"[{idx}] {item}" for idx, item in enumerate(player.inventory, 1))
    else:
        lines.append(c("Your backpack is currently empty.", "slate"))
    print("\n" + panel(f"🎒 {player.name.upper()}'S PACK", lines, width=64, tone="gold") + "\n")

def start_combat_loop(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Main Combat Loop.
    Returns: "RESTART", "VICTORY", "DEFEAT", or "EXIT".
    """
    global DEBUG_MODE
    print("\n" + panel(
        "🔱 COMBAT ENCOUNTER",
        [c("Fight for survival — use weapons, skills, or creative tactics. Type '?' for combat help.", "slate")],
        width=68,
        tone="crimson",
    ))
    
    # --- 1. LOAD DATA FROM JSON ---
    data_manager = DataManager(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    DEBUG_MODE = settings.get("engine", {}).get("debug_mode", False)

    active_qid = global_state.get("current_quest_id")
    active_qdata = data_manager.load_quest_state(active_qid) if active_qid and active_qid != "hub" else None
    active_clues = QuestLoader.get_discovered_lore(active_qdata) if active_qdata else []

    # --- 0. INITIALIZE SERVICES ---
    try:
        llm_service = LLMService(settings=settings)
        print("✅ LLM Arbiter Online")
    except Exception as e:
        print(f"❌ Failed to load LLM Service: {e}")
        return "EXIT"

    if not party:
        print(f"❌ Error: No party data found in {data_path}")
        return "EXIT"

    # Set Active Characters for Testing
    # Intialize Turn Queue
    queue = InitiativeQueue(party, enemies)

    while True:
        try:
            current_actor = queue.get_current_actor()
            
            if not current_actor:
                print("   ⚠️ Error: No active actors in queue!")
                break
                
            # --- DASHBOARD (FIBO UI) ---
            render_dashboard(party, enemies)

            turn_banner = f"[{current_actor.name}'s Turn]"
            print(f"  {c(turn_banner, 'cyan', 'bold')}  {c('(Type ? for combat controls)', 'slate')}")

            # --- TURN LOGIC ---
            if current_actor in party:
                if current_actor.condition == Condition.STUNNED:
                    print(f"   ⚡ {current_actor.name} is STUNNED and loses their turn!")
                    DataManager.append_to_log(f"[SYSTEM] {current_actor.name} is STUNNED and skipped turn.")
                    queue.advance_turn()
                    from src.logic.time_manager import TimeManager
                    TimeManager.advance_turn(global_state)
                    continue

                print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
                user_input = input()

                # RESTART LOGIC
                cmd_lower = user_input.lower().strip()
                if cmd_lower == 'debug':
                    DEBUG_MODE = not DEBUG_MODE
                    print(f"   🔧 Debug Mode is now {'ON' if DEBUG_MODE else 'OFF'}")
                    continue
                if cmd_lower in ['help', 'h', '?']:
                    render_help("combat")
                    continue
                if cmd_lower == 'restart': return "RESTART"
                if cmd_lower in ['exit', 'quit', 'q']: return "EXIT"
                if not user_input.strip(): continue

                # NEW: Write raw player action to campaign log
                DataManager.append_to_log(f"[{current_actor.name}] {user_input}")

                print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)  # Loading effect

                # 1. ROUTER: Decide Intent
                current_toon_state = TOONConverter.convert(party, enemies, global_state)
                decision = classify_intent(user_input, current_toon_state)

                # Clear loading line
                clear_status_line()
                
                debug_print(f"🤖 Intent: {decision.get('type', 'ERROR').ljust(10)} | Command: {decision.get('command', 'N/A')}")

                # 2. PATH A: FIXED RULES (Delegated to RulesEngine)
                escaped = False
                if decision.get('type') == 'FIXED':
                    if decision.get('command') == 'FLEE':
                        result = RulesEngine.resolve_escape(current_actor, enemies)
                        if result['success']:
                            msg = f"💨 [SYSTEM] You successfully outran the enemies!"
                            print(f"   {msg}")
                            combat_memory.append(f"{current_actor.name} successfully fled from combat.")
                            DataManager.append_to_log(f"   [SYSTEM] {current_actor.name} successfully fled from combat.")
                            debug_print(f"      [Math] Escaped: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                            escaped = True
                        else:
                            current_actor.has_acted = True
                            msg = f"🛑 [SYSTEM] The enemy cuts off your escape!"
                            print(f"   {msg}")
                            combat_memory.append(f"{current_actor.name} failed to flee from combat.")
                            DataManager.append_to_log(f"   [SYSTEM] {current_actor.name} failed to flee from combat.")
                            debug_print(f"      [Math] Failed Escape: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                    elif decision.get('command') == 'REST':
                        if global_state.get('is_in_combat', False):
                            msg = f"🛑 [SYSTEM] You cannot rest while in active combat!"
                            print(f"   {msg}")
                            combat_memory.append(msg)
                            DataManager.append_to_log(f"   [SYSTEM] {msg}")
                        else:
                            # Not in combat, shouldn't hit this inside the combat loop realistically but for safety
                            msg = f"💤 [SYSTEM] You rest."
                            print(f"   {msg}")
                    else:
                        success, log_msg = execute_fixed_action(decision.get('command'), decision, current_actor, enemies, debug_print, settings=settings)
                        if log_msg:
                            combat_memory.append(log_msg)
                            DataManager.append_to_log(f"   [SYSTEM] {log_msg}")

                elif decision.get('type') == 'FIXED_COMBO':
                    action_order = decision.get('action_order', ['MOVE', 'ATTACK'])
                    for action in action_order:
                        if action == 'FLEE':
                            if current_actor.has_acted:
                                print(f"   ⚠️ {current_actor.name} has already taken an action this turn and cannot flee too!")
                                break
                            result = RulesEngine.resolve_escape(current_actor, enemies)
                            if result['success']:
                                print("   💨 [SYSTEM] You successfully outran the enemies!")
                                combat_memory.append(f"{current_actor.name} successfully fled from combat.")
                                DataManager.append_to_log(f"   [SYSTEM] {current_actor.name} successfully fled from combat.")
                                debug_print(f"      [Math] Escaped: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                                escaped = True
                                break
                            else:
                                current_actor.has_acted = True
                                print("   🛑 [SYSTEM] The enemy cuts off your escape!")
                                combat_memory.append(f"{current_actor.name} failed to flee from combat.")
                                DataManager.append_to_log(f"   [SYSTEM] {current_actor.name} failed to flee from combat.")
                                debug_print(f"      [Math] Failed Escape: Player ({result.get('player_roll', 0)} + {result.get('player_bonus', 0)} = {result.get('player_total', 0)}) vs {result.get('closest_enemy_name', 'None')} ({result.get('enemy_roll', 0)} + {result.get('enemy_bonus', 0)} + {result.get('proximity_modifier', 0)}(Dist) = {result.get('enemy_total', 0)})")
                        else:
                            success, log_msg = execute_fixed_action(action, decision, current_actor, enemies, debug_print, settings=settings)
                            if log_msg:
                                combat_memory.append(log_msg)
                                DataManager.append_to_log(f"   [SYSTEM] {log_msg}")
                            if not success:
                                break

                if escaped:
                    print(f"   🔄 Extricating from combat...")
                    for p in party:
                        p.reset_turn()
                        p.used_last_stand = False
                    if combat_memory:
                        print(f"   [System] Summarizing combat for Story Memory...")
                        summary = llm_service.summarize_combat(combat_memory)
                        print(f"   📖 [STORY MEMORY] {summary}")
                        DataManager.append_to_log(f"[STORY SUMMARY] {summary}\n")
                        story_memory.append(summary)
                        combat_memory.clear()
                    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                    return "FLED"

                # 3. PATH B: CREATIVE (The AI Arbiter)
                elif decision.get('type') == 'CREATIVE':
                    # --- CREATIVE ABILITY GUARD ---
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
                                # Decrement charge natively
                                ability.current_uses -= 1
                                debug_print(f"   🎟️ Consumed 1 charge of {ability.name}. ({ability.current_uses}/{ability.max_uses} left)")
                                break

                        if not ability_found:
                            msg = f"⚠️ {current_actor.name} does not have the ability: {consume_name}."
                            print(f"   {msg}")
                            ability_blocked = True

                    if ability_blocked:
                        continue  # Skip enemy turn, restart outer prompt loop
                    # ------------------------------
                    success, log_msg = handle_creative_intent(decision, user_input, current_actor, party, enemies, llm_service, debug_print, combat_memory=combat_memory, story_memory=story_memory, settings=settings, global_state=global_state, world_lore=world_lore, active_clues=active_clues)
                    if not success:
                        continue # Skip enemy turn if action is denied
                    elif log_msg:
                        combat_memory.append(log_msg)
                        DataManager.append_to_log(f"   [SYSTEM] {log_msg}")

                # Error handling
                elif decision.get('type') == 'ERROR':
                    print(f"   ❌ Error: {decision.get('message')}")
                    continue # Skip to re-prompt
            
            else:
                # --- 4. ENEMY TURN ---
                if current_actor.condition in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                    debug_print(f"   [SYSTEM] Skipping non-active enemy {current_actor.name} ({current_actor.condition.name}).")
                else:
                    print(f"   🔻 Enemy Turn:")
                    enemy_logs = EnemyAI.take_single_turn(current_actor, party, round_number=queue.round_number)
                    
                    if not enemy_logs:
                        debug_print("   (No active targets)")
                    else:
                        # Collect event log for narration
                        full_event_log = ""
                        for log in enemy_logs:
                            if log.startswith("🎲 [SAVING THROW]"):
                                print(f"   {c(log, 'amber')}")
                            else:
                                debug_print(f"   [SYSTEM] {log}")
                            full_event_log += log + " "
                            DataManager.append_to_log(f"   [SYSTEM] {log}")
                        
                        # Generate Narration
                        print(f"   {c('🎲 Resolving enemy turn...', 'slate')}", end="\r", flush=True)
                        
                        # Context for Narrator (Health Status and short-term memory)
                        toon_context = TOONConverter.convert(party, enemies, global_state)
                        # Build persistent player lore context so the Narrator remembers who the player IS
                        player_context = ""
                        if party:
                            p = party[0]
                            if p.title:
                                player_context += f"\nPLAYER TITLE: {p.title}"
                            if p.lore:
                                player_context += f"\nPLAYER BACKSTORY: {p.lore}"
                        combined_lore = (world_lore + player_context).strip()
                        narration = llm_service.narrate_combat_round(full_event_log, toon_context, combat_memory=combat_memory, story_memory=story_memory, world_lore=combined_lore, active_clues=active_clues, global_state=global_state)
                        
                        clear_status_line()
                        dm_speech(narration, label=f"DM — {current_actor.name}'s Turn")
                        
                        # NEW: Write the generated narrative to the campaign log
                        DataManager.append_to_log(f"[DM] ({current_actor.name}'s Turn) {narration}\n")
                        
                        combat_memory.append(f"Enemy phase: {full_event_log.strip()}")

            # --- 4.4 SOLO LAST STAND SAVE (1x per combat at 0 HP) ---
            q_src_ls = active_qdata or (
                QuestLoader.load_quest(active_qid) if active_qid and active_qid != "hub" else {}
            ) or {}
            ls_diff = q_src_ls.get("difficulty") or q_src_ls.get("_meta", {}).get("difficulty", "normal")
            ls_dc = get_last_stand_dc(ls_diff)
            for p in party:
                if p.hp <= 0 and p.condition == Condition.UNCONSCIOUS and not getattr(p, "used_last_stand", False):
                    ls_res = RulesEngine.resolve_last_stand(p, dc=ls_dc)
                    render_last_stand_banner(p, ls_res)
                    combat_memory.append(f"Last Stand ({p.name}): {ls_res['message']}")
                    DataManager.append_to_log(f"[LAST STAND] {ls_res['message']}")

            queue.advance_turn()
            from src.logic.time_manager import TimeManager
            TimeManager.advance_turn(global_state)

            # --- 4.5 AUTO-SAVE ---
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            # --- 5. CHECK WIN/LOSS CONDITIONS ---
            active_players = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
            active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]]

            if not active_players:
                print("\n" + panel(
                    "💀 DEFEAT — THE PARTY HAS FALLEN",
                    [
                        c("Darkness closes in as the last hero collapses.", "crimson"),
                        c("Your campaign progress remains safely recorded.", "slate"),
                    ],
                    width=66,
                    tone="crimson",
                ) + "\n")
                return "DEFEAT"
            
            if not active_enemies:
                # --- AUTO-LOOT LOGIC ---
                looted_items = []
                for e in enemies:
                    if getattr(e, 'inventory', None):
                        looted_items.extend(e.inventory)
                        e.inventory = []  # Clear enemy pockets

                victory_lines = [c("All enemies in the encounter have been defeated!", "emerald", "bold")]
                if looted_items and party:
                    main_player = party[0]
                    main_player.inventory.extend(looted_items)
                    victory_lines.append(f"💰 Auto-Looted: {', '.join(looted_items)}")

                prog = None
                if party:
                    main_player = party[0]
                    q_source = active_qdata or (
                        QuestLoader.load_quest(active_qid) if active_qid and active_qid != "hub" else {}
                    ) or {}
                    q_diff = q_source.get("difficulty") or q_source.get("_meta", {}).get("difficulty", "normal")
                    xp_gain, gold_gain = calculate_encounter_rewards(enemies, difficulty=q_diff)
                    prog = award_xp_and_gold(main_player, xp_gain, gold_gain)
                    victory_lines.append(f"✨ Earned: {c(f'+{xp_gain} XP', 'cyan', 'bold')}   ·   🪙 {c(f'+{gold_gain}g', 'gold', 'bold')} (Total: {main_player.gold}g)")
                    DataManager.append_to_log(f"[REWARD] +{xp_gain} XP, +{gold_gain}g")
                    if prog["leveled_up"]:
                        story_memory.append(f"[LEVEL UP] {main_player.name} reached Level {main_player.level}.")
                        DataManager.append_to_log(f"[LEVEL UP] {main_player.name} reached Level {main_player.level} ({', '.join(prog['level_events'])})")
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                print("\n" + panel("🏆 VICTORY — ENEMIES DEFEATED", victory_lines, width=66, tone="emerald") + "\n")
                if prog and prog["leveled_up"] and party:
                    render_level_up_banner(party[0], prog)

                if combat_memory:
                    print(f"\n   [System] Summarizing combat for Story Memory...")
                    summary = llm_service.summarize_combat(combat_memory)
                    print(f"   📖 [STORY MEMORY] {summary}")
                    DataManager.append_to_log(f"\n[STORY SUMMARY] {summary}\n")
                    story_memory.append(summary)
                    combat_memory.clear()

                for p in party:
                    p.reset_turn()
                    p.used_last_stand = False
                enemies.clear()
                global_state["is_in_combat"] = False
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                return "VICTORY"
        
        except KeyboardInterrupt:
            print("\nShutting down...")
            break
            
    return "EXIT"

if __name__ == "__main__":
    start_combat_loop()


# =============================================================================
#  EXPLORATION LOOP  (Point-Crawl Engine)
#  Wraps start_combat_loop() — does NOT modify it.
# =============================================================================

def _inject_enemy_from_bestiary(
    enemy_tag: str,
    enemy_index: int = 1,
    bestiary_path: str = "data/config/bestiary.json",
) -> "Character | None":
    """
    Loads enemy stats from bestiary.json and returns a fresh Character object.
    Pure Python — no LLM.
    """
    try:
        with open(bestiary_path, "r", encoding="utf-8") as f:
            bestiary = json.load(f)
    except Exception as e:
        print(f"   ❌ Could not load bestiary: {e}")
        return None

    tag = enemy_tag.lower().strip()
    if tag not in bestiary:
        tag = list(bestiary.keys())[0]  # fallback to first entry
        print(f"   ⚠️  Enemy tag '{enemy_tag}' not found. Falling back to '{tag}'.")

    raw = bestiary[tag]
    converted_stats = {}
    for k, v in raw.get("stats", {}).items():
        try:
            converted_stats[Stat[k.upper()]] = v
        except KeyError:
            pass

    return Character(
        id=f"e{enemy_index}",
        name=tag.replace("_", " ").title(),
        role="Enemy",
        hp=raw.get("hp", 10),
        max_hp=raw.get("max_hp", 10),
        ac=raw.get("ac", 10),
        stats=converted_stats,
        zone=Zone.FAR,
        inventory=raw.get("inventory", []),
        condition=Condition.NORMAL,
    )


def _finalize_quest_victory(
    chosen_id: str,
    chosen_name: str,
    data_manager: DataManager,
    settings: dict,
) -> None:
    """Awards quest completion bounty, logs progress, resets position to HUB, and cleans disposable templates."""
    q_obj = QuestLoader.load_quest(chosen_id) or {}
    q_diff = q_obj.get("difficulty") or q_obj.get("_meta", {}).get("difficulty", "normal")
    b_xp, b_gold = calculate_quest_bounty(q_diff)

    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
    prog = None
    if party:
        prog = award_xp_and_gold(party[0], b_xp, b_gold)
        bounty_lines = [
            f"📜 Quest   : {c(chosen_name, 'white', 'bold')}  {diff_badge(q_diff)}",
            f"🏆 Bounty  : {c(f'+{b_xp} XP', 'cyan', 'bold')}   ·   🪙 {c(f'+{b_gold}g', 'gold', 'bold')} (Purse: {party[0].gold}g)",
        ]
        print("\n" + panel("🪙 GUILD BOUNTY CLAIMED", bounty_lines, width=68, tone="emerald"))
        if prog["leveled_up"]:
            render_level_up_banner(party[0], prog)
            story_memory.append(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}.")
            DataManager.append_to_log(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}")

    print("\n   🎉 Quest complete! Welcome back to the Guild.")
    global_state["current_phase"] = "HUB"
    global_state["current_quest_id"] = "hub"
    global_state["current_node_id"] = "hub_main"
    global_state["is_in_combat"] = False
    enemies = []
    for p in party:
        p.zone = Zone.NEAR
        p.reset_turn()
    story_memory.append(f"[QUEST COMPLETE] Conquered {chosen_name} (+{b_xp} XP, +{b_gold}g).")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
    QuestLoader.delete_quest(chosen_id)
    DataManager.append_to_log(f"[QUEST COMPLETE] {chosen_name} (Bounty: +{b_xp} XP, +{b_gold}g)")


def _handle_hub_rescue(
    quest_name: str,
    data_manager: DataManager,
    settings: dict,
) -> None:
    """Recovers a fallen solo hero back to the Guildhall with a bounded gold rescue fee."""
    party, _, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
    rescue = apply_hub_rescue(party, global_state)
    if party:
        render_hub_rescue_banner(party[0], rescue, quest_name=quest_name)
        story_memory.append(
            f"[RESCUED] {party[0].name} was pulled back from {quest_name} to the Guildhall (-{rescue['gold_lost']}g)."
        )
        DataManager.append_to_log(
            f"[RESCUED] Returned from {quest_name} (-{rescue['gold_lost']}g, HP {rescue['hp_restored_to']}/{rescue['max_hp']})"
        )
    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)


def start_exploration_loop(
    data_path: str = "data/active/campaign_active.json",
    quest_id: str = "sample_dungeon",
    starting_node_id: str = None,
    resume_in_combat: bool = False,
) -> str:
    """
    Point-Crawl Exploration Loop.

    Handles MOVE, LOOK, REST, STATUS, INVENTORY, QUIT commands
    via natural-language LLM routing + pure-Python guardrails.
    Combat is delegated entirely to start_combat_loop().

    Returns: 'VICTORY' | 'DEFEAT' | 'EXIT' | 'HUB'
    """
    # ── Load Game State ────────────────────────────────────────
    data_manager = DataManager(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    if not party:
        print(f"   ❌ No party data found.")
        return "EXIT"

    try:
        llm_service = LLMService(settings=settings)
    except Exception as e:
        print(f"   ❌ LLM Service failed: {e}")
        return "EXIT"

    # ── Load Quest (prefer saved instance progress, fallback to template) ──
    saved_instance = data_manager.load_quest_state(quest_id)
    quest_data = saved_instance if saved_instance else QuestLoader.load_quest(quest_id)
    if not quest_data:
        print(f"   \u274c Quest '{quest_id}' could not be loaded.")
        return "HUB"

    # Resolve starting node cleanly against quest_data["nodes"]
    nodes_dict = quest_data.get("nodes", {})
    saved_node = (
        global_state.get("current_node_id")
        if global_state.get("current_quest_id") == quest_id
        else None
    )
    candidate_node = starting_node_id or saved_node or QuestLoader.get_entrance_node_id(quest_data)
    current_node_id = candidate_node if candidate_node in nodes_dict else QuestLoader.get_entrance_node_id(quest_data)
    global_state["current_quest_id"] = quest_id
    global_state["current_node_id"] = current_node_id
    global_state["current_phase"] = "COMBAT" if (resume_in_combat and enemies) else "EXPLORATION"
    global_state["is_in_combat"] = bool(resume_in_combat and enemies)

    # ── Read debug mode from settings ─────────────────────
    global DEBUG_MODE
    DEBUG_MODE = settings.get("engine", {}).get("debug_mode", False)

    quest_name = quest_data.get("name", quest_id)
    player = party[0]

    def _apply_combat_resolution(combat_res: str, active_node_id: str, prev_node_id: str):
        nonlocal party, enemies, combat_memory, story_memory, global_state, world_lore
        party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
        global_state["current_node_id"] = active_node_id
        global_state["current_quest_id"] = quest_id

        if combat_res == "EXIT":
            # Keep COMBAT phase + active enemies intact so Continue resumes mid-fight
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
                p.used_last_stand = False
            return None

        global_state["current_phase"] = "EXPLORATION"
        global_state["is_in_combat"] = False
        for p in party:
            p.zone = Zone.NEAR
            p.reset_turn()
            p.used_last_stand = False

        resolved_node = QuestLoader.get_node(quest_data, active_node_id) or {}
        if combat_res == "VICTORY":
            enemies = []
            QuestLoader.mark_cleared(quest_data, active_node_id)
            data_manager.save_quest_state(quest_id, quest_data)

            world_lore = data_manager.load_lore()
            clues = QuestLoader.get_discovered_lore(quest_data)
            print("   Narrating aftermath...", end="\r")
            cleared_narration = llm_service.narrate_node_cleared(
                resolved_node, world_lore,
                story_memory=story_memory, active_clues=clues, global_state=global_state,
            )
            clear_status_line()
            dm_speech(cleared_narration, label="DM — ROOM CLEARED")
            DataManager.append_to_log(f"[CLEARED] {resolved_node.get('name', active_node_id)}\n[DM] {cleared_narration}\n")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            if QuestLoader.is_quest_complete(quest_data):
                print("\n" + panel(
                    "🏆 QUEST COMPLETE",
                    [
                        c(quest_name, "gold", "bold"),
                        c("All objectives cleared! Returning to the Adventurer's Guild...", "slate"),
                    ],
                    width=68,
                    tone="emerald",
                ) + "\n")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "VICTORY"
        elif combat_res == "FLED":
            enemies = []
            retreat_id = prev_node_id or QuestLoader.get_entrance_node_id(quest_data) or active_node_id
            global_state["current_node_id"] = retreat_id
            retreat_node = QuestLoader.get_node(quest_data, retreat_id)
            retreat_name = retreat_node.get("name", retreat_id) if retreat_node else retreat_id
            print(f"   💨 [SYSTEM] You escaped back to {retreat_name}. Catch your breath or choose another route.")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        return None

    q_diff = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
    mode_tag = "RESUMING QUEST" if saved_instance else "ENTERING DUNGEON"
    print("\n" + panel(
        f"🧭 {mode_tag}",
        [f"{c(quest_name, 'white', 'bold')}  {diff_badge(q_diff)}"],
        width=68,
        tone="cyan",
    ))

    DataManager.append_phase_header("EXPLORATION", quest_name)
    previous_node_id = None

    # ── Resume Mid-Combat Immediately If Saved During Fight ────
    if resume_in_combat and enemies:
        combat_result = start_combat_loop(data_path=data_path)
        outcome = _apply_combat_resolution(combat_result, current_node_id, previous_node_id)
        if outcome:
            return outcome
    else:
        # Narrate current room entry on load
        current_node = QuestLoader.get_node(quest_data, current_node_id)
        if current_node and not current_node.get("visited", False):
            QuestLoader.mark_visited(quest_data, current_node_id)
            data_manager.save_quest_state(quest_id, quest_data)
            if current_node.get("lore_fragment"):
                print(f"   📜 [CODEX] Discovered lore clue in {current_node.get('name', current_node_id)}! (Type 'journal' to review.)")

        active_clues = QuestLoader.get_discovered_lore(quest_data)
        if current_node:
            print(f"   {c('✨ Narrating room...', 'slate')}", end="\r", flush=True)
            narration = llm_service.narrate_room_entry(
                current_node, world_lore, story_memory, quest_data=quest_data,
                active_clues=active_clues, global_state=global_state,
            )
            clear_status_line()
            dm_speech(narration, label=f"DM — {current_node.get('name', 'Entrance')}")
            DataManager.append_to_log(f"[EXPLORATION] Entered: {current_node.get('name')}\n[DM] {narration}\n")

        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    # ── Main Exploration Loop ───────────────────────────────────
    while True:
        try:
            # Reload node on each iteration (may have changed after combat)
            current_node = QuestLoader.get_node(quest_data, global_state["current_node_id"])
            if not current_node:
                print(f"   ❌ Node '{global_state['current_node_id']}' not found in quest data.")
                return "EXIT"

            # ── HUD ──────────────────────────────────────────────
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

            DataManager.append_to_log(f"[{player.name}] {user_input}")

            # ── Classify (Exact shortcuts, numbered quick-exits, LLM fallback) ────
            stripped = user_input.strip()
            if stripped.lower() == 'debug':
                DEBUG_MODE = not DEBUG_MODE
                print(f"   🔧 Debug Mode is now {'ON' if DEBUG_MODE else 'OFF'}")
                continue

            if stripped.isdigit():
                connected = current_node.get("connected_to", [])
                choice_num = int(stripped)
                if 1 <= choice_num <= len(connected):
                    intent = {"type": "MOVE", "raw_target": connected[choice_num - 1]}
                else:
                    if connected:
                        print(f"   ⚠️  Enter an exit number between 1 and {len(connected)}, or type 'help'.")
                    else:
                        print("   ⚠️  No numbered exits available here. Type 'help' to see commands.")
                    continue
            else:
                print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)
                intent = classify_exploration_intent_smart(
                    user_input,
                    current_node,
                    quest_data=quest_data,
                    settings=settings,
                    previous_node_id=previous_node_id,
                )
                clear_status_line()
            intent_type = intent["type"]
            debug_print(f"   🤖 [Router] type:{intent_type} | target:{intent.get('raw_target', '')}")

            # ─── QUIT ────────────────────────────────────────────
            if intent_type == "QUIT" or user_input.lower() in ["exit", "quit", "q"]:
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "EXIT"

            # ─── RETURN TO HUB ───────────────────────────────────
            if intent_type == "EXIT_HUB" or user_input.lower() in ["hub", "return to guild", "leave"]:
                # Only allow leaving from the entrance node
                entrance = QuestLoader.get_entrance_node_id(quest_data)
                if global_state["current_node_id"] == entrance:
                    print("   🏠 [SYSTEM] You head back to the Adventurer's Guild.")
                    global_state["current_phase"] = "HUB"
                    global_state["current_quest_id"] = "hub"
                    global_state["current_node_id"] = "hub_main"
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                    return "HUB"
                else:
                    print("   🛑 [SYSTEM] You can't leave from here — find your way back to the entrance first.")
                    continue

            # ─── LOOK / INSPECT ──────────────────────────────────
            elif intent_type == "LOOK":
                print(f"   {c('🔍 Examining surroundings...', 'slate')}", end="\r", flush=True)
                world_lore = data_manager.load_lore()
                active_clues = QuestLoader.get_discovered_lore(quest_data)
                narration = llm_service.narrate_exploration_look(
                    current_node, world_lore, quest_data=quest_data,
                    story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                )
                clear_status_line()
                dm_speech(narration, label=f"DM — {current_node.get('name', 'Inspect')}")
                DataManager.append_to_log(f"[LOOK] {narration}")

            # ─── REST ────────────────────────────────────────────
            elif intent_type == "REST":
                rejection = get_rest_rejection_message(current_node)
                if rejection:
                    print(f"   {rejection}")
                    DataManager.append_to_log(f"[SYSTEM] REST blocked: {rejection}")
                else:
                    rest_log = TimeManager.apply_short_rest(party, global_state)
                    print(f"   💤 [SYSTEM] {rest_log}")
                    DataManager.append_to_log(f"[SYSTEM] {rest_log}")
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            # ─── STATUS ──────────────────────────────────────────
            elif intent_type == "STATUS":
                _print_status_panel(player)

            # ─── INVENTORY ───────────────────────────────────────
            elif intent_type == "INVENTORY":
                _print_inventory_panel(player)

            # ─── JOURNAL / CODEX ─────────────────────────────────
            elif intent_type == "JOURNAL":
                world_lore = data_manager.load_lore()
                clues = QuestLoader.get_discovered_lore(quest_data, limit=0)
                render_journal(
                    world_lore=world_lore,
                    story_memory=story_memory,
                    global_state=global_state,
                    discovered_clues=clues,
                )

            # ─── MAP ─────────────────────────────────────────────
            elif intent_type == "MAP":
                render_dungeon_map(quest_data, global_state["current_node_id"])

            # ─── HELP ────────────────────────────────────────────
            elif intent_type == "HELP":
                render_help("exploration")

            # ─── MERCHANT (Hub only) ──────────────────────────────
            elif intent_type == "MERCHANT":
                print(f"   🪙 [SYSTEM] The Guild Quartermaster only operates back at the Adventurer's Guildhall.")

            # ─── MOVE ────────────────────────────────────────────
            elif intent_type == "MOVE":
                raw_target = intent.get("raw_target", "").strip()
                if not raw_target:
                    connected = current_node.get("connected_to", [])
                    exits_hint = " | ".join(
                        (QuestLoader.get_node(quest_data, nid) or {}).get("name", nid)
                        for nid in connected
                    )
                    print(f"   ⚠️  Where do you want to go? Exits: {exits_hint or 'None'}")
                    continue

                if raw_target.lower() in ("back", "previous", "previous room", "return") and previous_node_id:
                    target_node_id = previous_node_id
                else:
                    # Python guardrail: resolve target against connected_to
                    target_node_id = QuestLoader.resolve_move_target(raw_target, current_node, quest_data)

                if not target_node_id:
                    # REJECTION — no LLM burn
                    rejection_msg = get_move_rejection_message(raw_target, current_node, quest_data=quest_data)
                    print(f"   {rejection_msg}")
                    DataManager.append_to_log(f"[SYSTEM] Invalid MOVE blocked: '{raw_target}'")
                    continue

                # ── Puzzle Gate: uncleared puzzle blocks advancing to unvisited rooms ──
                target_node_data = QuestLoader.get_node(quest_data, target_node_id)
                is_current_puzzle = current_node.get("event_type") == "puzzle" and not current_node.get("cleared", True)
                is_backtrack = (target_node_id == previous_node_id) or bool((target_node_data or {}).get("visited", False))
                if is_current_puzzle and not is_backtrack:
                    obs = current_node.get("puzzle_obstacle", "The obstacle")
                    print(f"   🧩 [SYSTEM] You can't push forward yet — overcome '{obs}' first (or retreat back).")
                    DataManager.append_to_log(f"[SYSTEM] MOVE forward blocked by uncleared puzzle: {obs}")
                    continue

                # ── Item Gating: required_item check ─────────────────
                required_item = (target_node_data or {}).get("required_item")
                if required_item and required_item not in (player.inventory or []):
                    print(f"   🔒 [SYSTEM] This path requires '{required_item}'. Check your inventory.")
                    DataManager.append_to_log(f"[SYSTEM] MOVE blocked: missing '{required_item}'")
                    continue

                # ✅ Valid move — update state
                new_node = QuestLoader.get_node(quest_data, target_node_id)
                if not new_node:
                    print(f"   ❌ [SYSTEM] Node data missing for '{target_node_id}'.")
                    continue

                previous_node_id = current_node.get("node_id", global_state["current_node_id"])
                global_state["current_node_id"] = target_node_id
                print(f"   🚶 [SYSTEM] Moving to: {new_node['name']}...")

                # ── Step 1: Lore reveal + item pickup (FIRST, before anything else) ──
                if not new_node.get("visited", False):
                    QuestLoader.mark_visited(quest_data, target_node_id)
                    data_manager.save_quest_state(quest_id, quest_data)  # Instance save, not template
                    if new_node.get("lore_fragment"):
                        print(f"   📜 [CODEX] Discovered lore clue in {new_node['name']}! (Type 'journal' to review.)")

                    # grants_item: auto-pickup on first visit
                    granted = new_node.get("grants_item")
                    if granted and granted not in (player.inventory or []):
                        player.inventory = player.inventory or []
                        player.inventory.append(granted)
                        print(f"   🎁 [SYSTEM] You found: {granted}")
                        DataManager.append_to_log(f"[ITEM] Found: {granted}")
                        story_memory.append(f"[ITEM] Found '{granted}' in {new_node['name']}.")

                # ── Step 2: Room narration ──────────────────────────
                print(f"   {c('✨ Narrating room...', 'slate')}", end="\r", flush=True)
                active_clues = QuestLoader.get_discovered_lore(quest_data)
                room_narration = llm_service.narrate_room_entry(
                    new_node, world_lore, story_memory, quest_data=quest_data,
                    active_clues=active_clues, global_state=global_state,
                )
                clear_status_line()
                dm_speech(room_narration, label=f"DM — {new_node.get('name', 'Room')}")
                DataManager.append_to_log(f"[MOVE] -> {new_node['name']}\n[DM] {room_narration}\n")

                # ── Step 3: Event bridge check ───────────────────────
                event_type = new_node.get("event_type", "safe")
                is_combat_node = event_type in ("combat", "boss")
                is_puzzle_node = event_type == "puzzle"
                is_uncleared = not new_node.get("cleared", True)

                # ── Puzzle node: show obstacle, save node position, wait for input ───
                if is_puzzle_node and is_uncleared:
                    obstacle = new_node.get("puzzle_obstacle", "An obstacle blocks your path.")
                    default_puzzle_dc = settings.get("exploration", {}).get("default_puzzle_dc", 14)
                    base_dc = new_node.get("puzzle_base_dc", default_puzzle_dc)
                    print(panel(
                        "🧩 OBSTACLE DETECTED",
                        wrap_lines(obstacle, width=62) + [
                            "---",
                            c(f"Describe how you overcome it (Roll Check DC {base_dc}). Type 'back' or [exit#] to retreat.", "amber"),
                        ],
                        width=68,
                        tone="amber",
                    ))
                    DataManager.append_to_log(f"[PUZZLE] Encountered: {obstacle}")
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                elif is_combat_node and is_uncleared:
                    # ── Dynamic multi-enemy roster via EnemyFactory (with bestiary fallback) ──
                    enemies = EnemyFactory.create_encounter(
                        new_node,
                        player,
                        quest_data=quest_data,
                        bestiary_fallback_fn=_inject_enemy_from_bestiary,
                    )

                    if not enemies:
                        print("   ⚠️  No valid enemy found — skipping combat.")
                        continue

                    if len(enemies) > 1:
                        minion_names = ", ".join(e.name for e in enemies[1:])
                        display_name = f"{enemies[0].name} (with {minion_names})"
                    else:
                        display_name = enemies[0].name

                    # Generate Initiative / Cold Open narration
                    print(f"   {c('⚔️  Rolling initiative...', 'slate')}", end="\r", flush=True)
                    encounter_narration = llm_service.narrate_encounter_start(
                        new_node, display_name, world_lore,
                        story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                    )
                    clear_status_line()
                    dm_speech(encounter_narration, label=f"⚔️ ENCOUNTER — {display_name}")
                    DataManager.append_to_log(f"[ENCOUNTER] {display_name} in {new_node['name']}\n[DM] {encounter_narration}\n")

                    # Shift phase to COMBAT and start party at default NEAR zone (fresh combat resets Last Stand)
                    for p in party:
                        p.zone = Zone.NEAR
                        p.reset_turn()
                        p.used_last_stand = False
                    global_state["current_phase"] = "COMBAT"
                    global_state["is_in_combat"] = True
                    DataManager.append_phase_header("COMBAT", display_name)

                    # Atomic save before handing to combat loop
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                    # ── Handoff to existing Combat Loop (UNTOUCHED) ────
                    combat_result = start_combat_loop(data_path=data_path)

                    # Reload state after combat (combat loop saves its own data)
                    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
                    # Re-inject exploration phase keys (combat loop doesn't know about them)
                    global_state["current_phase"] = "EXPLORATION"
                    global_state["is_in_combat"] = False
                    global_state["current_node_id"] = target_node_id
                    global_state["current_quest_id"] = quest_id
                    for p in party:
                        p.zone = Zone.NEAR
                        p.reset_turn()

                    # ── Handle Combat Resolution ────────────────────
                    outcome = _apply_combat_resolution(combat_result, target_node_id, previous_node_id)
                    if outcome:
                        return outcome

                else:
                    # Non-combat / cleared node — just save position
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            # ─── PUZZLE ATTEMPT ───────────────────────────────────
            elif intent_type == "PUZZLE_ATTEMPT":
                puzzle_obstacle = current_node.get("puzzle_obstacle", "An obstacle blocks your path.")
                default_puzzle_dc = settings.get("exploration", {}).get("default_puzzle_dc", 14)
                base_dc = current_node.get("puzzle_base_dc", default_puzzle_dc)
                action_desc = intent.get("raw_target", user_input)
                DataManager.append_phase_header("PUZZLE", puzzle_obstacle[:40])

                print("   🎲 [SYSTEM] The Arbiter evaluates your approach...", end="\r")
                world_lore = data_manager.load_lore()
                active_clues = QuestLoader.get_discovered_lore(quest_data)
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
                    print(f"   💡 Try a different approach!")
                    DataManager.append_to_log(f"[PUZZLE] Attempt rejected: {action_desc} — {reason}")
                else:
                    # Roll the dice: 1d20 + stat modifier
                    stat_key = Stat.PHYS
                    if check_stat == "MENT":
                        stat_key = Stat.MENT
                    elif check_stat == "SOC":
                        stat_key = Stat.SOC

                    modifier = player.stats.get(stat_key, 0)
                    roll = random.randint(1, 20)
                    total = roll + modifier

                    print(f"\n   🎯 [ARBITER] \"{reason}\"")
                    print(f"   🎲 Roll: d20({roll}) + {check_stat}({modifier}) = {total}  vs  DC {modified_dc}")

                    if total >= modified_dc:
                        print(f"   ✅ SUCCESS! You overcome the obstacle!")
                        QuestLoader.mark_cleared(quest_data, current_node.get("node_id", global_state["current_node_id"]))
                        data_manager.save_quest_state(quest_id, quest_data)

                        pz_xp, pz_gold = calculate_puzzle_reward(base_dc)
                        pz_prog = award_xp_and_gold(player, pz_xp, pz_gold)
                        print(f"   ✨ [REWARD] {c(f'+{pz_xp} XP', 'cyan', 'bold')}  ·  🪙 {c(f'+{pz_gold}g', 'gold', 'bold')}")
                        DataManager.append_to_log(f"[REWARD] Puzzle +{pz_xp} XP, +{pz_gold}g")
                        if pz_prog["leveled_up"]:
                            render_level_up_banner(player, pz_prog)
                            story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                            DataManager.append_to_log(f"[LEVEL UP] {player.name} reached Level {player.level}")

                        puzzle_short = puzzle_obstacle if len(puzzle_obstacle) <= 75 else puzzle_obstacle[:72].rsplit(" ", 1)[0] + "..."
                        story_memory.append(
                            f"[PUZZLE] Solved '{puzzle_short}' in {current_node.get('name', 'room')}."
                        )
                        # Narrate success
                        active_clues = QuestLoader.get_discovered_lore(quest_data)
                        narration = llm_service.narrate_node_cleared(
                            current_node, world_lore, cleared_by="puzzle",
                            story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                        )
                        dm_speech(narration, label="DM — OBSTACLE CLEARED")
                        DataManager.append_to_log(f"[PUZZLE SOLVED] {action_desc} (Roll:{total} vs DC:{modified_dc})\n[DM] {narration}")

                        # Check full quest completion
                        if QuestLoader.is_quest_complete(quest_data):
                            print("\n" + panel(
                                "🏆 QUEST COMPLETE",
                                [
                                    c(quest_name, "gold", "bold"),
                                    c("All objectives cleared! Returning to the Adventurer's Guild...", "slate"),
                                ],
                                width=68,
                                tone="emerald",
                            ) + "\n")
                            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                            return "VICTORY"
                    else:
                        print(f"   ❌ FAILED. The obstacle remains. Try a different approach!")
                        DataManager.append_to_log(f"[PUZZLE FAILED] {action_desc} (Roll:{total} vs DC:{modified_dc})")

                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            # ─── UNKNOWN ─────────────────────────────────────────
            else:
                print(
                    f"   {c('🤔 [SYSTEM]', 'amber')} Not sure how to interpret that here. "
                    f"Try {c('LOOK', 'white')}, {c('[1..N] exit', 'white')}, {c('MAP', 'white')}, "
                    f"{c('JOURNAL', 'white')}, {c('REST', 'white')}, or {c('HELP', 'white')}."
                )

        except KeyboardInterrupt:
            print("\n   Saving and shutting down...")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "EXIT"

    return "EXIT"


def _run_hub_merchant(
    player: Character,
    data_manager: DataManager,
    llm_service: LLMService,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> None:
    """Interactive Hub Quartermaster shop loop (pure Python prices/stock + LLM voice)."""
    print(f"   {c('🪙 Approaching the Guild Quartermaster...', 'slate')}", end="\r", flush=True)
    greeting = llm_service.narrate_merchant_voice(
        player, event_type="greeting", world_lore=world_lore, global_state=global_state
    )
    clear_status_line()
    dm_speech(greeting, label="🪙 GUILD QUARTERMASTER")

    while True:
        catalog = get_catalog()
        render_merchant_shop(player, catalog, global_state=global_state)
        raw = input(f"   {c('Shop ([1-N] Buy, S Sell, 0 Leave) >', 'gold', 'bold')} ").strip()
        low = raw.lower()

        if not raw:
            continue
        if low in ("0", "back", "leave", "exit", "quit", "q"):
            farewell = llm_service.narrate_merchant_voice(
                player, event_type="leave", world_lore=world_lore, global_state=global_state
            )
            dm_speech(farewell, label="🪙 GUILD QUARTERMASTER")
            break

        if low in ("s", "sell"):
            sellables = list_sellable_items(player)
            if not sellables:
                print(f"   {c('🎒 You have no salvage or extra items to sell right now.', 'amber')}")
                continue
            sell_lines = []
            for idx, entry in enumerate(sellables, 1):
                price_lbl = f"+{entry['price']}g"
                sell_lines.append(
                    f"  {c(f'[{idx}]', 'cyan', 'bold')} {pad_right(entry['name'], 32)} {c(price_lbl, 'gold', 'bold')}"
                )
            sell_lines.extend(["---", f"  {c('[0]', 'slate', 'bold')} Cancel"])
            print("\n" + panel("🪙 SELL LOOT & SALVAGE", sell_lines, width=64, tone="cyan"))
            sel_in = input(f"   {c('Sell item number (0 cancel) >', 'cyan', 'bold')} ").strip()
            if not sel_in.isdigit():
                continue
            sel_num = int(sel_in)
            if sel_num == 0 or sel_num > len(sellables):
                continue
            chosen_sell = sellables[sel_num - 1]
            s_res = sell_item(player, chosen_sell["name"])
            if s_res["ok"]:
                print(f"   {c('✅ ' + s_res['message'], 'emerald', 'bold')}  🪙 Purse: {s_res['gold_left']}g")
                DataManager.append_to_log(f"[MERCHANT] {s_res['message']}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                voice = llm_service.narrate_merchant_voice(
                    player, event_type="sell", item_name=chosen_sell["name"],
                    world_lore=world_lore, global_state=global_state,
                )
                dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
            else:
                print(f"   {c('⚠️ ' + s_res['message'], 'amber')}")
            continue

        if raw.isdigit():
            idx = int(raw)
            if not (1 <= idx <= len(catalog)):
                print(f"   {c(f'⚠️ Enter 1-{len(catalog)}, S to sell, or 0 to leave.', 'amber')}")
                continue
            chosen_item = catalog[idx - 1]
            b_res = buy_item(player, chosen_item["id"], global_state=global_state)
            if b_res["ok"]:
                print(f"   {c('✅ ' + b_res['message'], 'emerald', 'bold')}  🪙 Purse left: {b_res['gold_left']}g")
                DataManager.append_to_log(f"[MERCHANT] {b_res['message']}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                voice = llm_service.narrate_merchant_voice(
                    player, event_type="buy", item_name=chosen_item["name"],
                    world_lore=world_lore, global_state=global_state,
                )
                dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
            else:
                tone = "crimson" if b_res.get("reason") == "insufficient_gold" else "amber"
                print(f"   {c('⚠️ ' + b_res['message'], tone)}")
                if b_res.get("reason") == "insufficient_gold":
                    voice = llm_service.narrate_merchant_voice(
                        player, event_type="broke", item_name=chosen_item["name"],
                        world_lore=world_lore, global_state=global_state,
                    )
                    dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
            continue

        print(f"   {c(f'⚠️ Enter 1-{len(catalog)} to buy, S to sell loot, or 0 to leave.', 'amber')}")


def start_hub_loop(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Hub Loop — The Adventurer's Guild safe zone.

    Presents quest board, rest, status, and quick battle options.
    Delegates to start_exploration_loop() for quests
    and start_combat_loop() directly for Quick Battle.

    Returns: 'EXIT' | 'DEFEAT'
    """
    data_manager = DataManager(data_path)
    settings = data_manager.load_settings()
    world_lore = data_manager.load_lore()
    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)

    if not party:
        print("   ❌ No character found. Please start a New Game.")
        return "EXIT"

    try:
        llm_service = LLMService(settings=settings)
    except Exception as e:
        print(f"   ❌ LLM Service failed: {e}")
        return "EXIT"

    player = party[0]

    # ── Hub Welcome Narration ──────────────────────────────────
    global_state["current_phase"] = "HUB"
    global_state["current_quest_id"] = "hub"
    global_state["current_node_id"] = "hub_main"
    global_state["is_in_combat"] = False

    print(f"   {c('✨ Entering Guildhall...', 'slate')}", end="\r", flush=True)
    # Extract prologue from pinned global_state first, fallback to story_memory.
    prologue_text = str(global_state.get("prologue_summary", "") or "").strip()
    if not prologue_text and story_memory:
        for entry in list(story_memory):
            if str(entry).startswith("[PROLOGUE] "):
                prologue_text = str(entry)[len("[PROLOGUE] "):].strip()
                global_state["prologue_summary"] = prologue_text
                break

    welcome = llm_service.narrate_hub_welcome(
        player.name, world_lore, story_memory, prologue_text, global_state=global_state
    )
    clear_status_line()
    dm_speech(welcome, label="DM — ADVENTURER'S GUILD")
    DataManager.append_phase_header("HUB")
    DataManager.append_to_log(f"  🗣️ DM: {welcome}")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    # ── Hub Loop ───────────────────────────────────────────────
    while True:
        try:
            # Reload to pick up any changes from sub-loops
            party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
            world_lore = data_manager.load_lore()
            player = party[0] if party else player

            available_quests = QuestLoader.list_available_quests()

            # ── Auto-generate quest board if below threshold ──────────
            exploration_cfg = settings.get("exploration", {})
            quest_board_size = exploration_cfg.get("quest_board_size", 5)
            auto_generate = exploration_cfg.get("auto_generate_quests", True)
            if auto_generate and len(available_quests) < quest_board_size:
                needed = quest_board_size - len(available_quests)
                print(f"   \u2728 [SYSTEM] Generating {needed} new quest(s) for the board...", end="\r")
                try:
                    character_toon = TOONConverter.convert([player], [])
                    bestiary_tags = QuestLoader.list_bestiary_tags()
                    existing_ids = [q["id"] for q in available_quests]
                    new_quests = llm_service.generate_quest_board(
                        character_toon, world_lore, bestiary_tags,
                        num_quests=needed, existing_quest_ids=existing_ids,
                        story_memory=story_memory, global_state=global_state,
                    )
                    for nq in new_quests:
                        # Save a stub quest file so it appears on the board.
                        # The full map is generated on-demand when selected.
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
                        QuestLoader.save_generated_quest(nq["quest_id"], stub)
                    available_quests = QuestLoader.list_available_quests()
                    print(" " * 60, end="\r")
                except Exception as e:
                    print(f"   \u26a0\ufe0f Quest board generation error: {e}")

            render_hub_dashboard(party, global_state, available_quests)

            print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
            user_input = input().strip()

            if not user_input:
                continue

            lower = user_input.lower()
            print(f"   {c('🔮 Thinking...', 'slate')}", end="\r", flush=True)
            hub_intent = classify_exploration_intent_smart(
                user_input,
                {"name": "The Adventurer's Guild", "event_type": "hub", "connected_to": [], "cleared": True},
                quest_data=None,
                settings=settings,
            )
            clear_status_line()
            hub_type = hub_intent["type"]
            DataManager.append_to_log(f"[{player.name}] (Hub) {user_input}")

            # ── Quit ──────────────────────────────────────────
            if hub_type == "QUIT" or lower in ["quit", "exit", "q"]:
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "EXIT"

            # ── Rest (Long Rest in Hub) ────────────────────────
            elif hub_type == "REST":
                rest_log = TimeManager.apply_long_rest(party, global_state)
                print(f"   💤 [SYSTEM] {rest_log}")
                DataManager.append_to_log(f"[SYSTEM] {rest_log}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

            # ── Status ────────────────────────────────────────
            elif hub_type == "STATUS":
                _print_status_panel(player)

            # ── Inventory ─────────────────────────────────────
            elif hub_type == "INVENTORY":
                _print_inventory_panel(player)

            # ── Journal / Codex ───────────────────────────────
            elif hub_type == "JOURNAL":
                render_journal(
                    world_lore=world_lore,
                    story_memory=story_memory,
                    global_state=global_state,
                )

            # ── Help / Controls ───────────────────────────────
            elif hub_type == "HELP":
                render_help("hub")

            # ── Map (Hub hint) ────────────────────────────────
            elif hub_type == "MAP":
                print(f"   🗺️  You are in the Adventurer's Guild Safe Haven. Open the {c('QUEST BOARD', 'gold', 'bold')} to embark on a dungeon!")

            # ── Look Around Guild ─────────────────────────────
            elif hub_type == "LOOK":
                dm_speech(
                    f"You glance around the Adventurer's Guildhall. Warm torchlight flickers over scarred oak tables, "
                    f"a crackling hearth, and the parchment-covered Quest Board ({len(available_quests)} posted quest(s)).",
                    label="DM — GUILDHALL",
                )

            # ── Merchant / Quartermaster Shop ────────────────
            elif hub_type == "MERCHANT":
                _run_hub_merchant(
                    player, data_manager, llm_service, party, enemies,
                    combat_memory, story_memory, global_state, world_lore,
                )

            # ── Quest Board ───────────────────────────────────────
            elif hub_type == "QUEST_BOARD":
                if not available_quests:
                    print("   📋 No quests available right now.")
                    continue
                board_lines = []
                for i, q in enumerate(available_quests, 1):
                    q_meta = (QuestLoader.load_quest(q["id"]) or {})
                    diff = q_meta.get("difficulty") or q_meta.get("_meta", {}).get("difficulty", "normal")
                    tag = "⭐ Pre-made" if q["id"] in QuestLoader._PROTECTED_QUESTS else "✨ Generated"
                    b_xp, b_gold = calculate_quest_bounty(diff)
                    board_lines.append(
                        f"{c(f'[{i}]', 'cyan', 'bold')} {c(q['name'], 'white', 'bold')}  {diff_badge(diff)} "
                        f"{c(f'({tag})', 'slate')}  ·  {c(f'Bounty: +{b_xp} XP / +{b_gold}g', 'gold')}"
                    )
                    for d_line in wrap_lines(q.get("description", ""), width=64):
                        board_lines.append(f"    {c(d_line, 'slate')}")
                    if i < len(available_quests):
                        board_lines.append("")
                board_lines.extend(["---", f"{c('[0]', 'slate', 'bold')} Cancel & return to Guildhall"])
                print("\n" + panel("📋 ADVENTURER'S GUILD QUEST BOARD", board_lines, width=76, tone="gold"))

                choice = input(f"\n   {c('Choose quest (number) >', 'emerald', 'bold')} ").strip()
                if not choice.isdigit():
                    print("   ⚠️ Invalid quest selection — returning to the Guildhall.")
                    continue
                choice_int = int(choice)
                if choice_int == 0:
                    continue
                if choice_int > len(available_quests):
                    print(f"   ⚠️ No quest #{choice_int} on the board (choose 1–{len(available_quests)} or 0).")
                    continue

                chosen = available_quests[choice_int - 1]
                chosen_id = chosen["id"]
                print(f"\n   ✦ Accepting quest: {chosen['name']}")
                DataManager.append_to_log(f"[QUEST ACCEPTED] {chosen['name']}")
                story_memory.append(f"[QUEST] Accepted: {chosen['name']}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                # Reset any existing progress/save state for this quest so it plays fresh
                data_manager.delete_quest_state(chosen_id)

                # ── Generate map on-demand for procedural quests ──────
                quest_file = QuestLoader.load_quest(chosen_id)
                is_stub = not quest_file.get("nodes") if quest_file else True

                if is_stub:
                    # This is a generated quest stub — build the full map now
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
                        bestiary_tags = QuestLoader.list_bestiary_tags()
                        full_map = llm_service.generate_quest_map(
                            quest_summary, world_lore, bestiary_tags
                        )
                        QuestLoader.save_generated_quest(chosen_id, full_map)
                        clear_status_line()
                    except Exception as e:
                        clear_status_line()
                        print(f"   \u274c Map generation failed: {e}")
                        continue

                # Launch exploration loop
                result = start_exploration_loop(
                    data_path=data_path,
                    quest_id=chosen_id,
                    starting_node_id=None,  # Use quest entrance
                )

                if result == "EXIT":
                    return "EXIT"
                elif result == "DEFEAT":
                    _handle_hub_rescue(chosen["name"], data_manager, settings)
                elif result == "VICTORY":
                    _finalize_quest_victory(chosen_id, chosen["name"], data_manager, settings)
                # else HUB: just fall back to hub loop naturally

            else:
                print(
                    f"   {c('🤔 [HUB]', 'amber')} Try: {c('QUEST BOARD', 'white')} | {c('SHOP', 'white')} | {c('REST', 'white')} | "
                    f"{c('STATUS', 'white')} | {c('INVENTORY', 'white')} | {c('JOURNAL', 'white')} | "
                    f"{c('HELP', 'white')} | {c('QUIT', 'white')}"
                )

        except KeyboardInterrupt:
            print("\n   Saving and shutting down...")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            return "EXIT"

    return "EXIT"


def resume_from_save(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Resumes a saved campaign at its exact saved phase (`HUB`, `EXPLORATION`, or `COMBAT`)
    without resetting an in-progress quest or active battle back to the Hub.
    """
    data_manager = DataManager(data_path)
    settings = data_manager.load_settings()
    party, enemies, _, _, global_state = data_manager.load_game(settings=settings)
    if not party:
        print("   ❌ No character found in save file. Please start a New Game.")
        return "EXIT"

    phase = str(global_state.get("current_phase") or "HUB").upper()
    quest_id = global_state.get("current_quest_id")
    node_id = global_state.get("current_node_id")
    in_combat = bool(global_state.get("is_in_combat", False) and enemies)

    has_active_quest = bool(quest_id and quest_id != "hub")
    if has_active_quest and (in_combat or phase in ("COMBAT", "EXPLORATION")):
        saved_q = data_manager.load_quest_state(quest_id) or QuestLoader.load_quest(quest_id)
        if saved_q:
            q_name = saved_q.get("name", quest_id)
            res = start_exploration_loop(
                data_path=data_path,
                quest_id=quest_id,
                starting_node_id=node_id,
                resume_in_combat=in_combat,
            )
            if res == "EXIT":
                return "EXIT"
            if res == "DEFEAT":
                _handle_hub_rescue(q_name, data_manager, settings)
                return start_hub_loop(data_path=data_path)
            if res == "VICTORY":
                _finalize_quest_victory(quest_id, q_name, data_manager, settings)
            return start_hub_loop(data_path=data_path)

    if in_combat or phase == "COMBAT":
        res = start_combat_loop(data_path=data_path)
        if res in ("EXIT", "DEFEAT"):
            return res
        return start_hub_loop(data_path=data_path)

    return start_hub_loop(data_path=data_path)
