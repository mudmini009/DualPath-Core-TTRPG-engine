import random
from typing import Any, Dict, List, Optional
from src.models.character import Character, Condition, Stat
from src.logic.dice_roller import roll
from src.logic.rules_engine import RulesEngine
from src.logic.tactics import resolve_boss_telegraph_unleash, validate_boss_plan


class EnemyAI:
    """
    Stateless AI Logic for controlling Enemy Actions.
    Supports both Boss Telegraph / TacticianAgent-guided turns (`telegraph_mode=True`)
    and legacy deterministic even-round Boss/Brute specials.
    """

    @staticmethod
    def _format_save_log(enemy_name: str, attack_name: str, save_res: dict) -> str:
        cond = f" and became {save_res['condition_applied']}" if save_res.get("condition_applied") else ""
        adv = " [Defend Adv!]" if save_res.get("used_defend_advantage") else ""
        verb = "evaded part of" if save_res["success"] else "was struck by"
        return (
            f"🎲 [SAVING THROW] {enemy_name} unleashes {attack_name}! "
            f"{save_res['target_name']} {verb} it ({save_res['stat']} Save "
            f"{save_res['total']} vs DC {save_res['dc']}{adv}) for {save_res['damage_taken']} damage{cond}."
        )

    @staticmethod
    def take_single_turn(
        enemy: Character,
        party: List[Character],
        round_number: int = 1,
        tactician_plan: Optional[Dict[str, Any]] = None,
        telegraph_mode: bool = False,
    ) -> List[str]:
        """
        Executes the turn for a single enemy.
        When `telegraph_mode=True` (or a Boss holds an active `telegraph` / `tactician_plan`),
        Bosses use the 2-beat Charge -> Unleash telegraph system cleanly.
        Returns a list of log strings describing what happened.
        """
        logs = []

        if enemy.condition in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.STUNNED, Condition.PACIFIED]:
            if getattr(enemy, "telegraph", None):
                enemy.telegraph = None
            if enemy.condition == Condition.PACIFIED:
                logs.append(f"🕊️ {enemy.name} is {enemy.condition.name} and chooses not to attack.")
            elif enemy.condition == Condition.STUNNED:
                logs.append(f"⚡ {enemy.name} is STUNNED and loses their turn (recovers afterwards).")
                enemy.condition = Condition.NORMAL
            else:
                logs.append(f"⚠️ {enemy.name} is {enemy.condition.name} and cannot act!")
            return logs

        valid_targets = [p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
        if not valid_targets:
            logs.append("The enemies look around, finding no standing threats.")
            return logs

        role_low = str(getattr(enemy, "role", "") or "").strip().lower()

        # Unleash any previously charged Boss telegraph!
        if role_low == "boss" and isinstance(getattr(enemy, "telegraph", None), dict):
            unleash_res = resolve_boss_telegraph_unleash(enemy, party, round_number=round_number)
            logs.extend(unleash_res.get("logs", []))
            return logs

        # Target selection: same zone first, then lowest HP
        proximity_targets = [p for p in valid_targets if p.zone == enemy.zone]
        candidates = proximity_targets if proximity_targets else valid_targets
        min_hp = min(c.hp for c in candidates)
        weakest_targets = [c for c in candidates if c.hp == min_hp]
        target = random.choice(weakest_targets)

        from src.models.character import Zone
        all_zones = [Zone.NEAR, Zone.MID, Zone.FAR]

        enemy_idx = all_zones.index(enemy.zone)
        target_idx = all_zones.index(target.zone)
        distance = abs(enemy_idx - target_idx)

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

        enemy_idx = all_zones.index(enemy.zone)
        distance = abs(enemy_idx - target_idx)

        # Boss Telegraph Mode (TacticianAgent-guided or themed deterministic fallback)
        if role_low == "boss" and (telegraph_mode or tactician_plan is not None):
            plan = validate_boss_plan(tactician_plan, enemy, party, round_number=round_number)
            if plan["decision"] == "TELEGRAPH" and plan.get("telegraph"):
                tele = plan["telegraph"]
                enemy.telegraph = tele
                if not isinstance(getattr(enemy, "temp_buffs", None), dict):
                    enemy.temp_buffs = {}
                enemy.temp_buffs["last_telegraph_round"] = int(round_number)
                enemy.temp_buffs.pop("enrage_telegraph_ready", None)
                logs.append(
                    f"⚠️ [TELEGRAPH] {tele['cue']} "
                    f"({tele['move_name']} targets [{tele['target_zone']}] — "
                    f"{tele['save_stat']} Save DC {tele['dc']} next turn! Move out, DEFEND, or interrupt!)"
                )
                return logs
            if distance > 0:
                enrage_atk = int((getattr(enemy, "temp_buffs", None) or {}).get("attack_bonus", 0))
                dmg = max(1, roll("1d8")["total"] + enemy.stats.get(Stat.MENT, 0) + enrage_atk)
                save_res = RulesEngine.resolve_saving_throw(
                    target,
                    Stat.MENT,
                    dc=13 + (1 if enrage_atk > 0 else 0),
                    damage=dmg,
                    half_on_save=True,
                    on_fail_condition=None,
                    source_name=f"{enemy.name}'s Dread Bolt",
                )
                logs.append(EnemyAI._format_save_log(enemy.name, "Dread Bolt", save_res))
                if target and target.condition in [Condition.DEAD, Condition.UNCONSCIOUS]:
                    logs.append(f"   ⚠️ {target.name} has fallen!")
                return logs

        # Legacy even-round specials (Brutes always; Bosses only when telegraph_mode=False)
        used_special = False
        if round_number >= 2 and round_number % 2 == 0:
            if role_low == "boss" and not telegraph_mode and tactician_plan is None:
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

        # Standard melee attack
        if not used_special and distance == 0:
            result = RulesEngine.resolve_attack(enemy, target)
            if not result['is_hit'] and result.get('message') == 'Target is out of melee range!':
                pass
            else:
                outcome = "MISS"
                damage_text = ""
                if result['is_hit']:
                    outcome = "HIT"
                    damage_text = f" for {result['damage']} damage"
                    if result['is_crit']:
                        outcome = "CRITICAL HIT"
                logs.append(f"👹 {enemy.name} attacks {target.name}: {outcome}!{damage_text}")

        if target and target.condition in [Condition.DEAD, Condition.UNCONSCIOUS]:
            logs.append(f"   ⚠️ {target.name} has fallen!")

        return logs
