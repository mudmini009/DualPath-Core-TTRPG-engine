"""Shared engine helpers: HUD status/bag panels, out-of-combat use, Quick Battle, victory & rescue."""
import json
import re
from typing import Optional
from src.engine._runtime import debug_print, get_climax_prompter, resolve
from src.logic.campaign_arcs import (
    advance_campaign_arc,
    ensure_campaign_arc,
    is_campaign_quest,
)
from src.logic.enemy_factory import EnemyFactory
from src.logic.inspiration import try_grant_semantic_inspiration
from src.logic.merchant import KNOWN_MERCHANT_CONSUMABLES
from src.logic.progression import (
    apply_hub_rescue,
    award_xp_and_gold,
    calculate_quest_bounty,
    xp_for_next_level,
)
from src.logic.rules_engine import RulesEngine
from src.logic.world_flags import (
    apply_climax_outcome,
    get_campaign_dilemma,
    is_verdict_exploit,
    validate_custom_verdict,
    validate_generated_dilemma,
)
from src.models.character import Character, Condition, Stat, Zone
from src.router.intents import _match_inventory_item
from src.services.data_manager import DataManager as _DefaultDataManager
from src.services.llm_service import LLMService as _DefaultLLMService
from src.services.quest_loader import QuestLoader as _DefaultQuestLoader
from src.ui.exploration_ui import (
    render_campaign_arc_banner,
    render_climax_dilemma_banner,
    render_climax_outcome_banner,
    render_hub_rescue_banner,
    render_level_up_banner,
)
from src.ui.nl_choice import match_numbered_choice
from src.ui.theme import STANDARD_PANEL_WIDTH, c, clear_status_line, diff_badge, hp_bar, panel, truncate_visible, wrap_lines


def _parse_ascii_int(raw: str) -> Optional[int]:
    """Parses strictly ASCII non-negative decimal integers (ignores superscripts/Unicode digits)."""
    s = (raw or "").strip()
    if s and s.isascii() and s.isdigit():
        return int(s)
    return None


def _print_status_panel(player) -> None:
    """Renders a compact, scannable character status box in Hub/Exploration."""
    lvl = getattr(player, "level", 1)
    xp_val = getattr(player, "xp", 0)
    next_xp = xp_for_next_level(lvl)
    xp_txt = f"{xp_val}/{next_xp} XP" if next_xp is not None else f"{xp_val} XP (MAX)"
    gold_val = getattr(player, "gold", 0)
    bar = hp_bar(player.hp, player.max_hp, width=12)
    stats = (
        f"PHYS {player.stats.get(Stat.PHYS, 0):+d}  |  "
        f"MENT {player.stats.get(Stat.MENT, 0):+d}  |  "
        f"SOC {player.stats.get(Stat.SOC, 0):+d}"
    )
    gear_parts = []
    if getattr(player, "attack_bonus", 0) > 0:
        gear_parts.append(f"ATK +{player.attack_bonus}")
    if getattr(player, "spell_bonus", 0) > 0:
        gear_parts.append(f"MAG +{player.spell_bonus}")
    gear_line = f"GEAR    {c('  ·  '.join(gear_parts), 'emerald', 'bold')}" if gear_parts else None
    ab_str = (
        "  |  ".join(
            f"{a.name} ({a.current_uses}/{a.max_uses} {a.recharge_type.value.replace('_', ' ')})"
            for a in player.abilities
        )
        if getattr(player, "abilities", None)
        else "None"
    )
    name_disp = truncate_visible(player.name, 16)
    role_disp = truncate_visible(player.role, 12)
    insp_val = c("✦ Ready (reroll failed d20)", "gold", "bold") if getattr(player, "has_inspiration", False) else c("None (earn via Nat 20 / clever play)", "slate")
    lines = [
        f"HERO    {c(name_disp, 'white', 'bold')} [Lv.{lvl} {role_disp}]  ·  AC {c(str(player.ac), 'gold', 'bold')}  ·  🪙 {c(f'{gold_val}g', 'gold', 'bold')}",
        f"HP      {bar} {c(f'{player.hp}/{player.max_hp}', 'emerald', 'bold')}   ·   XP {c(xp_txt, 'cyan')}",
        f"STATS   {c(stats, 'slate')}",
        f"INSPIRE {insp_val}",
    ]
    if gear_line:
        lines.append(gear_line)
    if getattr(player, "title", ""):
        lines.append(f"TITLE   {c(truncate_visible(player.title, 58), 'gold')}")
    lines.extend([
        "---",
        *wrap_lines(f"SKILLS  {ab_str}", width=64),
    ])
    if getattr(player, "inventory", None):
        lines.extend(wrap_lines(f"BAG     {', '.join(player.inventory)}", width=64))
    else:
        lines.append(f"BAG     {c('Empty', 'slate')}")
    print("\n" + panel("👤 CHARACTER STATUS", lines, width=STANDARD_PANEL_WIDTH, tone="cyan") + "\n")


