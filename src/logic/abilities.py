"""Deterministic class abilities & unlocked level-up skill resolution."""
import sys
from src.logic.dice_roller import roll as _default_roll
from src.models.character import Character, Condition, Stat, Zone


def _rules_mod():
    return sys.modules.get("src.logic.rules_engine")


def _roll(dice_expr: str) -> dict:
    mod = _rules_mod()
    fn = getattr(mod, "roll", _default_roll) if mod else _default_roll
    return fn(dice_expr)


def _rules_engine_cls():
    mod = _rules_mod()
    if mod and hasattr(mod, "RulesEngine"):
        return mod.RulesEngine
    from src.logic.rules_engine import RulesEngine
    return RulesEngine


_NON_ALLY_ENEMY_ROLES = {
    "monster", "villain", "enemy", "minion", "skirmisher", "brute", "boss",
    "robotics engineer", "cultist", "bandit", "undead", "skeleton", "goblin",
    "wolf", "orc", "zombie", "raider",
}


def _is_hostile_target(user: Character, target: Character, enemies: list = None) -> bool:
    """Determines hostility from explicit `enemies` membership first, falling back to enemy roles."""
    if target is None or target is user:
        return False
    if enemies is not None and any(target is e or (getattr(target, "id", None) and target.id == getattr(e, "id", None)) for e in enemies):
        return True
    role_low = str(getattr(target, "role", "") or "").strip().lower()
    return role_low in _NON_ALLY_ENEMY_ROLES


def apply_heal_and_cure(target: Character, amount: int, clear_debuffs: bool = False) -> int:
    """Restores HP (minimum 1 point rolled) and optionally clears non-fatal debuffs."""
    old_hp = target.hp
    target.hp = min(target.hp + max(1, amount), target.max_hp)
    if clear_debuffs and target.condition in (Condition.BLINDED, Condition.RESTRAINED, Condition.PRONE):
        target.condition = Condition.NORMAL
    return target.hp - old_hp


def apply_damage_ability(
    user: Character,
    target: Character,
    dice_expr: str,
    stat: Stat,
    bonus: int,
    ability_label: str,
    extra_dmg: int = 0,
) -> dict:
    """Resolves a single-target deterministic damage skill."""
    if target.condition == Condition.DEAD:
        return {'is_hit': False, 'message': 'Target is already dead!'}
    surprise_bonus = 3 if int((getattr(user, "temp_buffs", None) or {}).get("surprise_advantage", 0)) > 0 else 0
    dmg = max(1, _roll(dice_expr)['total'] + user.stats.get(stat, 0) + bonus + extra_dmg + surprise_bonus)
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


