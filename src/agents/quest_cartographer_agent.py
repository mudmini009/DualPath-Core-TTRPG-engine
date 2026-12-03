"""
QuestCartographerAgent — Full-split Skeleton-and-Flesh dungeon map generator.

Architecture:
  1. PYTHON (DungeonGenerator) builds the entire topology, branching corridors,
     bidirectional edges, difficulty scaling, enemy archetypes, puzzle DCs, and
     key-lock dependencies (verified via inventory-aware fixed-point BFS).
  2. LLM (Cartographer) ONLY skins narrative "Flesh" fields (room names, flavor
     descriptions, lore fragments, puzzle prose, enemy display names/attacks).
  3. PYTHON verifies final playability before returning.
"""
import json
import os
import re
from typing import Dict, Any, List, Optional
from collections import deque
from src.agents.base import BaseLLMProvider
from src.logic.dungeon_generator import DungeonGenerator
from src.logic.enemy_factory import EnemyFactory
from src.models.toon_converter import TOONConverter

_FALLBACK_PATH = os.path.join("data", "quests", "_fallback_template.json")
_FLESH_FIELDS = (
    "name",
    "base_description",
    "lore_fragment",
    "puzzle_obstacle",
    "enemy_name",
    "enemy_attack_flavor",
)


class QuestCartographerAgent(BaseLLMProvider):

    def generate_quest_map(
        self,
        quest_summary: Dict[str, Any],
        world_lore: str,
        bestiary_tags: List[str],
        sample_quest_path: str = "data/quests/sample_dungeon.json",
    ) -> Dict[str, Any]:
        """
        Generates a complete, mathematically verified quest map:
          1. Python Skeleton via DungeonGenerator.generate()
          2. Optional LLM Flesh skinning (strictly prose fields on locked node IDs)
          3. Final Python playability verification gate
        """
        quest_id = quest_summary.get("quest_id", "generated_quest")
        quest_name = quest_summary.get("name", "Unknown Quest")
        quest_desc = quest_summary.get("description", "")
        difficulty = quest_summary.get("difficulty", "normal")
        enemy_tags = quest_summary.get("enemy_tags") or (bestiary_tags[:2] if bestiary_tags else ["goblin"])
        num_nodes = quest_summary.get("num_nodes")

        # Step 1: Pure-Python verified skeleton
        quest_data = DungeonGenerator.generate(
            quest_id=quest_id,
            quest_name=quest_name,
            description=quest_desc,
            difficulty=difficulty,
            enemy_tags=enemy_tags,
            num_nodes=num_nodes,
        )

        # Step 2: Narrative flesh only (LLM has zero access to topology, locks, or math)
        self._skin_with_llm(quest_data, quest_summary, world_lore)

        # Step 3: Final Python playability guardrail
        errors = DungeonGenerator.verify_playability(quest_data, require_bidirectional=True)
        if errors:
            quest_data = DungeonGenerator.generate(
                quest_id=quest_id,
                quest_name=quest_name,
                description=quest_desc,
                difficulty=difficulty,
                enemy_tags=enemy_tags,
                num_nodes=num_nodes,
            )

        return quest_data

    def _skin_with_llm(
        self,
        quest_data: Dict[str, Any],
        quest_summary: Dict[str, Any],
        world_lore: str,
    ) -> None:
        """Asks the LLM to write atmospheric room names, descriptions, and enemy flavor only."""
        outline_lines = []
        for nid, node in quest_data.get("nodes", {}).items():
            etype = node.get("event_type", "safe")
            extras = []
            if node.get("required_item"):
                extras.append(f"locked_by={node['required_item']}")
            if node.get("grants_item"):
                extras.append(f"holds_item={node['grants_item']}")
            if etype in ("combat", "boss"):
                extras.append(f"enemy_archetype={node.get('enemy_archetype', 'skirmisher')}")
                extras.append(f"enemy_tag={node.get('enemy_tag', 'goblin')}")
                if node.get("extra_enemies"):
                    extras.append(f"minions={len(node['extra_enemies'])}")
            if etype == "puzzle":
                extras.append(f"puzzle_dc={node.get('puzzle_base_dc', 14)}")
            if isinstance(node.get("trap"), dict):
                extras.append(f"trap={node['trap'].get('name', 'Trap')}")
            for obj in (node.get("interactables") or []):
                if isinstance(obj, dict):
                    extras.append(f"{obj.get('kind', 'object')}={obj.get('name', 'Object')}")
            info = ", ".join(extras) if extras else "exploration"
            outline_lines.append(f"- {nid} ({etype}): {info}")

        prompt = f"""You are a TTRPG narrative designer skinning a pre-built dungeon layout.
Do NOT change rooms, exits, event types, keys, or stats — ONLY write vivid story text matching the world lore.

QUEST: {quest_summary.get('name', 'Quest')} — {quest_summary.get('description', '')}
DIFFICULTY: {quest_data.get('difficulty', 'normal').upper()}

WORLD LORE:
{world_lore[:1500]}

FIXED DUNGEON NODES (skin every node ID below):
{chr(10).join(outline_lines)}

OUTPUT FORMAT (STRICT TOON — 1 LINE PER NODE, NO CODE BLOCKS):
For every node_id, output:
node:<node_id>|name:<Room Name>|base_description:<2 sentences>|lore_fragment:<1-2 sentences>|puzzle_obstacle:<obstacle text or null>|enemy_name:<themed name or null>|enemy_attack_flavor:<attack text or null>|trap_name:<themed trap name or null>|obj_name:<themed chest/shrine name or null>
Note: Replace commas inside field values with semicolons so delimiters stay clean.
"""
        try:
            response = self.model.generate_content(prompt)
            raw = response.text.strip()
            lines = [line.strip() for line in raw.split("\n") if line.strip() and not line.startswith("```")]
            nodes = quest_data.get("nodes", {})
            used_obj_names: set = set()

            for line in lines:
                clean_line = re.sub(r"^[-*•\s]+", "", line)
                if not clean_line.lower().startswith("node:"):
                    continue
                if not clean_line.startswith("node:"):
                    clean_line = "node:" + clean_line[5:]
                parsed = TOONConverter.decode(clean_line)
                nid = str(parsed.get("node", "")).strip()
                if nid not in nodes:
                    continue
                target_node = nodes[nid]
                etype = target_node.get("event_type", "safe")

                for field in _FLESH_FIELDS:
                    val = parsed.get(field)
                    if not isinstance(val, str) or not val.strip():
                        continue
                    if field == "name":
                        candidate = val.strip()
                        existing_names = {
                            str(n.get("name", "")).lower()
                            for k, n in nodes.items()
                            if k != nid
                        }
                        if candidate.lower() in existing_names:
                            continue
                        target_node[field] = candidate
                        continue
                    if field == "puzzle_obstacle" and etype != "puzzle":
                        continue
                    if field in ("enemy_name", "enemy_attack_flavor") and etype not in ("combat", "boss"):
                        continue
                    if field == "enemy_name":
                        extra_names = {
                            str(ex.get("enemy_name", "")).strip().lower()
                            for ex in (target_node.get("extra_enemies") or [])
                            if isinstance(ex, dict)
                        }
                        if val.strip().lower() in extra_names:
                            continue
                    target_node[field] = val.strip()

                # Optional narrative skinning for trap / chest / shrine object names (zero math touched)
                trap_skin = parsed.get("trap_name")
                if isinstance(trap_skin, str) and trap_skin.strip() and isinstance(target_node.get("trap"), dict):
                    target_node["trap"]["name"] = trap_skin.strip()
                obj_skin = parsed.get("obj_name")
                if isinstance(obj_skin, str) and obj_skin.strip():
                    skin_clean = obj_skin.strip()
                    if skin_clean.lower() not in used_obj_names:
                        for obj in (target_node.get("interactables") or []):
                            if isinstance(obj, dict) and obj.get("kind") in ("chest", "shrine"):
                                obj["name"] = skin_clean
                                used_obj_names.add(skin_clean.lower())
                                break
        except Exception:
            # Default Python flesh already populated on skeleton; keep playable dungeon seamlessly
            pass

    @staticmethod
    def _validate_quest_schema(quest_data: dict, bestiary_tags: List[str]) -> List[str]:
        """
        Validates the generated quest JSON against the expected schema.
        Returns a list of error strings. Empty list = valid.
        """
        errors = []
        valid_archetypes = EnemyFactory.get_valid_archetypes()

        # Top-level keys
        if "entrance_node" not in quest_data:
            errors.append("Missing 'entrance_node' key")
        if "nodes" not in quest_data or not isinstance(quest_data.get("nodes"), dict):
            errors.append("Missing or invalid 'nodes' dict")
            return errors  # Can't continue without nodes

        nodes = quest_data["nodes"]
        node_ids = set(nodes.keys())

        # Entrance check
        entrance = quest_data.get("entrance_node", "")
        if entrance not in node_ids:
            errors.append(f"entrance_node '{entrance}' not found in nodes")

        has_combat = False
        has_boss = False

        for nid, node in nodes.items():
            prefix = f"Node '{nid}'"

            # Required fields
            for field in ("name", "base_description", "connected_to", "event_type"):
                if field not in node:
                    errors.append(f"{prefix}: missing required field '{field}'")

            # connected_to validation
            connected = node.get("connected_to", [])
            if not isinstance(connected, list):
                errors.append(f"{prefix}: 'connected_to' must be a list")
            else:
                for ref in connected:
                    if ref not in node_ids:
                        errors.append(f"{prefix}: connected_to references non-existent node '{ref}'")

            # event_type validation
            event_type = node.get("event_type", "")
            if event_type not in ("safe", "combat", "boss", "puzzle"):
                errors.append(f"{prefix}: invalid event_type '{event_type}'")
            if event_type == "combat":
                has_combat = True
            if event_type == "boss":
                has_boss = True

            # enemy fields validation (combat/boss)
            if event_type in ("combat", "boss"):
                # enemy_archetype validation (new schema)
                archetype = node.get("enemy_archetype")
                if archetype and archetype not in valid_archetypes:
                    errors.append(f"{prefix}: enemy_archetype '{archetype}' not in {valid_archetypes}")
                # enemy_tag validation (fallback compatibility)
                tag = node.get("enemy_tag")
                if not tag and not node.get("enemy_name"):
                    errors.append(f"{prefix}: combat/boss node missing both enemy_tag and enemy_name")

            # puzzle fields validation
            if event_type == "puzzle":
                if not node.get("puzzle_obstacle"):
                    node["puzzle_obstacle"] = "An obstacle blocks your path."
                if not node.get("puzzle_base_dc"):
                    node["puzzle_base_dc"] = 14

            # Ensure defaults
            if "visited" not in node:
                node["visited"] = False
            if "cleared" not in node:
                node["cleared"] = event_type == "safe"
            if "node_id" not in node:
                node["node_id"] = nid
            # Default new optional fields
            if "grants_item" not in node:
                node["grants_item"] = None
            if "required_item" not in node:
                node["required_item"] = None

        if not has_combat and not has_boss:
            errors.append("Quest must have at least one combat or boss node")

        # Graph connectivity check (BFS from entrance)
        if entrance in node_ids and not errors:
            visited = set()
            queue = deque([entrance])
            while queue:
                current = queue.popleft()
                if current in visited:
                    continue
                visited.add(current)
                current_node = nodes.get(current, {})
                for neighbor in current_node.get("connected_to", []):
                    if neighbor not in visited and neighbor in node_ids:
                        queue.append(neighbor)
            unreachable = node_ids - visited
            if unreachable:
                errors.append(f"Unreachable nodes from entrance: {unreachable}")
            else:
                # Key-lock solvability check (catches keys locked behind their own doors)
                playability_errors = DungeonGenerator.verify_playability(
                    quest_data, require_bidirectional=False
                )
                for pe in playability_errors:
                    if "Unsolvable" in pe or "required_item" in pe:
                        errors.append(pe)

        return errors

    @staticmethod
    def _load_fallback(quest_id, quest_name, quest_desc, enemy_tags) -> dict:
        """Loads the fallback template and patches it with the quest metadata."""
        try:
            with open(_FALLBACK_PATH, "r", encoding="utf-8") as f:
                fallback = json.load(f)
            fallback["quest_id"] = quest_id
            fallback["name"] = quest_name
            fallback["description"] = quest_desc
            # Patch enemy tags into combat/boss nodes
            for node in fallback.get("nodes", {}).values():
                if node.get("event_type") in ("combat", "boss") and enemy_tags:
                    node["enemy_tag"] = enemy_tags[0]
            return fallback
        except Exception:
            # Absolute last resort: return a minimal valid quest inline
            tag = enemy_tags[0] if enemy_tags else "goblin"
            return {
                "quest_id": quest_id,
                "name": quest_name,
                "description": quest_desc,
                "entrance_node": "node_01",
                "nodes": {
                    "node_01": {
                        "node_id": "node_01", "name": "Entrance",
                        "base_description": "A dark passage stretches before you.",
                        "connected_to": ["node_02"], "event_type": "safe",
                        "visited": False, "cleared": True, "enemy_tag": None,
                        "lore_fragment": "The air is stale and cold."
                    },
                    "node_02": {
                        "node_id": "node_02", "name": "The Enemy's Lair",
                        "base_description": "Enemies lurk in the shadows ahead.",
                        "connected_to": ["node_01"], "event_type": "boss",
                        "visited": False, "cleared": False, "enemy_tag": tag,
                        "lore_fragment": "This place has been claimed by something dangerous."
                    },
                }
            }
