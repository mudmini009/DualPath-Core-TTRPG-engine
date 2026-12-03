import difflib
import re
from typing import List, Optional, Deque, Tuple, Dict, Any
from src.models.character import Character, Condition, Zone, Stat
from src.logic.rules_engine import RulesEngine
from src.logic.progression import OFFENSIVE_ABILITIES
from src.logic.merchant import KNOWN_MERCHANT_CONSUMABLES
from src.services.llm_service import LLMService
from src.ui.theme import dm_speech, wrap_lines

_ORDINAL_WORDS = {
    "first": 1, "1st": 1,
    "second": 2, "2nd": 2,
    "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4,
}


def _find_target(target_name_or_id: str, enemies: List[Character], settings: Optional[Dict[str, Any]] = None) -> Optional[Character]:
    """Helper to resolve target ID using strict ID, ordinal/numbered, exact name, fuzzy, and substring matching."""
    if not target_name_or_id:
        return None
        
    target_name_or_id = target_name_or_id.lower().strip()
    active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
    if not active_enemies:
        return None
    
    # 1. Exact ID Match (Primary: e1, e2, ...)
    for e in active_enemies:
        if getattr(e, 'id', '').lower() == target_name_or_id:
            return e

    # 2. Exact full name match
    for e in active_enemies:
        if e.name.lower() == target_name_or_id:
            return e

    # 3. Ordinal / Numbered target match (e.g. "goblin 2", "second goblin", "#2"; ASCII digits only)
    m = re.match(r"^(?:(.*?)\s+)?#?(\d+)$", target_name_or_id)
    if m and m.group(2).isascii() and m.group(2).isdigit():
        base = (m.group(1) or "").strip()
        idx = int(m.group(2))
        if base:
            matching = [e for e in active_enemies if base in e.name.lower()]
            if 1 <= idx <= len(matching):
                return matching[idx - 1]
            return None
        if 1 <= idx <= len(active_enemies):
            return active_enemies[idx - 1]

    words = target_name_or_id.split()
    if len(words) >= 2 and words[0] in _ORDINAL_WORDS:
        idx = _ORDINAL_WORDS[words[0]]
        base = " ".join(words[1:])
        matching = [e for e in active_enemies if base in e.name.lower()]
        if 1 <= idx <= len(matching):
            return matching[idx - 1]
        return None

    # 4. Unique Substring Match (e.g. "goblin" -> "Goblin Scout")
    for e in active_enemies:
        if len(target_name_or_id) >= 3 and target_name_or_id in e.name.lower():
            return e

    # 5. Strict Fuzzy String Match (Fallback for typos only; blocks phantom nouns like "dragon" vs "Goblin")
    base_cutoff = 0.65
    if settings is not None:
        base_cutoff = max(0.65, settings.get("engine", {}).get("fuzzy_match_cutoff", 0.4))
    active_names = {e.name.lower(): e for e in active_enemies}
    matches = difflib.get_close_matches(target_name_or_id, list(active_names.keys()), n=1, cutoff=base_cutoff)
    if matches:
        return active_names[matches[0]]

    return None


def _match_inventory_item(query: str, inventory: List[str], settings: Optional[Dict[str, Any]] = None) -> Optional[str]:
    """Matches an item query against inventory using exact, substring, and strict typo checks."""
    clean_inv = [item for item in (inventory or []) if isinstance(item, str) and item.strip()]
    if not query or not clean_inv:
        return None
    q_low = query.strip().lower()
    for item in clean_inv:
        if item.lower() == q_low:
            return item
    if len(q_low) >= 3:
        for item in clean_inv:
            if q_low in item.lower():
                return item
    cutoff = 0.72
    if settings is not None:
        cutoff = max(0.72, settings.get("engine", {}).get("fuzzy_match_cutoff", 0.4))
    if len(q_low) <= 5:
        cutoff = max(cutoff, 0.8)
    lower_map = {item.lower(): item for item in clean_inv}
    matches = difflib.get_close_matches(q_low, list(lower_map.keys()), n=1, cutoff=cutoff)
    if matches:
        chosen = lower_map[matches[0]]
        # Prevent shared-prefix false matches like "Elixir of Immortality" -> "Elixir of Healing"
        q_tokens = set(q_low.split()) - {"of", "the", "a", "an"}
        c_tokens = set(chosen.lower().split()) - {"of", "the", "a", "an"}
        if len(q_tokens) >= 2 and not any(t in c_tokens for t in q_tokens if t != "elixir" and t != "potion"):
            return None
        return chosen
    return None

