"""
exploration_ui.py — Terminal HUD renderers for Exploration, Hub, Dungeon Map,
Adventurer's Journal, and contextual Help cards.
"""
import re
from typing import List, Optional, Any, Dict
from src.models.character import Character, Condition, Stat
from src.logic.progression import xp_for_next_level
from src.logic.merchant import get_effective_price, is_upgrade_owned, list_sellable_items
from src.logic.dungeon_objects import format_temp_buffs
from src.logic.campaign_arcs import HUB_NPCS, ensure_campaign_arc, get_active_campaign_chapter
from src.ui.theme import (
    STANDARD_PANEL_WIDTH,
    c,
    diff_badge,
    format_world_lore_lines,
    hp_bar,
    pad_right,
    panel,
    visible_len,
    wrap_lines,
)


_EVENT_TYPE_BADGES = {
    "safe":    ("🟢 SAFE", "emerald"),
    "combat":  ("🔴 COMBAT", "crimson"),
    "boss":    ("💀 BOSS", "crimson"),
    "puzzle":  ("🟡 PUZZLE", "amber"),
    "hub":     ("🏠 HUB", "gold"),
}

_PHASE_ICONS = {
    "Morning":   "🌅",
    "Afternoon": "🌞",
    "Evening":   "🌇",
    "Night":     "🌙",
}


def _make_hp_bar(current: int, maximum: int, width: int = 10) -> str:
    """Renders an HP bar using shared theme helpers."""
    return hp_bar(current, maximum, width=width)


def _format_time(global_state: Optional[Dict[str, Any]]) -> str:
    if not global_state:
        return ""
    time_data = global_state.get("time", {})
    phase = time_data.get("phase", "Morning")
    icon = _PHASE_ICONS.get(phase, "⏰")
    day = time_data.get("day", 1)
    hour = time_data.get("hour", 8)
    return f"{icon} Day {day}, {hour:02d}:00 — {phase}"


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
    bar = hp_bar(p.hp, p.max_hp, width=10)
    ac_str = c(f"AC:{p.ac}", "gold")
    gold_str = c(f"🪙{gold_val}g", "gold")
    bag_str = c(f"🎒{len(p.inventory or [])}", "cyan")
    p_disp = (p.name[:13] + "…") if len(p.name) > 14 else p.name
    return f"{status_icon} {c(p_disp, 'white', 'bold')} [Lv.{lvl} {p.role}] {bar} {p.hp}/{p.max_hp} {ac_str} {gold_str} {bag_str}"


def _exit_status_tag(
    target_node: Optional[dict],
    nid: str,
    quest_data: Optional[dict],
    inventory: List[str],
    previous_node_id: Optional[str] = None,
) -> str:
    if not target_node:
        return c("❓ Unexplored", "slate")
    req = target_node.get("required_item")
    if req:
        if req in (inventory or []):
            lock_tag = c(f"🔑 Has '{req}'", "emerald")
        else:
            lock_tag = c(f"🔒 Locked ({req})", "crimson")
        return lock_tag

    tags = []
    if nid == previous_node_id:
        tags.append(c("↩ Back", "slate"))
    if quest_data and nid == quest_data.get("entrance_node"):
        tags.append(c("🚪 Entrance", "cyan"))

    visited = bool(target_node.get("visited", False))
    cleared = bool(target_node.get("cleared", False))
    etype = target_node.get("event_type", "safe")
    if not visited:
        tags.append(c("❓ Unexplored", "amber"))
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
        frame_tone = "cyan"
    else:
        badge_txt, badge_tone = _EVENT_TYPE_BADGES.get(event_type, (f"[{event_type.upper()}]", "white"))
        frame_tone = "crimson" if event_type in ("combat", "boss") else ("amber" if event_type == "puzzle" else "cyan")

    node_name = node.get("name", "Unknown Location")
    diff = quest_data.get("difficulty") if quest_data else None
    title_str = f"📍 {quest_name or node_name}"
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
            status_tag = _exit_status_tag(t_node, nid, quest_data, hero_inv, previous_node_id=previous_node_id)
            lines.append(f"  {c(f'[{idx}]', 'gold', 'bold')} {pad_right(t_name, 26)} {status_tag}")
        ent_id = quest_data.get("entrance_node", "") if quest_data else ""
        ent_node = (quest_data.get("nodes") or {}).get(ent_id) if (quest_data and ent_id) else None
        if ent_node is node:
            lines.append(f"  {c('[0]', 'slate', 'bold')} {pad_right('Return to Guildhall', 26)} {c('🏠 Safe Haven', 'slate')}")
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
    lines.append(c('💬 Or speak naturally (e.g. "sneak into the next room")', "cyan"))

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


