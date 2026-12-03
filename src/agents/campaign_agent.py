"""
CampaignAgent — manages long-form session narrative generation.

Methods:
  - generate_recap()    : "Previously on..." summary from campaign log
  - generate_prologue() : Cold Open cinematic intro + enemy tag
"""
from typing import List, Dict, Optional, Any
from src.agents.base import BaseLLMProvider
from src.models.toon_converter import TOONConverter
from src.services.data_manager import DataManager


class CampaignAgent(BaseLLMProvider):

    def generate_recap(
        self,
        log_lines: Optional[List[str]] = None,
        story_memory=None,
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Generates a 'Previously on...' recap preferring compact story_memory/prologue
        over noisy raw log lines (filtering ASCII borders & empty chatter on fallback).
        """
        compact_story = DataManager.build_story_context(story_memory, global_state, recent_limit=20)
        if compact_story:
            context_block = compact_story
        else:
            cleaned = []
            for raw in (log_lines or []):
                line = str(raw).strip()
                if not line or line.startswith(("===", "---", "───", "⚔️", "🏆", "💀")):
                    continue
                cleaned.append(line)
            context_block = "\n".join(cleaned[-25:]) if cleaned else "A new journey begins."

        prompt = f"""
        You are the Narrator of an ongoing TTRPG campaign.
        Read the following compact adventure record and write a short, dramatic "Previously on..." recap (3-4 sentences max).

        ADVENTURE RECORD:
        {context_block}
        """
        try:
            response = self.narrator_model.generate_content(prompt)
            return response.text.strip()
        except Exception:
            return "Previously on our adventure... (Recap generation failed)."

    def generate_prologue(self, character_toon: str, world_lore: str) -> Dict[str, str]:
        """
        Generates a narrative 'Cold Open' that ends with the player arriving at
        the Adventurer's Guild. Python saves the result to story_memory so the
        hub narrator can reference it directly.
        """
        prompt = f"""
        You are the Dungeon Master starting a new campaign.
        Write an atmospheric "Cold Open" prologue in 3 beats.

        CHARACTER:
        {character_toon}

        WORLD LORE:
        {world_lore}

        THE THREE BEATS (follow this structure exactly):
        BEAT 1 (World Introduction): 1-2 sentences. Paint the atmosphere of the world.
        BEAT 2 (The Peril): 1-2 sentences. The character faces or narrowly escapes a danger on their way through the city.
        BEAT 3 (Arrival — MANDATORY): The character SURVIVES and arrives at the Adventurer's Guild.
          Your final 1-2 sentences MUST describe the character pushing open the heavy wooden doors
          of the Adventurer's Guild and stepping inside. This is NOT optional.
          Do NOT end on a cliffhanger. Do NOT end in the middle of a fight. The journey ENDS at the Guild.

        OUTPUT FORMAT (STRICT):
        One single line. Keys separated by '|'. No real newlines — use '\\n' for paragraph breaks.
        Example: prologue:Beat 1 text.\\n\\nBeat 2 text.\\n\\nBeat 3 ending at guild.|enemy_type:goblin
        (enemy_type is a placeholder for the world's main threat. It is NOT used in this scene.)
        """
        try:
            response = self.model.generate_content(prompt)
            raw_text = response.text.strip()
            # Hack for Gemini Flash Lite ignoring the prologue tag
            if not raw_text.lower().startswith("prologue:"):
                raw_text = "prologue:" + raw_text

            data = TOONConverter.decode(raw_text)
            data["prologue"] = str(data.get("prologue") or "You begin your journey, but danger approaches...")
            data["enemy_type"] = str(data.get("enemy_type") or "goblin").lower().strip() or "goblin"
            return data
        except Exception:
            try:
                import traceback
                import os
                os.makedirs("data", exist_ok=True)
                with open("data/error_log.txt", "w") as f:
                    f.write(traceback.format_exc())
            except Exception:
                pass
            return {"prologue": "You awaken in a dark dungeon. An enemy approaches!", "enemy_type": "goblin"}
