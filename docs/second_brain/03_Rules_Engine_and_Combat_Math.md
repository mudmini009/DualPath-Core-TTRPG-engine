# 03 — Rules Engine & Combat Math

[&larr; 02 Agents & Routers](./02_Agents_Routers_and_Prompts.md) &bull; [Hub](./README.md) &bull; [04 Data Models, TOON & Memory &rarr;](./04_Data_Models_TOON_and_Memory.md)

Linked Code: [src/logic/rules_engine.py](../../src/logic/rules_engine.py) ([items.py](../../src/logic/items.py), [abilities.py](../../src/logic/abilities.py)) &bull; [src/logic/pre_combat.py](../../src/logic/pre_combat.py) &bull; [src/logic/dice_roller.py](../../src/logic/dice_roller.py) &bull; [src/logic/progression.py](../../src/logic/progression.py) &bull; [src/logic/merchant.py](../../src/logic/merchant.py) &bull; [src/router/intents.py](../../src/router/intents.py) ([target_matching.py](../../src/router/target_matching.py), [creative_handler.py](../../src/router/creative_handler.py)) &bull; [src/logic/combat_manager.py](../../src/logic/combat_manager.py) &bull; [src/logic/enemy_ai.py](../../src/logic/enemy_ai.py) &bull; [src/logic/enemy_factory.py](../../src/logic/enemy_factory.py) &bull; [src/logic/time_manager.py](../../src/logic/time_manager.py)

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
| `Fighter` / `Cleric` / `Rogue` / `Ranger` | Melee / Default | `PHYS` | `1d8 + PHYS` | `2d8 + PHYS` | `+ attack_bonus` gear |
| `Paladin` | Melee | `PHYS` | `2d6 + PHYS` | `4d6 + PHYS` | `+ attack_bonus`, `+ 2d8` radiant if `ability_name == "Smite"` *(spent ONLY on hit!)* |
| `Mage` | Ranged / Default | `MENT` | `1d10 + MENT` | `2d10 + MENT` | `+ spell_bonus` focus gear |
| `Mage` | Melee (`attack_type=='melee'`) | `PHYS` | `1d6 + PHYS` | `2d6 + PHYS` | `+ attack_bonus` gear |
| `Minion` | Melee | `PHYS` | `1d4 + PHYS` | `2d4 + PHYS` | — |
| `Skirmisher` | Melee | `PHYS` | `1d6 + PHYS` | `2d6 + PHYS` | — |
| `Brute` | Melee | `PHYS` | `1d8 + PHYS` | `2d8 + PHYS` | — |
| `Boss` | Melee | `PHYS` | `1d10 + PHYS` | `2d10 + PHYS` | — |
| Any Other | Melee / Default | `PHYS` | `1d6 + PHYS` | `2d6 + PHYS` | — |

- **Advantage Sources (`+5` hit bonus):** Target is `STUNNED`, `RESTRAINED`, `UNCONSCIOUS`, `BLINDED`, or `PRONE`.
- **Disadvantage Sources:** Attacker `BLINDED` or `RESTRAINED` gives **`-5`** flat modifier; non-melee `distance >= 2` rolls twice and takes the lower total.
- **Gear Weapon Bonus (`attacker.attack_bonus`):** Added cleanly to both `total_hit_bonus` and `total_bonus` damage when purchased from the Hub Merchant.

