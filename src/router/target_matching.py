"""Strict enemy target and inventory item matching helpers for combat & creative handlers."""
import difflib
import re
from typing import Any, Dict, List, Optional
from src.models.character import Character, Condition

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
