# 01 — Execution Flows & Loops

[Hub](./README.md) &bull; **01 Flows & Loops** &bull; [02 Agents & Routers &rarr;](./02_Agents_Routers_and_Prompts.md)

Linked Code: [main.py](../../main.py) &bull; [src/engine/startup.py](../../src/engine/startup.py) ([archetypes.py](../../src/engine/archetypes.py), [character_wizard.py](../../src/engine/character_wizard.py), [world_wizard.py](../../src/engine/world_wizard.py)) &bull; [src/engine/game_loop.py](../../src/engine/game_loop.py) ([hub_loop.py](../../src/engine/hub_loop.py), [exploration_loop.py](../../src/engine/exploration_loop.py), [pre_combat_loop.py](../../src/engine/pre_combat_loop.py), [combat_loop.py](../../src/engine/combat_loop.py), [shared.py](../../src/engine/shared.py), [_runtime.py](../../src/engine/_runtime.py)) &bull; [src/ui/menu.py](../../src/ui/menu.py)

---

## 1. Boot & Startup Pipeline (`main.py` -> `startup.py`)

```mermaid
flowchart LR
    Boot["main.py :: check_api_setup()"] -->|"GEMINI_API_KEY ok"| Loop["main.py :: main()"]
    Loop --> Start["startup.py :: run_startup()"]
    Start -->|"1 New Campaign"| CharChoice{"Premade or Custom Bio?"}
    CharChoice -->|"Premade JSON"| Archetype["data/premade/characters/*.json"]
    CharChoice -->|"Custom Bio"| CharAgent["CharacterAgent :: generate_narrative_profile (T=0.3)"]
    CharAgent --> Clamp["Python _load_archetype_math (HP/AC/Stats clamped)"]
    Archetype --> LoreSel["Premade Lore or CharacterAgent :: expand_world_lore"]
    Clamp --> LoreSel
    LoreSel --> Prologue["CampaignAgent :: generate_prologue (3 Beats -> Guild)"]
    Prologue --> SaveInit["Save campaign_active.json + Clear Log"]
    Start -->|"2 Continue"| Cont["startup.py :: run_continue_flow -> Recap Option"]
    Start -->|"3 Quick Battle"| QB["mode = quick_battle -> start_combat_loop"]
    SaveInit --> Hub["mode = hub -> start_hub_loop"]
    Cont --> Resume["game_loop.py :: resume_from_save (HUB / EXPLORATION / COMBAT)"]
```