### B. Standalone Spell (`RulesEngine.resolve_spell`)
- Always uses `Stat.MENT`, rolls `1d20 + MENT + spell_bonus + tactical_bonus` against `target.ac` (**with Far-range Disadvantage — rolling twice and taking the lowest when `distance >= 2`**, matching ranged weapon attacks), and deals `1d10 + MENT + spell_bonus` (`2d10` on Nat 20 crit) as an at-will cantrip. With `empowered=True` (a `CAST` that spends a `Spells` charge, or `ABILITY Spells` via `resolve_ability`) it deals `2d8 + MENT + spell_bonus` (`4d8` on crit). Shrine `temp_buffs["attack_bonus"]` applies to hit and damage.
- **Natural 1 / 20 Rules:** Both `resolve_attack` and `resolve_spell` treat Nat `1` as an auto-miss and Nat `20` as an auto-hit + crit; `resolve_check` likewise enforces Nat `20` auto-success and Nat `1` auto-failure.
- **Heroic Inspiration Rerolls & Gatekeeper ([inspiration.py](../../src/logic/inspiration.py)):**
  - `resolve_d20_with_inspiration()` integrates into `resolve_attack`, `resolve_spell`, `resolve_check`, `resolve_saving_throw`, `resolve_escape`, `resolve_last_stand`, `pray`, `resolve_pre_combat_roll`, `disarm_trap`, and `interact_chest` (with `_INSPIRATION_PROMPTER` & `_PROACTIVE_INSPIRATION_ACTIVE` ContextVar injection in [_runtime.py](../../src/engine/_runtime.py)).
  - **Proactive Advantage OR Reactive Reroll:** Saying `"use inspiration and ..."` / `"with inspiration ..."` (`prepare_proactive_inspiration()` across Combat, Exploration, and Pre-Combat) strips the invocation cleanly, activates `2d20` keep-higher Advantage (`🎲 [HEROIC ADVANTAGE]`) upfront without confusing the router, and rejects standalone/begging/negated calls safely; otherwise on any failed hero roll when `has_inspiration == True`, `prompt_inspiration_cli` asks via `parse_yes_no` (`reroll`/`yes` vs `save`/Enter) to roll a second `d20` and keep `max(old, new)` (`inspiration_spent=True`, zero same-action self-refund).
  - `try_grant_nat20_inspiration()` awards Inspiration on Nat `20` rolls (`allow_unconscious=True` on `Last Stand`); `try_grant_semantic_inspiration()` enforces `is_hero_actor()`, `not is_prompt_gaming(player_text)`, `DC >= 12` (or `>= 10` with `has_synergy_cost=True`), Hub RP `len >= 20` with no `?`, `1x` per combat / node / quest-cycle cooldowns (`inspiration_combat_awarded`, `inspiration_hub_awarded`, `node["inspiration_awarded"]`), and caller-enforced `not inspiration_spent` guards so spending Inspiration never self-refunds on the same action.

### C. Class Abilities (`RulesEngine.resolve_ability` -> [abilities.py](../../src/logic/abilities.py))
- **`second wind` (Fighter):** Heals `1d10 + 1` HP (refuses hostile enemies and refuses full-HP waste, refunding charge).
- **`lay on hands` (Paladin):** Heals `max(1, 1d8 + user.MENT)` HP on self/allies (refuses hostile enemies and full-HP targets, refunding charge).
- **`pray` (Cleric, `4` uses / Short Rest):** Uses `_is_hostile_target(user, target, enemies)` (`enemies` pool + `_NON_ALLY_ENEMY_ROLES`). Rolls `1d20 + MENT` vs `DC 13`. If `>= 13`, rolls `max(1, 1d8 + MENT)`: heals non-hostile allies (refusing full HP) or deals radiant damage to any hostile enemy (cultists/bandits/undead included).
- **Unlocked Level 2–5 Class Skills (`progression.py` -> `resolve_ability(..., enemies=...)`):**
  - *Single-Target Damage:* `power strike` (`2d8 + PHYS + atk`), `action surge` (`2d6 + PHYS + atk` + `+5` self-heal), `judgment` (`2d8 + MENT + spell`), `arcane surge` (`2d8 + MENT + spell`), `radiant burst` (`2d6 + MENT + spell`), `backstab` (`2d8 + PHYS + atk`, `+1d6` vs debuffed foes), `shadowstep` (`1d8 + PHYS + atk` + clears `RESTRAINED`/`PRONE`), `assassinate` (`3d8 + PHYS + atk`), `volley` (`2d6 + PHYS + atk`).
  - *Zone AoE Damage:* `meteor shard` (`2d8 + MENT + spell`), `divine wrath` (`2d8 + MENT + spell`), `rain of arrows` (`2d6 + PHYS + atk`) hit every living enemy in `target.zone`.
  - *Heal & Cleanse:* `sacred shield` (`1d8 + SOC` + cleanses debuffs), `sanctuary heal` (`2d8 + MENT` + cleanses debuffs), `hunter's mend` (`1d10 + MENT`). Self/ally heal skills enforce hostile-target and full-HP engine guards in [abilities.py](../../src/logic/abilities.py) (`refund_charge=True`).
