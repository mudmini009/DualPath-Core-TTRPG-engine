# 05 — Code Atlas, Tests & Evaluation

[&larr; 04 Data Models, TOON & Memory](./04_Data_Models_TOON_and_Memory.md) &bull; [Hub](./README.md)

Linked Suites: [evaluation/](../../evaluation) &bull; [tests/](../../tests) &bull; [playtest/](../../playtest) &bull; [diagrams/](../../diagrams) &bull; [docs/conference/](../conference)

---

## 1. Complete Clickable File Atlas

### Root Files
- [main.py](../../main.py) — Entry point, `.env` key bootstrap, campaign vs. quick-battle dispatcher.
- [requirements.txt](../../requirements.txt) — Pinned dependencies (`google-generativeai==0.8.6`, `pydantic==2.12.5`, `python-dotenv==1.2.1`, `pytest==9.0.2`).
- [.env.example](../../.env.example) — Template for `GEMINI_API_KEY` and optional `DEBUG_MODE`.
- [.gitignore](../../.gitignore) — Excludes `.venv/`, `.env`, caches, IDE/OS metadata (`*:Zone.Identifier`, `.metadata`, `.vscode/`), and `prep_conf(no github)/`.
- [LITE_5E_RULES.md](../../LITE_5E_RULES.md) — Streamlined Lite 5e gameplay manual.
- [CITATION.cff](../../CITATION.cff) — Machine-readable GitHub citation metadata with the official IEEE DOI.
- [README.md](../../README.md) — Public project homepage, benchmarks, setup, and citations.

### Source Package (`src/`)
- **Agents (`src/agents/`):** [__init__.py](../../src/agents/__init__.py) &bull; [base.py](../../src/agents/base.py) &bull; [arbiter_agent.py](../../src/agents/arbiter_agent.py) &bull; [campaign_agent.py](../../src/agents/campaign_agent.py) &bull; [character_agent.py](../../src/agents/character_agent.py) &bull; [chronicler_agent.py](../../src/agents/chronicler_agent.py) &bull; [narrator_agent.py](../../src/agents/narrator_agent.py) &bull; [quest_architect_agent.py](../../src/agents/quest_architect_agent.py) &bull; [quest_cartographer_agent.py](../../src/agents/quest_cartographer_agent.py) &bull; [tactician_agent.py](../../src/agents/tactician_agent.py)
- **Engine (`src/engine/`):** [startup.py](../../src/engine/startup.py) &bull; [archetypes.py](../../src/engine/archetypes.py) &bull; [character_wizard.py](../../src/engine/character_wizard.py) &bull; [world_wizard.py](../../src/engine/world_wizard.py) &bull; [game_loop.py](../../src/engine/game_loop.py) &bull; [_runtime.py](../../src/engine/_runtime.py) &bull; [shared.py](../../src/engine/shared.py) &bull; [hub_loop.py](../../src/engine/hub_loop.py) &bull; [exploration_loop.py](../../src/engine/exploration_loop.py) &bull; [pre_combat_loop.py](../../src/engine/pre_combat_loop.py) &bull; [combat_loop.py](../../src/engine/combat_loop.py)
- **Logic (`src/logic/`):** [rules_engine.py](../../src/logic/rules_engine.py) &bull; [items.py](../../src/logic/items.py) &bull; [abilities.py](../../src/logic/abilities.py) &bull; [pre_combat.py](../../src/logic/pre_combat.py) &bull; [combat_manager.py](../../src/logic/combat_manager.py) &bull; [campaign_arcs.py](../../src/logic/campaign_arcs.py) &bull; [dice_roller.py](../../src/logic/dice_roller.py) &bull; [dungeon_generator.py](../../src/logic/dungeon_generator.py) &bull; [dungeon_objects.py](../../src/logic/dungeon_objects.py) &bull; [enemy_ai.py](../../src/logic/enemy_ai.py) &bull; [enemy_factory.py](../../src/logic/enemy_factory.py) &bull; [inspiration.py](../../src/logic/inspiration.py) &bull; [merchant.py](../../src/logic/merchant.py) &bull; [progression.py](../../src/logic/progression.py) &bull; [tactics.py](../../src/logic/tactics.py) &bull; [time_manager.py](../../src/logic/time_manager.py) &bull; [world_flags.py](../../src/logic/world_flags.py)
- **Models (`src/models/`):** [character.py](../../src/models/character.py) &bull; [game_state.py](../../src/models/game_state.py) &bull; [toon_converter.py](../../src/models/toon_converter.py)
- **Router (`src/router/`):** [intent_router.py](../../src/router/intent_router.py) &bull; [local_intent.py](../../src/router/local_intent.py) &bull; [intents.py](../../src/router/intents.py) &bull; [target_matching.py](../../src/router/target_matching.py) &bull; [creative_handler.py](../../src/router/creative_handler.py) &bull; [exploration_router.py](../../src/router/exploration_router.py)
- **Services (`src/services/`):** [llm_service.py](../../src/services/llm_service.py) &bull; [data_manager.py](../../src/services/data_manager.py) &bull; [quest_loader.py](../../src/services/quest_loader.py)
- **UI (`src/ui/`):** [theme.py](../../src/ui/theme.py) &bull; [menu.py](../../src/ui/menu.py) &bull; [dashboard.py](../../src/ui/dashboard.py) &bull; [exploration_ui.py](../../src/ui/exploration_ui.py) &bull; [banners.py](../../src/ui/banners.py) &bull; [hub_ui.py](../../src/ui/hub_ui.py) &bull; [codex_ui.py](../../src/ui/codex_ui.py) &bull; [nl_choice.py](../../src/ui/nl_choice.py) &bull; [character_sheet.py](../../src/ui/character_sheet.py)

