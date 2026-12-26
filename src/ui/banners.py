"""Framed event, progression, death-save, trap, object, pre-combat, and arc banners."""
from typing import Any, Dict, List, Optional
from src.logic.pre_combat import get_pre_combat_bonus
from src.logic.progression import xp_for_next_level
from src.models.character import Character, Stat
from src.ui.theme import STANDARD_PANEL_WIDTH, c, diff_badge, panel, truncate_visible, wrap_lines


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


def render_pre_combat_panel(
    player: Character,
    enemies: list,
    node: Dict[str, Any],
    dcs: Dict[str, Any],
    previous_room_name: str = "",
    global_state: Optional[Dict[str, Any]] = None,
) -> None:
    """Renders the 1-beat Pre-Combat Standoff choice panel inside a uniform 76-col frame."""
    is_boss = bool(dcs.get("is_boss", False))
    nature = str(dcs.get("nature", "intelligent"))
    diff = str(dcs.get("difficulty", "") or "").upper()
    room_name = str(node.get("name", "Chamber") or "Chamber")
    disp = str(dcs.get("disposition_label", "Hostile Foes"))

    foe_list = [f"{e.name} [{e.role}]" for e in (enemies or [])] or ["Unknown Hostiles"]
    lines: List[str] = []
    room_disp = truncate_visible(room_name, 20)
    for idx, ln in enumerate(wrap_lines(", ".join(foe_list), width=52)):
        pref = "👁️  Foes Ahead : " if idx == 0 else "                 "
        lines.append(f"{pref}{c(ln, 'crimson' if is_boss else 'amber', 'bold')}")
    lines.append(f"🧠 Mindset    : {c(truncate_visible(disp, 24), 'white')}  |  Room: {c(room_disp, 'cyan')}")

    phys_mod, scout_perk = get_pre_combat_bonus(player, "PHYS", "AMBUSH", global_state=global_state)
    soc_mod, rep_perk = get_pre_combat_bonus(player, "SOC", "PARLEY", global_state=global_state)
    perk_parts = [p for p in (scout_perk, rep_perk) if p]
    lvl = getattr(player, "level", 1)
    gold_val = getattr(player, "gold", 0)
    p_disp = truncate_visible(player.name, 12)
    role_disp = truncate_visible(player.role, 11)
    lines.append(
        f"⚔️  {c(p_disp, 'white', 'bold')} [Lv.{lvl} {role_disp}]  "
        f"PHYS {phys_mod:+} · SOC {soc_mod:+} · 🪙{gold_val}g"
    )
    if perk_parts:
        lines.append(f"    ✨ Perks: {c(', '.join(perk_parts), 'emerald')}")
    lines.append("---")

    lines.append(f"  {c('[1]', 'gold', 'bold')} ⚔️  Charge In     — Roll Initiative immediately (no check)")
    amb_dc = dcs.get("ambush_dc", 12)
    lines.append(
        f"  {c('[2]', 'gold', 'bold')} 🗡️  Ambush        (PHYS vs DC {amb_dc}) · Surprise Round! (+5 hit)"
    )

    if not is_boss:
        snk_dc = dcs.get("sneak_dc", 11)
        par_dc = dcs.get("parley_dc", 13)
        lines.append(
            f"  {c('[3]', 'gold', 'bold')} 🥷 Sneak Past    (PHYS vs DC {snk_dc}) · Slip unseen (+40% XP)"
        )
        if nature == "undead":
            lines.append(
                f"  {c('[4]', 'slate', 'bold')} 🤝 Parley        {c('(Undead ignore chatter — use faith/magic)', 'slate')}"
            )
        elif nature == "beast":
            lines.append(
                f"  {c('[4]', 'gold', 'bold')} 🐺 Calm/Scare    (SOC vs DC {par_dc}) · Pacify beasts (+50% XP)"
            )
        else:
            lines.append(
                f"  {c('[4]', 'gold', 'bold')} 🤝 Parley        (SOC vs DC {par_dc}) · Talk/intimidate (+50% XP)"
            )
    else:
        par_dc = dcs.get("parley_dc", 15)
        if nature == "undead":
            lines.append(
                f"  {c('[3]', 'slate', 'bold')} 🤝 Parley        {c('(Undead Overlord — use faith/relics in speech!)', 'slate')}"
            )
        else:
            lines.append(
                f"  {c('[3]', 'gold', 'bold')} 🤝 Parley/Bluff (SOC vs DC {par_dc}) · Defy or offer (+50% XP)"
            )

    if previous_room_name:
        prev_short = truncate_visible(previous_room_name, 22)
        lines.append(
            f"  {c('[0]', 'slate', 'bold')} ↩  Pull Back     — Withdraw quietly to {prev_short}"
        )

    lines.append("---")
    if nature == "undead":
        tip = '💬 Or speak naturally: e.g. "brandish holy light", "hurl oil & fire"'
    elif nature == "beast":
        tip = '💬 Or speak naturally: e.g. "toss rations", "roar & scatter beasts"'
    elif is_boss:
        tip = '💬 Or speak naturally: e.g. "challenge honor", "drop Smoke Bomb"'
    else:
        tip = '💬 Or speak naturally: e.g. "offer 15g to pass", "drop Smoke Bomb"'
    lines.append(c(tip, "cyan"))
    lines.append(c("🛠️  Also: STATUS | INVENTORY | MAP | JOURNAL | HELP | QUIT", "slate"))

    title = "💀 BOSS STANDOFF — PRE-COMBAT" if is_boss else "⚔️ HOSTILES SPOTTED — PRE-COMBAT"
    tone = "crimson" if is_boss else "amber"
    print()
    print(panel(title, lines, width=STANDARD_PANEL_WIDTH, tone=tone, subtitle=diff))


