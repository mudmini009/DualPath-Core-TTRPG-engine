"""
exploration_ui.py — Dungeon Exploration HUD & Fog-of-War Dungeon Map renderers,
plus backward-compatible re-exports for `banners`, `hub_ui`, and `codex_ui`.
"""
from typing import List, Optional, Any, Dict
from src.models.character import Character, Condition
from src.logic.dungeon_objects import format_temp_buffs
from src.ui.theme import (
    STANDARD_PANEL_WIDTH,
    _PHASE_ICONS,
    c,
    format_game_time,
    hp_bar,
    pad_right,
    panel,
    visible_len,
    wrap_lines,
)
from src.ui.banners import (
    render_campaign_arc_banner,
    render_climax_dilemma_banner,
    render_climax_outcome_banner,
    render_hub_rescue_banner,
    render_last_stand_banner,
    render_level_up_banner,
    render_object_result_banner,
    render_pre_combat_panel,
    render_pre_combat_result_banner,
    render_trap_banner,
)
from src.ui.hub_ui import _SHOP_SHORT_SUMMARIES, render_hub_dashboard, render_merchant_shop
from src.ui.codex_ui import render_help, render_journal


_EVENT_TYPE_BADGES = {
    "safe":    ("🟢 SAFE", "emerald"),
    "combat":  ("🔴 COMBAT", "crimson"),
    "boss":    ("💀 BOSS", "crimson"),
    "puzzle":  ("🟡 PUZZLE", "amber"),
    "hub":     ("🏠 HUB", "gold"),
}


def _make_hp_bar(current: int, maximum: int, width: int = 10) -> str:
    """Renders an HP bar using shared theme helpers."""
    return hp_bar(current, maximum, width=width)


def _format_time(global_state: Optional[Dict[str, Any]]) -> str:
    return format_game_time(global_state)


def _format_party_line(p: Character) -> str:
    if p.condition in [Condition.DEAD, Condition.UNCONSCIOUS]:
        status_icon = "💀"
    elif p.max_hp > 0 and p.hp <= p.max_hp * 0.25:
        status_icon = "🩸"
    elif p.max_hp > 0 and p.hp <= p.max_hp * 0.5:
        status_icon = "🟠"
    else:
        status_icon = "💚"

    lvl = getattr(p, "level", 1)
    gold_val = getattr(p, "gold", 0)
    bar = hp_bar(p.hp, p.max_hp, width=6)
    ac_str = c(f"AC:{p.ac}", "gold")
    gold_str = c(f"🪙{gold_val}g", "gold")
    bag_str = c(f"🎒{len(p.inventory or [])}", "cyan")
    insp_str = c(" ✦Insp", "gold", "bold") if getattr(p, "has_inspiration", False) else ""
    p_disp = (p.name[:7] + "…") if len(p.name) > 8 else p.name
    role_disp = (p.role[:7] + "…") if len(p.role) > 8 else p.role
    return f"{status_icon} {c(p_disp, 'white', 'bold')} [L{lvl} {role_disp}] {bar} {p.hp}/{p.max_hp} {ac_str} {gold_str} {bag_str}{insp_str}"


def _exit_status_tag(
    target_node: Optional[dict],
    nid: str,
    quest_data: Optional[dict],
    hero_inventory: List[str],
    previous_node_id: Optional[str] = None,
) -> str:
    if not target_node:
        return c("?", "slate")

    tags = []
    if previous_node_id and nid == previous_node_id:
        tags.append(c("↩ Back", "cyan"))
    elif quest_data and nid == quest_data.get("entrance_node"):
        tags.append(c("🚪 Entrance", "slate"))

    req_item = target_node.get("required_item")
    if req_item:
        has_key = any(req_item.lower() in str(x).lower() for x in (hero_inventory or []))
        if has_key:
            tags.append(c(f"🔑 {req_item}", "emerald"))
        else:
            tags.append(c(f"🔒 {req_item}", "amber"))

    visited = bool(target_node.get("visited", False))
    cleared = bool(target_node.get("cleared", True))
    etype = target_node.get("event_type", "safe")

    if not visited:
        tags.append(c("❓ Unexplored", "slate"))
    elif etype in ("combat", "boss", "puzzle") and not cleared:
        tags.append(c("🔥 Active", "crimson"))
    else:
        tags.append(c("✓ Cleared", "emerald"))
    return " · ".join(tags)


