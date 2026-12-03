from typing import List, Dict, Any
from src.models.character import Character, Condition, RechargeType, Stat
import random

class TimeManager:
    """Handles time progression and ability logic during Short and Long rests."""

    @staticmethod
    def _update_phase(hour: int) -> str:
        if 5 <= hour < 12:
            return "Morning"
        elif 12 <= hour < 17:
            return "Afternoon"
        elif 17 <= hour < 21:
            return "Evening"
        else:
            return "Night"

    @staticmethod
    def advance_hours(global_state: Dict[str, Any], hours: int) -> None:
        """Advances in-game clock by N hours, wrapping days and refreshing phase."""
        if not isinstance(global_state, dict):
            return
        safe_hours = max(0, int(hours))
        time_data = global_state.setdefault("time", {"day": 1, "hour": 8, "phase": "Morning"})
        time_data["hour"] = int(time_data.get("hour", 8)) + safe_hours
        if time_data["hour"] >= 24:
            time_data["day"] = int(time_data.get("day", 1)) + (time_data["hour"] // 24)
            time_data["hour"] = time_data["hour"] % 24
        time_data["phase"] = TimeManager._update_phase(time_data["hour"])

    @staticmethod
    def apply_short_rest(party: List[Character], global_state: Dict[str, Any]) -> str:
        # Advance time by 1 hour
        TimeManager.advance_hours(global_state, 1)

        logs = []
        for p in party:
            if p.condition == Condition.DEAD:
                logs.append(f"{p.name} has fallen permanently and cannot rest.")
                continue

            # Short rest restores 50% Max HP (capped at max_hp) and stabilizes conscious/debuffed heroes
            old_hp = p.hp
            heal_amt = max(1, int(p.max_hp) // 2)
            p.hp = min(p.max_hp, max(0, old_hp) + heal_amt)
            actual_heal = p.hp - old_hp
            if p.hp > 0 and p.condition != Condition.NORMAL:
                p.condition = Condition.NORMAL

            # Reset Short Rest abilities
            restored = []
            for a in p.abilities:
                if a.recharge_type == RechargeType.SHORT_REST and a.current_uses < a.max_uses:
                    a.current_uses = a.max_uses
                    restored.append(a.name)

            log = f"{p.name} takes a short rest, recovering {actual_heal} HP."
            if restored:
                log += f" Refreshed: {', '.join(restored)}."
            logs.append(log)

        return " ".join(logs)

    @staticmethod
    def apply_long_rest(party: List[Character], global_state: Dict[str, Any]) -> str:
        # Advance time by 8 hours
        TimeManager.advance_hours(global_state, 8)

        logs = []
        for p in party:
            if p.condition == Condition.DEAD:
                logs.append(f"{p.name} has fallen permanently and cannot rest.")
                continue

            # Long rest restores full HP and clears temporary conditions/UNCONSCIOUS and delve shrine buffs
            p.hp = p.max_hp
            p.temp_buffs = {}
            if p.condition != Condition.NORMAL:
                p.condition = Condition.NORMAL

            # Reset ALL abilities
            restored = []
            for a in p.abilities:
                if a.current_uses < a.max_uses:
                    a.current_uses = a.max_uses
                    restored.append(a.name)

            log = f"{p.name} takes a long rest, returning to full health."
            if restored:
                log += " All abilities refreshed."
            logs.append(log)

        return " ".join(logs)

    @staticmethod
    def advance_turn(global_state: Dict[str, Any]):
        global_state["turn_counter"] = global_state.get("turn_counter", 0) + 1