def render_pre_combat_result_banner(
    outcome_mode: str,
    roll_res: Dict[str, Any],
    outcome_data: Dict[str, Any],
) -> None:
    """Renders the d20 check & mechanical outcome banner after Ambush / Sneak / Parley."""
    mode = str(outcome_mode or "").upper()
    success = bool(roll_res.get("success", False))
    d20 = roll_res.get("roll", 0)
    mod = roll_res.get("modifier", 0)
    total = roll_res.get("total", 0)
    dc = roll_res.get("dc", 10)
    stat_lbl = roll_res.get("stat", "PHYS")
    perk_note = roll_res.get("perk_note", "")
    perk_str = f" ({perk_note})" if perk_note else ""

    plain_roll = f"🎲 Check : 1d20({d20}) + {stat_lbl}({mod:+}) = {total} vs DC {dc}{perk_str}"
    total_colored = c(str(total), "emerald" if success else "crimson", "bold")
    if len(plain_roll) <= 68:
        lines: List[str] = [
            f"🎲 Check : 1d20({d20}) + {stat_lbl}({mod:+}) = {total_colored} vs DC {dc}{perk_str}"
        ]
    else:
        wrapped = wrap_lines(plain_roll, width=68)
        lines = [wrapped[0].replace(f"= {total}", f"= {total_colored}", 1)] + [
            f"           {ln}" for ln in wrapped[1:]
        ]

    if outcome_data.get("spent_item"):
        lines.append(f"🎒 Spent : {outcome_data['spent_item']}")
    if outcome_data.get("spent_gold", 0) > 0:
        lines.append(f"🪙 Paid  : -{outcome_data['spent_gold']}g")

    if mode == "AMBUSH":
        if success:
            title = "🗡️ AMBUSH SUCCESS — SURPRISE!"
            tone = "emerald"
            lines.append(c("⚡ Foes caught off guard: Act 1st (+5 Hit/+3 Dmg) & foes skip Turn 1!", "emerald", "bold"))
        else:
            title = "⚠️ AMBUSH SPOTTED — ALERTED"
            tone = "amber"
            lines.append(c("⚔️ They caught your shadow first — foes gain +3 Initiative!", "amber"))
    elif mode == "SNEAK":
        if success:
            xp = outcome_data.get("xp_gain", 0)
            title = "🥷 STEALTH — SLIPPED PAST"
            tone = "emerald"
            lines.append(f"✨ Earned: {c(f'+{xp} XP', 'cyan', 'bold')}  ·  Path cleared silently!")
        else:
            title = "🚨 STEALTH BLOWN — ALERTED"
            tone = "crimson"
            lines.append(c("⚔️ Boot scraped stone — foes converge with +3 Initiative!", "amber"))
    else:  # PARLEY
        if success:
            xp = outcome_data.get("xp_gain", 0)
            title = "🤝 PARLEY — FOES STAND DOWN"
            tone = "emerald"
            lines.append(f"🕊️ Earned: {c(f'+{xp} XP', 'cyan', 'bold')}  ·  Foes pacified; room cleared!")
        else:
            title = "🗯️ PARLEY FAILED — COMBAT!"
            tone = "amber"
            fail_line = (
                "⚡ Your gambit fails — foes surge with +3 Initiative!"
                if outcome_data.get("nature") == "undead"
                else "⚔️ Approach fails — foes lunge with +3 Initiative!"
            )
            lines.append(c(fail_line, "amber"))

    print()
    print(panel(title, lines, width=STANDARD_PANEL_WIDTH, tone=tone))


