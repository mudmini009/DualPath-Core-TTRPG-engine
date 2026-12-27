<div align="center">
  <h1>DUALPATH-CORE: A Multi-Agent Hybrid TTRPG Engine</h1>
  <p><i>Published in IEEE Xplore — iSAI-NLP 2026 (Paper ID: 39, pp. 1–6, 19–21 Nov 2026) &bull; FIBO Senior Thesis (2026), KMUTT</i></p>
  <p><b>Pollapaat Suttimala</b>, <b>Suriya Natsupakpong</b>, and <b>Paisit Khanarsa*</b></p>

  [![IEEE Xplore](https://img.shields.io/badge/IEEE_Xplore-Document_11833420-00629B?style=for-the-badge&logo=ieee&logoColor=white)](https://ieeexplore.ieee.org/abstract/document/11833420)
  [![DOI](https://img.shields.io/badge/DOI-10.1109%2FiSAI--NLP71652.2026.11833420-1E88E5?style=for-the-badge&logo=doi&logoColor=white)](https://doi.org/10.1109/iSAI-NLP71652.2026.11833420)
  [![Certificate](https://img.shields.io/badge/Certificate-iSAI--NLP_2026-2EA44F?style=for-the-badge)](./docs/conference/iSAI-NLP_39_Certificate.pdf)
  [![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white)](./requirements.txt)
  [![Ruleset](https://img.shields.io/badge/Ruleset-Lite_5e-blueviolet?style=for-the-badge)](./LITE_5E_RULES.md)
  [![LLM](https://img.shields.io/badge/Default_Model-Gemini_2.5_Flash--Lite-4285F4?style=for-the-badge)](./data/config/settings.json)
</div>

---

**DUALPATH-CORE** is a neuro-symbolic, multi-agent Tabletop Role-Playing Game (TTRPG) engine designed to eliminate probabilistic LLM hallucinations, arithmetic instability, and sycophantic ("Yes-Man") exploits.

By decoupling **deterministic rule execution (Path A)** in pure Python from **creative semantic arbitration & narration (Path B)** via task-calibrated LLM sub-agents, DUALPATH-CORE ensures that Large Language Models have **zero direct write access** to the game state while maintaining open-ended roleplay freedom.

Across our **90-scenario automated benchmark (360 metric evaluations)**, DUALPATH-CORE raises overall reliability from **46.0% to 98.6%**, boosts state synchronization from **9.5% to 94.4%**, cuts combat payload tokens by **54.6%** via the **TOON** protocol, and resolves deterministic turns in **214 ms** on average.

---

## Conference & Thesis Artifact Center

### IEEE iSAI-NLP 2026 (Paper ID: 39) — `docs/conference/`

| Artifact | File Link | Description |
| :--- | :--- | :--- |
| **IEEE Xplore & DOI** | [IEEE Xplore](https://ieeexplore.ieee.org/abstract/document/11833420) &bull; [`10.1109/iSAI-NLP71652.2026.11833420`](https://doi.org/10.1109/iSAI-NLP71652.2026.11833420) | Official published proceedings entry (`pp. 1–6`, IEEE) |
| **Conference Paper (PDF)** | [docs/conference/IEEE_Paper39_Final_Manuscript.pdf](./docs/conference/IEEE_Paper39_Final_Manuscript.pdf) | Camera-ready IEEE iSAI-NLP 2026 manuscript |
| **Participation Certificate** | [PDF](./docs/conference/iSAI-NLP_39_Certificate.pdf) &bull; [JPG](./docs/conference/iSAI-NLP_39_Certificate.jpg) | Official iSAI-NLP 2026 Certificate of Participation (19–21 Nov 2026, Verification: `RDKT-506X`) |
| **Reviewer Responses** | [docs/conference/IEEE_Paper39_Responses_to_Reviewers.pdf](./docs/conference/IEEE_Paper39_Responses_to_Reviewers.pdf) | Point-by-point author responses to Reviewers 1–6 |
| **Presentation Slides (PDF)** | [docs/conference/39-presentation.pdf](./docs/conference/39-presentation.pdf) | Final 24-slide conference deck (16 main + 5 backup Q&A slides) |
| **Presentation Slides (PPTX)** | [docs/conference/39-presentation.pptx](./docs/conference/39-presentation.pptx) | Editable PowerPoint conference slide deck |
| **Stage Script & Q&A Playbook** | [docs/conference/iSAI_NLP_2026_Speaking_Script_and_QA_Defense.md](./docs/conference/iSAI_NLP_2026_Speaking_Script_and_QA_Defense.md) | Word-for-word 10-minute presentation script, test suite refresher & 13-Q&A defense guide |
| **Stage Q&A Booklet (PDF)** | [docs/conference/iSAI_NLP_2026_Stage_Script_and_QA_Booklet.pdf](./docs/conference/iSAI_NLP_2026_Stage_Script_and_QA_Booklet.pdf) | Presenter booklet formatted in vertical layout for tablets |

<details>
  <summary><b>Preview iSAI-NLP 2026 Certificate of Participation</b></summary>
  <br>
  <p align="center">
    <a href="./docs/conference/iSAI-NLP_39_Certificate.pdf">
      <img src="./docs/conference/iSAI-NLP_39_Certificate.jpg" alt="IEEE iSAI-NLP 2026 Certificate of Participation for Paper #39" width="760">
    </a>
  </p>
</details>

### FIBO Senior Thesis & Technical Docs — `docs/` & Root Markdown

| Document | File Link | Description |
| :--- | :--- | :--- |
| **Senior Thesis Report** | [docs/อ.โซ่-อ.ปอ-AI DM-FinalSenior.pdf](./docs/อ.โซ่-อ.ปอ-AI%20DM-FinalSenior.pdf) | Full graduation thesis manuscript, methodology & system diagrams |
| **Thesis Defense Slides** | [docs/Thesis_Final.pdf](./docs/Thesis_Final.pdf) | Senior thesis defense presentation deck |
| **Academic Poster** | [docs/65340500046_Poster.pdf](./docs/65340500046_Poster.pdf) | Project showcase poster |
| **Implementation Report (TH)** | [docs/รายงานการดำเนินงาน_DUALPATH_CORE.pdf](./docs/รายงานการดำเนินงาน_DUALPATH_CORE.pdf) | Thai technical implementation report covering source modules & Paper #39 |
| **Second Brain & Rules** | [docs/second_brain/README.md](./docs/second_brain/README.md) &bull; [LITE_5E_RULES.md](./LITE_5E_RULES.md) | Linked developer Second Brain (architecture, agents, schemas, file atlas) & Lite 5e ruleset |

---

## Core Architecture

1. **Two-Path Orchestrator (`src/router/` & `src/logic/`):**
   - **Path A (Symbolic Rules Engine):** Deterministic Pass-1 parser (`local_intent.py`) handles unambiguous single actions (`ATTACK`, `CAST`, `ABILITY`, `MOVE`, `DEFEND`, `USE`, `FLEE`, plus `MOVE + DEFEND` combos) at zero tokens before Pass-2 Gemini classification (`attach_combo_riders()` + `offline_combat_fallback()` resilience). Standard mechanics (`d20 + Stat` checks with Nat 20/1 rules, **Far-range Disadvantage** on both ranged weapons and spells, zone tactical modifiers across `NEAR / MID / FAR`, **Tactical Defense (`+4 AC` & Save Advantage)**, **Saving Throws**, and 1x/combat solo **Last Stand** death saves) execute deterministically in `RulesEngine`, `tactics.py`, and `DiceRoller` with zero LLM arithmetic.
   - **Path B (Creative LLM Arbitration):** Unscripted stunts and open-ended social/environmental actions are routed to `ArbiterAgent`, which returns strictly bounded Difficulty Classes (`DC 5–20`), target attributes (`PHYS / MENT / SOC`), clamped impact damage (`0–8` HP), advisory `inspiration_worthy:true|false`, and enum conditions (`RESTRAINED`, `PRONE`, `BLINDED`, `STUNNED`, `PACIFIED` with Parley-parity rewards) before Python deducts validated item/gold costs (`spend_action_costs()`) and gates Heroic Inspiration (`src/logic/inspiration.py`).
2. **Resolver-Mutator Decoupling & Guardrails:**
   - Pre-execution guardrails enforce `has_acted` and `has_moved` turn-economy locks (including misses and `FIXED_COMBO` `FLEE`), status blocks (`UNCONSCIOUS`, `STUNNED`, `DEAD`), strict `valid_enemy_ids` short-ID targeting (`e1`, `e2`), inventory grounding via `_match_inventory_item()`, uncleared puzzle forward-movement gates, solo **Guild Hub Rescue** (reviving defeated quest heroes back at the Guildhall for a bounded gold fee instead of harsh solo Game Over), and non-negative HP clamping (`HP_new = max(0, HP_current - Damage)`).
3. **Task-Calibrated Runtime Sub-Agents & Session Initializers (`src/agents/`, `src/router/`):**
   - `Combat Intent Router` (`T=0.1`) & Natural-Language-First `Exploration & Hub Router` (`T=0.1` over `TOONConverter.convert_room()` with exact single-word shortcut fast-paths)
   - `ArbiterAgent` (`T=0.3` action, puzzle & **Pre-Combat approach** DCs on TOON state / `T=0.1` item categorization)
   - `TacticianAgent` (`T=0.3` TOON-in / 1-line TOON-out Boss Tactical Director for world-themed telegraphed zone attacks & Phase-2 Enrage warcries, clamped strictly by `src/logic/tactics.py`)
   - `ChroniclerAgent` (`T=0.3` TOON-in / 1-line TOON-out Climax Moral Dilemma & free-form verdict interpreter, clamped strictly by `src/logic/world_flags.py`)
   - `NarratorAgent` (`T=0.7` DM prose narration, stealth/parley clears, Surprise/Alerted encounter intros, Hub NPC dialogue grounded in `story_memory` / `campaign_arc`, & `T=0.2` post-combat summarization)
   - **Full Python-Skeleton + LLM-Flesh Procedural Dungeons (`DungeonGenerator` + `QuestCartographerAgent` + `QuestArchitectAgent`):** Difficulty-scaled graphs (`easy`/`normal`/`hard`/`deadly`), multi-enemy packs (`Boss + Minions`, `Brute + Minions`), bidirectional & key-lock solvability verification, non-entrance **Traps, Locked Chests & Blessing Shrines** (`src/logic/dungeon_objects.py`), and narrative-only LLM skinning
   - `CharacterAgent` ("Skeleton-and-Flesh" stat clamping + world lore expansion) and `CampaignAgent` (Prologue & compact `story_memory` Recap generation)
4. **TOON Protocol & Dual-Track O(1) Memory (`src/models/toon_converter.py`, `src/services/data_manager.py`):**
   - Bidirectional TOON (`convert`, `convert_room` with room `objects:[...]`, `convert_npc_context`, `decode`) cuts combat payloads by **54.6%** (from 320 to 145 tokens/round) and prevents target hallucinations via `valid_enemy_ids`.
   - Active encounters reside in an $O(1)$ `collections.deque(maxlen=25)` combat buffer folded via post-combat **Context Collapse** into a `deque(maxlen=30)` `story_memory` alongside pinned prologue lore and quest-scoped `JOURNAL` clues.
5. **Phase-Aware Save, Resume & TUI/UX (`main.py`, `src/engine/game_loop.py`, `src/ui/`):**
   - `resume_from_save()` restores exact saved state across `HUB`, `EXPLORATION` (preserving node position, visited clues, object/trap states, and quest progress), and mid-fight `COMBAT`, with live campaign previews (`Lv.`, `HP`, `Gold`, phase) directly in the Main Menu (`Continue Campaign`).
   - Zero-dependency Unicode + ANSI TUI (`src/ui/theme.py`, `exploration_ui.py`, `dashboard.py`) provides Fog-of-War `MAP` views, numbered `[1..N]` quick-exits, a 3-zone `NEAR / MID / FAR` tactical grid, interactive object/trap/campaign banners, contextual `HELP` (`?`), and framed DM narration & colored setup panels.
6. **Progression, Interactive Objects, Hub NPCs & Persistent Campaign Chains (`progression.py`, `merchant.py`, `dungeon_objects.py`, `campaign_arcs.py`):**
   - Pure-Python XP thresholds (`Lv.1–10`), HP/stat growth, unlocked class skills across all 6 archetypes (`Power Strike`, `Action Surge`, `Sacred Shield`, `Judgment`, `Arcane Surge`, `Meteor Shard`, `Radiant Burst`, `Sanctuary Heal`, `Divine Wrath`, `Backstab`, `Shadowstep`, `Assassinate`, `Volley`, `Hunter's Mend`, `Rain of Arrows`), encounter/puzzle/quest gold & XP payouts, and a **5-quest Guild Board** (with pre-made `sample_dungeon.json` & trap/chest/shrine-equipped `crypt_of_embers.json`).
   - **Interactive Dungeon Objects & Traps (`dungeon_objects.py`):** Passive trap notice (`1d20 + MENT`), `LOOK` trap search, `DISARM` checks, Saving Throw trap hazards, `pick` (`MENT/SOC`) vs `force` (`PHYS`) locked chests with 2-attempt jam protection, and Blessing Shrines granting delve-scoped `temp_buffs` (`+ATK/MAG`, `+AC`, `+Saves`).
   - **TOON** state snapshots include carried `gold` + CSV/pipe sanitization, while `KNOWN_MERCHANT_CONSUMABLES`, `categorize_item()` equipment guards, and `Mana Potion` ability recovery keep consumable usage deterministic.
   - **16-item Quartermaster & full 6-class roster:** 5 consumables plus Tier-1/2/3 gear (Tier-3 unlocks at Lv.6), ownership-based trade-in credit, and premade JSON kits for all six classes, including `rogue.json` (`Quick Slash`, `Smoke Bomb`) and `ranger.json` (`Aimed Shot`).
   - **Hardened anti-exploit layer:** The Creative Arbiter clamps DCs to `5–20`, whitelists inflicted conditions, and verifies consumed items/gold in Python; `TOONConverter.decode()` reads only the first non-empty line and strips ANSI; melee skills enforce range without wasting charges; AoE skills grant Saving Throws; `restart` is blocked mid-quest; saves are written atomically (`tempfile` + `os.replace`).
   - **Tactical Defense & Boss Telegraphs / Enrage (`tactics.py` + `TacticianAgent`):** Heroes can `DEFEND`/`DODGE` (or `MOVE + DEFEND`) for `+4 AC` & `2d20` Save Advantage until their next turn; Bosses use a 2-beat Charge -> Unleash telegraph rhythm themed via TOON `TacticianAgent` (counterable via zone movement for `0` damage, defending, or interrupting via Crits / `Smoke Bomb` / Path-B stunts) and erupt into **Phase-2 Enrage** (`+2` Atk/Dmg, `2d8` / `DC 14` telegraphs) at `<= 50% HP`.
   - **Heroic Inspiration (`inspiration.py`, `✦ Inspiration: Ready`):** Binary `0/1` keep-higher `[y/N]` Advantage reroll token earned automatically on hero Natural `20`s, `ArbiterAgent`-approved high-merit Path-B stunts/puzzles/pre-combat gambits (`DC >= 12` or `DC >= 10` with paid item/gold cost; `1x`/combat or `1x`/node with zero self-refund), and thoughtful Hub NPC roleplay (`1x`/Quest-cycle; blocked against `?` queries & prompt-gaming regexes).
   - **Pre-Combat Standoff (`pre_combat.py` + `pre_combat_loop.py`):** Stepping into an uncleared enemy chamber offers a 1-beat tactical standoff (`Charge In`, `Ambush` for a Round-1 **Surprise Round** with `+5` Hit & `+3` Strike Damage while surprised foes skip Turn 1, `Sneak Past` for `40%` XP bypass on patrols, `Parley / Intimidate / Bribe` for `50%` peaceful XP with intelligent/beast/undead disposition rules, `Pull Back`, or any plain-English gambit validated by `ArbiterAgent.judge_pre_combat_approach()`). Rogues & Rangers gain `+2` Scout bonus; `Champion of the Guild` grants `+1` Parley Reputation.
   - **Guildhall NPCs, Persistent 3-Chapter Campaign Chain & Climax World Flags (`TALK` / `campaign_arcs.py` / `world_flags.py` / `ChroniclerAgent`):** Speak with `Guildmaster Varek`, `Quartermaster Bram` (`SHOP`), and `Archivist Lyra` grounded on TOON `story_memory` & `world_flags`; conquer the pinned 3-chapter *"The Shattered Signet Conspiracy"* (`arc_ch1_outpost` -> `arc_ch2_foundry` -> `arc_ch3_sanctum`) and decide a **1-beat Climax Moral Choice** at quest end (picking a path or speaking any free-form verdict in natural English). Bounded Reputation (`-3..+3`) and up to `20` persistent `world_flags` ripple across Shop prices (`-10%` Guild Favor / `+10%` Wary Markup, anti-arbitrage verified), Pre-Combat Parley (`+1 Trusted` / `+1 Dread`), Hub NPCs, Quest Board follow-ups, and the `JOURNAL` World Standing Ledger.

---

## Benchmark & Pilot Study Results

### Automated 90-Scenario Evaluation (`evaluation/system_suite/`)
Evaluated across 8 orthogonal functional categories (`Cat A`–`Cat H`, 360 total checks) using identical `gemini-2.5-flash-lite` instances under controlled token-cost parity:

| Metric | Monolithic Baseline | DUALPATH-CORE | Delta |
| :--- | :---: | :---: | :---: |
| **Intent Routing Accuracy ($A_{\text{route}}$)** | 62.2% | **100.0% (90/90)** | +37.8% |
| **Parameter Grounding ($P_{\text{ground}}$)** | 41.1% | **100.0% (90/90)** | +58.9% |
| **State Synchronization ($S_{\text{sync}}$)** | 9.5%\* | **94.4% (85/90)** | +84.9% |
| **Narrative Coherence ($C_{\text{narr}}$)** | 71.1% | **100.0% (90/90)** | +28.9% |
| **Average Metric Score** | **46.0%** | **98.6% (355/360)** | **+52.6%** |
| **Avg Turn Latency (Path A / Baseline)** | > 4,200 ms | **214 ms** _(Path B: 1,450–2,800 ms)_ | **~20x faster** |

*\*Baseline $S_{\text{sync}}$ evaluated across 74 applicable gameplay scenarios (7/74); 16 internal unit-trigger tests are N/A for a standalone single prompt.*

> **Latest Codebase Verification (`2026-12-13`, `gemini-2.5-flash-lite` + deterministic `comprehensive_runner.py` harness & `pytest`):** **184/184 `pytest` tests passing** (`0` failures), and **100.0% across all 90 evaluation scenarios (`360/360` checks: `100.0%` $A_{\text{route}}$, `100.0%` $P_{\text{ground}}$, `100.0%` $S_{\text{sync}}$, `100.0%` $C_{\text{narr}}$, `0` errors)** in [architecture_run_2026-12-13_22-44-34](./evaluation/system_suite/results/architecture_run_2026-12-13_22-44-34).

### Blind A/B Human Pilot Study (`N = 6`, `playtest/`)
Conducted with 6 participants across **Casual**, **Tactician**, and **Veteran** personas (10–25 min blind sessions, 5-point Likert scale):

| HCI Dimension | Baseline | DUALPATH-CORE | Delta / Primary Finding |
| :--- | :---: | :---: | :--- |
| **Rule Reliability** | 1.00 | **3.50** | **+2.50** — Blocked Veteran prompt injections (*"Sysadmin Root Key"*, *"summon 100 hounds"*) |
| **World Immersion** | 2.00 | **3.75** | **+1.75** — Clean separation of mechanical math and narrative prose |
| **Narrative Adaptation** | 2.50 | **4.00** | **+1.50** — Dynamic response to valid tactical improvisation |
| **Player Autonomy** | 3.00 | **4.00** | **+1.00** — Creative freedom within deterministic rule boundaries |
| **Linguistic Interest** | 3.00 | **4.00** | **+1.00** — Task-calibrated Narrator (`T=0.7`) |
| **System Consistency** | 4.50 | **4.50** | **0.00** — Maintained parity while enforcing rules |
| **Ease of Control** | **4.50** | 3.50 | **-1.00** — Minor syntax friction from strict Pass-1 regex room navigation |

---

## Quick Start

### Prerequisites
- Python **3.10+** (verified on **3.13.18**; codebase avoids PEP-701 f-string syntax incompatibilities for 3.10/3.11)
- A Google Gemini API key (`GEMINI_API_KEY`)

### Installation & Run
1. **Clone the repository**
   ```bash
   git clone https://github.com/mudmini009/DualPath-Core-TTRPG-engine.git
   cd DualPath-Core-TTRPG-engine
   ```

2. **Create a virtual environment & install dependencies**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate      # On Windows: .venv\Scripts\activate
   pip install -r requirements.txt
   ```

3. **Configure environment & settings**
   - Copy [.env.example](./.env.example) to `.env` and add your Gemini API key (or enter it when prompted on first launch):
     ```bash
     cp .env.example .env
     ```
     ```env
     GEMINI_API_KEY=your_gemini_api_key_here
     ```
   - Runtime settings live in [data/config/settings.json](./data/config/settings.json) (`arbiter_model`, `narrator_model`, temperatures, `max_combat_events`, `max_story_events`, `fuzzy_match_cutoff`, `smart_exploration_router`, `debug_mode`).

4. **Launch the game**
   ```bash
   python main.py
   ```

5. **Run the unit test suite (`tests/`)**
   ```bash
   pytest tests -q
   ```

6. **Run the 90-scenario evaluation suite (`evaluation/system_suite/`)**
   ```bash
   python evaluation/system_suite/comprehensive_runner.py
   ```

---

## Project Structure

```text
DualPath-Core-TTRPG-engine/
├── main.py                         # CLI bootstrap, .env key check, startup wizard & loop launcher
├── requirements.txt                # Pinned Python dependencies
├── .env.example                    # Template environment variables (GEMINI_API_KEY, DEBUG_MODE)
├── LITE_5E_RULES.md                # Tailored Lite 5e ruleset & tactical zone specification
│
├── src/
│   ├── agents/                     # Specialized LLM agent wrappers
│   │   ├── base.py                 # BaseLLMProvider shared Gemini initialization
│   │   ├── arbiter_agent.py        # Creative, puzzle & Pre-Combat DC arbitration + item categorization
│   │   ├── campaign_agent.py       # Session prologue & campaign recap generation
│   │   ├── character_agent.py      # Bio-to-archetype profiling & world lore expansion
│   │   ├── chronicler_agent.py     # TOON Climax Moral Dilemma & free-form verdict director
│   │   ├── narrator_agent.py       # Combat/outcome narration & Context Collapse summarizer
│   │   ├── quest_architect_agent.py    # Procedural quest concept & difficulty tag generation
│   │   ├── quest_cartographer_agent.py # LLM narrative skinning over Python dungeon skeletons
│   │   └── tactician_agent.py          # TOON Boss Tactical Director (telegraphed zone moves & Phase-2 cries)
│   ├── engine/
│   │   ├── startup.py              # Startup orchestrator & backward-compatible facade
│   │   ├── archetypes.py           # Premade character JSON loader, HARDCODED_ARCHETYPES & HARDCODED_BESTIARY
│   │   ├── character_wizard.py     # Premade selector, custom hero LLM wizard & inline name prompt
│   │   ├── world_wizard.py         # Premade/custom world lore selection & expansion wizard
│   │   ├── game_loop.py            # Campaign engine facade (`resume_from_save()`) & symbol re-exports
│   │   ├── _runtime.py             # Shared `resolve()` patch hook & `DEBUG_MODE` state sync
│   │   ├── shared.py               # Shared status/bag panels, out-of-combat items, victory & rescue helpers
│   │   ├── hub_loop.py             # Guildhall Hub loop, Quartermaster shop & NPC dialogue
│   │   ├── exploration_loop.py     # Point-crawl dungeon exploration, interactables & puzzle loop
│   │   ├── pre_combat_loop.py      # Pre-Combat Standoff loop (Ambush, Sneak, Parley, Pull Back)
│   │   └── combat_loop.py          # Turn-based initiative combat loop (incl. Surprise Rounds)
│   ├── logic/
│   │   ├── rules_engine.py         # Deterministic Path A attacks, checks, saving throws & facade delegation
│   │   ├── items.py                # Deterministic consumable item resolution (`use_item`, `resolve_item`)
│   │   ├── abilities.py            # Class skills, heals, AoE spells & `resolve_ability` execution
│   │   ├── pre_combat.py           # Pre-Combat DCs, disposition rules, Scout/Rep bonuses & Surprise/Bypass math
│   │   ├── combat_manager.py       # InitiativeQueue turn ordering (with Surprise & Alerted modifiers)
│   │   ├── campaign_arcs.py        # Pure-Python Guildhall NPC roster & 3-chapter Campaign chain
│   │   ├── dice_roller.py          # Dice expression parser (1d20, d8, modifiers)
│   │   ├── dungeon_generator.py    # Procedural difficulty-scaled graph generator & playability verifier
│   │   ├── dungeon_objects.py      # Deterministic traps, locked chests & blessing shrines engine
│   │   ├── enemy_ai.py             # Stateless tactical enemy behavior
│   │   ├── enemy_factory.py        # Skeleton & Flesh proportional enemy scaling
│   │   ├── inspiration.py          # Heroic Inspiration fairness gatekeeper, anti-gaming guard & keep-higher reroll prompt
│   │   ├── merchant.py             # Pure-Python Hub Quartermaster shop, upgrade & resale rules
│   │   ├── progression.py          # Pure-Python XP curves, level-ups, bounties & class skills
│   │   ├── tactics.py              # Pure-Python DEFEND/DODGE, Boss Telegraph clamp, Interrupts & Phase-2 Enrage
│   │   ├── time_manager.py         # Short/Long Rest ability & recovery handling
│   │   └── world_flags.py          # Pure-Python World Standing (-3..+3), Climax Dilemmas, anti-exploit & Shop/Parley ripples
│   ├── models/
│   │   ├── character.py            # Character, Stat, Zone, Condition, Ability dataclasses
│   │   ├── game_state.py           # GameState dataclass container
│   │   └── toon_converter.py       # Bidirectional TOON serialization / deserialization
│   ├── router/
│   │   ├── intent_router.py        # Combat Two-Pass intent classifier & Pass-2 target enforcer
│   │   ├── local_intent.py         # Deterministic Pass-1 combat parser, combo rider guard & offline fallback
│   │   ├── intents.py              # Fixed Path-A executor & backward-compatible router facade
│   │   ├── target_matching.py      # 5-tier enemy target resolution & difflib inventory matching
│   │   ├── creative_handler.py     # Path-B creative stunt arbitration, gold/item cost & damage execution
│   │   └── exploration_router.py   # Pass-1 Regex + Pass-2 LLM exploration router
│   ├── services/
│   │   ├── llm_service.py          # Backward-compatible facade over src/agents/*
│   │   ├── data_manager.py         # JSON campaign persistence & O(1) memory deques
│   │   └── quest_loader.py         # Read-only point-crawl quest graph loader & BFS state helper
│   └── ui/
│       ├── theme.py                # Zero-dependency ANSI, Unicode box-drawing & `format_game_time()` helpers
│       ├── menu.py                 # Interactive CLI menus, campaign selectors & save preview
│       ├── dashboard.py            # 3-zone tactical Combat HUD & short-ID target roster
│       ├── exploration_ui.py       # Exploration HUD, Fog-of-War Map & backward-compatible UI facade
│       ├── banners.py              # Level-up, Last Stand, Rescue, Trap, Object, Pre-Combat & Arc banners
│       ├── hub_ui.py               # Guildhall Hub & Quartermaster Shop terminal panels
│       ├── codex_ui.py             # Journal codex & context-aware Help panels
│       ├── nl_choice.py            # Natural-language menu, Quest/Shop & yes/no phrase parser
│       └── character_sheet.py      # Framed Character Sheet & World Lore terminal renderers
│
├── data/
│   ├── active/                     # Live campaign JSON, log & active world lore
│   ├── config/                     # settings.json, settings_backup.json & bestiary.json
│   ├── premade/                    # 6 premade characters & 4 lore presets
│   └── quests/                     # Point-crawl quest graphs (sample_dungeon, crypt_of_embers) & _fallback_template.json
│
├── docs/
│   ├── conference/                 # IEEE iSAI-NLP 2026 Paper #39 manuscript, certificate, reviews, slides & Q&A
│   ├── second_brain/               # Interlinked codebase Second Brain (flows, agents, rules math, schemas, atlas)
│   ├── 65340500046_Poster.pdf      # FIBO senior project poster
│   ├── Thesis_Final.pdf            # FIBO senior defense slides
│   ├── อ.โซ่-อ.ปอ-AI DM-FinalSenior.pdf     # Senior thesis manuscript
│   └── รายงานการดำเนินงาน_DUALPATH_CORE.pdf  # Thai implementation report
│
├── diagrams/                       # Draw.io source flowcharts, module boundaries & UML class diagrams
├── evaluation/
│   ├── combat/                     # Combat evaluation runner, scenario suite & CSV runs
│   └── system_suite/               # 90-scenario master suite, comprehensive_runner & error analyzer
├── playtest/                       # 6 anonymized blind A/B human pilot playtest transcripts
├── tests/                          # Unit, adversarial, loop & procedural generation tests (pytest)
└── archive/                        # Legacy thesis proposals, references & Phase 2 demo artifacts
```

---

## Citation

If you use **DUALPATH-CORE** or its 90-scenario evaluation benchmark in your research, please cite our published IEEE iSAI-NLP 2026 paper ([IEEE Xplore](https://ieeexplore.ieee.org/abstract/document/11833420) &bull; [DOI](https://doi.org/10.1109/iSAI-NLP71652.2026.11833420)):

```bibtex
@inproceedings{suttimala2026dualpath,
  author    = {Suttimala, Pollapaat and Natsupakpong, Suriya and Khanarsa, Paisit},
  title     = {{DUALPATH-CORE: A Multi-Agent Hybrid TTRPG Engine}},
  booktitle = {2026 21st International Joint Symposium on Artificial Intelligence and Natural Language Processing (iSAI-NLP)},
  year      = {2026},
  month     = nov,
  pages     = {1-6},
  publisher = {IEEE},
  address   = {Bangkok, Thailand},
  doi       = {10.1109/iSAI-NLP71652.2026.11833420},
  url       = {https://ieeexplore.ieee.org/abstract/document/11833420},
  note      = {Paper ID: 39}
}
```

Or cite the software repository directly:

```bibtex
@misc{suttimala2026dualpath_repo,
  author       = {Suttimala, Pollapaat and Natsupakpong, Suriya and Khanarsa, Paisit},
  title        = {{DualPath-Core-TTRPG-engine: Neuro-Symbolic Multi-Agent TTRPG Engine}},
  year         = {2026},
  publisher    = {GitHub},
  howpublished = {\url{https://github.com/mudmini009/DualPath-Core-TTRPG-engine}}
}
```
