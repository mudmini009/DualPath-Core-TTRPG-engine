"""Interactive Premade & Custom Character Creation and Naming wizards."""
import glob
import json
import os
import sys
from src.engine.archetypes import (
    HARDCODED_ARCHETYPES,
    PREMADE_CHAR_DIR,
    _load_archetype_math,
    _parse_trinkets,
)
from src.services.llm_service import LLMService
from src.ui.character_sheet import clear_screen as _default_clear_screen
from src.ui.character_sheet import render_character_sheet as _default_render_sheet
from src.ui.nl_choice import match_numbered_choice, parse_yes_no
from src.ui.theme import STANDARD_PANEL_WIDTH, c, pad_right, panel


def _startup_attr(name: str, default):
    mod = sys.modules.get("src.engine.startup")
    return getattr(mod, name, default) if mod else default


def _select_premade_character() -> tuple:
    """Returns (base_stats_dict, archetype_name) after user confirms a preview."""
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
    render_character_sheet = _startup_attr("render_character_sheet", _default_render_sheet)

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
                f"| {best_stat} | {ab_names}"
            )
        class_lines.append(f"{c('[0]', 'slate')} Back")
        print()
        print(panel("💠 STEP 1/3 · HERO — CHOOSE CLASS", class_lines, width=STANDARD_PANEL_WIDTH, tone="gold"))

        class_opts = [
            {"file": f, "name": os.path.basename(f).replace(".json", "").capitalize()}
            for f in files
        ]
        choice = input(f"  {c('Which class calls to you? (name, #1-' + str(len(files)) + ', or back) >', 'gold')} ").strip()
        m_cls = match_numbered_choice(choice, class_opts, label_fn=lambda x: x["name"])
        if m_cls["status"] == "cancel":
            return None, "fighter"
        if m_cls["status"] != "match":
            print(f"  {c('⚠️ Say a class name (like Fighter or Rogue), #1-' + str(len(files)) + ', or back.', 'amber')}")
            continue

        selected_file = class_opts[m_cls["index"]]["file"]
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
        confirm = input(f"   {c('Take this hero into the realm? (yes / pick another) >', 'gold')} ").strip()
        if parse_yes_no(confirm, default=False):
            return base_stats, archetype


def _generate_custom_character(llm_service: LLMService) -> tuple:
    """Returns (base_stats_dict, archetype_name, narrative_profile) after user confirms."""
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
    render_character_sheet = _startup_attr("render_character_sheet", _default_render_sheet)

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
                flavor_trinkets=trinkets,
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
            custom_opts = [
                {"id": "1", "name": "Accept & Continue", "aliases": ["accept", "continue", "yes", "ok", "play", "keep"]},
                {"id": "2", "name": "Rename Hero", "aliases": ["rename", "name", "change name"]},
                {"id": "3", "name": "Reroll Narrative", "aliases": ["reroll", "retry", "again", "regenerate"]},
                {"id": "4", "name": "Edit Instructions", "aliases": ["edit", "refine", "adjust", "modify", "tweak"]},
                {"id": "5", "name": "Cancel", "aliases": ["cancel", "back", "premade", "quit"]},
            ]
            raw_act = input(f"   {c('Next step (accept, rename, reroll, edit, cancel, or 1-5) >', 'gold')} ").strip()
            m_act = match_numbered_choice(raw_act, custom_opts, label_fn=lambda x: x["name"], extra_fn=lambda x: x["aliases"])
            action = custom_opts[m_act["index"]]["id"] if m_act["status"] == "match" else ""

            if action == "1":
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
            else:
                print(f"   {c('⚠️ Say accept, rename, reroll, edit, cancel, or 1-5.', 'amber')}")


def _get_character_name(suggested_name: str = "") -> str:
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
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