def apply_aoe_ability(
    user: Character,
    target: Character,
    enemies: list,
    dice_expr: str,
    stat: Stat,
    bonus: int,
    ability_label: str,
) -> dict:
    """Resolves a zone-wide AoE skill with Saving Throws against every living enemy in the target's zone."""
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
    rules_cls = _rules_engine_cls()
    surprise_bonus = 3 if int((getattr(user, "temp_buffs", None) or {}).get("surprise_advantage", 0)) > 0 else 0
    for foe in living:
        raw_dmg = max(2, _roll(dice_expr)['total'] + user.stats.get(stat, 0) + bonus + surprise_bonus)
        if user.condition == Condition.BLINDED:
            raw_dmg = max(2, raw_dmg // 2)
        sr = rules_cls.resolve_saving_throw(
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
        if target is not None and _is_hostile_target(user, target, enemies):
            return {'is_hit': False, 'refund_charge': True, 'message': "Second Wind cannot target hostile enemies!"}
        if user.hp >= user.max_hp:
            return {'is_hit': False, 'refund_charge': True, 'message': f"{user.name} is already at full HP ({user.hp}/{user.max_hp})!"}
        heal = _roll("1d10")['total'] + 1
        actual_heal = apply_heal_and_cure(user, heal)
        return {'is_hit': True, 'message': f"Second Wind restores {actual_heal} HP!"}

    if target is None:
        return {'is_hit': False, 'message': f"No valid target found for {ab_key}."}

    rules_cls = _rules_engine_cls()

    if ab_key == "spells":
        sp = rules_cls.resolve_spell(user, target, spell_name="Arcane Blast", empowered=True)
        if not sp.get('message'):
            if sp.get('is_hit'):
                crit_txt = " CRITICAL!" if sp.get('is_crit') else ""
                sp['message'] = (
                    f"Empowered Arcane Blast hits {target.name} for {sp.get('damage', 0)} damage!{crit_txt}"
                    f" ({target.name}: {target.hp}/{target.max_hp} HP)"
                )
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
        if _is_hostile_target(user, target, enemies):
            return {'is_hit': False, 'refund_charge': True, 'message': "Lay on Hands cannot heal hostile enemies!"}
        if target.hp >= target.max_hp:
            return {'is_hit': False, 'refund_charge': True, 'message': f"{target.name} is already at full HP ({target.hp}/{target.max_hp})!"}
        heal = max(1, _roll("1d8")['total'] + user.stats.get(Stat.MENT, 0))
        actual_heal = apply_heal_and_cure(target, heal)
        return {'is_hit': True, 'message': f"Lay on Hands restores {actual_heal} HP to {target.name}!"}

    if ab_key == "pray":
        is_hostile = _is_hostile_target(user, target, enemies)
        if not is_hostile and target.hp >= target.max_hp:
            return {'is_hit': False, 'refund_charge': True, 'message': f"{target.name} is already at full HP ({target.hp}/{target.max_hp})!"}
        ment_mod = user.stats.get(Stat.MENT, 0)
        from src.logic.inspiration import resolve_d20_with_inspiration
        pray_roll_res = _roll(f"1d20{ment_mod:+}")
        insp_pray = resolve_d20_with_inspiration(user, pray_roll_res, ment_mod, 13, label="Cleric Pray")
        pray_roll = insp_pray['total']
        if insp_pray['success']:
            amount = max(1, _roll("1d8")['total'] + ment_mod)
            if not is_hostile:
                actual_heal = apply_heal_and_cure(target, amount)
                return {'is_hit': True, 'damage': 0, 'message': f"Pray succeeded! Restored {actual_heal} HP to {target.name}."}
            target.take_damage(amount)
            tele_intr = None
            if insp_pray.get("is_crit"):
                from src.logic.tactics import try_interrupt_telegraph
                tele_intr = try_interrupt_telegraph(target, is_crit=True)
            return {
                'is_hit': True,
                'damage': amount,
                'is_crit': bool(insp_pray.get("is_crit")),
                'telegraph_interrupted': tele_intr,
                'message': f"Pray succeeded! Dealt {amount} radiant damage to {target.name}.",
            }
        return {'is_hit': False, 'damage': 0, 'message': f"Pray failed! Rolled {pray_roll} vs DC 13."}

    # Unlocked Defensive / Healing Class Skills
    if ab_key == "sacred shield":
        if _is_hostile_target(user, target, enemies):
            return {'is_hit': False, 'refund_charge': True, 'message': "Sacred Shield cannot heal hostile enemies!"}
        heal = max(2, _roll("1d8")['total'] + user.stats.get(Stat.SOC, 0))
        actual = apply_heal_and_cure(target, heal, clear_debuffs=True)
        return {'is_hit': True, 'message': f"Sacred Shield restores {actual} HP to {target.name} and steadies their stance!"}

    if ab_key == "sanctuary heal":
        if _is_hostile_target(user, target, enemies):
            return {'is_hit': False, 'refund_charge': True, 'message': "Sanctuary Heal cannot heal hostile enemies!"}
        heal = max(4, _roll("2d8")['total'] + user.stats.get(Stat.MENT, 0))
        actual = apply_heal_and_cure(target, heal, clear_debuffs=True)
        return {'is_hit': True, 'message': f"Sanctuary Heal restores {actual} HP and cleanses debuffs!"}

    if ab_key == "hunter's mend":
        if _is_hostile_target(user, target, enemies):
            return {'is_hit': False, 'refund_charge': True, 'message': "Hunter's Mend cannot heal hostile enemies!"}
        if target.hp >= target.max_hp:
            return {'is_hit': False, 'refund_charge': True, 'message': f"{target.name} is already at full HP ({target.hp}/{target.max_hp})!"}
        heal = max(3, _roll("1d10")['total'] + user.stats.get(Stat.MENT, 0))
        actual = apply_heal_and_cure(target, heal)
        return {'is_hit': True, 'message': f"Hunter's Mend restores {actual} HP to {target.name}!"}

    # Unlocked & Starter Single-Target Offensive Skills
    if ab_key == "smite":
        res = rules_cls.resolve_attack(user, target, attack_type="melee", ability_name="Smite")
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
        return apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Quick Slash", extra_dmg=2)
    if ab_key == "aimed shot":
        return apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Aimed Shot", extra_dmg=2)
    if ab_key == "power strike":
        return apply_damage_ability(user, target, "2d8", Stat.PHYS, atk_bonus, "Power Strike")
    if ab_key == "action surge":
        res = apply_damage_ability(user, target, "2d6", Stat.PHYS, atk_bonus, "Action Surge")
        if res.get("is_hit"):
            self_heal = apply_heal_and_cure(user, 5)
            res["message"] += f" (+{self_heal} HP surge)"
        return res
    if ab_key == "judgment":
        return apply_damage_ability(user, target, "2d8", Stat.MENT, spl_bonus, "Judgment")
    if ab_key == "arcane surge":
        return apply_damage_ability(user, target, "2d8", Stat.MENT, spl_bonus, "Arcane Surge")
    if ab_key == "radiant burst":
        return apply_damage_ability(user, target, "2d6", Stat.MENT, spl_bonus, "Radiant Burst")
    if ab_key == "backstab":
        debuffed = target.condition in (Condition.STUNNED, Condition.RESTRAINED, Condition.BLINDED, Condition.PRONE, Condition.UNCONSCIOUS)
        bonus_d6 = _roll("1d6")['total'] if debuffed else 0
        return apply_damage_ability(user, target, "2d8", Stat.PHYS, atk_bonus, "Backstab", extra_dmg=bonus_d6)
    if ab_key == "shadowstep":
        if user.condition in (Condition.RESTRAINED, Condition.PRONE):
            user.condition = Condition.NORMAL
        warped = user.zone != target.zone
        user.zone = target.zone
        res = apply_damage_ability(user, target, "1d8", Stat.PHYS, atk_bonus, "Shadowstep")
        if warped and res.get("is_hit"):
            res["message"] = f"[Warped to {target.zone.name}] " + res["message"]
        return res
    if ab_key == "assassinate":
        return apply_damage_ability(user, target, "3d8", Stat.PHYS, atk_bonus, "Assassinate")
    if ab_key == "volley":
        return apply_damage_ability(user, target, "2d6", Stat.PHYS, atk_bonus, "Volley")

    # Unlocked AoE Zone Offensive Skills
    if ab_key == "meteor shard":
        return apply_aoe_ability(user, target, enemies, "2d8", Stat.MENT, spl_bonus, "Meteor Shard")
    if ab_key == "divine wrath":
        return apply_aoe_ability(user, target, enemies, "2d8", Stat.MENT, spl_bonus, "Divine Wrath")
    if ab_key == "rain of arrows":
        return apply_aoe_ability(user, target, enemies, "2d6", Stat.PHYS, atk_bonus, "Rain of Arrows")

    return {'is_hit': False, 'message': f"Unknown ability '{ab_key}' resolved."}