def _print_inventory_panel(player) -> None:
    """Renders the player's carried gear, consumables, and gold inside a framed panel."""
    inv = getattr(player, "inventory", None) or []
    gold_amt = getattr(player, "gold", 0)
    lines = [f"🪙 Purse: {c(f'{gold_amt}g', 'gold', 'bold')}", "---"]
    if inv:
        for i, item in enumerate(inv, 1):
            lines.append(f"  {c(f'[{i}]', 'gold', 'bold')} {item}")
    else:
        lines.append(c("Your backpack is currently empty.", "slate"))
    print("\n" + panel(f"🎒 {player.name.upper()}'S PACK", lines, width=STANDARD_PANEL_WIDTH, tone="gold") + "\n")


def _handle_out_of_combat_use(
    player: Character,
    raw_item: str,
    data_manager,
    party: list,
    enemies: list,
    combat_memory,
    story_memory,
    global_state: dict,
    settings: dict,
    llm_service=None,
) -> None:
    """Uses healing/mana/cure consumables safely during Hub or Exploration (0 combat turns)."""
    LLMServiceCls = resolve("LLMService", _DefaultLLMService)
    inv = player.inventory or []
    if not inv:
        print(f"   {c('🎒 Your backpack is empty!', 'amber')}")
        return

    query = str(raw_item or "").strip()
    if not query:
        auto = next(
            (x for x in inv if any(k in x.lower() for k in ("potion", "antidote", "elixir", "heal", "mana"))),
            None,
        )
        if not auto:
            print(f"   {c('⚠️ Use what? Type INVENTORY to inspect your bag.', 'amber')}")
            return
        query = auto

    found = _match_inventory_item(query, inv, settings=settings)
    if not found:
        q_low = query.lower()
        heal_ab_names = {"second wind", "lay on hands", "pray", "sacred shield", "sanctuary heal", "hunter's mend"}
        for ab in getattr(player, "abilities", []):
            if ab.name.lower() in heal_ab_names and (ab.name.lower() in q_low or q_low in ab.name.lower()):
                if ab.current_uses <= 0:
                    recharge_lbl = ab.recharge_type.value.replace("_", " ")
                    msg_empty = f"⚠️ No {ab.name} uses left ({recharge_lbl})."
                    print(f"   {c(msg_empty, 'amber')}")
                    return
                if player.hp >= player.max_hp and (ab.name.lower() not in ("sacred shield", "sanctuary heal") or player.condition == Condition.NORMAL):
                    print(f"   {c(f'⚠️ {player.name} is already at full HP ({player.hp}/{player.max_hp})!', 'amber')}")
                    return
                ab.current_uses -= 1
                res = RulesEngine.resolve_ability(player, player, ab.name, enemies=[])
                print(f"   ✨ {res.get('message', f'Used {ab.name}!')}")
                if data_manager:
                    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
                return
        miss_msg = f"⚠️ You do not have '{query}' in your inventory."
        print(f"   {c(miss_msg, 'amber')}")
        if player.hp < player.max_hp:
            tip_msg = "💡 Tip: Type 'rest' in a safe/cleared room to recover 50% HP!"
            print(f"   {c(tip_msg, 'slate')}")
        return

    spec = KNOWN_MERCHANT_CONSUMABLES.get(found.lower().strip())
    if spec is None:
        svc = llm_service or LLMServiceCls(settings=settings)
        spec = svc.categorize_item(found)

    is_consumable = bool(spec.get("is_consumable", False))
    effect_type = str(spec.get("effect_type", "NONE") or "NONE").upper().strip()
    if not is_consumable or effect_type in ("NONE", "DAMAGE", "NARRATIVE"):
        if effect_type == "DAMAGE":
            print(f"   {c(f'💣 `{found}` is a combat throwable and cannot be used safely out of combat.', 'amber')}")
        else:
            print(f"   {c(f'⚙️ `{found}` is not a consumable potion you can use here.', 'slate')}")
        return

    if effect_type in ("SMALL_HEAL", "HEAL", "BIG_HEAL") and player.hp >= player.max_hp:
        print(f"   {c(f'⚠️ {player.name} is already at full HP ({player.hp}/{player.max_hp})! `{found}` was NOT consumed.', 'amber')}")
        return
    if effect_type in ("RESTORE_ABILITY", "MANA"):
        abilities = list(getattr(player, "abilities", []) or [])
        if not any(a.current_uses < a.max_uses for a in abilities):
            print(f"   {c(f'⚠️ All abilities are already at full charges! `{found}` was NOT consumed.', 'amber')}")
            return
    if effect_type == "CURE" and player.condition == Condition.NORMAL:
        print(f"   {c(f'⚠️ {player.name} has no debuff to cure! `{found}` was NOT consumed.', 'amber')}")
        return

    res = RulesEngine.resolve_item(player, found, effect_type, target=player, enemies=[])
    if res.get("is_hit"):
        player.inventory.remove(found)
        print(f"   🧪 [SYSTEM] {player.name} used '{found}' (Consumed).")
        print(f"   ✨ {res.get('message')}")
        _DefaultDataManager.append_to_log(f"[USE] {player.name} used '{found}': {res.get('message')}")
        data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
    else:
        print(f"   {c('⚠️ ' + str(res.get('message', 'Could not use item.')), 'amber')}")