def render_boss_enrage_banner(boss: Character, enrage_info: Dict[str, Any], warcry: str = "") -> None:
    """Renders the framed Phase-2 Boss Enrage transition banner (strictly <= 76 cols)."""
    hp_txt = f"{boss.hp}/{boss.max_hp} HP"
    b_disp = (boss.name[:20] + "…") if len(boss.name) > 21 else boss.name
    lines: List[str] = [
        f"🔥 {c(b_disp, 'crimson', 'bold')} erupts into {c('PHASE 2 — ENRAGED!', 'gold', 'bold')} ({hp_txt})",
    ]
    if warcry:
        clean_cry = str(warcry).strip().strip('"')
        for idx, ln in enumerate(wrap_lines(f'"{clean_cry}"', width=66)):
            lines.append(f"   {c(ln, 'white')}")
    lines.append("---")
    lines.append(
        f"⚔️  {c('+2 Attack & Damage', 'amber', 'bold')}  ·  "
        f"{c('Telegraphs upgraded (2d8 / DC 14)', 'crimson', 'bold')}"
    )
    if enrage_info.get("cleared_condition"):
        lines.append(f"💨 Shook off {c(str(enrage_info['cleared_condition']), 'amber', 'bold')} in a burst of fury!")
    print()
    print(panel("🔥 BOSS ENRAGED — PHASE 2!", lines, width=STANDARD_PANEL_WIDTH, tone="crimson"))


def render_boss_telegraph_banner(boss: Character, tele: Dict[str, Any], hero_zone: str = "") -> None:
    """Renders a framed Boss Telegraph warning callout with exact safe counterplays (<= 76 cols)."""
    tz = str(tele.get("target_zone", boss.zone.name)).upper()
    move = str(tele.get("move_name", "Heavy Attack"))[:24]
    sv = str(tele.get("save_stat", "PHYS")).upper()
    dc_v = tele.get("dc", 13)
    cue = str(tele.get("cue") or f"{boss.name} winds up {move} targeting [{tz}]!").strip()
    safe_map = {"NEAR": "MID", "MID": "NEAR/FAR", "FAR": "MID"}
    safe_step = safe_map.get(tz, "MID")

    in_danger = bool(hero_zone and str(hero_zone).upper() == tz)
    status_tag = c("YOU ARE IN DANGER!", "crimson", "bold") if in_danger else c("You are currently clear", "emerald")
    lines: List[str] = []
    for ln in wrap_lines(cue, width=66):
        lines.append(c(ln, "white", "bold"))
    lines.append("---")
    lines.append(f"🎯 Danger Zone: {c(f'[{tz}]', 'crimson', 'bold')} ({sv} Save DC {dc_v})  ·  {status_tag}")
    lines.append(
        f"🛡️ Counterplay: {c(f'MOVE {safe_step}', 'emerald', 'bold')} (0 dmg) · "
        f"{c('DEFEND', 'cyan', 'bold')} · {c('INTERRUPT', 'gold', 'bold')}"
    )
    print()
    print(panel(f"⚠️ BOSS TELEGRAPH — {move.upper()}", lines, width=STANDARD_PANEL_WIDTH, tone="crimson"))


def render_boss_interrupt_banner(intr: Dict[str, Any]) -> None:
    """Renders a punchy framed celebration when a Boss's telegraphed move is shattered (<= 76 cols)."""
    boss_name = str(intr.get("boss_name", "Boss"))
    move = str(intr.get("move_name", "Heavy Attack"))[:22]
    cause = str(intr.get("cause", "Interrupt"))
    headline = f"{boss_name}'s {move} was SHATTERED! ({cause})"
    lines = []
    for idx, ln in enumerate(wrap_lines(headline, width=64)):
        pref = "💥 " if idx == 0 else "   "
        lines.append(f"{pref}{c(ln, 'emerald', 'bold')}")
    if intr.get("staggered"):
        lines.append(f"⚡ {c('STAGGERED (PRONE)!', 'gold', 'bold')} Your next attack gains {c('+5 Advantage!', 'emerald', 'bold')}")
    print()
    print(panel("💥 BOSS CHARGE INTERRUPTED!", lines, width=STANDARD_PANEL_WIDTH, tone="emerald"))


