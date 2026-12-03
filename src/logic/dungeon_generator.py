"""
DungeonGenerator — Pure-Python randomized dungeon topology, difficulty scaling,
and inventory-aware playability verifier.

Architecture (Full Split: Python Skeleton + Optional LLM Flesh):
  - PYTHON owns 100% of graph topology (bidirectional edges, branching corridors),
    difficulty scaling (HP/AC multipliers, room count, puzzle DCs), encounter roles,
    key-lock dependencies (grants_item strictly reachable before required_item),
    and mathematical playability verification.
  - LLM agents may ONLY overwrite narrative "flesh" fields (room names, flavor
    descriptions, lore fragments, puzzle prose, enemy display names/attack flavor).
"""
import copy
import random
from collections import deque
from typing import Dict, Any, List, Optional, Set

from src.logic.dungeon_objects import build_chest, build_shrine, build_trap
from src.logic.enemy_factory import EnemyFactory


# ── Difficulty Profiles (Pure Python Math & Density Rules) ────────────────────
DIFFICULTY_PROFILES: Dict[str, Dict[str, Any]] = {
    "easy": {
        "label": "Easy",
        "min_nodes": 3,
        "max_nodes": 4,
        "combat_range": (1, 1),
        "puzzle_range": (0, 1),
        "key_lock_prob": 0.0,
        "puzzle_dc_range": (10, 12),
        "enemy_pool": ["minion", "skirmisher"],
        "boss_archetype": "skirmisher",
        "hp_mult": 0.85,
        "ac_offset": 0,
        "combat_extra_range": (0, 0),
        "boss_extra_range": (0, 0),
        "boss_zone": "MID",
        "trap_range": (0, 1),
        "chest_range": (1, 1),
        "shrine_prob": 0.6,
    },
    "normal": {
        "label": "Normal",
        "min_nodes": 4,
        "max_nodes": 6,
        "combat_range": (1, 2),
        "puzzle_range": (1, 1),
        "key_lock_prob": 0.65,
        "puzzle_dc_range": (12, 14),
        "enemy_pool": ["minion", "skirmisher", "brute"],
        "boss_archetype": "boss",
        "hp_mult": 1.0,
        "ac_offset": 0,
        "combat_extra_range": (0, 1),
        "boss_extra_range": (1, 1),
        "boss_zone": "MID",
        "trap_range": (1, 1),
        "chest_range": (1, 1),
        "shrine_prob": 0.65,
    },
    "hard": {
        "label": "Hard",
        "min_nodes": 6,
        "max_nodes": 8,
        "combat_range": (2, 3),
        "puzzle_range": (1, 2),
        "key_lock_prob": 0.85,
        "puzzle_dc_range": (14, 16),
        "enemy_pool": ["skirmisher", "brute"],
        "boss_archetype": "boss",
        "hp_mult": 1.2,
        "ac_offset": 1,
        "combat_extra_range": (1, 2),
        "boss_extra_range": (2, 2),
        "boss_zone": "FAR",
        "trap_range": (1, 2),
        "chest_range": (1, 2),
        "shrine_prob": 0.75,
    },
    "deadly": {
        "label": "Deadly",
        "min_nodes": 7,
        "max_nodes": 10,
        "combat_range": (3, 4),
        "puzzle_range": (2, 2),
        "key_lock_prob": 1.0,
        "puzzle_dc_range": (16, 18),
        "enemy_pool": ["skirmisher", "brute"],
        "boss_archetype": "boss",
        "hp_mult": 1.35,
        "ac_offset": 2,
        "combat_extra_range": (2, 2),
        "boss_extra_range": (2, 2),
        "boss_zone": "FAR",
        "trap_range": (2, 2),
        "chest_range": (2, 2),
        "shrine_prob": 0.8,
    },
}

_DIFFICULTY_ALIASES = {
    "easy": "easy",
    "low": "easy",
    "novice": "easy",
    "normal": "normal",
    "standard": "normal",
    "medium": "normal",
    "hard": "hard",
    "veteran": "hard",
    "challenging": "hard",
    "deadly": "deadly",
    "extreme": "deadly",
    "nightmare": "deadly",
}

_KEY_NAMES = [
    "Obsidian Seal",
    "Rusted Iron Key",
    "Runed Passkey",
    "Master Signet",
    "Wardbreaker Charm",
]

