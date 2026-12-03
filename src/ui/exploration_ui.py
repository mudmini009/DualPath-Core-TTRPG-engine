"""
exploration_ui.py — Terminal HUD renderers for Exploration, Hub, Dungeon Map,
Adventurer's Journal, and contextual Help cards.
"""
from typing import List, Optional, Any, Dict
from src.models.character import Character, Condition, Stat
from src.logic.progression import xp_for_next_level
from src.logic.merchant import get_effective_price, is_upgrade_owned, list_sellable_items
from src.ui.theme import c, diff_badge, hp_bar, pad_right, panel, wrap_lines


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
    abs_str = ""
    if p.abilities:
        ab_parts = [f"{a.name}({a.current_uses}/{a.max_uses})" for a in p.abilities]
        abs_str = f"  |  {c(', '.join(ab_parts), 'violet')}"
    return f"{status_icon} {c(p.name, 'white', 'bold')} [Lv.{lvl} {p.role}] {bar} {p.hp}/{p.max_hp}  {ac_str}  {gold_str}  {bag_str}{abs_str}"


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
        threats = [n for n in quest_data["nodes"].values() if n.get("event_type") in ("combat", "boss")]
        cleared_t = sum(1 for n in threats if n.get("cleared", False))
        rests_left = quest_data.get("short_rests_remaining", 2)
        parts = []
        if threats:
            parts.append(f"Cleared: {cleared_t}/{len(threats)}")
        parts.append(f"⛺ Rests: {rests_left}/2")
        prog_str = "  |  " + "  |  ".join(parts)

    time_str = _format_time(global_state)
    lines.append(f"🧭 {c(node_name, 'white', 'bold')}   {c(badge_txt, badge_tone, 'bold')}")
    if time_str or prog_str:
        lines.append(c(f"{time_str}{prog_str}".strip(" |"), "slate"))
    lines.append("---")

    # Party rows
    for p in party:
        lines.append(_format_party_line(p))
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
    else:
        lines.append(c("🚪 Exits: None — you are at a dead end.", "amber"))

    # Active puzzle callout
    if event_type == "puzzle" and not node.get("cleared", True):
        obstacle = node.get("puzzle_obstacle", "An obstacle blocks your path.")
        base_dc = node.get("puzzle_base_dc", 14)
        lines.append("---")
        lines.append(c(f"🧩 Obstacle: \"{obstacle}\"  (Base DC {base_dc})", "amber", "bold"))
        lines.append(c("💡 Describe how you overcome it! (Forward paths stay blocked until solved.)", "slate"))

    lines.append("---")
    lines.append(
        c("Actions:", "gold")
        + " [1..N] Move | MAP | LOOK | USE | REST | STATUS | INV | JOURNAL | HELP | QUIT"
    )

    print()
    print(panel(title_str, lines, width=70, tone=frame_tone, subtitle=subtitle_str))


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
        lines.append(f"         {c('↳ connects to:', 'slate')} {', '.join(exit_labels) if exit_labels else 'Dead end'}")

    total_nodes = len(nodes)
    lines.append("---")
    lines.append(c(f"Explored {len(visited_ids)}/{total_nodes} chambers  (★ Current · ? Unexplored · 🔒 Locked)", "slate"))
    print()
    print(panel(f"🧭 DUNGEON MAP — {quest_data.get('name', 'Quest')}", lines, width=70, tone="violet"))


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
            f"PHYS:{p.stats.get(Stat.PHYS, 0):+d}  "
            f"MENT:{p.stats.get(Stat.MENT, 0):+d}  "
            f"SOC:{p.stats.get(Stat.SOC, 0):+d}"
        )
        atk_b = getattr(p, "attack_bonus", 0)
        spl_b = getattr(p, "spell_bonus", 0)
        gear_bits = []
        if atk_b > 0:
            gear_bits.append(f"ATK:+{atk_b}")
        if spl_b > 0:
            gear_bits.append(f"MAG:+{spl_b}")
        gear_str = f"  |  🔱 Gear: {c('  '.join(gear_bits), 'emerald')}" if gear_bits else ""
        lines.append(
            f"👤 {c(p.name, 'white', 'bold')} [Lv.{c(str(lvl), 'gold', 'bold')} {c(p.role, 'cyan')}]   "
            f"AC: {c(str(p.ac), 'gold', 'bold')}   🪙 {c(f'{gold_val}g', 'gold', 'bold')}   🎒 {len(p.inventory or [])} items"
        )
        lines.append(f"   HP: {bar} {p.hp}/{p.max_hp}   XP: {c(xp_txt, 'cyan')}   |   {c(stats, 'slate')}{gear_str}")
        if p.abilities:
            ab_parts = [f"{a.name} ({a.current_uses}/{a.max_uses})" for a in p.abilities]
            lines.append(f"   ✨ Abilities: {c(' | '.join(ab_parts), 'violet')}")

    lines.append("---")
    lines.append(f"📋 {c(f'QUEST BOARD: {q_count} quest(s) posted', 'gold', 'bold')}  {c('(Type QUEST to browse & embark)', 'slate')}")
    lines.append(f"🪙 {c('QUARTERMASTER SHOP: Open!', 'emerald', 'bold')}  {c('(Type SHOP / MERCHANT to buy gear & sell loot)', 'slate')}")
    lines.append("---")
    lines.append(c("Commands:", "gold") + " QUEST BOARD | SHOP | LOOK | REST | STATUS | INVENTORY | JOURNAL | HELP | QUIT")

    print()
    print(panel("🏠 THE ADVENTURER'S GUILD — Safe Haven", lines, width=74, tone="gold"))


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
    print(panel("🌟 LEVEL UP! — HERO ASCENDED", lines, width=68, tone="gold"))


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
        price_col = pad_right(cost_tag, 16)
        lines.append(f"  {num_tag} {name_col} {price_col} {c(item['effect_summary'], 'slate')}")

    if has_trade_in:
        lines.append(c("  * Trade-in credit applied from your owned Tier-1 upgrade.", "cyan"))

    lines.append("---")
    lines.append(
        f"  {c('[S]', 'cyan', 'bold')} Sell Loot / Salvage ({len(sellables)} sellable item(s))   "
        f"{c('[0]', 'slate', 'bold')} Return to Guildhall"
    )
    print()
    print(panel("🪙 GUILD QUARTERMASTER — ARMORY & APOTHECARY", lines, width=78, tone="gold"))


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
        print(panel("⚡ LAST STAND — DEFIED DEATH!", lines, width=68, tone="emerald"))
    else:
        lines = [
            f"💀 {c(player.name, 'white', 'bold')} collapsed in battle!",
            f"   🎲 Last Stand Save: d20({c(str(raw_roll), 'crimson', 'bold')})  vs  DC {dc}",
            "---",
            c("   Darkness closes in as Guild scouts move to recover you...", "slate"),
        ]
        print()
        print(panel("💀 LAST STAND FAILED — COLLAPSED", lines, width=68, tone="crimson"))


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
        c("💡 Tip: Type REST for full recovery or SHOP to upgrade gear before trying again.", "cyan"),
    ]
    print()
    print(panel("🏥 GUILD RESCUE — CARRIED TO SAFETY", lines, width=68, tone="amber"))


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
        for ln in wrap_lines(world_lore, width=64):
            lines.append(c(ln, "gold", "bold") if ln.startswith("#") else f"  {ln}")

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
            for idx, ln in enumerate(wrap_lines(str(clue), width=62)):
                prefix = "  📜 " if idx == 0 else "     "
                lines.append(f"{prefix}{ln}")

    print()
    print(panel("📖 ADVENTURER'S JOURNAL & WORLD CODEX", lines, width=70, tone="cyan"))