def ensure_quick_battle_enemies(data_path: str = "data/active/campaign_active.json") -> bool:
    """Populates a level-scaled Quick Battle encounter if the save currently has no standing foes."""
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    dm = DataManagerCls(data_path)
    settings = dm.load_settings()
    party, enemies, cm, sm, gs = dm.load_game(settings=settings)
    if not party:
        return False
    living_enemies = [e for e in (enemies or []) if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)]
    if living_enemies:
        return True

    hero = party[0]
    lv = max(1, int(getattr(hero, "level", 1)))
    if lv <= 1:
        spawned = [EnemyFactory.create("skirmisher", hero, enemy_index=1, enemy_name="Arena Raider")]
    elif lv <= 3:
        spawned = [
            EnemyFactory.create("skirmisher", hero, enemy_index=1, enemy_name="Arena Raider"),
            EnemyFactory.create("minion", hero, enemy_index=2, enemy_name="Arena Scrapper"),
        ]
    elif lv <= 5:
        spawned = [
            EnemyFactory.create("brute", hero, enemy_index=1, enemy_name="Arena Enforcer"),
            EnemyFactory.create("skirmisher", hero, enemy_index=2, enemy_name="Arena Raider"),
        ]
    elif lv <= 7:
        spawned = [
            EnemyFactory.create("brute", hero, enemy_index=1, enemy_name="Arena Enforcer"),
            EnemyFactory.create("skirmisher", hero, enemy_index=2, enemy_name="Arena Raider"),
            EnemyFactory.create("minion", hero, enemy_index=3, enemy_name="Arena Scrapper"),
        ]
    else:
        spawned = [
            EnemyFactory.create("boss", hero, enemy_index=1, enemy_name="Arena Champion"),
            EnemyFactory.create("brute", hero, enemy_index=2, enemy_name="Arena Guard"),
            EnemyFactory.create("minion", hero, enemy_index=3, enemy_name="Arena Scrapper"),
        ]
    for p in party:
        p.zone = Zone.NEAR
        p.reset_turn()
        p.used_last_stand = False
    gs["current_phase"] = "COMBAT"
    gs["is_in_combat"] = True
    dm.save_game(party, spawned, combat_memory=cm, story_memory=sm, global_state=gs)
    return True