- **Starter skills:** `quick slash` (Rogue) and `aimed shot` (Ranger) deal `1d8 + PHYS + atk + 2`.
- **Range, teleport & saves:** `power strike`, `action surge`, `backstab`, `assassinate`, `quick slash` return `range_failed` when the user is not in the target's zone; `execute_fixed_action` refunds the charge and the turn. `shadowstep` moves the user into the target's zone. Zone AoE skills call `resolve_saving_throw` per foe (save halves damage). `resolve_ability` adds `temp_buffs["attack_bonus"]` and halves the hit bonus while `BLINDED`.

### D. Tactical Flee (`RulesEngine.resolve_escape`)
- Contested `PHYS` roll vs closest active enemy (`DEAD`, `UNCONSCIOUS`, `PACIFIED` excluded):
  - Player: `1d20 + player.PHYS`
  - Enemy: `1d20 + closest_enemy.PHYS + proximity_modifier`
  - `proximity_modifier`: **`+5`** if `distance == 0` (`NEAR`-`NEAR`), **`+2`** if `distance == 1`, **`+0`** if `distance >= 2`.
  - Success (`player_total > enemy_total`) exits combat loop immediately; failure consumes turn.

### E. Consumables (`RulesEngine.use_item` / `resolve_item` -> [items.py](../../src/logic/items.py))

| `effect_type` | Mathematical Effect | Condition Update |
| :--- | :--- | :--- |
| `SMALL_HEAL` / `HEAL` | `+10` HP (clamped to `max_hp`; blocked at full HP) | Awakens `UNCONSCIOUS -> NORMAL` if `healed > 0` |
| `BIG_HEAL` | `+25` HP (clamped to `max_hp`; blocked at full HP) | Awakens `UNCONSCIOUS -> NORMAL` if `healed > 0` |
| `RESTORE_ABILITY` / `MANA` | `+1` charge to first depleted ability (`Spells` preferred; blocked if all full) | Unchanged |
| `CURE` | Resets non-dead/non-unconscious condition to `NORMAL` (refused, not consumed, when already `NORMAL`) | `condition -> NORMAL` |
| `SMOKE` | `Smoke Bomb`: blinds every living enemy in the engulfed zone | Foes in zone -> `BLINDED` |
| `DAMAGE` | Explosive/offensive throwables deal `15` HP AoE damage to all living enemies in the targeted enemy's `Zone` (or `15` self-damage only if explicitly targeting self or with no active enemies) | Target enemy enters `UNCONSCIOUS` (`Dead`) if `hp == 0` |
| `NARRATIVE` / `NONE` | Narrative text only; no HP/condition mutation | Unchanged |

---

## 3. Turn Execution & Guardrails (`src/router/intents.py` + Submodules)

`execute_fixed_action()` ([intents.py](../../src/router/intents.py)) + `handle_creative_intent()` ([creative_handler.py](../../src/router/creative_handler.py)) + target/inventory matching ([target_matching.py](../../src/router/target_matching.py)) enforce Python authority before touching game state:

1. **Ability Pre-Execution Guard & Auto-Targeting:**
   - Verifies named ability exists on `player.abilities` and `current_uses > 0`.
   - Offensive skills (`OFFENSIVE_ABILITIES`) auto-target `active_enemies[0]` if target is omitted or self-targeted; healing skills default to `player` and validate explicit targets BEFORE deducting `1` charge (`Smite` deducts `1` charge only when `resolve_attack()` returns `is_hit == True`); `Pray` treats all non-enemy hero roles as allies.