_SELF_HEAL_ABILITIES = {
    "second wind", "lay on hands", "sacred shield", "sanctuary heal", "hunter's mend",
}
_CLEANSE_HEAL_ABILITIES = {"sacred shield", "sanctuary heal"}
_ALLOWED_CREATIVE_CONDITIONS = {"RESTRAINED", "PRONE", "BLINDED", "STUNNED", "PACIFIED"}


def execute_fixed_action(action_type: str, decision: dict, player: Character, enemies: List[Character], debug_print, settings: Optional[Dict[str, Any]] = None) -> Tuple[bool, Optional[str]]:
    """Executes a single FIXED action (Move, Attack, Cast, Ability)."""
    log_msg = None

    # --- ABILITY PRE-EXECUTION GUARD ---
    ability_name = decision.get('ability_name')
    is_applicable_ability = False
    if ability_name:
        is_applicable_ability = (
            action_type == 'ABILITY'
            or (action_type == 'ATTACK' and ability_name.lower() == 'smite')
            or (action_type == 'CAST' and ability_name.lower() == 'spells')
        )

    if is_applicable_ability:
        ability_found = None
        for ability in player.abilities:
            if ability.name.lower() == ability_name.lower():
                ability_found = ability
                if ability.current_uses <= 0:
                    msg = f"⚠️ You have no uses of {ability.name} left! You need a {ability.recharge_type.value.replace('_', ' ')}."
                    print(f"   {msg}")
                    return False, msg
                break

        if not ability_found:
            if action_type == 'ABILITY' and player.inventory:
                inv_match = _match_inventory_item(ability_name, player.inventory, settings=settings)
                if inv_match:
                    use_dec = {"command": "USE", "item_name": inv_match, "target": decision.get("target") or "player1"}
                    return execute_fixed_action("USE", use_dec, player, enemies, debug_print, settings=settings)
            msg = f"⚠️ {player.name} does not have the ability: {ability_name}."
            print(f"   {msg}")
            return False, msg
    # -----------------------------------
    if action_type == 'MOVE':
        if player.has_moved:
            print(f"   ⚠️ {player.name} has already moved this turn!")
            return False, f"{player.name} has already moved this turn."
            
        target_zone_str = decision.get('target', decision.get('move_target', '')).upper()
        
        if not target_zone_str or target_zone_str not in ["NEAR", "MID", "FAR"]:
            print(f"   ⚠️ Invalid move destination: '{target_zone_str}'. Please specify NEAR, MID, or FAR.")
            return False, None
            
        try:
            target_zone = Zone[target_zone_str]
            zones = [Zone.NEAR, Zone.MID, Zone.FAR]
            current_idx = zones.index(player.zone)
            target_idx = zones.index(target_zone)
            
            if abs(current_idx - target_idx) > 1:
                step = 1 if target_idx > current_idx else -1
                target_zone = zones[current_idx + step]
                print(f"   ⚠️ You can only move 1 zone per turn. Moving you to {target_zone.name} instead.")
            elif current_idx == target_idx:
                print(f"   🏃 You are already in the {target_zone.name} zone.")
                player.has_moved = True
                return True, f"{player.name} is in the {target_zone.name} zone."
                
            if player.condition == Condition.PRONE:
                player.condition = Condition.NORMAL
                print(f"   🧍 {player.name} stands up and prepares to move.")

            player.zone = target_zone
            player.has_moved = True
            log_msg = f"{player.name} moved to the {target_zone.name} zone."
            print(f"   🏃 {log_msg}")
            return True, log_msg
            
        except Exception as e:
            print(f"   ⚠️ Failed to move: {e}")
            return False, None
            
    elif action_type == 'ATTACK':
        if player.has_acted:
            print(f"   ⚠️ {player.name} has already taken an action this turn!")
            return False, f"{player.name} has already taken an action this turn."
            
        active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
        if not active_enemies:
            print("   ⚠️ No active enemies to attack!")
            return False, None

        target_name = decision.get('target', decision.get('attack_target'))
        generic_targets = {"", "none", "null", "enemy", "monster", "target", "closest"}
        if target_name is None or str(target_name).strip().lower() in generic_targets:
            target = active_enemies[0]
        else:
            target = _find_target(str(target_name), enemies, settings=settings)
            if not target:
                valid_list = ", ".join(f"{e.id} ({e.name})" for e in active_enemies)
                msg = f"⚠️ Target '{target_name}' does not exist! Valid targets: {valid_list}"
                print(f"   {msg}")
                return False, msg

        debug_print(f"   ⚔️  Executing Attack Sequence against {target.name}...")
        attack_type = decision.get('attack_type', 'melee')

        # Auto-advance 1 zone into melee when melee-attacking an adjacent zone if hero hasn't moved yet
        zones = [Zone.NEAR, Zone.MID, Zone.FAR]
        dist = abs(zones.index(player.zone) - zones.index(target.zone))
        if attack_type == 'melee' and dist == 1 and not player.has_moved:
            if player.condition == Condition.PRONE:
                player.condition = Condition.NORMAL
            player.zone = target.zone
            player.has_moved = True
            print(f"   🏃 Auto-advancing to {target.zone.name} zone to engage {target.name}!")

        result = RulesEngine.resolve_attack(player, target, attack_type=attack_type, ability_name=ability_name)

        raw_rolls = result.get('raw_rolls', [result.get('roll', 0)])
        atk_stat_lbl = result.get('attack_stat', 'PHYS')
        total_b = result.get('total_bonus', player.stats.get(Stat.PHYS, 0))
        roll_info = f"{raw_rolls} + {total_b} ({atk_stat_lbl}/Gear)"

        if result.get('is_hit'):
            player.has_acted = True
            outcome = "CRITICAL HIT" if result.get('is_crit') else "HIT"
            if result.get('is_crit'):
                 print(f"   🔥 CRITICAL HIT!")
                 debug_print("      (Natural 20!)")
            else:
                 print(f"   💥 HIT!")
                 debug_print(f"      (Rolled {roll_info} = {result.get('total', 0)} vs AC {target.ac})")

            # --- DIVINE SMITE CONSUMPTION ON HIT ---
            if ability_name and ability_name.lower() == 'smite':
                for ability in player.abilities:
                    if ability.name.lower() == 'smite':
                        ability.current_uses -= 1
                        debug_print(f"   🎟️ Consumed 1 charge of Smite. ({ability.current_uses}/{ability.max_uses} left)")
                        break
            # ---------------------------------------

            print(f"   🩸 Damage Dealt: {result.get('damage', 0)}")
            if target.hp <= 0:
                print(f"   💀 {target.name} has fallen! (DEFEATED)")
            else:
                print(f"   📉 {target.name} is now {target.get_health_status()} ({target.condition.name})")
            log_msg = f"{player.name} attacked {target.name}: {outcome} for {result.get('damage', 0)} damage."
        elif result.get('message') == 'Target is out of melee range!':
            # Do NOT waste the player's turn action if target is still out of melee range
            print("   ⚠️ Target is out of melee range! Move closer first (e.g. 'move MID') or use a ranged/thrown attack — your action was NOT spent.")
            log_msg = f"{player.name} tried to melee {target.name}: Target is out of melee range (action preserved)."
            return False, log_msg
        else:
            # Attempting an attack still spends the player's turn action (unless blocked by status like STUNNED)
            if player.condition not in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
                player.has_acted = True
            if result.get('message'):
                print(f"   ⚠️ {result['message']}")
                log_msg = f"{player.name} attacked {target.name}: FAILED ({result['message']})"
            else:
                print(f"   🛡️ MISS!")
                debug_print(f"      (Rolled {roll_info} = {result.get('total', 0)} vs AC {target.ac})")
                log_msg = f"{player.name} attacked {target.name}: MISS"

        return True, log_msg
        
    elif action_type == 'ABILITY':
        if player.has_acted:
            print(f"   ⚠️ {player.name} has already taken an action this turn!")
            return False, f"{player.name} has already taken an action this turn."

        ab_lower = (ability_name or "").lower().strip()
        is_offensive = (ab_lower in OFFENSIVE_ABILITIES) or (ab_lower == "spells")
        active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
        target_name = decision.get('target')
        tgt_low = str(target_name or "").lower().strip()
        generic_self = {"self", "me", "myself", "player1", "player", player.name.lower(), player.id.lower()}
        generic_enemy = {"", "none", "null", "enemy", "monster", "target", "closest"}
        target = None
        if ab_lower in _SELF_HEAL_ABILITIES:
            if not target_name or tgt_low in generic_self or tgt_low in generic_enemy or (tgt_low and tgt_low in player.name.lower()):
                target = player
            else:
                msg = f"⚠️ {ability_name} can only restore yourself or an ally, not '{target_name}'!"
                print(f"   {msg}")
                return False, msg
        elif is_offensive:
            if not target_name or tgt_low in generic_enemy or tgt_low in generic_self:
                target = active_enemies[0] if active_enemies else None
            else:
                target = _find_target(str(target_name), enemies, settings=settings)
        else:
            if not target_name or tgt_low in generic_self or (tgt_low and tgt_low in player.name.lower()):
                target = player
            else:
                target = _find_target(str(target_name), enemies, settings=settings)

        if not target:
            valid_list = ", ".join([player.name] + [f"{e.id} ({e.name})" for e in active_enemies])
            msg = f"⚠️ Target '{target_name}' does not exist! Valid targets: {valid_list}"
            print(f"   {msg}")
            return False, msg

        if ab_lower in _SELF_HEAL_ABILITIES and target.hp >= target.max_hp:
            if ab_lower not in _CLEANSE_HEAL_ABILITIES or target.condition == Condition.NORMAL:
                msg = f"⚠️ {target.name} is already at full HP ({target.hp}/{target.max_hp})! {ability_name} was NOT used."
                print(f"   {msg}")
                return False, msg

        # Spend standalone ability charge ONLY after validating target & full-HP guard
        spent_ability = None
        for ability in player.abilities:
            if ability.name.lower() == (ability_name or "").lower():
                ability.current_uses -= 1
                spent_ability = ability
                debug_print(f"   🎟️ Consumed 1 charge of {ability.name}. ({ability.current_uses}/{ability.max_uses} left)")
                break
            
        debug_print(f"   ✨ Using {ability_name} on {target.name}...")
        result = RulesEngine.resolve_ability(player, target, ability_name=ability_name, enemies=enemies)

        if result.get("range_failed"):
            if spent_ability is not None:
                spent_ability.current_uses = min(spent_ability.max_uses, spent_ability.current_uses + 1)
            msg = f"⚠️ {result.get('message', 'Out of range!')}"
            print(f"   {msg}")
            return False, msg

        if result.get("refund_charge") and spent_ability is not None:
            spent_ability.current_uses = min(spent_ability.max_uses, spent_ability.current_uses + 1)
        
        if player.condition not in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
            player.has_acted = True
        if result.get('is_hit'):
            print(f"   ✨ {result.get('message', 'Ability used!')}")
            log_msg = f"{player.name} used {ability_name}: {result.get('message')}"
        else:
            print(f"   ⚠️ {result.get('message', 'Ability failed.')}")
            log_msg = f"{player.name} failed to use {ability_name}: {result.get('message')}"
            
        return True, log_msg
        
    elif action_type == 'CAST':
        if player.has_acted:
            print(f"   ⚠️ {player.name} has already taken an action this turn!")
            return False, f"{player.name} has already taken an action this turn."
            
        active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
        if not active_enemies:
            print("   ⚠️ No active enemies to cast on!")
            return False, None

        target_name = decision.get('target', decision.get('attack_target'))
        spell_name = decision.get('spell_name') or 'Arcane Bolt'
        if str(spell_name).strip().lower() == 'spells':
            spell_name = 'Empowered Arcane Blast'
        generic_targets = {"", "none", "null", "enemy", "monster", "target", "closest"}
        if target_name is None or str(target_name).strip().lower() in generic_targets:
            target = active_enemies[0]
        else:
            target = _find_target(str(target_name), enemies, settings=settings)
            if not target:
                valid_list = ", ".join(f"{e.id} ({e.name})" for e in active_enemies)
                msg = f"⚠️ Target '{target_name}' does not exist! Valid targets: {valid_list}"
                print(f"   {msg}")
                return False, msg

        is_empowered_spell = bool(ability_name and ability_name.lower() == 'spells')
        if is_empowered_spell:
            for ability in player.abilities:
                if ability.name.lower() == 'spells':
                    ability.current_uses -= 1
                    debug_print(f"   🎟️ Consumed 1 charge of {ability.name}. ({ability.current_uses}/{ability.max_uses} left)")
                    break
                
        debug_print(f"   ✨ Casting {spell_name} on {target.name}...")
        result = RulesEngine.resolve_spell(player, target, spell_name=spell_name, empowered=is_empowered_spell)
        
        raw_rolls = result.get('raw_rolls', [result.get('roll', 0)])
        roll_info = f"{raw_rolls} + {player.stats.get(Stat.MENT, 0)} (Bonus)"
        
        if result.get('is_hit'):
            player.has_acted = True
            outcome = "CRITICAL HIT" if result.get('is_crit') else "HIT"
            if result.get('is_crit'):
                 print(f"   🔥 CRITICAL HIT!")
            else:
                 print(f"   💥 HIT!")
            
            print(f"   🩸 Damage Dealt: {result.get('damage', 0)}")
            if target.hp <= 0:
                print(f"   💀 {target.name} has fallen! (DEFEATED)")
            else:
                print(f"   📉 {target.name} is now {target.get_health_status()} ({target.condition.name})")
            log_msg = f"{player.name} cast {spell_name} on {target.name}: {outcome} for {result.get('damage', 0)} damage."
        else:
            if player.condition not in [Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD]:
                player.has_acted = True
            if result.get('message'):
                print(f"   ⚠️ {result['message']}")
                log_msg = f"{player.name} cast {spell_name} on {target.name}: FAILED ({result['message']})"
            else:
                print(f"   🛡️ MISS!")
                log_msg = f"{player.name} cast {spell_name} on {target.name}: MISS"
                
        return True, log_msg
    
    elif action_type == 'USE':
        if player.condition in (Condition.STUNNED, Condition.UNCONSCIOUS, Condition.DEAD):
            msg = f"⚠️ {player.name} is {player.condition.name} and cannot use items!"
            print(f"   {msg}")
            return False, msg
        if player.has_acted:
            print(f"   ⚠️ {player.name} has already taken an action this turn!")
            return False, f"{player.name} has already taken an action this turn."
            
        raw_item = decision.get('item_name')
        raw_target = decision.get('target')
        target_item = raw_item or raw_target
        if not target_item:
            print(f"   ⚠️ Use what?")
            return False, None
            
        if not player.inventory:
            print(f"   ⚠️ Your inventory is empty!")
            return False, None

        # ── Resolve optional target character (self or enemy eN) ───
        self_aliases = {"self", "me", "myself", "player1", "player", player.name.lower(), player.id.lower()}
        use_target_char = None
        if raw_target:
            rt_low = str(raw_target).strip().lower()
            if rt_low in self_aliases:
                use_target_char = player
            else:
                candidate_enemy = _find_target(str(raw_target), enemies, settings=settings)
                if candidate_enemy and (raw_item or rt_low == getattr(candidate_enemy, "id", "").lower()):
                    use_target_char = candidate_enemy
                elif raw_item or re.fullmatch(r"e\d+", rt_low):
                    # Explicit target (e.g. e99) when using an item does not match any living enemy
                    active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
                    valid_list = ", ".join(f"{e.id} ({e.name})" for e in active_enemies) or "None"
                    msg = f"⚠️ Target '{raw_target}' does not exist! Valid targets: {valid_list}"
                    print(f"   {msg}")
                    return False, msg

        # ── Self-Target / Enemy-ID Item Fallback Guard ─────────────
        if target_item.lower().strip() in self_aliases or (use_target_char is not None and not raw_item):
            # Player targeted themselves or eN without naming item_name — pick matching consumable
            potion_match = [item for item in player.inventory if "potion" in item.lower() or "heal" in item.lower()]
            explosive_match = [item for item in player.inventory if any(k in item.lower() for k in ("bomb", "grenade", "flask"))]
            if use_target_char in enemies and explosive_match:
                target_item = explosive_match[0]
            elif potion_match:
                target_item = potion_match[0]
            else:
                target_item = player.inventory[0] if player.inventory else None
                if not target_item:
                    print(f"   ⚠️ Your inventory is empty!")
                    return False, None
            print(f"   🔍 Using '{target_item}'...")
        # ──────────────────────────────────────────────────────────
            
        found_item = _match_inventory_item(target_item, player.inventory, settings=settings)
        if not found_item:
            print(f"   ⚠️ You don't seem to have a '{target_item}' in your inventory.")
            return False, None
        
        known_spec = KNOWN_MERCHANT_CONSUMABLES.get(found_item.lower().strip())
        if known_spec is not None:
            arbiter_result = dict(known_spec)
        else:
            print(f"   🔍 Analyzing '{found_item}'...")
            temp_llm = LLMService(settings=settings)
            arbiter_result = temp_llm.categorize_item(found_item)
        
        is_consumable = arbiter_result.get('is_consumable', False)
        effect_type = str(arbiter_result.get('effect_type', 'NONE') or 'NONE').upper().strip()

        # Prevent wasting healing or ability potions at full capacity
        if effect_type in ("SMALL_HEAL", "HEAL", "BIG_HEAL"):
            recipient = use_target_char if (use_target_char is not None and use_target_char not in (enemies or [])) else player
            if recipient.hp >= recipient.max_hp:
                print(f"   ⚠️ {recipient.name} is already at full HP ({recipient.hp}/{recipient.max_hp})! '{found_item}' was NOT consumed.")
                return False, None
        elif effect_type in ("RESTORE_ABILITY", "MANA"):
            if not any(a.current_uses < a.max_uses for a in (getattr(player, "abilities", []) or [])):
                print(f"   ⚠️ All of {player.name}'s abilities are already at full charges! '{found_item}' was NOT consumed.")
                return False, None
        elif effect_type == "CURE":
            recipient = use_target_char if (use_target_char is not None and use_target_char not in (enemies or [])) else player
            if recipient.condition == Condition.NORMAL:
                print(f"   ⚠️ {recipient.name} has no debuff to cure! '{found_item}' was NOT consumed.")
                return False, None

        player.has_acted = True
        
        if is_consumable:
            if found_item in player.inventory:
                player.inventory.remove(found_item)
            msg = f"{player.name} used '{found_item}' (Consumed)."
            print(f"   🧪 [SYSTEM] {msg}")
            
            effect_result = RulesEngine.resolve_item(player, found_item, effect_type, target=use_target_char, enemies=enemies)
            print(f"   ✨ {effect_result['message']}")
            log_msg = f"{msg} Result: {effect_result['message']}"
            
        else:
            if effect_type != "NONE":
                 effect_result = RulesEngine.resolve_item(player, found_item, effect_type, target=use_target_char, enemies=enemies)
                 print(f"   ✨ {effect_result['message']}")
                 log_msg = f"{player.name} used '{found_item}'. Result: {effect_result['message']}"
            else:
                 print(f"   ⚙️ [SYSTEM] Equipped/Interacted with '{found_item}'.")
                 log_msg = f"{player.name} interacted with '{found_item}'."
            
        return True, log_msg

    else:
        print(f"   ⚙️ Processing {action_type}... (To be implemented)")
        return False, None

