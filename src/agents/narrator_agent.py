"""
NarratorAgent — generates immersive text descriptions of combat events.

Methods:
  - narrate_result()       : describes the outcome of a single dice roll
  - narrate_combat_round() : translates a mechanical combat log into DM narration
  - summarize_combat()     : collapses an entire combat into one recap sentence
"""
from typing import Optional, Deque, List, Dict, Any
from src.agents.base import BaseLLMProvider
from src.models.toon_converter import TOONConverter
from src.services.data_manager import DataManager


class NarratorAgent(BaseLLMProvider):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._last_npc_rp_worthy: bool = False

    def consume_last_npc_rp_worthy(self) -> bool:
        """Reads and resets the advisory Hub RP merit flag from the last NPC reply."""
        val = bool(getattr(self, "_last_npc_rp_worthy", False))
        self._last_npc_rp_worthy = False
        return val

    @staticmethod
    def _build_context_block(
        world_lore: str = "",
        story_memory: Optional[Deque[str]] = None,
        combat_memory: Optional[Deque[str]] = None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        story_limit: int = 12,
    ) -> str:
        """Assembles clean, bounded lore, story beats, combat logs, and dungeon clues."""
        parts = []
        lore_block = DataManager.format_lore_and_clues(world_lore, active_clues, lore_char_limit=1500)
        if lore_block:
            parts.append(lore_block)
        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=story_limit)
        if story_block:
            parts.append(story_block)
        if combat_memory:
            parts.append("RECENT COMBAT HISTORY (Last few turns):\n" + "\n".join(f"- {event}" for event in list(combat_memory)))
        return ("\n" + "\n\n".join(parts) + "\n") if parts else ""

    def narrate_result(self, action_text: str, roll_result: int, dc: int, is_success: bool) -> str:
        """
        Acts as the Narrator. Describes the outcome of the dice roll.
        """
        outcome_str = "SUCCESS" if is_success else "FAILURE"

        prompt = f"""
        As the Dungeon Master, describe the outcome of this action in 1-2 immersive sentences.
        
        Action: "{action_text}"
        Dice Roll: {roll_result} (DC {dc}) -> {outcome_str}
        
        Keep it brief, vivid, and second-person ("You ...").
        Never refer to any creature or hero by technical IDs like 'e1', 'e2', or 'p1'; always use their natural name.
        CRITICAL: Unless `damage_dealt` > 0 is explicitly noted in the Action line, do NOT describe blood, broken bones, or lethal strikes — describe the tactical maneuver, distraction, or footing shift instead.
        """

        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            return f"Narrator Error: {str(e)}"

    def narrate_combat_round(
        self,
        action_log: str,
        combat_context: str,
        combat_memory: Optional[Deque[str]] = None,
        story_memory: Optional[Deque[str]] = None,
        world_lore: str = "",
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Generates immersive DM narration based on mechanically resolved actions."""
        ctx_block = self._build_context_block(
            world_lore=world_lore,
            story_memory=story_memory,
            combat_memory=combat_memory,
            active_clues=active_clues,
            global_state=global_state,
        )

        system_instruction = f"""
        You are an expert Dungeon Master in an immersive text-based RPG.
        Your job is to translate raw, mechanical combat logs into exciting, second-person narrative.
        {ctx_block}
        Current Combat State (TOON Format):
        {combat_context}
        Instructions:
        1. Keep the narration brief (2-3 sentences max).
        2. Describe the physical action dynamically.
        3. Do NOT invent new mechanical outcomes or numbers.
        4. Focus on flavor and tension. NEVER write internal IDs like e1, e2, p1, or player1 — always use natural creature/hero names.
        5. TELEGRAPH SAFETY: If the log contains `[TELEGRAPH]`, describe ONLY the ominous wind-up and energy gathering — NEVER describe the attack landing or dealing damage yet! If the log contains `[DODGED TELEGRAPH]`, describe the hero slipping clear while the blast smashes empty stone.
        CRITICAL: Do NOT use numbers. Instead, use the Health Status (e.g. "Values is Bloodied", "Grok is Critical") to describe their physical state.
        Focus on the visual impact, sound, and pain.
        """
        full_prompt = f"{system_instruction}\n\nLog to narrate:\n{action_log}"

        try:
            response = self.narrator_model.generate_content(full_prompt)
            return response.text.strip()
        except Exception:
            if "[TELEGRAPH]" in str(action_log or ""):
                return "Ominous power surges across the chamber as the foe locks in a devastating strike — act fast!"
            if "[DODGED TELEGRAPH]" in str(action_log or ""):
                return "You slip clear at the last heartbeat as the unleashed fury shatters empty stone behind you."
            return "Steel and shadow clash sharply across the chamber."

    def summarize_combat(self, combat_memory: Deque[str]) -> str:
        """
        Collapses a full queue of mechanical combat logs into a single narrative sentence.
        """
        if not combat_memory:
            return "A brief skirmish occurred."

        combat_log = "\n".join(list(combat_memory))
        prompt = f"""
        You are the DM Summarizer.
        The party just finished a combat encounter.
        Here is the mechanical log of the fight:
        
        {combat_log}
        
        Write exactly ONE single narrative sentence summarizing the entire outcome of this fight.
        Focus on who was defeated and any interesting narrative details.
        Do NOT use any numbers, stats, HP, or mechanical terms.
        """

        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception:
            return "The party emerged victorious from a brutal battle."

    # ─── Exploration Narrator Methods ─────────────────────────────────────────
    # These four methods are NEW. They do not alter any existing method above.

    def narrate_room_entry(
        self,
        node: dict,
        world_lore: str = "",
        story_memory=None,
        quest_data: dict = None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Narrates moving into a new node.
        Critically grounded: the system prompt lists ONLY the exits from
        node['connected_to'] so the LLM cannot hallucinate new paths.
        Exit node IDs are resolved to display names to prevent raw IDs in narration.
        """
        room_toon = TOONConverter.convert_room(node, quest_data=quest_data, include_exits=True)
        ctx_block = self._build_context_block(
            world_lore=world_lore,
            story_memory=story_memory,
            active_clues=active_clues,
            global_state=global_state,
        )

        event_type = node.get("event_type", "safe")
        is_cleared = bool(node.get("cleared", False))
        cleared_note = ""
        if is_cleared and event_type in ("combat", "boss", "puzzle"):
            cleared_note = "\n        STATUS NOTE: This room has ALREADY BEEN CLEARED — describe the quiet aftermath; do NOT describe active enemies attacking or an unbroken obstacle blocking the room."

        prompt = f"""
        You are the Dungeon Master narrating a player's arrival into a new room.
        {ctx_block}
        ROOM DATA (TOON Format — ONLY exits in `exits` exist):
        {room_toon}{cleared_note}

        INSTRUCTIONS:
        1. Write 2-3 sentences in second person ("You enter...", "The room...").
        2. Describe the atmosphere vividly based on `scene` above.
        3. You MAY hint at paths from `exits` by name, but you MUST NOT invent any unlisted exits.
        4. Do NOT use internal IDs like 'node_01'. Always use room names.
        5. Do NOT reveal combat specifics — just the atmosphere.
        6. Keep it immersive and tense.
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            return f"You enter {node.get('name', 'the room')}. The air is heavy with tension."

    def narrate_exploration_look(
        self,
        node: dict,
        world_lore: str = "",
        quest_data: dict = None,
        story_memory=None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        focus_target: str = "",
    ) -> str:
        """
        Describes the current room (or a specific inspected object/feature) for a LOOK/SEARCH command.
        Explicitly lists only the valid exits drawn from connected_to —
        the LLM cannot hallucinate additional paths.
        Exit node IDs are resolved to display names to prevent raw IDs in narration.
        """
        room_toon = TOONConverter.convert_room(node, quest_data=quest_data, include_exits=True)
        ctx_block = self._build_context_block(
            world_lore=world_lore,
            story_memory=story_memory,
            active_clues=active_clues,
            global_state=global_state,
        )
        focus_clean = str(focus_target or "").strip()
        focus_note = (
            f"\n        SPECIFIC INSPECT FOCUS: The player is closely inspecting \"{focus_clean}\". "
            "Focus your sensory description directly on what they find there without inventing hidden exits or ungranted items."
            if focus_clean and focus_clean.lower() not in ("around", "room", "surroundings")
            else ""
        )

        prompt = f"""
        You are the Dungeon Master. The player has asked to look around.
        {ctx_block}
        ROOM DATA (TOON Format — ONLY exits in `exits` exist):
        {room_toon}{focus_note}

        INSTRUCTIONS:
        1. Write a rich, evocative description of the room (or the inspected feature) in 3-4 sentences.
        2. Second person ("You see...", "You peer...").
        3. EXPLICITLY mention available exits from `exits` by name at the end.
           You may ONLY name exits that appear in `exits` (or say none exist if `[]`).
        4. Do NOT use internal IDs like 'node_01'. Always use room names.
        5. If `type` is combat/boss and `cleared` is False, describe signs
           of danger without inventing specific enemies — leave it ominous.
        6. Do NOT invent rooms, corridors, ungranted treasure/keys, or exits that are not listed.
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            return f"{node.get('base_description', 'You look around carefully.')}"

    def narrate_encounter_start(
        self,
        node: dict,
        enemy_name: str,
        world_lore: str = "",
        story_memory=None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        approach_outcome: str = "charge",
    ) -> str:
        """
        Cold open / Initiative phase narration.

        CEO DIRECTIVE — Lost Action Fix:
        The player's MOVE input has been fully consumed by the Exploration Router.
        This narration IS the Initiative phase. It must explicitly signal that
        combat has begun and prompt the player to take their FIRST combat action.
        The Combat Loop inherits a clean Turn 1 with no swallowed inputs.

        System prompt enforces: end with a clear 'Initiative' call-to-action.
        """
        room_toon = TOONConverter.convert_room(node, include_exits=False)
        ctx_block = self._build_context_block(
            world_lore=world_lore,
            story_memory=story_memory,
            active_clues=active_clues,
            global_state=global_state,
        )
        outcome_low = str(approach_outcome or "charge").strip().lower()
        if outcome_low == "ambush_surprise":
            approach_note = "PRE-COMBAT OUTCOME: The player successfully AMBUSHED the enemies from cover — they are caught completely off guard (Surprise Round!)."
        elif outcome_low == "enemy_alerted":
            approach_note = "PRE-COMBAT OUTCOME: The player's stealth/parley approach FAILED — the enemies spotted them first and lunge forward on high alert!"
        else:
            approach_note = "PRE-COMBAT OUTCOME: The player charges straight into battle with weapons drawn."

        prompt = f"""
        You are the Dungeon Master. A combat encounter begins now.
        {ctx_block}
        ENCOUNTER DATA (TOON Format):
        {room_toon}
        enemy: {enemy_name}
        {approach_note}

        INSTRUCTIONS:
        1. Write a dramatic, visceral 2-3 sentence encounter opening reflecting the PRE-COMBAT OUTCOME above.
        2. Describe the enemy reacting in the environment.
        3. Build maximum tension.
        4. CRITICAL: The final sentence MUST explicitly signal the start of combat
           and invite the player's first action. Use something like:
           "You seize the opening — what is your first move?" (if ambush_surprise)
           or "Roll for Initiative — what is your first move?"
        5. Second person, present tense. No mechanical numbers.
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception:
            if outcome_low == "ambush_surprise":
                return f"You catch {enemy_name} completely off guard from cover! Strike first — what is your opening move?"
            if outcome_low == "enemy_alerted":
                return f"{enemy_name} spots your approach and lunges in fury! Roll for Initiative — what is your first move?"
            return f"An enemy emerges! {enemy_name} stands before you. Roll for Initiative — what is your first move?"

    def narrate_node_cleared(
        self,
        node: dict,
        world_lore: str = "",
        cleared_by: str = "combat",
        story_memory=None,
        active_clues: Optional[List[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Post-resolution narration when the node is marked cleared.
        Called after combat VICTORY or puzzle SUCCESS.
        cleared_by: 'combat' or 'puzzle' — changes the tone and content.
        """
        room_toon = TOONConverter.convert_room(node, include_exits=False)
        lore_context = self._build_context_block(
            world_lore=world_lore,
            story_memory=story_memory,
            active_clues=active_clues,
            global_state=global_state,
        )

        if cleared_by == "stealth":
            prompt = f"""
        You are the Dungeon Master. The player just SNUCK PAST the enemies in this chamber without fighting.
        {lore_context}
        ROOM DATA (TOON Format):
        {room_toon}

        INSTRUCTIONS:
        1. Write 2-3 vivid sentences describing the hero slipping unseen past distracted sentries or shadows.
        2. Capture the held-breath tension as danger passes by inches away without blades being drawn.
        3. End with a quiet nudge toward unexplored passages ahead.
        4. Second person. No mechanical numbers, DC values, or HP.
        """
            fallback = f"Clinging to the shadows of {node.get('name', 'the chamber')}, you slip cleanly past the patrolling threats without raising an alarm."
        elif cleared_by == "parley":
            prompt = f"""
        You are the Dungeon Master. The player just RESOLVED AN ENCOUNTER BY PARLEY / DIPLOMACY / INTIMIDATION — no blood was spilled.
        {lore_context}
        ROOM DATA (TOON Format):
        {room_toon}

        INSTRUCTIONS:
        1. Write 2-3 sentences describing weapons lowering, grudging respect, a deal struck, or foes backing down in peace.
        2. Show the sudden shift from hostility to uneasy truce or reluctant departure.
        3. End with a brief open nudge toward the rest of the chamber and exits ahead.
        4. Second person. No mechanical numbers, DC values, or HP.
        """
            fallback = f"Weapons lower across {node.get('name', 'the chamber')}. Your words settle the standoff without bloodshed, leaving the way clear."
        elif cleared_by == "puzzle":
            puzzle_obstacle = node.get("puzzle_obstacle", "an obstacle")
            prompt = f"""
        You are the Dungeon Master. The player has just SOLVED A PUZZLE or overcome an obstacle.
        {lore_context}
        ROOM DATA (TOON Format):
        {room_toon}
        obstacle_overcome: {puzzle_obstacle}

        INSTRUCTIONS:
        1. Write 2-3 sentences describing the satisfaction of solving the puzzle.
        2. Describe the obstacle clearing away — a door opening, gas dissipating, a lock clicking.
        3. End with a brief nudge toward what lies ahead — keep it open-ended.
        4. Second person. No mechanical numbers, DC values, or HP.
        5. Do NOT mention combat, enemies, foes, or battle — this was a puzzle, not a fight.
        """
            fallback = f"The obstacle yields before you, clearing the way in {node.get('name', 'the chamber')}."
        else:
            prompt = f"""
        You are the Dungeon Master. The player has just won a combat encounter.
        {lore_context}
        ROOM DATA (TOON Format):
        {room_toon}

        INSTRUCTIONS:
        1. Write 2-3 sentences describing the aftermath of victory.
        2. The silence after battle. The cost of the fight. The smell of ash or blood.
        3. End with a brief nudge toward what lies ahead — keep it open-ended.
        4. Second person. No mechanical numbers or HP.
        """
            fallback = f"The last enemy falls. The room is yours now. Silence returns to {node.get('name', 'the chamber')}."
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception:
            return fallback

    def narrate_hub_welcome(
        self,
        player_name: str,
        world_lore: str = "",
        story_memory=None,
        prologue_text: str = "",
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Generates a welcome/re-entry narration for the Hub.
        Used both for new arrivals and returning adventurers.

        prologue_text: If provided (new game), it is injected as grounding context so the
        narrator references the actual journey just described, preventing hallucination.
        """
        lore_context = DataManager.format_lore_and_clues(world_lore, None, lore_char_limit=1500)
        lore_context = f"\n{lore_context}\n" if lore_context else ""

        # Build context block based on what we know about this character's history
        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=12)
        if prologue_text:
            # New arrival: we have the exact prologue — use it as grounding truth
            history_context = f"\nTHE JOURNEY THAT LED HERE (from the opening prologue):\n{prologue_text}\n"
            context_note = (
                "The player has JUST arrived at the Guild. They survived the journey described above."
                " Your welcome MUST reference specific details from that journey — do NOT invent new events."
                " The tone is relief mixed with guarded optimism. They made it."
            )
        elif story_block:
            history_context = f"\nADVENTURER'S RECENT HISTORY:\n{story_block}\n"
            context_note = "They are RETURNING to the guild after recent adventures. Reference what they've been through."
        else:
            history_context = ""
            context_note = "They are arriving at the guild for the first time with no known history yet."

        prompt = f"""
        You are the Dungeon Master narrating the moment a player steps through the doors of the Adventurer's Guild.
        {lore_context}{history_context}
        Player: {player_name}
        Situation: {context_note}

        INSTRUCTIONS:
        1. Write 2-3 sentences in second person ("You step inside...", "The warmth...").
        2. Describe the immediate sensory contrast: warm Guild interior vs. the dangerous world outside.
        3. CRITICAL: If a prologue journey was provided above, you MUST naturally reference those specific events
           (the peril, the atmosphere, the close call). Do NOT invent new events or locations not in the prologue.
        4. End by gesturing toward the Quest Board — adventure still awaits, just on your terms now.
        5. No mechanical terms. Second person. Present tense.
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception as e:
            return f"The Guildhall doors swing open to welcome you, {player_name}. The hearth crackles against the cold outside. The Quest Board beckons."

    def narrate_merchant_voice(
        self,
        player,
        event_type: str = "greeting",
        item_name: str = "",
        world_lore: str = "",
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Voices the Guild Quartermaster using TOON context only (never prices or stats)."""
        event_key = "cannot_afford" if str(event_type or "").strip().lower() == "broke" else str(event_type or "greeting").strip().lower()
        shop_toon = TOONConverter.convert_merchant_context(player, event_key, item_name, global_state=global_state)
        lore_ctx = DataManager.format_lore_and_clues(world_lore, None, lore_char_limit=800)
        lore_block = f"\n{lore_ctx}\n" if lore_ctx else ""
        fallbacks = {
            "greeting": f"\"Step up to the counter, {player.name}. Steel and draughts don't forge themselves.\"",
            "buy": f"\"A fine pick — that {item_name or 'supply'} may keep your bones in one piece out there.\"",
            "sell": f"\"I'll take that {item_name or 'salvage'} off your hands. Coin's weighed fair on the Guild scale.\"",
            "cannot_afford": "\"Come back when your coin pouch is a little heavier, adventurer.\"",
            "broke": "\"Come back when your coin pouch is a little heavier, adventurer.\"",
            "leave": "\"Watch your back in the dark, hero. Bring back something worth appraising.\"",
        }
        prompt = f"""
        You are the seasoned Quartermaster running the Adventurer's Guild Armory & Apothecary.
        {lore_block}
        SHOP CONTEXT (TOON):
        {shop_toon}

        INSTRUCTIONS:
        1. Speak 1-2 short, atmospheric in-character sentences reacting to `{event_key}` (`cannot_afford` means the hero lacks enough gold coins to purchase `{item_name or 'the item'}`, NOT that any item is broken or damaged).
        2. NEVER quote gold prices, discounts, stats, HP numbers, or invent extra items for sale.
        3. If `world_reputation` or `world_flags` appear in TOON, subtly reflect warmth for Trusted/Revered heroes or guarded caution for Wary/Infamous/Feared heroes (still never quoting numbers/discounts).
        4. Second person dialogue in quotes, grounded in the world lore.
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            text = response.text.strip()
            return text or fallbacks.get(event_key, fallbacks["greeting"])
        except Exception:
            return fallbacks.get(event_key, fallbacks["greeting"])

    def narrate_npc_dialogue(
        self,
        player,
        npc_spec: Dict[str, Any],
        player_prompt: str = "",
        world_lore: str = "",
        story_memory=None,
        global_state: Optional[Dict[str, Any]] = None,
        active_chapter: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Generates grounded in-character Guildhall NPC dialogue over TOON + `story_memory`.
        NPCs remember real past quests, rescues, level-ups, and active campaign chapters.
        """
        npc_toon = TOONConverter.convert_npc_context(player, npc_spec, global_state=global_state, active_chapter=active_chapter)
        lore_ctx = DataManager.format_lore_and_clues(world_lore, None, lore_char_limit=1200)
        story_block = DataManager.build_story_context(story_memory, global_state, recent_limit=12)
        ctx_parts = [p for p in (lore_ctx, story_block) if p]
        ctx_block = ("\n" + "\n\n".join(ctx_parts) + "\n") if ctx_parts else ""

        npc_name = npc_spec.get("name", "Guild Ally")
        npc_role = npc_spec.get("role", "Guild Member")
        npc_persona = npc_spec.get("personality", "A helpful veteran of the Adventurer's Guild.")
        chapter_note = (
            f"\nACTIVE CAMPAIGN CONTRACT: {active_chapter['name']} — {active_chapter['description']}"
            if isinstance(active_chapter, dict)
            else "\nACTIVE CAMPAIGN STATUS: All chapters of The Shattered Signet Conspiracy are complete!"
        )
        ask_line = f"\nPLAYER SAYS TO {npc_name.upper()}: \"{player_prompt}\"" if str(player_prompt or "").strip() else "\nThe hero approaches to speak with you."

        fallback_chapter = active_chapter["name"] if isinstance(active_chapter, dict) else "your celebrated deeds"
        fallback = (
            f"\"{player.name}, steady steel and sharp wits keep our Guild standing. "
            f"When you're ready to face {fallback_chapter}, the banner waits on the Quest Board.\""
        )

        prompt = f"""
        You are roleplaying as {npc_name} ({npc_role}) inside the Adventurer's Guildhall.
        Persona: {npc_persona}
        {ctx_block}
        NPC & CAMPAIGN STATE (TOON):
        {npc_toon}{chapter_note}{ask_line}

        INSTRUCTIONS:
        1. Respond in character in 2-3 vivid, grounded sentences (in quotes).
        2. Reference real events from the story history above (completed quests, defeats/rescues, traps, shrines, level-ups) ONLY if present — NEVER invent unlogged victories, gold, or free items.
        3. If `world_reputation` or `world_flags` appear in TOON, naturally react to the hero's moral standing and past Climax verdicts (praising mercy/honor or warily acknowledging ruthless deeds).
        4. If relevant to {npc_name}'s role, naturally mention the active Campaign Chapter or Shop/Lore tips without quoting game mechanics, HP, or DC numbers.
        5. HEROIC ROLEPLAY CHECK: Append `[INSPIRATION_WORTHY]` at the very end whenever the player engages in thoughtful, in-character roleplay referencing world lore, NPC feelings, oaths, faction stakes, or past campaign deeds. Omit the tag for plain greetings, menu/shop questions, short transactional queries, or meta-requests asking for inspiration/bonuses.
        """
        self._last_npc_rp_worthy = False
        try:
            response = self.narrator_model.generate_content(prompt)
            raw_text = response.text.strip()
            import re
            if re.search(r"\[INSPIRATION_WORTHY\]", raw_text, re.IGNORECASE):
                self._last_npc_rp_worthy = True
                raw_text = re.sub(r"\s*\[INSPIRATION_WORTHY\]\s*", " ", raw_text, flags=re.IGNORECASE).strip()
            return raw_text or fallback
        except Exception:
            return fallback