### Data Assets (`data/`)
- **Active State:** [campaign_active.json](../../data/active/campaign_active.json) &bull; [campaign_log.txt](../../data/active/campaign_log.txt) &bull; [world_lore.txt](../../data/active/world_lore.txt)
- **Config & Bestiary:** [settings.json](../../data/config/settings.json) &bull; [settings_backup.json](../../data/config/settings_backup.json) &bull; [bestiary.json](../../data/config/bestiary.json)
- **Premade Characters:** [fighter.json](../../data/premade/characters/fighter.json) &bull; [mage.json](../../data/premade/characters/mage.json) &bull; [cleric.json](../../data/premade/characters/cleric.json) &bull; [paladin.json](../../data/premade/characters/paladin.json) &bull; [rogue.json](../../data/premade/characters/rogue.json) &bull; [ranger.json](../../data/premade/characters/ranger.json)
- **Premade Lore:** [classic_fantasy.txt](../../data/premade/lore/classic_fantasy.txt) &bull; [cyberpunk.txt](../../data/premade/lore/cyberpunk.txt) &bull; [dark_fantasy.txt](../../data/premade/lore/dark_fantasy.txt) &bull; [thai_mythology.txt](../../data/premade/lore/thai_mythology.txt)
- **Quests (`data/quests/`):** [data/quests/](../../data/quests) &bull; [sample_dungeon.json](../../data/quests/sample_dungeon.json) &bull; [crypt_of_embers.json](../../data/quests/crypt_of_embers.json) &bull; [hub.json](../../data/quests/hub.json) &bull; [_fallback_template.json](../../data/quests/_fallback_template.json) *(plus procedural `*.json` quests rotated on completion)*

