import os
import glob
import re
import time
from src.ui.menu import main_menu, recap_menu
from src.ui.character_sheet import (
    clear_screen, print_slow,
    render_character_sheet, render_world_lore_preview,
)
from src.ui.theme import STANDARD_PANEL_WIDTH, c, pad_right, panel, visible_len, wrap_lines, dm_speech
from src.services.data_manager import DataManager
from src.services.llm_service import LLMService
from src.models.character import Character, Stat, Zone, Condition
import json

ACTIVE_FILE = "data/active/campaign_active.json"
LOG_FILE = "data/active/campaign_log.txt"
BESTIARY_FILE = "data/config/bestiary.json"
ACTIVE_LORE_FILE = "data/active/world_lore.txt"
PREMADE_CHAR_DIR = "data/premade/characters"
PREMADE_LORE_DIR = "data/premade/lore"

# ─────────────────────────────────────────────────────────────
#  HARDCODED MATH TEMPLATES – Python is the ONLY source of truth
#  for hp, ac, stats. Never let the LLM touch these.
# ─────────────────────────────────────────────────────────────
HARDCODED_ARCHETYPES = {
    "fighter": {
        "hp": 20, "max_hp": 20, "ac": 16,
        "stats": {Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: -1},
        "inventory": ["Longsword", "Chainmail", "Healing Potion"],
        "abilities": [{"name": "Second Wind", "recharge_type": "short_rest", "max_uses": 1, "current_uses": 1}],
    },
    "mage": {
        "hp": 15, "max_hp": 15, "ac": 12,
        "stats": {Stat.PHYS: 0, Stat.MENT: 4, Stat.SOC: 0},
        "inventory": ["Mana Potion", "Arcane Staff"],
        "abilities": [{"name": "Spells", "recharge_type": "long_rest", "max_uses": 2, "current_uses": 2}],
    },
    "rogue": {
        "hp": 17, "max_hp": 17, "ac": 14,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1},
        "inventory": ["Healing Potion", "Smoke Bomb", "Twin Daggers"],
        "abilities": [{"name": "Quick Slash", "recharge_type": "short_rest", "max_uses": 2, "current_uses": 2}],
    },
    "cleric": {
        "hp": 18, "max_hp": 18, "ac": 18,
        "stats": {Stat.PHYS: 1, Stat.MENT: 3, Stat.SOC: 0},
        "inventory": ["Warhammer", "Plate", "Shield", "Holy Symbol"],
        "abilities": [{"name": "Pray", "recharge_type": "short_rest", "max_uses": 99, "current_uses": 99}],
    },
    "ranger": {
        "hp": 17, "max_hp": 17, "ac": 14,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 0},
        "inventory": ["Healing Potion", "Longbow"],
        "abilities": [{"name": "Aimed Shot", "recharge_type": "short_rest", "max_uses": 2, "current_uses": 2}],
    },
    "paladin": {
        "hp": 20, "max_hp": 20, "ac": 16,
        "stats": {Stat.PHYS: 2, Stat.MENT: 1, Stat.SOC: 1},
        "inventory": ["Healing Potion", "Holy Sword", "Shield"],
        "abilities": [
            {"name": "Smite", "recharge_type": "long_rest", "max_uses": 2, "current_uses": 2},
            {"name": "Lay on Hands", "recharge_type": "long_rest", "max_uses": 1, "current_uses": 1},
        ],
    },
}

HARDCODED_BESTIARY = {
    "goblin":  {"hp": 8,  "max_hp": 8,  "ac": 12, "stats": {Stat.PHYS: 1, Stat.MENT: -1, Stat.SOC: 0},  "inventory": ["Dirty Knife"]},
    "bandit":  {"hp": 12, "max_hp": 12, "ac": 11, "stats": {Stat.PHYS: 2, Stat.MENT: 0,  Stat.SOC: 1},  "inventory": ["Healing Potion", "Iron Sword"]},
    "skeleton":{"hp": 10, "max_hp": 10, "ac": 13, "stats": {Stat.PHYS: 1, Stat.MENT: -2, Stat.SOC: -2}, "inventory": ["Rusty Sword"]},
    "wolf":    {"hp": 11, "max_hp": 11, "ac": 13, "stats": {Stat.PHYS: 2, Stat.MENT: 1,  Stat.SOC: -2}, "inventory": []},
    "cultist": {"hp": 9,  "max_hp": 9,  "ac": 11, "stats": {Stat.PHYS: 0, Stat.MENT: 2,  Stat.SOC: 1},  "inventory": ["Dagger", "Strange Talisman"]},
}



