import os
import json
import re
import sys
sys.path.append('.') 
import google.generativeai as genai
from dotenv import load_dotenv

# --- REFRACTORED IMPORTS ---
from src.logic.rules_engine import RulesEngine
from src.models.character import Character, Stat, Zone, Condition
from src.services.llm_service import LLMService
from src.services.data_manager import DataManager
from src.logic.enemy_ai import EnemyAI
from src.models.toon_converter import TOONConverter
from src.logic.combat_manager import InitiativeQueue
from src.router.local_intent import attach_combo_riders, local_combat_first_pass, offline_combat_fallback
import difflib
from typing import Dict, Optional

# Load environment variables
load_dotenv()

DEBUG_MODE = os.getenv("DEBUG_MODE", "False").lower() == "true"

def debug_print(*args, **kwargs):
    if DEBUG_MODE:
        print(*args, **kwargs)

# Configure Gemini
api_key = os.getenv("GEMINI_API_KEY")

# Using the requested model
MODEL_NAME = "gemini-2.5-flash-lite"

_ORDINAL_MAP = {
    "first": 1, "1st": 1, "one": 1,
    "second": 2, "2nd": 2, "two": 2,
    "third": 3, "3rd": 3, "three": 3,
    "fourth": 4, "4th": 4, "four": 4,
}


def _parse_valid_enemies_from_toon(toon_context: str) -> Dict[str, str]:
    """
    Extracts active enemy {id: name} mapping from TOON context (`valid_enemy_ids`
    line first, falling back to `enemies[N]` rows).
    """
    valid: Dict[str, str] = {}
    if not toon_context:
        return valid

    # 1. Prefer explicit `valid_enemy_ids: e1:Name|e2:Name2`
    for line in toon_context.splitlines():
        stripped = line.strip()
        if stripped.lower().startswith("valid_enemy_ids:"):
            payload = stripped.split(":", 1)[1].strip()
            for entry in payload.split("|"):
                if ":" in entry:
                    eid, ename = entry.split(":", 1)
                    eid = eid.strip().lower()
                    if eid:
                        valid[eid] = ename.strip()
            if valid:
                return valid

    # 2. Fallback: parse `enemies[N]{id,name,hp,zone,condition}:` section
    in_enemies = False
    for line in toon_context.splitlines():
        stripped = line.strip()
        if stripped.startswith("enemies["):
            in_enemies = True
            continue
        if in_enemies:
            if not stripped or ":" in stripped:
                break
            parts = [p.strip() for p in stripped.split(",")]
            if len(parts) >= 2:
                eid = parts[0].lower()
                ename = parts[1]
                cond = parts[-1].upper() if len(parts) >= 5 else "NORMAL"
                if eid and cond not in ("DEAD", "UNCONSCIOUS", "PACIFIED"):
                    valid[eid] = ename
    return valid


