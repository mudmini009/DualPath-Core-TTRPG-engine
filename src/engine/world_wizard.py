"""Interactive Preset & Custom World Lore selection wizards."""
import glob
import os
import sys
from src.services.llm_service import LLMService
from src.ui.character_sheet import clear_screen as _default_clear_screen
from src.ui.character_sheet import render_world_lore_preview as _default_render_lore
from src.ui.theme import STANDARD_PANEL_WIDTH, c, pad_right, panel

PREMADE_LORE_DIR = "data/premade/lore"


def _startup_attr(name: str, default):
    mod = sys.modules.get("src.engine.startup")
    return getattr(mod, name, default) if mod else default


def _select_world_lore(llm_service: LLMService) -> str:
    """Returns the final world lore string after user confirms."""
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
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
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
    render_world_lore_preview = _startup_attr("render_world_lore_preview", _default_render_lore)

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
                        tagline = first_lines[0][:36] + ("..." if len(first_lines[0]) > 36 else "")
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
    clear_screen = _startup_attr("clear_screen", _default_clear_screen)
    render_world_lore_preview = _startup_attr("render_world_lore_preview", _default_render_lore)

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
            refine_example = 'e.g. "Make it more cyberpunk" or "Add Thai mythology"'
            print(f"   {c(refine_example, 'slate')}")
            edit_instructions = input(f"\n   {c('Refinement >', 'amber', 'bold')} ").strip()
            continue
        elif action == "4":
            return ""  # Signal to fall back
