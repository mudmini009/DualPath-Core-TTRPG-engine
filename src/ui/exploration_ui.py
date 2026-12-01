"""
exploration_ui.py — Terminal dashboard for the Exploration and Hub phases.

Renders the current node, player health summary, available exits, and time.
Kept separate from combat dashboard (src/ui/dashboard.py) — no modifications there.
"""
from typing import List, Optional, Any, Dict
from src.models.character import Character, Condition


_EVENT_TYPE_BADGES = {
    "safe":    "🟢 SAFE",
    "combat":  "🔴 COMBAT",
    "boss":    "💀 BOSS",
    "puzzle":  "🟡 PUZZLE",
    "hub":     "🏠 HUB",
}

_PHASE_ICONS = {
    "Morning":   "🌅",
    "Afternoon": "☀️ ",
    "Evening":   "🌇",
    "Night":     "🌙",
}


def render_exploration_dashboard(
    party: List[Character],
    node: dict,
    global_state: Optional[Dict[str, Any]] = None,
    quest_name: str = "",
    quest_data: Optional[Dict[str, Any]] = None,
):
    """
    Renders a clean exploration-mode HUD to the terminal.

    Displays:
      - Quest + current node name + event type badge
      - Player HP / condition summary
      - Available exits (from connected_to)
      - Current time phase
    """
    print("\n" + "─" * 52)

    # ── Quest / Node Header ────────────────────────────────
    event_type = node.get("event_type", "safe")
    if event_type in ("combat", "boss", "puzzle") and node.get("cleared", False):
        badge = "✅ CLEARED"
    else:
        badge = _EVENT_TYPE_BADGES.get(event_type, f"[{event_type.upper()}]")
    node_name = node.get("name", "Unknown Location")
    if quest_name:
        diff = quest_data.get("difficulty") if quest_data else None
        diff_label = f" [{str(diff).upper()}]" if diff else ""
        print(f"  📍 {quest_name}{diff_label}")
    print(f"  🗺️  {node_name}  {badge}")

    # ── Time ──────────────────────────────────────────────
    if global_state:
        time_data = global_state.get("time", {})
        phase = time_data.get("phase", "Morning")
        icon = _PHASE_ICONS.get(phase, "⏰")
        day = time_data.get("day", 1)
        hour = time_data.get("hour", 8)
        print(f"  {icon} Day {day}, {hour:02d}:00 — {phase}")

    print("─" * 52)

    # ── Party Status ──────────────────────────────────────
    for p in party:
        if p.condition in [Condition.DEAD, Condition.UNCONSCIOUS]:
            status_icon = "💀"
        elif p.hp <= p.max_hp * 0.25:
            status_icon = "🩸"
        elif p.hp <= p.max_hp * 0.5:
            status_icon = "⚠️ "
        else:
            status_icon = "💚"

        # Abilities summary (short form)
        abilities_str = ""
        if p.abilities:
            ab_parts = [f"{a.name}({a.current_uses}/{a.max_uses})" for a in p.abilities]
            abilities_str = f"  | {', '.join(ab_parts)}"

        hp_bar = _make_hp_bar(p.hp, p.max_hp, width=10)
        print(f"  {status_icon} {p.name} [{p.role}] HP:{hp_bar} {p.hp}/{p.max_hp}{abilities_str}")

    print("─" * 52)

    # ── Available Exits ───────────────────────────────────
    connected = node.get("connected_to", [])
    if connected:
        # Resolve node IDs to display names if quest_data is available
        exit_names = []
        for nid in connected:
            if quest_data:
                n = quest_data.get("nodes", {}).get(nid)
                exit_names.append(n.get("name", nid) if n else nid)
            else:
                exit_names.append(nid)
        exits_display = " | ".join(exit_names)
        print(f"  🚪 Exits: {exits_display}")
    else:
        print(f"  🚪 Exits: None — you are at a dead end.")

    # ── Puzzle Status (if in an active puzzle node) ────────
    if event_type == "puzzle" and not node.get("cleared", True):
        obstacle = node.get("puzzle_obstacle", "An obstacle blocks your path.")
        base_dc = node.get("puzzle_base_dc", 14)
        print(f"  🧩 Puzzle: \"{obstacle}\"  (DC {base_dc})")
        print(f"  💡 Describe your creative solution to proceed!")
        print("─" * 52)

    # ── Command Hints ──────────────────────────────────────
    print("  Commands: LOOK | MOVE [exit] | REST | STATUS | INVENTORY | JOURNAL | QUIT")
    print("  💬 Natural language/free speech works too! Just describe what you do.")
    print("─" * 52)


