# 02 — Agents, Routers & Prompts

[&larr; 01 Flows & Loops](./01_Execution_Flows_and_Loops.md) &bull; [Hub](./README.md) &bull; [03 Rules & Math Engine &rarr;](./03_Rules_Engine_and_Combat_Math.md)

Linked Code: [src/agents/](../../src/agents) &bull; [src/services/llm_service.py](../../src/services/llm_service.py) &bull; [src/router/intent_router.py](../../src/router/intent_router.py) &bull; [src/router/exploration_router.py](../../src/router/exploration_router.py)

---

## 1. Agent Plumbing: `BaseLLMProvider` & `LLMService` Façade

```mermaid
classDiagram
    class LLMService {
        -_arbiter: ArbiterAgent
        -_narrator: NarratorAgent
        -_campaign: CampaignAgent
        -_character: CharacterAgent
        -_quest_architect: QuestArchitectAgent
        -_quest_cartographer: QuestCartographerAgent
        -_tactician: TacticianAgent
        -_chronicler: ChroniclerAgent
    }
    class BaseLLMProvider {
        +model: GenerativeModel (arbiter_temp=0.3, text/plain)
        +narrator_model: GenerativeModel (narrator_temp=0.7)
    }
    BaseLLMProvider <|-- ArbiterAgent
    BaseLLMProvider <|-- NarratorAgent
    BaseLLMProvider <|-- CampaignAgent
    BaseLLMProvider <|-- CharacterAgent
    BaseLLMProvider <|-- QuestArchitectAgent
    BaseLLMProvider <|-- QuestCartographerAgent
    BaseLLMProvider <|-- TacticianAgent
    BaseLLMProvider <|-- ChroniclerAgent
    LLMService *-- ArbiterAgent
    LLMService *-- NarratorAgent
    LLMService *-- CampaignAgent
    LLMService *-- CharacterAgent
    LLMService *-- QuestArchitectAgent
    LLMService *-- QuestCartographerAgent
    LLMService *-- TacticianAgent
    LLMService *-- ChroniclerAgent
```

### How Configuration Works ([base.py](../../src/agents/base.py))
- Loads `GEMINI_API_KEY` via `load_dotenv()`. Raises `ValueError` immediately if unset.
- Reads [data/config/settings.json](../../data/config/settings.json) `llm` block (`arbiter_model`, `narrator_model`, `arbiter_temperature` default `0.3`, `narrator_temperature` default `0.7`).
- Instantiates two `google.generativeai.GenerativeModel` handles per agent instance:
  - `self.model`: uses `arbiter_temperature` (`0.3` in `settings.json`) and `response_mime_type: "text/plain"` for strict pipe-delimited TOON responses.
  - `self.narrator_model`: uses `narrator_temperature` (`0.7` in `settings.json`) for open-ended prose narration.