# ─────────────────────────────────────────────────────────────
#  INTERNAL LOGIC HELPERS  (not rendering — stay in startup.py)
# ─────────────────────────────────────────────────────────────
def _load_cinematic_setting() -> bool:
    try:
        with open("data/config/settings.json", "r", encoding="utf-8") as f:
            return json.load(f).get("engine", {}).get("cinematic_print", True)
    except:
        return True

def _parse_trinkets(raw_trinkets) -> list:
    """Splits trinkets cleanly on commas or semicolons into distinct inventory items."""
    if not raw_trinkets:
        return []
    if isinstance(raw_trinkets, (list, tuple)):
        parts = []
        for entry in raw_trinkets:
            parts.extend(re.split(r"[,;]+", str(entry)))
    else:
        parts = re.split(r"[,;]+", str(raw_trinkets))
    return [p.strip() for p in parts if p and p.strip()]


def _load_archetype_math(archetype: str) -> dict:
    """Always returns safe, hardcoded math. First tries premade JSON, falls back to HARDCODED_ARCHETYPES."""
    json_path = f"{PREMADE_CHAR_DIR}/{archetype}.json"
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        converted = {}
        for k, v in raw.get("stats", {}).items():
            try:
                converted[Stat[k.upper()]] = v
            except KeyError:
                pass
        raw["stats"] = converted
        return raw
    return HARDCODED_ARCHETYPES.get(archetype, HARDCODED_ARCHETYPES["fighter"])





# ─────────────────────────────────────────────────────────────
#  PREMADE CHARACTER SELECTION (with Preview Loop)
# ─────────────────────────────────────────────────────────────
def _select_premade_character() -> tuple:
    """Returns (base_stats_dict, archetype_name) after user confirms a preview."""
    files = sorted(glob.glob(f"{PREMADE_CHAR_DIR}/*.json"))
    if not files:
        return None, "fighter"

    while True:
        clear_screen()
        class_lines = []
        for i, f in enumerate(files):
            arch_id = os.path.basename(f).replace(".json", "")
            m = _load_archetype_math(arch_id)
            ab_names = ", ".join(a.get("name", "?") for a in m.get("abilities", [])) or "Martial Mastery"
            stats_s = m.get("stats", {})
            best_stat = max(stats_s.items(), key=lambda kv: kv[1])[0].name if stats_s else "PHYS"
            class_lines.append(
                f"{c(f'[{i+1}]', 'gold', 'bold')} {pad_right(c(arch_id.capitalize(), 'cyan', 'bold'), 10)} "
                f"HP {c(str(m.get('hp', '?')), 'emerald')} | AC {c(str(m.get('ac', '?')), 'gold')} "
                f"| Focus: {best_stat} | Skill: {ab_names}"
            )
        class_lines.append(f"{c('[0]', 'slate')} Back")
        print()
        print(panel("💠 STEP 1/3 · HERO — CHOOSE CLASS", class_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))

        choice = input(f"  {c('Choose a class (number):', 'gold')} ").strip()
        if choice == "0":
            return None, "fighter"
        if not (choice.isascii() and choice.isdigit()) or not (1 <= int(choice) <= len(files)):
            continue

        selected_file = files[int(choice) - 1]
        archetype = os.path.basename(selected_file).replace(".json", "")

        with open(selected_file, "r", encoding="utf-8") as f:
            base_stats = json.load(f)

        math = _load_archetype_math(archetype)
        render_character_sheet(
            name="Your Hero",
            archetype=archetype,
            math=math,
            lore=base_stats.get("lore", ""),
        )
        print()
        print(f"   {c('[1]', 'emerald', 'bold')} Play as this class")
        print(f"   {c('[2]', 'slate', 'bold')} Back to class list")
        print()
        confirm = input(f"   {c('Choice:', 'gold')} ").strip()
        if confirm == "1":
            return base_stats, archetype
        # else loop back


