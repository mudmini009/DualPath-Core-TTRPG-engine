# 03 — Rules Engine & Combat Math

[&larr; 02 Agents & Routers](./02_Agents_Routers_and_Prompts.md) &bull; [Hub](./README.md) &bull; [04 Data Models, TOON & Memory &rarr;](./04_Data_Models_TOON_and_Memory.md)

Linked Code: [src/logic/rules_engine.py](../../src/logic/rules_engine.py) &bull; [src/logic/dice_roller.py](../../src/logic/dice_roller.py) &bull; [src/logic/progression.py](../../src/logic/progression.py) &bull; [src/logic/merchant.py](../../src/logic/merchant.py) &bull; [src/router/intents.py](../../src/router/intents.py) &bull; [src/logic/combat_manager.py](../../src/logic/combat_manager.py) &bull; [src/logic/enemy_ai.py](../../src/logic/enemy_ai.py) &bull; [src/logic/enemy_factory.py](../../src/logic/enemy_factory.py) &bull; [src/logic/time_manager.py](../../src/logic/time_manager.py)

---

## 1. Dice Parser (`src/logic/dice_roller.py`)

`roll(expression: str)` parses `^(\d+)?d(\d+)([+-]\d+)?$` and returns a stateless dictionary:
- `expression`, `rolls` (list of raw die values), `modifier`, `total`
- `is_critical`: `sides == 20 and 20 in rolls`
- `is_fumble`: `sides == 20 and 1 in rolls`

---

## 2. Combat Resolution Math (`src/logic/rules_engine.py`)

### A. Physical / Weapon Attack (`RulesEngine.resolve_attack`)

```mermaid
flowchart TD
    Start["resolve_attack(attacker, target, attack_type, ability_name)"] --> Gate{"Attacker STUNNED/UNCONSCIOUS/DEAD or Target DEAD?"}
    Gate -- Yes --> Reject["Return is_hit=False (Blocked)"]
    Gate -- No --> Dist["Distance = abs(zone_idx(attacker) - zone_idx(target))"]
    Dist -->|"melee & distance > 0"| FailRange["Return is_hit=False ('out of melee range')"]
    Dist -->|"Valid Range"| Mod["tactical_bonus = +5 (target impaired) / -5 (attacker BLINDED or RESTRAINED)"]
    Mod -->|"ranged & distance >= 2"| Disadv["Roll 1d20+bonus TWICE, take lower"]
    Mod -->|"distance < 2 or melee"| NormalRoll["Roll 1d20+bonus ONCE"]
    Disadv --> HitCheck{"is_crit (Nat 20) OR total >= target.ac?"}
    NormalRoll --> HitCheck
    HitCheck -- Miss --> MissOut["Return is_hit=False, damage=0"]
    HitCheck -- Hit --> DmgDice["Crit doubles dice count; roll class weapon dice + stat (+ 2d8 if Smite)"]
    DmgDice --> Mutate["Clamp >= 0 -> target.take_damage(damage) (hp = max(0, hp-dmg))"]
```

**Class Weapon & Damage Scaling Table (`resolve_attack`):**

| Attacker Role | Attack Type | Stat Used | Normal Damage Dice | Critical Hit Dice | Bonus |
| :--- | :--- | :--- | :--- | :--- | :--- |
| `Fighter` | Melee | `PHYS` | `1d8 + PHYS` | `2d8 + PHYS` | — |
| `Paladin` | Melee | `PHYS` | `2d6 + PHYS` | `4d6 + PHYS` | `+ 2d8` radiant if `ability_name == "Smite"` *(charge spent ONLY on hit!)* |
| `Cleric` | Melee | `PHYS` | `1d8 + PHYS` | `2d8 + PHYS` | — |
| `Mage` | Ranged / Default | `MENT` | `1d10 + MENT` | `2d10 + MENT` | — |
| `Mage` | Melee (`attack_type=='melee'`) | `PHYS` | `1d6 + PHYS` | `2d6 + PHYS` | — |
| Any Other / Enemy | Melee / Default | `PHYS` | `1d6 + PHYS` | `2d6 + PHYS` | — |