### Boot Details
- **`main.py::check_api_setup()` ([main.py](../../main.py#L22-L48)):** Calls `dotenv.load_dotenv()`. If `GEMINI_API_KEY` is missing, interactively prompts the user and appends it to `.env` before entering the menu loop.
- **`startup.py` Hybrid "Skeleton-and-Flesh" Creation ([startup.py](../../src/engine/startup.py), [archetypes.py](../../src/engine/archetypes.py), [character_wizard.py](../../src/engine/character_wizard.py), [world_wizard.py](../../src/engine/world_wizard.py)):**
  - During custom character creation (`_generate_custom_character` in [character_wizard.py](../../src/engine/character_wizard.py)), the LLM supplies narrative flesh (`archetype_tag`, suggested `name`, `dynamic_title` — with reserved progression titles such as `"Champion of the Guild"` stripped by `_RESERVED_STARTING_TITLES`, `lore`, `stat_justification`, `flavor_trinkets`) with a terminal `[1] Accept / [2] Rename Hero / [3] Reroll / [4] Refine` preview loop.
  - Before overwriting an existing campaign via Option `[1] New Campaign`, [menu.py](../../src/ui/menu.py) prompts `[y/N]` confirmation when a save exists and `initialize_new_game()` snapshots existing files into `data/active/backup_latest/` via `_backup_active_campaign()`.
  - `_load_archetype_math(archetype)` in [archetypes.py](../../src/engine/archetypes.py) loads fixed numbers from [data/premade/characters/](../../data/premade/characters) or falls back to `HARDCODED_ARCHETYPES` (`fighter`, `mage`, `rogue`, `cleric`, `ranger`, `paladin`). Quick Battle scales spawned foes across `Lv.1–10` in [shared.py](../../src/engine/shared.py) (`ensure_quick_battle_enemies()`). The LLM can **never** choose HP, AC, stats, or ability charges.
  - All six classes ship premade JSON templates (`fighter`, `mage`, `cleric`, `paladin`, `rogue`, `ranger`); `HARDCODED_ARCHETYPES` mirrors them as a fallback (Rogue/Ranger: `17 HP`, `AC 14`, `Quick Slash` / `Aimed Shot`).
- **Save Files Initialized ([startup.py](../../src/engine/startup.py)):**
  - `ACTIVE_FILE`: [data/active/campaign_active.json](../../data/active/campaign_active.json)
  - `LOG_FILE`: [data/active/campaign_log.txt](../../data/active/campaign_log.txt)
  - `ACTIVE_LORE_FILE`: [data/active/world_lore.txt](../../data/active/world_lore.txt)

---

## 2. Phase State Machine (`game_loop.py` + Loop Modules)

[src/engine/game_loop.py](../../src/engine/game_loop.py) acts as the backward-compatible facade (`resume_from_save()`, `DEBUG_MODE`, and symbol re-exports via [_runtime.py](../../src/engine/_runtime.py)) over three decoupled runtime loop modules keyed on `global_state["current_phase"]` plus shared helpers in [shared.py](../../src/engine/shared.py):

```mermaid
stateDiagram-v2
    [*] --> HUB: start_hub_loop (Guild)
    HUB --> HUB: SHOP (Quartermaster) / REST (Long Rest 8h) / STATUS / INVENTORY / JOURNAL / HELP / QUEST BOARD
    HUB --> EXPLORATION: Select Quest (Stubs trigger Cartographer)
    EXPLORATION --> EXPLORATION: MOVE [1..N] / MAP / LOOK / REST (Short 1h) / PUZZLE_ATTEMPT (+XP/Gold) / HELP
    EXPLORATION --> PRECOMBAT: Enter uncleared combat or boss node
    PRECOMBAT --> EXPLORATION: Pull Back [0] or Sneak / Parley Success (cleared = True)
    PRECOMBAT --> COMBAT: Charge In / Ambush Surprise / Failed Approach (+3 Enemy Init)
    COMBAT --> EXPLORATION: VICTORY -> Auto-Loot + XP/Gold/Level-Up + Summarize -> mark_cleared
    COMBAT --> HUB: Quick Battle return / FLEE (combat ends)
    EXPLORATION --> HUB: EXIT_HUB (allowed ONLY at entrance_node) or VICTORY (+Bounty)
    EXPLORATION --> [*]: QUIT / DEFEAT
    COMBAT --> [*]: EXIT / DEFEAT
```

---

## 3. Loop 1 — Guild Hub (`start_hub_loop`)

Located at `start_hub_loop()` in [hub_loop.py](../../src/engine/hub_loop.py) (re-exported by [game_loop.py](../../src/engine/game_loop.py)):

1. Sets `current_phase="HUB"`, `current_quest_id="hub"`, `current_node_id="hub_main"`, `is_in_combat=False`.
2. Extracts any `[PROLOGUE] ...` entry from `story_memory` and frames `llm_service.narrate_hub_welcome(...)` via `dm_speech`.
3. Checks `available_quests = QuestLoader.list_available_quests()`. If `exploration.auto_generate_quests` is `True` and `len(available_quests) < quest_board_size` (`5` by default), calls `llm_service.generate_quest_board(...)` and saves lightweight stub quest JSONs (empty `nodes: {}` + `_meta`).
4. Commands handled in the Hub (`help` / `h` / `?` opens [render_help("hub")](../../src/ui/codex_ui.py)):
   - `talk / speak / guildmaster / varek / bram / lyra / archivist` -> Enters `_run_hub_npc_talk()` ([hub_loop.py](../../src/engine/hub_loop.py)), displaying the `HUB_NPCS` roster (`Guildmaster Varek`, `Quartermaster Bram`, `Archivist Lyra`), calling `record_npc_met(global_state, npc_id)`, and generating lore/memory-grounded responses via `llm_service.narrate_npc_dialogue()`. Typing `shop` with Bram transitions into `_run_hub_merchant()`; typing `start` / `accept` / `embark` with Varek directly returns `"START_CAMPAIGN"` to launch the active Campaign Chapter.
   - `shop / merchant / store / buy / sell` -> Enters `_run_hub_merchant()` ([hub_loop.py](../../src/engine/hub_loop.py)), presenting hardcoded consumables & non-stacking gear upgrades ([merchant.py](../../src/logic/merchant.py)), natural-language buy/sell resolution via [nl_choice.py](../../src/ui/nl_choice.py) (e.g., `"buy healing potion"`, `"sell rusty blade"`, or `#1–N`), loot resale, and Quartermaster LLM voice flavor.
   - `rest / sleep / camp` -> `TimeManager.apply_long_rest(party, global_state)` (+8 hours, full HP, clears `temp_buffs`, resets **all** `short_rest` and `long_rest` ability uses).
   - `quest / board / job / mission / bounty` -> Pins the active Campaign Chapter from [campaign_arcs.py](../../src/logic/campaign_arcs.py) at `#1` (`[👑 Campaign Ch.X/3]`), followed by `[2..N+1]` board quests (`sample_dungeon` & `crypt_of_embers` tagged pre-made; others tagged generated + difficulty & recommended level badge `Lv.1+/2+/4+/6+` + XP/Gold bounty); accepts natural quest phrases (`"i do quest whisper of the sunken star"`), ordinals, or `#1–N` via [nl_choice.py](../../src/ui/nl_choice.py) (with retry loop, direct Hub embarkation when named, and under-level danger confirmation), delegating launch to `_launch_quest_from_hub()`:
     - Calls `data_manager.delete_quest_state(chosen_id)` so replaying a quest resets visited/cleared progress cleanly.
     - For Campaign Chapters (`is_campaign_quest(chosen_id)`), validates and saves the generated map into `campaign_active.json["quest_states"][chosen_id]` (`save_quest_state`) rather than writing to `data/quests/`. For regular stub quests (`nodes` empty), calls `llm_service.generate_quest_map(...)` and saves to `data/quests/{chosen_id}.json`.
     - Launches `start_exploration_loop(...)`.
   - On `"VICTORY"`, `exploration_loop.py` sets `global_state["_climax_choice_pending"] = True` (and records `last_quest_boss` on boss clears) before saving; `_finalize_quest_victory()` ([shared.py](../../src/engine/shared.py)) then runs `_run_climax_moral_choice()` (handcrafted Campaign Ch. I–III dilemmas or `ChroniclerAgent.generate_climax_dilemma()` for side quests), accepts direct picks (`1–2` / short label) or free-form English verdicts (`ChroniclerAgent.resolve_custom_verdict()` -> `validate_custom_verdict()` + optional `rp_worthy` Inspiration, immune to ordinal hijacking and `Ctrl+C` save loss), persists `reputation` & `world_flags` (`apply_climax_outcome()` + `render_climax_outcome_banner()`), awards difficulty-scaled Quest Bounty XP/Gold, clears delve-scoped `temp_buffs` & `used_last_stand`, advances `global_state["campaign_arc"]` via `advance_campaign_arc()` + `render_campaign_arc_banner()`, deletes `quest_states[chosen_id]` & disposable templates, and preserves protected templates. If a process crashes with `_climax_choice_pending=True`, `resume_from_save()` in [game_loop.py](../../src/engine/game_loop.py) completes finalization immediately instead of soft-locking in a cleared dungeon.
   - On `"DEFEAT"`, calls `_handle_hub_rescue()` ([apply_hub_rescue()](../../src/logic/progression.py)), reviving the solo hero back at the Guildhall at `50%` HP (`+4h`, clears `temp_buffs`, `25%` gold rescue fee bounded `[10..75]g`, waived at `0g`) so quest runs stay fair without harsh solo Game Over. Standalone Quick Battle defeats also recover the save safely to Hub so `Continue` never resumes at `0 HP / UNCONSCIOUS`.

---

## 4. Loop 2 — Point-Crawl Exploration (`start_exploration_loop`)

Located at `start_exploration_loop()` in [exploration_loop.py](../../src/engine/exploration_loop.py) (re-exported by [game_loop.py](../../src/engine/game_loop.py)):

- **Template-vs-Instance Isolation:** Loads live quest state from `data_manager.load_quest_state(quest_id)` first (covering both saved delves and persistent Campaign Chapters), falling back to `QuestLoader.load_quest`. Master quest templates under `data/quests/` remain read-only. Tracks `was_active_quest` before assigning `global_state["current_quest_id"]` so fresh Campaign delves render `ENTERING DUNGEON`.
- **Visited vs. Cleared Decoupling:**
  - `visited`: Flips `True` on first entry to a room, unlocks `QuestLoader.get_discovered_lore(quest_data)` active-dungeon clues without polluting `world_lore.txt`, displays `[CODEX]` notification, and grants `grants_item` into `player.inventory` once (`[ITEM]` beat in `story_memory`) — **except on uncleared `puzzle` rooms**, where `grants_item` is withheld until the player overcomes the obstacle.
  - `cleared`: Flips `True` *exclusively* after winning a combat node or passing a puzzle DC check. Safe rooms default to `cleared: true`. Cleared rooms show a `✅ CLEARED` badge.
- **Entry Trap Checks & Interactive Objects ([dungeon_objects.py](../../src/logic/dungeon_objects.py)):**
  - Right after room entry narration on `MOVE`, `check_trap_on_entry(player, new_node)` rolls `1d20 + MENT` vs `detect_dc`. Spotting renders `render_trap_banner(..., "spotted")`; missing springs the trap via `RulesEngine.resolve_saving_throw()`, persists state, and invokes `_resolve_exploration_ko()` (1x Solo Last Stand or `"DEFEAT"` -> Hub Rescue) before any combat/puzzle check runs.
  - `LOOK` calls `reveal_room_trap(current_node)` before invoking `narrate_exploration_look()`, exposing hidden room traps cleanly.
  - `INTERACT` delegates to `_handle_exploration_interact()`: `disarm` (`disarm_trap`), `open` / `pick` (`max(MENT, SOC)`) or `force` / `smash` (`PHYS`) on Locked Chests (`interact_chest` with 2-attempt jam & trapped single-discharge), and `pray` / `shrine` (`interact_shrine` granting delve-scoped `temp_buffs` or psychic backlash).
- **`ArbiterAgent` (`arbiter_agent.py`) & `NarratorAgent` (`narrator_agent.py`) Heroic Inspiration Advice:** Creative combat, puzzle, and pre-combat judgments emit advisory TOON `inspiration_worthy:true|false`, and Guildhall NPC dialogue may append `[INSPIRATION_WORTHY]` (stripped before terminal output and surfaced via `consume_last_npc_rp_worthy()`). Python's [inspiration.py](../../src/logic/inspiration.py) acts as the sole fairness gatekeeper—enforcing `is_hero_actor()`, `is_prompt_gaming()` regex blocks, DC thresholds (`DC >= 12`, or `DC >= 10` with validated item/gold synergy or `base_dc >= 13` puzzle), no same-action self-refunds, and per-combat / per-node / per-quest-cycle cooldowns before mutating `player.has_inspiration`.
- **Two-Layer Navigation Guardrails & Commands (`[1..N]` quick-exits, `INTERACT`, `MAP`, `LOOK [target]`, `USE <item>`, `MOVE` / `back`, `REST`, `STATUS`, `INVENTORY`, `JOURNAL`, `HELP`, `QUIT`):**
  1. **Zero-Token Quick-Exits & Fog-of-War Map:** Typing `1..N` resolves directly to connected room IDs with 0 router calls; `back` retreats to `previous_node_id` even inside an uncleared puzzle room; `map` (`m`) renders a Fog-of-War point-crawl map (`render_dungeon_map`).
  2. **Out-of-Combat Consumables (`USE`) & Specific Inspection (`LOOK`):** `_handle_out_of_combat_use()` lets heroes drink healing, mana, or cure potions in Exploration & Hub (guarding against wasting potions at full HP/charges), while `LOOK <target>` exposes hidden room traps (`reveal_room_trap`) and passes stripped `focus_target` to `narrate_exploration_look()`.
  3. **Adjacency & Key/Item Gating:** `QuestLoader.resolve_move_target()` resolves only against `current_node["connected_to"]` and blocks locked doors (`required_item`) or advancing forward past uncleared puzzles at 0 LLM tokens.
  4. **Exit Hub Guard:** `EXIT_HUB` is permitted **only** when `current_node_id == entrance_node`, and clears temporary delve `temp_buffs` + `used_last_stand` cleanly on exit.
  5. **Rest Guard & 2-Rest Delve Cap:** `get_rest_rejection_message(current_node)` blocks `REST` in uncleared `combat`, `boss`, or `puzzle` rooms while permitting Short Rests in **cleared puzzle rooms** (`cleared=True`); permitted delves allow up to `2` Short Rests (`3` on `deadly`, tracked via `short_rests_remaining`), and `REST` at full HP and full short-rest charges warns cleanly without burning a supply.
  6. **Puzzle Gate Guard:** `PUZZLE_ATTEMPT` executes **only** when `current_node["event_type"] == "puzzle"` and `not cleared`. Puzzle rooms without active traps/chests/shrines also reclassify stray `INTERACT` keywords (e.g., `"pry open grate"`) to `PUZZLE_ATTEMPT`.
- **Puzzle Nodes (`PUZZLE_ATTEMPT`):** Saves node position immediately on move; Pass-2 Smart Router explicitly distinguishes puzzle attempts from exit travel. Calls `llm_service.judge_puzzle_attempt(...)` with active clues + full lore -> Python rolls `1d20 + Stat` vs `modified_dc` (Natural `20` auto-passes; Natural `1` auto-fails). On success, awards `calculate_puzzle_reward(base_dc)` XP/gold (checking for level-up), appends `[PUZZLE]` to `story_memory`, marks node cleared (`cleared_by="puzzle"`), and checks `QuestLoader.is_quest_complete(quest_data)`.
- **Pre-Combat Standoff & Combat Bridge ([pre_combat_loop.py](../../src/engine/pre_combat_loop.py), [pre_combat.py](../../src/logic/pre_combat.py)):** When moving into an uncleared `combat` or `boss` node:
  - Spawns enemies (`EnemyFactory.create_encounter` or `_inject_enemy_from_bestiary`) and launches `run_pre_combat_encounter()` (when `exploration.pre_combat_encounter` is enabled), rendering `render_pre_combat_panel()` with enemy mindset (`intelligent` / `beast` / `undead` / `Boss Standoff`), class Scout/Guild Rep bonuses, and Pass-1 shortcuts (`[1] Charge In`, `[2] Ambush`, `[3] Sneak Past` or Boss `[3] Parley/Bluff`, `[4] Parley`, `[0] Pull Back`) plus inspection commands (`status`, `inventory`, `map`, `journal`, `help`, `quit`) and Pass-2 plain-English arbitration (`judge_pre_combat_approach`).
  - `Pull Back` restores `previous_node_id` cleanly (`0` XP); quitting inside Pre-Combat rewinds `current_node_id` safely so `Continue` does not skip the encounter.
  - `Sneak Past` success (`cleared_by="stealth"`, `+40%` XP) or `Parley` success (`cleared_by="parley"`, `+50%` XP, enemies `PACIFIED`) marks the room cleared, narrates `narrate_node_cleared(..., cleared_by=...)`, checks Level Up and `is_quest_complete()`.
  - `Charge In`, `Ambush` (success sets `pre_combat_mode="ambush_surprise"`; fail sets `"enemy_alerted"`), or failed Sneak/Parley resets party to `Zone.NEAR`, narrates `narrate_encounter_start(..., approach_outcome=...)`, persists `global_state["pre_combat_mode"]`, and calls `start_combat_fn(data_path=data_path)`.
  - If `combat_result == "VICTORY"`, resets `enemies = []`, marks the node cleared, saves instance state, narrates aftermath, and checks `QuestLoader.is_quest_complete(quest_data)`. On returning to Hub with `"VICTORY"`, awards completion bounty, resets Hub phase, records `[QUEST COMPLETE]`, and deletes non-protected generated quests.
  - If `combat_result == "FLED"`, clears temporary encounter state and retreats cleanly to `previous_node_id` in Exploration without terminating the session.

---

## 5. Loop 3 — Turn-Based Combat (`start_combat_loop`)

Located at `start_combat_loop()` in [combat_loop.py](../../src/engine/combat_loop.py) (re-exported by [game_loop.py](../../src/engine/game_loop.py)):

1. Reads any `global_state.pop("pre_combat_mode", "")` and initializes [InitiativeQueue](../../src/logic/combat_manager.py) (`1d20 + PHYS` descending across `party + enemies`; `"ambush_surprise"` forces `surprise_party=True`, sets `temp_buffs["surprise_advantage"]=1` on living heroes and `temp_buffs["surprised"]=1` on active foes across saves; `"enemy_alerted"` grants enemies `+3` Initiative). Renders the 3-zone tactical HUD (`NEAR / MID / FAR` positioning strip + short-ID target HP/range table via [dashboard.py](../../src/ui/dashboard.py)) once per player turn.
2. Active **Player** turn:
   - Clears any prior turn's `DEFEND` stance (`clear_defend_stance`) on turn start; built-in instant utilities (`help`/`h`/`?`, `debug`, `restart`, `exit`/`quit`/`q`) bypass LLM.
   - Calls `TOONConverter.convert(party, enemies, global_state)` -> `classify_intent(user_input, toon)` ([intent_router.py](../../src/router/intent_router.py)).
   - Routes `FIXED` (`ATTACK`, `CAST`, `ABILITY`, `MOVE`, `DEFEND`, `USE`, `FLEE`, `REST` blocked), `FIXED_COMBO` (including `MOVE + DEFEND`, iterating `decision["action_order"]` stopping cleanly if any step fails!), or `CREATIVE` (`handle_creative_intent`), then checks `check_and_trigger_enrage()` for any Boss dropping `<= 50% HP` (printing `render_boss_enrage_banner()` with `TacticianAgent.generate_boss_enrage_cry()`).
3. Active **Enemy** turn:
   - If `temp_buffs.pop("surprised", 0)` is set (Round 1 of a Surprise Round), the surprised enemy skips Turn 1 cleanly without attacking; otherwise Bosses consult `TacticianAgent.plan_boss_turn()` in TOON (`telegraph_mode=True`) before delegating to `EnemyAI.take_single_turn(...)` -> framed `render_boss_telegraph_banner()` (on wind-up) / `narrate_combat_round(...)`. Interrupting a Boss's charge renders `render_boss_interrupt_banner()` and staggers it (`PRONE`). Brutes still trigger even-round `Crushing Sweep` saves.
4. Solo **Last Stand Save**, Turn Cleanup & End-of-Turn Commit:
   - Right BEFORE `queue.advance_turn()`, any unconscious hero at `0 HP` who has not spent `used_last_stand` rolls `RulesEngine.resolve_last_stand(p, dc=get_last_stand_dc(difficulty))` (`10` Easy/Normal, `12` Hard, `13` Deadly — supporting `[y/N]` Inspiration rerolls and `UNCONSCIOUS` Nat 20 rally grants), and `surprise_advantage` expires cleanly at the end of a hero's Turn 1 while Shrine buffs remain intact.
   - `queue.advance_turn()` + `TimeManager.advance_turn(global_state)` + `data_manager.save_game(...)` (`os.fsync`).
5. Win / Loss Check:
   - All party down -> returns `"DEFEAT"` (handled cleanly via Hub Rescue during quests or direct `DEFEAT` in standalone Quick Battle).
   - All enemies `DEAD`, `UNCONSCIOUS`, or `PACIFIED` -> routes through unified `_finalize_victory()`. Normal defeat transfers non-empty enemy `inventory` to `party[0]` (**Auto-Loot**) and awards difficulty-scaled XP + gold via `award_xp_and_gold()` (rendering `render_level_up_banner()` on level-up); if **all remaining enemies were `PACIFIED` via Path B creative diplomacy**, `_finalize_victory()` awards Parley-parity `50%` XP (`0g`, `0` auto-loot) and sets `global_state["last_combat_cleared_by"] = "parley"`. Calls `llm_service.summarize_combat(combat_memory)` (**Context Collapse**), appends summary to `story_memory`, clears `combat_memory`, saves, and returns `"VICTORY"`.
