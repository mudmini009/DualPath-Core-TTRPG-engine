"""Adventurer's Journal & Codex and contextual Help card renderers."""
import re
from typing import Any, Dict, List, Optional
from src.ui.theme import STANDARD_PANEL_WIDTH, c, format_world_lore_lines, panel, wrap_lines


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

    if isinstance(global_state, dict):
        from src.logic.world_flags import ensure_world_state, get_reputation_tier, get_shop_price_multiplier

        w_flags, w_rep = ensure_world_state(global_state)
        if w_rep != 0 or w_flags:
            tier_lbl, tier_tone = get_reputation_tier(w_rep)
            _, shop_badge = get_shop_price_multiplier(global_state)
            if lines:
                lines.append("---")
            lines.append(c("[ ⚖️ WORLD STANDING & CHOICES ]", "violet", "bold"))
            standing_line = f"  Standing: {c(f'{tier_lbl} ({w_rep:+d})', tier_tone, 'bold')}"
            if shop_badge:
                parley_lbl = "+1 Trusted Parley" if w_rep >= 2 else "+1 Dread Parley"
                standing_line += f"  ·  {c(f'{shop_badge}, {parley_lbl}', 'emerald' if w_rep >= 2 else 'amber')}"
            lines.append(standing_line)
            stance_ico = {"noble": "🕊️", "ruthless": "🗡️", "pragmatic": "⚖️"}
            for wf in w_flags[-8:]:
                ico = stance_ico.get(wf.get("stance", "pragmatic"), "⚖️")
                entry_txt = f"{wf.get('quest', 'Quest')}: {wf.get('summary', '')}"
                for idx, ln in enumerate(wrap_lines(entry_txt, width=60)):
                    prefix = f"  {ico} " if idx == 0 else "     "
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
            f"{c('Defend / Boss:', 'gold')}   \"defend\" (+4 AC & Save Adv) · evade/interrupt Boss!",
            f"{c('Combo Action:', 'gold')}    \"move MID & slash e1\" / \"move FAR & defend\"",
            f"{c('Creative Stunt:', 'gold')}  Any improvised idea (Arbiter sets DC & stat!)",
            f"{c('✦ Inspiration:', 'gold')}   Nat 20/stunts -> reroll miss OR \"use inspiration...\"",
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
            f"{c('✦ Inspire:', 'gold')}  Deep NPC RP or Nat 20s earn ✦ Inspiration rerolls",
            f"{c('Quit:', 'gold')}       \"quit\" -> Saves progress cleanly",
        ]
    else:
        title = "🧭 EXPLORATION HELP"
        lines = [
            f"{c('Move Fast:', 'gold')}  Exit [1], [2], room name, or \"go forward\" / \"back\"",
            f"{c('Pre-Combat:', 'gold')} On foes: Ambush · Sneak · Parley · Pull Back ([0])",
            f"{c('Interact:', 'gold')}   \"disarm\" (trap) · \"open\"/\"force\" (chest) · \"pray\"",
            f"{c('Map:', 'gold')}        \"map\" -> Fog-of-War map of explored rooms & locks",
            f"{c('Puzzles:', 'gold')}    Describe how your hero tackles the obstacle!",
            f"{c('✦ Inspire:', 'gold')}  Nat 20/wins -> reroll miss OR \"with inspiration...\"",
            f"{c('Use/Rest:', 'gold')}   \"use <potion>\" · \"rest\" (50% HP + Short Rest, +1h)",
            f"{c('Look/UI:', 'gold')}    \"look [target]\" | \"status\" | \"inventory\" | \"journal\"",
        ]
    print()
    print(panel(title, lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))
