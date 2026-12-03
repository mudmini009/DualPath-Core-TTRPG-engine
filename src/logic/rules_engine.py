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
            
        elif effect_type in ("RESTORE_ABILITY", "MANA"):
            recipient = target if (target is not None and target not in (enemies or [])) else user
            abilities = list(getattr(recipient, "abilities", []) or [])
            depleted = [a for a in abilities if a.current_uses < a.max_uses]
            if not depleted:
                return {"success": False, "message": "All abilities are already at full charges!", "damage": 0}
            chosen = next((a for a in depleted if "spell" in a.name.lower()), depleted[0])
            chosen.current_uses += 1
            return {
                "success": True,
                "message": f"Restored +1 charge to {chosen.name} ({chosen.current_uses}/{chosen.max_uses})!",
                "damage": 0,
            }

        elif effect_type == "SMOKE":
            active_enemies = [
                e for e in (enemies or [])
                if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]
            ]
            if not active_enemies:
                return {"success": True, "message": "Thick smoke fills the air around you!", "damage": 0}
            zones = [Zone.NEAR, Zone.MID, Zone.FAR]
            u_idx = zones.index(user.zone)
            smoke_zone = user.zone if any(e.zone == user.zone for e in active_enemies) else min(
                active_enemies, key=lambda e: abs(zones.index(e.zone) - u_idx)
            ).zone
            blinded = []
            for foe in active_enemies:
                if foe.zone == smoke_zone:
                    foe.condition = Condition.BLINDED
                    blinded.append(foe.name)
            return {
                "success": True,
                "damage": 0,
                "target_name": ", ".join(blinded) if blinded else user.name,
                "message": f"Choking smoke engulfs {smoke_zone.name} zone — Blinded: {', '.join(blinded)}!",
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
        temp_atk = int((getattr(attacker, "temp_buffs", None) or {}).get("attack_bonus", 0))
        effective_ac = target.ac + int((getattr(target, "temp_buffs", None) or {}).get("ac_bonus", 0))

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
        
        d20_roll = final_roll['rolls'][0] # The raw die result
        attack_total = final_roll['total']
        is_crit = final_roll['is_critical']
        
        # Determine Hit (Natural 20 always hits; Natural 1 always misses)
        is_hit = is_crit or (not final_roll.get('is_fumble', False) and attack_total >= effective_ac)

        # Step 6: Apply Damage
        damage = 0
        damage_details = None
        
        if is_hit:
            # Critical Hit: Double dice count
            final_dice_count = damage_dice_count * 2 if is_crit else damage_dice_count
            total_bonus = stat_bonus + weapon_bonus + temp_atk
            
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
            'attack_stat': attack_stat.name,
            'total_bonus': total_hit_bonus,
            'damage': damage,
            'is_crit': is_crit,
            'disadvantage': has_disadvantage,
            'message': None,
            'attacker_name': attacker.name,
            'target_name': target.name
        }

    @staticmethod
    def _apply_heal_and_cure(target: Character, amount: int, clear_debuffs: bool = False) -> int:
        old_hp = target.hp
        target.hp = min(target.hp + max(1, amount), target.max_hp)
        if clear_debuffs and target.condition in (Condition.BLINDED, Condition.RESTRAINED, Condition.PRONE):
            target.condition = Condition.NORMAL
        return target.hp - old_hp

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
        if target.condition == Condition.DEAD:
            return {'is_hit': False, 'message': 'Target is already dead!'}
        dmg = max(1, roll(dice_expr)['total'] + user.stats.get(stat, 0) + bonus + extra_dmg)
        blind_note = ""
        if user.condition == Condition.BLINDED:
            dmg = max(1, dmg // 2)
            blind_note = " (Blinded: glancing)"
        target.take_damage(dmg)
        return {
            'is_hit': True,
            'damage': dmg,
            'message': f"{ability_label} strikes {target.name} for {dmg} damage!{blind_note} ({target.get_health_status()})",
        }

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
        pool = enemies or [target]
        living = [
            e for e in pool
            if e.zone == target.zone and e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS)
        ]
        if not living and target.condition != Condition.DEAD:
            living = [target]
        if not living:
            return {'is_hit': False, 'message': f"No living targets in {target.zone.name} zone!"}
        save_dc = max(10, min(18, 10 + user.stats.get(stat, 0)))
        total_dmg = 0
        hits = []
        for foe in living:
            raw_dmg = max(2, roll(dice_expr)['total'] + user.stats.get(stat, 0) + bonus)
            if user.condition == Condition.BLINDED:
                raw_dmg = max(2, raw_dmg // 2)
            sr = RulesEngine.resolve_saving_throw(
                foe,
                Stat.PHYS,
                dc=save_dc,
                damage=raw_dmg,
                half_on_save=True,
                source_name=ability_label,
            )
            dealt = sr.get("damage_taken", 0)
            total_dmg += dealt
            save_tag = "Saved" if sr.get("success") else "Full"
            hits.append(f"{foe.name} ({dealt} dmg/{save_tag})")
        return {
            'is_hit': True,
            'damage': total_dmg,
            'message': f"{ability_label} erupts in {target.zone.name} zone (Save DC {save_dc}): {', '.join(hits)}.",
        }

    @staticmethod
    def resolve_ability(user: Character, target: Character, ability_name: str, enemies: list = None) -> dict:
        """
        Resolves deterministic class abilities (starter + unlocked level-up skills).
        """
        if user.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            return {
                'is_hit': False,
                'message': f'{user.name} is {user.condition.name} and cannot use abilities!'
            }

        ab_key = (ability_name or "").lower().strip()
        temp_atk = int((getattr(user, "temp_buffs", None) or {}).get("attack_bonus", 0))
        atk_bonus = getattr(user, "attack_bonus", 0) + temp_atk
        spl_bonus = getattr(user, "spell_bonus", 0) + temp_atk

        if ab_key == "second wind":
            heal = roll("1d10")['total'] + 1
            actual_heal = RulesEngine._apply_heal_and_cure(user, heal)
            return {'is_hit': True, 'message': f"Second Wind restores {actual_heal} HP!"}

        if target is None:
            return {'is_hit': False, 'message': f"No valid target found for {ab_key}."}

        if ab_key == "spells":
            sp = RulesEngine.resolve_spell(user, target, spell_name="Arcane Blast", empowered=True)
            if not sp.get('message'):
                if sp.get('is_hit'):
                    crit_txt = " CRITICAL!" if sp.get('is_crit') else ""
                    sp['message'] = (f"Empowered Arcane Blast hits {target.name} for {sp.get('damage', 0)} damage!{crit_txt}"
                                     f" ({target.name}: {target.hp}/{target.max_hp} HP)")
                else:
                    sp['message'] = f"Empowered Arcane Blast misses {target.name} (rolled {sp.get('total', 0)} vs AC {target.ac})."
            return sp

        if ab_key in ("power strike", "action surge", "backstab", "assassinate", "quick slash", "smite"):
            if getattr(user, "zone", Zone.NEAR) != getattr(target, "zone", Zone.NEAR):
                return {
                    'is_hit': False,
                    'range_failed': True,
                    'message': f"{ability_name} requires melee range (move to {target.zone.name} first)!",
                }

        if ab_key == "lay on hands":
            heal = max(1, roll("1d8")['total'] + user.stats.get(Stat.MENT, 0))
            actual_heal = RulesEngine._apply_heal_and_cure(target, heal)
            return {'is_hit': True, 'message': f"Lay on Hands restores {actual_heal} HP to {target.name}!"}

        if ab_key == "pray":
            ment_mod = user.stats.get(Stat.MENT, 0)
            pray_roll = roll(f"1d20{ment_mod:+}")['total']
            if pray_roll >= 13:
                amount = max(1, roll("1d8")['total'] + ment_mod)
                enemy_roles = {"monster", "villain", "enemy", "minion", "skirmisher", "brute", "boss", "robotics engineer"}
                is_ally = (target == user) or (getattr(target, 'role', '').lower() not in enemy_roles)
                if is_ally:
                    actual_heal = RulesEngine._apply_heal_and_cure(target, amount)
                    return {'is_hit': True, 'message': f"Pray succeeded! Restored {actual_heal} HP to {target.name}."}
                target.take_damage(amount)
                return {'is_hit': True, 'message': f"Pray succeeded! Dealt {amount} radiant damage to {target.name}."}
            return {'is_hit': False, 'message': f"Pray failed! Rolled {pray_roll} vs DC 13."}

        # Unlocked Defensive / Healing Class Skills
        if ab_key == "sacred shield":
            heal = max(2, roll("1d8")['total'] + user.stats.get(Stat.SOC, 0))
            actual = RulesEngine._apply_heal_and_cure(target, heal, clear_debuffs=True)
            return {'is_hit': True, 'message': f"Sacred Shield restores {actual} HP to {target.name} and steadies their stance!"}

        if ab_key == "sanctuary heal":
            heal = max(4, roll("2d8")['total'] + user.stats.get(Stat.MENT, 0))
            actual = RulesEngine._apply_heal_and_cure(target, heal, clear_debuffs=True)
            return {'is_hit': True, 'message': f"Sanctuary Heal restores {actual} HP and cleanses debuffs!"}

        if ab_key == "hunter's mend":
            heal = max(3, roll("1d10")['total'] + user.stats.get(Stat.MENT, 0))
            actual = RulesEngine._apply_heal_and_cure(target, heal)
            return {'is_hit': True, 'message': f"Hunter's Mend restores {actual} HP to {target.name}!"}

        # Unlocked & Starter Single-Target Offensive Skills
        if ab_key == "smite":
            res = RulesEngine.resolve_attack(user, target, attack_type="melee", ability_name="Smite")
            if res.get("range_failed"):
                return res
            if res.get("is_hit"):
                crit_txt = " CRITICAL!" if res.get("is_crit") else ""
                res["message"] = (
                    f"Divine Smite strikes {target.name} for {res.get('damage', 0)} damage!{crit_txt}"
                    f" ({target.name}: {target.hp}/{target.max_hp} HP)"
                )
            else:
                res["message"] = (
                    f"Divine Smite misses {target.name} (rolled {res.get('total', 0)} vs AC {target.ac}). Charge refunded."
                )
                res["refund_charge"] = True
            return res
        if ab_key == "quick slash":
            return RulesEngine._apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Quick Slash", extra_dmg=2)
        if ab_key == "aimed shot":
            return RulesEngine._apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Aimed Shot", extra_dmg=2)
        if ab_key == "power strike":
            return RulesEngine._apply_damage_ability(user, target, "2d8", Stat.PHYS, atk_bonus, "Power Strike")
        if ab_key == "action surge":
            res = RulesEngine._apply_damage_ability(user, target, "2d6", Stat.PHYS, atk_bonus, "Action Surge")
            if res.get("is_hit"):
                self_heal = RulesEngine._apply_heal_and_cure(user, 5)
                res["message"] += f" (+{self_heal} HP surge)"
            return res
        if ab_key == "judgment":
            return RulesEngine._apply_damage_ability(user, target, "2d8", Stat.MENT, spl_bonus, "Judgment")
        if ab_key == "arcane surge":
            return RulesEngine._apply_damage_ability(user, target, "2d8", Stat.MENT, spl_bonus, "Arcane Surge")
        if ab_key == "radiant burst":
            return RulesEngine._apply_damage_ability(user, target, "2d6", Stat.MENT, spl_bonus, "Radiant Burst")
        if ab_key == "backstab":
            debuffed = target.condition in (Condition.STUNNED, Condition.RESTRAINED, Condition.BLINDED, Condition.PRONE, Condition.UNCONSCIOUS)
            bonus_d6 = roll("1d6")['total'] if debuffed else 0
            return RulesEngine._apply_damage_ability(user, target, "2d8", Stat.PHYS, atk_bonus, "Backstab", extra_dmg=bonus_d6)
        if ab_key == "shadowstep":
            if user.condition in (Condition.RESTRAINED, Condition.PRONE):
                user.condition = Condition.NORMAL
            warped = user.zone != target.zone
            user.zone = target.zone
            res = RulesEngine._apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Shadowstep")
            if warped and res.get("is_hit"):
                res["message"] = f"[Warped to {target.zone.name}] " + res["message"]
            return res
        if ab_key == "assassinate":
            return RulesEngine._apply_damage_ability(user, target, "3d8", Stat.PHYS, atk_bonus, "Assassinate")
        if ab_key == "volley":
            return RulesEngine._apply_damage_ability(user, target, "2d6", Stat.PHYS, atk_bonus, "Volley")

        # Unlocked AoE Zone Offensive Skills
        if ab_key == "meteor shard":
            return RulesEngine._apply_aoe_ability(user, target, enemies, "2d8", Stat.MENT, spl_bonus, "Meteor Shard")
        if ab_key == "divine wrath":
            return RulesEngine._apply_aoe_ability(user, target, enemies, "2d8", Stat.MENT, spl_bonus, "Divine Wrath")
        if ab_key == "rain of arrows":
            return RulesEngine._apply_aoe_ability(user, target, enemies, "2d6", Stat.PHYS, atk_bonus, "Rain of Arrows")

        return {'is_hit': False, 'message': f"Unknown ability '{ab_key}' resolved."}

    @staticmethod
    def resolve_spell(caster: Character, target: Character, spell_name: str, empowered: bool = False) -> dict:
        """
        Resolves a spell attack, always using MENT stat, with no disadvantage for distance.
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

        tactical_bonus = 0
        if target.condition in [Condition.STUNNED, Condition.RESTRAINED, Condition.UNCONSCIOUS, Condition.BLINDED, Condition.PRONE]:
            tactical_bonus += 5
        
        if caster.condition in [Condition.BLINDED, Condition.RESTRAINED]:
            tactical_bonus -= 5

        # Spells always use MENT and 1d10 (+ purchased arcane focus spell_bonus + shrine temp_buffs)
        stat_bonus = caster.stats.get(Stat.MENT, 0)
        spell_bonus = getattr(caster, "spell_bonus", 0)
        temp_atk = int((getattr(caster, "temp_buffs", None) or {}).get("attack_bonus", 0))
        effective_ac = target.ac + int((getattr(target, "temp_buffs", None) or {}).get("ac_bonus", 0))

        hit_expression = f"1d20{stat_bonus + spell_bonus + temp_atk + tactical_bonus:+}"
        final_roll = roll(hit_expression)
        
        d20_roll = final_roll['rolls'][0]
        attack_total = final_roll['total']
        is_crit = final_roll['is_critical']
        
        is_hit = is_crit or (not final_roll.get('is_fumble', False) and attack_total >= effective_ac)

        damage = 0
        
        if is_hit:
            if empowered:
                dice_count = 4 if is_crit else 2
                dmg_expression = f"{dice_count}d8{stat_bonus + spell_bonus + temp_atk:+}"
            else:
                dice_count = 2 if is_crit else 1
                dmg_expression = f"{dice_count}d10{stat_bonus + spell_bonus + temp_atk:+}"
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

    @staticmethod
    def resolve_saving_throw(
        target: Character,
        stat: Stat,
        dc: int,
        damage: int = 0,
        half_on_save: bool = True,
        on_fail_condition: Condition = None,
        source_name: str = "Hazard",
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

        temp_save = int((getattr(target, "temp_buffs", None) or {}).get("save_bonus", 0))
        stat_bonus = target.stats.get(stat, 0) + temp_save
        r = roll(f"1d20{stat_bonus:+}")
        raw_d20 = r["rolls"][0]
        total = r["total"]
        is_crit = r["is_critical"]
        is_fumble = r["is_fumble"]

        success = True if is_crit else (False if is_fumble else total >= safe_dc)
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
            "source_name": source_name,
            "target_name": target.name,
            "message": msg,
        }

    @staticmethod
    def resolve_last_stand(character: Character, dc: int = 10) -> dict:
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
        raw_d20 = r["rolls"][0]
        is_crit = r["is_critical"]
        is_fumble = r["is_fumble"]
        success = True if is_crit else (False if is_fumble else raw_d20 >= safe_dc)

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