# ─────────────────────────────────────────────────────────────
#  CUSTOM CHARACTER GENERATION (Hybrid Engine + Edit Loop)
# ─────────────────────────────────────────────────────────────
def _generate_custom_character(llm_service: LLMService) -> tuple:
    """Returns (base_stats_dict, archetype_name, narrative_profile) after user confirms."""
    clear_screen()
    bio_lines = [
        "Describe your character in a sentence or two.",
        c("e.g. \"A blind monk who lost his sight in the shadow wars.\"", "slate"),
        c("e.g. \"An arrogant noble who dabbles in forbidden magic.\"", "slate"),
    ]
    print()
    print(panel("✨ STEP 1/3 · HERO — CUSTOM BIO", bio_lines, width=STANDARD_PANEL_WIDTH, tone="violet"))
    bio = input(f"\n   {c('Your bio >', 'violet', 'bold')} ").strip()
    if not bio:
        bio = "A mysterious wanderer seeking purpose."

    edit_instructions = ""
    profile = None
    archetype = "fighter"

    while True:
        print(f"\n   {c('✦ Consulting the Fates...', 'cyan')}")
        profile = llm_service.generate_narrative_profile(bio, edit_instructions)
        archetype = str(profile.get("archetype_tag") or "fighter").lower().strip()

        # Fallback if archetype doesn't have a template
        if archetype not in HARDCODED_ARCHETYPES and not os.path.exists(f"{PREMADE_CHAR_DIR}/{archetype}.json"):
            archetype = "fighter"

        math = _load_archetype_math(archetype)
        trinkets = _parse_trinkets(profile.get("flavor_trinkets", ""))

        while True:
            render_character_sheet(
                name=profile.get("name", "Hero"),
                archetype=archetype,
                math=math,
                title=profile.get("dynamic_title", ""),
                lore=profile.get("lore", ""),
                stat_justification=profile.get("stat_justification", ""),
                flavor_trinkets=trinkets
            )
            print()
            print(f"   {c('✦ Starting Purse: 25g', 'emerald', 'bold')}")
            print()
            print(f"   {c('[1]', 'emerald', 'bold')} Accept & Continue")
            print(f"   {c('[2]', 'gold', 'bold')} Rename Hero")
            print(f"   {c('[3]', 'cyan', 'bold')} Reroll Narrative (same bio)")
            print(f"   {c('[4]', 'amber', 'bold')} Edit Instructions")
            print(f"   {c('[5]', 'slate', 'bold')} Cancel (choose premade)")
            print()
            action = input(f"   {c('Choice:', 'gold')} ").strip()

            if action == "1":
                # Merge: load base JSON, add narrative fields
                base_stats = _load_archetype_math(archetype).copy()
                base_stats["role"] = archetype.capitalize()
                base_stats["lore"] = profile.get("lore", "")
                base_stats["lore_raw"] = base_stats.get("lore", "")
                return base_stats, archetype, profile

            elif action == "2":
                while True:
                    new_name = input(f"\n   {c('New Hero Name >', 'gold', 'bold')} ").strip()
                    if new_name:
                        profile["name"] = new_name
                        break
                    print(f"   {c('⚠️ Name cannot be empty.', 'amber')}")
                continue

            elif action == "3":
                edit_instructions = ""  # Pure reroll, same bio
                break

            elif action == "4":
                clear_screen()
                edit_lines = [
                    "Tell the AI how to adjust the character.",
                    c("e.g. \"Make him use magic instead\" or \"Give her a tragic past\"", "slate"),
                ]
                print()
                print(panel("🛠️ REFINE CUSTOM CHARACTER", edit_lines, width=STANDARD_PANEL_WIDTH, tone="amber"))
                edit_instructions = input(f"\n   {c('Edit instructions >', 'amber', 'bold')} ").strip()
                break

            elif action == "5":
                return None, None, None  # Signal to fall back to premade


# ─────────────────────────────────────────────────────────────
#  WORLD LORE SELECTION (with Preview Loop)
# ─────────────────────────────────────────────────────────────
def _select_world_lore(llm_service: LLMService) -> str:
    """Returns the final world lore string after user confirms."""
    while True:
        clear_screen()
        mode_lines = [
            f"{c('[1]', 'violet', 'bold')} Choose a Preset World       {c('(4 handcrafted realms)', 'slate')}",
            f"{c('[2]', 'gold', 'bold')} Create a Custom World        {c('(AI Expands your concept)', 'slate')}",
        ]
        print()
        print(panel("🌍 STEP 2/3 · WORLD — LORE SELECTION", mode_lines, width=STANDARD_PANEL_WIDTH, tone="violet"))
        choice = input(f"  {c('Choice (1-2):', 'violet', 'bold')} ").strip()

        if choice == "1":
            world_lore = _select_premade_lore()
            if world_lore:
                return world_lore

        elif choice == "2":
            world_lore = _generate_custom_lore(llm_service)
            if world_lore:
                return world_lore