def _resolve_enemy_id_strict(
    raw_target: Optional[str],
    valid_map: Dict[str, str],
    user_input: str = "",
) -> Optional[str]:
    """
    Forces combat target values onto the exact valid enemy ID list (`e1`, `e2`, ...)
    so the router never passes invented names or phantom IDs.
    """
    if not valid_map:
        return raw_target

    if raw_target is not None:
        cleaned = str(raw_target).strip()
        low = cleaned.lower()
        # Exact short ID match
        if low in valid_map:
            return low
        # Generic unspecified target words -> check if user_input has an ordinal/name cue first
        if low in ("", "none", "null", "enemy", "monster", "target", "closest"):
            raw_target = None
        else:
            # Explicit trailing number (e.g. "goblin 2" or "#2"; ASCII digits only)
            m = re.match(r"^(?:(.*?)\s+)?#?(\d+)$", low)
            if m and m.group(2).isascii() and m.group(2).isdigit():
                base = (m.group(1) or "").strip()
                idx = int(m.group(2))
                if base:
                    matched_ids = [eid for eid, nm in valid_map.items() if base in nm.lower()]
                    if 1 <= idx <= len(matched_ids):
                        return matched_ids[idx - 1]
                    # Mismatched base creature name (e.g. "dragon 1") — do not rewrite to unrelated enemy
                    return cleaned
                ordered_ids = list(valid_map.keys())
                if 1 <= idx <= len(ordered_ids):
                    return ordered_ids[idx - 1]

            # Ordinal prefix (e.g. "second goblin")
            words = low.split()
            if len(words) >= 2 and words[0] in _ORDINAL_MAP:
                idx = _ORDINAL_MAP[words[0]]
                base = " ".join(words[1:])
                matched_ids = [eid for eid, nm in valid_map.items() if base in nm.lower()]
                if 1 <= idx <= len(matched_ids):
                    return matched_ids[idx - 1]

            # Non-ASCII digits (e.g. Arabic-Indic "٢") are never fuzzy-guessed onto an enemy
            if any(ch.isdigit() and not ch.isascii() for ch in low):
                return cleaned

            # Exact / fuzzy / substring match against active names
            for eid, nm in valid_map.items():
                if low == nm.lower():
                    return eid
            names_to_ids = {nm.lower(): eid for eid, nm in valid_map.items()}
            fuzzy = difflib.get_close_matches(low, list(names_to_ids.keys()), n=1, cutoff=0.55)
            if fuzzy:
                return names_to_ids[fuzzy[0]]
            for eid, nm in valid_map.items():
                if len(low) >= 3 and low in nm.lower():
                    return eid

            # Do NOT rewrite unresolvable hallucinated targets (e.g. "dragon" or "e99")
            # to a random living enemy — return cleaned so Python rejects phantom targets!
            return cleaned

    # No explicit target supplied: inspect user_input for explicit "#N" or ordinal cue, else first valid ID
    low_in = (user_input or "").lower()
    ord_match = re.search(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|#?\d+)\b", low_in)
    if ord_match:
        tok = ord_match.group(1).lstrip("#")
        idx = int(tok) if (tok.isascii() and tok.isdigit()) else _ORDINAL_MAP.get(tok)
        if idx and 1 <= idx <= len(valid_map):
            return list(valid_map.keys())[idx - 1]

    return next(iter(valid_map.keys()))


def _enforce_valid_targets(decision: dict, toon_context: str, user_input: str = "") -> dict:
    """Normalizes Router enemy targets against `valid_enemy_ids` from TOON."""
    if not isinstance(decision, dict):
        return decision
    valid_map = _parse_valid_enemies_from_toon(toon_context)
    dtype = decision.get("type")
    cmd = str(decision.get("command") or "").upper()

    if dtype == "FIXED" and cmd in ("ATTACK", "CAST"):
        resolved = _resolve_enemy_id_strict(decision.get("target"), valid_map, user_input=user_input)
        if resolved is not None:
            decision["target"] = resolved
    elif dtype == "FIXED" and cmd == "ABILITY":
        tgt = decision.get("target")
        if tgt and valid_map:
            low = str(tgt).strip().lower()
            self_aliases = {"player1", "self", "me", "myself", "player", "p1", "p2", "ally", "friend", "companion", "partner"}
            if low not in self_aliases:
                resolved = _resolve_enemy_id_strict(tgt, valid_map, user_input=user_input)
                if resolved is not None:
                    decision["target"] = resolved
    elif dtype == "FIXED" and cmd == "USE":
        # Only coerce target when targeting an enemy (not self or item name)
        tgt = decision.get("target")
        if tgt and valid_map:
            low = str(tgt).strip().lower()
            if low in valid_map or any(low == nm.lower() for nm in valid_map.values()):
                decision["target"] = _resolve_enemy_id_strict(tgt, valid_map, user_input=user_input)
    elif dtype == "FIXED_COMBO":
        order = [str(x).upper() for x in (decision.get("action_order") or [])]
        if "FLEE" in order:
            return {"type": "FIXED", "command": "FLEE"}
        if "ATTACK" in order or "CAST" in order or "ABILITY" in order or decision.get("attack_target"):
            resolved = _resolve_enemy_id_strict(
                decision.get("attack_target") or decision.get("target"),
                valid_map,
                user_input=user_input,
            )
            if resolved is not None:
                decision["attack_target"] = resolved
        decision = attach_combo_riders(decision, user_input, toon_context)
    return decision


def classify_intent(user_input: str, toon_context: str) -> dict:
    """
    Two-Pass Combat Intent Classifier:
      1. Fast deterministic Python parser (`local_combat_first_pass`)
      2. Gemini Pass-2 (`MODEL_NAME`) + strict target & rider guards
      3. Graceful offline fallback (`offline_combat_fallback`) on API errors
    """
    if not (user_input or "").strip():
        return {"type": "UNKNOWN", "message": "Empty input."}

    local_hit = local_combat_first_pass(user_input, toon_context)
    if local_hit is not None:
        return _enforce_valid_targets(local_hit, toon_context, user_input=user_input)

    if not api_key:
        fallback = offline_combat_fallback(user_input, toon_context)
        return _enforce_valid_targets(fallback, toon_context, user_input=user_input)

    try:
        genai.configure(api_key=api_key)

        generation_config = {
            "temperature": 0.1,
            "response_mime_type": "text/plain",
        }

        model = genai.GenerativeModel(
            model_name=MODEL_NAME,
            generation_config=generation_config,
            system_instruction="""
        You are a purely mechanical decision tree for a TTRPG game.
        Your ONLY job is to classify the player's input into one of two paths based on the GAME STATE provided.
        
        PATH A (FIXED ACTION) - Standard Game Mechanics:
        The input matches a standard rule-based action found in a game menu.
        - Attack (hitting, shooting, stabbing, slashing, cleaving, impaling, smashing, unarmed strike)
        - Cast Spell (magic, blasts, cantrips, scrolls)
        - Class Ability (e.g., using Second Wind, Praying)
        - Use Item / Consumable (drinking potions/elixirs, using bandages, throwing bombs/grenades, or eating rations — ALWAYS route drink/use/throw consumable commands to USE so Python validates inventory!)
        - Move (running, walking, tactical movement, disengaging)
        - Defend / Dodge (raising shield, bracing, dodging, guarding, taking cover for +4 AC & Save Advantage)
        - Flee / Escape (running away from combat)
        - Rest / Sleep (taking a short rest, long rest, sleeping)
        - Combo (doing ONE Move AND ONE Action in the same sentence)
        
        PATH B (CREATIVE ACTION) - Narrative & Improv:
        The input is complex, narrative, social, or uses items in non-standard ways.
        - Physical stunts (tying ropes, flipping tables, jumping off cliffs)
        - Social (persuading, intimidating, lying, flirting, talking)
        - Investigation (examining runes, searching for traps, listening at doors)
        - Unorthodox Item Use (e.g., "I pour the oil on the floor to make him slip")
        - Greedy Multi-Action: If a player attempts to do an impossible amount of actions (more than 1 move and 1 action, like attacking 3 times or using 2 items), route it to CREATIVE so the Arbiter can organically reject it.

        STRICT ANTI-HALLUCINATION ENEMY TARGETING:
        - Check `valid_enemy_ids` / `enemies[N]` in TOON (e.g., `e1:Goblin Scout|e2:Goblin Brute`).
        - For ATTACK, CAST, FIXED_COMBO (`attack_target`), or targeted offensive USE (e.g., throwing a bomb at a specific foe), `target` / `attack_target` MUST be an exact short enemy ID from that list (such as `e1`, `e2`, `e3`).
        - NEVER invent or guess enemy IDs or enemy names not listed in TOON. If the player names a creature that does NOT exist (like "dragon" when only goblins exist), keep that named creature verbatim (e.g. `target:dragon`) so the engine can reject it.
        - Match player phrasing cleanly: e.g., "attack goblin 2" or "shoot the brute" -> its corresponding `eN` ID from `valid_enemy_ids`.
        
        OUTPUT FORMAT (TOON SYNTAX ONLY - 1 LINE STRICT):
        For this performance upgrade, you MUST NOT output JSON. You must output a single line of pipe-separated key:value pairs.
        
        For Path A (Single Action): type:FIXED|command:ATTACK | CAST | ABILITY | MOVE | DEFEND | USE | FLEE | REST|target:e1|attack_type:melee
          - If command is CAST, include `|spell_name:<spell name>`; append `|ability_name:Spells` ONLY for major/leveled spells (`Fireball`, `Lightning Bolt`, `Ice Storm`, etc.), omitting `ability_name` for basic cantrips (`Arcane Bolt`, `Firebolt`, `Magic Missile`).
          - If command is MOVE, "target" MUST be exactly NEAR, MID, or FAR.
          - If command is REST, "target" MUST be short_rest or long_rest.
          - If command is USE, output: type:FIXED|command:USE|item_name:<exact item name>|target:<player1 or eN> (e.g. type:FIXED|command:USE|item_name:bomb|target:e2)
          - For "heal up" / "heal myself": if the player has a healing potion in inventory and no healing ability (or mentions a potion), emit USE|item_name:Healing Potion|target:player1. NEVER put an inventory item name into command:ABILITY.
          - If combining an explicit attack-rider ability with a weapon strike (like Paladin Smite), output: type:FIXED|command:ATTACK|target:e1|attack_type:melee|ability_name:Smite. NEVER attach healing or defensive skills (like Second Wind or Lay on Hands) onto an ATTACK; and for improvised physical stunts like shoulder-bashing or kicking sand, use Path B CREATIVE instead.
          - ONLY emit command:ABILITY when ability_name exists verbatim in the player's TOON abilities list (like Second Wind, Pray, Quick Slash, Aimed Shot, Power Strike, Arcane Surge, Radiant Burst, Backstab, Volley, Meteor Shard, etc.): type:FIXED|command:ABILITY|target:<eN for offensive skills, player1 for heals/shields>|ability_name:<exact ability name>. If a player prays or attempts something not in their abilities, route to CREATIVE.
          
        For Path A (Combo Action): type:FIXED_COMBO|move_target:MID|attack_target:e1|attack_type:ranged|action_order:[MOVE,ATTACK]
          - Moving and defending in one turn is valid: `type:FIXED_COMBO|move_target:FAR|action_order:[MOVE,DEFEND]`.
          - If moving to FAR and then attacking, use attack_type:ranged (or action_order:[MOVE,CAST] for spells), NOT attack_type:melee.
          - NEVER combine MOVE with FLEE in FIXED_COMBO — FLEE uses the full turn from your current position.
        
        For Path B: type:CREATIVE|description:<concise summary of player's actual action>
          - Do NOT invent unrelated actions; summarize the player's actual words cleanly. Combining healing/support abilities + an attack in one turn (e.g., "use Second Wind and attack") exceeds one major action -> route to CREATIVE as a greedy multi-action!
          - If the player casts free-form magic that consumes an ability charge (like Mage Spells), append `|consume_ability:Spells`.
        STRICT: Output EXACTLY 1 single TOON line, NEVER multiple lines!
        """
        )

        prompt = f"GAME STATE (TOON):\n{toon_context}\n\nPLAYER INPUT:\n{user_input}"
        response = model.generate_content(prompt)
        text = response.text.strip()
        debug_print(f"      [LLM TOON Response]: {text}")
        decoded = TOONConverter.decode(text)
        return _enforce_valid_targets(decoded, toon_context, user_input=user_input)
    except Exception:
        fallback = offline_combat_fallback(user_input, toon_context)
        return _enforce_valid_targets(fallback, toon_context, user_input=user_input)

def _find_target(target_name_or_id: str, enemies: list) -> Character | None:
    """Helper to resolve target ID using 3-tier matching."""
    if not target_name_or_id:
        return None
        
    target_name_or_id = target_name_or_id.lower().strip()
    active_enemies = [e for e in enemies if e.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]]
    
    # 1. Exact ID Match (Primary)
    for e in active_enemies:
        if e.id.lower() == target_name_or_id:
            return e
            
    # 2. Fuzzy String Match (Fallback for Typos)
    active_names = {e.name.lower(): e for e in active_enemies}
    matches = difflib.get_close_matches(target_name_or_id, active_names.keys(), n=1, cutoff=0.4)
    if matches:
        return active_names[matches[0]]
        
    # 3. Old Substring Match (Last Resort)
    for e in active_enemies:
        if target_name_or_id in e.name.lower():
            return e
            
    return None


