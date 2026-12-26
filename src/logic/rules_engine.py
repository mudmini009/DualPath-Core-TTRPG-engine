from src.models.character import Character, Stat, Zone, Condition
from src.logic.dice_roller import roll
from src.logic.inspiration import is_hero_actor, resolve_d20_with_inspiration
from src.logic.items import use_item as _use_item, resolve_item as _resolve_item
from src.logic.abilities import (
    apply_heal_and_cure as _apply_heal_and_cure,
    apply_damage_ability as _apply_damage_ability,
    apply_aoe_ability as _apply_aoe_ability,
    resolve_ability as _resolve_ability,
)

class RulesEngine:
    """Core Lite 5e rules facade delegating items & abilities while preserving static methods."""

    @staticmethod
    def use_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
        return _use_item(user, item_name, effect_type, target=target, enemies=enemies)

    @staticmethod
    def resolve_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
        return _resolve_item(user, item_name, effect_type, target=target, enemies=enemies)

    @staticmethod
    def resolve_escape(player: Character, enemies: list, inspiration_prompt_fn=None) -> dict:
        """
        Resolves a FLEE action using contested 1d20 + PHYS rolls.
        Proximity penalty is applied to the enemy's roll based on Zone distance.
        """
        active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED]]
        if not active_enemies:
            return {
                'success': True,
                'message': "No active enemies to flee from!",
                'player_total': 0, 'player_roll': 0, 'player_bonus': 0,
                'enemy_total': 0, 'enemy_roll': 0, 'enemy_bonus': 0,
                'proximity_modifier': 0, 'distance': 0, 'closest_enemy_name': 'None',
            }

        zones = [Zone.NEAR, Zone.MID, Zone.FAR]
        player_idx = zones.index(player.zone)
        
        # Find closest enemy distance
        closest_distance = 999
        closest_enemy = active_enemies[0]
        for e in active_enemies:
            dist = abs(player_idx - zones.index(e.zone))
            if dist < closest_distance:
                closest_distance = dist
                closest_enemy = e

        # Proximity Penalty applies to the ENEMY'S roll
        enemy_bonus = closest_enemy.stats.get(Stat.PHYS, 0)
        proximity_modifier = 0
        if closest_distance == 0:
            proximity_modifier = 5
        elif closest_distance == 1:
            proximity_modifier = 2

        # Roll for Player
        player_bonus = player.stats.get(Stat.PHYS, 0)
        player_result = roll(f"1d20{player_bonus:+}")
        player_total = player_result['total']

        # Roll for Enemy
        enemy_hit_bonus = enemy_bonus + proximity_modifier
        enemy_result = roll(f"1d20{enemy_hit_bonus:+}")
        enemy_total = enemy_result['total']

        insp_res = resolve_d20_with_inspiration(
            player if is_hero_actor(player) else None,
            player_result,
            player_bonus,
            0,
            label="Flee Escape",
            prompt_fn=inspiration_prompt_fn,
            is_contested=True,
            opponent_total=enemy_total,
        )
        success = insp_res["success"]
        player_total = insp_res["total"]

        return {
            'success': success,
            'player_total': player_total,
            'player_roll': insp_res['roll'],
            'player_bonus': player_bonus,
            'enemy_total': enemy_total,
            'enemy_roll': enemy_result['rolls'][0],
            'enemy_bonus': enemy_bonus,
            'proximity_modifier': proximity_modifier,
            'distance': closest_distance,
            'closest_enemy_name': closest_enemy.name,
            'inspiration_spent': insp_res['inspiration_spent'],
            'inspiration_granted': insp_res['inspiration_granted'],
        }

    @staticmethod
    def resolve_attack(
        attacker: Character,
        target: Character,
        attack_type: str = 'melee',
        ability_name: str = None,
        inspiration_prompt_fn=None,
    ) -> dict:
        # Step 1: Validate Attacker & Target
        if attacker.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            return {
                'is_hit': False,
                'message': f'{attacker.name} is {attacker.condition.name} and cannot attack!',
                'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False
            }

        if target.condition in [Condition.DEAD]:
            return {
                'is_hit': False,
                'message': 'Target is already dead!',
                'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False
            }

        # Step 1.5: Tactical Modifiers (Advantage/Disadvantage)
        # If Target is STUNNED/RESTRAINED/UNCONSCIOUS -> Auto-Crit or massive advantage? 
        # For 5e Lite: Advantage (+5 to roll)
        tactical_bonus = 0
        tactical_message = ""
        
        if target.condition in [Condition.STUNNED, Condition.RESTRAINED, Condition.UNCONSCIOUS, Condition.BLINDED, Condition.PRONE]:
            tactical_bonus += 5
            tactical_message = f"(+5 Advantage vs {target.condition.name})"
        
        if attacker.condition in [Condition.BLINDED, Condition.RESTRAINED]:
            tactical_bonus -= 5
            tactical_message += f"(-5 Disadvantage: {attacker.condition.name})"

        # Step 2: Calculate Zone Distance
        zones = [Zone.NEAR, Zone.MID, Zone.FAR]
        attacker_idx = zones.index(attacker.zone)
        target_idx = zones.index(target.zone)
        distance = abs(attacker_idx - target_idx)

        if attack_type == 'melee' and distance > 0:
             return {
                'is_hit': False,
                'message': 'Target is out of melee range!',
                'roll': 0,
                'total': 0,
                'damage': 0,
                'is_crit': False,
                'disadvantage': False,
            }
        
        # Step 3: Determine Stat & Damage Dice (strict Python skeleton for all hero & enemy roles)
        attack_stat = Stat.PHYS
        damage_dice_sides = 6
        damage_dice_count = 1
        weapon_bonus = getattr(attacker, "attack_bonus", 0)

        role = attacker.role.lower().strip()
        if role in ('fighter', 'cleric', 'rogue', 'ranger'):
            attack_stat = Stat.PHYS
            damage_dice_sides = 8
        elif role == 'paladin':
            attack_stat = Stat.PHYS
            damage_dice_sides = 6
            damage_dice_count = 2
        elif role == 'mage':
            if attack_type == 'melee':
                attack_stat = Stat.PHYS
                damage_dice_sides = 6
            else:
                attack_stat = Stat.MENT
                damage_dice_sides = 10
                weapon_bonus = getattr(attacker, "spell_bonus", 0)
        elif role == 'minion':
            attack_stat = Stat.PHYS
            damage_dice_sides = 4
        elif role == 'skirmisher':
            attack_stat = Stat.PHYS
            damage_dice_sides = 6
        elif role == 'brute':
            attack_stat = Stat.PHYS
            damage_dice_sides = 8
        elif role == 'boss':
            attack_stat = Stat.PHYS
            damage_dice_sides = 10
        else:
            attack_stat = Stat.PHYS
            damage_dice_sides = 6
        
        stat_bonus = attacker.stats.get(attack_stat, 0)
        attacker_buffs = getattr(attacker, "temp_buffs", None) or {}
        temp_atk = int(attacker_buffs.get("attack_bonus", 0))
        surprise_active = int(attacker_buffs.get("surprise_advantage", 0)) > 0
        if surprise_active:
            tactical_bonus += 5
            tactical_message += " (+5 Surprise!)"
        target_buffs = getattr(target, "temp_buffs", None) or {}
        effective_ac = (
            target.ac
            + int(target_buffs.get("ac_bonus", 0))
            + int(target_buffs.get("defend_ac_bonus", 0))
        )

        # Step 4: Disadvantage
        has_disadvantage = (attack_type != 'melee' and distance >= 2)

        # Step 5: Roll to Hit (Using Dice Engine)
        # We roll "1d20 + total_bonus"
        total_hit_bonus = stat_bonus + tactical_bonus + weapon_bonus + temp_atk
        hit_expression = f"1d20{total_hit_bonus:+}"
        
        roll1 = roll(hit_expression)
        final_roll = roll1

        if has_disadvantage:
            roll2 = roll(hit_expression)
            # Take the lower total
            if roll2['total'] < roll1['total']:
                final_roll = roll2
        
        # Evaluate Hit (+ Nat 20 Heroic Inspiration & optional reroll on miss)
        insp_res = resolve_d20_with_inspiration(
            attacker if is_hero_actor(attacker) else None,
            final_roll,
            total_hit_bonus,
            effective_ac,
            label=f"Attack vs {target.name}",
            prompt_fn=inspiration_prompt_fn,
            target_kind="AC",
        )
        d20_roll = insp_res['roll']
        attack_total = insp_res['total']
        is_crit = insp_res['is_crit']
        is_hit = insp_res['success']

        # Step 6: Apply Damage
        damage = 0
        damage_details = None
        
        tele_interrupted = None
        if is_hit:
            # Critical Hit: Double dice count
            final_dice_count = damage_dice_count * 2 if is_crit else damage_dice_count
            surprise_dmg = 3 if surprise_active else 0
            total_bonus = stat_bonus + weapon_bonus + temp_atk + surprise_dmg
            
            # Construct damage string: e.g. "1d8+5" or "1d6-1"
            dmg_expression = f"{final_dice_count}d{damage_dice_sides}{total_bonus:+}"
            damage_result = roll(dmg_expression)
            
            damage = damage_result['total']
            
            if ability_name and ability_name.lower() == "smite":
                smite_dmg = roll("2d8")['total']
                damage += smite_dmg
                print(f"   ☄️ [DIVINE SMITE] Deals an extra {smite_dmg} radiant damage!")
            
            if damage < 0:
                damage = 0
            
            target.take_damage(damage)
            if is_crit:
                from src.logic.tactics import try_interrupt_telegraph
                tele_interrupted = try_interrupt_telegraph(target, is_crit=True)
        
        return {
            'is_hit': is_hit,
            'roll': d20_roll,
            'raw_rolls': insp_res['raw_rolls'],
            'total': attack_total,
            'attack_stat': attack_stat.name,
            'total_bonus': total_hit_bonus,
            'damage': damage,
            'is_crit': is_crit,
            'disadvantage': has_disadvantage,
            'inspiration_spent': insp_res['inspiration_spent'],
            'inspiration_granted': insp_res['inspiration_granted'],
            'telegraph_interrupted': tele_interrupted,
            'message': None,
            'attacker_name': attacker.name,
            'target_name': target.name
        }

    @staticmethod
    def _apply_heal_and_cure(target: Character, amount: int, clear_debuffs: bool = False) -> int:
        return _apply_heal_and_cure(target, amount, clear_debuffs=clear_debuffs)

    @staticmethod
    def _apply_damage_ability(
        user: Character,
        target: Character,
        dice_expr: str,
        stat: Stat,
        bonus: int,
        ability_label: str,
        extra_dmg: int = 0,
    ) -> dict:
        return _apply_damage_ability(user, target, dice_expr, stat, bonus, ability_label, extra_dmg=extra_dmg)

    @staticmethod
    def _apply_aoe_ability(
        user: Character,
        target: Character,
        enemies: list,
        dice_expr: str,
        stat: Stat,
        bonus: int,
        ability_label: str,
    ) -> dict:
        return _apply_aoe_ability(user, target, enemies, dice_expr, stat, bonus, ability_label)

    @staticmethod
    def resolve_ability(user: Character, target: Character, ability_name: str, enemies: list = None) -> dict:
        return _resolve_ability(user, target, ability_name, enemies=enemies)

    @staticmethod
    def resolve_spell(
        caster: Character,
        target: Character,
        spell_name: str,
        empowered: bool = False,
        inspiration_prompt_fn=None,
    ) -> dict:
        """
        Resolves a spell attack, using MENT stat and applying Far-range Disadvantage (2+ zones away).
        When `empowered=True` (spending a `Spells` slot), deals 2d8 (4d8 crit); cantrips deal 1d10.
        """
        if caster.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            return {
                'is_hit': False,
                'message': f'{caster.name} is {caster.condition.name} and cannot cast spells!',
                'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False
            }

        if target.condition in [Condition.DEAD]:
            return {
                'is_hit': False,
                'message': 'Target is already dead!',
                'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False
            }

        zones = [Zone.NEAR, Zone.MID, Zone.FAR]
        distance = abs(zones.index(caster.zone) - zones.index(target.zone))
        has_disadvantage = distance >= 2

        tactical_bonus = 0
        if target.condition in [Condition.STUNNED, Condition.RESTRAINED, Condition.UNCONSCIOUS, Condition.BLINDED, Condition.PRONE]:
            tactical_bonus += 5
        
        if caster.condition in [Condition.BLINDED, Condition.RESTRAINED]:
            tactical_bonus -= 5

        # Spells always use MENT and 1d10 (+ purchased arcane focus spell_bonus + shrine temp_buffs)
        stat_bonus = caster.stats.get(Stat.MENT, 0)
        spell_bonus = getattr(caster, "spell_bonus", 0)
        caster_buffs = getattr(caster, "temp_buffs", None) or {}
        temp_atk = int(caster_buffs.get("attack_bonus", 0))
        surprise_active = int(caster_buffs.get("surprise_advantage", 0)) > 0
        if surprise_active:
            tactical_bonus += 5
        target_buffs = getattr(target, "temp_buffs", None) or {}
        effective_ac = (
            target.ac
            + int(target_buffs.get("ac_bonus", 0))
            + int(target_buffs.get("defend_ac_bonus", 0))
        )

        hit_expression = f"1d20{stat_bonus + spell_bonus + temp_atk + tactical_bonus:+}"
        roll1 = roll(hit_expression)
        final_roll = roll1
        if has_disadvantage:
            roll2 = roll(hit_expression)
            if roll2['total'] < roll1['total']:
                final_roll = roll2

        # Evaluate Spell Hit (+ Nat 20 Heroic Inspiration & optional reroll on miss)
        total_spell_bonus = stat_bonus + spell_bonus + temp_atk + tactical_bonus
        insp_res = resolve_d20_with_inspiration(
            caster if is_hero_actor(caster) else None,
            final_roll,
            total_spell_bonus,
            effective_ac,
            label=f"{spell_name} vs {target.name}",
            prompt_fn=inspiration_prompt_fn,
            target_kind="AC",
        )
        d20_roll = insp_res['roll']
        attack_total = insp_res['total']
        is_crit = insp_res['is_crit']
        is_hit = insp_res['success']

        damage = 0
        
        tele_interrupted = None
        if is_hit:
            surprise_dmg = 3 if surprise_active else 0
            if empowered:
                dice_count = 4 if is_crit else 2
                dmg_expression = f"{dice_count}d8{stat_bonus + spell_bonus + temp_atk + surprise_dmg:+}"
            else:
                dice_count = 2 if is_crit else 1
                dmg_expression = f"{dice_count}d10{stat_bonus + spell_bonus + temp_atk + surprise_dmg:+}"
            damage_result = roll(dmg_expression)
            
            damage = damage_result['total']
            if damage < 0: damage = 0
            
            target.take_damage(damage)
            if is_crit:
                from src.logic.tactics import try_interrupt_telegraph
                tele_interrupted = try_interrupt_telegraph(target, is_crit=True)
        
        return {
            'is_hit': is_hit,
            'roll': d20_roll,
            'raw_rolls': insp_res['raw_rolls'],
            'total': attack_total,
            'damage': damage,
            'is_crit': is_crit,
            'disadvantage': has_disadvantage,
            'inspiration_spent': insp_res['inspiration_spent'],
            'inspiration_granted': insp_res['inspiration_granted'],
            'telegraph_interrupted': tele_interrupted,
            'message': None,
            'attacker_name': caster.name,
            'target_name': target.name,
            'spell_name': spell_name
        }

    @staticmethod
    def resolve_check(
        actor: Character,
        stat: Stat,
        dc: int,
        label: str = "Skill Check",
        inspiration_prompt_fn=None,
    ) -> dict:
        bonus = actor.stats.get(stat, 0)
        result = roll(f"1d20{bonus:+}")
        insp_res = resolve_d20_with_inspiration(
            actor if is_hero_actor(actor) else None,
            result,
            bonus,
            dc,
            label=label,
            prompt_fn=inspiration_prompt_fn,
        )
        return {
            'success': insp_res['success'],
            'total': insp_res['total'],
            'raw_rolls': insp_res['raw_rolls'],
            'is_critical': insp_res['is_crit'],
            'is_fumble': insp_res['is_fumble'],
            'inspiration_spent': insp_res['inspiration_spent'],
            'inspiration_granted': insp_res['inspiration_granted'],
        }

    @staticmethod
    def resolve_saving_throw(
        target: Character,
        stat: Stat,
        dc: int,
        damage: int = 0,
        half_on_save: bool = True,
        on_fail_condition: Condition = None,
        source_name: str = "Hazard",
        inspiration_prompt_fn=None,
    ) -> dict:
        """
        Resolves a D&D-style Saving Throw (1d20 + Stat vs DC).
        On save: halves damage (if half_on_save=True) or negates (if False) and evades condition.
        On fail: full damage and applies optional Condition if still standing.
        """
        safe_dc = max(5, min(25, int(dc)))
        base_damage = max(0, int(damage))
        if target.condition in (Condition.DEAD, Condition.UNCONSCIOUS):
            return {
                "success": False,
                "stat": stat.name,
                "roll": 0,
                "bonus": 0,
                "total": 0,
                "dc": safe_dc,
                "is_crit": False,
                "is_fumble": False,
                "original_damage": base_damage,
                "damage_taken": 0,
                "half_on_save": bool(half_on_save),
                "condition_applied": None,
                "source_name": source_name,
                "target_name": target.name,
                "message": f"{target.name} is already {target.condition.name} and cannot make a saving throw.",
            }

        target_buffs = getattr(target, "temp_buffs", None)
        temp_save = int((target_buffs or {}).get("save_bonus", 0))
        stat_bonus = target.stats.get(stat, 0) + temp_save
        used_defend_adv = False
        r = roll(f"1d20{stat_bonus:+}")
        if isinstance(target_buffs, dict) and int(target_buffs.get("defend_save_adv", 0)) > 0:
            target_buffs.pop("defend_save_adv", None)
            used_defend_adv = True
            r2 = roll(f"1d20{stat_bonus:+}")
            if r2["total"] > r["total"]:
                r = r2
        insp_res = resolve_d20_with_inspiration(
            target if is_hero_actor(target) else None,
            r,
            stat_bonus,
            safe_dc,
            label=f"{source_name} ({stat.name} Save)",
            prompt_fn=inspiration_prompt_fn,
        )
        raw_d20 = insp_res["roll"]
        total = insp_res["total"]
        is_crit = insp_res["is_crit"]
        is_fumble = insp_res["is_fumble"]
        success = insp_res["success"]
        damage_taken = (base_damage // 2 if half_on_save else 0) if success else base_damage
        if damage_taken > 0:
            target.take_damage(damage_taken)

        condition_applied = None
        if (
            not success
            and on_fail_condition is not None
            and target.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)
        ):
            target.condition = on_fail_condition
            condition_applied = on_fail_condition.name

        outcome = "SAVE" if success else "FAIL"
        cond_note = f" + {condition_applied}" if condition_applied else ""
        msg = (
            f"{target.name} {outcome} {stat.name} Save "
            f"(d20:{raw_d20} {stat_bonus:+} = {total} vs DC {safe_dc}) "
            f"vs {source_name} -> {damage_taken} dmg{cond_note}."
        )
        return {
            "success": success,
            "stat": stat.name,
            "roll": raw_d20,
            "bonus": stat_bonus,
            "total": total,
            "dc": safe_dc,
            "is_crit": is_crit,
            "is_fumble": is_fumble,
            "original_damage": base_damage,
            "damage_taken": damage_taken,
            "half_on_save": bool(half_on_save),
            "condition_applied": condition_applied,
            "used_defend_advantage": used_defend_adv,
            "source_name": source_name,
            "target_name": target.name,
            "message": msg,
        }

    @staticmethod
    def resolve_last_stand(character: Character, dc: int = 10, inspiration_prompt_fn=None) -> dict:
        """
        Solo Death Save ('Last Stand'): once per combat when dropping to 0 HP,
        roll flat 1d20 vs DC (10+). Success rallies at 1 HP; failure collapses.
        """
        safe_dc = max(10, min(20, int(dc)))
        if character.condition == Condition.DEAD:
            return {
                "triggered": False,
                "success": False,
                "already_used": False,
                "roll": 0,
                "total": 0,
                "dc": safe_dc,
                "is_crit": False,
                "is_fumble": False,
                "hp_after": character.hp,
                "message": f"{character.name} is already DEAD and cannot make a Last Stand.",
            }
        if getattr(character, "used_last_stand", False):
            return {
                "triggered": False,
                "success": False,
                "already_used": True,
                "roll": 0,
                "total": 0,
                "dc": safe_dc,
                "is_crit": False,
                "is_fumble": False,
                "hp_after": character.hp,
                "message": f"{character.name} has already spent their Last Stand this combat.",
            }

        character.used_last_stand = True
        r = roll("1d20")
        insp_res = resolve_d20_with_inspiration(
            character if is_hero_actor(character) else None,
            r,
            0,
            safe_dc,
            label="Last Stand",
            prompt_fn=inspiration_prompt_fn,
            allow_unconscious=True,
        )
        raw_d20 = insp_res["roll"]
        is_crit = insp_res["is_crit"]
        is_fumble = insp_res["is_fumble"]
        success = insp_res["success"]

        if success:
            character.hp = 1
            character.condition = Condition.NORMAL
            msg = f"⚡ {character.name} rallies with a Last Stand Save ({raw_d20} vs DC {safe_dc}) and claws back to 1 HP!"
        else:
            character.hp = 0
            character.condition = Condition.UNCONSCIOUS
            msg = f"💀 {character.name} fails their Last Stand Save ({raw_d20} vs DC {safe_dc}) and falls unconscious."

        return {
            "triggered": True,
            "success": success,
            "already_used": False,
            "roll": raw_d20,
            "total": raw_d20,
            "dc": safe_dc,
            "is_crit": is_crit,
            "is_fumble": is_fumble,
            "hp_after": character.hp,
            "message": msg,
        }
