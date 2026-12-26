# DUALPATH-CORE — Developer Second Brain

> **Repository Knowledge Base** for [main.py](../../main.py) &bull; Back to [Project README](../../README.md) &bull; Ruleset: [LITE_5E_RULES.md](../../LITE_5E_RULES.md)

This **Second Brain** is the complete architectural map of `DualPath-Core-TTRPG-engine`, built to navigate the entire codebase cleanly from **Neovim**, **Obsidian**, or **GitHub** (all links use standard relative Markdown paths).

---

## Core Design Law (Why This Engine Exists)

**LLMs never perform arithmetic and never directly mutate game state.**

1. **System 1 (LLM Agents & Semantic Routers)** parses ambiguous player English (`"I dive behind the pillar and fire"`) and translates locked Python logs into second-person narrative.
2. **System 2 (Pure Python Core)** owns `Character`, `Ability`, `global_state`, `quest_states`, inventory checks (`difflib`), dice rolls (`1d20` / `d8` / `2d6`), turn locks (`has_acted`, `has_moved`), and atomic disk persistence (`os.fsync`).

---

## Knowledge Vault Index

| Note | Scope | Key Code Modules Linked |
| :--- | :--- | :--- |
| **[01 — Execution Flows & Loops](./01_Execution_Flows_and_Loops.md)** | Boot sequence, campaign setup, Hub loop, Exploration point-crawl, Pre-Combat Standoff, Combat initiative loop | [main.py](../../main.py), [startup.py](../../src/engine/startup.py), [game_loop.py](../../src/engine/game_loop.py), [hub_loop.py](../../src/engine/hub_loop.py), [exploration_loop.py](../../src/engine/exploration_loop.py), [pre_combat_loop.py](../../src/engine/pre_combat_loop.py), [combat_loop.py](../../src/engine/combat_loop.py) |
| **[02 — Agents, Routers & Prompts](./02_Agents_Routers_and_Prompts.md)** | `BaseLLMProvider`, `LLMService` façade, all 8 specialized agent classes (incl. `TacticianAgent` & `ChroniclerAgent`), Pass-1 [local_intent.py](../../src/router/local_intent.py) + Two-Pass routers & procedural `DungeonGenerator` | [base.py](../../src/agents/base.py), [tactician_agent.py](../../src/agents/tactician_agent.py), [chronicler_agent.py](../../src/agents/chronicler_agent.py), [llm_service.py](../../src/services/llm_service.py), [local_intent.py](../../src/router/local_intent.py), [intent_router.py](../../src/router/intent_router.py), [exploration_router.py](../../src/router/exploration_router.py), [dungeon_generator.py](../../src/logic/dungeon_generator.py) |
| **[03 — Rules Engine & Combat Math](./03_Rules_Engine_and_Combat_Math.md)** | Attack/Spell/Ability/Defend/Escape/Item/Pre-Combat math, **Boss Telegraphs/Interrupts/Enrage**, **Heroic Inspiration**, **Climax Moral Choices & World Flags**, Surprise Rounds, turn locks, Saving Throws, `dungeon_objects`, `campaign_arcs` & `TimeManager` | [rules_engine.py](../../src/logic/rules_engine.py), [tactics.py](../../src/logic/tactics.py), [inspiration.py](../../src/logic/inspiration.py), [world_flags.py](../../src/logic/world_flags.py), [abilities.py](../../src/logic/abilities.py), [items.py](../../src/logic/items.py), [pre_combat.py](../../src/logic/pre_combat.py), [dungeon_objects.py](../../src/logic/dungeon_objects.py), [campaign_arcs.py](../../src/logic/campaign_arcs.py), [intents.py](../../src/router/intents.py), [enemy_factory.py](../../src/logic/enemy_factory.py), [enemy_ai.py](../../src/logic/enemy_ai.py) |
| **[04 — Data Models, TOON & Memory](./04_Data_Models_TOON_and_Memory.md)** | `Character` / `GameState` dataclasses, TOON pipe protocol (incl. conditional `world_flags`), `O(1)` deques, atomic JSON/log saves & schemas | [character.py](../../src/models/character.py), [toon_converter.py](../../src/models/toon_converter.py), [data_manager.py](../../src/services/data_manager.py), [quest_loader.py](../../src/services/quest_loader.py) |
| **[05 — Code Atlas, Tests & Evaluation](./05_Code_Atlas_Tests_and_Eval.md)** | Full clickable atlas of every file, 90-scenario eval harness, 207 pytest tests (`206` offline + `1` live), playtests, diagrams & papers | [comprehensive_runner.py](../../evaluation/system_suite/comprehensive_runner.py), [tests/](../../tests), [diagrams/](../../diagrams), [conference/](../conference) |

---

## Global Runtime Architecture