def render_climax_dilemma_banner(dilemma: Dict[str, Any], quest_name: str = "") -> None:
    """Renders the framed Climax Moral Choice panel (strictly <= 76 outer cols)."""
    title_raw = str(dilemma.get("title") or "CROSSROADS OF FATE").strip().upper()
    title_disp = truncate_visible(title_raw, 32)
    setup = str(dilemma.get("setup") or "A decisive choice awaits before you depart.").strip()
    options = list(dilemma.get("options") or [])

    lines: List[str] = []
    if quest_name:
        q_disp = truncate_visible(quest_name, 52)
        lines.append(f"📜 {c(q_disp, 'slate')}")
    for ln in wrap_lines(setup, width=66):
        lines.append(c(ln, "white", "bold"))
    lines.append("---")

    stance_icon = {"noble": "🕊️", "ruthless": "🗡️", "pragmatic": "⚖️"}
    for idx, opt in enumerate(options, 1):
        ico = stance_icon.get(str(opt.get("stance", "")).lower(), "✦")
        lbl = truncate_visible(str(opt.get("label") or f"Path {idx}"), 42)
        hint = str(opt.get("hint") or "").strip()
        lines.append(f"  {c(f'[{idx}]', 'gold', 'bold')} {ico} {c(lbl, 'white', 'bold')}")
        if hint:
            for h_ln in wrap_lines(hint, width=60):
                lines.append(f"      {c(h_ln, 'slate')}")

    lines.append("---")
    lines.append(c("💬 Speak your own verdict naturally, name a path, or enter 1–2.", "cyan"))
    lines.append(c("   (Your choice shapes Oakhaven, shop prices, and Hub NPCs!)", "slate"))
    print()
    print(panel(f"⚖️ CLIMAX CHOICE — {title_disp}", lines, width=STANDARD_PANEL_WIDTH, tone="violet"))


def render_climax_outcome_banner(outcome: Dict[str, Any]) -> None:
    """Renders the framed Climax Choice consequence & World Standing panel (<= 76 cols)."""
    stance = str(outcome.get("stance", "pragmatic")).lower()
    tone = "emerald" if stance == "noble" else ("crimson" if stance == "ruthless" else "cyan")
    epilogue = str(outcome.get("epilogue") or outcome.get("summary") or "Your verdict echoes across the realm.").strip()
    tier = str(outcome.get("tier_name", "Neutral"))
    tier_tone = str(outcome.get("tier_tone", "slate"))
    new_rep = int(outcome.get("new_reputation", 0))
    rep_delta = int(outcome.get("rep_delta", 0))
    delta_txt = f"{rep_delta:+d}" if rep_delta != 0 else "no shift"

    lines: List[str] = []
    for ln in wrap_lines(epilogue, width=66):
        lines.append(c(ln, "white", "bold"))
    lines.append("---")
    lines.append(
        f"⚖️ Standing : {c(f'{tier} ({new_rep:+d})', tier_tone, 'bold')}  "
        f"{c(f'[{delta_txt}]', 'slate')}"
    )

    rewards: List[str] = []
    if int(outcome.get("xp_delta", 0)) > 0:
        rewards.append(c(f"+{outcome['xp_delta']} XP", "cyan", "bold"))
    if int(outcome.get("gold_delta", 0)) > 0:
        rewards.append(c(f"+{outcome['gold_delta']}g", "gold", "bold"))
    if outcome.get("granted_item"):
        rewards.append(c(f"+{truncate_visible(str(outcome['granted_item']), 24)}", "emerald", "bold"))
    if rewards:
        lines.append("🎁 Outcome  : " + "  ·  ".join(rewards))

    if outcome.get("granted_title"):
        lines.append(f"👑 Title    : {c(truncate_visible(str(outcome['granted_title']), 52), 'gold', 'bold')}")

    if new_rep >= 2:
        lines.append(f"🏷️ Ripple   : {c('Guild Favor unlocked (-10% Shop, +1 Trusted Parley)', 'emerald')}")
    elif new_rep <= -2:
        lines.append(f"🏷️ Ripple   : {c('Infamy spreads (+10% Shop, +1 Dread Intimidation)', 'amber')}")

    lines.append(c("📜 Recorded in World Ledger (check JOURNAL · NPCs remember!)", "slate"))
    print()
    print(panel("⚖️ WORLD CONSEQUENCE RECORDED", lines, width=STANDARD_PANEL_WIDTH, tone=tone))