def render_hub_dashboard(
    party: List[Character],
    global_state: Optional[Dict[str, Any]] = None,
    available_quests: Optional[list] = None,
):
    """
    Renders the Hub (Adventurer's Guild) HUD.
    Shows player status, available quests, and quick commands.
    """
    print("\n" + "=" * 52)
    print("  🏠 THE ADVENTURER'S GUILD — Safe Haven")
    print("=" * 52)

    # ── Time ──────────────────────────────────────────────
    if global_state:
        time_data = global_state.get("time", {})
        phase = time_data.get("phase", "Morning")
        icon = _PHASE_ICONS.get(phase, "⏰")
        day = time_data.get("day", 1)
        hour = time_data.get("hour", 8)
        print(f"  {icon} Day {day}, {hour:02d}:00 — {phase}")

    print("─" * 52)

    # ── Party Status ──────────────────────────────────────
    for p in party:
        hp_bar = _make_hp_bar(p.hp, p.max_hp, width=12)
        abilities_str = ""
        if p.abilities:
            ab_parts = [f"{a.name}({a.current_uses}/{a.max_uses})" for a in p.abilities]
            abilities_str = f"\n    Abilities: {', '.join(ab_parts)}"
        print(f"  👤 {p.name} [{p.role}]")
        print(f"     HP: {hp_bar} {p.hp}/{p.max_hp}{abilities_str}")

    print("─" * 52)

    # ── Quest Board UX ────────────────────────────────────
    print("  📋 QUEST BOARD: Available! (Type 'QUEST' to view and select quests)")

    print("─" * 52)
    print("  Commands: QUEST BOARD | REST | STATUS | INVENTORY | JOURNAL | QUIT")
    print("─" * 52)


def render_journal(
    world_lore: str = "",
    story_memory=None,
    global_state: Optional[Dict[str, Any]] = None,
    discovered_clues: Optional[list] = None,
):
    """Renders the player's Codex & Story Journal (0 LLM calls)."""
    print("\n" + "═" * 56)
    print("  📖 ADVENTURER'S JOURNAL & WORLD CODEX")
    print("═" * 56)

    if world_lore:
        print("\n  [WORLD LORE]")
        for line in world_lore.strip().splitlines():
            print(f"    {line}")

    origin = ""
    if isinstance(global_state, dict):
        origin = str(global_state.get("prologue_summary", "") or "").strip()
    if origin:
        print("\n  [ORIGIN PROLOGUE]")
        for p_line in origin.replace("\\n", "\n").splitlines():
            if p_line.strip():
                print(f"    {p_line.strip()}")

    beats = [
        str(e).strip() for e in (list(story_memory) if story_memory else [])
        if str(e).strip() and not str(e).startswith("[PROLOGUE] ")
    ]
    if beats:
        print(f"\n  [RECENT STORY BEATS ({len(beats)})]")
        for b in beats[-10:]:
            print(f"    • {b}")
    else:
        print("\n  [RECENT STORY BEATS]")
        print("    • No major milestones recorded yet.")

    if discovered_clues:
        print(f"\n  [ACTIVE DUNGEON CLUES ({len(discovered_clues)})]")
        for c in discovered_clues:
            print(f"    📜 {c}")

    print("═" * 56)


def _make_hp_bar(current: int, maximum: int, width: int = 10) -> str:
    """Renders an ASCII HP bar: [████░░░░░░]"""
    if maximum <= 0:
        return "[" + "?" * width + "]"
    ratio = max(0.0, min(1.0, current / maximum))
    filled = int(round(ratio * width))
    empty = width - filled
    return "[" + "█" * filled + "░" * empty + "]"
