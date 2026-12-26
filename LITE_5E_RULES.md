# Lite 5e Ruleset (Thesis Edition)

## Introduction

Welcome, adventurers! This rulebook is designed for new players and specifically for this thesis project. Our system is heavily inspired by Dungeons & Dragons 5th Edition, but streamlined to be:

- **Easy to learn**
- **Fast to play**
- **Optimized for LLM/AI Dungeon Master interaction**

Whether you are a sword-swinging warrior, a cleric calling upon divine power, or a mage who bends reality, these rules provide a fair framework for your play while maintaining total narrative freedom.

---

## How to Play

The core gameplay loop is simple:

1.  **The LLM/DM describes the situation** (e.g., “A goblin jumps out from behind the barrel!”)
2.  **The player states their intent** (e.g., “I swing my sword at the goblin!”)
3.  **The system rolls dice to resolve success** (e.g., d20 + PHYS or d20 + MENT vs. AC/DC)
4.  **The outcome is narrated** (e.g., “Your sword strikes true! The goblin takes 7 damage.”)

---

## Dice Basics

We primarily use the **d20** system:

- **Skill Checks:** `d20 + Stat Modifier` vs. `Difficulty Class (DC)`
- **Attack Rolls:** `d20 + Stat Modifier` vs. `Enemy Armor Class (AC)`
- **Damage Rolls:** Rolling smaller dice (d6, d8, etc.)

**Special Rolls (Advantage & Disadvantage):**

- **Advantage:** Grants a +5 flat bonus to the roll (e.g., when the enemy is Stunned or Unconscious).
- **Disadvantage:** Incurs a -5 flat penalty to the roll (e.g., when you are Blinded), OR requires rolling 2 dice and taking the lowest result (for Ranged attacks against a Far target).
- **Natural 20:** Automatic resolution success (**Critical Success**) and deals double damage (for attacks).
- **Natural 1:** Automatic resolution failure (**Critical Failure**) and may incur narrative consequences.

---

## Stats & Modifiers

We have condensed the standard 6 D&D Ability Scores into just **3 Core Stats**:

| Stat                | Covers                               | Example Actions                           |
| :------------------ | :----------------------------------- | :---------------------------------------- |
| **Physical (PHYS)** | Strength, Dexterity, Constitution    | Attacking, climbing, dodging, shoving     |
| **Mental (MENT)**   | Intelligence, Wisdom, Perception     | Recalling lore, spotting traps, puzzles   |
| **Social (SOC)**    | Charisma, Persuasion                 | Persuading, lying, intimidating           |

Each stat has a **Modifier** ranging from **–2 to +5**, which is added to your d20 rolls.

---

## Hit Points (HP) & Solo Death Saves ("Last Stand")

- Starting HP varies by class (Fighter/Paladin **20**, Cleric **18**, Rogue/Ranger **17**, Mage **15**), increasing each level up.
- **Rogue & Ranger Starter Kits:** Rogue (`AC 14`, `Healing Potion`, `Smoke Bomb`, `Twin Daggers`, **Quick Slash** `2/2` per Short Rest: `1d8 + PHYS + 2`) and Ranger (`AC 14`, `Healing Potion`, `Longbow`, **Aimed Shot** `2/2` per Short Rest: `1d8 + PHYS + 2`). A thrown `Smoke Bomb` blinds every foe in the engulfed zone.
- Damage reduces HP (`HP_new = max(0, HP - Damage)`).
- **Saving Throws (d20 + Stat vs DC):** Special monster abilities and traps trigger a Saving Throw (`PHYS`, `MENT`, or `SOC`). Succeeding halves incoming damage (or negates it when `half_on_save=False`) and avoids debuff conditions like `PRONE` or `BLINDED`. Natural 20 auto-saves; Natural 1 auto-fails.
- **Solo Last Stand Save (1x per combat at 0 HP):** When your HP drops to **0** for the first time in an encounter, you roll a single flat `1d20` vs `DC 10+` (`10` Easy/Normal, `12` Hard, `13` Deadly).
  - **Success:** You rally on the spot with **1 HP** and keep fighting (`Last Stand: Spent`).
  - **Failure (or 0 HP a second time in the same combat):** You fall **Unconscious**. During a dungeon quest, Guild scouts rescue you back to the Guildhall at **50% HP** (`+4h` recovery) for a **25% gold fee** (`min 10g`, `max 75g`, waived if `0g`), sparing an immediate Game Over.

