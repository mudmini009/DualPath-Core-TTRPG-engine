# 04 — Data Models, TOON & Memory

[&larr; 03 Rules & Math Engine](./03_Rules_Engine_and_Combat_Math.md) &bull; [Hub](./README.md) &bull; [05 Code Atlas, Tests & Eval &rarr;](./05_Code_Atlas_Tests_and_Eval.md)

Linked Code: [src/models/](../../src/models) &bull; [src/services/data_manager.py](../../src/services/data_manager.py) &bull; [src/services/quest_loader.py](../../src/services/quest_loader.py) &bull; [data/](../../data)

---

## 1. Core Domain Models (`src/models/`)

### A. Enums & Dataclasses ([character.py](../../src/models/character.py), [game_state.py](../../src/models/game_state.py))

```mermaid
classDiagram
    class Stat {
        <<enumeration>>
        PHYS
        MENT
        SOC
    }
    class Zone {
        <<enumeration>>
        NEAR
        MID
        FAR
    }
    class Condition {
        <<enumeration>>
        NORMAL
        UNCONSCIOUS
        DEAD
        RESTRAINED
        PRONE
        BLINDED
        STUNNED
        PACIFIED
    }
    class RechargeType {
        <<enumeration>>
        SHORT_REST
        LONG_REST
    }
    class Ability {
        +str name
        +RechargeType recharge_type
        +int max_uses
        +int current_uses
        +to_dict() Dict
    }
    class Character {
        +str id
        +str name
        +str role
        +int hp
        +int max_hp
        +int ac
        +Dict~Stat,int~ stats
        +Zone zone
        +List~str~ inventory
        +Condition condition
        +List~Ability~ abilities
        +int level
        +int xp
        +int gold
        +int attack_bonus
        +int spell_bonus
        +str lore
        +str title
        +str stat_justification
        +bool has_acted
        +bool has_moved
        +bool used_last_stand
        +bool has_inspiration
        +Dict~str,int~ temp_buffs
        +Optional~Dict~ telegraph
        +reset_turn()
        +take_damage(amount)
        +to_dict() Dict
        +get_health_status() str
    }
    Character "1" *-- "*" Ability
    Character --> Stat
    Character --> Zone
    Character --> Condition
    Ability --> RechargeType
```

- **`take_damage(amount)` (`lines 69–75`):** Clamps `hp >= 0`. Transitions `condition` to `UNCONSCIOUS` when `hp == 0` unless already `DEAD`.
- **`get_health_status()` (`lines 115–129`):** Masks exact enemy HP for the HUD and Narrator (`Unscathed` `100%`, `Scratched` `>75%`, `Injured` `>50%`, `Wounded` `>25%`, `Critical` `>0%`, `Unconscious` when `0 HP` and `Condition.UNCONSCIOUS`, `Dead` when `max_hp <= 0` or `Condition.DEAD`).
- **`GameState` ([game_state.py](../../src/models/game_state.py)):** Lightweight dataclass holding `players`, `enemies`, `turn_count`, and `logs` (live runtime loops manage `global_state` dicts + memory deques via `DataManager`).

---

## 2. Bidirectional TOON Protocol ([toon_converter.py](../../src/models/toon_converter.py))

TOON (**Token-Oriented Object Notation**) compresses LLM context prompts by **54.6%** per combat round (`320` -> `145` tokens in paper evaluation) and replaces fragile multi-line JSON responses with deterministic single-line `key:value|key2:value2` pipes.

### Encoder (`TOONConverter.convert(players, enemies, global_state)`)
Produces three structured sections:
```text
world{day,hour,phase,turn,combat}:
  1,8,Morning,3,True

players[1]{id,name,role,hp,zone,phys,ment,soc,gold,title,abilities,items}:
  p1,Valen,Fighter,20/20,NEAR,+3,+0,-1,25g,The Iron Shield,[Second Wind(1/1)],[Longsword|Healing Potion]

enemies[1]{id,name,hp,zone,condition}:
  e1,Goblin,8/8(Unscathed),NEAR,NORMAL
valid_enemy_ids: e1:Goblin
```
*Room, merchant & NPC serialization rules:* `TOONConverter.convert()` includes carried `gold` (`25g`), conditionally appends `boss_telegraph:`, `enraged_bosses:`, and `defending_heroes:` ONLY when active (`0` extra tokens in standard fights), and sanitizes `,`, `|`, and newlines across hero names, roles, titles, abilities, and inventory items via `_clean_field()`. `TOONConverter.convert_room()` serializes exploration nodes as `room{name,type,cleared,exits}:` (with `node_XX` exits resolved to display names) plus `objects: [trap:...|chest:...|shrine:...]` for detected traps, unopened chests, and unused shrines. `TOONConverter.convert_merchant_context()` serializes compact `hero{name,role,lvl,gold,hp}:` + `shop_event:` plus conditional `format_world_flags_toon()` (`0` tokens on fresh saves) for Quartermaster voice. `TOONConverter.convert_npc_context()` serializes `hero{name,role,lvl,gold,hp,ac,atk,mag,title}:` + `npc{id,name,role}:` + `campaign{arc,stage,total,active_quest,completed}:` + `completed_chapters:` + conditional `world_reputation:` / `world_flags:` (also injected into `QuestArchitectAgent.generate_quest_board()`, with newlines/pipes/brackets stripped to prevent multi-line TOON directive injection).

