import random
from typing import List, Optional
from src.models.character import Character, Stat, Condition

class InitiativeQueue:
    """
    Manages turn order in combat by rolling initiative for all combatants
    and cycling through them queue-style.
    """
    def __init__(
        self,
        party: List[Character],
        enemies: List[Character],
        surprise_party: bool = False,
        enemy_init_bonus: int = 0,
    ):
        self.party_ids = {p.id for p in party}
        self.enemy_ids = {e.id for e in enemies}
        self.combatants = party + enemies
        self.surprise_party = bool(surprise_party)
        self.enemy_init_bonus = int(enemy_init_bonus or 0)
        self.queue: List[Character] = []
        self.round_number = 1
        self.current_index = 0
        self._roll_initiative()

    def _roll_initiative(self):
        """Rolls 1d20 + PHYS bonus for all combatants and sorts them."""
        party_inits = []
        enemy_inits = []
        for char in self.combatants:
            bonus = char.stats.get(Stat.PHYS, 0)
            is_enemy = (char.id in self.enemy_ids) or (char.id not in self.party_ids)
            if is_enemy and self.enemy_init_bonus:
                bonus += self.enemy_init_bonus
            init_roll = random.randint(1, 20) + bonus
            if is_enemy:
                enemy_inits.append((char, init_roll))
            else:
                party_inits.append((char, init_roll))

        if self.surprise_party:
            party_inits.sort(key=lambda x: x[1], reverse=True)
            enemy_inits.sort(key=lambda x: x[1], reverse=True)
            initiatives = party_inits + enemy_inits
            header = "\n🎲 --- INITIATIVE ORDER (⚡ SURPRISE!) --- 🎲"
        else:
            initiatives = party_inits + enemy_inits
            initiatives.sort(key=lambda x: x[1], reverse=True)
            header = "\n🎲 --- INITIATIVE ORDER --- 🎲"

        # Build pure queue and position on first conscious / non-pacified actor
        self.queue = [char for char, _ in initiatives]
        self.current_index = -1
        for idx, char in enumerate(self.queue):
            if char.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                self.current_index = idx
                char.reset_turn()
                break

        print(header)
        for i, (char, init_roll) in enumerate(initiatives):
            suffix = " (Surprise!)" if (self.surprise_party and char.id in self.party_ids) else ""
            print(f"{i+1}. {char.name} ({init_roll}){suffix}")
        print("----------------------------\n")

    def get_current_actor(self) -> Optional[Character]:
        """Returns the character whose turn it currently is."""
        if not self.queue or self.current_index < 0 or self.current_index >= len(self.queue):
            return None
            
        return self.queue[self.current_index]

    def advance_turn(self):
        """Moves to the next conscious character in the queue without unbounded recursion."""
        if not self.queue:
            return

        for _ in range(len(self.queue)):
            self.current_index += 1
            if self.current_index >= len(self.queue):
                self.current_index = 0
                self.round_number += 1
                print(f"\n🔄 --- ROUND {self.round_number} --- 🔄\n")

            next_actor = self.get_current_actor()
            if next_actor and next_actor.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                next_actor.reset_turn()
                return

    def is_combat_over(self) -> bool:
        """
        Combat is over if all party members are down or all enemies are down/pacified.
        """
        party_alive = False
        enemies_alive = False
        enemy_roles = {"monster", "villain", "enemy", "minion", "skirmisher", "brute", "boss", "robotics engineer"}

        for char in self.combatants:
            is_enemy = (char.id in self.enemy_ids) or (
                char.id not in self.party_ids and char.role.lower() in enemy_roles
            )
            if is_enemy:
                if char.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]:
                    enemies_alive = True
            else:
                if char.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]:
                    party_alive = True

        return not (party_alive and enemies_alive)