---

## Pre-Combat Choice (Ambush, Sneak & Parley)

Entering an uncleared enemy chamber does not force an immediate brawl — before **Initiative** is rolled, you get a quick tactical standoff (`[1]`–`[4]`, `[0]`, or any custom approach in plain English):

- **`[1] Charge In`:** Draw steel and roll **Initiative** immediately with zero checks.
- **`[2] Ambush` (`PHYS` vs Alertness DC):** Strike from cover!
  - **Success:** Triggers a **Surprise Round** — your party acts **1st** in Initiative, your opening Round-1 Attack, Spell, or Skill gains **+5 Hit Advantage and +3 Strike Damage**, and **surprised enemies skip their Turn 1**.
  - **Failure:** Foes spot your movement (`+3` enemy Initiative).
- **`[3] Sneak Past` (`PHYS` vs Stealth DC · non-Boss chambers):** Slip through unseen without shedding blood, clearing the patrol cleanly for **40% XP** (no loot). Failure alerts the enemies (`+3` enemy Initiative). *(Cannot skip a Boss chamber — use Ambush, Parley, Charge In, or Pull Back.)*
- **`[4] Parley / Intimidate / Bribe` (`SOC` vs Resolve DC):** Talk foes down, bluff, intimidate, or offer gold from your purse to clear the room peacefully (**50% XP**, enemies `PACIFIED`).
  - **Bosses** have `+3` Resolve resistance (`[3] Parley/Bluff`); **Beasts** use **Calm/Scare Beast** (`+1` DC); **Mindless Undead** ignore idle chatter unless you speak a fitting faith/magic/relic gambit evaluated by the **Arbiter**.
- **`[0] Pull Back` (`back`):** Withdraw quietly to the previous room before combat begins.
- **Scout & Guild Perks:** **Rogues & Rangers** gain **`+2` Scout mastery** on Ambush and Sneak checks; holding the **`Champion of the Guild`** title grants **`+1` Guild Reputation** on Parley. Nat 20 always succeeds; Nat 1 always fails.

---

## Combat System

Combat is **Turn-based** and utilizes a grid-less **Zone-based** positioning system.

### Turn Order

The system uses an **Initiative Queue** to determine a fair and dynamic turn order:

1.  **Initiative Roll:** At the start of combat, all characters roll `d20 + PHYS bonus`.
2.  **Sorting:** Whoever rolls highest goes first (Similar to D&D 5e utilizing Dexterity, but in Lite 5e we use the consolidated **PHYS** stat).
3.  **Looping:** Once everyone in the queue has acted, a new Round begins and the turn order loops back to the top of the queue.
4.  **Unconscious Characters:** If a character drops to 0 HP or suffers a condition that prevents taking actions, the system automatically skips their turn.

On your turn, you may take **1 Action + 1 Move**, and you may **choose the order** in which they resolve (e.g., Move into range then Attack, or Attack then run away).

- **Action:** Attack (Melee/Ranged), Cast a Spell (if applicable), Use a Special Ability, Use an Item (drink potion, throw bomb), Interact with the Environment (kick a door, pull a lever).
- **Move:** Traverse to a different Zone (Maximum 1 Zone per turn).

### Movement & Zones

We do not use battle grids; instead, space is divided into **Zones**:

- **Same Zone (NEAR):** Allows for both Melee and Ranged attacks.
- **Adjacent Zone (MID):** Allows for Ranged attacks; attacking with **Melee** automatically advances 1 zone into range if you haven't moved yet this turn.
- **Far Zone (FAR):** Allows for Ranged attacks, but incurs **Disadvantage** (The system rolls two d20s and takes the **lowest result**) because the target is 2 zones away (e.g., Near to Far). Attempting Melee from 2 zones away fails cleanly **without** wasting your turn action.