def render_hub_dashboard(
    party: List[Character],
    global_state: Optional[Dict[str, Any]] = None,
    available_quests: Optional[list] = None,
):
    """Renders a framed Adventurer's Guild Hub HUD."""
    q_count = len(available_quests) if available_quests is not None else 0
    lines: List[str] = []

    time_str = _format_time(global_state)
    if time_str:
        lines.append(c(time_str, "slate"))
        lines.append("---")

    for p in party:
        lvl = getattr(p, "level", 1)
        xp_val = getattr(p, "xp", 0)
        next_xp = xp_for_next_level(lvl)
        xp_txt = f"{xp_val}/{next_xp}" if next_xp is not None else f"{xp_val} (MAX)"
        gold_val = getattr(p, "gold", 0)
        bar = hp_bar(p.hp, p.max_hp, width=12)
        stats = (
            f"PHYS:{p.stats.get(Stat.PHYS, 0):+d} "
            f"MENT:{p.stats.get(Stat.MENT, 0):+d} "
            f"SOC:{p.stats.get(Stat.SOC, 0):+d}"
        )
        atk_b = getattr(p, "attack_bonus", 0)
        spl_b = getattr(p, "spell_bonus", 0)
        gear_bits = []
        if atk_b > 0:
            gear_bits.append(f"ATK:+{atk_b}")
        if spl_b > 0:
            gear_bits.append(f"MAG:+{spl_b}")
        gear_str = f"🔱 Gear: {c('  '.join(gear_bits), 'emerald')}" if gear_bits else ""
        lines.append(
            f"👤 {c(p.name, 'white', 'bold')} [Lv.{c(str(lvl), 'gold', 'bold')} {c(p.role, 'cyan')}]  "
            f"AC:{c(str(p.ac), 'gold', 'bold')}  🪙{c(f'{gold_val}g', 'gold', 'bold')}  🎒{len(p.inventory or [])}"
        )
        lines.append(f"   HP: {bar} {p.hp}/{p.max_hp}  XP: {c(xp_txt, 'cyan')} | {c(stats, 'slate')}")
        if gear_str:
            lines.append(f"   {gear_str}")
        if p.abilities:
            ab_parts = [f"{a.name} ({a.current_uses}/{a.max_uses})" for a in p.abilities]
            for idx, ab_ln in enumerate(wrap_lines(" | ".join(ab_parts), width=52)):
                pref = "   ✨ Abilities: " if idx == 0 else "                 "
                lines.append(f"{pref}{c(ab_ln, 'violet')}")

    lines.append("---")
    arc = ensure_campaign_arc(global_state)
    active_ch = get_active_campaign_chapter(global_state)
    if isinstance(active_ch, dict):
        stage_num = int(arc.get("current_stage", 0)) + 1
        lines.append(
            f"📖 {c(f'CAMPAIGN (Ch.{stage_num}/3):', 'violet', 'bold')} {c(active_ch['name'], 'white', 'bold')}  "
            f"{diff_badge(active_ch['difficulty'])}"
        )
        lines.append(
            f"📋 {c(f'QUEST BOARD: {q_count + 1} quest(s) ({q_count} bounties + Campaign #1)', 'gold', 'bold')}  "
            f"{c('(Type QUEST)', 'slate')}"
        )
    else:
        lines.append(
            f"👑 {c('CAMPAIGN COMPLETE:', 'emerald', 'bold')} {c(arc.get('arc_name', 'The Shattered Signet Conspiracy'), 'gold', 'bold')}"
        )
        lines.append(f"📋 {c(f'QUEST BOARD: {q_count} quest(s) posted', 'gold', 'bold')}  {c('(Type QUEST)', 'slate')}")
    lines.append(f"🪙 {c('QUARTERMASTER SHOP: Open!', 'emerald', 'bold')}  {c('(Type SHOP / MERCHANT to trade gear)', 'slate')}")
    npc_names = " · ".join(n["name"] for n in HUB_NPCS)
    lines.append(f"💬 {c('GUILDHALL NPCs:', 'cyan', 'bold')} {c('(Type TALK to speak)', 'slate')}")
    lines.append(f"   {npc_names}")
    lines.append("---")
    lines.append(c("Commands:", "gold") + " QUEST BOARD | TALK | SHOP | LOOK | REST")
    lines.append("          STATUS | INVENTORY | JOURNAL | HELP | QUIT")
    lines.append(c('💬 Or speak naturally (e.g. "talk to Varek", "check jobs")', "cyan"))

    print()
    print(panel("🏠 THE ADVENTURER'S GUILD — Safe Haven", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))


