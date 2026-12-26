"""
TacticianAgent — Specialized Boss Tactical Director (Multi-Agent Layer #7).

Reads compact TOON combat state + boss/world theme and outputs 1-line TOON
tactical decisions (`TELEGRAPH` vs `ATTACK`, themed move name, target zone,
save stat, condition, vivid telegraph cue, and Phase-2 Enrage warcries).

CRITICAL: Never mutates game state and never controls numeric damage/DC math;
`src/logic/tactics.py` strictly clamps & validates every returned field.
"""
from typing import Any, Deque, Dict, List, Optional
from src.agents.base import BaseLLMProvider
from src.models.character import Character
from src.models.toon_converter import TOONConverter


class TacticianAgent(BaseLLMProvider):
    """TOON-native Boss strategist for telegraphed zone attacks & Phase-2 Enrage."""

    def plan_boss_turn(
        self,
        boss: Character,
        party: List[Character],
        enemies: List[Character],
        round_number: int = 1,
        world_lore: str = "",
        combat_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        can_telegraph: bool = True,
        enraged: bool = False,
    ) -> Dict[str, Any]:
        """
        Proposes a themed Boss turn decision in 1-line TOON:
          decision:TELEGRAPH|move_name:...|target_zone:NEAR|save_stat:PHYS|condition:PRONE|cue:...
        or
          decision:ATTACK|move_name:|target_zone:NEAR|save_stat:PHYS|condition:NONE|cue:...
        Falls back gracefully to `{}` on API errors (Python `validate_boss_plan` supplies themed defaults).
        """
        toon_state = TOONConverter.convert(party, enemies, global_state=global_state)
        recent = " ; ".join(list(combat_memory)[-5:]) if combat_memory else "Opening clash."
        lore_snip = str(world_lore or "").strip()[:420]
        hp_pct = int(round((boss.hp / max(1, boss.max_hp)) * 100))
        phase_str = "PHASE 2 (ENRAGED!)" if enraged else "PHASE 1"

        prompt = f"""
You are the Boss Tactical Director for a Lite 5e TTRPG engine.
Analyze the TOON battlefield and choose the Boss's next tactical move.

WORLD THEME SNIPPET:
{lore_snip or 'Classic dark fantasy dungeon.'}

RECENT COMBAT BEATS:
{recent}

BATTLEFIELD STATE (TOON):
{toon_state}

ACTIVE BOSS: {boss.name} (HP {boss.hp}/{boss.max_hp} = {hp_pct}%, Zone: {boss.zone.name}, {phase_str}, Round: {round_number})
TELEGRAPH AVAILABLE THIS TURN: {can_telegraph}

TACTICAL RULES:
1. If TELEGRAPH AVAILABLE is False, you MUST output `decision:ATTACK`.
2. If TELEGRAPH AVAILABLE is True, strongly favor `decision:TELEGRAPH` on dramatic turns (especially if the hero is hiding in MID/FAR, defending, or Boss is ENRAGED) so the player gets a thrilling 1-turn warning to MOVE out of the danger zone, DEFEND, or INTERRUPT the charge!
3. Match `target_zone` to a zone where a living player stands (`NEAR`, `MID`, or `FAR`) — punish ranged campers in `FAR` with ranged/mental/elemental waves, or melee brawlers in `NEAR` with heavy slams/cleaves!
4. Pick a vivid, world-appropriate `move_name` (2-3 words max, NO generic numbers) and a tense 1-sentence `cue` describing the wind-up (do NOT mention HP, AC, DC, or dice numbers!).
5. `save_stat` MUST be one of: `PHYS`, `MENT`, `SOC`.
6. `condition` MUST be one of: `PRONE`, `BLINDED`, `RESTRAINED` (or `NONE` if `decision:ATTACK`).

STRICT 1-LINE TOON OUTPUT ONLY (no markdown, no explanation, no pipes inside text):
decision:TELEGRAPH|move_name:Cinder Cataclysm|target_zone:NEAR|save_stat:PHYS|condition:PRONE|cue:The Warlord slams his blazing greatsword into the stone, igniting a searing ring across NEAR!
"""
        try:
            response = self.model.generate_content(prompt)
            decoded = TOONConverter.decode(response.text.strip())
            return decoded if isinstance(decoded, dict) else {}
        except Exception:
            return {}

    def generate_boss_enrage_cry(
        self,
        boss: Character,
        world_lore: str = "",
        combat_memory: Optional[Deque[str]] = None,
    ) -> str:
        """Generates a vivid 1-sentence Phase-2 Enrage warcry grounded in boss/world lore."""
        fallback = f'"{boss.name} roars in fury as dark power surges through its frame — Phase 2 begins!"'
        lore_snip = str(world_lore or "").strip()[:300]
        recent = " ; ".join(list(combat_memory)[-3:]) if combat_memory else ""

        prompt = f"""
You are a TTRPG Boss entering Phase 2 (Enraged at <=50% HP).
Boss: {boss.name} (HP {boss.hp}/{boss.max_hp})
World Theme: {lore_snip or 'Classic fantasy'}
Recent Exchange: {recent or 'The hero drew blood.'}

Output ONLY a single-line TOON key:value with a dramatic 1-sentence Phase-2 warcry/transformation (max 140 chars, NO game numbers, NO pipes inside text):
cry:Enough! The seals break—feel the true wrath of the Hollow Regent!
"""
        try:
            response = self.model.generate_content(prompt)
            decoded = TOONConverter.decode(response.text.strip())
            cry = str(decoded.get("cry") or "").strip() if isinstance(decoded, dict) else ""
            if cry:
                return cry
            raw = response.text.strip().splitlines()[0].strip()
            return raw if raw and len(raw) <= 180 else fallback
        except Exception:
            return fallback