def render_exploration_dashboard(
    party: List[Character],
    node: dict,
    global_state: Optional[Dict[str, Any]] = None,
    quest_name: str = "",
    quest_data: Optional[Dict[str, Any]] = None,
    previous_node_id: Optional[str] = None,
):
    """Renders a framed, spoiler-safe Exploration HUD with numbered exits."""
    event_type = node.get("event_type", "safe")
    if event_type in ("combat", "boss", "puzzle") and node.get("cleared", False):
        badge_txt, badge_tone = "✅ CLEARED", "emerald"
    else:
        badge_txt, badge_tone = _EVENT_TYPE_BADGES.get(event_type, (f"📍 {event_type.upper()}", "cyan"))

    node_name = node.get("name", "Unknown Area")
    title_str = f"📍 {quest_name}" if quest_name else "🧭 DUNGEON EXPLORATION"
    diff = ""
    if quest_data:
        diff = quest_data.get("difficulty") or quest_data.get("_meta", {}).get("difficulty", "")
    frame_tone = "crimson" if event_type == "boss" and not node.get("cleared", False) else "cyan"
    subtitle_str = str(diff).upper() if diff else ""

    lines: List[str] = []
    # Progress + Time header
    prog_str = ""
    if quest_data and isinstance(quest_data.get("nodes"), dict):
        threats = [n for n in quest_data["nodes"].values() if n.get("event_type") in ("combat", "boss", "puzzle")]
        cleared_t = sum(1 for n in threats if n.get("cleared", False))
        rests_left = quest_data.get("short_rests_remaining", 2)
        rests_max = quest_data.get("short_rests_max", 2)
        parts = []
        if threats:
            parts.append(f"Cleared: {cleared_t}/{len(threats)}")
        parts.append(f"⛺ Rests: {rests_left}/{rests_max}")
        prog_str = "  |  " + "  |  ".join(parts)

    time_str = _format_time(global_state)
    lines.append(f"🧭 {c(node_name, 'white', 'bold')}   {c(badge_txt, badge_tone, 'bold')}")
    if time_str or prog_str:
        lines.append(c(f"{time_str}{prog_str}".strip(" |"), "slate"))
    lines.append("---")

    # Party rows
    for p in party:
        lines.append(_format_party_line(p))
        if p.abilities:
            ab_parts = [f"{a.name}({a.current_uses}/{a.max_uses})" for a in p.abilities]
            for idx, ab_ln in enumerate(wrap_lines(", ".join(ab_parts), width=55)):
                pref = "   ✨ Skills: " if idx == 0 else "              "
                lines.append(f"{pref}{c(ab_ln, 'violet')}")
        buff_str = format_temp_buffs(p)
        if buff_str:
            lines.append(f"   ✨ Blessings: {c(buff_str, 'emerald', 'bold')}")
    lines.append("---")

    # Active room interactables (detected traps, unopened chests, unused shrines)
    def _append_obj(head: str, tail: str) -> None:
        if visible_len(head) + 1 + visible_len(tail) <= 70:
            obj_lines.append(f"{head} {tail}")
        else:
            obj_lines.append(head)
            obj_lines.append(f"     {tail}")

    obj_lines: List[str] = []
    trap = node.get("trap")
    if isinstance(trap, dict) and trap.get("detected") and not trap.get("disarmed") and not trap.get("triggered"):
        trap_dc_info = f"(Disarm DC {trap.get('disarm_dc', 12)} · Save {trap.get('save_stat', 'PHYS')} DC {trap.get('save_dc', 12)})"
        _append_obj(
            f"  💥 {c(trap.get('name', 'Hidden Trap'), 'crimson', 'bold')}",
            f"{c(trap_dc_info, 'slate')}  {c('[DISARM]', 'amber', 'bold')}",
        )
    for obj in (node.get("interactables") or []):
        if not isinstance(obj, dict):
            continue
        kind = obj.get("kind", "")
        if kind == "chest" and not obj.get("opened") and not obj.get("broken"):
            chest_dc_info = f"(Pick DC {obj.get('lock_dc', 12)} / Force DC {obj.get('force_dc', 12)})"
            _append_obj(
                f"  🧰 {c(obj.get('name', 'Locked Chest'), 'gold', 'bold')}",
                f"{c(chest_dc_info, 'slate')}  {c('[OPEN / FORCE]', 'cyan', 'bold')}",
            )
        elif kind == "shrine" and not obj.get("used"):
            shrine_info = f"({obj.get('summary', 'Grants temporary delve blessing')})"
            _append_obj(
                f"  🔮 {c(obj.get('name', 'Blessing Shrine'), 'violet', 'bold')}",
                f"{c(shrine_info, 'slate')}  {c('[PRAY]', 'emerald', 'bold')}",
            )
    if obj_lines:
        lines.append(c("✨ Room Objects & Hazards:", "gold", "bold"))
        lines.extend(obj_lines)
        lines.append("---")

    # Numbered exits with fog-of-war status badges
    connected = node.get("connected_to", [])
    hero_inv = party[0].inventory if party else []
    if connected:
        lines.append(c("🚪 Exits (type number, room name, or natural speech):", "gold", "bold"))
        for idx, nid in enumerate(connected, 1):
            t_node = quest_data.get("nodes", {}).get(nid) if quest_data else None
            t_name = t_node.get("name", nid) if t_node else nid
            t_disp = (t_name[:22] + "…") if len(t_name) > 23 else t_name
            status_tag = _exit_status_tag(t_node, nid, quest_data, hero_inv, previous_node_id=previous_node_id)
            lines.append(f"  {c(f'[{idx}]', 'gold', 'bold')} {pad_right(t_disp, 24)} {status_tag}")
        ent_id = quest_data.get("entrance_node", "") if quest_data else ""
        ent_node = (quest_data.get("nodes") or {}).get(ent_id) if (quest_data and ent_id) else None
        if ent_node is node:
            lines.append(f"  {c('[0]', 'slate', 'bold')} {pad_right('Return to Guildhall', 24)} {c('🏠 Safe Haven', 'slate')}")
    else:
        lines.append(c("🚪 Exits: None — you are at a dead end.", "amber"))

    # Active puzzle callout
    if event_type == "puzzle" and not node.get("cleared", True):
        obstacle = node.get("puzzle_obstacle", "An obstacle blocks your path.")
        base_dc = node.get("puzzle_base_dc", 14)
        lines.append("---")
        for idx, obs_ln in enumerate(wrap_lines(f'"{obstacle}" (Base DC {base_dc})', width=56)):
            pref = "🧩 Obstacle: " if idx == 0 else "             "
            lines.append(c(f"{pref}{obs_ln}", "amber", "bold"))
        lines.append(c("💡 Describe how you overcome it! (Forward paths stay locked.)", "slate"))

    lines.append("---")
    lines.append(c("Actions:", "gold") + " [1..N] Move | INTERACT | MAP | LOOK | USE | REST")
    lines.append("         STATUS | INVENTORY | JOURNAL | HELP | QUIT")
    if any(getattr(p, "has_inspiration", False) for p in party):
        lines.append(c('💬 Speak naturally · ✦ Insp: "with inspiration pick lock" or save', "cyan"))
    else:
        lines.append(c('💬 Or speak naturally (e.g. "open chest", "sneak past foes")', "cyan"))

    print()
    print(panel(title_str, lines, width=STANDARD_PANEL_WIDTH, tone=frame_tone, subtitle=subtitle_str))