def render_help(mode: str = "exploration") -> None:
    """Renders a crisp command & natural-language guide for the current phase."""
    m = mode.lower()
    if m == "combat":
        title = "🔱 COMBAT HELP"
        lines = [
            f"{c('Attack / Spell:', 'gold')}  \"attack e2\", \"shoot goblin 2\", \"cast fireball on e1\"",
            f"{c('Class Skills:', 'gold')}    \"use Second Wind\", \"cast Smite on e1\", \"Power Strike e1\", unlocked skills",
            f"{c('Items / Bombs:', 'gold')}   \"drink healing potion\", \"throw bomb at e2\"",
            f"{c('Positioning:', 'gold')}     \"move MID\" / \"advance NEAR\" / \"fall back FAR\" (1 zone/turn)",
            f"{c('Combo Action:', 'gold')}    \"move MID and throw dagger at e1\"",
            f"{c('Creative Stunt:', 'gold')}  Any improvised tabletop idea (Arbiter sets DC & stat!)",
            f"{c('Saves & Death:', 'gold')}   1d20 + Stat vs DC; at 0 HP roll 1x Last Stand (DC 10+) -> else Hub Rescue",
            f"{c('Other:', 'gold')}           \"flee\" (contested PHYS) · \"debug\" (math trace) · \"quit\" (saves fight)",
        ]
    elif m == "hub":
        title = "🏠 GUILDHALL HELP"
        lines = [
            f"{c('Quests:', 'gold')}     \"quest\" / \"quest board\" -> Browse Easy / Normal / Hard / Deadly bounties",
            f"{c('Merchant:', 'gold')}   \"shop\" / \"merchant\" -> Buy potions, permanent gear upgrades & sell loot",
            f"{c('Long Rest:', 'gold')}  \"rest\" -> Restores full HP + all Short & Long Rest abilities (+8h)",
            f"{c('Look:', 'gold')}       \"look\" -> Survey the Guildhall",
            f"{c('Inspect:', 'gold')}    \"status\" (Level/XP/Gold) | \"inventory\" | \"journal\" (Lore + Beats)",
            f"{c('Quit:', 'gold')}       \"quit\" -> Saves progress cleanly",
        ]
    else:
        title = "🧭 EXPLORATION HELP"
        lines = [
            f"{c('Move Fast:', 'gold')}  Type exit number [1], [2], exit name, or \"go forward\" / \"back\"",
            f"{c('Map:', 'gold')}        \"map\" -> View Fog-of-War map of explored chambers & locked doors",
            f"{c('Puzzles:', 'gold')}    Describe how your hero tackles the obstacle creatively!",
            f"{c('Use/Rest:', 'gold')}   \"use <potion>\" · \"rest\" (50% HP + Short Rest skills, 2/delve, +1h)",
            f"{c('Look/UI:', 'gold')}    \"look [target]\" | \"status\" | \"inventory\" | \"journal\" | \"hub\" | \"quit\"",
        ]
    print()
    print(panel(title, lines, width=72, tone="cyan"))