> [!IMPORTANT]
> **Hardcoded Router Models Gotcha:** The two frontend routers ([intent_router.py](../../src/router/intent_router.py#L33) and [exploration_router.py](../../src/router/exploration_router.py#L177)) instantiate their own `genai.GenerativeModel` with hardcoded `MODEL_NAME = "gemini-2.5-flash-lite"` and `temperature = 0.1` instead of inheriting `BaseLLMProvider` or reading `settings.json["llm"]["arbiter_model"]`. If you change models later, update those two files too!

---

## 2. Runtime Module & Prompt Inventory

### A. Frontend Two-Pass Routers (`src/router/`)

| Module / Function | Model / Temp | Pass Structure | Input -> Output Schema | Fallback / Guardrail |
| :--- | :--- | :--- | :--- | :--- |
| [local_intent.py](../../src/router/local_intent.py) & [intent_router.py](../../src/router/intent_router.py) :: `classify_intent` | Deterministic Pass-1 (`0 ms`, `0` tokens) -> `gemini-2.5-flash-lite` (`T=0.1`) -> `offline_combat_fallback` | Empty guard -> Pass-1 `local_combat_first_pass()` -> Pass-2 LLM TOON + `attach_combo_riders()` & target guard | `(user_input, TOON state)` -> 1-line TOON (`type:FIXED`, `FIXED_COMBO`, or `CREATIVE`) | Resolves clear `ATTACK`/`CAST`/`ABILITY`/`MOVE`/`USE`/`FLEE` commands deterministically (`Smite` rider preserved, `from X to Y` destination parsing, throwables targeting `e1`), leaves creative stunts/compounds to Gemini + Arbiter, restores dropped combo riders, and falls back to `offline_combat_fallback()` instead of an API-error soft-lock |
| [exploration_router.py](../../src/router/exploration_router.py) :: `classify_exploration_intent` | Pure Python Regex (`0 ms`, `0` tokens) | Pass 1 | `user_input` -> `{type, raw_target}` (`MOVE`, `LOOK`, `INTERACT`, `USE`, `REST`, `TALK`, `QUEST_BOARD`, `MERCHANT`, `STATUS`, `JOURNAL`, `INVENTORY`, `MAP`, `HELP`, `EXIT_HUB`, `QUIT`, `UNKNOWN`) | Handles `back`/`retreat` before puzzle capture, `TALK` NPC names (`guildmaster`/`varek`/`bram`/`archivist`/`lyra`), `INTERACT` (`disarm`/`open`/`pick`/`force`/`pray`), `LOOK` preposition+article stripping (`behind the tapestry` -> `tapestry`), allows `REST` inside cleared puzzles (`not cleared` still blocks), `_STATUS_KEYWORDS`, `_JOURNAL_KEYWORDS`, `_MERCHANT_KEYWORDS`, `_MAP_KEYWORDS` & `_HELP_KEYWORDS` |
| [exploration_router.py](../../src/router/exploration_router.py) :: `classify_exploration_intent_smart` | `gemini-2.5-flash-lite` (`T=0.1`) | Blank guard -> Exact shortcuts (`_EXACT_SHORTCUTS`) -> LLM (`TOON` room + objects + exits + puzzle) -> Offline fallback | Multi-word natural language goes straight to Gemini with `room{name,type,cleared,exits}:` + `objects:` TOON + `previous_room` + `active_puzzle`; guards uncleared puzzle rooms against stray `INTERACT` classification when `_node_has_interactive_objects()` is `False` (reclassifying to `PUZZLE_ATTEMPT`); blocks `PUZZLE_ATTEMPT` outside uncleared puzzle rooms |

### B. Specialized `BaseLLMProvider` Agents (`src/agents/`)

| Agent Class | Methods | Generative Handle Used | Output Format & Guardrails |
| :--- | :--- | :--- | :--- |
| [ArbiterAgent](../../src/agents/arbiter_agent.py) | `get_creative_judgment()`<br>`categorize_item()`<br>`judge_puzzle_attempt()`<br>`judge_pre_combat_approach()` | `self.model` (`arbiter_temperature: 0.3`) | Receives TOON `PLAYER STATE` (with carried `gold`) + returns 1-line TOON decoded by `TOONConverter.decode()`. Shared `_apply_cost_guardrails()` clamps `dc` to `5..20`, clamps `on_success_damage` to `0..8`, rejects unowned `consumed_item`, blocks over-budget gold bribes (auto-extracting offered amounts into `consumed_gold`), and whitelists conditions (`_ALLOWED_CREATIVE_CONDITIONS`). Emits advisory `inspiration_worthy:true\|false` (Rule 7 refuses dramatic begging), gated downstream by Python ([inspiration.py](../../src/logic/inspiration.py)). `judge_pre_combat_approach()` routes free-form Pre-Combat stances (`AMBUSH`, `SNEAK`, `PARLEY`, `CHARGE`), coerces Boss `SNEAK -> AMBUSH`, handles Undead faith/magic exceptions, and falls back safely offline. `categorize_item()` short-circuits weapon/armor keywords (`NONE`, non-consumable) & `mana` potions (`RESTORE_ABILITY`) at 0 tokens. |
| [NarratorAgent](../../src/agents/narrator_agent.py) | `narrate_result()`<br>`narrate_combat_round()`<br>`summarize_combat()`<br>`narrate_room_entry()`<br>`narrate_exploration_look()`<br>`narrate_encounter_start()`<br>`narrate_node_cleared()`<br>`narrate_hub_welcome()`<br>`narrate_merchant_voice()`<br>`narrate_npc_dialogue()`<br>`consume_last_npc_rp_worthy()` | `self.narrator_model` (`narrator_temperature: 0.7`) | Translates locked mechanical logs and TOON state (`convert`, `convert_room`, `convert_merchant_context`, `convert_npc_context`) into second-person prose using natural names (never raw `e1`/`node_01` IDs) and refusing to invent gore/broken bones when `0` damage was dealt. `narrate_encounter_start()` adapts opening tension to `approach_outcome` (`"ambush_surprise"`, `"enemy_alerted"`, or `"charge"`); `narrate_node_cleared()` supports `cleared_by` across `"combat"`, `"puzzle"`, `"stealth"`, and `"parley"`; `narrate_exploration_look()` supports optional `focus_target`; `narrate_npc_dialogue()` grounds Guildhall NPCs on `story_memory`, `world_lore`, and `campaign_arc`, stripping any `[INSPIRATION_WORTHY]` suffix into a one-shot flag read by Python's Hub cooldown gatekeeper. |
| [CampaignAgent](../../src/agents/campaign_agent.py) | `generate_recap()`<br>`generate_prologue()` | `generate_recap`: `self.narrator_model`<br>`generate_prologue`: `self.model` | `generate_recap` prefers compact `DataManager.build_story_context(story_memory, global_state)` over raw log noise (filtering box borders on log-only fallback). `generate_prologue` consumes character TOON and emits `prologue:...\|enemy_type:...` enforcing 3 beats ending at Guild arrival; writes tracebacks to `data/error_log.txt` if an exception occurs. |
| [CharacterAgent](../../src/agents/character_agent.py) | `generate_narrative_profile()`<br>`expand_world_lore()` | `generate_narrative_profile`: `self.model`<br>`expand_world_lore`: `self.narrator_model` | Bio classifier picks `archetype_tag` from `{fighter, mage, rogue, cleric, ranger, paladin}` + cosmetic fields (zero numeric stats); `expand_world_lore` forces 4 exact `###` headings (`Atmosphere & Setting`, `Key Factions`, `Magic & Technology`, `Looming Threat`). |
| [QuestArchitectAgent](../../src/agents/quest_architect_agent.py) | `generate_quest_board()` | `self.model` (`arbiter_temperature: 0.3`) | Outputs multi-line TOON quest hooks (`quest_id`, `name`, `description`, `theme`, `difficulty`, `enemy_tags`, `num_nodes`). Clamps `difficulty` via `normalize_difficulty()` (`easy`/`normal`/`hard`/`deadly`) and `enemy_tags` to `bestiary_tags`; falls back to `_FALLBACK_BOARD`. |
| [QuestCartographerAgent](../../src/agents/quest_cartographer_agent.py) | `generate_quest_map()`<br>`_skin_with_llm()` | `self.model` (`arbiter_temperature: 0.3`) | **Python-Skeleton + LLM-Flesh split**: calls [DungeonGenerator.generate()](../../src/logic/dungeon_generator.py) for the guaranteed-playable graph, difficulty scaling, unique room names, and key-lock topology; uses LLM only to skin room names/descriptions/flavor (`_skin_with_llm`). Validates via `_validate_quest_schema()` + `DungeonGenerator.verify_playability()`, keeping the deterministic Python skeleton if LLM skinning fails. |
| [TacticianAgent](../../src/agents/tactician_agent.py) | `plan_boss_turn()`<br>`generate_boss_enrage_cry()` | `self.model` (`arbiter_temperature: 0.3`) | **TOON-native Boss Tactical Director (Agent #7):** Reads compact TOON combat state + world theme snippet and outputs 1-line TOON (`decision:TELEGRAPH\|move_name:...\|target_zone:...\|save_stat:...\|condition:...\|cue:...`) plus Phase-2 Enrage warcries (`cry:...`). Never controls numeric DCs or damage — [tactics.py](../../src/logic/tactics.py) clamps zones, stats, conditions, cooldowns, and dice (`2d6` DC `13` Phase 1 -> `2d8` DC `14` Phase 2), falling back gracefully to themed defaults offline. |
| [ChroniclerAgent](../../src/agents/chronicler_agent.py) | `generate_climax_dilemma()`<br>`resolve_custom_verdict()` | `self.model` (`arbiter_temperature: 0.3`) | **TOON-native Climax & World Consequence Director (Agent #8):** Crafts bespoke 2-path moral dilemmas for side/procedural quests and interprets free-form English player verdicts into 1-line TOON (`flag_id:...\|stance:noble\|pragmatic\|ruthless\|rp_worthy:true\|false\|summary:...\|epilogue:...`). Never mutates state or sets gold/XP/reputation numbers — [world_flags.py](../../src/logic/world_flags.py) strictly clamps every consequence, blocks meta-cheat demands, and supplies themed offline fallbacks. |

---

## 3. Procedural Dungeon Pipeline (`DungeonGenerator` + `QuestCartographerAgent`)

1. **Deterministic Graph & Difficulty (`src/logic/dungeon_generator.py`):** `DIFFICULTY_PROFILES` (`easy`, `normal`, `hard`, `deadly`) configures room count, puzzle/key-gate count, `difficulty_mult`, `ac_offset`, `trap_range`, `chest_range`, and `shrine_prob`. `DungeonGenerator.generate()` constructs a connected, bidirectional topology (`entrance` -> main path + side branch -> `boss`), places unique room names, scales boss/minion encounters, guarantees any `required_item` key spawns in a reachable room unlocked before its gated room, and places non-entrance Traps, Locked Chests, and Blessing Shrines via `dungeon_objects.py`.
2. **Narrative Flesh Only (`_skin_with_llm`):** `QuestCartographerAgent` asks Gemini solely for room names, atmospheric `base_description`, `lore_clue`, `enemy_name`, and optional `trap_name`/`obj_name` display labels via TOON lines (`node:<id>|name:...|...`), enforcing unique room names so `QuestLoader.resolve_move_target()` never collides. Topology (`connected_to`, `event_type`, `required_item`, `grants_item`, `difficulty_mult`, `ac_offset`) and all numeric trap/chest/shrine DCs/damage/loot cannot be altered by the LLM.
3. **Playability & Schema Guardrails:** `_validate_quest_schema()` and `DungeonGenerator.verify_playability(..., valid_bestiary_tags=...)` enforce structural integrity, BFS connectivity, bidirectional exits, unique room names, non-boss combat presence, valid `trap` & `interactables` schemas (no entrance traps/chests/shrines, finite chest/trap DCs), optional `bestiary.json` tag validation, and an end-to-end simulation proving a player can collect required keys and reach the boss room without soft-locks.