def render_level_up_banner(player: Character, prog: Dict[str, Any]) -> None:
    """Renders a celebratory Level-Up banner listing all gained stats, HP, and skills."""
    next_xp = xp_for_next_level(player.level)
    xp_line = f"{player.xp}/{next_xp} XP" if next_xp is not None else f"{player.xp} XP (MAX LEVEL)"
    prev_lvl = prog.get("old_level", player.level - 1)
    lines: List[str] = [
        f"🎉 {c(player.name, 'white', 'bold')} reached {c(f'Level {player.level}', 'gold', 'bold')}!  "
        f"{c(f'(from Lv.{prev_lvl})', 'slate')}",
        f"   HP: {c(f'{player.hp}/{player.max_hp}', 'emerald', 'bold')}   |   Progress: {c(xp_line, 'cyan')}",
    ]
    events = prog.get("level_events") or []
    if events:
        lines.append("---")
        for ev in events:
            lines.append(f"   ✨ {c(ev, 'gold' if 'Unlocked' in ev or 'Upgraded' in ev else 'white')}")
    print()
    print(panel("🌟 LEVEL UP! — HERO ASCENDED", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))


_SHOP_SHORT_SUMMARIES = {
    "healing_potion": "+10 HP (Combat)",
    "greater_healing_potion": "+25 HP (Combat)",
    "antidote_vial": "Cures debuffs",
    "alchemist_bomb": "15 AoE fire dmg",
    "mana_potion": "+1 Skill/Spell",
    "tempered_weapon_1": "+1 Hit & Dmg",
    "runed_focus_1": "+1 Spell & Dmg",
    "reinforced_armor_1": "+1 AC (Perm)",
    "vitality_amulet": "+5 Max HP",
    "masterwork_weapon_2": "+2 Hit & Dmg",
    "archmage_focus_2": "+2 Spell & Dmg",
    "aegis_plate_2": "+2 AC (Perm)",
    "heartstone_amulet": "+10 Max HP",
    "legendary_weapon_3": "+3 Hit & Dmg",
    "astral_focus_3": "+3 Spell & Dmg",
    "dragonscale_armor_3": "+3 AC (Perm)",
}


def render_merchant_shop(
    player: Character,
    catalog: List[Dict[str, Any]],
    global_state: Optional[Dict[str, Any]] = None,
) -> None:
    """Renders the Hub Quartermaster Armory & Apothecary catalog inside an aligned panel."""
    lvl = getattr(player, "level", 1)
    gold = getattr(player, "gold", 0)
    sellables = list_sellable_items(player)
    lines: List[str] = [
        (
            f"👤 {c(player.name, 'white', 'bold')} [Lv.{lvl} {player.role}]   "
            f"🪙 Purse: {c(f'{gold}g', 'gold', 'bold')}   AC:{player.ac}   HP:{player.hp}/{player.max_hp}"
        ),
        "---",
        c("🧪 CONSUMABLES & SUPPLIES", "cyan", "bold"),
    ]
    in_upgrades = False
    has_trade_in = False
    for idx, item in enumerate(catalog, 1):
        if item.get("category") == "upgrade" and not in_upgrades:
            in_upgrades = True
            lines.append("---")
            lines.append(c("🔱 PERMANENT GEAR UPGRADES (Non-Stacking)", "violet", "bold"))

        owned = is_upgrade_owned(player, item, global_state=global_state)
        min_lvl = int(item.get("min_level", 1))
        base_price = int(item["price"])
        price = get_effective_price(player, item, global_state=global_state)
        discounted = price < base_price
        if discounted and not owned:
            has_trade_in = True
        price_lbl = f"{price}g*" if (discounted and not owned) else f"{price}g"
        if owned:
            cost_tag = c("✅ OWNED", "emerald", "bold")
        elif lvl < min_lvl:
            cost_tag = c(f"🔒 Lv.{min_lvl} ({price_lbl})", "amber")
        elif gold >= price:
            cost_tag = c(f"🪙 {price_lbl}", "emerald", "bold")
        else:
            cost_tag = c(f"🪙 {price_lbl}", "crimson")

        num_tag = c(f"[{idx:>2}]", "gold", "bold")
        name_col = pad_right(c(item["name"], "white", "bold"), 30)
        price_col = pad_right(cost_tag, 15)
        short_sum = _SHOP_SHORT_SUMMARIES.get(item.get("id", ""), item["effect_summary"][:17])
        lines.append(f"{num_tag} {name_col} {price_col} {c(short_sum, 'slate')}")

    if has_trade_in:
        lines.append(c("* Trade-in credit applied from your owned upgrade.", "cyan"))

    lines.append("---")
    lines.append(
        f"{c('[S]', 'cyan', 'bold')} Sell Loot / Salvage ({len(sellables)} sellable)   "
        f"{c('[0]', 'slate', 'bold')} Return to Guildhall"
    )
    print()
    print(panel("🪙 GUILD QUARTERMASTER — ARMORY & APOTHECARY", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))


