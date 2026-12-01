"""
src/ui/character_sheet.py

Pure TUI rendering utilities for character and world lore display.
No logic — only terminal output.

Exported:
  - clear_screen()
  - print_slow()
  - render_character_sheet()
  - render_world_lore_preview()
"""
import time
from src.models.character import Stat
from src.ui.theme import c, hp_bar, panel, wrap_lines, clear_screen as _clear_screen


# ─────────────────────────────────────────────────────────────
#  Terminal Utilities
# ─────────────────────────────────────────────────────────────
def clear_screen():
    _clear_screen()


def print_slow(text: str, delay: float = 0.005, cinematic: bool = True):
    """
    Prints text character-by-character when cinematic=True.
    Set cinematic=False (via data/config/settings.json engine.cinematic_print)
    for instant output during backend/testing runs.
    """
    if cinematic:
        for char in text:
            print(char, end='', flush=True)
            time.sleep(delay)
        print()
    else:
        print(text)


# ─────────────────────────────────────────────────────────────
#  Stat Formatting
# ─────────────────────────────────────────────────────────────
def _stat_label(stat, value: int) -> str:
    sign = "+" if value >= 0 else ""
    tone = "emerald" if value >= 2 else ("crimson" if value < 0 else "white")
    label = stat.name if hasattr(stat, "name") else str(stat).upper()[:4]
    return f"{c(label, 'slate')} {c(f'{sign}{value}', tone, 'bold')}"


def render_stat_block(archetype_data: dict) -> str:
    parts = [_stat_label(s, v) for s, v in archetype_data.get("stats", {}).items()]
    return "  |  ".join(parts) if parts else "(no stats)"


# ─────────────────────────────────────────────────────────────
#  Character Sheet Renderer
# ─────────────────────────────────────────────────────────────
def render_character_sheet(
    name: str,
    archetype: str,
    math: dict,
    title: str = "",
    lore: str = "",
    stat_justification: str = "",
    flavor_trinkets: list = [],
):
    """Renders a framed D&D-style Character Sheet to the terminal."""
    clear_screen()

    display_class = c(archetype.capitalize(), "cyan", "bold")
    if title:
        quoted_title = f'"{title}"'
        display_class += f'  ·  {c(quoted_title, "gold")}'

    cur_hp = math.get("hp", "?")
    max_hp = math.get("max_hp", "?")
    bar = hp_bar(int(cur_hp), int(max_hp), width=12) if isinstance(cur_hp, int) and isinstance(max_hp, int) else ""

    lines = [
        f"Class  : {display_class}",
        f"HP     : {bar} {c(f'{cur_hp}/{max_hp}', 'emerald', 'bold')}   |   AC : {c(str(math.get('ac', '?')), 'gold', 'bold')}",
        f"Stats  : {render_stat_block(math)}",
    ]

    abilities = math.get("abilities", [])
    if abilities:
        ab_names = ", ".join(
            f"{a.get('name', '?')} ({a.get('max_uses', 1)}/{a.get('recharge_type', 'short_rest').replace('_', ' ')})"
            if isinstance(a, dict) else str(a)
            for a in abilities
        )
        lines.append(f"Skills : {c(ab_names, 'violet')}")

    if stat_justification:
        lines.append("---")
        lines.append(c("✦ Destiny:", "gold", "bold"))
        for line in _word_wrap(stat_justification, 60):
            lines.append(f"  {line}")

    lines.append("---")
    gear = ", ".join(math.get("inventory", [])) or "None"
    lines.append(f"{c('🎒 Gear    :', 'cyan')} {gear}")
    if flavor_trinkets:
        lines.append(f"{c('🪶 Trinkets:', 'cyan')} {', '.join(flavor_trinkets)}")

    if lore:
        lines.append("---")
        lines.append(c("📖 Backstory:", "amber", "bold"))
        for line in _word_wrap(lore, 60):
            lines.append(f"  {line}")

    print()
    print(panel(f"💠 CHARACTER SHEET — {name.upper()}", lines, width=68, tone="gold"))


# ─────────────────────────────────────────────────────────────
#  World Lore Preview Renderer
# ─────────────────────────────────────────────────────────────
def render_world_lore_preview(lore_text: str):
    """Renders a structured world lore document inside a framed panel."""
    clear_screen()
    wrapped = wrap_lines(lore_text, width=64)
    styled = [
        c(line, "gold", "bold") if line.startswith("#") else line
        for line in wrapped
    ]
    print()
    print(panel("🌍 WORLD LORE PREVIEW", styled, width=68, tone="violet"))


# ─────────────────────────────────────────────────────────────
#  Internal Helpers
# ─────────────────────────────────────────────────────────────
def _word_wrap(text: str, width: int) -> list:
    words = text.split()
    lines, line = [], ""
    for w in words:
        if len(line) + len(w) + 1 <= width:
            line = (line + " " + w).strip()
        else:
            lines.append(line)
            line = w
    if line:
        lines.append(line)
    return lines
