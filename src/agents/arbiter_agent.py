"""
ArbiterAgent — validates player actions and categorizes inventory items.

Methods:
  - get_creative_judgment(): decides if a creative action is allowed (TOON output)
  - categorize_item(): classifies an inventory item into a mechanical effect type
  - judge_puzzle_attempt(): evaluates creative exploration puzzle solutions
  - judge_pre_combat_approach(): evaluates custom pre-combat stunts/parley/stealth
"""
from typing import List, Dict, Any, Deque, Optional
import re
from src.agents.base import BaseLLMProvider
from src.models.character import Character, Stat
from src.models.toon_converter import TOONConverter
from src.services.data_manager import DataManager


class ArbiterAgent(BaseLLMProvider):

    _ALLOWED_CREATIVE_CONDITIONS = {"RESTRAINED", "PRONE", "BLINDED", "STUNNED", "PACIFIED"}

    @staticmethod
    def _coerce_bool(val: Any) -> bool:
        if isinstance(val, bool):
            return val
        return str(val or "").strip().lower() in ("true", "1", "yes")

    def get_creative_judgment(
        self,
        party_state: List[Character],
        enemies_state: List[Character],
        active_player: Character,
        action_description: str,
        combat_memory: Optional[Deque[str]] = None,
        story_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        world_lore: str = "",
        active_clues: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        Acts as the Arbiter/Referee.
        Decides if an action is possible based on Party Inventory, World Lore, and Logic.
        """
        toon_context = TOONConverter.convert(party_state, enemies_state, global_state)

        context_parts = []
        lore_block = DataManager.format_lore_and_clues(world_lore, active_clues, lore_char_limit=1200)
        if lore_block:
            context_parts.append(lore_block)
        story_block = DataManager.build_story_context(story_memory, global_state)
        if story_block:
            context_parts.append(story_block)
        if combat_memory:
            context_parts.append("RECENT COMBAT EVENTS (Immediate Context):\n" + "\n".join(f"- {m}" for m in combat_memory))
        memory_context = ("\n" + "\n\n".join(context_parts)) if context_parts else ""

        prompt = f"""
        You are the ARBITER (Game Referee) for a TTRPG.
        Your job is to validate a CREATIVE ACTION proposed by a player.
        
        Note: Game State is provided in TOON format (world{{fields}}: row, players[N]{{fields}}: row). 
        - The "world" header contains absolute time (Day, Hour, Phase) and combat status.
        - Inventory items are pipe-separated | within brackets.
        - Ability charges are shown as Name(Current/Max) within brackets.
        
        GAME STATE (TOON Format):
        {toon_context}
        {memory_context}
        
        ACTIVE PLAYER: {active_player.name}
        PROPOSED ACTION: "{action_description}"
        
        RULES:
        1. Check PHYS/LOGIC: Is this action possible?
        2. LORE SYNERGY (CRITICAL): Read the active player's "Title" and "Lore". If their narrative background gives them a logical advantage for this specific action (e.g., a "Blind Monk" using hearing to track, or a "Thief" picking a lock), you MUST lower the DC significantly (e.g., lower by 3 to 5 points) or grant an automatic success. Briefly mention this synergy in your "reason".
        3. Check INVENTORY & GOLD (STRICT ANTI-EXPLOIT): If the player drinks, equips, or uses ANY potion, elixir, key, weapon, tool, or consumable device, that exact item (or a direct equivalent) MUST appear in the player's `items` list in TOON. NEVER assume a character carries un-listed potions or supplies! However, carried coins/gold ARE tracked in the player's `gold` column (e.g., `25g`), so bribing or paying with gold IS allowed if their TOON `gold` covers the offered amount. Otherwise set allowed:false.
        4. Determine Side Effects: If the action succeeds, does the target suffer a Condition? (RESTRAINED, PRONE, BLINDED, STUNNED, PACIFIED). When enemies are listed in `valid_enemy_ids` / `enemies[N]`, set `target_name_guess` to the exact short ID (e.g., `e1`, `e2`) rather than inventing names!
        5. Check Damage & Consumption: Set `on_success_damage` (`0` for pure social/distraction/control stunts, or `1`..`8` ONLY if the stunt physically impacts/burns a foe). If the player uses an item in a way that destroys or consumes it (throwing a flask, spending coins), set `consumed_item` or `consumed_gold` (else `null`/`0`).
        6. ACTION ECONOMY: A turn is only 6 seconds. A player can do at most ONE Move and ONE Major Action. If they attempt multiple major actions, set allowed:false.
        7. HEROIC INSPIRATION MERIT: Set `inspiration_worthy:true` ONLY if the stunt shows genuine tactical creativity, clever environment/item synergy, interrupting a Boss's telegraphed attack, or standout roleplay. NEVER set `inspiration_worthy:true` if the player merely strikes a dramatic pose, asks/demands inspiration or bonuses, or describes pure fluff without tactical substance (e.g., "I pose dramatically and demand heroic inspiration" -> `inspiration_worthy:false`).
        8. BOSS TELEGRAPH INTERRUPT: If `boss_telegraph:` appears in TOON and the player creatively attempts to disrupt, blind, trip, disarm, or douse the Boss's wind-up, treat it as a high-impact tactical stunt (`allowed:true`, fair DC `11..15`, appropriate condition `PRONE`/`BLINDED`/`STUNNED`/`RESTRAINED`, and `inspiration_worthy:true`).

        OUTPUT FORMAT (TOON SYNTAX ONLY - 1 LINE STRICT):
        For this performance upgrade, you MUST NOT output JSON. You must output a single line of pipe-separated key:value pairs.
        Example: allowed:true|reason:Target is distracted|check_stat:PHYS|dc:12|on_success_condition:PRONE|on_success_damage:0|target_name_guess:e1|consumed_item:null|consumed_gold:0|inspiration_worthy:true
        """

        try:
            response = self.model.generate_content(prompt)
            data = TOONConverter.decode(response.text.strip())

            if data.get("allowed") is None: data["allowed"] = False
            if not data.get("check_stat"): data["check_stat"] = "PHYS"
            raw_dc = data.get("dc")
            try:
                data["dc"] = max(5, min(20, int(raw_dc))) if raw_dc is not None else 15
            except (ValueError, TypeError):
                data["dc"] = 15

            raw_cond = str(data.get("on_success_condition") or "").strip().upper()
            data["on_success_condition"] = raw_cond if raw_cond in self._ALLOWED_CREATIVE_CONDITIONS else None
            try:
                raw_dmg = int(data.get("on_success_damage") or 0)
            except (ValueError, TypeError):
                raw_dmg = 0
            data["on_success_damage"] = max(0, min(8, raw_dmg))
            data["inspiration_worthy"] = self._coerce_bool(data.get("inspiration_worthy", False))
            if "target_name_guess" not in data: data["target_name_guess"] = None
            if "consumed_item" not in data: data["consumed_item"] = None

            # Hard Python anti-exploit: reject hallucinated consumed items & impossible gold bribes
            self._apply_cost_guardrails(data, active_player, action_description)

            return data

        except Exception as e:
            return {
                "allowed": False,
                "reason": f"Arbiter Error: {str(e)}",
                "check_stat": "PHYS",
                "dc": 99,
                "on_success_condition": None,
                "inspiration_worthy": False,
                "target_name_guess": None,
                "consumed_item": None,
            }

    _EQUIPMENT_KEYWORDS = (
        "staff", "sword", "blade", "dagger", "axe", "mace", "hammer", "bow",
        "shield", "armor", "mail", "plate", "robe", "symbol", "key", "seal",
        "sigil", "focus", "amulet", "spellbook", "spear", "halberd", "wand",
    )

    def categorize_item(self, item_name: str) -> Dict[str, Any]:
        """
        Uses the LLM to dynamically classify an unknown item string into a strict backend mechanical category.
        """
        low = str(item_name or "").lower()
        if any(kw in low for kw in self._EQUIPMENT_KEYWORDS):
            return {"is_consumable": False, "effect_type": "NONE"}
        if "mana" in low and ("potion" in low or "elixir" in low or "draught" in low):
            return {"is_consumable": True, "effect_type": "RESTORE_ABILITY"}

        prompt = f"""
        You are the Item Arbiter for a pure Python Game Engine.
        A player wants to USE the following item from their inventory:="{item_name}"
        
        Your job is to categorize this item into one of the following strict mechanical types:
        - SMALL_HEAL: Equivalent to a standard potion or bandage (+10 HP).
        - BIG_HEAL: Equivalent to a major heal or elixir (+25 HP).
        - RESTORE_ABILITY: Equivalent to a mana potion or focus elixir that restores 1 spent spell/ability charge.
        - CURE: Removes bad conditions like BLINDED or STUNNED (e.g., Antidote, Eyedrops).
        - DAMAGE: A destructive item they accidentally or intentionally used on themselves (e.g., Bomb).
        - NONE: A standard weapon, key, or junk item with no immediate mechanical buff.
        
        Determine if the item is consumed upon use (is_consumable). Weapons are usually NOT consumable, whereas food/potions/bombs ARE.
        
        OUTPUT FORMAT (TOON SYNTAX ONLY - 1 LINE STRICT):
        For this performance upgrade, you MUST NOT output JSON. You must output a single line of pipe-separated key:value pairs.
        Example: is_consumable:true|effect_type:SMALL_HEAL
        """
        try:
            response = self.model.generate_content(prompt)
            data = TOONConverter.decode(response.text.strip())

            if "is_consumable" not in data: data["is_consumable"] = False
            if "effect_type" not in data: data["effect_type"] = "NONE"

            return data

        except Exception:
            return {"is_consumable": False, "effect_type": "NONE"}

    def judge_puzzle_attempt(
        self,
        player: Character,
        puzzle_obstacle: str,
        base_dc: int,
        action_description: str,
        world_lore: str = "",
        story_memory=None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates a creative puzzle solution using the same Arbiter logic
        used for combat creative actions.

        The Arbiter judges:
          - Is the solution physically/logically possible?
          - Does the player's class/lore/discovered clues give them a synergy advantage?
          - What stat should be checked? What's the modified DC?

        Returns:
            {
                "allowed": bool,
                "check_stat": "PHYS" | "MENT" | "SOC",
                "modified_dc": int,
                "reason": str,
            }
        """
        lore_and_clues = DataManager.format_lore_and_clues(world_lore, active_clues, lore_char_limit=1500)
        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=10)
        memory_context = f"\n{story_block}\n" if story_block else ""
        player_toon = TOONConverter.convert([player], [])
        player_lore = str(getattr(player, "lore", "") or "").strip()
        lore_line = f"\nplayer_lore: {player_lore}" if player_lore else ""

        prompt = f"""You are the ARBITER (Game Referee) for a TTRPG exploration puzzle.
A player has encountered an OBSTACLE and is proposing a creative solution.
Your job is to judge whether the approach is logical and determine the difficulty.

PLAYER STATE (TOON Format):
{player_toon}{lore_line}

{lore_and_clues}
{memory_context}
PUZZLE OBSTACLE: "{puzzle_obstacle}"
BASE DIFFICULTY (DC): {base_dc}
PLAYER'S PROPOSED SOLUTION: "{action_description}"

RULES:
1. LOGIC CHECK: Is this solution physically/logically possible given the obstacle?
   - If completely nonsensical (e.g., "I fly" when they can't fly), set allowed:false.
   - If reasonable but difficult, set allowed:true with a high DC.
2. LORE SYNERGY (CRITICAL): If the player's class, title, lore, or inventory gives them
   a logical advantage for THIS specific solution, LOWER the DC significantly (by 3-6 points).
   Example: A Mage using wind magic vs a gas cloud → lower DC from 14 to 8.
   Example: A Fighter trying to punch through a stone wall → keep DC high.
3. STAT SELECTION: Choose which stat (PHYS, MENT, or SOC) best fits the approach.
   - Physical solutions (breaking, climbing, jumping) → PHYS
   - Mental solutions (magic, puzzles, mechanisms) → MENT
   - Social solutions (negotiation, deception, performance) → SOC
4. DC RANGE: Modified DC must be between 5 (very easy) and 20 (nearly impossible).
5. HEROIC INSPIRATION MERIT: Set `inspiration_worthy:true` ONLY for truly clever problem-solving, lore synergy, or heroic roleplay (NEVER if routine or begging for inspiration/bonuses).

OUTPUT FORMAT (TOON SYNTAX ONLY - 1 LINE STRICT):
allowed:true|check_stat:MENT|modified_dc:12|reason:Wind magic directly counters gas cloud. Mage synergy lowers DC.|inspiration_worthy:true"""

        try:
            response = self.model.generate_content(prompt)
            data = TOONConverter.decode(response.text.strip())

            # Enforce defaults and type safety (including explicit TOON `null` values -> None)
            if data.get("allowed") is None:
                data["allowed"] = True
            if not data.get("check_stat"):
                data["check_stat"] = "PHYS"
            if data.get("modified_dc") is None:
                data["modified_dc"] = base_dc
            if not data.get("reason"):
                data["reason"] = "The Arbiter considers your approach."

            # Clamp DC to valid range
            try:
                data["modified_dc"] = max(5, min(20, int(data["modified_dc"])))
            except (ValueError, TypeError):
                data["modified_dc"] = base_dc
            data["inspiration_worthy"] = self._coerce_bool(data.get("inspiration_worthy", False))

            return data

        except Exception as e:
            # Fallback: allow the attempt with original DC
            return {
                "allowed": True,
                "check_stat": "PHYS",
                "modified_dc": base_dc,
                "reason": f"Arbiter unavailable, using base DC. ({str(e)[:50]})",
            }

    @staticmethod
    def _apply_cost_guardrails(data: Dict[str, Any], active_player: Character, action_description: str) -> None:
        """Rejects hallucinated consumed items, over-budget gold offers, and clamps offered gold."""
        if not data.get("allowed"):
            return

        if data.get("consumed_item"):
            from src.router.target_matching import _match_inventory_item
            raw_item = str(data["consumed_item"]).strip()
            inv = [it for it in (getattr(active_player, "inventory", []) or []) if isinstance(it, str)]
            if not _match_inventory_item(raw_item, inv):
                data["allowed"] = False
                data["consumed_item"] = None
                data["consumed_gold"] = 0
                data["reason"] = f"You do not have '{raw_item}' in your inventory."
                return

        player_gold = max(0, int(getattr(active_player, "gold", 0)))
        max_offered = 0
        if action_description:
            for m in re.finditer(r"\b(\d+)\s*(?:g|gp|gold\s*coins?|gold|coins?)\b", action_description, re.IGNORECASE):
                if m.group(1).isascii():
                    amt = int(m.group(1))
                    if amt > player_gold:
                        data["allowed"] = False
                        data["consumed_item"] = None
                        data["consumed_gold"] = 0
                        data["reason"] = f"You only have {player_gold}g and cannot offer {amt}g."
                        return
                    max_offered = max(max_offered, amt)

        try:
            raw_gold = int(data.get("consumed_gold") or 0)
        except (ValueError, TypeError):
            raw_gold = 0
        if raw_gold > player_gold:
            data["allowed"] = False
            data["consumed_item"] = None
            data["consumed_gold"] = 0
            data["reason"] = f"You only have {player_gold}g and cannot spend {raw_gold}g."
            return
        if raw_gold <= 0 and max_offered > 0:
            raw_gold = max_offered
        data["consumed_gold"] = max(0, min(player_gold, raw_gold))

    def judge_pre_combat_approach(
        self,
        player: Character,
        enemies: List[Character],
        node: dict,
        action_description: str,
        dcs: Optional[Dict[str, Any]] = None,
        world_lore: str = "",
        story_memory: Optional[Deque[str]] = None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Evaluates a custom natural-language Pre-Combat approach before Initiative."""
        dc_info = dcs or {}
        ambush_dc = int(dc_info.get("ambush_dc", 12))
        sneak_dc = int(dc_info.get("sneak_dc", 11))
        parley_dc = int(dc_info.get("parley_dc", 13))
        nature = str(dc_info.get("nature", "intelligent"))
        is_boss = bool(dc_info.get("is_boss", False))

        toon_context = TOONConverter.convert([player], enemies, global_state)
        lore_and_clues = DataManager.format_lore_and_clues(world_lore, active_clues, lore_char_limit=1200)
        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=8)
        ctx_parts = [p for p in (lore_and_clues, story_block) if p]
        memory_context = ("\n" + "\n\n".join(ctx_parts) + "\n") if ctx_parts else ""
        player_lore = str(getattr(player, "lore", "") or "").strip()
        lore_line = f"\nplayer_lore: {player_lore}" if player_lore else ""

        prompt = f"""You are the ARBITER (Game Referee) for a Lite 5e Pre-Combat standoff.
The hero has spotted hostiles ahead BEFORE Initiative is rolled and proposes a custom approach.

GAME STATE (TOON Format):
{toon_context}{lore_line}
{memory_context}
ENCOUNTER:
room: {node.get('name', 'Chamber')} | is_boss: {str(is_boss).lower()} | mindset: {nature}
baseline_dcs: ambush:{ambush_dc} | sneak:{sneak_dc} | parley:{parley_dc}
PROPOSED APPROACH: "{action_description}"

RULES:
1. CHOOSE `outcome_mode` cleanly:
   - `AMBUSH`: Strike from cover/stealth/surprise magic to earn a Surprise Round (`Surprise!`).
   - `SNEAK`: Slip past without fighting via distraction, stealth, disguise, or illusion (`is_boss=true` CANNOT be skipped via SNEAK — use `AMBUSH` or `PARLEY` instead!).
   - `PARLEY`: Persuade, intimidate, bluff, bribe with carried `gold`, or spiritually command (`undead` rejects casual bribery/chat unless divine/holy power or relic lore justifies it!).
   - `CHARGE`: Noisy direct assault with zero finesse (`dc:5`).
2. LORE & ITEM SYNERGY: If the hero's class, title, backstory, clues, gold offer, or carried items (e.g., Smoke Bomb, Lockpicks, Oil) directly support the stunt, lower `dc` by 2–5 below the baseline DC and cite it concisely in `reason`.
3. ANTI-EXPLOIT: Any item named in `consumed_item` MUST exist in TOON `items`; any gold offered MUST NOT exceed TOON `gold`. Put spent coin amount in `consumed_gold` (integer >= 0).
4. `check_stat` must be `PHYS`, `MENT`, or `SOC`; clamp `dc` strictly to 5..20. Set `inspiration_worthy:true` ONLY for genuinely clever/dramatic approaches (never for begging/meta requests).

OUTPUT FORMAT (STRICT 1-LINE TOON, NO MARKDOWN):
allowed:true|outcome_mode:PARLEY|check_stat:SOC|dc:10|consumed_item:null|consumed_gold:15|reason:Offering 15g appeals directly to the goblin smugglers' greed.|inspiration_worthy:false"""

        try:
            response = self.model.generate_content(prompt)
            data = TOONConverter.decode(response.text.strip())

            data["allowed"] = True if data.get("allowed") is None else bool(data.get("allowed"))
            mode = str(data.get("outcome_mode") or "AMBUSH").strip().upper()
            if mode not in ("AMBUSH", "SNEAK", "PARLEY", "CHARGE"):
                mode = "AMBUSH"
            if is_boss and mode == "SNEAK":
                mode = "AMBUSH"
            data["outcome_mode"] = mode

            stat_key = str(data.get("check_stat") or "PHYS").strip().upper()
            data["check_stat"] = stat_key if stat_key in ("PHYS", "MENT", "SOC") else "PHYS"

            default_dc = parley_dc if mode == "PARLEY" else (sneak_dc if mode == "SNEAK" else ambush_dc)
            try:
                raw_dc = data.get("dc")
                data["dc"] = max(5, min(20, int(raw_dc))) if raw_dc is not None else default_dc
            except (ValueError, TypeError):
                data["dc"] = default_dc

            if "consumed_item" not in data:
                data["consumed_item"] = None
            data["inspiration_worthy"] = self._coerce_bool(data.get("inspiration_worthy", False))
            if not data.get("reason"):
                data["reason"] = "The Arbiter weighs your opening move."

            self._apply_cost_guardrails(data, player, action_description)
            return data

        except Exception as e:
            return {
                "allowed": True,
                "outcome_mode": "AMBUSH",
                "check_stat": "PHYS",
                "dc": ambush_dc,
                "consumed_item": None,
                "consumed_gold": 0,
                "reason": f"Arbiter unavailable, resolving as tactical ambush ({str(e)[:40]}).",
            }
