import sys
import os
import time
import shutil
import tempfile
import warnings

# Suppress noisy third-party deprecation warnings before importing Gemini clients
warnings.filterwarnings("ignore", category=FutureWarning, module=r"google\..*")
warnings.filterwarnings("ignore", category=FutureWarning, message=r"(?s).*google\.generativeai.*")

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
from src.ui.theme import STANDARD_PANEL_WIDTH, c, clear_screen, panel

BANNER = r"""
  _   ___  ___  _   _ _  _  ___ ___ ___  _  _   __  __   _   ___ _____ ___
 /_\ |_ _||   \| | | | \| |/ __| __/ _ \| \| | |  \/  | /_\ / __|_   _| __|
/ _ \ | | | |) | |_| | .` | (_ | _| (_) | .` | | |\/| |/ _ \\__ \ | | | _|
/_/ \_\___||___/\___/|_|\_|\___|___\___/|_|\_| |_|  |_/_/ \_\___/ |_| |___|
                 AI DUNGEON MASTER · DualPath-Core Engine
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
            width=STANDARD_PANEL_WIDTH,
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
        print(c("  💬 Play in plain English — use shortcuts OR describe any creative action!", "cyan"))
        print(c("  ⚠️  Type 'QUIT' at any time to save and exit cleanly.", "slate"))
        print(c("  " + "─" * 64, "gold"))

        # 1. Run Pre-Game Flow (menu + character creation)
        ready, mode = run_startup()
        if not ready:
            print("\n👋 Exiting Game...")
            break

        # 2. Route based on selected mode
        if mode == "quick_battle":
            # Quick Battle: isolated sandbox copy so ACTIVE_FILE campaign save is NEVER overwritten
            print(f"\n  {c('🔥 [QUICK BATTLE] Launching direct combat sandbox...', 'amber', 'bold')}")
            with tempfile.TemporaryDirectory() as qb_dir:
                qb_path = os.path.join(qb_dir, "quick_battle.json")
                while True:
                    shutil.copy2(ACTIVE_FILE, qb_path)
                    ensure_quick_battle_enemies(data_path=qb_path)
                    result = start_combat_loop(data_path=qb_path)
                    if result == "RESTART":
                        print(f"\n  {c('🔄 Resetting Quick Battle...', 'amber')}")
                        time.sleep(0.5)
                        continue
                    break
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