```mermaid
flowchart TD
    Entry["main.py (API Setup + Startup Menu)"] --> Startup["startup.py (New / Continue / Quick Battle)"]
    Startup -->|"Default Campaign"| Hub["game_loop.py :: start_hub_loop"]
    Startup -->|"mode == quick_battle"| Combat["game_loop.py :: start_combat_loop"]

    Hub -->|"Board < 5: auto_generate"| Architect["QuestArchitectAgent (TOON Board Stubs + Difficulty)"]
    Hub -->|"TALK (Varek/Bram/Lyra)"| HubNPC["campaign_arcs.py + NarratorAgent (story_memory + TOON)"]
    Hub -->|"SHOP / MERCHANT"| Shop["merchant.py + NarratorAgent (Python Prices + Quartermaster Voice)"]
    Hub -->|"Select stub / Campaign Ch."| Cartographer["DungeonGenerator (Python Skeleton + Traps/Chests/Shrines) + QuestCartographerAgent"]
    Hub -->|"Enter Quest"| Explore["game_loop.py :: start_exploration_loop"]

    Explore -->|"Pass 1 Regex -> Pass 2 LLM -> Pass 3 Puzzle"| ExpSwitch{"Intent Type"}
    ExpSwitch -->|"MOVE / LOOK / REST / STATUS / INV"| QuestLogic["QuestLoader + TimeManager + Trap Check"]
    ExpSwitch -->|"INTERACT (disarm/pick/force/pray)"| Objects["dungeon_objects.py + RulesEngine.resolve_saving_throw"]
    ExpSwitch -->|"PUZZLE_ATTEMPT"| ArbiterPuzzle["ArbiterAgent :: judge_puzzle_attempt + d20 Roll + XP/Gold"]
    ExpSwitch -->|"Uncleared combat/boss node"| EnemySpawn["EnemyFactory or bestiary.json -> Pre-Combat Standoff"]
    EnemySpawn -->|"Pull Back [0]"| Explore
    EnemySpawn -->|"Sneak Past (40% XP) / Parley (50% XP)"| PostPreCleared["cleared = True -> narrate_node_cleared"]
    PostPreCleared --> Explore
    EnemySpawn -->|"Charge In / Ambush Surprise / Failed Approach"| Combat

    Combat -->|"Player Turn: InitiativeQueue"| CombatRouter["intent_router.py :: classify_intent"]
    CombatRouter -->|"Path A: FIXED / FIXED_COMBO / FLEE"| Rules["RulesEngine + dice_roller"]
    CombatRouter -->|"Path B: CREATIVE"| Arbiter["ArbiterAgent :: get_creative_judgment"]
    Arbiter --> Rules

    Rules -->|"State locked"| Narrator["NarratorAgent + DataManager.save_game (fsync)"]
    Combat -->|"VICTORY"| PostCombat["Auto-Loot + XP/Gold/Level-Up + summarize_combat -> Story Memory"]
    PostCombat --> Explore
```

---

## "Where Should I Edit If I Want To Change X?"

