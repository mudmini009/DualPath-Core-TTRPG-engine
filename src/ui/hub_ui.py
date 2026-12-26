"""Adventurer's Guild Hub HUD and Quartermaster Shop renderers."""
from typing import Any, Dict, List, Optional
from src.logic.campaign_arcs import HUB_NPCS, ensure_campaign_arc, get_active_campaign_chapter
from src.logic.merchant import get_effective_price, is_upgrade_owned, list_sellable_items
from src.logic.progression import xp_for_next_level
from src.logic.world_flags import ensure_world_state, get_reputation_tier, get_shop_price_multiplier
from src.models.character import Character, Stat
from src.ui.theme import (
    STANDARD_PANEL_WIDTH,
    c,
    diff_badge,
    format_game_time,
    hp_bar,
    pad_right,
    panel,
    truncate_visible,
    wrap_lines,
)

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


def render_hub_dashboard(
    party: List[Character],
    global_state: Optional[Dict[str, Any]] = None,
    available_quests: Optional[list] = None,
):
    """Renders a framed Adventurer's Guild Hub HUD."""
    q_count = len(available_quests) if available_quests is not None else 0
    lines: List[str] = []

    time_str = format_game_time(global_state)
    if time_str:
        lines.append(c(time_str, "slate"))
        lines.append("---")

    for p in party:
        lvl = getattr(p, "level", 1)
        xp_val = getattr(p, "xp", 0)
        next_xp = xp_for_next_level(lvl)
        xp_txt = f"{xp_val}/{next_xp}" if next_xp is not None else f"{xp_val} (MAX)"
        gold_val = getattr(p, "gold", 0)
        bar = hp_bar(p.hp, p.max_hp, width=10)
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
        p_disp = truncate_visible(p.name, 14)
        role_disp = truncate_visible(p.role, 12)
        lines.append(
            f"👤 {c(p_disp, 'white', 'bold')} [Lv.{c(str(lvl), 'gold', 'bold')} {c(role_disp, 'cyan')}]  "
            f"AC:{c(str(p.ac), 'gold', 'bold')}  🪙{c(f'{gold_val}g', 'gold', 'bold')}  🎒{len(p.inventory or [])}"
        )
        insp_tag = c("✦ Inspiration: Ready", "gold", "bold") if getattr(p, "has_inspiration", False) else ""
        lines.append(f"   HP: {bar} {p.hp}/{p.max_hp} XP: {c(xp_txt, 'cyan')} | {c(stats, 'slate')}")
        if gear_str and insp_tag:
            lines.append(f"   {gear_str}  {insp_tag}")
        elif gear_str:
            lines.append(f"   {gear_str}")
        elif insp_tag:
            lines.append(f"   {insp_tag}")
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
            f"{c('(say QUEST)', 'slate')}"
        )
    else:
        lines.append(
            f"👑 {c('CAMPAIGN COMPLETE:', 'emerald', 'bold')} {c(arc.get('arc_name', 'The Shattered Signet Conspiracy'), 'gold', 'bold')}"
        )
        lines.append(f"📋 {c(f'QUEST BOARD: {q_count} quest(s) posted', 'gold', 'bold')}  {c('(say QUEST)', 'slate')}")
    lines.append(f"🪙 {c('QUARTERMASTER SHOP: Open!', 'emerald', 'bold')}  {c('(SHOP or \"buy potion\")', 'slate')}")
    if isinstance(global_state, dict):
        w_flags, w_rep = ensure_world_state(global_state)
        if w_rep != 0 or w_flags:
            tier_lbl, tier_tone = get_reputation_tier(w_rep)
            _, shop_badge = get_shop_price_multiplier(global_state)
            extra_perk = f"  ·  🏷️ {shop_badge}" if shop_badge else f"  ·  📜 {len(w_flags)} choice(s)"
            lines.append(
                f"⚖️ {c(f'STANDING: {tier_lbl} ({w_rep:+d})', tier_tone, 'bold')}"
                f"{c(extra_perk, 'emerald' if w_rep >= 2 else ('amber' if w_rep <= -2 else 'slate'))}"
            )
    npc_names = " · ".join(n["name"] for n in HUB_NPCS)
    lines.append(f"💬 {c('GUILDHALL NPCs:', 'cyan', 'bold')} {c('(TALK or \"talk Varek\")', 'slate')}")
    lines.append(f"   {npc_names}")
    lines.append("---")
    lines.append(c("Commands:", "gold") + " QUEST BOARD | TALK | SHOP | LOOK | REST")
    lines.append("          STATUS | INVENTORY | JOURNAL | HELP | QUIT")
    lines.append(c('💬 Speak naturally: "do quest Sunken Star", "buy potion", "talk Varek"', "cyan"))

    print()
    print(panel("🏠 THE ADVENTURER'S GUILD — Safe Haven", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))


def render_merchant_shop(
    player: Character,
    catalog: List[Dict[str, Any]],
    global_state: Optional[Dict[str, Any]] = None,
) -> None:
    """Renders the Hub Quartermaster Armory & Apothecary catalog inside an aligned panel."""
    lvl = getattr(player, "level", 1)
    gold = getattr(player, "gold", 0)
    sellables = list_sellable_items(player)
    rep_mult, rep_badge = get_shop_price_multiplier(global_state)
    p_disp = truncate_visible(player.name, 14)
    role_disp = truncate_visible(player.role, 11)
    lines: List[str] = [
        (
            f"👤 {c(p_disp, 'white', 'bold')} [Lv.{lvl} {role_disp}]  "
            f"🪙{c(f'{gold}g', 'gold', 'bold')}  AC:{player.ac}  HP:{player.hp}/{player.max_hp}"
        ),
    ]
    if rep_badge:
        badge_tone = "emerald" if rep_mult < 1.0 else "amber"
        lines.append(f"🏷️  {c(rep_badge, badge_tone, 'bold')} {c('(World Standing applied to all prices)', 'slate')}")
    lines.extend([
        "---",
        c("🧪 CONSUMABLES & SUPPLIES", "cyan", "bold"),
    ])
    in_upgrades = False
    has_trade_in = False
    neutral_gs = {**(global_state or {}), "reputation": 0} if isinstance(global_state, dict) else {"reputation": 0}
    for idx, item in enumerate(catalog, 1):
        if item.get("category") == "upgrade" and not in_upgrades:
            in_upgrades = True
            lines.append("---")
            lines.append(c("🔱 PERMANENT GEAR UPGRADES (Non-Stacking)", "violet", "bold"))

        owned = is_upgrade_owned(player, item, global_state=global_state)
        min_lvl = int(item.get("min_level", 1))
        base_price = int(item["price"])
        neutral_price = get_effective_price(player, item, global_state=neutral_gs)
        price = get_effective_price(player, item, global_state=global_state)
        trade_in_discounted = neutral_price < base_price
        if trade_in_discounted and not owned:
            has_trade_in = True
        price_lbl = f"{price}g*" if (trade_in_discounted and not owned) else f"{price}g"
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