Players may Move exactly 1 Zone per turn as their Move action.

### Attacking

Attacks are divided into 2 categories based on the weapon:

#### 1. Melee Attack

- **Condition:** Attacker and Target must be in the **Same Zone**.
- **Roll Formula:** `d20 + PHYS` vs `AC`
- **Damage:** `Weapon Dice + PHYS`

#### 2. Ranged / Spell Attack

- **Condition:** Can attack across any Zone (Attacking a target **2 zones away** — Ranged or Spell — incurs **Disadvantage**, rolling 2d20 and taking the lowest).
- **Roll Formula:** `d20 + MENT` (for Spells) or `d20 + PHYS` (for Bows) vs `AC`
- **Damage:** `Spell/Weapon Dice + MENT` (for Spells) or `+ PHYS` (for Bows)

- **Critical Hit (Nat 20):** Damage is doubled.

### Fleeing / Escaping

To flee from combat, a player must declare their intent to escape (e.g., "I run away!"). The system resolves this using a contested **PHYS** check against the closest active enemy:

- **Player Roll:** `d20 + PHYS`
- **Enemy Roll:** `d20 + PHYS` + **Proximity Penalty**

**Proximity Penalty:** It is significantly harder to escape if enemies are right next to you. The enemy receives a mathematical bonus to their roll based on the distance (in Zones) between you and them:
- **Same Zone (Distance 0):** Enemy gets a **+5 bonus**.
- **Adjacent Zone (Distance 1):** Enemy gets a **+2 bonus**.
- **Far Zone (Distance 2+):** No bonus (+0).

*Tactical Tip:* Since you get 1 Move and 1 Action per turn, you should use your Move to increase your distance from the enemy, and then use your Action to Flee in the same sequence, reducing the enemy's proximity penalty! If your total beats the enemy's total, you successfully escape combat. If you fail, the enemy cuts off your escape and your turn is consumed.

---

## Example Classes

> ### ⚔️ **Fighter** (The Frontline Guardian)
> - **Hit Points (HP):** `20` | **Armor Class (AC):** `16` (Chainmail)
> - **Primary Attack (Melee):** Longsword $\rightarrow$ `1d8 + PHYS`
> - **Special Class Ability:** `Second Wind` $\rightarrow$ Heals HP `1d10 + 1` (1 use / Short Rest)

> ### 🛡️ **Paladin** (The Holy Crusader)
> - **Hit Points (HP):** `20` | **Armor Class (AC):** `16` (Chainmail)
> - **Primary Attack (Melee):** Greatsword $\rightarrow$ `2d6 + PHYS`
> - **Special Class Ability:** `Smite` $\rightarrow$ Adds `2d8` damage (2 uses / day; charge is only consumed on a successful hit)
> - **Special Class Ability:** `Lay on Hands` $\rightarrow$ Heals HP `1d8 + MENT` (1 use / day)

> ### ☀️ **Cleric** (The Divine Channeler)
> - **Hit Points (HP):** `18` | **Armor Class (AC):** `18` (Plate + Shield)
> - **Primary Attack (Melee):** Warhammer $\rightarrow$ `1d8 + PHYS`
> - **Special Class Ability:** `Pray` (**4 uses / Short Rest**, Roll MENT vs DC 13) $\rightarrow$ Heal an injured ally/self (`1d8 + MENT`) or strike a hostile enemy (`1d8 + MENT` Radiant Dmg; hostile creatures are never healed)

> ### 🔮 **Mage** (The Reality Bender)
> - **Hit Points (HP):** `15` | **Armor Class (AC):** `12` (Robes + Mage Armor)
> - **Primary Attack (Ranged Spell):** Firebolt $\rightarrow$ `1d10 + MENT` (Ranged)
> - **Primary Attack (Melee):** Quarterstaff $\rightarrow$ `1d6 + PHYS` (Melee - Emergency case)
> - **Special Class Spells:** 2 uses / Long Rest (Free-form magic; the LLM Arbiter handles DC and the narrative impact)