2. **Action Economy Locks & 1-Turn Condition Decay (`has_moved`, `has_acted`, `STUNNED`/`PRONE`/`BLINDED`):**
   - `STUNNED` combatants skip 1 turn and recover to `NORMAL` afterwards; `PRONE` and `BLINDED` clear at the end of the affected combatant's turn (`MOVE` also stands up from `PRONE`).
   - `MOVE`: Allowed once per turn (`has_moved`), clamps jump distance cleanly to at most **1 adjacent zone** (`NEAR <-> MID <-> FAR`), and returns `False, None` without burning `has_moved` when already in the target zone.
   - `ATTACK`, `ABILITY`, `CAST`, `USE`, and `FLEE`: Melee attacking an adjacent enemy (`distance == 1`) auto-advances 1 zone when `!has_moved`; melee from 2 zones away fails **without** spending `has_acted`; invalid/full-capacity `USE` preserves both the item and `has_acted`.
3. **5-Tier Enemy Target Resolution (`_find_target`, [target_matching.py](../../src/router/target_matching.py)):**
   - Exact ID match (`e1`, `e2`), exact name match, numbered/ordinal match (`"goblin 2"`, `"second goblin"`), substring match, and strict `difflib` typo fallback (`cutoff >= 0.65`). Both `ATTACK` and `FIXED_COMBO` `CAST` resolve `target` / `attack_target`; unmatched explicit targets (`"dragon"`, `"e99"`) return `False`.
4. **Inventory Grounding (`_match_inventory_item`, `KNOWN_MERCHANT_CONSUMABLES` & `USE`):**
   - Separates `item_name` from `target` (`eN` or `player1`) and rejects invalid explicit enemy targets (`e99`) instead of defaulting to `e1`.
   - Standard & merchant consumables (`Healing Potion`, `Health Potion`, `Greater Healing Potion`, `Mana Potion`, `Antidote Vial`, `Antidote`, `Alchemist Firebomb`) resolve at 0 tokens via `KNOWN_MERCHANT_CONSUMABLES`; equipment keywords (`staff`, `sword`, `armor`, etc.) return non-consumable `NONE` at 0 tokens; custom consumables categorize via `LLMService.categorize_item`.
   - Matches inventory via exact -> substring -> strict token-guarded `difflib` (`>= 0.72`) so phantom items (`"Elixir of Immortality"`) cannot match `"Elixir of Healing"`.
5. **Path B (`handle_creative_intent`, [creative_handler.py](../../src/router/creative_handler.py)):**
   - Calls `llm_service.get_creative_judgment(...)`.
   - If `allowed == True`: resolves `1d20 + Stat` vs LLM-supplied `dc` (default `10`), optionally applies valid `Condition[condition_str]` enum to target character, applies clamped `on_success_damage` (`0..8`) on physical/burning hits, sanitizes short IDs (`e1`, `e2`) into natural enemy names, and calls `llm_service.narrate_result(...)`.
   - **Shared Cost Deduction (`spend_action_costs` in [pre_combat.py](../../src/logic/pre_combat.py)):** Removes matched `consumed_item` AND actually deducts validated `consumed_gold` bribes (`player.gold`), matching Pre-Combat cost enforcement.
   - **Guardrails (Arbiter + defense-in-depth here):** `dc` clamped to `5..20`; `on_success_damage` clamped to `0..8`; conditions whitelisted to `RESTRAINED/PRONE/BLINDED/STUNNED/PACIFIED`; a `consumed_item` not in inventory, or a bribe above carried `gold`, is rejected in Python.
6. **Other combat guards:** `STUNNED` players keep their item on `USE`; `MOVE+FLEE` combos collapse to `FLEE`; `RESTRAINED` decays after 1 turn; `restart` only works in the Hub/Quick Battle; Quick Battle auto-spawns scaled foes via `ensure_quick_battle_enemies`.