def render_dungeon_map(quest_data: Optional[dict], current_node_id: str) -> None:
    """
    Renders a Fog-of-War point-crawl map of visited rooms and known adjacent exits (0 LLM calls).
    Never reveals names of hidden/unreached rooms beyond immediate doorway neighbors.
    """
    if not quest_data or not isinstance(quest_data.get("nodes"), dict):
        print(f"  {c('🗺️  No dungeon map available.', 'slate')}")
        return

    nodes = quest_data["nodes"]
    entrance = quest_data.get("entrance_node", "")
    lines: List[str] = []

    visited_ids = [nid for nid, nd in nodes.items() if nd.get("visited") or nid == current_node_id]
    if not visited_ids:
        visited_ids = [current_node_id] if current_node_id in nodes else []

    for nid in visited_ids:
        nd = nodes[nid]
        etype = nd.get("event_type", "safe")
        here = c("★ HERE ", "gold", "bold") if nid == current_node_id else "       "
        ent = c(" [Entrance]", "cyan") if nid == entrance else ""
        if etype in ("combat", "boss", "puzzle") and not nd.get("cleared", False):
            state_badge = c(f"[{etype.upper()}!]", "crimson" if etype != "puzzle" else "amber")
        elif etype in ("combat", "boss", "puzzle"):
            state_badge = c("[✓]", "emerald")
        else:
            state_badge = c("[SAFE]", "emerald")

        exit_labels = []
        for ex_id in nd.get("connected_to", []):
            ex_nd = nodes.get(ex_id)
            if not ex_nd:
                continue
            ex_name = ex_nd.get("name", ex_id)
            if ex_nd.get("required_item"):
                ex_name += f" 🔒({ex_nd['required_item']})"
            elif not ex_nd.get("visited"):
                ex_name += " (?)"
            exit_labels.append(ex_name)

        lines.append(f"{here}{c(nd.get('name', nid), 'white', 'bold')}{ent} {state_badge}")
        exits_str = ", ".join(exit_labels) if exit_labels else "Dead end"
        for idx, ex_ln in enumerate(wrap_lines(exits_str, width=42)):
            hdr = f"         {c('↳ connects to:', 'slate')} " if idx == 0 else "                        "
            lines.append(f"{hdr}{ex_ln}")

    total_nodes = len(nodes)
    lines.append("---")
    lines.append(c(f"Explored {len(visited_ids)}/{total_nodes} chambers  (★ Current · ? Unexplored · 🔒 Locked)", "slate"))
    print()
    print(panel(f"🧭 DUNGEON MAP — {quest_data.get('name', 'Quest')}", lines, width=STANDARD_PANEL_WIDTH, tone="violet"))