def render_last_stand_banner(player: Character, result: Dict[str, Any]) -> None:
    """Renders the Solo Death Save ('Last Stand') outcome inside an aligned panel."""
    raw_roll = result.get("roll", 0)
    dc = result.get("dc", 10)
    is_crit = bool(result.get("is_crit", False))
    if result.get("success"):
        crit_note = "  🔥 CRITICAL RALLY!" if is_crit else ""
        lines = [
            f"⚡ {c(player.name, 'white', 'bold')} {c('DEFIED DEATH!', 'emerald', 'bold')}{crit_note}",
            f"   🎲 Last Stand Save: d20({c(str(raw_roll), 'gold', 'bold')})  vs  DC {dc}",
            "---",
            f"   💚 Returned to {c('1 HP', 'emerald', 'bold')}!  {c('(1/1 Last Stand spent for this combat)', 'slate')}",
        ]
        print()
        print(panel("⚡ LAST STAND — DEFIED DEATH!", lines, width=STANDARD_PANEL_WIDTH, tone="emerald"))
    else:
        lines = [
            f"💀 {c(player.name, 'white', 'bold')} collapsed in battle!",
            f"   🎲 Last Stand Save: d20({c(str(raw_roll), 'crimson', 'bold')})  vs  DC {dc}",
            "---",
            c("   Darkness closes in as Guild scouts move to recover you...", "slate"),
        ]
        print()
        print(panel("💀 LAST STAND FAILED — COLLAPSED", lines, width=STANDARD_PANEL_WIDTH, tone="crimson"))


def render_hub_rescue_banner(
    player: Character,
    rescue: Dict[str, Any],
    quest_name: str = "",
) -> None:
    """Renders the Guild Rescue aftermath when a solo hero falls in a dungeon."""
    gold_lost = rescue.get("gold_lost", 0)
    gold_left = rescue.get("gold_left", 0)
    hp_now = rescue.get("hp_restored_to", player.hp)
    max_hp = rescue.get("max_hp", player.max_hp)
    hours = rescue.get("hours_passed", 4)
    fee_line = (
        f"🪙 Guild Rescue Fee : {c(f'-{gold_lost}g', 'crimson', 'bold')}  (Purse left: {c(f'{gold_left}g', 'gold')})"
        if gold_lost > 0
        else f"🪙 Guild Rescue Fee : {c('Waived (0g purse)', 'slate')}"
    )
    lines = [
        f"🧭 Returned safely from: {c(quest_name or 'the dungeon', 'white', 'bold')}",
        fee_line,
        f"💚 Stabilized HP    : {c(f'{hp_now}/{max_hp} HP', 'emerald', 'bold')}  ·  ⏰ +{hours}h recovery",
        "---",
        c("💡 Tip: Use REST to recover or SHOP to upgrade gear before retrying.", "cyan"),
    ]
    print()
    print(panel("🏥 GUILD RESCUE — CARRIED TO SAFETY", lines, width=STANDARD_PANEL_WIDTH, tone="amber"))