---

### Combat Rule Clarifications (Engine-Enforced)

- **Natural 1 always misses / fails** and **Natural 20 always hits / succeeds** across weapon attacks, spell attacks, saving throws, ability checks, and dungeon puzzle checks.
- **Spells vs. Cantrips:** A plain `CAST` is an at-will cantrip (`1d10 + MENT`). Spending a `Spells` charge (empowered cast, or `ABILITY Spells`) deals `2d8 + MENT` (`4d8` on a crit). Both cantrips and spells suffer Far-range Disadvantage when fired from `2` zones away.
- **Melee skills need melee range:** `Power Strike`, `Action Surge`, `Backstab`, `Assassinate`, and `Quick Slash` require sharing the target's zone. Out of range, the skill is refused **without** spending its charge or your turn. `Shadowstep` teleports you into the target's zone and shakes off `RESTRAINED`/`PRONE`.
- **Area skills allow Saving Throws:** AoE abilities make each foe roll a Saving Throw (success halves the damage).
- **Conditions:** `RESTRAINED` wears off after 1 turn; a `PRONE` enemy spends its movement standing up; a `RESTRAINED` enemy cannot change zones; `BLINDED` attackers have their attack bonus halved. Healing abilities (`Second Wind`, `Lay on Hands`, `Sacred Shield`, `Sanctuary Heal`, `Hunter's Mend`, allied `Pray`) refuse hostile targets and refuse to waste charges at full HP; `CURE` items are refused when `NORMAL`.
- **Creative actions are bounded:** The Arbiter's DC is clamped to `5–20`, it can only inflict `RESTRAINED`, `PRONE`, `BLINDED`, `STUNNED`, or `PACIFIED` (pacifying all remaining enemies ends combat cleanly with **Parley-parity rewards**: `50%` XP and no looting), any physical/burning impact is clamped (`0–8` HP), and any item or gold it consumes must actually be in your inventory/purse and is deducted on resolution.
- **Fleeing:** Moving and fleeing in the same turn collapses to a single `FLEE` action. Moving to the zone you already occupy is a safe no-op (`Move NOT spent`). `restart` is only available in the Hub or Quick Battle, never mid-quest.
- **Tactical Defense (`DEFEND` / `DODGE`):** Taking a defensive stance (`"defend"`, `"dodge"`, `"brace"`, `"raise my shield"`, or combo `"move FAR and defend"`) spends your Action to grant **`+4 AC`** against incoming attacks and **Advantage (`2d20` keep higher)** on your next Saving Throw until the start of your next turn.
- **Boss Telegraphs, Interrupts & Phase-2 Enrage:**
  - **2-Beat Charge -> Unleash:** Bosses telegraph signature zone attacks (e.g., `Cinder Nova -> [NEAR]` or `Necrotic Wave -> [FAR]`, `2d6` DC `13` in Phase 1) one full turn ahead with three clear counterplays: **MOVE** out of the danger zone (`0` damage), **DEFEND** (`+4 AC` + Save Advantage), or **INTERRUPT** the charge (via a Nat 20 Crit, `Smoke Bomb` blinding, or a Path-B creative stunt applying `STUNNED`/`PRONE`/`BLINDED`/`RESTRAINED` or disrupting the wind-up — which shatters the charge, staggers the Boss `PRONE` for `+5` Advantage on your next hit, and qualifies for `✦ Inspiration`).
  - **Phase-2 Enrage (`<= 50% HP`):** Once per encounter, dropping a Boss to half HP triggers **Phase 2** (`+2` Attack & Damage, upgraded `2d8` / `DC 14` telegraphs, and shaking off `PRONE`/`RESTRAINED` once on transition).

---

## Heroic Inspiration (Rewarding Creative Play & Roleplay)

Heroes carry at most **1** binary token (`✦ Inspiration: Ready` on Hub, Exploration, Pre-Combat, Status, and Combat HUDs — non-stacking). It is saved across sessions and carries between Hub and dungeon delves:

