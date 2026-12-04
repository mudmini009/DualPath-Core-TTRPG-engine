"""Framed event, progression, death-save, trap, object, and campaign arc banners."""
from typing import Any, Dict, List
from src.logic.progression import xp_for_next_level
from src.models.character import Character
from src.ui.theme import STANDARD_PANEL_WIDTH, c, diff_badge, panel


def render_level_up_banner(player: Character, prog: Dict[str, Any]) -> None:
    """Renders a celebratory Level-Up banner listing all gained stats, HP, and skills."""
    next_xp = xp_for_next_level(player.level)
    xp_line = f"{player.xp}/{next_xp} XP" if next_xp is not None else f"{player.xp} XP (MAX LEVEL)"
    prev_lvl = prog.get("old_level", player.level - 1)
    hp_gain = prog.get("hp_gained", 0)
    lines: List[str] = [
        f"⭐ {c(player.name, 'white', 'bold')} ascended: Lv.{prev_lvl} -> {c(f'Lv.{player.level} {player.role}', 'gold', 'bold')}",
        f"💚 Max HP: {c(f'{player.hp}/{player.max_hp}', 'emerald', 'bold')} (+{hp_gain} HP, Full Restore!)   |   XP: {c(xp_line, 'cyan')}",
    ]
    events = prog.get("level_events") or []
    if events:
        lines.append("---")
        for ev in events:
            lines.append(f"   ✨ {c(ev, 'gold' if 'Unlocked' in ev or 'Upgraded' in ev else 'white')}")
    print()
    print(panel("🌟 LEVEL UP! — HERO ASCENDED", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))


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