---

## 4. Enemy AI, Enemy Factory & Time Progression

- **`InitiativeQueue` ([combat_manager.py](../../src/logic/combat_manager.py)):** Rolls `1d20 + PHYS` (`+enemy_init_bonus` when `"enemy_alerted"`, default `+3`) descending at combat start (`get_current_actor()` returns `None` cleanly if all combatants are down). When `surprise_party=True`, conscious party members precede enemies cleanly in Round 1 (`Surprise!`); `advance_turn()` skips `DEAD` / `UNCONSCIOUS` / `PACIFIED` actors and increments `round_number` on wrap.
- **Pre-Combat Approach & Surprise Math ([pre_combat.py](../../src/logic/pre_combat.py)):**
  - `classify_encounter_nature()`: uses whole-word regex matching (`re.findall(r"[a-z]+", ...)`) to classify foes into `"intelligent"`, `"beast"`, or `"undead"` without substring false positives (`"Pirate"`/`"Battlemage"` != beast) and flags `is_boss` (`sneak_allowed = not is_boss`, `parley_allowed = nature != "undead"`).
  - `compute_pre_combat_dcs()`: scales `ambush_dc` (`8–18`), `sneak_dc` (`8–17`), and `parley_dc` (`9–19`) from max enemy `MENT`/`SOC`, multi-enemy `+1`, Boss (`+2/+3`), Beast (`+1` Parley), and difficulty modifier (`easy:-1 .. deadly:+2`).
  - `get_pre_combat_bonus()` & `resolve_pre_combat_roll()`: grants **Rogue/Ranger `+2 Scout`** on `AMBUSH`/`SNEAK` (`PHYS`), **`Champion of the Guild` `+1 Guild Rep`** on `PARLEY` (`SOC`), and World Standing **`+1 Trusted`** (`rep >= +2`) or **`+1 Dread`** (`rep <= -2`) on `PARLEY` (`SOC`) via `get_reputation_parley_bonus()` (stacking cleanly with title perks), with Nat 20 auto-success / Nat 1 auto-fail.
  - `apply_pre_combat_outcome()`: `AMBUSH` success grants `ambush_surprise` (Round-1 `temp_buffs["surprise_advantage"]=1`: **`+5` Hit Advantage + `+3` Strike Damage** across `resolve_attack`, `resolve_spell`, and damaging skills; enemies gain `temp_buffs["surprised"]=1` skipping Turn 1); `SNEAK` success clears non-boss nodes (`cleared_by="stealth"`, `40%` XP); `PARLEY` success marks foes `PACIFIED` (`cleared_by="parley"`, `50%` XP, deducts validated gold bribe, refused if unaffordable); any `CHARGE` or Gambit consumes validated items/gold via `spend_action_costs()`; any failed Stealth/Parley leaves offered gold unspent and starts combat with `enemy_alerted` (`+3` enemy Initiative).