- **Advantage Sources (`+5` hit bonus):** Target is `STUNNED`, `RESTRAINED`, `UNCONSCIOUS`, `BLINDED`, or `PRONE`.
- **Disadvantage Sources:** Attacker `BLINDED` or `RESTRAINED` gives **`-5`** flat modifier; non-melee `distance >= 2` rolls twice and takes the lower total.
- **Gear Weapon Bonus (`attacker.attack_bonus`):** Added cleanly to both `total_hit_bonus` and `total_bonus` damage when purchased from the Hub Merchant.

### B. Standalone Spell (`RulesEngine.resolve_spell`)
- Always uses `Stat.MENT`, rolls `1d20 + MENT + spell_bonus + tactical_bonus` against `target.ac` with **no** zone-distance disadvantage, and deals `1d10 + MENT + spell_bonus` (`2d10 + MENT + spell_bonus` on Nat 20 crit).

### C. Class Abilities (`RulesEngine.resolve_ability`)
- **`second wind` (Fighter):** Heals `1d10 + 1` HP (clamped at `user.max_hp`).
- **`lay on hands` (Paladin):** Heals `max(1, 1d8 + user.MENT)` HP on `target` (clamped at `target.max_hp`).
- **`pray` (Cleric):** Rolls `1d20 + MENT` vs `DC 13`. If `>= 13`, rolls `max(1, 1d8 + MENT)`: heals non-enemy hero roles or self; otherwise deals radiant damage.
- **Unlocked Level 2–5 Class Skills (`progression.py` -> `resolve_ability(..., enemies=...)`):**
  - *Single-Target Damage:* `power strike` (`2d8 + PHYS + atk`), `action surge` (`2d6 + PHYS + atk` + `+5` self-heal), `judgment` (`2d8 + MENT + spell`), `arcane surge` (`2d8 + MENT + spell`), `radiant burst` (`2d6 + MENT + spell`), `backstab` (`2d8 + PHYS + atk`, `+1d6` vs debuffed foes), `shadowstep` (`1d8 + PHYS + atk` + clears `RESTRAINED`/`PRONE`), `assassinate` (`3d8 + PHYS + atk`), `volley` (`2d6 + PHYS + atk`).
  - *Zone AoE Damage:* `meteor shard` (`2d8 + MENT + spell`), `divine wrath` (`2d8 + MENT + spell`), `rain of arrows` (`2d6 + PHYS + atk`) hit every living enemy in `target.zone`.
  - *Heal & Cleanse:* `sacred shield` (`1d8 + SOC` + cleanses debuffs), `sanctuary heal` (`2d8 + MENT` + cleanses debuffs), `hunter's mend` (`1d10 + MENT`).

### D. Tactical Flee (`RulesEngine.resolve_escape`)
- Contested `PHYS` roll vs closest active enemy (`DEAD`, `UNCONSCIOUS`, `PACIFIED` excluded):
  - Player: `1d20 + player.PHYS`
  - Enemy: `1d20 + closest_enemy.PHYS + proximity_modifier`
  - `proximity_modifier`: **`+5`** if `distance == 0` (`NEAR`-`NEAR`), **`+2`** if `distance == 1`, **`+0`** if `distance >= 2`.
  - Success (`player_total > enemy_total`) exits combat loop immediately; failure consumes turn.

### E. Consumables (`RulesEngine.use_item` / `resolve_item`)

| `effect_type` | Mathematical Effect | Condition Update |
| :--- | :--- | :--- |
| `SMALL_HEAL` / `HEAL` | `+10` HP (clamped to `max_hp`) | Awakens `UNCONSCIOUS -> NORMAL` if `healed > 0` |
| `BIG_HEAL` | `+25` HP (clamped to `max_hp`) | Awakens `UNCONSCIOUS -> NORMAL` if `healed > 0` |
| `CURE` | Resets non-dead/non-unconscious condition to `NORMAL` | `condition -> NORMAL` |
| `DAMAGE` | Explosive/offensive throwables deal `15` HP AoE damage to all living enemies in the targeted enemy's `Zone` (or `15` self-damage only if explicitly targeting self or with no active enemies) | Target enemy enters `UNCONSCIOUS` (`Dead`) if `hp == 0` |
| `NARRATIVE` / `NONE` | Narrative text only; no HP/condition mutation | Unchanged |