### Decoder (`TOONConverter.decode(toon_string)`)
Parses `1`-line LLM outputs from Routers, Arbiter, Character, Campaign, and Quest Agents:
- Strips accidental ```` ```text ```` / ```` ``` ```` wrappers, then keeps **only the first non-empty line** (a model cannot smuggle extra `key:value` lines past the parser).
- Encoder fields pass through `_clean_field`, which strips ANSI escapes and newlines; merchant event `"broke"` is normalized to `"cannot_afford"`, and `convert_npc_context` includes `completed_chapters`.
- Splits by `|`, splits each pair on the first `:`, lowercases keys, and strips quotes.
- Coerces values: `null` / empty -> `None`, `true`/`false` -> `bool`, ASCII digits (`val.isascii() and val.isdigit()`, ignoring Unicode superscripts like `²`) -> `int`, `[a, b]` -> Python `list`.

---

## 3. Persistence, Atomic Saves & Dual-Track Memory ([data_manager.py](../../src/services/data_manager.py))

### Dual-Track $O(1)$ Memory + Scoped Static RAG
1. **`combat_memory` (`collections.deque(maxlen=25)`):** Holds raw recent combat events during an encounter. Flushed upon `VICTORY` or `FLED` via **Context Collapse** (`NarratorAgent.summarize_combat`).
2. **`story_memory` (`collections.deque(maxlen=30)`):** Stores episodic milestones across all phases (`[QUEST]`, `[ITEM]`, `[PUZZLE]`, `[STORY SUMMARY]`, `[QUEST COMPLETE]`), while **`global_state["prologue_summary"]`** permanently pins the opening prologue even after 30+ beats wrap.
3. **Static World Bible + Scoped Quest Clues:** [world_lore.txt](../../data/active/world_lore.txt) remains clean as the base setting bible, while [QuestLoader.get_discovered_lore()](../../src/services/quest_loader.py) supplies room `lore_fragment` clues strictly from **visited nodes of the active quest** (avoiding cross-dungeon bloat and removing the old `world_lore[:500]` puzzle cliff).
4. **Condition, Null-JSON & Progression Persistence:** `DataManager._create_char()` and `load_game()` safely coalesce `None` / null fields and restore `Condition`, `level`, `xp`, `gold`, `attack_bonus`, `spell_bonus`, `temp_buffs` (including `defend_ac_bonus`, `defend_save_adv`, `enraged`), `telegraph`, `used_last_stand`, and `has_inspiration` cleanly (with safe defaults for legacy saves), and `load_game()` ensures `global_state["purchased_upgrades"]`, `global_state["campaign_arc"]` (`{arc_id, arc_name, current_stage, completed_stages, completed, npc_met}`), `global_state["inspiration_hub_awarded"]`, `global_state["inspiration_combat_awarded"]`, and sanitized `global_state["reputation"]` (`[-3..+3]`) + `global_state["world_flags"]` (max `20` deduplicated dicts via `ensure_world_state()`) exist for legacy save migration. `_finalize_quest_victory()` deletes `quest_states[quest_id]` on completion (and resets `inspiration_hub_awarded`/`inspiration_combat_awarded`), and `save_game(..., clear_quest_states=True)` resets stale `quest_states` on New Game.

### Atomic Parity & Log Isolation (`save_game` + `flush_log`)
- `DataManager.__init__(data_path)` derives `self.log_path` in the same directory as `data_path` (so test runs writing to temporary directories flush logs beside their temp save and never pollute [campaign_log.txt](../../data/active/campaign_log.txt)).
- `DataManager.append_to_log()` and `append_phase_header()` buffer log lines in `DataManager._log_buffer`.
- `save_game()`, `save_quest_state()`, and `delete_quest_state()` pre-serialize `json.dumps(data, indent=4)` in memory, then write via `DataManager._atomic_write_text()` (temp file in the same directory + `os.fsync` + `os.replace()`), so [campaign_active.json](../../data/active/campaign_active.json) is never left half-written. Malformed numeric fields in old saves are coerced safely on load. `save_game()` immediately calls `DataManager.flush_log(log_path=self.log_path)` (also `os.fsync`-ed) to guarantee **100% atomic parity** with the active campaign log.
- **Backward Compatibility:** `load_game()` injects missing `global_state` keys (`current_phase`, `current_quest_id`, `current_node_id`, `campaign_arc`) for legacy saves.