- **`EnemyAI.take_single_turn(..., round_number=1, tactician_plan=None, telegraph_mode=False)` ([enemy_ai.py](../../src/logic/enemy_ai.py)) & Tactical Boss Core ([tactics.py](../../src/logic/tactics.py)):**
  - Skips if enemy is `DEAD`, `UNCONSCIOUS`, `STUNNED` (clears to `NORMAL` afterwards), or `PACIFIED` (clearing any active `telegraph`).
  - **`DEFEND` / `DODGE` (`apply_defend_stance` / `clear_defend_stance`):** Grants `defend_ac_bonus=+4` (`resolve_attack` & `resolve_spell`) + `defend_save_adv=1` (`2d20` keep-higher Advantage on the next Saving Throw in `resolve_saving_throw`) until the hero's next turn starts (also cleared on `STUNNED` skip, `FLEE`, `VICTORY`, and `DEFEAT`).
  - **Boss 2-Beat Telegraphs & Interrupts (`telegraph_mode=True` in `combat_loop.py`):** Consults `TacticianAgent.plan_boss_turn()` in TOON (or themed offline defaults) gated by `validate_boss_plan()` (`>= 2`-round cooldown, whitelisted zones/stats/conditions, Phase-1 `2d6`/DC `13` -> Phase-2 `2d8`/DC `14`). Turn N locks `boss.telegraph` onto `target_zone`; Turn N+1 unleashes via `resolve_boss_telegraph_unleash()` (`0` damage if hero moved out of `target_zone`). Shattered cleanly by Nat 20 Crits (`Attack`/`Spell`/`Pray`), `Smoke Bomb` blinding, or Path-B stunts targeting the Boss (`try_interrupt_telegraph`).
  - **Phase-2 Boss Enrage (`check_and_trigger_enrage`):** Triggers once when a living Boss drops `<= 50% Max HP`, adding `+2` Attack/Damage, upgrading telegraphs (`2d8`/DC `14`), unlocking an immediate Phase-2 charge (`enrage_telegraph_ready`), shaking off `PRONE`/`RESTRAINED` once, and rendering `render_boss_enrage_banner()` with `TacticianAgent.generate_boss_enrage_cry()`.
  - Picks valid targets prioritized by **same zone first**, then **lowest HP** (random tiebreak); a `PRONE` enemy spends movement standing up; a `RESTRAINED` enemy cannot change zones; Brutes still trigger even-round `Crushing Sweep` saves.
- **Saving Throws & Solo Last Stand (`resolve_saving_throw` / `resolve_last_stand` in `rules_engine.py`, `apply_hub_rescue` in `progression.py`):**
  - `resolve_attack()`, `resolve_spell()`, and `resolve_ability()` apply delve buff modifiers from `player.temp_buffs` (`attack_bonus` on both hit and damage rolls, defender `ac_bonus`, plus Turn-1 `surprise_advantage` adding `+5` hit & `+3` strike damage), with Shrine buffs cleared upon Quest Victory, `EXIT_HUB`, Hub Rescue, or Long Rest and `surprise_advantage` expiring at end of Turn 1.
  - `resolve_saving_throw(target, stat, dc, damage=0, half_on_save=True, on_fail_condition=None)`: refuses already `DEAD`/`UNCONSCIOUS` targets; otherwise `1d20 + Stat + temp_buffs['save_bonus']` vs `DC` (`5..25`; Nat `20` auto-saves, Nat `1` auto-fails); halves (or negates) damage and avoids debuff conditions on save.
  - `resolve_last_stand(character, dc=10)`: refuses `DEAD` targets; 1x/combat flat `1d20` vs `DC` (`10` Easy/Normal, `12` Hard, `13` Deadly) at `0 HP` (`used_last_stand` persisted). Success restores `1 HP / NORMAL`; failure hands off to `apply_hub_rescue()` (`50%` HP, `+4h` via `TimeManager.advance_hours`, clears `temp_buffs`, `25%` gold fee capped `[10..75]g` or `0g` if broke).
- **`EnemyFactory.create()` ([enemy_factory.py](../../src/logic/enemy_factory.py)):** Uses damped solo scaling (`effective_hp = min(max_hp, 20) + max(0, max_hp - 20) * 0.45`, clamped `>= 6`):
  - `minion`: `0.35x`, `AC 10`, `1d4`
  - `skirmisher`: `0.65x`, `AC 12`, `1d6`, `["rusty blade"]`
  - `brute`: `1.05x`, `AC 11`, `1d8`, `["heavy weapon"]`
  - `boss`: `1.65x`, `AC 13`, `1d10`, `["boss trophy", "healing potion"]`