---

## 3. Turn Execution & Guardrails (`src/router/intents.py`)

`execute_fixed_action()` + `handle_creative_intent()` enforce Python authority before touching game state:

1. **Ability Pre-Execution Guard & Auto-Targeting:**
   - Verifies named ability exists on `player.abilities` and `current_uses > 0`.
   - Offensive skills (`OFFENSIVE_ABILITIES`) auto-target `active_enemies[0]` if target is omitted or self-targeted; healing skills default to `player` and validate explicit targets BEFORE deducting `1` charge (`Smite` deducts `1` charge only when `resolve_attack()` returns `is_hit == True`); `Pray` treats all non-enemy hero roles as allies.
2. **Action Economy Locks (`has_moved`, `has_acted`, `STUNNED`):**
   - `STUNNED` party members lose their combat turn cleanly in `start_combat_loop` instead of issuing `MOVE`/`FLEE`/`CREATIVE`.
   - `MOVE`: Allowed once per turn (`has_moved`), clamps jump distance cleanly to at most **1 adjacent zone** (`NEAR <-> MID <-> FAR`).
   - `ATTACK`, `ABILITY`, `CAST`, `USE`, and `FLEE`: Set `player.has_acted = True` on execution (even on a miss/failed roll) so `FIXED_COMBO` cannot double-attack on misses or follow an attack with `FLEE`.
3. **5-Tier Enemy Target Resolution (`_find_target`, [intents.py](../../src/router/intents.py)):**
   - Exact ID match (`e1`, `e2`), exact name match, numbered/ordinal match (`"goblin 2"`, `"second goblin"`), substring match, and strict `difflib` typo fallback (`cutoff >= 0.65`). Unmatched explicit targets (`"dragon"`, `"e99"`) return `False` without harming unrelated enemies.
4. **Inventory Grounding (`_match_inventory_item`, `KNOWN_MERCHANT_CONSUMABLES` & `USE`):**
   - Separates `item_name` from `target` (`eN` or `player1`) and rejects invalid explicit enemy targets (`e99`) instead of defaulting to `e1`.
   - Merchant-exclusive items (`Greater Healing Potion`, `Antidote Vial`, `Alchemist Firebomb`) resolve at 0 tokens via `KNOWN_MERCHANT_CONSUMABLES`; all other items categorize via `LLMService.categorize_item`.
   - Matches inventory via exact -> substring -> strict token-guarded `difflib` (`>= 0.72`) so phantom items (`"Elixir of Immortality"`) cannot match `"Elixir of Healing"`.
5. **Path B (`handle_creative_intent`, `lines 314–392`):**
   - Calls `llm_service.get_creative_judgment(...)`.
   - If `allowed == True`: resolves `1d20 + Stat` vs LLM-supplied `dc` (default `10`), optionally applies valid `Condition[condition_str]` enum to target character, removes fuzzy-matched `consumed_item` if lost, and calls `llm_service.narrate_result(...)`.
   - If `allowed == False`: denies action and refunds/preserves consistency without mutating HP or items.

---

## 4. Enemy AI, Enemy Factory & Time Progression

- **`InitiativeQueue` ([combat_manager.py](../../src/logic/combat_manager.py)):** Rolls `1d20 + PHYS` descending at combat start; `advance_turn()` skips `DEAD` / `UNCONSCIOUS` actors and increments `round_number` on wrap.
- **`EnemyAI.take_single_turn(..., round_number=1)` ([enemy_ai.py](../../src/logic/enemy_ai.py)):**
  - Skips if enemy is `DEAD`, `UNCONSCIOUS`, `STUNNED`, or `PACIFIED`.
  - Picks valid targets prioritized by **same zone first**, then **lowest HP** (random tiebreak).
  - Steps **1 zone closer** if `distance > 0`, then on even rounds (`round >= 2`) fires Boss (`Tremor Slam` `PHYS` / `Dread Pulse` `MENT`, `DC 13`) or Brute (`Crushing Sweep` `PHYS`, `DC 12`) saving-throw attacks via `RulesEngine.resolve_saving_throw()`; otherwise calls `RulesEngine.resolve_attack(enemy, target)` if `distance == 0`.