def _inject_enemy_from_bestiary(
    enemy_tag: str,
    enemy_index: int = 1,
    bestiary_path: str = "data/config/bestiary.json",
) -> Optional[Character]:
    """Loads enemy stats from bestiary.json and returns a fresh Character object (pure Python)."""
    try:
        with open(bestiary_path, "r", encoding="utf-8") as f:
            bestiary = json.load(f)
    except Exception as e:
        print(f"   ❌ Could not load bestiary: {e}")
        return None

    tag = enemy_tag.lower().strip()
    if tag not in bestiary:
        tag = list(bestiary.keys())[0]
        print(f"   ⚠️  Enemy tag '{enemy_tag}' not found. Falling back to '{tag}'.")

    raw = bestiary[tag]
    converted_stats = {}
    for k, v in raw.get("stats", {}).items():
        try:
            converted_stats[Stat[k.upper()]] = v
        except KeyError:
            pass

    role_inferred = "Boss" if "boss" in tag else ("Skirmisher" if "ambusher" in tag else "Enemy")
    return Character(
        id=f"e{enemy_index}",
        name=tag.replace("_", " ").title(),
        role=role_inferred,
        hp=raw.get("hp", 10),
        max_hp=raw.get("max_hp", 10),
        ac=raw.get("ac", 10),
        stats=converted_stats,
        zone=Zone.FAR,
        inventory=raw.get("inventory", []),
        condition=Condition.NORMAL,
    )


_CUSTOM_PIVOT_RE = re.compile(
    r"\b(instead|neither|both|but|also|after|chance|third|donate|burn|bury|ransom|exile|banish|arrest|imprison|split|share\s+with|hand\s+over|give\s+to|sell\s+to|walk\s+away)\b",
    re.IGNORECASE,
)
_DIRECT_CLIMAX_NUM_RE = re.compile(
    r"^(?:(?:#|option\s+|choice\s+|path\s+)?(\d+)|(?:the\s+)?(first|second)(?:\s+(?:one|option|choice|path))?)$",
    re.IGNORECASE,
)
_CLIMAX_CANCEL_WORDS = {"0", "skip", "pass", "cancel", "back", "quit", "exit", "none"}
_STOP_WORDS = {"the", "and", "for", "with", "into", "from", "this", "that", "him", "her", "them", "his", "their", "your", "our", "out", "all", "are", "was", "will", "want", "choose", "pick", "take"}


