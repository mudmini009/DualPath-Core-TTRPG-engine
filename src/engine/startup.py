"""Pre-game startup orchestrator (New Campaign, Continue Campaign, Quick Battle)."""
import json
import os
import time
from src.engine.archetypes import (
    HARDCODED_ARCHETYPES,
    HARDCODED_BESTIARY,
    PREMADE_CHAR_DIR,
    _load_archetype_math,
    _parse_trinkets,
)
from src.engine.character_wizard import (
    _generate_custom_character,
    _get_character_name,
    _select_premade_character,
)
from src.engine.world_wizard import (
    PREMADE_LORE_DIR,
    _generate_custom_lore,
    _select_premade_lore,
    _select_world_lore,
)
from src.models.character import Ability, Character, Condition, RechargeType, Stat, Zone
from src.services.data_manager import DataManager
from src.services.llm_service import LLMService
from src.ui.character_sheet import (
    clear_screen,
    print_slow,
    render_character_sheet,
    render_world_lore_preview,
)
from src.ui.menu import main_menu, recap_menu
from src.ui.nl_choice import match_numbered_choice
from src.ui.theme import STANDARD_PANEL_WIDTH, c, dm_speech, pad_right, panel, visible_len, wrap_lines

ACTIVE_FILE = "data/active/campaign_active.json"
LOG_FILE = "data/active/campaign_log.txt"
BESTIARY_FILE = "data/config/bestiary.json"
ACTIVE_LORE_FILE = "data/active/world_lore.txt"


def _load_cinematic_setting() -> bool:
    try:
        with open("data/config/settings.json", "r", encoding="utf-8") as f:
            return json.load(f).get("engine", {}).get("cinematic_print", True)
    except Exception:
        return True


_RESERVED_STARTING_TITLES = {"champion of the guild", "guild champion"}


def _backup_active_campaign() -> None:
    """Snapshots existing active save and campaign log before starting a New Campaign."""
    import shutil
    backup_dir = os.path.join("data", "active", "backup_latest")
    files_to_copy = [(ACTIVE_FILE, "campaign_active.json"), (LOG_FILE, "campaign_log.txt"), (ACTIVE_LORE_FILE, "world_lore.txt")]
    copied_any = False
    for src_path, dst_name in files_to_copy:
        if os.path.exists(src_path) and os.path.getsize(src_path) > 0:
            if not copied_any:
                os.makedirs(backup_dir, exist_ok=True)
                copied_any = True
            try:
                shutil.copy2(src_path, os.path.join(backup_dir, dst_name))
            except Exception:
                pass


