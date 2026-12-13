import os
import json
import glob
from src.ui.theme import STANDARD_PANEL_WIDTH, c, panel, clear_screen as _clear_screen


def clear_screen():
    _clear_screen()


def draw_header(title: str, subtitle: str = ""):
    clear_screen()
    print()
    print(panel(title, [c("DualPath-Core TTRPG Engine", "slate")], width=STANDARD_PANEL_WIDTH, tone="gold", subtitle=subtitle))


def _load_save_preview(save_path: str = "data/active/campaign_active.json") -> str:
    """Returns a concise one-line status preview of the active save, if any."""
    if not os.path.exists(save_path):
        return c("(No save file found)", "slate")
    try:
        with open(save_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        party = data.get("party") or []
        if not party:
            return c("(Save empty / corrupted)", "amber")
        hero = party[0]
        gs = data.get("global_state") or {}
        phase = str(gs.get("current_phase") or "HUB").upper()
        qid = str(gs.get("current_quest_id") or "")
        loc_name = "Guildhall"
        if qid and qid != "hub":
            loc_name = qid
            try:
                from src.logic.campaign_arcs import CAMPAIGN_CHAPTERS
                from src.services.quest_loader import QuestLoader
                ch = next((c_item for c_item in CAMPAIGN_CHAPTERS if (c_item.get("quest_id") or c_item.get("id")) == qid), None)
                if ch:
                    loc_name = ch["name"]
                else:
                    qd = QuestLoader.load_quest(qid)
                    if qd and qd.get("name"):
                        loc_name = qd["name"]
            except Exception:
                pass
            if len(loc_name) > 9:
                loc_name = loc_name[:8] + "…"
        loc = f" · {loc_name}"
        hero_name = str(hero.get("name", "Hero") or "Hero")
        if len(hero_name) > 10:
            hero_name = hero_name[:9] + "…"
        return c(
            f"{hero_name} [Lv.{hero.get('level', 1)} {hero.get('role', '?')}] "
            f"{hero.get('hp', '?')}/{hero.get('max_hp', '?')}HP · {hero.get('gold', 0)}g · {phase}{loc}",
            "cyan",
        )
    except Exception:
        return c("(Save unreadable)", "crimson")


def main_menu() -> str:
    clear_screen()
    save_summary = _load_save_preview()
    has_save = os.path.exists("data/active/campaign_active.json")
    lines = [
        f"{c('[1]', 'gold', 'bold')} Start New Campaign   {c('(Hero -> World -> Prologue -> Guild)', 'slate')}",
        f"{c('[2]', 'gold', 'bold')} Continue Campaign    {'' if has_save else save_summary}",
    ]
    if has_save:
        lines.append(f"  {c('↳', 'slate')} {save_summary}")
    lines.extend([
        f"{c('[3]', 'gold', 'bold')} Quick Battle         {c('(Skip straight into combat sandbox)', 'slate')}",
        f"{c('[4]', 'gold', 'bold')} Exit",
        "---",
        c("💬 Tip: Type naturally during play — shortcuts, combos & stunts work!", "cyan"),
    ])
    print()
    print(panel("🏰 MAIN MENU", lines, width=STANDARD_PANEL_WIDTH, tone="gold"))

    while True:
        choice = input(f"  {c('Select an option (1-4):', 'gold')} ").strip()
        if choice == '1':
            if has_save:
                confirm = input(f"  {c('Overwrite current save? (Backup kept) [y/N]:', 'amber')} ").strip().lower()
                if confirm not in ("y", "yes"):
                    print(f"  {c('↩️  Kept existing save. Choose 2 to Continue, or 1 then y.', 'slate')}")
                    continue
            return 'new'
        if choice == '2': return 'continue'
        if choice == '3': return 'quick_battle'
        if choice == '4': return 'exit'
        print(f"  {c('⚠️ Invalid choice. Enter 1, 2, 3, or 4.', 'amber')}")
    return 'exit'


def recap_menu() -> bool:
    save_summary = _load_save_preview()
    lines = [
        f"Active Save:",
        f"  {save_summary}",
        "Would you like the Dungeon Master to summarize your journey so far?",
    ]
    print()
    print(panel("📜 CONTINUE JOURNEY", lines, width=STANDARD_PANEL_WIDTH, tone="cyan"))

    while True:
        choice = input(f"  {c('Generate Recap? (Y/N):', 'cyan')} ").strip().lower()
        if choice in ['y', 'yes', '1']: return True
        if choice in ['n', 'no', '0']: return False
        print(f"  {c('⚠️ Please enter Y or N.', 'amber')}")
    return False

def character_creation_menu() -> tuple[str, str]:
    draw_header("CHARACTER CREATION")
    print(f"  {c('[1]', 'gold', 'bold')} Select Pre-Made Class (Fast)")
    print(f"  {c('[2]', 'violet', 'bold')} Write Custom Biography (AI Extracts Stats)")
    print(c("  " + "─" * 50, "gold"))
    
    char_type = ""
    while True:
        choice = input(f"  {c('Select an option (1-2):', 'gold')} ").strip()
        if choice == '1':
            char_type = 'premade'
            break
        if choice == '2':
            char_type = 'custom'
            break
        print(f"  {c('⚠️ Invalid choice. Try again.', 'amber')}")
        
    if char_type == 'premade':
        print(f"\n  {c('Available Pre-Made Templates:', 'cyan', 'bold')}")
        files = glob.glob("data/premade/characters/*.json")
        for i, f in enumerate(files):
            basename = os.path.basename(f).replace('.json', '')
            print(f"  {c(f'[{i+1}]', 'gold', 'bold')} {basename.capitalize()}")
        
        while True:
            choice = input(f"  {c(f'Choose your class (1-{len(files)}):', 'gold')} ").strip()
            if choice.isascii() and choice.isdigit() and 1 <= int(choice) <= len(files):
                selected_file = files[int(choice)-1]
                return ('premade', selected_file)
            print(f"  {c('⚠️ Invalid choice. Try again.', 'amber')}")
    else:
        print(f"\n  {c('Describe your character', 'violet', 'bold')} {c('(e.g., A frail but brilliant wizard looking for ancient knowledge)', 'slate')}.")
        bio = input(f"  {c('Bio:', 'violet')} ").strip()
        return ('custom', bio)
    return ('premade', 'fighter')

def world_lore_menu() -> tuple[str, str]:
    draw_header("WORLD LORE")
    print(f"  {c('[1]', 'violet', 'bold')} Use Default World Lore")
    print(f"  {c('[2]', 'gold', 'bold')} Create Custom World Concept (AI Expands)")
    print(c("  " + "─" * 50, "violet"))
    
    while True:
        choice = input(f"  {c('Select an option (1-2):', 'violet')} ").strip()
        if choice == '1':
            print(f"\n  {c('Available Lore Templates:', 'violet', 'bold')}")
            files = glob.glob("data/premade/lore/*.txt")
            if not files:
                print(f"  {c('No lore templates found. Returning to default.', 'amber')}")
                return ('default', "")
            for i, f in enumerate(files):
                basename = os.path.basename(f).replace('.txt', '').replace('_', ' ')
                print(f"  {c(f'[{i+1}]', 'violet', 'bold')} {basename.title()}")
            
            while True:
                subchoice = input(f"  {c(f'Choose lore (1-{len(files)}):', 'violet')} ").strip()
                if subchoice.isascii() and subchoice.isdigit() and 1 <= int(subchoice) <= len(files):
                    selected_file = files[int(subchoice)-1]
                    return ('file', selected_file)
                print(f"  {c('⚠️ Invalid choice. Try again.', 'amber')}")
                
        if choice == '2':
            print(f"\n  {c('Enter a short concept', 'violet', 'bold')} {c('(e.g., A grimdark floating city ruled by vampires)', 'slate')}.")
            concept = input(f"  {c('Concept:', 'violet')} ").strip()
            return ('custom', concept)
        print(f"  {c('⚠️ Invalid choice. Try again.', 'amber')}")
    return ('default', "")

def get_character_name() -> str:
    draw_header("NAME YOUR HERO")
    while True:
        name = input(f"  {c('Enter character name:', 'gold')} ").strip()
        if name:
             return name
        print(f"  {c('⚠️ Name cannot be empty.', 'amber')}")
    return "Hero"