def _match_climax_option_strict(raw: str, options: list) -> dict:
    """
    Matches unambiguous option picks (1/2, 'first'/'second' standalone, or clear short label match)
    without hijacking natural free-form verdicts like 'Give him a second chance'.
    """
    clean = re.sub(r"[?!.,]+$", "", str(raw or "").strip())
    low = clean.lower()

    m_num = _DIRECT_CLIMAX_NUM_RE.match(low)
    if m_num:
        if m_num.group(1):
            idx = int(m_num.group(1))
        else:
            idx = 1 if m_num.group(2) == "first" else 2
        if 1 <= idx <= len(options):
            return {"status": "match", "index": idx - 1}
        return {"status": "out_of_range", "number": idx}

    # Short, non-pivoting phrase matching ONE option's label cleanly
    words = clean.split()
    if len(words) <= 6 and not _CUSTOM_PIVOT_RE.search(clean):
        toks = [w for w in re.findall(r"[a-z]+", low) if len(w) >= 3 and w not in _STOP_WORDS]
        if toks:
            scores = []
            for idx, opt in enumerate(options):
                lbl = str(opt.get("label", "")).lower()
                lbl_toks = set(re.findall(r"[a-z]+", lbl)) - _STOP_WORDS
                hits = sum(1 for t in toks if t in lbl_toks)
                if hits > 0:
                    scores.append((hits, idx))
            if len(scores) == 1:
                return {"status": "match", "index": scores[0][1]}
            if len(scores) > 1:
                scores.sort(reverse=True)
                if scores[0][0] > scores[1][0]:
                    return {"status": "match", "index": scores[0][1]}

    return {"status": "custom"}


def _extract_boss_label(quest_data: dict, global_state: dict) -> str:
    """Extracts the fallen boss/leader label from global_state or quest map nodes."""
    saved = str(global_state.pop("last_quest_boss", "") or "").strip()
    if saved:
        return saved
    nodes = quest_data.get("nodes") if isinstance(quest_data, dict) else None
    if isinstance(nodes, dict):
        for nd in nodes.values():
            if isinstance(nd, dict) and nd.get("event_type") == "boss":
                tag = nd.get("enemy_tag") or nd.get("name") or ""
                if tag:
                    return str(tag).replace("_", " ").title()
    return ""


