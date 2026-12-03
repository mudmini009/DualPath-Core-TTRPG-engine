import os
import json
import random
import re
from typing import Optional
from src.models.character import Condition, Character, Stat, Zone
from src.services.llm_service import LLMService
from src.services.data_manager import DataManager
from src.models.toon_converter import TOONConverter
from src.logic.combat_manager import InitiativeQueue
from src.logic.enemy_ai import EnemyAI
from src.logic.enemy_factory import EnemyFactory
from src.ui.dashboard import render_dashboard
from src.router.intent_router import classify_intent
from src.router.intents import execute_fixed_action, handle_creative_intent, _match_inventory_item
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
from src.logic.dungeon_objects import (
    check_trap_on_entry,
    disarm_trap,
    format_temp_buffs,
    interact_chest,
    interact_shrine,
    reveal_room_trap,
)
from src.logic.campaign_arcs import (
    HUB_NPCS,
    advance_campaign_arc,
    build_campaign_quest_summary,
    ensure_campaign_arc,
    get_active_campaign_chapter,
    is_campaign_quest,
    match_npc,
    record_npc_met,
)
from src.logic.merchant import (
    KNOWN_MERCHANT_CONSUMABLES,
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
    render_campaign_arc_banner,
    render_dungeon_map,
    render_exploration_dashboard,
    render_help,
    render_hub_dashboard,
    render_hub_rescue_banner,
    render_journal,
    render_last_stand_banner,
    render_level_up_banner,
    render_merchant_shop,
    render_object_result_banner,
    render_trap_banner,
)
from src.ui.theme import (
    STANDARD_PANEL_WIDTH,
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
    title_str = str(getattr(player, "title", "") or "").strip()
    buffs_str = format_temp_buffs(player)

    lines = [
        f"{c(player.name, 'white', 'bold')}  {c(f'[Lv.{lvl} {player.role}]', 'cyan')}   🪙 Gold: {c(f'{gold_val}g', 'gold', 'bold')}",
        f"HP  {hp_bar(player.hp, player.max_hp)} {player.hp}/{player.max_hp}   |   AC  {c(str(player.ac), 'white', 'bold')}   |   XP  {c(xp_txt, 'cyan')}",
        "---",
        c("STATS", "slate", "bold") + "  " + "  |  ".join(
            f"{(k.name if hasattr(k, 'name') else str(k).upper()[:4])}: {'+' if v >= 0 else ''}{v}"
            for k, v in (player.stats or {}).items()
        ),
    ]
    if title_str:
        lines.insert(1, f"{c('TITLE', 'slate', 'bold')}  {c(title_str, 'violet', 'bold')}")
    if buffs_str:
        lines.append(f"{c('BLESS', 'slate', 'bold')}  {c(buffs_str, 'violet', 'bold')}")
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
    print("\n" + panel("👤 CHARACTER STATUS", lines, width=STANDARD_PANEL_WIDTH, tone="cyan") + "\n")


def _parse_ascii_int(raw: str) -> Optional[int]:
    """Parses base-10 ASCII digits safely (rejects Unicode superscripts like '²')."""
    s = str(raw or "").strip()
    return int(s) if (s.isascii() and s.isdigit()) else None


def _handle_out_of_combat_use(
    player: Character,
    raw_item: str,
    data_manager: DataManager,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    settings: dict,
    llm_service: Optional[LLMService] = None,
) -> None:
    """Allows drinking healing/mana/cure potions safely during Exploration and Hub."""
    inv = list(getattr(player, "inventory", []) or [])
    if not inv:
        print(f"   {c('⚠️ Your backpack is empty!', 'amber')}")
        return

    query = str(raw_item or "").strip()
    if not query:
        auto = next(
            (x for x in inv if any(k in x.lower() for k in ("potion", "antidote", "elixir", "heal", "mana"))),
            None,
        )
        if not auto:
            print(f"   {c('⚠️ Use what? Type INVENTORY to inspect your bag.', 'amber')}")
            return
        query = auto

    found = _match_inventory_item(query, inv, settings=settings)
    if not found:
        q_low = query.lower()
        heal_ab_names = {"second wind", "lay on hands", "pray", "sacred shield", "sanctuary heal", "hunter's mend"}
        for ab in getattr(player, "abilities", []):
            if ab.name.lower() in heal_ab_names and (ab.name.lower() in q_low or q_low in ab.name.lower()):
                if ab.current_uses <= 0:
                    print(f"   {c(f'⚠️ No {ab.name} uses left ({ab.recharge_type.value.replace("_", " ")}).', 'amber')}")
                    return
                if player.hp >= player.max_hp and (ab.name.lower() not in ("sacred shield", "sanctuary heal") or player.condition == Condition.NORMAL):
                    print(f"   {c(f'⚠️ {player.name} is already at full HP ({player.hp}/{player.max_hp})!', 'amber')}")
                    return
                ab.current_uses -= 1
                res = RulesEngine.resolve_ability(player, player, ab.name, enemies=[])
                print(f"   ✨ {res.get('message', f'Used {ab.name}!')}")
                if data_manager:
                    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return
        miss_msg = f"⚠️ You do not have '{query}' in your inventory."
        print(f"   {c(miss_msg, 'amber')}")
        if player.hp < player.max_hp:
            tip_msg = "💡 Tip: Type 'rest' in a safe/cleared room to recover 50% HP!"
            print(f"   {c(tip_msg, 'slate')}")
        return

    spec = KNOWN_MERCHANT_CONSUMABLES.get(found.lower().strip())
    if spec is None:
        svc = llm_service or LLMService(settings=settings)
        spec = svc.categorize_item(found)

    is_consumable = bool(spec.get("is_consumable", False))
    effect_type = str(spec.get("effect_type", "NONE") or "NONE").upper().strip()
    if not is_consumable or effect_type in ("NONE", "DAMAGE", "NARRATIVE"):
        if effect_type == "DAMAGE":
            print(f"   {c(f'💣 `{found}` is a combat throwable and cannot be used safely out of combat.', 'amber')}")
        else:
            print(f"   {c(f'⚙️ `{found}` is not a consumable potion you can use here.', 'slate')}")
        return

    if effect_type in ("SMALL_HEAL", "HEAL", "BIG_HEAL") and player.hp >= player.max_hp:
        print(f"   {c(f'⚠️ {player.name} is already at full HP ({player.hp}/{player.max_hp})! `{found}` was NOT consumed.', 'amber')}")
        return
    if effect_type in ("RESTORE_ABILITY", "MANA") and not any(
        a.current_uses < a.max_uses for a in (getattr(player, "abilities", []) or [])
    ):
        print(f"   {c(f'⚠️ All abilities are already at full charges! `{found}` was NOT consumed.', 'amber')}")
        return
    if effect_type == "CURE" and player.condition == Condition.NORMAL:
        print(f"   {c(f'⚠️ {player.name} has no conditions to cure! `{found}` was NOT consumed.', 'amber')}")
        return

    res = RulesEngine.resolve_item(player, found, effect_type, target=player, enemies=[])
    if res.get("is_hit"):
        if found in player.inventory:
            player.inventory.remove(found)
        print(f"   🧪 [SYSTEM] Used '{found}' — {res['message']}")
        DataManager.append_to_log(f"[USE] {player.name} used '{found}': {res['message']}")
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
    else:
        print(f"   {c('⚠️ ' + str(res.get('message', 'Could not use item.')), 'amber')}")


def _print_inventory_panel(player) -> None:
    """Renders the player's backpack items and gold purse cleanly."""
    gold_val = getattr(player, "gold", 0)
    lines = [f"🪙 Gold Purse: {c(f'{gold_val}g', 'gold', 'bold')}", "---"]
    if player.inventory:
        lines.extend(f"[{idx}] {item}" for idx, item in enumerate(player.inventory, 1))
    else:
        lines.append(c("Your backpack is currently empty.", "slate"))
    print("\n" + panel(f"🎒 {player.name.upper()}'S PACK", lines, width=STANDARD_PANEL_WIDTH, tone="gold") + "\n")

def start_combat_loop(data_path: str = "data/active/campaign_active.json") -> str:
    """
    Main Combat Loop.
    Returns: "RESTART", "VICTORY", "DEFEAT", or "EXIT".
    """
    global DEBUG_MODE
    print("\n" + panel(
        "🔱 COMBAT ENCOUNTER",
        [c(ln, "slate") for ln in wrap_lines("Fight your way — use shortcuts OR describe any combo or creative stunt in plain English! ('?' for help)", width=68)],
        width=STANDARD_PANEL_WIDTH,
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
        debug_print("✅ LLM Arbiter Online")
    except Exception as e:
        print(f"❌ Failed to load LLM Service: {e}")
        return "EXIT"

    if not party:
        print(f"❌ Error: No party data found in {data_path}")
        return "EXIT"

    # Set Active Characters for Testing
    # Intialize Turn Queue
    queue = InitiativeQueue(party, enemies)
    dashboard_shown_for_turn = False

    while True:
        try:
            if queue.is_combat_over():
                living_players = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
                if not living_players:
                    return "DEFEAT"
                enemies.clear()
                global_state["is_in_combat"] = False
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "VICTORY"

            current_actor = queue.get_current_actor()

            if not current_actor:
                print("   ⚠️ Error: No active actors in queue!")
                break

            turn_start_debuff = current_actor.condition in (Condition.PRONE, Condition.BLINDED, Condition.RESTRAINED)

            # --- TURN LOGIC ---
            if current_actor in party:
                if current_actor.condition == Condition.STUNNED:
                    print(f"   ⚡ {current_actor.name} is STUNNED and loses their turn (recovers afterwards)!")
                    DataManager.append_to_log(f"[SYSTEM] {current_actor.name} is STUNNED and skipped turn (recovered).")
                    current_actor.condition = Condition.NORMAL
                    queue.advance_turn()
                    dashboard_shown_for_turn = False
                    from src.logic.time_manager import TimeManager
                    TimeManager.advance_turn(global_state)
                    continue

                if not dashboard_shown_for_turn:
                    render_dashboard(party, enemies)
                    turn_banner = f"[{current_actor.name}'s Turn]"
                    print(f"  {c(turn_banner, 'cyan', 'bold')}  {c('(Type naturally in plain English, or ? for help)', 'slate')}")
                    dashboard_shown_for_turn = True

                print(f"   {c('Action >', 'emerald', 'bold')} ", end="", flush=True)
                user_input = input()

                # RESTART / FAST COMMANDS LOGIC
                cmd_lower = user_input.lower().strip()
                cmd_clean = re.sub(r"[?!.]+$", "", cmd_lower).strip()
                if cmd_lower == 'debug':
                    DEBUG_MODE = not DEBUG_MODE
                    print(f"   🔧 Debug Mode is now {'ON' if DEBUG_MODE else 'OFF'}")
                    continue
                if cmd_lower in ['help', 'h', '?'] or cmd_clean in ('what do i do', 'what can i do', 'controls', 'commands'):
                    render_help("combat")
                    continue
                if cmd_clean in ('inventory', 'inv', 'bag', 'pack', 'items', 'check bag', 'check my bag', 'open bag', 'my items'):
                    _print_inventory_panel(current_actor)
                    continue
                if cmd_clean in ('status', 'stats', 'sheet', 'character', 'hp'):
                    _print_status_panel(current_actor)
                    continue
                if cmd_lower == 'restart':
                    if global_state.get("current_quest_id") not in (None, "", "hub"):
                        print(f"   {c('🛑 [SYSTEM] You cannot restart a dungeon encounter — fight, use a skill, or type flee!', 'amber')}")
                        continue
                    return "RESTART"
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
                    if not escaped and not current_actor.has_acted and not current_actor.has_moved:
                        continue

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

                # Error / Unknown handling
                elif decision.get('type') == 'ERROR':
                    print(f"   ❌ Error: {decision.get('message')}")
                    continue # Skip to re-prompt
                elif decision.get('type') not in ('FIXED', 'FIXED_COMBO', 'CREATIVE'):
                    print("   🤔 Not sure what action to take. Type '?' for combat controls or describe a clear action.")
                    continue
            
            else:
                # --- 4. ENEMY TURN ---
                if current_actor.condition in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                    debug_print(f"   [SYSTEM] Skipping non-active enemy {current_actor.name} ({current_actor.condition.name}).")
                else:
                    print(f"\n  {c(f'⚔️ [{current_actor.name}\'s Turn]', 'crimson', 'bold')}")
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

            # 1-turn debuff decay (PRONE/BLINDED/RESTRAINED clear at end of the affected combatant's turn)
            if turn_start_debuff and current_actor.condition in (Condition.PRONE, Condition.BLINDED, Condition.RESTRAINED) and current_actor.hp > 0:
                old_debuff = current_actor.condition.name
                current_actor.condition = Condition.NORMAL
                print(f"   ✨ {current_actor.name} recovers from {old_debuff}.")

            # --- 5. CHECK WIN/LOSS CONDITIONS BEFORE ADVANCING ROUND ---
            active_players = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
            active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]]

            if not active_players:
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

                print("\n" + panel("🏆 VICTORY — ENEMIES DEFEATED", victory_lines, width=STANDARD_PANEL_WIDTH, tone="emerald") + "\n")
                if prog and prog["leveled_up"] and party:
                    render_level_up_banner(party[0], prog)

                if combat_memory:
                    print(f"\n   [System] Summarizing combat for Story Memory...")
                    summary = llm_service.summarize_combat(combat_memory)
                    for idx, s_ln in enumerate(wrap_lines(summary, width=60)):
                        pref = "   📖 [STORY MEMORY] " if idx == 0 else "                      "
                        print(f"{pref}{s_ln}")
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

            queue.advance_turn()
            dashboard_shown_for_turn = False
            from src.logic.time_manager import TimeManager
            TimeManager.advance_turn(global_state)

            # --- 4.5 AUTO-SAVE ---
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        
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

def ensure_quick_battle_enemies(data_path: str = "data/active/campaign_active.json") -> bool:
    """Populates a level-scaled Quick Battle encounter if the save currently has no standing foes."""
    dm = DataManager(data_path)
    settings = dm.load_settings()
    party, enemies, cm, sm, gs = dm.load_game(settings=settings)
    if not party:
        return False
    living_enemies = [e for e in (enemies or []) if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)]
    if living_enemies:
        return True

    hero = party[0]
    spawned = [EnemyFactory.create("skirmisher", hero, enemy_index=1, enemy_name="Arena Raider")]
    if getattr(hero, "level", 1) >= 2:
        spawned.append(EnemyFactory.create("minion", hero, enemy_index=2, enemy_name="Arena Scrapper"))
    for p in party:
        p.zone = Zone.NEAR
        p.reset_turn()
        p.used_last_stand = False
    gs["current_phase"] = "COMBAT"
    gs["is_in_combat"] = True
    dm.save_game(party, spawned, combat_memory=cm, story_memory=sm, global_state=gs)
    return True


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

    role_inferred = "Boss" if "boss" in tag else ("Skirmisher" if "ambusher" in tag else "Enemy")
    return Character(
        id=f"e{enemy_index}",
        name=tag.replace("_", " ").title(),
        role=role_inferred,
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
    q_obj = data_manager.load_quest_state(chosen_id) or QuestLoader.load_quest(chosen_id) or {}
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
        print("\n" + panel("🪙 GUILD BOUNTY CLAIMED", bounty_lines, width=STANDARD_PANEL_WIDTH, tone="emerald"))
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
        p.temp_buffs = {}
        p.used_last_stand = False
    story_memory.append(f"[QUEST COMPLETE] Conquered {chosen_name} (+{b_xp} XP, +{b_gold}g).")

    if is_campaign_quest(chosen_id):
        arc_state = ensure_campaign_arc(global_state)
        adv = advance_campaign_arc(global_state, chosen_id, player=party[0] if party else None)
        if adv.get("advanced"):
            render_campaign_arc_banner(arc_state, adv)
            if adv.get("arc_completed") and party:
                if adv.get("prog") and adv["prog"].get("leveled_up"):
                    render_level_up_banner(party[0], adv["prog"])
                    story_memory.append(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}.")
                    DataManager.append_to_log(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}")
                story_memory.append(
                    f"[CAMPAIGN] Completed {arc_state.get('arc_name', 'The Shattered Signet Conspiracy')}! "
                    f"(+{adv['finale_xp']} XP, +{adv['finale_gold']}g)"
                )
                DataManager.append_to_log(
                    f"[CAMPAIGN COMPLETE] {arc_state.get('arc_name', '')} (+{adv['finale_xp']} XP, +{adv['finale_gold']}g)"
                )
            elif adv.get("next_chapter"):
                nxt = adv["next_chapter"]
                story_memory.append(f"[CAMPAIGN] Unlocked {nxt['name']} after clearing {chosen_name}.")
                DataManager.append_to_log(f"[CAMPAIGN] Unlocked {nxt['name']}")

    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
    data_manager.delete_quest_state(chosen_id)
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
    q_diff_init = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
    default_max_rests = 3 if str(q_diff_init).strip().lower() == "deadly" else 2
    quest_data.setdefault("short_rests_max", default_max_rests)
    quest_data.setdefault("short_rests_remaining", default_max_rests)

    # Resolve starting node cleanly against quest_data["nodes"]
    nodes_dict = quest_data.get("nodes", {})
    was_active_quest = (global_state.get("current_quest_id") == quest_id)
    saved_node = (
        global_state.get("current_node_id")
        if was_active_quest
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
        nonlocal party, player, enemies, combat_memory, story_memory, global_state, world_lore
        party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
        if party:
            player = party[0]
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
                    width=STANDARD_PANEL_WIDTH,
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

    def _resolve_exploration_ko(source_label: str) -> Optional[str]:
        """Resolves Solo Last Stand or Hub Rescue defeat if a trap/chest/shrine drops HP to 0."""
        nonlocal party, enemies, combat_memory, story_memory, global_state
        if player.hp > 0 and player.condition not in (Condition.UNCONSCIOUS, Condition.DEAD):
            return None
        q_diff_ls = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "normal")
        ls_dc = get_last_stand_dc(q_diff_ls)
        if player.condition == Condition.UNCONSCIOUS and not getattr(player, "used_last_stand", False):
            ls_res = RulesEngine.resolve_last_stand(player, dc=ls_dc)
            render_last_stand_banner(player, ls_res)
            story_memory.append(f"[LAST STAND] {ls_res['message']} ({source_label})")
            DataManager.append_to_log(f"[LAST STAND] {ls_res['message']} ({source_label})")
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
        if player.hp <= 0 or player.condition in (Condition.UNCONSCIOUS, Condition.DEAD):
            global_state["is_in_combat"] = False
            enemies = []
            data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
            data_manager.save_quest_state(quest_id, quest_data)
            return "DEFEAT"
        return None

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

    def _handle_exploration_interact(active_node: dict, interact_query: str) -> Optional[str]:
        """Disarms traps, opens/forces locked chests, or prays at shrines inside `active_node`."""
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

        # Determine target action cleanly (explicit keyword first, else active object fallback)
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
                DataManager.append_to_log(f"[TRAP DISARMED] {d_res['trap'].get('name', 'Trap')} (+{d_res['xp']} XP, +{d_res['gold']}g)")
                story_memory.append(f"[TRAP] Disarmed {d_res['trap'].get('name', 'trap')} in {active_node.get('name', 'room')}.")
                if d_res.get("prog") and d_res["prog"].get("leveled_up"):
                    render_level_up_banner(player, d_res["prog"])
                    story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
                data_manager.save_quest_state(quest_id, quest_data)
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return None

            # Triggered on failed disarm
            render_trap_banner(player, d_res["trap"], {**d_res, "event": "triggered"})
            sr = d_res.get("save_result") or {}
            DataManager.append_to_log(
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
                DataManager.append_to_log(f"[CHEST OPENED] {chest_name}: {loot_str}, +{c_res['loot_gold']}g, +{c_res['xp']} XP")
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
            DataManager.append_to_log(f"[CHEST FAILED] {chest_name} via {mode} ({c_res['total']} vs DC {c_res['dc']})")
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
                DataManager.append_to_log(f"[SHRINE BACKLASH] {shrine_name} (-{sr.get('damage_taken', 0)} HP)")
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
            DataManager.append_to_log(f"[SHRINE] {shrine_name}: {eff_str} (+{s_res['xp']} XP)")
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
                for ln in wrap_lines(f"📜 [CODEX] Discovered lore clue in {current_node.get('name', current_node_id)}! (Type 'journal' to review.)", width=70):
                    print(f"   {ln}")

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
            if party:
                player = party[0]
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

            choice_num = _parse_ascii_int(stripped)
            if choice_num is not None:
                connected = current_node.get("connected_to", [])
                entrance_id = QuestLoader.get_entrance_node_id(quest_data)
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
            if intent_type == "QUIT" or stripped.lower() in ["exit", "quit", "q"]:
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return "EXIT"

            # ─── RETURN TO HUB ───────────────────────────────────
            if intent_type == "EXIT_HUB" or stripped.lower() in ["hub", "return to guild", "leave"]:
                # Only allow leaving from the entrance node
                entrance = QuestLoader.get_entrance_node_id(quest_data)
                if global_state["current_node_id"] == entrance:
                    print("   🏠 [SYSTEM] You head back to the Adventurer's Guild.")
                    global_state["current_phase"] = "HUB"
                    global_state["current_quest_id"] = "hub"
                    global_state["current_node_id"] = "hub_main"
                    for p in party:
                        p.temp_buffs = {}
                        p.used_last_stand = False
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                    return "HUB"
                else:
                    print("   🛑 [SYSTEM] You can't leave from here — find your way back to the entrance first.")
                    continue

            # ─── LOOK / INSPECT ──────────────────────────────────
            elif intent_type == "LOOK":
                revealed_trap = reveal_room_trap(current_node)
                if revealed_trap:
                    data_manager.save_quest_state(quest_id, quest_data)
                    print(
                        f"   💥 {c('[PERCEPTION]', 'amber', 'bold')} Your search uncovers a hidden trap: "
                        f"{c(revealed_trap.get('name', 'Dungeon Trap'), 'white', 'bold')} "
                        f"(Disarm DC {revealed_trap.get('disarm_dc', 12)} · type 'disarm' or watch your step)!"
                    )
                    DataManager.append_to_log(f"[TRAP SPOTTED] Search revealed {revealed_trap.get('name', 'Trap')} in {current_node.get('name', '')}")
                print(f"   {c('🔍 Examining surroundings...', 'slate')}", end="\r", flush=True)
                world_lore = data_manager.load_lore()
                active_clues = QuestLoader.get_discovered_lore(quest_data)
                narration = llm_service.narrate_exploration_look(
                    current_node, world_lore, quest_data=quest_data,
                    story_memory=story_memory, active_clues=active_clues, global_state=global_state,
                    focus_target=intent.get("raw_target", ""),
                )
                clear_status_line()
                dm_speech(narration, label=f"DM — {current_node.get('name', 'Inspect')}")
                DataManager.append_to_log(f"[LOOK] {narration}")

            # ─── INTERACT (Trap Disarm / Chest / Shrine) ─────────
            elif intent_type == "INTERACT":
                interact_query = f"{intent.get('raw_target', '')} {stripped}".strip()
                interact_res = _handle_exploration_interact(current_node, interact_query)
                if interact_res == "DEFEAT":
                    return "DEFEAT"

            # ─── USE CONSUMABLE OUT OF COMBAT ────────────────────
            elif intent_type == "USE":
                _handle_out_of_combat_use(
                    player, intent.get("raw_target", ""), data_manager,
                    party, enemies, combat_memory, story_memory, global_state, settings,
                    llm_service=llm_service,
                )

            # ─── REST ────────────────────────────────────────────
            elif intent_type == "REST":
                rejection = get_rest_rejection_message(current_node)
                if rejection:
                    print(f"   {rejection}")
                    DataManager.append_to_log(f"[SYSTEM] REST blocked: {rejection}")
                else:
                    max_r = int(quest_data.get("short_rests_max", 2))
                    rests_left = int(quest_data.get("short_rests_remaining", max_r))
                    if rests_left <= 0:
                        msg = f"🛑 [SYSTEM] No camp supplies left for this delve ({max_r}/{max_r} Short Rests used). Drink potions, use skills, or return to the Guild for a Long Rest."
                        print(f"   {msg}")
                        DataManager.append_to_log(f"[SYSTEM] {msg}")
                    else:
                        quest_data["short_rests_remaining"] = rests_left - 1
                        data_manager.save_quest_state(quest_id, quest_data)
                        rest_log = TimeManager.apply_short_rest(party, global_state)
                        for idx, r_ln in enumerate(wrap_lines(f"{rest_log} (Short Rests left: {quest_data['short_rests_remaining']}/{max_r})", width=68)):
                            pref = "   💤 [SYSTEM] " if idx == 0 else "               "
                            print(f"{pref}{r_ln}")
                        from src.models.character import RechargeType
                        depleted_lr = [a.name for a in getattr(player, "abilities", []) if a.recharge_type == RechargeType.LONG_REST and a.current_uses < a.max_uses]
                        if depleted_lr:
                            print(f"   {c('💡 Note: Long Rest skills (' + ', '.join(depleted_lr) + ') recharge at the Guildhall.', 'slate')}")
                        DataManager.append_to_log(f"[SYSTEM] {rest_log} (Rests left: {quest_data['short_rests_remaining']}/{max_r})")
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
                        for ln in wrap_lines(f"📜 [CODEX] Discovered lore clue in {new_node['name']}! (Type 'journal' to review.)", width=70):
                            print(f"   {ln}")

                    # grants_item: auto-pickup on first visit (withheld behind uncleared puzzle until solved!)
                    granted = new_node.get("grants_item")
                    is_locked_behind_puzzle = (new_node.get("event_type") == "puzzle" and not new_node.get("cleared", False))
                    if granted and not is_locked_behind_puzzle and granted not in (player.inventory or []):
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

                # ── Step 2.5: Trap Check on Entry ───────────────────
                trap_res = check_trap_on_entry(player, new_node)
                if trap_res:
                    render_trap_banner(player, trap_res["trap"], trap_res)
                    data_manager.save_quest_state(quest_id, quest_data)
                    if trap_res["event"] == "spotted":
                        DataManager.append_to_log(
                            f"[TRAP SPOTTED] {trap_res['trap'].get('name', 'Trap')} in {new_node['name']}"
                        )
                    elif trap_res["event"] == "triggered":
                        sr = trap_res.get("save_result") or {}
                        DataManager.append_to_log(
                            f"[TRAP TRIGGERED] {trap_res['trap'].get('name', 'Trap')} in {new_node['name']} (-{sr.get('damage_taken', 0)} HP)"
                        )
                        story_memory.append(
                            f"[TRAP] Triggered {trap_res['trap'].get('name', 'trap')} in {new_node['name']}."
                        )
                        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                        ko_res = _resolve_exploration_ko(trap_res["trap"].get("name", "Dungeon Trap"))
                        if ko_res == "DEFEAT":
                            return "DEFEAT"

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
                        wrap_lines(obstacle, width=64) + ["---"] + [
                            c(ln, "amber") for ln in wrap_lines(
                                f"Describe how you overcome it (Roll Check DC {base_dc}). Type 'back' or [exit#] to retreat.",
                                width=66,
                            )
                        ],
                        width=STANDARD_PANEL_WIDTH,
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

                    # Preserve Last Stand consumption if the hero just survived this room's entry trap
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
                    DataManager.append_phase_header("COMBAT", display_name)

                    # Atomic save before handing to combat loop
                    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

                    # ── Handoff to existing Combat Loop (UNTOUCHED) ────
                    combat_result = start_combat_loop(data_path=data_path)

                    # Reload state after combat and refresh local `player` alias cleanly
                    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
                    if party:
                        player = party[0]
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
                if current_node.get("event_type") != "puzzle" or current_node.get("cleared", True):
                    print("   🤔 There is no active puzzle obstacle in this room.")
                    continue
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

                    for idx, a_ln in enumerate(wrap_lines(f'"{reason}"', width=58)):
                        pref = "\n   🎯 [ARBITER] " if idx == 0 else "                "
                        print(f"{pref}{a_ln}")
                    print(f"   🎲 Roll: d20({roll}) + {check_stat}({modifier}) = {total}  vs  DC {modified_dc}")

                    if total >= modified_dc:
                        print(f"   ✅ SUCCESS! You overcome the obstacle!")
                        QuestLoader.mark_cleared(quest_data, current_node.get("node_id", global_state["current_node_id"]))
                        data_manager.save_quest_state(quest_id, quest_data)

                        granted_puzzle_item = current_node.get("grants_item")
                        if granted_puzzle_item and granted_puzzle_item not in (player.inventory or []):
                            player.inventory = player.inventory or []
                            player.inventory.append(granted_puzzle_item)
                            print(f"   🎁 [SYSTEM] With the obstacle cleared, you claim: {granted_puzzle_item}")
                            DataManager.append_to_log(f"[ITEM] Found: {granted_puzzle_item}")
                            story_memory.append(f"[ITEM] Found '{granted_puzzle_item}' in {current_node.get('name', 'room')}.")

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
                                width=STANDARD_PANEL_WIDTH,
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
                    f"   {c('🤔 [SYSTEM]', 'amber')} Not sure how to interpret that here.\n"
                    f"      Try {c('LOOK', 'white')}, {c('[1..N] exit', 'white')}, {c('DISARM/OPEN/PRAY', 'white')}, "
                    f"{c('MAP', 'white')}, {c('JOURNAL', 'white')}, {c('REST', 'white')}, or {c('HELP', 'white')}."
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

    needs_redraw = True
    while True:
        catalog = get_catalog()
        if needs_redraw:
            render_merchant_shop(player, catalog, global_state=global_state)
        raw = input(f"   {c('Shop ([1-N] Buy, S Sell, 0 Leave) >', 'gold', 'bold')} ").strip()
        low = raw.lower()

        if not raw:
            needs_redraw = False
            continue
        if low in ("0", "back", "go back", "leave", "leave shop", "exit", "exit shop", "return", "step away", "quit", "q"):
            farewell = llm_service.narrate_merchant_voice(
                player, event_type="leave", world_lore=world_lore, global_state=global_state
            )
            dm_speech(farewell, label="🪙 GUILD QUARTERMASTER")
            break

        if low in ("s", "sell"):
            sellables = list_sellable_items(player)
            if not sellables:
                print(f"   {c('🎒 You have no salvage or extra items to sell right now.', 'amber')}")
                needs_redraw = False
                continue
            sell_lines = []
            for idx, entry in enumerate(sellables, 1):
                price_lbl = f"+{entry['price']}g"
                sell_lines.append(
                    f"  {c(f'[{idx}]', 'cyan', 'bold')} {pad_right(entry['name'], 32)} {c(price_lbl, 'gold', 'bold')}"
                )
            sell_lines.extend(["---", f"  {c('[0]', 'slate', 'bold')} Cancel"])
            print("\n" + panel("🪙 SELL LOOT & SALVAGE", sell_lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))
            sel_in = input(f"   {c('Sell item number (0 cancel) >', 'cyan', 'bold')} ").strip()
            sel_num = _parse_ascii_int(sel_in)
            if sel_num is None or sel_num == 0 or sel_num > len(sellables):
                needs_redraw = False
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
                needs_redraw = True
            else:
                print(f"   {c('⚠️ ' + s_res['message'], 'amber')}")
                needs_redraw = False
            continue

        idx = _parse_ascii_int(raw)
        if idx is not None:
            if not (1 <= idx <= len(catalog)):
                print(f"   {c(f'⚠️ Enter 1-{len(catalog)}, S to sell, or 0 to leave.', 'amber')}")
                needs_redraw = False
                continue
            chosen_item = catalog[idx - 1]
            b_res = buy_item(player, chosen_item["id"], global_state=global_state)
            if b_res["ok"]:
                for idx, p_ln in enumerate(wrap_lines(f"{b_res['message']}  🪙 Purse left: {b_res['gold_left']}g", width=66)):
                    pref = "   ✅ " if idx == 0 else "      "
                    print(f"{pref}{c(p_ln, 'emerald', 'bold')}")
                DataManager.append_to_log(f"[MERCHANT] {b_res['message']}")
                data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                voice = llm_service.narrate_merchant_voice(
                    player, event_type="buy", item_name=chosen_item["name"],
                    world_lore=world_lore, global_state=global_state,
                )
                dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
                needs_redraw = True
            else:
                tone = "crimson" if b_res.get("reason") == "insufficient_gold" else "amber"
                print(f"   {c('⚠️ ' + b_res['message'], tone)}")
                if b_res.get("reason") == "insufficient_gold":
                    voice = llm_service.narrate_merchant_voice(
                        player, event_type="cannot_afford", item_name=chosen_item["name"],
                        world_lore=world_lore, global_state=global_state,
                    )
                    dm_speech(voice, label="🪙 GUILD QUARTERMASTER")
                needs_redraw = False
            continue

        print(f"   {c(f'⚠️ Enter 1-{len(catalog)} to buy, S to sell loot, or 0 to leave.', 'amber')}")
        needs_redraw = False


def _run_hub_npc_talk(
    player: Character,
    raw_target: str,
    data_manager: DataManager,
    llm_service: LLMService,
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
    arc_state = ensure_campaign_arc(global_state)
    active_chapter = get_active_campaign_chapter(global_state)

    npc = match_npc(raw_target) if str(raw_target or "").strip() else None
    if npc is None:
        roster_lines = []
        met_ids = set(arc_state.get("npc_met", []))
        for idx, entry in enumerate(HUB_NPCS, 1):
            badge = c("Spoken", "emerald") if entry["id"] in met_ids else c("New", "gold")
            roster_lines.append(
                f"  {c(f'[{idx}]', 'cyan', 'bold')} {entry['icon']} {c(entry['name'], 'white', 'bold')} "
                f"{c(f'({entry['role']})', 'slate')}  [{badge}]"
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
        pick = input(f"   {c('Speak with ([1-3], name, or 0 leave) >', 'emerald', 'bold')} ").strip()
        if not pick or pick.lower() in ("0", "back", "leave", "exit", "quit", "q"):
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
    DataManager.append_to_log(f"[NPC:{npc['name']}] {opening}")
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
        DataManager.append_to_log(f"[{player.name} -> {npc['name']}] {prompt_str}\n[NPC:{npc['name']}] {reply}")

        if npc["id"] == "guildmaster" and active_chapter and any(
            w in low for w in ("mission", "campaign", "chapter", "signet", "report")
        ):
            print(f"   {c('💡 Tip: Type', 'slate')} {c('start', 'gold', 'bold')} {c('to embark on ' + active_chapter['name'] + ' directly!', 'slate')}")

    return None


def _launch_quest_from_hub(
    chosen: dict,
    data_manager: DataManager,
    llm_service: LLMService,
    settings: dict,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str,
) -> Optional[str]:
    """Accepts a quest board or campaign chapter entry, builds its dungeon map if needed, and runs exploration."""
    chosen_id = chosen["id"]
    print(f"\n   ✦ Accepting quest: {chosen['name']}")
    DataManager.append_to_log(f"[QUEST ACCEPTED] {chosen['name']}")
    story_memory.append(f"[QUEST] Accepted: {chosen['name']}")
    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)

    # Reset any existing progress/save state for this quest so it plays fresh
    data_manager.delete_quest_state(chosen_id)

    if chosen.get("_is_campaign") or is_campaign_quest(chosen_id):
        ch = chosen.get("_chapter") or get_active_campaign_chapter(global_state)
        if ch:
            quest_summary = build_campaign_quest_summary(ch)
            print("   🗺️  [SYSTEM] Forging Campaign Chapter map...", end="\r")
            try:
                bestiary_tags = QuestLoader.list_bestiary_tags()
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
        quest_file = QuestLoader.load_quest(chosen_id)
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
                bestiary_tags = QuestLoader.list_bestiary_tags()
                full_map = llm_service.generate_quest_map(quest_summary, world_lore, bestiary_tags)
                if not isinstance(full_map, dict) or not isinstance(full_map.get("nodes"), dict):
                    raise ValueError("Invalid generated quest map")
                QuestLoader.save_generated_quest(chosen_id, full_map)
                clear_status_line()
            except Exception as e:
                clear_status_line()
                print(f"   \u274c Map generation failed: {e}")
                return None

    result = start_exploration_loop(
        data_path=data_manager.data_path,
        quest_id=chosen_id,
        starting_node_id=None,
    )
    if result == "EXIT":
        return "EXIT"
    if result == "DEFEAT":
        _handle_hub_rescue(chosen["name"], data_manager, settings)
    elif result == "VICTORY":
        _finalize_quest_victory(chosen_id, chosen["name"], data_manager, settings)
    return None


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

    has_prior_beats = any(not str(e).startswith("[PROLOGUE] ") for e in (story_memory or []))
    welcome = llm_service.narrate_hub_welcome(
        player.name, world_lore, story_memory, "" if has_prior_beats else prologue_text, global_state=global_state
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
            stripped_hub = user_input.strip().lower().rstrip("?!.")
            _instant_hub_cmds = {
                "look", "l", "rest", "camp", "sleep", "quest", "quests", "quest board", "board",
                "status", "stats", "sheet", "inventory", "inv", "bag", "pack", "items",
                "journal", "codex", "lore", "help", "h", "?", "what do i do", "what can i do",
                "shop", "merchant", "store", "talk", "speak", "quit", "exit", "q",
            }
            if stripped_hub not in _instant_hub_cmds:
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

            # ── Use Potion / Elixir in Hub ───────────────────
            elif hub_type == "USE":
                _handle_out_of_combat_use(
                    player, hub_intent.get("raw_target", ""), data_manager,
                    party, enemies, combat_memory, story_memory, global_state, settings,
                    llm_service=llm_service,
                )

            # ── Talk to Guildhall NPCs ────────────────────────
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

            # ── Merchant / Quartermaster Shop ────────────────
            elif hub_type == "MERCHANT":
                _run_hub_merchant(
                    player, data_manager, llm_service, party, enemies,
                    combat_memory, story_memory, global_state, world_lore,
                )

            # ── Quest Board ───────────────────────────────────────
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
                    })
                for q in available_quests:
                    if active_ch and q["id"] == active_ch["quest_id"]:
                        continue
                    board_entries.append(q)

                if not board_entries:
                    print("   📋 No quests available right now.")
                    continue
                board_lines = []
                for i, q in enumerate(board_entries, 1):
                    if q.get("_is_campaign"):
                        ch = q["_chapter"]
                        diff = ch.get("difficulty", "normal")
                        stage_num = int(ch.get("stage", 0)) + 1
                        tag = f"👑 Campaign Ch.{stage_num}/3"
                        tag_col = "violet"
                    else:
                        q_meta = (QuestLoader.load_quest(q["id"]) or {})
                        diff = q_meta.get("difficulty") or q_meta.get("_meta", {}).get("difficulty", "normal")
                        tag = "⭐ Pre-made" if q["id"] in QuestLoader._PROTECTED_QUESTS else "✨ Generated"
                        tag_col = "slate"
                    b_xp, b_gold = calculate_quest_bounty(diff)
                    board_lines.append(
                        f"{c(f'[{i}]', 'cyan', 'bold')} {c(q['name'], 'white', 'bold')}  {diff_badge(diff)}"
                    )
                    board_lines.append(
                        f"    {c(tag, tag_col)}  ·  {c(f'Bounty: +{b_xp} XP / +{b_gold}g', 'gold')}"
                    )
                    for d_line in wrap_lines(q.get("description", ""), width=66):
                        board_lines.append(f"    {c(d_line, 'slate')}")
                    if i < len(board_entries):
                        board_lines.append("")
                board_lines.extend(["---", f"{c('[0]', 'slate', 'bold')} Cancel & return to Guildhall"])
                print("\n" + panel("📋 ADVENTURER'S GUILD QUEST BOARD", board_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))

                choice = input(f"\n   {c('Choose quest (number) >', 'emerald', 'bold')} ").strip()
                choice_int = _parse_ascii_int(choice)
                if choice_int is None:
                    print("   ⚠️ Invalid quest selection — returning to the Guildhall.")
                    continue
                if choice_int == 0:
                    continue
                if choice_int > len(board_entries):
                    print(f"   ⚠️ No quest #{choice_int} on the board (choose 1–{len(board_entries)} or 0).")
                    continue

                launch_res = _launch_quest_from_hub(
                    board_entries[choice_int - 1], data_manager, llm_service, settings,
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

    # Guard against corrupted/unrecovered 0 HP / UNCONSCIOUS saves (e.g., interrupted Quick Battle defeat)
    if all(p.condition in (Condition.DEAD, Condition.UNCONSCIOUS) or p.hp <= 0 for p in party):
        _handle_hub_rescue("the dungeon", data_manager, settings)
        return start_hub_loop(data_path=data_path)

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