def initialize_new_game(llm_service: LLMService) -> bool:
    # ── STEP 0: CLEAN UP OLD GENERATED QUESTS & SNAPSHOT EXISTING SAVE ──
    _backup_active_campaign()
    _KEEP_QUESTS = {"sample_dungeon.json", "crypt_of_embers.json", "hub.json", "_fallback_template.json"}
    quest_dir = "data/quests"
    if os.path.exists(quest_dir):
        for fname in os.listdir(quest_dir):
            if fname.endswith(".json") and fname not in _KEEP_QUESTS and not fname.startswith("_"):
                try:
                    os.remove(os.path.join(quest_dir, fname))
                except Exception:
                    pass

    # ── STEP 1: CHARACTER CREATION ────────────────────────────
    while True:
        clear_screen()
        cc_lines = [
            f"{c('[1]', 'gold', 'bold')} Choose a Premade Class        {c('(Balanced starter archetypes)', 'slate')}",
            f"{c('[2]', 'violet', 'bold')} Describe a Custom Character   {c('(AI Crafts Your Destiny)', 'slate')}",
        ]
        print()
        print(panel("💠 STEP 1/3 · HERO — CREATION MODE", cc_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))
        cc_mode_opts = [
            {"id": "1", "name": "Premade Class", "aliases": ["premade", "preset", "fast", "standard", "existing"]},
            {"id": "2", "name": "Custom Character", "aliases": ["custom", "describe", "bio", "create", "own", "ai"]},
        ]
        char_choice = ""
        while char_choice not in ["1", "2"]:
            raw_cc = input(f"  {c('Premade class or custom bio? (1-2 or name) >', 'gold', 'bold')} ").strip()
            m_cc = match_numbered_choice(raw_cc, cc_mode_opts, label_fn=lambda x: x["name"], extra_fn=lambda x: x["aliases"])
            if m_cc["status"] == "match":
                char_choice = cc_mode_opts[m_cc["index"]]["id"]
            else:
                print(f"  {c('⚠️ Say premade (1) or custom (2).', 'amber')}")

        narrative_profile = {}
        is_custom = char_choice == "2"
        if char_choice == "1":
            base_stats, archetype = _select_premade_character()
            if base_stats:
                break
        else:
            base_stats, archetype, narrative_profile = _generate_custom_character(llm_service)
            if base_stats:
                break

    math = _load_archetype_math(archetype)

    # ── STEP 2: NAME ──────────────────────────────────────────
    suggested_name = str(narrative_profile.get("name", "") or "").strip() if narrative_profile else ""
    if is_custom and suggested_name:
        player_name = suggested_name
    else:
        player_name = _get_character_name(suggested_name)

    # ── STEP 3: BUILD PLAYER CHARACTER (Hybrid Merge) ─────────
    lore_str = narrative_profile.get("lore", base_stats.get("lore", ""))
    raw_title = str(narrative_profile.get("dynamic_title", "") or "").strip()
    title_str = "" if raw_title.lower() in _RESERVED_STARTING_TITLES else raw_title
    stat_just_str = narrative_profile.get("stat_justification", "")
    trinkets = _parse_trinkets(narrative_profile.get("flavor_trinkets", "") if narrative_profile else "")

    full_inventory = list(math.get("inventory", []))
    full_inventory.extend(trinkets)

    converted_stats = {k: v for k, v in math.get("stats", {}).items()}

    parsed_abilities = []
    for a_data in math.get("abilities", []):
        try:
            rt = RechargeType(a_data.get("recharge_type", "short_rest"))
        except ValueError:
            rt = RechargeType.SHORT_REST
        parsed_abilities.append(Ability(
            name=a_data.get("name", "Unknown"),
            recharge_type=rt,
            max_uses=a_data.get("max_uses", 1),
            current_uses=a_data.get("current_uses", 1),
        ))

    player = Character(
        id="player1",
        name=player_name,
        role=archetype.capitalize(),
        hp=math.get("hp", 20),
        max_hp=math.get("max_hp", 20),
        ac=math.get("ac", 10),
        stats=converted_stats,
        zone=Zone.NEAR,
        inventory=full_inventory,
        condition=Condition.NORMAL,
        abilities=parsed_abilities,
        level=1,
        xp=0,
        gold=25,
        attack_bonus=0,
        spell_bonus=0,
        lore=lore_str,
        title=title_str,
        stat_justification=stat_just_str,
    )

    # ── STEP 4: FINAL CHARACTER SHEET CONFIRMATION (Premade / fallback only) ──
    if is_custom and suggested_name:
        print(f"\n   {c(f'✦ {player.name} is ready! Starting Purse: 25g', 'emerald', 'bold')}")
    else:
        render_character_sheet(
            name=player.name,
            archetype=archetype,
            math=math,
            title=title_str,
            lore=lore_str,
            stat_justification=stat_just_str,
            flavor_trinkets=trinkets,
        )
        print()
        print(f"   {c('✦ Your character is ready. Starting Purse: 25g', 'emerald', 'bold')}")
        input(f"   {c('[Press Enter to choose your world...]', 'gold')}")

    # ── STEP 5: WORLD LORE ────────────────────────────────────
    world_lore = _select_world_lore(llm_service)
    if not world_lore:
        try:
            with open(f"{PREMADE_LORE_DIR}/classic_fantasy.txt", "r", encoding="utf-8") as f:
                world_lore = f.read().strip()
        except Exception:
            world_lore = (
                "### Atmosphere & Setting\nA dark world of ancient ruin and forgotten gods.\n\n"
                "### Key Factions\nThe Empire and the Rebel Underground fight for the surface.\n\n"
                "### Magic & Technology\nMagic is rare and unstable; technology is crude iron.\n\n"
                "### Looming Threat\nA great darkness stirs beneath the earth."
            )

    with open(ACTIVE_LORE_FILE, "w", encoding="utf-8") as f:
        f.write(world_lore)

    # ── STEP 6: PROLOGUE GENERATION ───────────────────────────
    clear_screen()
    print()
    print(panel(
        "📜 STEP 3/3 · PROLOGUE — WEAVING YOUR ARRIVAL",
        [c("The Dungeon Master is setting the stage for your arrival...", "amber")],
        width=STANDARD_PANEL_WIDTH,
        tone="gold",
    ))
    toon_char = f"Name: {player.name}\nClass: {player.role}\nTitle: {title_str}\nBackground: {lore_str or 'A brave adventurer.'}\nStats: {player.stats}"
    prologue_data = llm_service.generate_prologue(toon_char, world_lore)

    prologue_text = prologue_data.get("prologue", "The city stretches before you, full of danger and promise. The Adventurer's Guild awaits.")
    for placeholder in ["[Character Name]", "[character name]", "[Name]", "[name]", "[PLAYER]"]:
        prologue_text = prologue_text.replace(placeholder, player.name)
    prologue_lines = [l for l in prologue_text.splitlines() if not l.strip().lower().startswith("enemy_type")]
    prologue_text = "\n".join(prologue_lines).strip()

    # ── STEP 7: SAVE STATE ──
    from collections import deque
    dm = DataManager(ACTIVE_FILE)
    loaded_settings = dm.load_settings()
    max_story = loaded_settings.get("memory", {}).get("max_story_events", 30)
    hub_global_state = {
        "time": {"day": 1, "hour": 8, "phase": "Morning"},
        "turn_counter": 0,
        "is_in_combat": False,
        "current_phase": "HUB",
        "current_quest_id": "hub",
        "current_node_id": "hub_main",
        "prologue_summary": prologue_text,
    }
    DataManager.clear_log()
    bootstrap_memory = deque([f"[PROLOGUE] {prologue_text}"], maxlen=max_story)
    DataManager.append_to_log("[PROLOGUE]")
    DataManager.append_to_log(prologue_text.replace('\\n', '\n'))
    DataManager.append_to_log("[END PROLOGUE]\n")
    dm.save_game(party=[player], enemies=[], combat_memory=None, story_memory=bootstrap_memory, global_state=hub_global_state, clear_quest_states=True)

    # ── STEP 8: NARRATE THE PROLOGUE ─────────────────────────
    cinematic = _load_cinematic_setting()
    clear_screen()
    formatted_prologue = prologue_text.replace('\\n', '\n')
    outer_w = STANDARD_PANEL_WIDTH + 2
    p_prefix = "  ╔═ 📜 STEP 3/3 · PROLOGUE — THE JOURNEY BEGINS "
    p_fill = max(4, outer_w - visible_len(p_prefix))
    print()
    print(c(p_prefix, "gold", "bold") + c("═" * p_fill, "gold"))
    if cinematic:
        wrapped_p = "\n".join(c("  ║ ", "gold") + c(ln, "white") for ln in wrap_lines(formatted_prologue, width=outer_w - 6))
        print_slow(wrapped_p, delay=0.005, cinematic=True)
    else:
        for ln in wrap_lines(formatted_prologue, width=outer_w - 6):
            print(c("  ║ ", "gold") + c(ln, "white"))
    print(c("  ╚" + "═" * (outer_w - 3), "gold"))
    print()
    enter_prompt = "Press Enter when you're ready to step into the Guildhall >"
    input(f"  {c(enter_prompt, 'emerald', 'bold')} ")
    return True