def _run_climax_moral_choice(
    player: Character,
    chosen_id: str,
    chosen_name: str,
    q_obj: dict,
    llm_service,
    story_memory,
    global_state: dict,
    world_lore: str = "",
    settings: Optional[dict] = None,
) -> Optional[dict]:
    """Runs the 1-beat Climax Moral Choice after quest victory with natural-language verdicts."""
    DataManagerCls = resolve("DataManager", _DefaultDataManager)
    LLMServiceCls = resolve("LLMService", _DefaultLLMService)
    boss_name = _extract_boss_label(q_obj, global_state)

    def _get_svc():
        nonlocal llm_service
        if llm_service is None:
            try:
                llm_service = LLMServiceCls(settings=settings or {})
            except Exception:
                llm_service = None
        return llm_service

    dilemma = get_campaign_dilemma(chosen_id)
    if dilemma is None:
        raw_d = None
        svc = _get_svc()
        if svc is not None and hasattr(svc, "generate_climax_dilemma"):
            print(f"   {c('⚖️ Chronicler weaving aftermath...', 'slate')}", end="\r", flush=True)
            try:
                raw_d = svc.generate_climax_dilemma(
                    player,
                    chosen_name,
                    boss_name=boss_name,
                    world_lore=world_lore,
                    story_memory=story_memory,
                    global_state=global_state,
                )
            except Exception:
                raw_d = None
            clear_status_line()
        dilemma = validate_generated_dilemma(raw_d, chosen_id, chosen_name, boss_name=boss_name)

    options = list(dilemma.get("options") or [])
    if not options:
        return None

    render_climax_dilemma_banner(dilemma, quest_name=chosen_name)
    prompter = get_climax_prompter()

    selected = None
    custom_raw = ""
    while selected is None:
        try:
            if prompter is not None:
                raw = str(prompter(dilemma) or "").strip()
            else:
                raw = input(
                    f"\n   {c('⚖️ Your verdict (speak freely, name a choice, or 1–2) >', 'gold', 'bold')} "
                ).strip()
        except (EOFError, StopIteration, OSError, KeyboardInterrupt):
            selected = options[0]
            break

        clean_low = re.sub(r"[?!.,]+$", "", raw.lower()).strip()
        if not raw or not re.search(r"[a-zA-Z0-9]", raw) or clean_low in _CLIMAX_CANCEL_WORDS:
            if prompter is not None:
                selected = options[0]
                break
            print(f"   {c('💬 A moment of consequence awaits — choose 1–2, name a path, or describe what you do.', 'amber')}")
            continue

        if is_verdict_exploit(raw):
            custom_raw = raw
            break

        m = _match_climax_option_strict(raw, options)
        if m["status"] == "match":
            selected = options[m["index"]]
            break
        if m["status"] == "out_of_range":
            if prompter is not None:
                selected = options[0]
                break
            print(f"   {c(f'⚠️ Choose 1–{len(options)}, name a path, or describe your own verdict.', 'amber')}")
            continue

        # Free-form human verdict!
        custom_raw = raw
        break

    if selected is None:
        raw_v = None
        if not is_verdict_exploit(custom_raw):
            svc = _get_svc()
            if svc is not None and hasattr(svc, "resolve_custom_verdict"):
                print(f"   {c('⚖️ Chronicler weighing your verdict...', 'slate')}", end="\r", flush=True)
                try:
                    raw_v = svc.resolve_custom_verdict(
                        player,
                        chosen_name,
                        dilemma.get("setup", ""),
                        custom_raw,
                        world_lore=world_lore,
                        global_state=global_state,
                    )
                except Exception:
                    raw_v = None
                clear_status_line()
        selected = validate_custom_verdict(
            raw_v,
            custom_raw,
            chosen_id,
            chosen_name,
            is_campaign_finale=(chosen_id == "arc_ch3_sanctum"),
        )
        if selected.get("rp_worthy") and not selected.get("exploit_blocked"):
            try_grant_semantic_inspiration(
                player,
                worthy=True,
                success=True,
                dc=14,
                cooldown_scope="node",
                action_text=custom_raw,
                node={"_climax": chosen_id},
                allowed=True,
                announce=True,
            )

    res = apply_climax_outcome(player, global_state, story_memory, chosen_name, selected)
    render_climax_outcome_banner(res)
    if res.get("prog") and res["prog"].get("leveled_up"):
        render_level_up_banner(player, res["prog"])
        story_memory.append(f"[LEVEL UP] {player.name} reached Level {player.level}.")
        DataManagerCls.append_to_log(f"[LEVEL UP] {player.name} reached Level {player.level}")

    DataManagerCls.append_to_log(
        f"[CLIMAX CHOICE] {chosen_name}: {res['flag_id']} ({res['stance']}) "
        f"| Rep {res['old_reputation']:+d}->{res['new_reputation']:+d} | {res['summary']}"
    )
    return res


