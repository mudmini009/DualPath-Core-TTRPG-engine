import os
import json
import glob
from src.ui.theme import c, panel, clear_screen as _clear_screen


def clear_screen():
    _clear_screen()


def draw_header(title: str, subtitle: str = ""):
    clear_screen()
    print()
    print(panel(title, [c("DualPath-Core TTRPG Engine", "slate")], width=58, tone="gold", subtitle=subtitle))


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
        qid = gs.get("current_quest_id") or ""
        loc = f" · Quest: {qid}" if qid and qid != "hub" else " · Guildhall"
        return c(
            f"{hero.get('name', 'Hero')} [{hero.get('role', '?')}] "
            f"{hero.get('hp', '?')}/{hero.get('max_hp', '?')} HP · {phase}{loc}",
            "cyan",
        )
    except Exception:
        return c("(Save unreadable)", "crimson")


def main_menu() -> str:
    clear_screen()
    save_summary = _load_save_preview()
    lines = [
        f"{c('[1]', 'gold', 'bold')} Start New Campaign   {c('(Hero -> World -> Prologue -> Guild)', 'slate')}",
        f"{c('[2]', 'gold', 'bold')} Continue Campaign    {save_summary}",
        f"{c('[3]', 'gold', 'bold')} Quick Battle         {c('(Skip straight into combat sandbox)', 'slate')}",
        f"{c('[4]', 'gold', 'bold')} Exit",
    ]
    print()
    print(panel("🏰 MAIN MENU", lines, width=68, tone="gold"))

    while True:
        choice = input(f"  {c('Select an option (1-4):', 'gold')} ").strip()
        if choice == '1': return 'new'
        if choice == '2': return 'continue'
        if choice == '3': return 'quick_battle'
        if choice == '4': return 'exit'
        print(f"  {c('⚠️ Invalid choice. Enter 1, 2, 3, or 4.', 'amber')}")
    return 'exit'


def recap_menu() -> bool:
    save_summary = _load_save_preview()
    lines = [
        f"Active Save: {save_summary}",
        "Would you like the Dungeon Master to summarize your journey so far?",
    ]
    print()
    print(panel("📜 CONTINUE JOURNEY", lines, width=68, tone="cyan"))

    while True:
        choice = input(f"  {c('Generate Recap? (Y/N):', 'cyan')} ").strip().lower()
        if choice in ['y', 'yes', '1']: return True
        if choice in ['n', 'no', '0']: return False
        print(f"  {c('⚠️ Please enter Y or N.', 'amber')}")
    return False

def character_creation_menu() -> tuple[str, str]:
    draw_header("CHARACTER CREATION")
    print("1. Select Pre-Made Class (Fast)")
    print("2. Write Custom Biography (AI Extracts Stats)")
    print("-" * 50)
    
    char_type = ""
    while True:
        choice = input("Select an option (1-2): ").strip()
        if choice == '1':
            char_type = 'premade'
            break
        if choice == '2':
            char_type = 'custom'
            break
        print("Invalid choice. Try again.")
        
    if char_type == 'premade':
        print("\nAvailable Pre-Made Templates:")
        files = glob.glob("data/premade/characters/*.json")
        for i, f in enumerate(files):
            basename = os.path.basename(f).replace('.json', '')
            print(f"{i+1}. {basename.capitalize()}")
        
        while True:
            choice = input(f"Choose your class (1-{len(files)}): ").strip()
            if choice.isdigit() and 1 <= int(choice) <= len(files):
                selected_file = files[int(choice)-1]
                return ('premade', selected_file)
            print("Invalid choice. Try again.")
    else:
        print("\nDescribe your character (e.g., 'A frail but brilliant wizard looking for ancient knowledge').")
        bio = input("Bio: ").strip()
        return ('custom', bio)
    return ('premade', 'fighter')

def world_lore_menu() -> tuple[str, str]:
    draw_header("WORLD LORE")
    print("1. Use Default World Lore")
    print("2. Create Custom World Concept (AI Expands)")
    print("-" * 50)
    
    while True:
        choice = input("Select an option (1-2): ").strip()
        if choice == '1':
            print("\nAvailable Lore Templates:")
            files = glob.glob("data/premade/lore/*.txt")
            if not files:
                print("No lore templates found. Returning to default.")
                return ('default', "")
            for i, f in enumerate(files):
                basename = os.path.basename(f).replace('.txt', '').replace('_', ' ')
                print(f"{i+1}. {basename.title()}")
            
            while True:
                subchoice = input(f"Choose lore (1-{len(files)}): ").strip()
                if subchoice.isdigit() and 1 <= int(subchoice) <= len(files):
                    selected_file = files[int(subchoice)-1]
                    return ('file', selected_file)
                print("Invalid choice. Try again.")
                
        if choice == '2':
            print("\nEnter a short concept (e.g., 'A grimdark floating city ruled by vampires').")
            concept = input("Concept: ").strip()
            return ('custom', concept)
        print("Invalid choice. Try again.")
    return ('default', "")

def get_character_name() -> str:
    draw_header("NAME YOUR HERO")
    while True:
        name = input("Enter character name: ").strip()
        if name:
             return name
        print("Name cannot be empty.")
    return "Hero"