def render_trap_banner(player: Character, trap: Dict[str, Any], event_res: Dict[str, Any]) -> None:
    """Renders a trap detection or Saving Throw trigger banner in uniform ANSI frames."""
    trap_name = str(trap.get("name", "Dungeon Trap"))
    evt = event_res.get("event")
    if evt == "spotted":
        lines = [
            f"💥 {c(player.name, 'white', 'bold')} spotted a hidden {c(trap_name, 'amber', 'bold')}!",
            f"   🎲 Passive Notice ({event_res.get('total', 0)} vs DC {event_res.get('dc', 12)})",
            "---",
            f"   💡 Type {c('DISARM', 'gold', 'bold')} (DC {trap.get('disarm_dc', 12)}) to disarm (+XP/g),",
            f"      or choose an exit / type {c('back', 'white')} safely.",
        ]
        print()
        print(panel("💥 TRAP SPOTTED!", lines, width=STANDARD_PANEL_WIDTH, tone="amber"))
    else:
        save_res = event_res.get("save_result") or {}
        outcome = "EVADED PARTIAL" if save_res.get("success") else "STRUCK FULL"
        tone = "amber" if save_res.get("success") else "crimson"
        cond_note = f"  ·  Cond: {c(save_res['condition_applied'], 'crimson', 'bold')}" if save_res.get("condition_applied") else ""
        lines = [
            f"💥 {c(trap_name, 'white', 'bold')} triggered! ({c(outcome, tone, 'bold')})",
            f"   🎲 {save_res.get('stat', 'PHYS')} Save: {save_res.get('total', 0)} vs DC {save_res.get('dc', 12)}  ->  🩸 -{save_res.get('damage_taken', 0)} HP ({player.hp}/{player.max_hp}){cond_note}",
        ]
        print()
        print(panel("💥 TRAP TRIGGERED!", lines, width=STANDARD_PANEL_WIDTH, tone=tone))


def render_object_result_banner(title: str, body_lines: List[str], tone: str = "gold") -> None:
    """Renders chest loot, disarm, or blessing shrine outcomes inside an aligned panel."""
    print()
    print(panel(title, body_lines, width=STANDARD_PANEL_WIDTH, tone=tone))


def render_campaign_arc_banner(arc_state: Dict[str, Any], advance_res: Dict[str, Any]) -> None:
    """Renders chapter unlock or finale completion rewards for the persistent Campaign Arc."""
    arc_name = arc_state.get("arc_name", "The Shattered Signet Conspiracy")
    if advance_res.get("arc_completed"):
        fin_xp_txt = f"+{advance_res.get('finale_xp', 200)} XP"
        fin_gold_txt = f"+{advance_res.get('finale_gold', 150)}g"
        lines = [
            f"👑 {c(arc_name, 'gold', 'bold')} — {c('FINAL VICTORY!', 'emerald', 'bold')}",
            f"🏆 Arc Finale Bonus : {c(fin_xp_txt, 'cyan', 'bold')}  ·  🪙 {c(fin_gold_txt, 'gold', 'bold')}",
        ]
        if advance_res.get("title_granted"):
            lines.append(f"📜 Title Unlocked   : {c(advance_res['title_granted'], 'violet', 'bold')}")
        print()
        print(panel("👑 CAMPAIGN ARC COMPLETED!", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))
    elif advance_res.get("next_chapter"):
        nxt = advance_res["next_chapter"]
        lines = [
            f"📖 {c(arc_name, 'gold', 'bold')}",
            f"   ↳ Next: {c(nxt['name'], 'white', 'bold')} {diff_badge(nxt.get('difficulty', 'normal'))}",
            "---",
            c("💬 Talk to Guildmaster Varek or pick #1 on the Quest Board!", "cyan"),
        ]
        print()
        print(panel("📖 NEW CAMPAIGN CHAPTER UNLOCKED", lines, width=STANDARD_PANEL_WIDTH, tone="violet"))


