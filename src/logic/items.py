"""Deterministic consumable & item resolution (healing, mana, cure, AoE bomb, smoke)."""
from src.models.character import Character, Condition, Zone


def use_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
    """
    Applies mathematical effects of an item to the user or target(s) based on
    the LLM Arbiter's strict categorization.
    Returns a dict with 'success', 'message', and optional 'damage'.
    """
    if effect_type in ("SMALL_HEAL", "HEAL"):
        recipient = target if (target is not None and target not in (enemies or [])) else user
        if recipient.hp >= recipient.max_hp:
            return {"success": False, "message": f"{recipient.name} is already at full HP ({recipient.hp}/{recipient.max_hp})!", "damage": 0}
        value = 10
        old_hp = recipient.hp
        recipient.hp = min(recipient.hp + value, recipient.max_hp)
        healed_amount = recipient.hp - old_hp

        if healed_amount > 0 and recipient.condition == Condition.UNCONSCIOUS:
            recipient.condition = Condition.NORMAL
        return {"success": True, "message": f"Restored {healed_amount} HP! (Now {recipient.hp}/{recipient.max_hp})", "damage": 0}

    elif effect_type == "BIG_HEAL":
        recipient = target if (target is not None and target not in (enemies or [])) else user
        if recipient.hp >= recipient.max_hp:
            return {"success": False, "message": f"{recipient.name} is already at full HP ({recipient.hp}/{recipient.max_hp})!", "damage": 0}
        value = 25
        old_hp = recipient.hp
        recipient.hp = min(recipient.hp + value, recipient.max_hp)
        healed_amount = recipient.hp - old_hp

        if healed_amount > 0 and recipient.condition == Condition.UNCONSCIOUS:
            recipient.condition = Condition.NORMAL
        return {"success": True, "message": f"Restored {healed_amount} HP! (Now {recipient.hp}/{recipient.max_hp})", "damage": 0}

    elif effect_type == "CURE":
        recipient = target if (target is not None and target not in (enemies or [])) else user
        if recipient.condition == Condition.NORMAL:
            return {"success": False, "message": f"{recipient.name} has no debuff to cure.", "damage": 0}
        if recipient.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]:
            old_cond = recipient.condition
            recipient.condition = Condition.NORMAL
            return {"success": True, "message": f"Cured condition: {old_cond.name} -> NORMAL.", "damage": 0}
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


def resolve_item(user: Character, item_name: str, effect_type: str, target: Character = None, enemies: list = None) -> dict:
    """
    Wraps use_item to return a standard dictionary format compatible with the evaluation tracer.
    """
    if user.condition in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
        return {
            'is_hit': False,
            'message': f"{user.name} is {user.condition.name} and cannot use items!",
            'roll': 0, 'total': 0, 'damage': 0, 'is_crit': False, 'disadvantage': False,
            'state_mutated': None,
        }

    result = use_item(user, item_name, effect_type, target=target, enemies=enemies)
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
        'state_mutated': result['message'],
    }
