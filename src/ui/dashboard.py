"""Combat tactical dashboard renderer with 3-zone battlefield visualization."""
from typing import List
from src.models.character import Character, Stat, Condition, Zone
from src.logic.dungeon_objects import format_temp_buffs
from src.logic.tactics import is_defending, is_enraged
from src.ui.theme import STANDARD_PANEL_WIDTH, c, hp_bar, pad_right, zone_badge, panel, wrap_lines


def _distance_label(player_zone: Zone, enemy_zone: Zone) -> str:
    zones = [Zone.NEAR, Zone.MID, Zone.FAR]
    dist = abs(zones.index(player_zone) - zones.index(enemy_zone))
    if dist == 0:
        return c("MELEE ✓", "emerald")
    if dist == 1:
        return c("1z (Ranged)", "amber")
    return c("2z (Disadv)", "crimson")


def render_dashboard(party: List[Character], enemies: List[Character]):
    """Renders hero vitals, 3-zone battlefield strip, and short-ID enemy roster."""
    if not party:
        return
    player = next(
        (p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]),
        party[0],
    )

    stats = (
        f"PHYS:{player.stats.get(Stat.PHYS, 0):+d} "
        f"MENT:{player.stats.get(Stat.MENT, 0):+d} "
        f"SOC:{player.stats.get(Stat.SOC, 0):+d}"
    )
    atk_b = getattr(player, "attack_bonus", 0)
    spl_b = getattr(player, "spell_bonus", 0)
    if atk_b > 0:
        stats += f" ATK:+{atk_b}"
    if spl_b > 0:
        stats += f" MAG:+{spl_b}"
    inv_items = player.inventory or []
    inventory = " | ".join(inv_items) if inv_items else "Empty"
    p_bar = hp_bar(player.hp, player.max_hp, width=6)

    last_stand_badge = (
        c("⚡ Last Stand: Ready", "emerald")
        if not getattr(player, "used_last_stand", False)
        else c("💀 Last Stand: Spent", "amber")
    )
    insp_badge = (
        c("✦ Inspiration: Ready", "gold", "bold")
        if getattr(player, "has_inspiration", False)
        else c("✦ Insp: —", "slate")
    )
    p_buffs = getattr(player, "temp_buffs", None) or {}
    ac_bonus = int(p_buffs.get("ac_bonus", 0)) + int(p_buffs.get("defend_ac_bonus", 0))
    ac_txt = f"{player.ac}(+{ac_bonus})" if ac_bonus > 0 else str(player.ac)
    buff_str = format_temp_buffs(player)

    p_disp = (player.name[:5] + "…") if len(player.name) > 6 else player.name
    role_disp = (player.role[:7] + "…") if len(player.role) > 8 else player.role
    lines: List[str] = [
        (
            f"⚡ {c(p_disp.upper(), 'white', 'bold')} [L{getattr(player, 'level', 1)} {role_disp}] "
            f"{p_bar} {player.hp}/{player.max_hp} AC:{c(ac_txt, 'gold', 'bold')} "
            f"{zone_badge(player.zone.name)} {player.condition.name}"
        ),
        f"   📊 {c(stats, 'slate')}",
        f"   {last_stand_badge}  |  {insp_badge}",
    ]
    if is_defending(player):
        lines.append(f"   🛡️ {c('DEFENDING (+4 AC · Save Advantage until next turn)', 'cyan', 'bold')}")
    if buff_str:
        lines.append(f"   ✨ Blessings: {c(buff_str, 'emerald', 'bold')}")
    if getattr(player, "abilities", None):
        ab_str = " | ".join(f"{a.name} ({a.current_uses}/{a.max_uses})" for a in player.abilities)
        for idx, ab_ln in enumerate(wrap_lines(f"[{ab_str}]", width=52)):
            pref = "   ✨ Abilities: " if idx == 0 else "                 "
            lines.append(f"{pref}{c(ab_ln, 'violet')}")
    for idx, b_ln in enumerate(wrap_lines(f"Bag: [{inventory}]", width=62)):
        prefix = "   🎒 " if idx == 0 else "      "
        lines.append(f"{prefix}{b_ln}")
    lines.append("---")

    # Visual 3-zone strip (marks any active Boss Telegraph danger zone directly!)
    danger_zones = {
        str(e.telegraph.get("target_zone", "")).upper()
        for e in enemies
        if isinstance(getattr(e, "telegraph", None), dict)
        and e.telegraph.get("move_name")
        and e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED)
    }
    lines.append(c("🔱 ZONES (NEAR = Front · MID = Center · FAR = Rear · 1 step/MOVE):", "gold", "bold"))
    for z in (Zone.NEAR, Zone.MID, Zone.FAR):
        allies_here = [p.name[:11] + "…" if len(p.name) > 12 else p.name for p in party if p.zone == z and p.condition != Condition.DEAD]
        foes_here = [
            f"[{e.id}] {e.name[:15] + '…' if len(e.name) > 16 else e.name}"
            for e in enemies
            if e.zone == z and e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]
        ]
        z_pref = pad_right(c("⚠", "crimson", "bold"), 3) if z.name in danger_zones else "   "
        ally_txt = c(f"★ {', '.join(allies_here)}", "emerald", "bold") if allies_here else c("·", "slate")
        if not foes_here:
            lines.append(f"{z_pref}{pad_right(zone_badge(z.name), 7)} Hero: {pad_right(ally_txt, 16)} |  Foes: {c('·', 'slate')}")
        else:
            wrapped_foes = wrap_lines(", ".join(foes_here), width=30)
            for f_idx, f_ln in enumerate(wrapped_foes):
                if f_idx == 0:
                    lines.append(f"{z_pref}{pad_right(zone_badge(z.name), 7)} Hero: {pad_right(ally_txt, 16)} |  Foes: {c(f_ln, 'crimson')}")
                else:
                    lines.append(f"   {' ' * 33} {c(f_ln, 'crimson')}")

    lines.append("---")
    lines.append(c("🎯 TARGETS (use [e1], [e2] IDs or names):", "gold", "bold"))
    for e in enemies:
        if e.condition not in [Condition.DEAD]:
            role_low = (e.role or "").lower()
            if role_low == "boss":
                status_icon = "🔥" if is_enraged(e) else "👑"
            else:
                status_icon = "👹" if role_low in ("monster", "minion", "skirmisher", "brute", "enemy", "villain") else "👽"
            health_status = e.get_health_status()
            e_bar = hp_bar(e.hp, e.max_hp, width=6) if e.max_hp > 0 else hp_bar(0, 1, width=6)
            cond_tag = (
                f" {c(e.condition.name, 'amber', 'bold')}"
                if e.condition not in (Condition.NORMAL, Condition.UNCONSCIOUS)
                else ""
            )
            rng_tag = _distance_label(player.zone, e.zone) if e.condition != Condition.UNCONSCIOUS else c("Down", "slate")
            id_label = c(f"[{e.id}]", "cyan", "bold")
            disp_name = (e.name[:9] + "…") if len(e.name) > 10 else e.name
            lines.append(
                f" {status_icon} {id_label} {pad_right(disp_name, 10)} {e_bar} {health_status:<9} {pad_right(zone_badge(e.zone.name), 6)} {rng_tag}{cond_tag}"
            )
            tele = getattr(e, "telegraph", None)
            if isinstance(tele, dict) and tele.get("move_name") and e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS):
                m_disp = str(tele.get("move_name"))[:18]
                tz = str(tele.get("target_zone", e.zone.name)).upper()
                sv = str(tele.get("save_stat", "PHYS")).upper()
                dc_v = tele.get("dc", 13)
                lines.append(
                    f"   ⚠️ {c(f'CHARGING: {m_disp} -> [{tz}] ({sv} DC {dc_v}) next turn!', 'crimson', 'bold')}"
                )
                lines.append(
                    f"      {c(f'Counter: MOVE out of [{tz}] · DEFEND (+4 AC/Adv) · INTERRUPT', 'amber')}"
                )
            elif role_low == "boss" and is_enraged(e) and e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS):
                lines.append(f"   🔥 {c('PHASE 2 — ENRAGED (+2 Atk/Dmg · Deadly 2d8 Telegraphs)', 'crimson')}")

    lines.append("---")
    lines.append(c("Try:", "gold") + " attack e1 | defend | cast bolt | move MID | flee | ? | quit")
    if getattr(player, "has_inspiration", False):
        lines.append(c('✦ Insp Ready:', 'gold', 'bold') + c(' say "use inspiration & hit e1" or save for a miss', 'cyan'))
    else:
        lines.append(c('💬 Or speak naturally — e.g. "flip the table & slash e1"!', "cyan"))

    print()
    print(panel("🔱 COMBAT DASHBOARD", lines, width=STANDARD_PANEL_WIDTH, tone="crimson"))
