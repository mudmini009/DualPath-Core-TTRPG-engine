import os
import json
import glob
from src.ui.nl_choice import match_numbered_choice, parse_yes_no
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

    menu_opts = [
        {"id": "new", "name": "Start New Campaign", "aliases": ["new", "new game", "new campaign", "start over", "fresh"]},
        {"id": "continue", "name": "Continue Campaign", "aliases": ["continue", "resume", "load", "keep playing"]},
        {"id": "quick_battle", "name": "Quick Battle Arena", "aliases": ["quick", "quick battle", "arena", "skirmish", "fight", "battle"]},
        {"id": "exit", "name": "Exit", "aliases": ["exit", "quit", "leave", "bye"]},
    ]
    while True:
        choice = input(f"  {c('Choose your path (1-4 or name) >', 'gold')} ").strip()
        m = match_numbered_choice(
            choice, menu_opts,
            label_fn=lambda x: x["name"],
            extra_fn=lambda x: x["aliases"],
        )
        if m["status"] == "match":
            picked = menu_opts[m["index"]]["id"]
            if picked == "new" and has_save:
                confirm = input(f"  {c('Start fresh & overwrite your current save? (Backup kept — yes / back) >', 'amber')} ").strip()
                if not parse_yes_no(confirm, default=False):
                    print(f"  {c('↩️  Kept existing save. Say Continue or 2 to resume.', 'slate')}")
                    continue
            return picked
        print(f"  {c('⚠️ Choose Start New, Continue, Quick Battle, or Exit (1–4).', 'amber')}")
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
        choice = input(f"  {c('Hear a DM recap of your tale so far? (yes / skip) >', 'cyan')} ").strip()
        parsed = parse_yes_no(choice, default=False)
        if parsed is not None:
            return parsed
        print(f"  {c('⚠️ Say yes to hear the recap, or skip/no to jump straight in.', 'amber')}")
    return False

def character_creation_menu() -> tuple[str, str]:
    draw_header("CHARACTER CREATION")
    print(f"  {c('[1]', 'gold', 'bold')} Select Pre-Made Class (Fast)")
    print(f"  {c('[2]', 'violet', 'bold')} Write Custom Biography (AI Extracts Stats)")
    print(c("  " + "─" * 50, "gold"))
    
    cc_opts = [
        {"id": "premade", "name": "Select Pre-Made Class", "aliases": ["premade", "pre-made", "preset", "fast", "pick"]},
        {"id": "custom", "name": "Write Custom Biography", "aliases": ["custom", "bio", "write", "describe", "ai"]},
    ]
    char_type = ""
    while True:
        choice = input(f"  {c('Premade class or custom bio? (1-2 or name) >', 'gold')} ").strip()
        m = match_numbered_choice(choice, cc_opts, label_fn=lambda x: x["name"], extra_fn=lambda x: x["aliases"])
        if m["status"] == "match":
            char_type = cc_opts[m["index"]]["id"]
            break
        print(f"  {c('⚠️ Say premade (1) or custom (2).', 'amber')}")
        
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
