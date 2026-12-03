import random
from typing import List
from src.models.character import Character, Condition, Stat
from src.logic.dice_roller import roll
from src.logic.rules_engine import RulesEngine

class EnemyAI:
    """
    Stateless AI Logic for controlling Enemy Actions.
    Adopts a 'Side Initiative' approach where all enemies act after the player team.
    """

    @staticmethod
    def _format_save_log(enemy_name: str, attack_name: str, save_res: dict) -> str:
        cond = f" and became {save_res['condition_applied']}" if save_res.get("condition_applied") else ""
        verb = "evaded part of" if save_res["success"] else "was struck by"
        return (
            f"🎲 [SAVING THROW] {enemy_name} unleashes {attack_name}! "
            f"{save_res['target_name']} {verb} it ({save_res['stat']} Save "
            f"{save_res['total']} vs DC {save_res['dc']}) for {save_res['damage_taken']} damage{cond}."
        )

    @staticmethod
    def take_single_turn(enemy: Character, party: List[Character], round_number: int = 1) -> List[str]:
        """
        Executes the turn for a single enemy.
        Returns a list of log strings describing what happened.
        """
        logs = []
        
        if enemy.condition in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.STUNNED, Condition.PACIFIED]:
            if enemy.condition == Condition.PACIFIED:
                logs.append(f"🕊️ {enemy.name} is {enemy.condition.name} and chooses not to attack.")
            elif enemy.condition == Condition.STUNNED:
                logs.append(f"⚡ {enemy.name} is STUNNED and loses their turn (recovers afterwards).")
                enemy.condition = Condition.NORMAL
            else:
                logs.append(f"⚠️ {enemy.name} is {enemy.condition.name} and cannot act!")
            return logs
            
        # 2. Filter Valid Targets (Living Players)
        valid_targets = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
        
        if not valid_targets:
            logs.append("The enemies look around, finding no standing threats.")
            return logs

        # 3. Execution (Smart AI)
        # Priority 1: Proximity (Same Zone)
        # Priority 2: Weakness (Lowest HP)
        
        # 1. Filter by Zone
        proximity_targets = [p for p in valid_targets if p.zone == enemy.zone]
        candidates = proximity_targets if proximity_targets else valid_targets
        
        # 2. Filter by Weakness (Lowest HP)
        # Find the minimum HP among candidates
        min_hp = min(c.hp for c in candidates)
        weakest_targets = [c for c in candidates if c.hp == min_hp]
        
        # 3. Final Selection (Random among the "best" targets)
        target = random.choice(weakest_targets)
        
        # B. Perform Action (Move then Attack)
        from src.models.character import Zone
        all_zones = [Zone.NEAR, Zone.MID, Zone.FAR]
        
        enemy_idx = all_zones.index(enemy.zone)
        target_idx = all_zones.index(target.zone)
        distance = abs(enemy_idx - target_idx)
        
        # Move closer if out of range (standing up from PRONE consumes movement; RESTRAINED prevents advance)
        if distance > 0:
            if enemy.condition == Condition.PRONE:
                enemy.condition = Condition.NORMAL
                logs.append(f"🧍 {enemy.name} scrambles back to their feet cleanly.")
            elif enemy.condition == Condition.RESTRAINED:
                logs.append(f"⛓️ {enemy.name} is RESTRAINED and cannot advance!")
            else:
                step = 1 if target_idx > enemy_idx else -1
                new_zone = all_zones[enemy_idx + step]
                enemy.zone = new_zone
                logs.append(f"🏃 👹 {enemy.name} moves to the {new_zone.name} zone toward {target.name}.")
                
        # (Re-evaluate distance after moving)
        enemy_idx = all_zones.index(enemy.zone)
        distance = abs(enemy_idx - target_idx)
            
        # Target Selection: Bosses & Brutes unleash Saving-Throw specials on even rounds (round >= 2)
        used_special = False
        role_low = str(getattr(enemy, "role", "") or "").strip().lower()
        if round_number >= 2 and round_number % 2 == 0:
            if role_low == "boss":
                if distance == 0:
                    dmg = max(1, roll("1d8")["total"] + enemy.stats.get(Stat.PHYS, 0))
                    save_res = RulesEngine.resolve_saving_throw(
                        target,
                        Stat.PHYS,
                        dc=13,
                        damage=dmg,
                        half_on_save=True,
                        on_fail_condition=Condition.PRONE,
                        source_name=f"{enemy.name}'s Tremor Slam",
                    )
                    logs.append(EnemyAI._format_save_log(enemy.name, "Tremor Slam", save_res))
                else:
                    dmg = max(1, roll("1d8")["total"] + enemy.stats.get(Stat.MENT, 0))
                    save_res = RulesEngine.resolve_saving_throw(
                        target,
                        Stat.MENT,
                        dc=13,
                        damage=dmg,
                        half_on_save=True,
                        on_fail_condition=Condition.BLINDED,
                        source_name=f"{enemy.name}'s Dread Pulse",
                    )
                    logs.append(EnemyAI._format_save_log(enemy.name, "Dread Pulse", save_res))
                used_special = True
            elif role_low == "brute" and distance == 0:
                dmg = max(1, roll("1d6")["total"] + enemy.stats.get(Stat.PHYS, 0))
                save_res = RulesEngine.resolve_saving_throw(
                    target,
                    Stat.PHYS,
                    dc=12,
                    damage=dmg,
                    half_on_save=True,
                    on_fail_condition=Condition.PRONE,
                    source_name=f"{enemy.name}'s Crushing Sweep",
                )
                logs.append(EnemyAI._format_save_log(enemy.name, "Crushing Sweep", save_res))
                used_special = True

        # Standard melee attack when not using a special ability
        if not used_special and distance == 0:
            # Now, attempt attack
            # Reusing the RulesEngine from Path A
            result = RulesEngine.resolve_attack(enemy, target)
            
            if not result['is_hit'] and result.get('message') == 'Target is out of melee range!':
                # They moved but couldn't reach
                pass
            else:
                # C. Format Log
                outcome = "MISS"
                damage_text = ""
                
                raw_rolls = result.get('raw_rolls', [result['roll']])
                
                if result['is_hit']:
                    outcome = "HIT"
                    damage_text = f" for {result['damage']} damage"
                    if result['is_crit']:
                        outcome = "CRITICAL HIT"
                
                log_entry = f"👹 {enemy.name} attacks {target.name}: {outcome}!{damage_text}"
                logs.append(log_entry)
            
        # Check if target went down
        if target and target.condition in [Condition.DEAD, Condition.UNCONSCIOUS]:
             logs.append(f"   ⚠️ {target.name} has fallen!")
             
        return logs