def _finalize_quest_victory(
    chosen_id: str,
    chosen_name: str,
    data_manager,
    settings: dict,
    llm_service=None,
) -> None:
    """Awards quest completion bounty, runs Climax Moral Choice, logs progress, resets to HUB, and cleans templates."""
    QuestLoaderCls = resolve("QuestLoader", _DefaultQuestLoader)
    q_obj = data_manager.load_quest_state(chosen_id) or QuestLoaderCls.load_quest(chosen_id) or {}
    q_diff = q_obj.get("difficulty") or q_obj.get("_meta", {}).get("difficulty", "normal")
    b_xp, b_gold = calculate_quest_bounty(q_diff)

    party, enemies, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
    climax_pending = bool(global_state.pop("_climax_choice_pending", False))
    if party and (climax_pending or get_climax_prompter() is not None):
        world_lore = data_manager.load_lore() if hasattr(data_manager, "load_lore") else ""
        _run_climax_moral_choice(
            party[0],
            chosen_id,
            chosen_name,
            q_obj,
            llm_service,
            story_memory,
            global_state,
            world_lore=world_lore,
            settings=settings,
        )

    if party:
        prog = award_xp_and_gold(party[0], b_xp, b_gold)
        bounty_lines = [
            f"📜 Quest   : {c(chosen_name, 'white', 'bold')}  {diff_badge(q_diff)}",
            f"🏆 Bounty  : {c(f'+{b_xp} XP', 'cyan', 'bold')}   ·   🪙 {c(f'+{b_gold}g', 'gold', 'bold')} (Purse: {party[0].gold}g)",
        ]
        print("\n" + panel("🪙 GUILD BOUNTY CLAIMED", bounty_lines, width=STANDARD_PANEL_WIDTH, tone="emerald"))
        if prog["leveled_up"]:
            render_level_up_banner(party[0], prog)
            story_memory.append(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}.")
            _DefaultDataManager.append_to_log(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}")

    print("\n   🎉 Quest complete! Welcome back to the Guild.")
    global_state["current_phase"] = "HUB"
    global_state["current_quest_id"] = "hub"
    global_state["current_node_id"] = "hub_main"
    global_state["is_in_combat"] = False
    global_state["inspiration_hub_awarded"] = False
    global_state["inspiration_combat_awarded"] = False
    enemies = []
    for p in party:
        p.zone = Zone.NEAR
        p.reset_turn()
        p.temp_buffs = {}
        p.used_last_stand = False
    story_memory.append(f"[QUEST COMPLETE] Conquered {chosen_name} (+{b_xp} XP, +{b_gold}g).")

    if is_campaign_quest(chosen_id):
        arc_state = ensure_campaign_arc(global_state)
        adv = advance_campaign_arc(global_state, chosen_id, player=party[0] if party else None)
        if adv.get("advanced"):
            render_campaign_arc_banner(arc_state, adv)
            if adv.get("arc_completed") and party:
                if adv.get("prog") and adv["prog"].get("leveled_up"):
                    render_level_up_banner(party[0], adv["prog"])
                    story_memory.append(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}.")
                    _DefaultDataManager.append_to_log(f"[LEVEL UP] {party[0].name} reached Level {party[0].level}")
                story_memory.append(
                    f"[CAMPAIGN] Completed {arc_state.get('arc_name', 'The Shattered Signet Conspiracy')}! "
                    f"(+{adv['finale_xp']} XP, +{adv['finale_gold']}g)"
                )
                _DefaultDataManager.append_to_log(
                    f"[CAMPAIGN COMPLETE] {arc_state.get('arc_name', '')} (+{adv['finale_xp']} XP, +{adv['finale_gold']}g)"
                )
            elif adv.get("next_chapter"):
                nxt = adv["next_chapter"]
                story_memory.append(f"[CAMPAIGN] Unlocked {nxt['name']} after clearing {chosen_name}.")
                _DefaultDataManager.append_to_log(f"[CAMPAIGN] Unlocked {nxt['name']}")

    data_manager.save_game(party, enemies, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
    data_manager.delete_quest_state(chosen_id)
    QuestLoaderCls.delete_quest(chosen_id)
    _DefaultDataManager.append_to_log(f"[QUEST COMPLETE] {chosen_name} (Bounty: +{b_xp} XP, +{b_gold}g)")


def _handle_hub_rescue(
    quest_name: str,
    data_manager,
    settings: dict,
) -> None:
    """Recovers a fallen solo hero back to the Guildhall with a bounded gold rescue fee."""
    party, _, combat_memory, story_memory, global_state = data_manager.load_game(settings=settings)
    rescue = apply_hub_rescue(party, global_state)
    if party:
        render_hub_rescue_banner(party[0], rescue, quest_name=quest_name)
        story_memory.append(
            f"[RESCUED] {party[0].name} was pulled back from {quest_name} to the Guildhall (-{rescue['gold_lost']}g)."
        )
        _DefaultDataManager.append_to_log(
            f"[RESCUED] Returned from {quest_name} (-{rescue['gold_lost']}g, HP {rescue['hp_restored_to']}/{rescue['max_hp']})"
        )
    data_manager.save_game(party, [], combat_memory=combat_memory, story_memory=story_memory, global_state=global_state)