- **How You Earn Inspiration (Automatic — Engine-Gated):**
  - **Natural 20:** Rolling a natural `20` on any hero d20 roll (`Attack`, `Spell`, `Pray`, `Flee`, `Saving Throw`, `Last Stand`, `Pre-Combat`, `Trap Perception/Disarm`, `Locked Chest`, or `Puzzle`).
  - **Clever Path-B Stunts, Gambits & Puzzles:** Succeeding on an `ArbiterAgent`-judged creative combat stunt (`Creative`), creative Pre-Combat gambit, or dungeon Puzzle marked `inspiration_worthy` at **DC 12+** (or **DC 10+** when paying an inventory item / gold synergy cost or tackling a `base_dc >= 13` puzzle) — limited to **once per combat or once per dungeon node**, with **no same-action self-refund** when Inspiration was just spent on that roll.
  - **Thoughtful Hub Roleplay:** Speaking meaningfully in character with `Guildmaster Varek`, `Quartermaster Bram`, or `Archivist Lyra` (referencing world lore, oaths, or campaign deeds; not plain `?` questions or meta-requests asking for inspiration) — capped at **once per Quest / Hub-Rescue cycle**.
- **How You Spend Inspiration (Proactive Advantage OR Reactive Reroll):**
  - **Proactively (`2d20` Keep Higher upfront):** While carrying `✦ Inspiration: Ready`, naturally include it alongside any Combat, Exploration, or Pre-Combat action (e.g. `"use my inspiration and attack the goblin"`, `"burn inspiration to sneak past"`, `"with inspiration, pick the chest"`) to roll `2d20` keep higher (`[HEROIC ADVANTAGE]`) immediately — standalone `"use inspiration"` prints a reminder without wasting your turn.
  - **Reactively (`Reroll on Miss`):** Whenever you still hold Inspiration and miss or fail a d20 roll (`Attack`, `Spell`, `Pray`, `Flee`, `Creative`, `Saving Throw`, `Last Stand`, `Pre-Combat`, `Trap Disarm`, `Locked Chest`, or `Puzzle`), the engine prompts **`Fate slipped — spend ✦ Inspiration to reroll? (reroll/yes, or save) >`** (Enter saves it cleanly; `"reroll"`, `"yes"`, `"sure"` spends it and keeps `max(old, new)`).

---

## Items & Inventory

Throughout the adventure, characters will acquire and use items. Our system enforces specific rules for **Consumable Items**:

- **Fixed Mechanical Usage (Path A & Exploration `USE`):** Commands like `"drink healing potion"`, `"use mana potion"`, `"use antidote vial"`, or `"throw bomb at e2"` resolve deterministically against your inventory (`Healing Potion` `+10 HP`, `Greater Healing Potion` `+25 HP`, `Mana Potion` `+1` spent ability/spell charge, `Antidote Vial` cures debuffs, `Alchemist Firebomb` `15` AoE fire dmg). Potions refuse to waste charges when you are already at full HP or full ability charges.
- **Creative Improvised Usage (Path B):** If you narratively repurpose an item or offer gold (tracked in TOON via `gold`) during combat, the AI Arbiter evaluates whether it succeeds and if any item is **consumed**.
- **Starter Gear, Class-Gated Focus & Upgrades:** Starter weapons/armor (e.g., `Longsword`, `Chainmail`, `Twin Daggers`, `Longbow`) cannot be sold at the Quartermaster. The 16-item catalog includes 5 consumables (incl. `Mana Potion` 30g) and Tier-1/2/3 gear (Tier-3 `Mythril Edge (+3)` 360g, `Astral Conduit (+3)` 360g, `Dragonscale Ward (+3 AC)` 400g at Lv.6; `Heartstone Amulet (+10 Max HP)` 280g at Lv.5). Arcane `focus` upgrades are restricted to spellcasting classes (`Mage`, `Cleric`, `Paladin`), and trading up within a gear line credits the tier you actually own.

*Note: You cannot use or interact with items that do not currently exist within your inventory array.*