_SAFE_ROOMS = [
    ("Shadowed Entryway", "Cold stone echoes beneath worn archways. Dust hangs undisturbed in the pale light."),
    ("Shattered Watchpost", "Broken timber crates and rusted lanterns mark an abandoned outpost."),
    ("Moss-Choked Threshold", "Vines creep across weathered flagstones beside toppled lantern posts."),
    ("Collapsed Stairwell", "Crumbling stone steps spiral down from a cool drafty surface breach."),
    ("Silent Reliquary", "Faded carvings cover cracked alcoves where offerings once rested."),
    ("Vault Alcove", "A quiet side chamber tucked behind collapsed masonry offers brief shelter."),
    ("Dry Cistern", "Cracked flagstones ring an empty basin offering cover from patrol routes."),
    ("Scribe's Landing", "Toppled shelves and scattered parchment litter this overlooked corner."),
]

_PUZZLE_ROOMS = [
    ("Sealed Iron Gate", "Heavy wrought bars and a corroded mechanism block passage forward.", "A heavy counterweighted iron gate seals the archway."),
    ("Runed Obelisk", "Faint sigils pulse across an obsidian pillar in the center of the chamber.", "Arcane pressure plates guard the sealed corridor ahead."),
    ("Collapsing Span", "A narrow stone bridge spans a bottomless chasm of swirling mist.", "A rigged counterweight trap locks the bridge latch."),
    ("Whispering Relief", "Carved visages stare from a recessed door seam.", "An interlocking stone dial seals the warded threshold."),
    ("Flooded Sluiceway", "Dark water swirls around rusted floodgate chains and submerged stone.", "A jammed brass sluice wheel blocks drainage to the lower vault."),
    ("Searing Grate", "Heat radiates from red-hot lattice bars fused into the stonework.", "White-hot furnace vents seal the portcullis release lever."),
    ("Mirror Cloister", "Cracked silvered glass frames reflect distorted shafts of pale light.", "Misaligned prism pedestals keep the secret passage shuttered."),
    ("Pendulum Gallery", "Deep gouges arc across the flagstones beneath iron ceiling slots.", "A ticking wall clockwork drives sweeping blade pendulums across the exit."),
]

_COMBAT_ROOMS = [
    ("Ambush Corridor", "Splintered barricades line the narrow passage; movement stirs in the shadows."),
    ("Bloodstained Hall", "Scorched stone pillars cast jagged silhouettes across a littered floor."),
    ("Guard Chamber", "Weapons racks stand half-empty while hostile silhouettes close the distance."),
    ("Ritual Ante-Chamber", "Acrid incense curls around jagged braziers as sentries block the exit."),
    ("Barricaded Crossing", "Overturned carts form a jagged chokepoint guarded by alert hostiles."),
    ("Sunken Armory", "Rusted halberds lean against slick walls as defenders surge forward."),
]

_BOSS_ROOMS = [
    ("Inner Sanctum", "A vast vaulted chamber crowns the depths, radiating cold dread from its dais."),
    ("The Tyrant's Vault", "Broken trophies and cracked flagstones surround the master of these depths."),
    ("Ashen Throne Room", "Shattered columns encircle a raised stone dais scarred by old battles."),
    ("Cathedral of Bones", "Towering ribs of ancient stone arch high above a cold sacrificial altar."),
    ("The Crucible Core", "Molten braziers and iron chains ring a brutal proving pit in the rock."),
    ("Shattered Spire Base", "Fractured obelisks channel grim energy across the deepest chamber floor."),
]


def normalize_difficulty(difficulty: Optional[str]) -> str:
    """Normalizes any difficulty label/alias to easy|normal|hard|deadly."""
    if not difficulty:
        return "normal"
    return _DIFFICULTY_ALIASES.get(str(difficulty).lower().strip(), "normal")


def get_difficulty_profile(difficulty: Optional[str]) -> Dict[str, Any]:
    """Returns a copy of the numeric difficulty profile."""
    key = normalize_difficulty(difficulty)
    return dict(DIFFICULTY_PROFILES[key])