def _select_premade_lore() -> str:
    files = sorted(glob.glob(f"{PREMADE_LORE_DIR}/*.txt"))
    if not files:
        return ""

    while True:
        clear_screen()
        world_lines = []
        for i, f in enumerate(files):
            name = os.path.basename(f).replace(".txt", "").replace("_", " ").title()
            tagline = ""
            try:
                with open(f, "r", encoding="utf-8") as lf:
                    first_lines = [ln.strip() for ln in lf.read().splitlines() if ln.strip() and not ln.strip().startswith("#")]
                    if first_lines:
                        tagline = first_lines[0][:44] + ("..." if len(first_lines[0]) > 44 else "")
            except Exception:
                pass
            world_lines.append(f"{c(f'[{i+1}]', 'violet', 'bold')} {pad_right(c(name, 'white', 'bold'), 20)} {c(tagline, 'slate')}")
        world_lines.append(f"{c('[0]', 'slate')} Back")
        print()
        print(panel("🌍 STEP 2/3 · WORLD — PRESET WORLD", world_lines, width=STANDARD_PANEL_WIDTH, tone="violet"))
        choice = input(f"  {c('Choose world (number):', 'violet')} ").strip()
        if choice == "0":
            return ""
        if not (choice.isascii() and choice.isdigit()) or not (1 <= int(choice) <= len(files)):
            continue

        selected = files[int(choice) - 1]
        with open(selected, "r", encoding="utf-8") as f:
            lore_text = f.read().strip()

        render_world_lore_preview(lore_text)
        print()
        print(f"   {c('[1]', 'emerald', 'bold')} Use this world")
        print(f"   {c('[2]', 'slate', 'bold')} Back to world list")
        confirm = input(f"\n   {c('Choice:', 'violet')} ").strip()
        if confirm == "1":
            return lore_text


def _generate_custom_lore(llm_service: LLMService) -> str:
    clear_screen()
    concept_lines = [
        "Describe your world in a phrase or two.",
        c("e.g. \"A cyberpunk city built on the ruins of a Thai kingdom.\"", "slate"),
    ]
    print()
    print(panel("✨ STEP 2/3 · WORLD — CUSTOM WORLD", concept_lines, width=STANDARD_PANEL_WIDTH, tone="violet"))
    concept = input(f"\n   {c('Your concept >', 'violet', 'bold')} ").strip()
    if not concept:
        concept = "A dark fantasy world filled with ancient secrets."

    edit_instructions = ""

    while True:
        print(f"\n   {c('✦ The Worldbuilder is at work...', 'cyan')}")
        lore_text = llm_service.expand_world_lore(concept, edit_instructions)

        render_world_lore_preview(lore_text)
        print()
        print(f"   {c('[1]', 'emerald', 'bold')} Accept this world")
        print(f"   {c('[2]', 'cyan', 'bold')} Reroll (same concept)")
        print(f"   {c('[3]', 'amber', 'bold')} Refine (add instructions)")
        print(f"   {c('[4]', 'slate', 'bold')} Cancel (choose preset)")
        action = input(f"\n   {c('Choice:', 'violet')} ").strip()

        if action == "1":
            return lore_text
        elif action == "2":
            edit_instructions = ""
            continue
        elif action == "3":
            print(f"   {c('e.g. \"Make it more cyberpunk\" or \"Add Thai mythology\"', 'slate')}")
            edit_instructions = input(f"\n   {c('Refinement >', 'amber', 'bold')} ").strip()
            continue
        elif action == "4":
            return ""  # Signal to fall back


# ─────────────────────────────────────────────────────────────
#  NAME PROMPT
# ─────────────────────────────────────────────────────────────
def _get_character_name(suggested_name: str = "") -> str:
    clear_screen()
    name_lines = []
    if suggested_name:
        name_lines.append(f"Suggested Name: {c(suggested_name, 'gold', 'bold')}")
        name_lines.append(c("Press Enter to accept the suggestion, or type a new name.", "slate"))
    else:
        name_lines.append(c("Enter a name worthy of legend.", "slate"))
    print()
    print(panel("📝 STEP 1/3 · HERO — NAME YOUR HERO", name_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))
    while True:
        name = input(f"\n   {c('Hero Name >', 'gold', 'bold')} ").strip()
        if not name and suggested_name:
            return suggested_name
        if name:
            return name
        print(f"   {c('⚠️ Name cannot be empty.', 'amber')}")