### Template-vs-Instance Quest Separation ([quest_loader.py](../../src/services/quest_loader.py))
- Master templates under [data/quests/](../../data/quests) are **read-only during exploration**.
- Player progress (`visited`, `cleared`) lives strictly inside `campaign_active.json["quest_states"][quest_id]` via `save_quest_state()` / `load_quest_state()`.
- Protected quests (`sample_dungeon`, `crypt_of_embers`, `hub`, `_fallback_template`) cannot be overwritten by `QuestLoader.save_generated_quest()` (which writes atomically and tags `_meta._generated = True`) or deleted by `QuestLoader.delete_quest()`; underscore files (`_fallback_template.json`, `hub`) are excluded from `list_available_quests()`.

---

## 4. Configuration & Data Schemas ([data/](../../data))

### Runtime Config ([data/config/settings.json](../../data/config/settings.json))
Self-heals automatically in `DataManager.load_settings()` from [settings_backup.json](../../data/config/settings_backup.json) or Python defaults:
- `memory`: `max_combat_events` (`25`), `max_story_events` (`30`)
- `engine`: `debug_mode` (`true`), `default_dc` (`10`), `fuzzy_match_cutoff` (`0.4`), `cinematic_print` (`true`)
- **`exploration`:** `quest_board_size` (`5`), `default_puzzle_dc` (`14`), `auto_generate_quests` (`true`), `max_quest_gen_retries` (`2`), `smart_exploration_router` (`true`), `pre_combat_encounter` (`true`)
- `llm`: `arbiter_model` (`"gemini-2.5-flash-lite"`), `narrator_model` (`"gemini-2.5-flash-lite"`), `arbiter_temperature` (`0.3`), `narrator_temperature` (`0.7`)

### Data Directory Layout & Pre-Combat Persistence
- **Bestiary ([data/config/bestiary.json](../../data/config/bestiary.json)):** Fixed stats/AC/inventory for legacy tags (`goblin`, `bandit`, `skeleton`, `wolf`, `cultist`, `goblin_ambusher`, `mine_boss`).
- **Premade Characters ([data/premade/characters/](../../data/premade/characters)):** `fighter.json`, `mage.json`, `cleric.json`, `paladin.json`, `rogue.json`, `ranger.json` (mirrored by `HARDCODED_ARCHETYPES` in [archetypes.py](../../src/engine/archetypes.py) and re-exported by [startup.py](../../src/engine/startup.py)).
- **Premade Lore ([data/premade/lore/](../../data/premade/lore)):** `classic_fantasy.txt`, `cyberpunk.txt`, `dark_fantasy.txt`, `thai_mythology.txt`.
- **`temp_buffs` keys on `Character`:** Shrine delve buffs (`attack_bonus`, `ac_bonus`, `save_bonus`, cleared on Quest Victory/`EXIT_HUB`/Hub Rescue/Long Rest) plus transient Surprise Round flags (`surprise_advantage` on Turn-1 ambushers, `surprised` on enemies skipping Turn 1), persisted cleanly in `campaign_active.json` across mid-combat save/resume.
- **`global_state["pre_combat_mode"]`:** Transient handoff flag (`"charge"`, `"ambush_surprise"`, `"enemy_alerted"`) consumed on combat initialization by `start_combat_loop()`.
- **Quests ([data/quests/](../../data/quests)):** Node graphs (`entrance_node`, `nodes` with `node_id`, `name`, `base_description`, `connected_to`, `event_type`, `visited`, `cleared`, `grants_item`, `required_item`, `enemy_tag` / `enemy_archetype`, `puzzle_obstacle`, `puzzle_base_dc`, `lore_fragment`, optional `trap` dict, and optional `interactables` list of chests/shrines; `crypt_of_embers.json` ships with `Ashen Strongbox`, `Scorching Floor Vent`, and `Shrine of Valor`, and cleared combat rooms record `cleared_by` such as `"stealth"` or `"parley"`). Campaign chapter maps (`arc_ch1_outpost`, `arc_ch2_foundry`, `arc_ch3_sanctum`) persist per-save inside `campaign_active.json["quest_states"]`.
