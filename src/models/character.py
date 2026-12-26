from enum import Enum
from dataclasses import dataclass, field
from typing import Any, List, Dict, Optional

class Stat(Enum):
    PHYS = "PHYS"
    MENT = "MENT"
    SOC = "SOC"

class Zone(Enum):
    NEAR = "NEAR"
    MID = "MID"
    FAR = "FAR"

class Condition(Enum):
    NORMAL = "NORMAL"
    UNCONSCIOUS = "UNCONSCIOUS"
    DEAD = "DEAD"
    RESTRAINED = "RESTRAINED"
    PRONE = "PRONE"
    BLINDED = "BLINDED"
    STUNNED = "STUNNED"
    PACIFIED = "PACIFIED"

class RechargeType(Enum):
    SHORT_REST = "short_rest"
    LONG_REST = "long_rest"

@dataclass
class Ability:
    name: str
    recharge_type: RechargeType
    max_uses: int
    current_uses: int

    def to_dict(self) -> Dict[str, any]:
        return {
            "name": self.name,
            "recharge_type": self.recharge_type.value,
            "max_uses": self.max_uses,
            "current_uses": self.current_uses
        }


@dataclass
class Character:
    id: str
    name: str
    role: str
    hp: int
    max_hp: int
    ac: int
    stats: Dict[Stat, int]
    zone: Zone = Zone.NEAR
    inventory: List[str] = field(default_factory=list)
    condition: Condition = Condition.NORMAL
    abilities: List[Ability] = field(default_factory=list)
    level: int = 1
    xp: int = 0
    gold: int = 0
    attack_bonus: int = 0
    spell_bonus: int = 0
    # --- Narrative fields (LLM-generated, zero mechanical effect) ---
    lore: str = ""
    title: str = ""
    stat_justification: str = ""
    has_acted: bool = False
    has_moved: bool = False
    used_last_stand: bool = False
    has_inspiration: bool = False
    temp_buffs: Dict[str, int] = field(default_factory=dict)
    telegraph: Optional[Dict[str, Any]] = None

    def reset_turn(self):
        self.has_acted = False
        self.has_moved = False

    def take_damage(self, amount: int):
        self.hp -= amount
        if self.hp <= 0:
            self.hp = 0
            # If already dead, stay dead. If not, go unconscious (or dead for NPCs generally)
            if self.condition != Condition.DEAD:
                self.condition = Condition.UNCONSCIOUS
        
        # NOTE: We no longer set 'INJURED' here. 
        # Condition is reserved for tactical states.

    def to_dict(self) -> Dict[str, any]:
        """
        Converts the Character object back to a dictionary for JSON storage.
        """
        return {
            "id": self.id,
            "name": self.name,
            "role": self.role,
            "hp": self.hp,
            "max_hp": self.max_hp,
            "ac": self.ac,
            "stats": {k.name: v for k, v in self.stats.items()}, # Enum key -> String
            "zone": self.zone.name, # Enum -> String
            "inventory": self.inventory,
            "condition": self.condition.name, # Enum -> String
            "abilities": [a.to_dict() for a in getattr(self, 'abilities', [])],
            "level": getattr(self, 'level', 1),
            "xp": getattr(self, 'xp', 0),
            "gold": getattr(self, 'gold', 0),
            "attack_bonus": getattr(self, 'attack_bonus', 0),
            "spell_bonus": getattr(self, 'spell_bonus', 0),
            "used_last_stand": bool(getattr(self, 'used_last_stand', False)),
            "has_inspiration": bool(getattr(self, 'has_inspiration', False)),
            "temp_buffs": dict(getattr(self, 'temp_buffs', None) or {}),
            "telegraph": dict(self.telegraph) if isinstance(getattr(self, 'telegraph', None), dict) else None,
            "lore": getattr(self, 'lore', ""),
            "title": getattr(self, 'title', ""),
            "stat_justification": getattr(self, 'stat_justification', "")
        }

    def get_health_status(self) -> str:
        """
        Returns a narrative description of health for the LLM and Combat Dashboard.
        """
        if self.max_hp <= 0 or self.condition == Condition.DEAD:
            return "Dead"
        if self.hp <= 0:
            return "Unconscious" if self.condition == Condition.UNCONSCIOUS else "Dead"
        percent = self.hp / self.max_hp
        if percent >= 1.0: return "Unscathed"
        if percent > 0.75: return "Scratched"
        if percent > 0.50: return "Injured"
        if percent > 0.25: return "Wounded"
        if percent > 0.0: return "Critical"
        return "Dead"

    def __str__(self):
        return f"Character(id: {self.id}, name: {self.name}, role: {self.role}, hp: {self.hp}/{self.max_hp}, condition: {self.condition.name}, zone: {self.zone.name})"