# ─────────────────────────────────────────────────────────────
#  MAIN INITIALIZE NEW GAME
# ─────────────────────────────────────────────────────────────
def initialize_new_game(llm_service: LLMService) -> bool:
    # ── STEP 0: CLEAN UP OLD GENERATED QUESTS ─────────────────
    # Remove any generated quest files from previous playthroughs
    # so the board starts fresh. Protected files are preserved.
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
        char_choice = ""
        while char_choice not in ["1", "2"]:
            char_choice = input(f"  {c('Choice (1-2):', 'gold', 'bold')} ").strip()

        narrative_profile = {}
        is_custom = (char_choice == "2")
        if char_choice == "1":
            base_stats, archetype = _select_premade_character()
            if base_stats: break # Success
        else:
            base_stats, archetype, narrative_profile = _generate_custom_character(llm_service)
            if base_stats: break # Success

    # Ensure archetype math is always loaded from safe source
    math = _load_archetype_math(archetype)

    # ── STEP 2: NAME ──────────────────────────────────────────
    suggested_name = str(narrative_profile.get("name", "") or "").strip() if narrative_profile else ""
    if is_custom and suggested_name:
        player_name = suggested_name
    else:
        player_name = _get_character_name(suggested_name)

    # ── STEP 3: BUILD PLAYER CHARACTER (Hybrid Merge) ─────────
    # Math always comes from Python. Lore always comes from the profile or JSON.
    lore_str = narrative_profile.get("lore", base_stats.get("lore", ""))
    title_str = narrative_profile.get("dynamic_title", "")
    stat_just_str = narrative_profile.get("stat_justification", "")
    trinkets = _parse_trinkets(narrative_profile.get("flavor_trinkets", "") if narrative_profile else "")

    # Mechanical inventory from JSON + flavor trinkets appended
    full_inventory = list(math.get("inventory", []))
    full_inventory.extend(trinkets)

    converted_stats = {k: v for k, v in math.get("stats", {}).items()}

    # Parse abilities from the archetype JSON (e.g., Pray, Second Wind, Smite)
    from src.models.character import Ability, RechargeType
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
            flavor_trinkets=trinkets
        )
        print()
        print(f"   {c('✦ Your character is ready. Starting Purse: 25g', 'emerald', 'bold')}")
        input(f"   {c('[Press Enter to choose your world...]', 'gold')}")

    # ── STEP 5: WORLD LORE ────────────────────────────────────
    world_lore = _select_world_lore(llm_service)
    if not world_lore:
        # Absolute fallback
        try:
            with open(f"{PREMADE_LORE_DIR}/classic_fantasy.txt", "r", encoding="utf-8") as f:
                world_lore = f.read().strip()
        except:
            world_lore = "### Atmosphere & Setting\nA dark world of ancient ruin and forgotten gods.\n\n### Key Factions\nThe Empire and the Rebel Underground fight for the surface.\n\n### Magic & Technology\nMagic is rare and unstable; technology is crude iron.\n\n### Looming Threat\nA great darkness stirs beneath the earth."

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
    # Strip any stray 'enemy_type:...' lines the LLM leaks into prologue text
    prologue_lines = [l for l in prologue_text.splitlines() if not l.strip().lower().startswith("enemy_type")]
    prologue_text = "\n".join(prologue_lines).strip()

    # ── STEP 7: SAVE STATE (no enemy — enemies are injected by quest nodes) ──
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
    # Store prologue in global_state (pinned permanently) AND initial story_memory entry.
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
    input(f"  {c('[Press ENTER to step into the Adventurer\'s Guild]', 'emerald', 'bold')}")
    return True


# ─────────────────────────────────────────────────────────────
#  CONTINUE FLOW
# ─────────────────────────────────────────────────────────────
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
            input(f"  {c('[Press ENTER to resume]', 'emerald', 'bold')}")
        else:
            print("No saved story or log history found to recap.")
            time.sleep(2)

    return True


# ─────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────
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
            # Quick battle: just ensure there's a valid save, then return dev mode
            if not os.path.exists(ACTIVE_FILE):
                print("\n⚠️  No save file found for Quick Battle. Starting a new game first...")
                if initialize_new_game(llm):
                    return True, "quick_battle"
            else:
                return True, "quick_battle"
        elif choice == "exit":
            return False, "exit"
    return False, "exit"