class DungeonGenerator:
    """
    Pure-Python generator & formal solvability verifier for point-crawl quests.
    Guarantees bidirectional connectivity and valid key-before-lock progression.
    """

    @staticmethod
    def generate(
        quest_id: str,
        quest_name: str = "Forgotten Delve",
        description: str = "Venture into the depths and defeat what lurks within.",
        difficulty: str = "normal",
        enemy_tags: Optional[List[str]] = None,
        num_nodes: Optional[int] = None,
        seed: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Procedurally generates a randomized, bidirectional, difficulty-scaled quest map
        and verifies playability before returning.
        """
        diff_key = normalize_difficulty(difficulty)
        profile = DIFFICULTY_PROFILES[diff_key]
        tags = [t for t in (enemy_tags or ["goblin"]) if t] or ["goblin"]

        base_rng = random.Random(seed)
        for attempt in range(4):
            rng = random.Random(base_rng.randint(0, 10_000_000))
            quest_data = DungeonGenerator._build_candidate(
                quest_id=quest_id,
                quest_name=quest_name,
                description=description,
                diff_key=diff_key,
                profile=profile,
                tags=tags,
                num_nodes=num_nodes,
                rng=rng,
            )
            errors = DungeonGenerator.verify_playability(quest_data, require_bidirectional=True)
            if not errors:
                return quest_data

        # Deterministic safe minimal fallback (guaranteed valid)
        fallback = DungeonGenerator._build_safe_fallback(quest_id, quest_name, description, diff_key, profile, tags)
        return fallback

    @staticmethod
    def _build_candidate(
        quest_id: str,
        quest_name: str,
        description: str,
        diff_key: str,
        profile: Dict[str, Any],
        tags: List[str],
        num_nodes: Optional[int],
        rng: random.Random,
    ) -> Dict[str, Any]:
        if num_nodes is not None:
            total_nodes = max(profile["min_nodes"], min(10, int(num_nodes)))
        else:
            total_nodes = rng.randint(profile["min_nodes"], profile["max_nodes"])
        total_nodes = max(3, total_nodes)

        node_ids = [f"node_{i:02d}" for i in range(1, total_nodes + 1)]
        edges: Dict[str, List[str]] = {nid: [] for nid in node_ids}

        def link(a: str, b: str):
            if a == b:
                return
            if b not in edges[a]:
                edges[a].append(b)
            if a not in edges[b]:
                edges[b].append(a)

        # Build main spine from entrance (node_01) to deepest boss room
        if total_nodes <= 3:
            spine_len = total_nodes
        else:
            branch_budget = max(1, total_nodes // 3)
            spine_len = max(3, total_nodes - branch_budget)

        spine_ids = node_ids[:spine_len]
        branch_ids = node_ids[spine_len:]
        entrance_id = spine_ids[0]
        boss_id = spine_ids[-1]

        for i in range(len(spine_ids) - 1):
            link(spine_ids[i], spine_ids[i + 1])

        # Attach side branches onto non-boss rooms (prefers early/interior rooms so keys stay reachable)
        attach_pool = list(spine_ids[:-1])
        for bid in branch_ids:
            parent = rng.choice(attach_pool)
            link(parent, bid)
            # Deeper difficulties can extend a branch or add a non-boss loop
            if len(branch_ids) >= 2 and rng.random() < 0.45:
                attach_pool.append(bid)

        # Optional loop shortcut between interior/branch nodes (never bypassing boss lock cleanly later)
        interior_non_boss = [nid for nid in node_ids if nid not in (entrance_id, boss_id)]
        if len(interior_non_boss) >= 3 and rng.random() < 0.4:
            a, b = rng.sample(interior_non_boss, 2)
            if b not in edges[a]:
                link(a, b)

        # Assign room event types
        roles: Dict[str, str] = {entrance_id: "safe", boss_id: "boss"}
        remaining = [nid for nid in node_ids if nid not in roles]
        rng.shuffle(remaining)

        c_min, c_max = profile["combat_range"]
        p_min, p_max = profile["puzzle_range"]
        num_combats = min(len(remaining), rng.randint(c_min, c_max))
        for _ in range(num_combats):
            roles[remaining.pop()] = "combat"

        num_puzzles = min(len(remaining), rng.randint(p_min, p_max))
        for _ in range(num_puzzles):
            roles[remaining.pop()] = "puzzle"

        for nid in remaining:
            roles[nid] = "safe"

        # Assemble skeleton node payloads (guaranteeing unique room names)
        nodes: Dict[str, Dict[str, Any]] = {}
        used_names: Set[str] = set()
        dc_lo, dc_hi = profile["puzzle_dc_range"]

        def pick_unique_name(base_name: str) -> str:
            if base_name not in used_names:
                used_names.add(base_name)
                return base_name
            wing_idx = 2
            while f"{base_name} {wing_idx}" in used_names:
                wing_idx += 1
            unique = f"{base_name} {wing_idx}"
            used_names.add(unique)
            return unique

        for idx, nid in enumerate(node_ids):
            etype = roles[nid]
            tag = tags[idx % len(tags)]
            node_payload: Dict[str, Any] = {
                "node_id": nid,
                "connected_to": list(edges[nid]),
                "event_type": etype,
                "visited": False,
                "cleared": (etype == "safe"),
                "grants_item": None,
                "required_item": None,
                "enemy_tag": None,
            }

            if etype == "safe":
                if nid == entrance_id:
                    r_name, r_desc = rng.choice(_SAFE_ROOMS[:4])
                else:
                    pool = [r for r in _SAFE_ROOMS if r[0] not in used_names] or _SAFE_ROOMS
                    r_name, r_desc = rng.choice(pool)
                r_name = pick_unique_name(r_name)
                node_payload["name"] = r_name
                node_payload["base_description"] = r_desc
                node_payload["lore_fragment"] = f"{r_name} bears subtle signs of past expeditions into {quest_name}."
            elif etype == "puzzle":
                pool = [r for r in _PUZZLE_ROOMS if r[0] not in used_names] or _PUZZLE_ROOMS
                r_name, r_desc, obstacle = rng.choice(pool)
                r_name = pick_unique_name(r_name)
                node_payload["name"] = r_name
                node_payload["base_description"] = r_desc
                node_payload["puzzle_obstacle"] = obstacle
                node_payload["puzzle_base_dc"] = rng.randint(dc_lo, dc_hi)
                node_payload["lore_fragment"] = f"Ancient markings in {r_name} hint at how {quest_name}'s defenses were built."
            elif etype == "combat":
                pool = [r for r in _COMBAT_ROOMS if r[0] not in used_names] or _COMBAT_ROOMS
                r_name, r_desc = rng.choice(pool)
                r_name = pick_unique_name(r_name)
                arch = rng.choice(profile["enemy_pool"])
                display_tag = tag.replace("_", " ").title()
                primary_name = f"{display_tag} Raider" if arch != "brute" else f"{display_tag} Brute"
                ex_lo, ex_hi = profile["combat_extra_range"]
                extra_count = 2 if (arch == "brute" and ex_hi >= 2) else rng.randint(ex_lo, ex_hi)
                extra_list = DungeonGenerator._build_extra_enemies(
                    tag=tag,
                    display_tag=display_tag,
                    count=extra_count,
                    diff_mult=profile["hp_mult"],
                    ac_offset=profile["ac_offset"],
                    existing_name=primary_name,
                    zones=["NEAR", "MID"] if extra_count <= 1 else ["NEAR", "MID", "FAR"],
                )
                primary_zone = "MID" if (extra_count > 0 and diff_key in ("hard", "deadly")) else "NEAR"
                node_payload["name"] = r_name
                node_payload["base_description"] = r_desc
                node_payload["enemy_tag"] = tag
                node_payload["enemy_archetype"] = arch
                node_payload["enemy_name"] = primary_name
                node_payload["enemy_attack_flavor"] = "Fierce Weapon Strike"
                node_payload["starting_zone"] = primary_zone
                node_payload["extra_enemies"] = extra_list
                node_payload["difficulty_mult"] = profile["hp_mult"]
                node_payload["ac_offset"] = profile["ac_offset"]
                node_payload["lore_fragment"] = f"The {node_payload['enemy_name']} patrols {r_name}, guarding deeper chambers."
            else:  # boss
                r_name, r_desc = rng.choice(_BOSS_ROOMS)
                r_name = pick_unique_name(r_name)
                display_tag = tag.replace("_", " ").title()
                boss_name = f"{display_tag} Overlord"
                ex_lo, ex_hi = profile["boss_extra_range"]
                extra_count = rng.randint(ex_lo, ex_hi)
                extra_list = DungeonGenerator._build_extra_enemies(
                    tag=tag,
                    display_tag=display_tag,
                    count=extra_count,
                    diff_mult=profile["hp_mult"],
                    ac_offset=profile["ac_offset"],
                    existing_name=boss_name,
                    zones=["NEAR", "MID"],
                )
                node_payload["name"] = r_name
                node_payload["base_description"] = r_desc
                node_payload["enemy_tag"] = tag
                node_payload["enemy_archetype"] = profile["boss_archetype"]
                node_payload["enemy_name"] = boss_name
                node_payload["enemy_attack_flavor"] = "Devastating Boss Cleave"
                node_payload["starting_zone"] = profile["boss_zone"]
                node_payload["extra_enemies"] = extra_list
                node_payload["difficulty_mult"] = profile["hp_mult"]
                node_payload["ac_offset"] = profile["ac_offset"]
                node_payload["lore_fragment"] = f"{r_name} marks the heart of {quest_name}."

            nodes[nid] = node_payload

        # Optional Key-Lock pair: lock boss_id ONLY if another reachable node can hold the key cleanly
        if total_nodes >= 4 and rng.random() < profile["key_lock_prob"]:
            key_name = rng.choice(_KEY_NAMES)
            # Find all nodes reachable WITHOUT traversing into boss_id
            reachable_before_boss = DungeonGenerator._reachable_without(nodes, entrance_id, blocked_ids={boss_id})
            candidates = [nid for nid in reachable_before_boss if nid not in (entrance_id, boss_id)]
            if not candidates and entrance_id in reachable_before_boss:
                candidates = [entrance_id]
            if candidates:
                # Prefer side branches or safe/puzzle nodes for rewarding exploration
                preferred = [nid for nid in candidates if nid in branch_ids or nodes[nid]["event_type"] in ("safe", "puzzle")]
                key_holder = rng.choice(preferred or candidates)
                nodes[boss_id]["required_item"] = key_name
                nodes[key_holder]["grants_item"] = key_name

        # Populate risk-vs-reward Traps, Locked Chests, and Blessing Shrines (pure Python)
        non_entrance = [nid for nid in node_ids if nid != entrance_id]
        interior_safe_or_combat = [nid for nid in non_entrance if nid != boss_id] or non_entrance

        t_lo, t_hi = profile.get("trap_range", (0, 1))
        trap_pool = list(interior_safe_or_combat)
        rng.shuffle(trap_pool)
        num_traps = min(len(trap_pool), rng.randint(t_lo, t_hi))
        for nid in trap_pool[:num_traps]:
            nodes[nid]["trap"] = build_trap(diff_key, rng=rng)

        c_lo, c_hi = profile.get("chest_range", (1, 1))
        chest_pool = list(interior_safe_or_combat)
        rng.shuffle(chest_pool)
        num_chests = min(len(chest_pool), rng.randint(c_lo, c_hi))
        chest_hosts: Set[str] = set()
        for nid in chest_pool[:num_chests]:
            nodes[nid].setdefault("interactables", []).append(build_chest(diff_key, rng=rng))
            chest_hosts.add(nid)

        if rng.random() < float(profile.get("shrine_prob", 0.6)):
            shrine_pool = [nid for nid in interior_safe_or_combat if nid not in chest_hosts] or interior_safe_or_combat
            if shrine_pool:
                shrine_nid = rng.choice(shrine_pool)
                nodes[shrine_nid].setdefault("interactables", []).append(build_shrine(diff_key, rng=rng))

        return {
            "quest_id": quest_id,
            "name": quest_name,
            "description": description,
            "difficulty": diff_key,
            "difficulty_mult": profile["hp_mult"],
            "ac_offset": profile["ac_offset"],
            "entrance_node": entrance_id,
            "nodes": nodes,
        }

    @staticmethod
    def _build_extra_enemies(
        tag: str,
        display_tag: str,
        count: int,
        diff_mult: float,
        ac_offset: int,
        existing_name: str,
        zones: List[str],
    ) -> List[Dict[str, Any]]:
        """Generates deterministic minion/escort entries with distinct names and tactical zones."""
        extras: List[Dict[str, Any]] = []
        used = {existing_name.lower()}
        roles = ["Scout", "Skirmisher", "Flanker", "Guard"]
        for i in range(max(0, count)):
            suffix = roles[i % len(roles)]
            candidate = f"{display_tag} {suffix} {i + 1}" if count > 1 else f"{display_tag} {suffix}"
            if candidate.lower() in used:
                candidate = f"{display_tag} Minion {i + 1}"
            used.add(candidate.lower())
            extras.append({
                "enemy_tag": tag,
                "enemy_archetype": "minion",
                "enemy_name": candidate,
                "enemy_attack_flavor": "Quick Flanking Strike",
                "starting_zone": zones[i % len(zones)],
                "difficulty_mult": diff_mult,
                "ac_offset": ac_offset,
            })
        return extras

    @staticmethod
    def _reachable_without(
        nodes: Dict[str, Dict[str, Any]],
        entrance_id: str,
        blocked_ids: Set[str],
    ) -> List[str]:
        if entrance_id not in nodes or entrance_id in blocked_ids:
            return []
        seen: Set[str] = set()
        order: List[str] = []
        queue = deque([entrance_id])
        while queue:
            cur = queue.popleft()
            if cur in seen or cur in blocked_ids:
                continue
            seen.add(cur)
            order.append(cur)
            for nxt in nodes.get(cur, {}).get("connected_to", []):
                if nxt in nodes and nxt not in seen and nxt not in blocked_ids:
                    queue.append(nxt)
        return order

    @staticmethod
    def _build_safe_fallback(
        quest_id: str,
        quest_name: str,
        description: str,
        diff_key: str,
        profile: Dict[str, Any],
        tags: List[str],
    ) -> Dict[str, Any]:
        tag = tags[0]
        display_tag = tag.replace("_", " ").title()
        return {
            "quest_id": quest_id,
            "name": quest_name,
            "description": description,
            "difficulty": diff_key,
            "difficulty_mult": profile["hp_mult"],
            "ac_offset": profile["ac_offset"],
            "entrance_node": "node_01",
            "nodes": {
                "node_01": {
                    "node_id": "node_01",
                    "name": "Shadowed Entryway",
                    "base_description": "Cold stone echoes beneath worn archways.",
                    "connected_to": ["node_02"],
                    "event_type": "safe",
                    "visited": False,
                    "cleared": True,
                    "grants_item": None,
                    "required_item": None,
                    "enemy_tag": None,
                    "lore_fragment": f"Traces of recent intruders mark the threshold of {quest_name}.",
                },
                "node_02": {
                    "node_id": "node_02",
                    "name": "Ambush Corridor",
                    "base_description": "Broken barricades flank a dim tunnel.",
                    "connected_to": ["node_01", "node_03"],
                    "event_type": "combat",
                    "visited": False,
                    "cleared": False,
                    "grants_item": None,
                    "required_item": None,
                    "enemy_tag": tag,
                    "enemy_archetype": profile["enemy_pool"][0],
                    "enemy_name": f"{display_tag} Scout",
                    "enemy_attack_flavor": "Sudden Ambush Strike",
                    "starting_zone": "MID",
                    "extra_enemies": [],
                    "difficulty_mult": profile["hp_mult"],
                    "ac_offset": profile["ac_offset"],
                    "lore_fragment": f"The {display_tag} Scout guarded this passage.",
                },
                "node_03": {
                    "node_id": "node_03",
                    "name": "Inner Sanctum",
                    "base_description": "A vaulted stone sanctum looms ahead.",
                    "connected_to": ["node_02"],
                    "event_type": "boss",
                    "visited": False,
                    "cleared": False,
                    "grants_item": None,
                    "required_item": None,
                    "enemy_tag": tag,
                    "enemy_archetype": profile["boss_archetype"],
                    "enemy_name": f"{display_tag} Overlord",
                    "enemy_attack_flavor": "Crushing Cleave",
                    "starting_zone": profile["boss_zone"],
                    "extra_enemies": [],
                    "difficulty_mult": profile["hp_mult"],
                    "ac_offset": profile["ac_offset"],
                    "lore_fragment": f"Victory in {quest_name} ends the threat here.",
                },
            },
        }

    @staticmethod
    def verify_playability(
        quest_data: dict,
        require_bidirectional: bool = True,
        valid_bestiary_tags: Optional[Set[str]] = None,
        require_uncleared_combats: bool = True,
    ) -> List[str]:
        """
        Formally verifies schema integrity, bidirectional navigation, enemy validity,
        and iterative key-lock solvability from entrance_node.
        Returns a list of error strings (empty list == 100% playable).
        """
        errors: List[str] = []
        if not isinstance(quest_data, dict):
            return ["quest_data must be a dict"]

        nodes = quest_data.get("nodes")
        entrance = quest_data.get("entrance_node", "")
        if "entrance_node" not in quest_data:
            errors.append("Missing 'entrance_node' key")
        if not isinstance(nodes, dict) or not nodes:
            errors.append("Missing or empty 'nodes' dict")
            return errors

        node_ids = set(nodes.keys())
        if entrance not in node_ids:
            errors.append(f"entrance_node '{entrance}' not found in nodes")
        elif nodes[entrance].get("required_item"):
            errors.append(f"entrance_node '{entrance}' must not have required_item")

        valid_archetypes = set(EnemyFactory.get_valid_archetypes())
        norm_tags = {str(t).lower().strip() for t in valid_bestiary_tags} if valid_bestiary_tags else None
        has_combat_or_boss = False
        has_boss = False
        seen_names: Set[str] = set()

        for nid, node in nodes.items():
            prefix = f"Node '{nid}'"
            if not isinstance(node, dict):
                errors.append(f"{prefix}: node payload must be a dict")
                continue

            for field in ("name", "base_description", "connected_to", "event_type"):
                if field not in node:
                    errors.append(f"{prefix}: missing required field '{field}'")

            rname = str(node.get("name", "")).strip()
            if rname:
                key_name = rname.lower()
                if key_name in seen_names:
                    errors.append(f"{prefix}: duplicate room name '{rname}'")
                seen_names.add(key_name)

            etype = node.get("event_type", "")
            if etype not in ("safe", "combat", "boss", "puzzle"):
                errors.append(f"{prefix}: invalid event_type '{etype}'")
            if etype in ("combat", "boss"):
                has_combat_or_boss = True
            if etype == "boss":
                has_boss = True

            if etype in ("combat", "boss"):
                if require_uncleared_combats and node.get("cleared") is True:
                    errors.append(f"{prefix}: combat/boss node must not start pre-cleared")
                arch = node.get("enemy_archetype")
                if arch and arch not in valid_archetypes:
                    errors.append(f"{prefix}: invalid enemy_archetype '{arch}'")
                if not node.get("enemy_tag") and not node.get("enemy_name"):
                    errors.append(f"{prefix}: missing both enemy_tag and enemy_name")
                etag = node.get("enemy_tag")
                if norm_tags is not None and etag and str(etag).lower().strip() not in norm_tags:
                    errors.append(f"{prefix}: unknown bestiary enemy_tag '{etag}'")
                szone = node.get("starting_zone")
                if szone is not None and str(szone).upper() not in ("NEAR", "MID", "FAR"):
                    errors.append(f"{prefix}: invalid starting_zone '{szone}'")
                extra_enemies = node.get("extra_enemies")
                if extra_enemies is not None:
                    if not isinstance(extra_enemies, list):
                        errors.append(f"{prefix}: 'extra_enemies' must be a list")
                    else:
                        encounter_names = {str(node.get("enemy_name", "")).strip().lower()}
                        for e_idx, extra in enumerate(extra_enemies):
                            if not isinstance(extra, dict):
                                errors.append(f"{prefix}: extra_enemies[{e_idx}] must be a dict")
                                continue
                            ex_arch = extra.get("enemy_archetype")
                            if ex_arch and ex_arch not in valid_archetypes:
                                errors.append(f"{prefix}: invalid extra enemy_archetype '{ex_arch}'")
                            ex_zone = extra.get("starting_zone")
                            if ex_zone is not None and str(ex_zone).upper() not in ("NEAR", "MID", "FAR"):
                                errors.append(f"{prefix}: invalid extra starting_zone '{ex_zone}'")
                            if not extra.get("enemy_tag") and not extra.get("enemy_name"):
                                errors.append(f"{prefix}: extra_enemies[{e_idx}] missing enemy_tag and enemy_name")
                            ex_tag = extra.get("enemy_tag")
                            if norm_tags is not None and ex_tag and str(ex_tag).lower().strip() not in norm_tags:
                                errors.append(f"{prefix}: extra_enemies[{e_idx}] unknown bestiary enemy_tag '{ex_tag}'")
                            ex_name = str(extra.get("enemy_name", "")).strip().lower()
                            if ex_name and ex_name in encounter_names:
                                errors.append(f"{prefix}: duplicate enemy name '{extra.get('enemy_name')}' in encounter")
                            if ex_name:
                                encounter_names.add(ex_name)

            if etype == "puzzle":
                obs = str(node.get("puzzle_obstacle") or "").strip()
                if not obs:
                    errors.append(f"{prefix}: puzzle node missing non-empty 'puzzle_obstacle'")
                dc = node.get("puzzle_base_dc")
                if dc is None or isinstance(dc, bool) or not isinstance(dc, int) or dc < 5 or dc > 20:
                    errors.append(f"{prefix}: puzzle_base_dc '{dc}' out of bounds [5..20]")

            trap = node.get("trap")
            if trap is not None:
                if not isinstance(trap, dict):
                    errors.append(f"{prefix}: 'trap' must be a dict")
                else:
                    s_stat = str(trap.get("save_stat", "PHYS")).upper()
                    s_dc = trap.get("save_dc", 12)
                    d_dc = trap.get("detect_dc", 12)
                    arm_dc = trap.get("disarm_dc", 12)
                    dmg_expr = str(trap.get("damage_dice", "1d6+1") or "")
                    if s_stat not in ("PHYS", "MENT", "SOC"):
                        errors.append(f"{prefix}: invalid trap save_stat '{s_stat}'")
                    for dc_lbl, dc_val in (("save_dc", s_dc), ("detect_dc", d_dc), ("disarm_dc", arm_dc)):
                        if isinstance(dc_val, bool) or not isinstance(dc_val, int) or dc_val < 5 or dc_val > 25:
                            errors.append(f"{prefix}: trap {dc_lbl} '{dc_val}' out of bounds [5..25]")
                    try:
                        from src.logic.dice_roller import roll as _roll_dice
                        r_chk = _roll_dice(dmg_expr)
                        if not dmg_expr.strip() or not isinstance(r_chk.get("total"), int):
                            errors.append(f"{prefix}: invalid trap damage_dice '{dmg_expr}'")
                    except Exception:
                        errors.append(f"{prefix}: invalid trap damage_dice '{dmg_expr}'")

            interactables = node.get("interactables")
            if interactables is not None:
                if not isinstance(interactables, list):
                    errors.append(f"{prefix}: 'interactables' must be a list")
                else:
                    for o_idx, obj in enumerate(interactables):
                        if not isinstance(obj, dict):
                            errors.append(f"{prefix}: interactables[{o_idx}] must be a dict")
                            continue
                        okind = obj.get("kind")
                        if okind not in ("chest", "shrine"):
                            errors.append(f"{prefix}: invalid interactable kind '{okind}'")
                        elif okind == "chest":
                            for dc_lbl in ("lock_dc", "force_dc"):
                                c_dc = obj.get(dc_lbl, 12)
                                if isinstance(c_dc, bool) or not isinstance(c_dc, int) or c_dc < 5 or c_dc > 25:
                                    errors.append(f"{prefix}: chest {dc_lbl} '{c_dc}' out of bounds [5..25]")
                        elif okind == "shrine":
                            sh_dc = obj.get("dc", 10)
                            if isinstance(sh_dc, bool) or not isinstance(sh_dc, int) or sh_dc < 5 or sh_dc > 20:
                                errors.append(f"{prefix}: shrine dc '{sh_dc}' out of bounds [5..20]")
                            if not isinstance(obj.get("buffs", {}), dict):
                                errors.append(f"{prefix}: shrine buffs must be a dict")

            connected = node.get("connected_to", [])
            if not isinstance(connected, list):
                errors.append(f"{prefix}: 'connected_to' must be a list")
            else:
                for ref in connected:
                    if ref == nid:
                        errors.append(f"{prefix}: self-loop detected")
                    elif ref not in node_ids:
                        errors.append(f"{prefix}: dangling reference '{ref}'")
                    elif require_bidirectional:
                        reverse_edges = nodes.get(ref, {}).get("connected_to", [])
                        if nid not in reverse_edges:
                            errors.append(f"{prefix} -> '{ref}' is one-way (missing reverse edge)")

        if not has_combat_or_boss:
            errors.append("Quest must have at least one combat or boss node")
        if not has_boss:
            errors.append("Quest must have at least one boss node")

        # Inventory-aware iterative fixed-point BFS solvability simulation
        if entrance in node_ids and not any("dangling" in e or "must be a dict" in e for e in errors):
            keys: Set[str] = set()
            visited_reachable: Set[str] = set()

            progress = True
            while progress:
                progress = False
                # Re-traverse unlocked frontier each time a new key is collected
                queue = deque([entrance])
                local_seen: Set[str] = set()
                while queue:
                    cur = queue.popleft()
                    if cur in local_seen:
                        continue
                    cur_node = nodes[cur]
                    req = cur_node.get("required_item")
                    if req and req not in keys:
                        continue
                    local_seen.add(cur)
                    if cur not in visited_reachable:
                        visited_reachable.add(cur)
                        progress = True
                    granted = cur_node.get("grants_item")
                    if granted and granted not in keys:
                        keys.add(granted)
                        progress = True
                    for nxt in cur_node.get("connected_to", []):
                        if nxt in node_ids and nxt not in local_seen:
                            queue.append(nxt)

            unsolvable = sorted(node_ids - visited_reachable)
            if unsolvable:
                errors.append(
                    f"Unsolvable/unreachable nodes under key-lock rules: {unsolvable}"
                )

        return errors