def render_journal(
    world_lore: str = "",
    story_memory=None,
    global_state: Optional[Dict[str, Any]] = None,
    discovered_clues: Optional[list] = None,
):
    """Renders the player's Codex & Story Journal inside a framed panel (0 LLM calls)."""
    lines: List[str] = []

    if world_lore:
        lines.append(c("[ WORLD LORE ]", "gold", "bold"))
        lines.extend(format_world_lore_lines(world_lore, width=64, indent_body="  "))

    origin = ""
    if isinstance(global_state, dict):
        origin = str(global_state.get("prologue_summary", "") or "").strip()
    if origin:
        if lines:
            lines.append("---")
        lines.append(c("[ ORIGIN PROLOGUE ]", "amber", "bold"))
        for ln in wrap_lines(origin, width=64):
            lines.append(f"  {ln}")

    beats = [
        str(e).strip() for e in (list(story_memory) if story_memory else [])
        if str(e).strip() and not str(e).startswith("[PROLOGUE] ")
    ]
    if lines:
        lines.append("---")
    if beats:
        lines.append(c(f"[ RECENT STORY BEATS ({len(beats)}) ]", "cyan", "bold"))
        for b in beats[-12:]:
            for idx, ln in enumerate(wrap_lines(b, width=62)):
                prefix = "  • " if idx == 0 else "    "
                lines.append(f"{prefix}{ln}")
    else:
        lines.append(c("[ RECENT STORY BEATS ]", "cyan", "bold"))
        lines.append("  • No major milestones recorded yet.")

    if discovered_clues:
        lines.append("---")
        lines.append(c(f"[ ACTIVE DUNGEON CLUES ({len(discovered_clues)}) ]", "emerald", "bold"))
        for clue in discovered_clues:
            clean_clue = re.sub(r"^#{1,6}\s+", "", str(clue), flags=re.MULTILINE)
            clean_clue = re.sub(r":\s*#{1,6}\s+", ": ", clean_clue)
            clean_clue = re.sub(r"\*\*([^*]+)\*\*", r"\1", clean_clue)
            for idx, ln in enumerate(wrap_lines(clean_clue, width=62)):
                prefix = "  📜 " if idx == 0 else "     "
                lines.append(f"{prefix}{ln}")

    print()
    print(panel("📖 ADVENTURER'S JOURNAL & WORLD CODEX", lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))


def render_help(mode: str = "exploration") -> None:
    """Renders a crisp command & natural-language guide for the current phase."""
    m = mode.lower()
    if m == "combat":
        title = "🔱 COMBAT HELP"
        lines = [
            f"{c('Attack / Spell:', 'gold')}  \"attack e2\", \"shoot goblin 2\", \"cast bolt on e1\"",
            f"{c('Class Skills:', 'gold')}    \"use Second Wind\", \"cast Smite e1\", \"Power Strike e1\"",
            f"{c('Items / Bombs:', 'gold')}   \"drink healing potion\", \"throw bomb at e2\"",
            f"{c('Positioning:', 'gold')}     \"move MID\" / \"advance NEAR\" / \"fall back FAR\"",
            f"{c('Combo Action:', 'gold')}    \"move MID and throw dagger at e1\"",
            f"{c('Creative Stunt:', 'gold')}  Any improvised idea (Arbiter sets DC & stat!)",
            f"{c('Saves & Death:', 'gold')}   1d20+Stat vs DC; 0 HP -> 1x Last Stand -> Hub Rescue",
            f"{c('Other:', 'gold')}           \"flee\" (PHYS check) · \"debug\" (math) · \"quit\" (save)",
        ]
    elif m == "hub":
        title = "🏠 GUILDHALL HELP"
        lines = [
            f"{c('Quests:', 'gold')}     \"quest\" -> Campaign Ch.#1 & Easy–Deadly bounties",
            f"{c('Talk NPCs:', 'gold')}  \"talk\" / \"guildmaster\" / \"archivist\" -> Lore & Arcs",
            f"{c('Merchant:', 'gold')}   \"shop\" / \"merchant\" -> Potions, gear & sell loot",
            f"{c('Long Rest:', 'gold')}  \"rest\" -> 100% HP + all Short/Long abilities (+8h)",
            f"{c('Inspect:', 'gold')}    \"status\" (Lv/XP/Gold) | \"inventory\" | \"journal\"",
            f"{c('Quit:', 'gold')}       \"quit\" -> Saves progress cleanly",
        ]
    else:
        title = "🧭 EXPLORATION HELP"
        lines = [
            f"{c('Move Fast:', 'gold')}  Exit [1], [2], room name, or \"go forward\" / \"back\"",
            f"{c('Interact:', 'gold')}   \"disarm\" (trap) · \"open\"/\"force\" (chest) · \"pray\"",
            f"{c('Map:', 'gold')}        \"map\" -> Fog-of-War map of explored rooms & locks",
            f"{c('Puzzles:', 'gold')}    Describe how your hero tackles the obstacle!",
            f"{c('Use/Rest:', 'gold')}   \"use <potion>\" · \"rest\" (50% HP + Short Rest, +1h)",
            f"{c('Look/UI:', 'gold')}    \"look [target]\" | \"status\" | \"inventory\" | \"journal\"",
        ]
    print()
    print(panel(title, lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))