def run_continue_flow(llm_service: LLMService) -> bool:
    if not os.path.exists(ACTIVE_FILE):
        print("No active save found! Returning to main menu.")
        time.sleep(2)
        return False

    dm = DataManager(ACTIVE_FILE)
    party, _, _, story_memory, global_state = dm.load_game()
    if not party:
        print("Save file is missing or corrupted — cannot continue. Please start a New Game.")
        time.sleep(2)
        return False

    do_recap = recap_menu()
    if do_recap:
        logs = []
        try:
            with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
                logs = f.readlines()
        except FileNotFoundError:
            pass
        has_story = bool(story_memory or global_state.get("prologue_summary"))

        if has_story or logs:
            print(f"\n  {c('✦ Generating adventure recap...', 'cyan')}")
            recap_text = llm_service.generate_recap(
                logs, story_memory=story_memory, global_state=global_state
            )
            clear_screen()
            if cinematic := _load_cinematic_setting():
                outer_w = STANDARD_PANEL_WIDTH + 2
                r_prefix = "  ╔═ 📜 PREVIOUSLY ON YOUR ADVENTURE "
                r_fill = max(4, outer_w - visible_len(r_prefix))
                print()
                print(c(r_prefix, "gold", "bold") + c("═" * r_fill, "gold"))
                wrapped_r = "\n".join(c("  ║ ", "gold") + c(ln, "white") for ln in wrap_lines(recap_text, width=outer_w - 6))
                print_slow(wrapped_r, delay=0.005, cinematic=True)
                print(c("  ╚" + "═" * (outer_w - 3), "gold"))
                print()
            else:
                dm_speech(recap_text, label="PREVIOUSLY ON YOUR ADVENTURE")
            input(f"  {c('Press Enter to resume your adventure >', 'emerald', 'bold')} ")
        else:
            print("No saved story or log history found to recap.")
            time.sleep(2)

    return True


def run_startup() -> tuple:
    """
    Main entry point for the pre-game flow.
    Returns: (ready: bool, mode: str)
      mode can be: 'hub' | 'continue' | 'quick_battle'
    """
    try:
        llm = LLMService()
    except Exception as e:
        print(f"Error loading LLM: {e}")
        return False, "exit"

    while True:
        choice = main_menu()
        if choice == "new":
            if initialize_new_game(llm):
                return True, "hub"
        elif choice == "continue":
            if run_continue_flow(llm):
                return True, "continue"
        elif choice == "quick_battle":
            if not os.path.exists(ACTIVE_FILE):
                print("\n⚠️  No save file found for Quick Battle. Starting a new game first...")
                if initialize_new_game(llm):
                    return True, "quick_battle"
            else:
                return True, "quick_battle"
        elif choice == "exit":
            return False, "exit"
    return False, "exit"