---

## Rest & Time

Our streamlined system simplifies resting and sleeping to prioritize smooth pacing:

### Short Rest (Dungeon Safe Rooms — Camp Supplies)
- **Duration & Limit:** **1 Hour**, usable in safe rooms or cleared chambers — including **cleared puzzle rooms** (`cleared=True`), capped at **2 Short Rests per dungeon delve** (or **3** on `deadly` delves). Attempting a Short Rest while already at full HP and full short-rest ability charges warns you without spending a camp supply.
- **Effect:** Restores **50% of Max HP**, clears non-dead debuffs/unconsciousness, and refreshes **Short Rest** abilities (e.g., `Second Wind`, `Power Strike`, `Arcane Surge`).

- **Long Rest (Adventurer's Guildhall):**
  - **Duration:** **8 Hours** in the safe Guildhall Hub.
  - **Effect:** Completely restores **100% Max HP**, clears temporary conditions & delve Shrine blessings (`temp_buffs`), and refreshes **all** Short Rest and Long Rest abilities (including `Spells`, `Smite`, `Meteor Shard`).

---

## Interactive Dungeon Objects & Traps

Dungeons beyond the entrance chamber may contain mechanical **Traps**, **Locked Treasure Chests**, and **Blessing Shrines**:

- **Room Traps (`check_trap_on_entry` / `LOOK` / `DISARM`):**
  - **Passive Notice:** Entering an unvisited/unspotted trapped room rolls `1d20 + MENT` vs Trap Detect DC (`11–14`). Success reveals the trap safely on the Exploration HUD (Rogues and Rangers get `+1` as natural scouts); failure springs the trap immediately via a `PHYS` or `MENT` **Saving Throw** (`1d20 + Stat` vs Save DC, half damage & condition evasion on save; full damage + `PRONE`, `RESTRAINED`, or `BLINDED` on fail).
  - **Search (`LOOK`) & Disarm (`DISARM`):** Inspecting a room with `LOOK` discovers hidden traps; typing `disarm` rolls `1d20 + max(PHYS, MENT)` vs Disarm DC for bonus XP and gold (failing springs the trap!).
- **Locked Treasure Chests (`OPEN` / `PICK` vs `FORCE`):**
  - **Two Approaches:** Finesse `open` / `pick` rolls `1d20 + max(MENT, SOC)` vs Lock DC (Rogues use `max(PHYS, MENT, SOC)`); brute-force `force` / `smash` rolls `1d20 + PHYS` vs Force DC. In rooms with several chests or shrines, name the one you want (e.g. `open iron coffer`).
  - **Trap Risk & Jamming:** Unopened chests hold consumables, gold, and XP (`+20..60 XP`), though some are rigged with a single-discharge dart/needle trap triggered on failure (`PHYS` Saving Throw). Failing **2 attempts** jams the mechanism shut permanently (`broken=True`).
- **Blessing Shrines (`PRAY` / `SHRINE`):**
  - Rolls `1d20 + max(MENT, SOC)` vs `DC 10` (`Shrine of Valor`, `Aegis`, `Clarity`, `Renewal`):
    - **Success (`>= 10`):** Grants full delve-scoped temporary blessings (`+2 Attack/Spell Hit & Damage`, `+2 AC`, `+2 Saving Throws`, `50%` heal + debuff cleanse, or `+1` Ability charge) + `15 XP`.
    - **Non-fumble Fail:** Grants a minor `+1` delve blessing (`+5 HP` on Renewal) + `5 XP`.
    - **Nat 1 Fumble:** Inflicts psychic backlash (`1d4`, `MENT` Save vs `DC 10`).
  - Temporary Shrine buffs persist across rooms and Short Rests for the current delve, and clear when returning to the Hub, Quest Victory, Hub Rescue, or Long Rest.

---

## Guildhall NPCs & Persistent Campaign Quest Chains

While resting or preparing in **The Adventurer's Guild** Hub, speak with three lore-grounded residents (`TALK` / `guildmaster` / `bram` / `lyra`):

- **`Guildmaster Varek`:** Tracks your campaign milestones via `story_memory` and briefs you on the **3-Chapter Persistent Campaign Arc (*The Shattered Signet Conspiracy*)**, which is always pinned at **`#1` on the Quest Board**:
  1. *Ch. I: The Whispering Outpost* (`EASY`, `4` nodes)
  2. *Ch. II: The Blighted Foundry* (`NORMAL`, `5` nodes)
  3. *Ch. III: Sanctum of the Hollow Regent* (`HARD`, `7` nodes)
- **`Quartermaster Bram`:** Trades consumable potions and Tier-1 -> Tier-2 permanent gear upgrades (`SHOP`).
- **`Archivist Lyra`:** Interprets `world_lore.txt`, discovered dungeon clues, shrines, and ancient wards.
- **Arc Finale Reward:** Clearing Chapter III awards normal quest bounties **plus** `+200 XP`, `+150g`, and unlocks the permanent title **`Champion of the Guild`**.

---

## Climax Moral Choices & World Standing

Conquering a dungeon or Campaign Chapter triggers a **1-beat Climax Moral Choice** before you claim your Guild bounty:

- **Speak Naturally or Choose a Path:** Campaign Chapters I–III present handcrafted pivotal dilemmas (*The Courier's Fate*, *Heart of the Blighted Forge*, *The Shattered Signet Crown*), while side and procedural quests weave custom dilemmas around the delve you just survived. Pick a listed option (`1–2` or by name) **or type your own verdict in plain English** (e.g., *"I spare him if he swears to rebuild Oakhaven"*).
- **World Reputation (`-3` Feared to `+3` Revered) & Persistent World Flags:** Your choices are recorded in the **World Standing & Choices** ledger (viewable anytime via `JOURNAL`) and ripple across Oakhaven:
  - **Quartermaster Pricing:** Reaching **Trusted (`+2` / `+3`)** earns **Guild Favor (`-10%` off all Shop prices)**; falling to **Infamous / Feared (`-2` / `-3`)** triggers a **Wary Markup (`+10%`)**.
  - **Pre-Combat Social Perks:** Both **Trusted (`+2+`)** and **Infamous/Feared (`-2-`)** grant **`+1` on Pre-Combat Parley/Intimidation (`SOC`)** checks (stacking with `Champion of the Guild`).
  - **Living Hub & Contracts:** Guildmaster Varek, Quartermaster Bram, Archivist Lyra, and future Quest Board postings remember and react to your past verdicts. Thoughtful custom roleplay verdicts can also earn **✦ Heroic Inspiration**.

---

## Conditions

- **Unconscious:** `0 HP` (`Unconscious` status on Combat HUD); unable to act until rallied (Last Stand), healed, or rescued.
- **Stunned:** Forfeits 1 turn in the Initiative Queue, then recovers automatically (`NORMAL`).
- **Prone / Blinded:** Lasts 1 full turn before clearing at the end of the affected combatant's turn (standing up / `MOVE` also clears `Prone` early); grants attackers `+5` Advantage while active (`Blinded` attackers also suffer `-5`).
- **Restrained:** All d20 rolls suffer Disadvantage (`-5`).
- **Dead:** Permanently fallen unless resurrected (skipped by rests and Last Stand).

---

## Leveling Up & Progression

- **XP Thresholds (`Lv.1–10`):** Defeating enemies, solving exploration puzzles, and completing quests (`Easy` `+50 XP / +35g`, `Normal` `+75 XP / +65g`, `Hard` `+130 XP / +115g`, `Deadly` `+200 XP / +180g`) awards deterministic XP and gold.
- **Level-Up Gains:** Each level grants class-based **Max HP (`+3` to `+5`)**, restores full HP and ability charges, awards milestone stat increases across all 6 classes (`Lv.2–10`, `+1 PHYS/MENT/SOC`), and unlocks or upgrades class skills (`Lv.2`, `Lv.3`, `Lv.5`, plus `+1` charge upgrades to signature skills at `Lv.7` and `Lv.9`).