### Diagrams, Docs & Archives
- **Draw.io Diagrams (`diagrams/`):** [module_boundaries.drawio.xml](../../diagrams/module_boundaries.drawio.xml) &bull; [combat_engine_flowchart.drawio.xml](../../diagrams/combat_engine_flowchart.drawio.xml) &bull; [exploration_engine_flowchart.drawio.xml](../../diagrams/exploration_engine_flowchart.drawio.xml) &bull; [resolve_attack_flowchart.drawio.xml](../../diagrams/resolve_attack_flowchart.drawio.xml) &bull; [start_game_flowchart.drawio.xml](../../diagrams/start_game_flowchart.drawio.xml) &bull; [system_class_diagram.drawio.xml](../../diagrams/system_class_diagram.drawio.xml) &bull; [system_diagram.drawio](../../diagrams/system_diagram.drawio)
- **IEEE iSAI-NLP 2026 (`docs/conference/`):** [IEEE Xplore (11833420)](https://ieeexplore.ieee.org/abstract/document/11833420) &bull; [DOI: `10.1109/iSAI-NLP71652.2026.11833420`](https://doi.org/10.1109/iSAI-NLP71652.2026.11833420) &bull; [IEEE_Paper39_Final_Manuscript.pdf](../conference/IEEE_Paper39_Final_Manuscript.pdf) &bull; [IEEE_Paper39_Responses_to_Reviewers.pdf](../conference/IEEE_Paper39_Responses_to_Reviewers.pdf) &bull; [iSAI-NLP_39_Certificate.pdf](../conference/iSAI-NLP_39_Certificate.pdf) &bull; [iSAI-NLP_39_Certificate.jpg](../conference/iSAI-NLP_39_Certificate.jpg) &bull; [39-presentation.pdf](../conference/39-presentation.pdf) &bull; [39-presentation.pptx](../conference/39-presentation.pptx) &bull; [iSAI_NLP_2026_Speaking_Script_and_QA_Defense.md](../conference/iSAI_NLP_2026_Speaking_Script_and_QA_Defense.md) &bull; [iSAI_NLP_2026_Stage_Script_and_QA_Booklet.pdf](../conference/iSAI_NLP_2026_Stage_Script_and_QA_Booklet.pdf)
- **Thesis Docs (`docs/`):** [Senior Thesis Report (TH)](../อ.โซ่-อ.ปอ-AI%20DM-FinalSenior.pdf) &bull; [Thesis_Final.pdf](../Thesis_Final.pdf) &bull; [65340500046_Poster.pdf](../65340500046_Poster.pdf) &bull; [Implementation Report (TH)](../รายงานการดำเนินงาน_DUALPATH_CORE.pdf)
- **Historical Archive (`archive/`):** [old_docs/](../../archive/old_docs) &bull; [phase2_demo/](../../archive/phase2_demo) ([demo_day.py](../../archive/phase2_demo/demo_day.py)) &bull; [progress_2/](../../archive/progress_2) &bull; [references/](../../archive/references)

---

## 2. Evaluation Suites & Blind Playtests

### A. 90-Scenario System Suite (`evaluation/system_suite/`)
- Generator: [generate_master_suite.py](../../evaluation/system_suite/generate_master_suite.py) -> builds [master_scenario_suite.json](../../evaluation/system_suite/master_scenario_suite.json) (`90` scenarios across Categories `A`–`H` = `360` checks).
- Runner: [comprehensive_runner.py](../../evaluation/system_suite/comprehensive_runner.py) — runs deterministic `unittest.mock` seeds, captures per-category CSVs, latency reports, `trace_log.json`, and baseline comparison (`architecture_run_2026-05-21_06-09-33` `98.6%` vs `baseline_run_2026-05-21_06-15-05` `46.0%`; repaired live verification `architecture_run_2026-12-13_22-44-34`: **100.0%** across all `90/90` scenarios / `360/360` checks with `0` errors).
- Diagnostics: [error_analyzer.py](../../evaluation/system_suite/error_analyzer.py) — classifies trace logs into severity-tagged failure buckets.
- Legacy combat benchmark: [evaluation_runner.py](../../evaluation/combat/evaluation_runner.py) &bull; [scenario_suite.json](../../evaluation/combat/scenario_suite.json).

### B. Blind A/B Human Pilot Logs (`playtest/`)
- [20260514_01_causal_victory.txt](../../playtest/20260514_01_causal_victory.txt)
- [20260528_02_veteran_victory.txt](../../playtest/20260528_02_veteran_victory.txt)
- [20260528_03_causal_victory.txt](../../playtest/20260528_03_causal_victory.txt)
- [20260528_04_tactical_defeat.txt](../../playtest/20260528_04_tactical_defeat.txt)
- [20260528_05_tactical_victory.txt](../../playtest/20260528_05_tactical_victory.txt)
- [20260528_06_veteran_victory.txt](../../playtest/20260528_06_veteran_victory.txt)

---

## 3. Automated Test Suite (`tests/`, 207 `pytest` Cases — 206 offline + 1 live)

Run inside `.venv`: `source .venv/bin/activate && pytest tests -q`

| Test File | What It Verifies |
| :--- | :--- |
| [test_abilities.py](../../tests/test_abilities.py) | `Pray` charges, combo `Pray + Attack`, `Smite` on hit, combo early break |
| [test_architecture_modules.py](../../tests/test_architecture_modules.py) | Modular package imports, `rag_service.py` stub removal, `game_loop.py` facade size, and re-export identity parity across `engine`, `logic`, `router`, and `ui` |
| [test_auto_loot.py](../../tests/test_auto_loot.py) | Enemy inventory transfer and clearing on `VICTORY` |
| [test_consumables.py](../../tests/test_consumables.py), [test_consumables2.py](../../tests/test_consumables2.py) | `USE` item grounding, healing, cure, self-damage |
| [test_debug_mode.py](../../tests/test_debug_mode.py) | Verbose math trace & `DEBUG_MODE` toggle |
| [test_dungeon_generator.py](../../tests/test_dungeon_generator.py) | 100-dungeon cross-difficulty playability simulation, boss difficulty scaling, key-lock/one-way verifier checks, poisoned-LLM protection |
| [test_dungeon_objects_and_hub_life.py](../../tests/test_dungeon_objects_and_hub_life.py) | Traps (spot/trigger/search/disarm/Last Stand), Locked Chests (`pick`/`force`/trap/2-attempt jam), Blessing Shrines + delve `temp_buffs` (`RulesEngine` + roundtrip + clears), 40-seed generator & `crypt_of_embers`, Guildhall NPCs (`TALK` -> `Varek`/`Bram`/`Lyra`), 3-stage Campaign Quest Chain (`+200 XP`, `+150g`, `Champion of the Guild`), TOON room `objects:` & `convert_npc_context`, and `FORCE_COLOR=1` ANSI alignment |
| [test_dynamic_items.py](../../tests/test_dynamic_items.py) | Path B item consumption via `consumed_item` |
| [test_exploration_router.py](../../tests/test_exploration_router.py) | Regex intent router, `QuestLoader`, `visited` vs `cleared`, REST/MOVE guardrails |
| [test_memory_and_lore.py](../../tests/test_memory_and_lore.py) | Expanded `25/30` memory limits, pinned prologue, scoped clues, `JOURNAL` routing, `PUZZLE_ATTEMPT` Pass-2 context, condition persistence |
| [test_multi_enemy.py](../../tests/test_multi_enemy.py) | Multi-enemy boss+minions spawning, TOON `valid_enemy_ids` anti-hallucination routing, zone melee/AoE bomb (`A-19`) math, `InitiativeQueue` & Path B ID targeting |
| [test_flee.py](../../tests/test_flee.py) | Contested `Flee` roll & zone proximity bonuses |
| [test_heroic_inspiration.py](../../tests/test_heroic_inspiration.py) | Heroic Inspiration fairness & edge-case regression suite: `is_hero_actor()` non-hero guard, prompt-gaming regex & `?` blocks, `DC >= 12` / synergy `DC >= 10` thresholds, `[y/N]` keep-higher Advantage rerolls & zero self-refund across `Creative`, `Pre-Combat`, `Puzzle`, `Attack`, `Spell` (`raw_rolls`), `Pray`, `Saving Throw`, `Last Stand` (`UNCONSCIOUS` Nat 20), `Chest` & `Trap Perception`, mid-combat resume cooldown, Hub Rescue / Quest Victory cooldown resets, `[INSPIRATION_WORTHY]` tag stripping, and strict worst-case `<= 76`-column UI panel widths |
| [test_interactive_loops.py](../../tests/test_interactive_loops.py) | End-to-end Hub/Exploration/Combat loop execution (`journal`, `[1..N]` quick-exits, Fog-of-War `map`, `help`, save preview, ANSI/plain box alignment, puzzle gates, mid-combat `Continue`) + adversarial QA regression guards |
| [test_nl_choice_and_ux.py](../../tests/test_nl_choice_and_ux.py) | Conversational natural-language menu selectors (`parse_yes_no`, `is_cancel_phrase`, `match_numbered_choice`), Quest Board matching & under-level warning loop, inline Quartermaster Shop buy/sell, proactive Heroic Inspiration invocations (`"use my inspiration and attack e1"`, Exploration/Pre-Combat Advantage), and main/recap menu phrasing |
| [test_pacified.py](../../tests/test_pacified.py) | `PACIFIED` condition handling in `EnemyAI` and victory loop |
| [test_pre_combat.py](../../tests/test_pre_combat.py) | Pre-Combat Standoff: disposition/DC scaling, Scout/Rep perks, Pass-1 shortcuts, Stealth/Parley XP bypasses, Arbiter gold/item anti-exploit guardrails, Surprise Round initiative & `+5` Hit/`+3` Dmg lifecycle, `Pull Back`/`Continue` rewind, `hp_gained`, and Save Preview `quest_id` lookup |
| [test_persistence.py](../../tests/test_persistence.py) | `DataManager` JSON save/load roundtrip and state migration |
| [test_playtest_round3_fixes.py](../../tests/test_playtest_round3_fixes.py) | 7-agent live playtest fixes: Paladin `Smite` ability & miss refund, full-HP heal guard, consumable-in-ABILITY redirect, `debug_mode: false`, zero-turn combat fast commands, no premature `ROUND N+1` or `Dead (UNCONSCIOUS)`, `DEFEAT` `combat_memory` clear, Hub `story_memory` continuity, and strict `<= 76`-col rendering across `BANNER`, `main_menu`, `recap_menu`, `dm_speech`, `render_hub_dashboard`, `render_dashboard` (multi-foe), `render_campaign_arc_banner`, `render_dungeon_map`, `render_exploration_dashboard`, and `render_journal` (`###` stripped) |
| [test_progression_and_merchant.py](../../tests/test_progression_and_merchant.py) | XP thresholds, 6-class level-up skills, combat/puzzle/quest payouts, Hub Merchant catalog & upgrade/sell guards, `load_settings`, `crypt_of_embers`, ANSI alignment |
| [test_prologue.py](../../tests/test_prologue.py) | `LLMService.generate_prologue()` beat output |
| [test_puzzle_and_enemies.py](../../tests/test_puzzle_and_enemies.py) | `EnemyFactory` scaling, `required_item` / `grants_item`, `PUZZLE_ATTEMPT`, schema checks |
| [test_qa_deepseek_fixes.py](../../tests/test_qa_deepseek_fixes.py) | QA & DeepSeek audit regression suite: Pass-1 `local_intent` (`0`-token routing, `from X to Y`, throwables, impossible stunts & `Smite` combo rider + `503` offline fallback), Path B `consumed_gold` & clamped `on_success_damage`, creative `PACIFIED` Parley-parity rewards, `Pray` hostile smite (`4/short_rest`) & engine heal/full-HP blocks, Pre-Combat whole-word nature classification & `CHARGE` costs, `resolve_spell` Far disadvantage & Nat 20/1 checks, `focus` class gate, `Unconscious` status, same-zone `MOVE`, cleared puzzle & full-HP `REST` guards, temp log isolation, Lv.10 Quick Battle scaling, and protected template safety |
| [test_qa_fixes_and_balance.py](../../tests/test_qa_fixes_and_balance.py) | P0–P3 regression coverage: Quick Battle / resume recovery, Unicode digits, null JSON, damped scaling + enemy dice + Mage ranged `spell_bonus`, `MOVE+CAST`, `Mana Potion`, full-HP potion guard, TOON `gold`/sanitization, Tier-2 trade-in & starter gear guard, Exploration `back`/`USE`/rest cap & full-strength guard/puzzle-gated loot, ANSI `panel` alignment & bestiary tag check |
| [test_qa_audit_round2.py](../../tests/test_qa_audit_round2.py) | Round-2 8-agent audit regressions: stale `player` rebind after combat (chest/shrine persistence), Arbiter prompt-injection guardrails (DC clamp, condition whitelist, unowned item, over-gold bribe), single-line ANSI-safe TOON decode + `cannot_afford` + `completed_chapters`, mid-quest `restart` block + Quick Battle auto-spawn, empowered `Spells` vs cantrips, melee range refunds, AoE saves, `STUNNED`/`CURE` guards, `MOVE+FLEE` collapse, Unicode-digit targets, Nat 1 miss, `PRONE`/`RESTRAINED` AI, named chest/shrine selection, router/NPC/agent guards, Rogue/Ranger kits, Tier-3 shop, Lv.7/9 progression, atomic persistence & TUI wrapping |
| [test_saving_throws_and_death_saves.py](../../tests/test_saving_throws_and_death_saves.py) | `PHYS/MENT/SOC` Saving Throws, Nat 1/20 & half-damage rules, Boss/Brute even-round specials, 1x/combat Last Stand rally & Hub Rescue, ANSI alignment |
| [test_tactics_and_boss_ai.py](../../tests/test_tactics_and_boss_ai.py) | Tactical Defense (`DEFEND`/`DODGE` `+4 AC`, `2d20` Save Advantage, `MOVE + DEFEND` combos, negation/anti-FP guards & full stance cleanup), `TacticianAgent` TOON Boss AI + guardrail clamping, 2-beat Charge -> Unleash telegraphs & zone dodge, Crit/`Smoke Bomb`/`Pray`/Creative interrupts (incl. wrong-target isolation), Phase-2 Enrage (`<= 50% HP`), save/resume persistence, conditional TOON emission & `<= 76`-col UI widths |
| [test_quest_generation.py](../../tests/test_quest_generation.py) | 7-layer quest schema validation, BFS reachability, fallback loading |
| [test_toon_bidirectional.py](../../tests/test_toon_bidirectional.py) | `TOONConverter.decode()` edge cases (`null`, booleans, ints, arrays) |
| [test_ux_polish.py](../../tests/test_ux_polish.py) | Playtest UX polish: inline Hero rename (`[2]`) with 0 extra LLM calls & custom onboarding skip, single-per-player-turn combat dashboard, semicolon/comma trinket splitting & `CharacterAgent` normalization, `✦` styled world lore headings, and uniform 76-column `panel()`/`dm_speech()` widths |
| [test_world_flags_and_climax.py](../../tests/test_world_flags_and_climax.py) | Climax Moral Choices, `ChroniclerAgent` TOON parsing/offline fallback & real `LLMService` wiring, handcrafted Campaign Ch. I–III dilemmas, natural-language verdict routing (anti-ordinal-hijack & cancel/gibberish guards), prompt-injection & anti-Inspiration-farming defense, `reputation` `[-3..+3]` clamping & `world_flags` cap/dedup/scrubbing, TOON newline-injection defense, Shop `-10%`/`+10%` & anti-arbitrage invariant, Pre-Combat `+1 Trusted`/`+1 Dread` stacking, crash-resume & `Ctrl+C` recovery, and extreme-emoji `<= 76`-col UI widths |
| [test_mock.py](../../tests/test_mock.py), [test_wraps.py](../../tests/test_wraps.py) | Small standalone `unittest.mock` utility snippets (no `def test_*` functions) |