- **`TimeManager` ([time_manager.py](../../src/logic/time_manager.py)):**
  - `apply_short_rest`: `+1h`, updates day/phase (`Morning 5–11`, `Afternoon 12–16`, `Evening 17–20`, `Night 21–4`), skips `DEAD`, restores **50% Max HP**, clears non-dead conditions -> `NORMAL`, resets `SHORT_REST` abilities.
  - `apply_long_rest`: `+8h`, skips `DEAD`, restores **100% Max HP**, clears non-dead conditions -> `NORMAL`, clears delve `temp_buffs`, resets **all** `SHORT_REST` and `LONG_REST` abilities.
  - `advance_turn`: increments `global_state["turn_counter"]`.

---

## 5. Progression & Economy (`progression.py` & `merchant.py`)

- **XP Curve (`XP_THRESHOLDS`, `MAX_LEVEL = 10`):** `Lv.2: 100`, `Lv.3: 250`, `Lv.4: 450`, `Lv.5: 700`, ..., `Lv.10: 2700`. Every level-up grants class `hp_per_level` (`+3` to `+5`), restores full `hp` and ability charges, applies milestone stat points across all 6 classes (`Lv.2–10`, 9 points total, `+1 PHYS/MENT/SOC`), and unlocks/upgrades class skills (`CLASS_PROGRESSION`).
- **Payouts (`award_xp_and_gold`):**
  - *Combat:* `calculate_encounter_rewards(enemies, difficulty)` sums per-archetype XP/gold (`minion 20/8`, `skirmisher 35/14`, `brute 55/22`, `boss 120/55`) scaled by difficulty (`easy 0.85x`, `normal 1.0x`, `hard 1.3x`, `deadly 1.6x`).
  - *Puzzle:* `calculate_puzzle_reward(base_dc)` grants `25 + 5 * max(0, dc - 10)` XP and `10 + 2 * max(0, dc - 10)` gold.
  - *Quest Bounty:* `calculate_quest_bounty(difficulty)` awards `easy 50 XP / 35g`, `normal 75 XP / 65g`, `hard 130 XP / 115g`, `deadly 200 XP / 180g`.
- **Hub Quartermaster (`src/logic/merchant.py`):**
  - `MERCHANT_CATALOG` (16 items) fixes base prices (`20g–400g`) and level gates (`Lv.1–6`) across 5 consumables (`Healing Potion`, `Greater Healing Potion`, `Antidote Vial`, `Alchemist Firebomb`, `Mana Potion`) and 11 permanent gear upgrades in `weapon`, `focus` (**restricted to spellcasters `Mage`, `Cleric`, `Paladin`**), `armor`, `relic_hp` groups (tracked via `global_state["purchased_upgrades"]`), including `Heartstone Amulet (+10 Max HP)` (`280g`, Lv.5) and Tier-3 `Mythril Edge (+3)` / `Astral Conduit (+3)` (`360g`) and `Dragonscale Ward (+3 AC)` (`400g`) at Lv.6. `get_effective_price()` credits only the tier the player actually owns in that group.
  - `sell_item()` computes deterministic resale values while blocking sale of quest key items (`key`, `seal`, `signet`, `sigil`, etc.), permanent upgrades, and starter weapons/armor.

---

## 6. Interactive Dungeon Objects & Persistent Campaign Chains (`dungeon_objects.py` & `campaign_arcs.py`)

- **Traps ([dungeon_objects.py](../../src/logic/dungeon_objects.py)):**
  - `TRAP_DIFFICULTY_SCALE` fixes DCs, dice & rewards across `easy` (`11/11/11`, `1d4+1`, `+15 XP/+5g`), `normal` (`12/12/12`, `1d6+2`, `+25 XP/+8g`), `hard` (`13/14/14`, `1d8+3`, `+35 XP/+12g`), and `deadly` (`14/15/15`, `2d6+3`, `+45 XP/+15g`).
  - `check_trap_on_entry()`: rolls `1d20 + MENT` vs `detect_dc`; miss immediately triggers `RulesEngine.resolve_saving_throw(..., half_on_save=True)`.
  - `reveal_room_trap()` exposes hidden traps on `LOOK`; `disarm_trap()` rolls `1d20 + max(PHYS, MENT)` vs `disarm_dc` (fail triggers Saving Throw).