- **Saving Throws & Solo Last Stand (`resolve_saving_throw` / `resolve_last_stand` in `rules_engine.py`, `apply_hub_rescue` in `progression.py`):**
  - `resolve_saving_throw(target, stat, dc, damage=0, half_on_save=True, on_fail_condition=None)`: `1d20 + Stat` vs `DC` (`5..25`; Nat `20` auto-saves, Nat `1` auto-fails); halves (or negates) damage and avoids debuff conditions on save.
  - `resolve_last_stand(character, dc=10)`: 1x/combat flat `1d20` vs `DC` (`10` Easy/Normal, `12` Hard, `13` Deadly) at `0 HP` (`used_last_stand` persisted). Success restores `1 HP / NORMAL`; failure hands off to `apply_hub_rescue()` (`50%` HP, `+4h` via `TimeManager.advance_hours`, `25%` gold fee capped `[10..75]g` or `0g` if broke).
- **`EnemyFactory.create()` ([enemy_factory.py](../../src/logic/enemy_factory.py)):** Scales enemy HP from player `max_hp` (`max(6, ceil(player.max_hp * hp_mult))`):
  - `minion`: `0.4x`, `AC 10`, `1d4`
  - `skirmisher`: `0.7x`, `AC 12`, `1d6`, `["rusty blade"]`
  - `brute`: `1.2x`, `AC 11`, `1d8`, `["heavy weapon"]`
  - `boss`: `2.5x`, `AC 14`, `2d6`, `["boss trophy", "healing potion"]`
- **`TimeManager` ([time_manager.py](../../src/logic/time_manager.py)):**
  - `apply_short_rest`: `+1h`, updates day/phase (`Morning 5–11`, `Afternoon 12–16`, `Evening 17–20`, `Night 21–4`), restores full `max_hp`, resets `SHORT_REST` abilities.
  - `apply_long_rest`: `+8h`, restores full `max_hp`, resets **all** `SHORT_REST` and `LONG_REST` abilities.
  - `advance_turn`: increments `global_state["turn_counter"]`.

---

## 5. Progression & Economy (`progression.py` & `merchant.py`)

- **XP Curve (`XP_THRESHOLDS`, `MAX_LEVEL = 10`):** `Lv.2: 100`, `Lv.3: 250`, `Lv.4: 450`, `Lv.5: 700`, ..., `Lv.10: 2700`. Every level-up grants class `hp_per_level` (`+3` to `+5`), restores full `hp` and ability charges, applies milestone stat points (`+1 PHYS/MENT/SOC`), and unlocks/upgrades class skills (`CLASS_PROGRESSION`).
- **Payouts (`award_xp_and_gold`):**
  - *Combat:* `calculate_encounter_rewards(enemies, difficulty)` sums per-archetype XP/gold (`minion 20/8`, `skirmisher 35/14`, `brute 55/22`, `boss 120/55`) scaled by difficulty (`easy 0.85x`, `normal 1.0x`, `hard 1.3x`, `deadly 1.6x`).
  - *Puzzle:* `calculate_puzzle_reward(base_dc)` grants `25 + 5 * max(0, dc - 10)` XP and `10 + 2 * max(0, dc - 10)` gold.
  - *Quest Bounty:* `calculate_quest_bounty(difficulty)` awards `easy 40 XP / 35g`, `normal 75 XP / 65g`, `hard 130 XP / 115g`, `deadly 200 XP / 180g`.
- **Hub Quartermaster (`src/logic/merchant.py`):**
  - `MERCHANT_CATALOG` fixes prices (`20g–160g`) and level gates (`Lv.1–3`) across 4 consumables (`Healing Potion`, `Greater Healing Potion`, `Antidote Vial`, `Alchemist Firebomb`) and 7 permanent gear upgrades (`weapon`, `focus`, `armor`, `relic_hp` groups tracked via `global_state["purchased_upgrades"]` so Tier 2 cleanly supersedes Tier 1 without stacking exploits).
  - `sell_item()` computes deterministic resale values while blocking sale of quest key items (`key`, `seal`, `signet`, `sigil`, etc.) and permanent upgrades.