def handle_creative_intent(decision: dict, user_input: str, player: Character, party: List[Character], enemies: List[Character], llm_service: LLMService, debug_print, combat_memory: Optional[Deque[str]] = None, story_memory: Optional[Deque[str]] = None, settings: Optional[Dict[str, Any]] = None, global_state: Optional[Dict[str, Any]] = None, world_lore: str = "", active_clues: Optional[List[str]] = None) -> Tuple[bool, Optional[str]]:
    """Handles Path B (Creative) logic and side effects."""
    description = decision.get('description', user_input)
    debug_print(f"   🤔 Arbiter Judging: '{description}'")
    
    judgment = llm_service.get_creative_judgment(party, enemies, player, description, combat_memory=combat_memory, story_memory=story_memory, global_state=global_state, world_lore=world_lore, active_clues=active_clues)
    
    if judgment.get('allowed'):
        debug_print(f"   ✅ Allowed! Reason: {judgment.get('reason')}")
        
        default_dc = 10
        if settings is not None:
            default_dc = settings.get("engine", {}).get("default_dc", 10)
        stat_str = str(judgment.get('check_stat') or 'PHYS').strip().upper()
        raw_dc = judgment.get('dc', default_dc)
        try:
            dc = max(5, min(20, int(raw_dc) if raw_dc is not None else default_dc))
        except (ValueError, TypeError):
            dc = default_dc
        
        try:
            target_stat = Stat[stat_str]
        except KeyError:
            target_stat = Stat.PHYS 
            
        debug_print(f"   🎲 Rolling Check: {target_stat.value} (DC {dc})")
        
        check_result = RulesEngine.resolve_check(player, target_stat, dc)
        success = check_result['success']
        
        outcome_text = "PASSED" if success else "FAILED"
        bonus = player.stats.get(target_stat, 0)
        roll_str = f"{check_result.get('raw_rolls', [])} + {bonus}"
        
        debug_print(f"   {'🌟' if success else '💀'} Check {outcome_text}! (Rolled {roll_str} = {check_result.get('total', 0)} vs DC {dc})")
        
        log_msg = f"{player.name} attempted: {description}. Result: {outcome_text} (DC {dc})"
        
        if success:
            condition_str = judgment.get('on_success_condition')
            target_name = judgment.get('target_name_guess')
            
            if condition_str and target_name:
                found_target = _find_target(target_name, party + enemies, settings=settings)
                
                if found_target:
                    cond_key = str(condition_str).strip().upper()
                    if cond_key in _ALLOWED_CREATIVE_CONDITIONS:
                        new_condition = Condition[cond_key]
                        found_target.condition = new_condition
                        status_msg = f"{found_target.name} is now {new_condition.name}!"
                        print(f"   ⚠️ STATUS UPDATE: {status_msg}")
                        log_msg += f" | {status_msg}"
                    else:
                        debug_print(f"   ⚠️ Warning: Arbiter returned disallowed condition '{condition_str}'")

        # Handle Item Consumption (Path B)
        consumed_item = judgment.get('consumed_item')
        if consumed_item and player.inventory:
            item_to_remove = _match_inventory_item(consumed_item, player.inventory, settings=settings)
            if item_to_remove:
                player.inventory.remove(item_to_remove)
                consume_msg = f"'{item_to_remove}' was consumed/lost."
                print(f"   🔥 [SYSTEM] {consume_msg}")
                log_msg += f" | {consume_msg}"

        narration_desc = description
        for ch in party + enemies:
            cid = str(getattr(ch, "id", "") or "").strip()
            cname = str(getattr(ch, "name", "") or "").strip()
            if cid and cname:
                narration_desc = re.sub(rf"\b{re.escape(cid)}\b", cname, narration_desc, flags=re.IGNORECASE)

        narration = llm_service.narrate_result(narration_desc, "Hidden", dc, success)
        dm_speech(narration, label="DM — CREATIVE ACTION")
        return True, log_msg
    else:
        reason = judgment.get('reason', 'Action denied by Arbiter.')
        for idx, r_ln in enumerate(wrap_lines(reason, width=56)):
            pref = "   🚫 Denied! Reason: " if idx == 0 else "                      "
            print(f"{pref}{r_ln}")
        return False, f"{player.name} attempted: {description}. Result: DENIED ({reason})"