- **Locked Treasure Chests (`interact_chest`):**
  - `CHEST_DIFFICULTY_SCALE` fixes `lock_dc` / `force_dc`, trap probability (`0.25–0.75`), gold ranges (`12–75g`), loot pools, and XP (`20–60`).
  - `pick` rolls `1d20 + max(MENT, SOC)` vs `lock_dc`; `force` rolls `1d20 + PHYS` vs `force_dc`. Failed attempts trigger any armed chest trap once (`trapped=False`, `PHYS` Saving Throw); **2 failed attempts** jam the lock (`broken=True`).
- **Blessing Shrines (`interact_shrine`):**
  - Rolls `1d20 + max(MENT, SOC)` vs `DC 10` across `Shrine of Valor` (`+2 attack_bonus`), `Shrine of Aegis` (`+2 ac_bonus`), `Shrine of Clarity` (`+2 save_bonus` + `+1` ability charge), and `Shrine of Renewal` (`+2 save_bonus` + `50%` HP + cleanse).
  - Non-fumble failure grants minor favor (`+1` buff / `+5 HP`, `+5 XP`); Nat `1` triggers `1d4` psychic backlash (`MENT` Save vs `DC 10`). Buffs persist across Short Rests and clear on Hub Rescue, Long Rest, `EXIT_HUB`, and Quest Victory.
- **Persistent Campaign Arcs & Guildhall NPCs ([campaign_arcs.py](../../src/logic/campaign_arcs.py)):**
  - `HUB_NPCS`: `Guildmaster Varek`, `Quartermaster Bram`, and `Archivist Lyra` (resolved cleanly via `match_npc()`).
  - `CAMPAIGN_CHAPTERS`: 3 sequential chapters (`arc_ch1_outpost` `easy`, `arc_ch2_foundry` `normal`, `arc_ch3_sanctum` `hard`) tracked in `global_state["campaign_arc"]`. `advance_campaign_arc()` unlocks the next stage and grants **Arc Finale Rewards** (`CAMPAIGN_FINALE_XP = 200`, `CAMPAIGN_FINALE_GOLD = 150`, and permanent title **`Champion of the Guild`**) upon Chapter III completion.
- **Climax Moral Choices & World Flags ([world_flags.py](../../src/logic/world_flags.py)):**
  - `CAMPAIGN_CLIMAX_DILEMMAS` owns handcrafted Chapter I–III crossroads (`spared_outpost_courier`/`executed_outpost_courier`, `purged_blighted_forge`/`siphoned_blighted_forge`, `shattered_signet_crown`/`claimed_signet_throne`), while side quests clamp `ChroniclerAgent` TOON via `validate_generated_dilemma()` (stripping hallucinated LLM payout tags and enforcing `+1 rep/+20 XP` noble vs `-1 rep/+40g` ruthless).
  - `validate_custom_verdict()` classifies free-form English verdicts, blocks meta/gold/stat/Inspiration prompt injections via `_VERDICT_EXPLOIT_RE` (`0g`, `0 XP`, `0 rep`, `rp_worthy=False`), requires `>= 4` unique words + Chronicler `rp_worthy:true` before granting Heroic Inspiration, and allowlists finale titles (`_ALLOWED_CLIMAX_TITLES`).
  - `apply_climax_outcome()` clamps `global_state["reputation"]` to `[-3..+3]` (`Feared`..`Revered`) and deduplicates up to `20` `world_flags`. `get_shop_price_multiplier()` applies `-10%` (`rep >= +2`, anti-arbitrage verified: every discounted buy price stays strictly above `get_sell_price()`) or `+10%` (`rep <= -2`) inside `merchant.get_effective_price()`; `get_reputation_parley_bonus()` adds `+1 Trusted`/`+1 Dread` to Pre-Combat `PARLEY`.
