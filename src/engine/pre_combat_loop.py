"""Pre-Combat Encounter Standoff Loop (Charge, Ambush, Sneak Past, Parley & Custom Speech)."""
import re
from typing import Any, Dict, Optional
from src.engine._runtime import _INSPIRATION_PROMPTER, debug_print, is_debug_mode, resolve, set_debug_mode, set_proactive_inspiration
from src.engine.shared import _print_inventory_panel as _default_print_inv
from src.engine.shared import _print_status_panel as _default_print_status
from src.logic.inspiration import prepare_proactive_inspiration, prompt_inspiration_cli, try_grant_semantic_inspiration
from src.logic.pre_combat import (
    apply_pre_combat_outcome,
    compute_pre_combat_dcs,
    match_pre_combat_shortcut,
    resolve_pre_combat_roll,
)
from src.models.character import Character
from src.services.data_manager import DataManager as _DefaultDataManager
from src.ui.exploration_ui import (
    render_dungeon_map,
    render_help,
    render_journal,
    render_pre_combat_panel,
    render_pre_combat_result_banner,
)
from src.ui.theme import c, clear_status_line, wrap_lines


def run_pre_combat_encounter(
    player: Character,
    enemies: list,
    node: dict,
    quest_data: dict,
    data_manager,
    llm_service,
    party: list,
    combat_memory,
    story_memory,
    global_state: dict,
    world_lore: str = "",
    active_clues: Optional[list] = None,
    previous_node_id: Optional[str] = None,
    settings: Optional[dict] = None,
) -> Dict[str, Any]:
    """
    Runs the 1-beat Pre-Combat Standoff before Initiative is rolled.

    Returns:
      - {"status": "EXIT"}
      - {"status": "RETREAT"}
      - {"status": "START_COMBAT", ...outcome fields}
      - {"status": "NODE_CLEARED", ...outcome fields}
    """
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    print_status_fn = resolve("_print_status_panel", _default_print_status)
    print_inv_fn = resolve("_print_inventory_panel", _default_print_inv)
    dbg = resolve("debug_print", debug_print)

    dcs = compute_pre_combat_dcs(enemies, quest_data=quest_data, node=node)
    prev_node = (quest_data.get("nodes") or {}).get(previous_node_id) if previous_node_id else None
    prev_name = prev_node.get("name", "") if prev_node else ""

    render_pre_combat_panel(player, enemies, node, dcs, previous_room_name=prev_name, global_state=global_state)
    _insp_tok = _INSPIRATION_PROMPTER.set(prompt_inspiration_cli) if _INSPIRATION_PROMPTER.get() is None else None

    try:
     while True:
        set_proactive_inspiration(False)
        print(f"   {c('Approach >', 'gold', 'bold')} ", end="", flush=True)
        try:
            user_input = input()
        except EOFError:
            return {"status": "EXIT"}

        raw = user_input.strip()
        if not raw:
            continue

        low = raw.lower()
        clean = re.sub(r"[?!.]+$", "", low).strip()

        if low == "debug":
            set_debug_mode(not is_debug_mode())
            print(f"   🔧 Debug Mode is now {'ON' if is_debug_mode() else 'OFF'}")
            continue
        if clean in ("exit", "quit", "q"):
            return {"status": "EXIT"}
        if clean in ("help", "h", "?", "what do i do", "what can i do"):
            render_help("exploration")
            continue
        if clean in ("status", "stats", "sheet", "character", "hp"):
            print_status_fn(player)
            continue
        if clean in ("inventory", "inv", "bag", "pack", "items", "check bag", "open bag"):
            print_inv_fn(player)
            continue
        if clean in ("map", "m"):
            render_dungeon_map(quest_data, global_state.get("current_node_id", ""))
            continue
        if clean in ("journal", "codex", "lore"):
            clues = active_clues if active_clues is not None else []
            render_journal(
                world_lore=world_lore,
                story_memory=story_memory,
                global_state=global_state,
                discovered_clues=clues,
            )
            continue

        DataManagerCls.append_to_log(f"[{player.name} Pre-Combat] {raw}")
        raw, use_proactive_insp, skip_turn = prepare_proactive_inspiration(raw, player)
        if skip_turn or not raw:
            continue
        set_proactive_inspiration(use_proactive_insp)

        shortcut = match_pre_combat_shortcut(raw, is_boss=bool(dcs["is_boss"]))

        if shortcut is None and raw.isascii() and raw.isdigit():
            valid_keys = "1-3 or 0" if dcs["is_boss"] else "1-4 or 0"
            print(f"   {c(f'⚠️ Invalid choice #{raw}. Enter {valid_keys}, or describe your action.', 'amber')}")
            continue

        outcome_mode = ""
        check_stat = "PHYS"
        dc = dcs["ambush_dc"]
        consumed_item = None
        consumed_item = None
        consumed_gold = 0
        used_arbiter_custom = False
        arbiter_insp_worthy = False

        if shortcut == "RETREAT":
            if not previous_node_id:
                print(f"   {c('⚠️ Nowhere behind you to withdraw — Charge, Ambush, or Parley!', 'amber')}")
                continue
            return {"status": "RETREAT"}

        if shortcut == "CHARGE":
            out = apply_pre_combat_outcome("CHARGE", True, player, enemies, node, difficulty=dcs["difficulty"])
            return {"status": "START_COMBAT", **out}

        if shortcut == "AMBUSH":
            outcome_mode, check_stat, dc = "AMBUSH", "PHYS", dcs["ambush_dc"]
        elif shortcut == "SNEAK":
            if dcs["is_boss"]:
                for ln in wrap_lines("💀 [SYSTEM] You can't sneak past a Boss — Ambush, Parley, Charge, or Pull Back!", width=72):
                    print(f"   {c(ln, 'amber')}")
                continue
            outcome_mode, check_stat, dc = "SNEAK", "PHYS", dcs["sneak_dc"]
        elif shortcut == "PARLEY":
            if not dcs["parley_allowed"]:
                for ln in wrap_lines("💀 [SYSTEM] Mindless Undead ignore idle talk — describe a faith/magic gambit, or Ambush/Sneak/Charge.", width=72):
                    print(f"   {c(ln, 'amber')}")
                continue
            outcome_mode, check_stat, dc = "PARLEY", "SOC", dcs["parley_dc"]
        else:
            used_arbiter_custom = True
            # Pass 2: Natural-language Arbiter evaluation
            print(f"   {c('🔮 Arbiter evaluating approach...', 'slate')}", end="\r", flush=True)
            judgment = llm_service.judge_pre_combat_approach(
                player,
                enemies,
                node,
                raw,
                dcs=dcs,
                world_lore=world_lore,
                story_memory=story_memory,
                active_clues=active_clues,
                global_state=global_state,
            )
            clear_status_line()

            if not isinstance(judgment, dict):
                judgment = {
                    "allowed": True,
                    "outcome_mode": "AMBUSH",
                    "check_stat": "PHYS",
                    "dc": dcs["ambush_dc"],
                    "reason": "Direct tactical ambush.",
                }

            allowed = str(judgment.get("allowed", True)).lower() in ("true", "1", "yes")
            reason = str(judgment.get("reason") or "The Arbiter evaluates your move.").strip()
            if not allowed:
                print(f"   {c(f'❌ [ARBITER] {reason}', 'crimson')}")
                DataManagerCls.append_to_log(f"   [PRE-COMBAT DENIED] {reason}")
                continue

            outcome_mode = str(judgment.get("outcome_mode") or "AMBUSH").strip().upper()
            if outcome_mode not in ("CHARGE", "AMBUSH", "SNEAK", "PARLEY"):
                outcome_mode = "AMBUSH"
            if dcs["is_boss"] and outcome_mode == "SNEAK":
                outcome_mode = "AMBUSH"
            check_stat = str(judgment.get("check_stat") or "PHYS").strip().upper()
            try:
                dc = max(5, min(20, int(judgment.get("dc", dcs["ambush_dc"]))))
            except (ValueError, TypeError):
                dc = dcs["ambush_dc"]
            consumed_item = judgment.get("consumed_item")
            try:
                consumed_gold = max(0, int(judgment.get("consumed_gold") or 0))
            except (ValueError, TypeError):
                consumed_gold = 0
            arbiter_insp_worthy = bool(judgment.get("inspiration_worthy", False))

            for idx, a_ln in enumerate(wrap_lines(f'"{reason}"', width=58)):
                pref = "\n   🎯 [ARBITER] " if idx == 0 else "                "
                print(f"{pref}{a_ln}")

            if outcome_mode == "CHARGE":
                out = apply_pre_combat_outcome(
                    "CHARGE", True, player, enemies, node,
                    difficulty=dcs["difficulty"], consumed_item=consumed_item, consumed_gold=consumed_gold,
                )
                return {"status": "START_COMBAT", **out}

        dbg(f"   🎲 [Pre-Combat] mode={outcome_mode} stat={check_stat} dc={dc}")
        roll_res = resolve_pre_combat_roll(player, outcome_mode, check_stat, dc, global_state=global_state)
        if used_arbiter_custom and roll_res.get("success"):
            try_grant_semantic_inspiration(
                player,
                worthy=arbiter_insp_worthy,
                success=True,
                dc=dc,
                cooldown_scope="node",
                action_text=raw,
                node=node,
                allowed=True,
                announce=True,
                has_synergy_cost=bool(consumed_item or consumed_gold > 0),
                inspiration_spent=bool(roll_res.get("inspiration_spent", False)),
            )
        out = apply_pre_combat_outcome(
            outcome_mode,
            roll_res["success"],
            player,
            enemies,
            node,
            difficulty=dcs["difficulty"],
            consumed_item=consumed_item,
            consumed_gold=consumed_gold,
        )
        out["nature"] = dcs.get("nature", "intelligent")
        render_pre_combat_result_banner(outcome_mode, roll_res, out)

        DataManagerCls.append_to_log(
            f"[PRE-COMBAT {outcome_mode}] Roll {roll_res['total']} vs DC {roll_res['dc']} "
            f"-> {'SUCCESS' if roll_res['success'] else 'FAIL'} ({out['next_step']})"
        )
        if out["next_step"] == "NODE_CLEARED":
            verb = "slipped past foes in" if out["cleared_by"] == "stealth" else "parleyed peacefully through"
            story_memory.append(
                f"[{outcome_mode}] {player.name} {verb} {node.get('name', 'the chamber')} (+{out['xp_gain']} XP)."
            )
            return {"status": "NODE_CLEARED", "roll_res": roll_res, **out}

        return {"status": "START_COMBAT", "roll_res": roll_res, **out}
    finally:
        set_proactive_inspiration(False)
        if _insp_tok is not None:
            _INSPIRATION_PROMPTER.reset(_insp_tok)
