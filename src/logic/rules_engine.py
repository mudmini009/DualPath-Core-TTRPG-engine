from src.models.character import Character, Stat, Zone, Condition
from src.logic.dice_roller import roll

class RulesEngine:
    pass # Base class mechanics happen here

    @staticmethod
    def use_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
        """
        Applies mathematical effects of an item to the user or target(s) based on
        the LLM Arbiter's strict categorization.
        Returns a dict with 'success', 'message', and optional 'damage'.
        """
        # effect_type should be one of: SMALL_HEAL, BIG_HEAL, CURE, DAMAGE, NONE
        
        if effect_type == "SMALL_HEAL" or effect_type == "HEAL":
            recipient = target if (target is not None and target not in (enemies or [])) else user
            value = 10
            old_hp = recipient.hp
            recipient.hp = min(recipient.hp + value, recipient.max_hp)
            healed_amount = recipient.hp - old_hp
            
            if healed_amount > 0 and recipient.condition == Condition.UNCONSCIOUS:
                recipient.condition = Condition.NORMAL
            return {"success": True, "message": f"Restored {healed_amount} HP! (Now {recipient.hp}/{recipient.max_hp})", "damage": 0}
            
        elif effect_type == "BIG_HEAL":
            recipient = target if (target is not None and target not in (enemies or [])) else user
            value = 25
            old_hp = recipient.hp
            recipient.hp = min(recipient.hp + value, recipient.max_hp)
            healed_amount = recipient.hp - old_hp
            
            if healed_amount > 0 and recipient.condition == Condition.UNCONSCIOUS:
                recipient.condition = Condition.NORMAL
            return {"success": True, "message": f"Restored {healed_amount} HP! (Now {recipient.hp}/{recipient.max_hp})", "damage": 0}
            
        elif effect_type == "CURE":
            recipient = target if (target is not None and target not in (enemies or [])) else user
            if recipient.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]:
                old_cond = recipient.condition
                recipient.condition = Condition.NORMAL
                return {"success": True, "message": f"Cured condition: {old_cond.name} -> NORMAL.", "damage": 0}
            else:
                return {"success": False, "message": f"Cannot cure {recipient.condition.name} with this item.", "damage": 0}
                 
        elif effect_type == "DAMAGE":
            value = 15
            active_enemies = [
                e for e in (enemies or [])
                if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]
            ]
            # Explosive / offensive throwables hit all living enemies in the target's Zone
            if target is not None and target in active_enemies:
                blast_zone = target.zone
                affected = [e for e in active_enemies if e.zone == blast_zone]
            elif target is user:
                user.take_damage(value)
                return {"success": True, "message": f"The item detonated in your hands! Took {value} damage.", "damage": value}
            elif active_enemies:
                primary = next((e for e in active_enemies if e.zone == user.zone), active_enemies[0])
                blast_zone = primary.zone
                affected = [e for e in active_enemies if e.zone == blast_zone]
            else:
                user.take_damage(value)
                return {"success": True, "message": f"No enemies around—the item exploded! Took {value} damage.", "damage": value}

            hit_summaries = []
            for foe in affected:
                foe.take_damage(value)
                hit_summaries.append(f"{foe.name} ({foe.get_health_status()})")
            return {
                "success": True,
                "damage": value,
                "target_name": ", ".join(foe.name for foe in affected),
                "message": f"Exploded in {blast_zone.name} zone for {value} damage! Hit: {', '.join(hit_summaries)}.",
            }
            
        elif effect_type == "NARRATIVE":
            return {"success": True, "message": f"You examine the '{item_name}'. (Narrative Effect)", "damage": 0}

        return {"success": True, "message": f"Used '{item_name}'.", "damage": 0}

    @staticmethod
    def resolve_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
        """
        Wraps use_item to return a standard dictionary format compatible with the evaluation tracer.
        """
        if user.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            return {
                'is_hit': False,
                'message': f"{user.name} is {user.condition.name} and cannot use items!",
                'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False,
                'state_mutated': None
            }
            
        result = RulesEngine.use_item(user, item_name, effect_type, target=target, enemies=enemies)
        return {
            'is_hit': result['success'],
            'roll': 0,
            'total': 0,
            'damage': result.get('damage', 0),
            'is_crit': False,
            'disadvantage': False,
            'message': result['message'],
            'attacker_name': user.name,
            'target_name': result.get('target_name', user.name),
            'state_mutated': result['message']
        }

    @staticmethod
    def resolve_escape(player: Character, enemies: list) -> dict:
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

        success = player_total > enemy_total

        return {
            'success': success,
            'player_total': player_total,
            'player_roll': player_result['rolls'][0],
            'player_bonus': player_bonus,
            'enemy_total': enemy_total,
            'enemy_roll': enemy_result['rolls'][0],
            'enemy_bonus': enemy_bonus,
            'proximity_modifier': proximity_modifier,
            'distance': closest_distance,
            'closest_enemy_name': closest_enemy.name
        }

    @staticmethod
    def resolve_attack(attacker: Character, target: Character, attack_type: str = 'melee', ability_name: str = None) -> dict:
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
        
        # Step 3: Determine Stat & Damage Dice
        attack_stat = Stat.PHYS
        damage_dice_sides = 6
        damage_dice_count = 1
        weapon_bonus = 0

        role = attacker.role.lower()
        if role == 'fighter':
             attack_stat = Stat.PHYS
             damage_dice_sides = 8
        elif role == 'paladin':
             attack_stat = Stat.PHYS
             damage_dice_sides = 6
             damage_dice_count = 2
        elif role == 'cleric':
             attack_stat = Stat.PHYS
             damage_dice_sides = 8
        elif role == 'mage':
             if attack_type == 'melee':
                 attack_stat = Stat.PHYS
                 damage_dice_sides = 6
             else:
                 attack_stat = Stat.MENT
                 damage_dice_sides = 10
        else:
             attack_stat = Stat.PHYS
             damage_dice_sides = 6
        
        stat_bonus = attacker.stats.get(attack_stat, 0)
        
        # Step 4: Disadvantage
        has_disadvantage = (attack_type != 'melee' and distance >= 2)

        # Step 5: Roll to Hit (Using Dice Engine)
        # We roll "1d20 + total_bonus"
        total_hit_bonus = stat_bonus + tactical_bonus
        hit_expression = f"1d20{total_hit_bonus:+}"
        
        roll1 = roll(hit_expression)
        final_roll = roll1

        if has_disadvantage:
            roll2 = roll(hit_expression)
            # Take the lower total
            if roll2['total'] < roll1['total']:
                final_roll = roll2
        
        d20_roll = final_roll['rolls'][0] # The raw die result
        attack_total = final_roll['total']
        is_crit = final_roll['is_critical']
        
        # Determine Hit
        is_hit = is_crit or (attack_total >= target.ac)

        # Step 6: Apply Damage
        damage = 0
        damage_details = None
        
        if is_hit:
            # Critical Hit: Double dice count
            final_dice_count = damage_dice_count * 2 if is_crit else damage_dice_count
            total_bonus = stat_bonus + weapon_bonus
            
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
        
        return {
            'is_hit': is_hit,
            'roll': d20_roll,
            'raw_rolls': final_roll['rolls'], # Added raw rolls for transparency
            'total': attack_total,
            'damage': damage,
            'is_crit': is_crit,
            'disadvantage': has_disadvantage,
            'message': None,
            'attacker_name': attacker.name,
            'target_name': target.name
        }

    @staticmethod
    def resolve_ability(user: Character, target: Character, ability_name: str) -> dict:
        """
        Resolves deterministic standalone class abilities like Second Wind, Pray, Lay on Hands.
        """
        if user.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            return {
                'is_hit': False,
                'message': f'{user.name} is {user.condition.name} and cannot use abilities!'
            }

        ability_name = ability_name.lower()

        if ability_name == "second wind":
            # Heals HP 1d10 + 1
            heal = roll("1d10")['total'] + 1
            old_hp = user.hp
            user.hp = min(user.hp + heal, user.max_hp)
            actual_heal = user.hp - old_hp
            return {'is_hit': True, 'message': f"Second Wind restores {actual_heal} HP!"}

        if target is None:
            return {'is_hit': False, 'message': f"No valid target found for {ability_name}."}

        elif ability_name == "lay on hands":
            # Heals HP 1d8 + MENT
            heal = roll("1d8")['total'] + user.stats.get(Stat.MENT, 0)
            heal = max(1, heal)
            old_hp = target.hp
            target.hp = min(target.hp + heal, target.max_hp)
            actual_heal = target.hp - old_hp
            return {'is_hit': True, 'message': f"Lay on Hands restores {actual_heal} HP to {target.name}!"}
            
        elif ability_name == "pray":
            # Roll MENT vs DC 13
            ment_mod = user.stats.get(Stat.MENT, 0)
            pray_roll = roll(f"1d20{ment_mod:+}")['total']
            if pray_roll >= 13:
                amount = roll("1d8")['total'] + ment_mod
                amount = max(1, amount)
                enemy_roles = {"monster", "villain", "enemy", "minion", "skirmisher", "brute", "boss", "robotics engineer"}
                is_ally = (target == user) or (getattr(target, 'role', '').lower() not in enemy_roles)
                if is_ally:
                    # Ally -> Heal
                    old_hp = target.hp
                    target.hp = min(target.hp + amount, target.max_hp)
                    actual_heal = target.hp - old_hp
                    return {'is_hit': True, 'message': f"Pray succeeded! Restored {actual_heal} HP to {target.name}."}
                else:
                    # Enemy -> Damage
                    target.take_damage(amount)
                    return {'is_hit': True, 'message': f"Pray succeeded! Dealt {amount} radiant damage to {target.name}."}
            else:
                return {'is_hit': False, 'message': f"Pray failed! Rolled {pray_roll} vs DC 13."}
                
        return {'is_hit': False, 'message': f"Unknown ability '{ability_name}' resolved."}

    @staticmethod
    def resolve_spell(caster: Character, target: Character, spell_name: str) -> dict:
        """
        Resolves a basic spell attack, always using MENT stat, with no disadvantage for distance.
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

        tactical_bonus = 0
        if target.condition in [Condition.STUNNED, Condition.RESTRAINED, Condition.UNCONSCIOUS, Condition.BLINDED, Condition.PRONE]:
            tactical_bonus += 5
        
        if caster.condition in [Condition.BLINDED, Condition.RESTRAINED]:
            tactical_bonus -= 5

        # Spells always use MENT and 1d10
        stat_bonus = caster.stats.get(Stat.MENT, 0)
        
        hit_expression = f"1d20{stat_bonus + tactical_bonus:+}"
        final_roll = roll(hit_expression)
        
        d20_roll = final_roll['rolls'][0]
        attack_total = final_roll['total']
        is_crit = final_roll['is_critical']
        
        is_hit = is_crit or (attack_total >= target.ac)

        damage = 0
        
        if is_hit:
            dice_count = 2 if is_crit else 1
            dmg_expression = f"{dice_count}d10{stat_bonus:+}"
            damage_result = roll(dmg_expression)
            
            damage = damage_result['total']
            if damage < 0: damage = 0
            
            target.take_damage(damage)
        
        return {
            'is_hit': is_hit,
            'roll': d20_roll,
            'raw_rolls': final_roll['rolls'],
            'total': attack_total,
            'damage': damage,
            'is_crit': is_crit,
            'disadvantage': False,
            'message': None,
            'attacker_name': caster.name,
            'target_name': target.name,
            'spell_name': spell_name
        }

    @staticmethod
    def resolve_check(actor: Character, stat: Stat, dc: int) -> dict:
        bonus = actor.stats.get(stat, 0)
        # Roll 1d20 + bonus
        result = roll(f"1d20{bonus:+}")
        return {
            'success': result['total'] >= dc,
            'total': result['total'],
            'raw_rolls': result['rolls']
        }
