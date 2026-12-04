"""Path B (Creative Action) Arbiter judgment, condition/item validation & DM narration."""
import re
from typing import Any, Deque, Dict, List, Optional, Tuple
from src.logic.rules_engine import RulesEngine
from src.models.character import Character, Condition, Stat
from src.router.target_matching import _find_target, _match_inventory_item
from src.services.llm_service import LLMService
from src.ui.theme import dm_speech, wrap_lines

_ALLOWED_CREATIVE_CONDITIONS = {"RESTRAINED", "PRONE", "BLINDED", "STUNNED", "PACIFIED"}


def handle_creative_intent(
    decision: dict,
    user_input: str,
    player: Character,
    party: List[Character],
    enemies: List[Character],
    llm_service: LLMService,
    debug_print,
    combat_memory: Optional[Deque[str]] = None,
    story_memory: Optional[Deque[str]] = None,
    settings: Optional[Dict[str, Any]] = None,
    global_state: Optional[Dict[str, Any]] = None,
    world_lore: str = "",
    active_clues: Optional[List[str]] = None,
) -> Tuple[bool, Optional[str]]:
    """Handles Path B (Creative) logic and side effects."""
    description = decision.get('description', user_input)
    debug_print(f"   🤔 Arbiter Judging: '{description}'")

    judgment = llm_service.get_creative_judgment(
        party, enemies, player, description,
        combat_memory=combat_memory, story_memory=story_memory,
        global_state=global_state, world_lore=world_lore, active_clues=active_clues,
    )

    if judgment.get('allowed'):
        debug_print(f"   ✅ Allowed! Reason: {judgment.get('reason')}")

        default_dc = 10
        if settings is not None:
            default_dc = settings.get("engine", {}).get("default_dc", 10)
        stat_str = str(judgment.get('check_stat') or 'PHYS').strip().upper()
        raw_dc = judgment.get('dc', default_dc)
        try:
            dc = max(5, min(20, int(raw_dc) if raw_dc is not None else default_dc))
        except (ValueError, TypeError):
            dc = default_dc

        try:
            target_stat = Stat[stat_str]
        except KeyError:
            target_stat = Stat.PHYS

        debug_print(f"   🎲 Rolling Check: {target_stat.value} (DC {dc})")

        check_result = RulesEngine.resolve_check(player, target_stat, dc)
        success = check_result['success']

        outcome_text = "PASSED" if success else "FAILED"
        bonus = player.stats.get(target_stat, 0)
        roll_str = f"{check_result.get('raw_rolls', [])} + {bonus}"

        debug_print(f"   {'🌟' if success else '💀'} Check {outcome_text}! (Rolled {roll_str} = {check_result.get('total', 0)} vs DC {dc})")

        log_msg = f"{player.name} attempted: {description}. Result: {outcome_text} (DC {dc})"

        if success:
            condition_str = judgment.get('on_success_condition')
            target_name = judgment.get('target_name_guess')

            if condition_str and target_name:
                found_target = _find_target(target_name, party + enemies, settings=settings)

                if found_target:
                    cond_key = str(condition_str).strip().upper()
                    if cond_key in _ALLOWED_CREATIVE_CONDITIONS:
                        new_condition = Condition[cond_key]
                        found_target.condition = new_condition
                        status_msg = f"{found_target.name} is now {new_condition.name}!"
                        print(f"   ⚠️ STATUS UPDATE: {status_msg}")
                        log_msg += f" | {status_msg}"
                    else:
                        debug_print(f"   ⚠️ Warning: Arbiter returned disallowed condition '{condition_str}'")

        # Handle Item Consumption (Path B)
        consumed_item = judgment.get('consumed_item')
        if consumed_item and player.inventory:
            item_to_remove = _match_inventory_item(consumed_item, player.inventory, settings=settings)
            if item_to_remove:
                player.inventory.remove(item_to_remove)
                consume_msg = f"'{item_to_remove}' was consumed/lost."
                print(f"   🔥 [SYSTEM] {consume_msg}")
                log_msg += f" | {consume_msg}"

        narration_desc = description
        for ch in party + enemies:
            cid = str(getattr(ch, "id", "") or "").strip()
            cname = str(getattr(ch, "name", "") or "").strip()
            if cid and cname:
                narration_desc = re.sub(rf"\b{re.escape(cid)}\b", cname, narration_desc, flags=re.IGNORECASE)

        narration = llm_service.narrate_result(narration_desc, "Hidden", dc, success)
        dm_speech(narration, label="DM — CREATIVE ACTION")
        return True, log_msg
    else:
        reason = judgment.get('reason', 'Action denied by Arbiter.')
        for idx, r_ln in enumerate(wrap_lines(reason, width=56)):
            pref = "   🚫 Denied! Reason: " if idx == 0 else "                      "
            print(f"{pref}{r_ln}")
        return False, f"{player.name} attempted: {description}. Result: DENIED ({reason})"
