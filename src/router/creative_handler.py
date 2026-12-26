"""Path B (Creative Action) Arbiter judgment, condition/item validation & DM narration."""
import re
from typing import Any, Deque, Dict, List, Optional, Tuple
from src.logic.inspiration import try_grant_semantic_inspiration
from src.logic.pre_combat import spend_action_costs
from src.logic.rules_engine import RulesEngine
from src.logic.tactics import try_interrupt_telegraph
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

        check_result = RulesEngine.resolve_check(player, target_stat, dc, label="Creative Stunt")
        success = check_result['success']

        outcome_text = "PASSED" if success else "FAILED"
        bonus = player.stats.get(target_stat, 0)
        roll_str = f"{check_result.get('raw_rolls', [])} + {bonus}"

        debug_print(f"   {'🌟' if success else '💀'} Check {outcome_text}! (Rolled {roll_str} = {check_result.get('total', 0)} vs DC {dc})")

        log_msg = f"{player.name} attempted: {description}. Result: {outcome_text} (DC {dc})"

        dealt_damage = 0
        if success:
            condition_str = judgment.get('on_success_condition')
            target_name = judgment.get('target_name_guess')
            found_target = _find_target(target_name, party + enemies, settings=settings) if target_name else None

            if condition_str and found_target:
                cond_key = str(condition_str).strip().upper()
                if cond_key in _ALLOWED_CREATIVE_CONDITIONS:
                    new_condition = Condition[cond_key]
                    found_target.condition = new_condition
                    status_msg = f"{found_target.name} is now {new_condition.name}!"
                    print(f"   ⚠️ STATUS UPDATE: {status_msg}")
                    log_msg += f" | {status_msg}"
                else:
                    debug_print(f"   ⚠️ Warning: Arbiter returned disallowed condition '{condition_str}'")

            try:
                raw_dmg = int(judgment.get("on_success_damage") or 0)
            except (ValueError, TypeError):
                raw_dmg = 0
            clamped_dmg = max(0, min(8, raw_dmg))
            if clamped_dmg > 0 and enemies:
                dmg_target = found_target if (found_target in enemies) else next(
                    (e for e in enemies if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED)),
                    None,
                )
                if dmg_target is not None:
                    dmg_target.take_damage(clamped_dmg)
                    dealt_damage = clamped_dmg
                    print(f"   🩸 [CREATIVE HIT] {dmg_target.name} takes {clamped_dmg} damage! ({dmg_target.get_health_status()})")
                    log_msg += f" | Dealt {clamped_dmg} damage to {dmg_target.name}."

            # Check Boss Telegraph Interrupt on creative control/disruption stunts!
            _interrupt_verb = bool(re.search(
                r"\b(interrupt|stop|disrupt|break|cancel|block|shatter|douse|extinguish|knock|trip|blind|stun|distract|topple|ruin|halt)\b",
                f"{user_input} {description}",
                re.IGNORECASE,
            ))
            boss_tgt = None
            if found_target is not None:
                if found_target in (enemies or []) and isinstance(getattr(found_target, "telegraph", None), dict):
                    boss_tgt = found_target
            else:
                boss_tgt = next(
                    (e for e in (enemies or []) if isinstance(getattr(e, "telegraph", None), dict)),
                    None,
                )
            applied_cond_enum = None
            cond_key = str(condition_str or "").strip().upper()
            if cond_key and cond_key in _ALLOWED_CREATIVE_CONDITIONS:
                applied_cond_enum = Condition[cond_key]
            intr_info = try_interrupt_telegraph(
                boss_tgt,
                condition_applied=applied_cond_enum,
                force_interrupt=_interrupt_verb,
                source_label="Creative Stunt",
            )
            if intr_info:
                print(f"   💥 [TELEGRAPH INTERRUPTED] {intr_info['boss_name']}'s {intr_info['move_name']} shattered ({intr_info['cause']})!")
                log_msg += f" | Interrupted {intr_info['boss_name']}'s {intr_info['move_name']}!"
        else:
            intr_info = None

        # Handle Item & Gold Consumption (Path B — unified with Pre-Combat cost logic)
        costs = spend_action_costs(
            player,
            consumed_item=judgment.get('consumed_item'),
            consumed_gold=judgment.get('consumed_gold') or 0,
            spend_gold=True,
            settings=settings,
        )
        if costs["spent_item"]:
            consume_msg = f"'{costs['spent_item']}' was consumed/lost."
            print(f"   🔥 [SYSTEM] {consume_msg}")
            log_msg += f" | {consume_msg}"
        if costs["spent_gold"] > 0:
            gold_msg = f"Spent {costs['spent_gold']}g (Purse: {player.gold}g)."
            print(f"   🪙 [SYSTEM] {gold_msg}")
            log_msg += f" | {gold_msg}"

        insp_gain = try_grant_semantic_inspiration(
            player,
            worthy=bool(judgment.get("inspiration_worthy", False) or intr_info),
            success=bool(success),
            dc=dc,
            cooldown_scope="combat",
            action_text=user_input,
            global_state=global_state,
            allowed=True,
            announce=True,
            has_synergy_cost=bool(costs["spent_item"] or costs["spent_gold"] > 0 or intr_info),
            inspiration_spent=bool(check_result.get("inspiration_spent", False)),
        )
        if insp_gain.get("granted"):
            log_msg += " | Earned Heroic Inspiration"

        narration_desc = description
        for ch in party + enemies:
            cid = str(getattr(ch, "id", "") or "").strip()
            cname = str(getattr(ch, "name", "") or "").strip()
            if cid and cname:
                narration_desc = re.sub(rf"\b{re.escape(cid)}\b", cname, narration_desc, flags=re.IGNORECASE)
        if dealt_damage > 0:
            narration_desc += f" (damage_dealt: {dealt_damage})"

        narration = llm_service.narrate_result(narration_desc, "Hidden", dc, success)
        dm_speech(narration, label="DM — CREATIVE ACTION")
        return True, log_msg
    else:
        reason = judgment.get('reason', 'Action denied by Arbiter.')
        for idx, r_ln in enumerate(wrap_lines(reason, width=56)):
            pref = "   🚫 Denied! Reason: " if idx == 0 else "                      "
            print(f"{pref}{r_ln}")
        return False, f"{player.name} attempted: {description}. Result: DENIED ({reason})"
