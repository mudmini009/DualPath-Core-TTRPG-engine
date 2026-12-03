# 01 — Execution Flows & Loops

[Hub](./README.md) &bull; **01 Flows & Loops** &bull; [02 Agents & Routers &rarr;](./02_Agents_Routers_and_Prompts.md)

Linked Code: [main.py](../../main.py) &bull; [src/engine/startup.py](../../src/engine/startup.py) &bull; [src/engine/game_loop.py](../../src/engine/game_loop.py) &bull; [src/ui/menu.py](../../src/ui/menu.py)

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
- **`startup.py` Hybrid "Skeleton-and-Flesh" Creation ([startup.py](../../src/engine/startup.py#L25-L102)):**
  - During custom character creation (`_generate_custom_character`), the LLM supplies narrative flesh (`archetype_tag`, suggested `name`, `dynamic_title`, `lore`, `stat_justification`, `flavor_trinkets`) with a terminal `[1] Accept / [2] Reroll / [3] Refine` preview loop.
  - `_load_archetype_math(archetype)` loads fixed numbers from [data/premade/characters/](../../data/premade/characters) or falls back to `HARDCODED_ARCHETYPES` (`fighter`, `mage`, `rogue`, `cleric`, `ranger`, `paladin`). The LLM can **never** choose HP, AC, stats, or ability charges.
  - Note: Only `fighter`, `mage`, `cleric`, and `paladin` currently have premade JSON templates; `rogue` and `ranger` fall back to `HARDCODED_ARCHETYPES`.
- **Save Files Initialized ([startup.py](../../src/engine/startup.py#L14-L19)):**
  - `ACTIVE_FILE`: [data/active/campaign_active.json](../../data/active/campaign_active.json)
  - `LOG_FILE`: [data/active/campaign_log.txt](../../data/active/campaign_log.txt)
  - `ACTIVE_LORE_FILE`: [data/active/world_lore.txt](../../data/active/world_lore.txt)

---

## 2. Phase State Machine (`game_loop.py`)

[src/engine/game_loop.py](../../src/engine/game_loop.py) contains all three runtime loops cleanly decoupled via `global_state["current_phase"]`:

```mermaid
stateDiagram-v2
    [*] --> HUB: start_hub_loop (Guild)
    HUB --> HUB: SHOP (Quartermaster) / REST (Long Rest 8h) / STATUS / INVENTORY / JOURNAL / HELP / QUEST BOARD
    HUB --> EXPLORATION: Select Quest (Stubs trigger Cartographer)
    EXPLORATION --> EXPLORATION: MOVE [1..N] / MAP / LOOK / REST (Short 1h) / PUZZLE_ATTEMPT (+XP/Gold) / HELP
    EXPLORATION --> COMBAT: Enter uncleared combat or boss node
    COMBAT --> EXPLORATION: VICTORY -> Auto-Loot + XP/Gold/Level-Up + Summarize -> mark_cleared
    COMBAT --> HUB: Quick Battle return / FLEE (combat ends)
    EXPLORATION --> HUB: EXIT_HUB (allowed ONLY at entrance_node) or VICTORY (+Bounty)
    EXPLORATION --> [*]: QUIT / DEFEAT
    COMBAT --> [*]: EXIT / DEFEAT
```

---

## 3. Loop 1 — Guild Hub (`start_hub_loop`)

Located at [game_loop.py](../../src/engine/game_loop.py#L1212-L1484):

1. Sets `current_phase="HUB"`, `current_quest_id="hub"`, `current_node_id="hub_main"`, `is_in_combat=False`.
2. Extracts any `[PROLOGUE] ...` entry from `story_memory` and frames `llm_service.narrate_hub_welcome(...)` via `dm_speech`.
3. Checks `available_quests = QuestLoader.list_available_quests()`. If `exploration.auto_generate_quests` is `True` and `len(available_quests) < quest_board_size` (`5` by default), calls `llm_service.generate_quest_board(...)` and saves lightweight stub quest JSONs (empty `nodes: {}` + `_meta`).
4. Commands handled in the Hub (`help` / `h` / `?` opens [render_help("hub")](../../src/ui/exploration_ui.py)):
   - `shop / merchant / store / buy / sell` -> Enters `_run_hub_merchant()` ([game_loop.py](../../src/engine/game_loop.py#L1114-L1209)), presenting hardcoded consumables & non-stacking gear upgrades ([merchant.py](../../src/logic/merchant.py)), loot resale, and Quartermaster LLM voice flavor.
   - `rest / sleep / camp` -> `TimeManager.apply_long_rest(party, global_state)` (+8 hours, full HP, resets **all** `short_rest` and `long_rest` ability uses).
   - `quest / board / job / mission / bounty` -> Displays a framed Quest Board panel (`sample_dungeon` & `crypt_of_embers` tagged pre-made; others tagged generated + difficulty badge + XP/Gold bounty):
     - Calls `data_manager.delete_quest_state(chosen_id)` so replaying a quest resets visited/cleared progress cleanly.
     - If selected quest is a stub (`nodes` empty), calls `llm_service.generate_quest_map(...)` on-demand and overwrites `data/quests/{chosen_id}.json`.
     - Launches `start_exploration_loop(...)`.
- On `"VICTORY"`, awards difficulty-scaled Quest Bounty XP/Gold (`_finalize_quest_victory`, reading saved `quest_states` before deleting both `quest_states[chosen_id]` and disposable quest templates), triggers `render_level_up_banner()` on level-up (protected quests `sample_dungeon`, `crypt_of_embers`, `hub`, and `_fallback_template` are never deleted!).
     - On `"DEFEAT"`, calls `_handle_hub_rescue()` ([apply_hub_rescue()](../../src/logic/progression.py)), reviving the solo hero back at the Guildhall at `50%` HP (`+4h`, `25%` gold rescue fee bounded `[10..75]g`, waived at `0g`) so quest runs stay fair without harsh solo Game Over. Standalone Quick Battle defeats also recover the save safely to Hub so `Continue` never resumes at `0 HP / UNCONSCIOUS`.

---

## 4. Loop 2 — Point-Crawl Exploration (`start_exploration_loop`)

Located at [game_loop.py](../../src/engine/game_loop.py#L539-L1112):

- **Template-vs-Instance Isolation:** Loads master graph from `data/quests/{quest_id}.json` via `QuestLoader.load_quest`, then overlays `data_manager.load_quest_state(quest_id)` if saved in `campaign_active.json["quest_states"]`. Master quest templates remain read-only.
- **Visited vs. Cleared Decoupling:**
  - `visited`: Flips `True` on first entry to a room, unlocks `QuestLoader.get_discovered_lore(quest_data)` active-dungeon clues without polluting `world_lore.txt`, displays `[CODEX]` notification, and grants `grants_item` into `player.inventory` once (`[ITEM]` beat in `story_memory`) — **except on uncleared `puzzle` rooms**, where `grants_item` is withheld until the player overcomes the obstacle.
  - `cleared`: Flips `True` *exclusively* after winning a combat node or passing a puzzle DC check. Safe rooms default to `cleared: true`. Cleared rooms show a `✅ CLEARED` badge.
- **Two-Layer Navigation Guardrails & Commands (`[1..N]` quick-exits, `MAP`, `LOOK [target]`, `USE <item>`, `MOVE` / `back`, `REST`, `STATUS`, `INVENTORY`, `JOURNAL`, `HELP`, `QUIT`):**
  1. **Zero-Token Quick-Exits & Fog-of-War Map:** Typing `1..N` resolves directly to connected room IDs with 0 router calls; `back` retreats to `previous_node_id` even inside an uncleared puzzle room; `map` (`m`) renders a Fog-of-War point-crawl map (`render_dungeon_map`).
  2. **Out-of-Combat Consumables (`USE`) & Specific Inspection (`LOOK`):** `_handle_out_of_combat_use()` lets heroes drink healing, mana, or cure potions in Exploration & Hub (guarding against wasting potions at full HP/charges), while `LOOK <target>` passes `focus_target` to `narrate_exploration_look()`.
  3. **Adjacency & Key/Item Gating:** `QuestLoader.resolve_move_target()` resolves only against `current_node["connected_to"]` and blocks locked doors (`required_item`) or advancing forward past uncleared puzzles at 0 LLM tokens.
  4. **Exit Hub Guard:** `EXIT_HUB` is permitted **only** when `current_node_id == entrance_node`.
  5. **Rest Guard & 2-Rest Delve Cap:** `get_rest_rejection_message(current_node)` blocks `REST` in uncleared `combat`, `boss`, or `puzzle` rooms; permitted delves allow up to `2` Short Rests (`short_rests_remaining`, restoring `50%` HP + `SHORT_REST` skills, `+1h`).
  6. **Puzzle Gate Guard:** `PUZZLE_ATTEMPT` executes **only** when `current_node["event_type"] == "puzzle"` and `not cleared`.
- **Puzzle Nodes (`PUZZLE_ATTEMPT`):** Saves node position immediately on move; Pass-2 Smart Router explicitly distinguishes puzzle attempts from exit travel. Calls `llm_service.judge_puzzle_attempt(...)` with active clues + full lore -> Python rolls `1d20 + Stat` vs `modified_dc`. On success, awards `calculate_puzzle_reward(base_dc)` XP/gold (checking for level-up), appends `[PUZZLE]` to `story_memory`, marks node cleared (`cleared_by="puzzle"`), and checks `QuestLoader.is_quest_complete(quest_data)`.
- **Combat Bridge:** When moving into an uncleared `combat` or `boss` node:
  - Resets party to `Zone.NEAR` and refreshes turn locks before spawning enemies (`EnemyFactory.create(...)` or `_inject_enemy_from_bestiary`).
  - Narrates cold-open via `narrate_encounter_start` (with `story_memory` + `active_clues`), sets `is_in_combat=True`, saves game state, and calls `start_combat_loop(data_path=data_path)`.
  - If `combat_result == "VICTORY"`, resets `enemies = []`, marks the node cleared, saves instance state, narrates aftermath, and checks `QuestLoader.is_quest_complete(quest_data)`. On returning to Hub with `"VICTORY"`, awards completion bounty, resets Hub phase, records `[QUEST COMPLETE]`, and deletes non-protected generated quests.
  - If `combat_result == "FLED"`, clears temporary encounter state and retreats cleanly to `previous_node_id` in Exploration without terminating the session.

---

## 5. Loop 3 — Turn-Based Combat (`start_combat_loop`)

Located at [game_loop.py](../../src/engine/game_loop.py#L113-L450):

1. Initializes [InitiativeQueue](../../src/logic/combat_manager.py) (`1d20 + PHYS` descending across `party + enemies`) and renders a 3-zone tactical HUD (`NEAR / MID / FAR` positioning strip + short-ID target HP/range table via [dashboard.py](../../src/ui/dashboard.py)).
2. Active **Player** turn:
   - Built-in instant utilities (`help`/`h`/`?` renders combat guide, `debug` toggles verbose math logs, `restart`, `exit`/`quit`/`q`) bypass LLM.
   - Calls `TOONConverter.convert(party, enemies, global_state)` -> `classify_intent(user_input, toon)` ([intent_router.py](../../src/router/intent_router.py)).
   - Routes `FIXED` (`ATTACK`, `CAST`, `ABILITY`, `MOVE`, `USE`, `FLEE`, `REST` blocked), `FIXED_COMBO` (iterates `decision["action_order"]` stopping cleanly if any step fails!), or `CREATIVE` (`handle_creative_intent`).
3. Active **Enemy** turn:
   - Delegates to `EnemyAI.take_single_turn(current_actor, party, round_number=queue.round_number)` -> `narrate_combat_round(...)`. Even rounds (`round >= 2`) let `Boss` (`Tremor Slam` / `Dread Pulse`) and `Brute` (`Crushing Sweep`) foes trigger `RulesEngine.resolve_saving_throw()` attacks.
4. Solo **Last Stand Save** & End-of-Turn Commit:
   - Right BEFORE `queue.advance_turn()`, any unconscious hero at `0 HP` who has not spent `used_last_stand` rolls `RulesEngine.resolve_last_stand(p, dc=get_last_stand_dc(difficulty))` (`10` Easy/Normal, `12` Hard, `13` Deadly). Success rallies to `1 HP` / `NORMAL`; failure leaves `UNCONSCIOUS`.
   - `queue.advance_turn()` + `TimeManager.advance_turn(global_state)` + `data_manager.save_game(...)` (`os.fsync`).
5. Win / Loss Check:
   - All party down -> returns `"DEFEAT"` (handled cleanly via Hub Rescue during quests or direct `DEFEAT` in standalone Quick Battle).
   - All enemies `DEAD`, `UNCONSCIOUS`, or `PACIFIED` -> transfers non-empty enemy `inventory` to `party[0]` (**Auto-Loot**), awards difficulty-scaled encounter XP + gold via `award_xp_and_gold()` (rendering `render_level_up_banner()` on level-up), calls `llm_service.summarize_combat(combat_memory)` (**Context Collapse**), appends summary to `story_memory`, clears `combat_memory`, saves, and returns `"VICTORY"`.
