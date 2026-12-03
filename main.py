import sys
import os
import time
import shutil

# Ensure we can import from src
sys.path.append(os.getcwd())

from src.engine.game_loop import (
    ensure_quick_battle_enemies,
    resume_from_save,
    start_combat_loop,
    start_hub_loop,
)
from src.engine.startup import run_startup, ACTIVE_FILE
from src.models.character import Condition, Zone
from src.services.data_manager import DataManager
from src.ui.theme import c, clear_screen, panel

BANNER = r"""
  ___ _____   ___  _   _ _  _  ___ ___ ___  _  _   __  __   _   ___ _____ ___ ___ 
 /_\ |_   _| |   \| | | | \| |/ __| __/ _ \| \| | |  \/  | /_\ / __|_   _| __| _ \
/ _ \  | |   | |) | |_| | .` | (_ | _| (_) | .` | | |\/| |/ _ \\__ \ | | | _||   /
/_/ \_\|_|   |___/ \___/|_|\_|\___|___\___/|_|\_| |_|  |_/_/ \_\___/ |_| |___|_|_\
                AI DUNGEON MASTER (PHASE 3: MAIN PRODUCTION)
"""


def check_api_setup():
    """First-Time Boot Wizard: Ensures API key exists before crashing."""
    from dotenv import load_dotenv
    load_dotenv()
    
    if "GEMINI_API_KEY" not in os.environ:
        print()
        print(panel(
            "🔑 FIRST TIME SETUP: MISSING GEMINI API KEY",
            [
                c("It looks like you don't have a Gemini API key set up.", "amber"),
                c("Get one for free at: https://aistudio.google.com/app/apikey", "cyan"),
            ],
            width=66,
            tone="amber",
        ))
        
        while True:
            api_key = input(f"  {c('Paste your Gemini API key >', 'gold', 'bold')} ").strip()
            if api_key:
                try:
                    with open(".env", "a") as f:
                        f.write(f"\nGEMINI_API_KEY={api_key}\n")
                    os.environ["GEMINI_API_KEY"] = api_key
                    print(f"\n  {c('✅ API Key saved to .env!', 'emerald', 'bold')}")
                    time.sleep(1)
                    break
                except Exception as e:
                    print(f"  {c(f'❌ Failed to write to .env: {e}', 'crimson')}")
                    sys.exit(1)
            else:
                print(f"  {c('⚠️ Key cannot be empty. Please try again.', 'amber')}")

def main():
    check_api_setup()

    while True:
        clear_screen()
        print(c(BANNER, "gold", "bold"))
        print(c("  ⚠️  Type 'QUIT' at any time to save and exit cleanly.", "slate"))
        print(c("  " + "─" * 64, "gold"))

        # 1. Run Pre-Game Flow (menu + character creation)
        ready, mode = run_startup()
        if not ready:
            print("\n👋 Exiting Game...")
            break

        # 2. Route based on selected mode
        if mode == "quick_battle":
            # Quick Battle: bypass Hub, drop directly into combat (dev shortcut)
            print(f"\n  {c('🔥 [QUICK BATTLE] Launching direct combat...', 'amber', 'bold')}")
            ensure_quick_battle_enemies(data_path=ACTIVE_FILE)
            result = start_combat_loop(data_path=ACTIVE_FILE)
            if result == "DEFEAT":
                # Recover save state so choosing 'Continue' later never resumes at 0 HP / UNCONSCIOUS
                try:
                    qb_dm = DataManager(ACTIVE_FILE)
                    qb_party, _, qb_cm, qb_sm, qb_gs = qb_dm.load_game()
                    if qb_party:
                        for p in qb_party:
                            p.hp = max(1, int(p.max_hp) // 2)
                            p.condition = Condition.NORMAL
                            p.zone = Zone.NEAR
                            p.used_last_stand = False
                            p.reset_turn()
                        qb_gs["current_phase"] = "HUB"
                        qb_gs["current_quest_id"] = "hub"
                        qb_gs["current_node_id"] = "hub_main"
                        qb_gs["is_in_combat"] = False
                        qb_dm.save_game(qb_party, [], combat_memory=qb_cm, story_memory=qb_sm, global_state=qb_gs)
                except Exception:
                    pass
        elif mode == "continue":
            # Resume exact saved phase (HUB / EXPLORATION / COMBAT)
            result = resume_from_save(data_path=ACTIVE_FILE)
        else:
            # New Campaign -> Hub Loop
            result = start_hub_loop(data_path=ACTIVE_FILE)

        # 3. Handle End State
        if result == "EXIT":
            print(f"\n  {c('👋 Exiting Game...', 'cyan')}")
            break
        elif result == "RESTART":
            print(f"\n  {c('🔄 Restarting Game...', 'amber')}")
            time.sleep(1)
            continue
        elif result == "VICTORY":
            print(f"\n  {c('🎉 Congratulations! You have conquered the dungeon!', 'emerald', 'bold')}")
            time.sleep(5)
        elif result == "FLED":
            print(f"\n  {c('💨 You escaped combat safely.', 'cyan')}")
            time.sleep(2)
        elif result == "DEFEAT":
            print(f"\n  {c('💀 Your journey ends here. Better luck next time, hero.', 'crimson', 'bold')}")
            time.sleep(5)

        print(f"\n  {c('Returning to main menu...', 'slate')}")
        time.sleep(2)

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nGame terminated.")