| Goal | Exact File(s) to Touch | See Note |
| :--- | :--- | :--- |
| Change LLM models or temperatures (Arbiter / Narrator) | [data/config/settings.json](../../data/config/settings.json) & [base.py](../../src/agents/base.py) | [Note 02](./02_Agents_Routers_and_Prompts.md) |
| Change the router LLM model (`intent_router` / `exploration_router`) or Pass-1 combat rules | [local_intent.py](../../src/router/local_intent.py), [intent_router.py](../../src/router/intent_router.py#L34), and [exploration_router.py](../../src/router/exploration_router.py#L177) *(routers define `MODEL_NAME` independently of `settings.json`!)* | [Note 02](./02_Agents_Routers_and_Prompts.md) |
| Change Pre-Combat DCs, Scout/Rep perks, Surprise Round modifiers, or Stealth/Parley XP | [pre_combat.py](../../src/logic/pre_combat.py), [pre_combat_loop.py](../../src/engine/pre_combat_loop.py), [combat_manager.py](../../src/logic/combat_manager.py), and [combat_loop.py](../../src/engine/combat_loop.py) | [Note 01](./01_Execution_Flows_and_Loops.md), [Note 03](./03_Rules_Engine_and_Combat_Math.md) |
| Change XP curves, level-up class skills, bounties, Merchant, Traps/Chests/Shrines, Campaign Chains, or Climax World Flags | [progression.py](../../src/logic/progression.py), [merchant.py](../../src/logic/merchant.py), [dungeon_objects.py](../../src/logic/dungeon_objects.py), [campaign_arcs.py](../../src/logic/campaign_arcs.py), [world_flags.py](../../src/logic/world_flags.py), [chronicler_agent.py](../../src/agents/chronicler_agent.py), and skill/save execution in [rules_engine.py](../../src/logic/rules_engine.py) & [abilities.py](../../src/logic/abilities.py) | [Note 02](./02_Agents_Routers_and_Prompts.md), [Note 03](./03_Rules_Engine_and_Combat_Math.md) |
| Change hit/damage dice, `Flee` proximity bonuses, `Smite`, or item healing HP | [rules_engine.py](../../src/logic/rules_engine.py), [abilities.py](../../src/logic/abilities.py), and [items.py](../../src/logic/items.py) | [Note 03](./03_Rules_Engine_and_Combat_Math.md) |
| Add a new playable class / starter kit | `HARDCODED_ARCHETYPES` in [archetypes.py](../../src/engine/archetypes.py) (re-exported by [startup.py](../../src/engine/startup.py)), a JSON file in [data/premade/characters/](../../data/premade/characters), `valid_archetypes` in [character_agent.py](../../src/agents/character_agent.py#L29), and dice switch in [rules_engine.py](../../src/logic/rules_engine.py) & [abilities.py](../../src/logic/abilities.py) | [Note 01](./01_Execution_Flows_and_Loops.md), [Note 03](./03_Rules_Engine_and_Combat_Math.md) |
| Adjust enemy HP multipliers / archetype stats / difficulty scaling | `ARCHETYPES` in [enemy_factory.py](../../src/logic/enemy_factory.py), `DIFFICULTY_PROFILES` in [dungeon_generator.py](../../src/logic/dungeon_generator.py), and [bestiary.json](../../data/config/bestiary.json) | [Note 03](./03_Rules_Engine_and_Combat_Math.md) |
| Change dungeon topology generation / key-lock gating / playability verification | [dungeon_generator.py](../../src/logic/dungeon_generator.py) (`DungeonGenerator`) & narrative skinning in [quest_cartographer_agent.py](../../src/agents/quest_cartographer_agent.py) | [Note 02](./02_Agents_Routers_and_Prompts.md) |
| Modify TOON wire protocol format or parser | [toon_converter.py](../../src/models/toon_converter.py) (`convert` and `decode`) | [Note 04](./04_Data_Models_TOON_and_Memory.md) |
| Add a hand-crafted quest or edit the fallback map | [data/quests/](../../data/quests) ([sample_dungeon.json](../../data/quests/sample_dungeon.json), [crypt_of_embers.json](../../data/quests/crypt_of_embers.json), [_fallback_template.json](../../data/quests/_fallback_template.json)) + `_PROTECTED_QUESTS` in [quest_loader.py](../../src/services/quest_loader.py) | [Note 04](./04_Data_Models_TOON_and_Memory.md) |
| Modify `90`-scenario automated benchmark or baseline comparison | [generate_master_suite.py](../../evaluation/system_suite/generate_master_suite.py), [comprehensive_runner.py](../../evaluation/system_suite/comprehensive_runner.py), [error_analyzer.py](../../evaluation/system_suite/error_analyzer.py) | [Note 05](./05_Code_Atlas_Tests_and_Eval.md) |

---

## Critical Gotchas to Remember

1. **Two Router Modules Bypass `settings.json` Model Names:** `BaseLLMProvider` reads `llm.arbiter_model` and `llm.narrator_model` from [data/config/settings.json](../../data/config/settings.json), but [intent_router.py](../../src/router/intent_router.py#L33) and [exploration_router.py](../../src/router/exploration_router.py#L177) define `"gemini-2.5-flash-lite"` directly.
2. **Router vs. Code Model Split:** [base.py](../../src/agents/base.py#L9) imports `google.generativeai` (`0.8.6`) rather than the newer `google.genai` SDK.
3. **Cartographer Retries:** Despite prose summaries saying "up to 3 attempts", `QuestCartographerAgent.generate_quest_map()` loops `range(2)` (1 initial generation + 1 error-feedback retry) before loading [_fallback_template.json](../../data/quests/_fallback_template.json).
4. **Modular Engine & Logic Facades:** `game_loop.py`, `startup.py`, `rules_engine.py`, `intents.py`, and `exploration_ui.py` act as backward-compatible facades over focused submodules (`hub_loop.py`, `exploration_loop.py`, `combat_loop.py`, `archetypes.py`, `character_wizard.py`, `world_wizard.py`, `items.py`, `abilities.py`, `target_matching.py`, `creative_handler.py`, `banners.py`, `hub_ui.py`, `codex_ui.py`). Static lore injection lives in `DataManager.load_lore()` + `QuestLoader.append_lore()`.
5. **Evaluation Script Working Path:** [comprehensive_runner.py](../../evaluation/system_suite/comprehensive_runner.py#L49) imports `error_analyzer` directly as a sibling module, so run it as `python evaluation/system_suite/comprehensive_runner.py` rather than importing `evaluation.system_suite.comprehensive_runner` from repo root.
