import json
import math
import os
import sys
import tempfile
sys.path.append(os.getcwd()) # Ensure root is in path for standalone execution
from typing import Tuple, List, Dict, Any, Deque, Optional
from collections import deque
from src.models.character import Character, Stat, Zone, Condition, Ability, RechargeType

class DataManager:
    """
    Service to handle data loading and persistence for the AI Dungeon Master.
    Responsibility: Read JSON, Convert Types (Strings -> Enums), Return Objects.
    """
    _log_buffer: List[str] = []

    @staticmethod
    def _default_global_state() -> Dict[str, Any]:
        return {
            "time": {"day": 1, "hour": 8, "phase": "Morning"},
            "turn_counter": 0,
            "is_in_combat": False,
            "current_phase": "HUB",
            "current_quest_id": None,
            "current_node_id": None,
            "prologue_summary": "",
            "purchased_upgrades": [],
            "inspiration_hub_awarded": False,
            "inspiration_combat_awarded": False,
            "reputation": 0,
            "world_flags": [],
            "campaign_arc": {
                "arc_id": "shattered_signet",
                "arc_name": "The Shattered Signet Conspiracy",
                "current_stage": 0,
                "completed_stages": [],
                "completed": False,
                "npc_met": [],
            },
        }

    def __init__(self, data_path: str = "data/active/campaign_active.json"):
        self.data_path = data_path
        data_dir = os.path.dirname(data_path)
        self.log_path = os.path.join(data_dir, "campaign_log.txt") if data_dir else "campaign_log.txt"

    def load_game(self, settings: Optional[Dict[str, Any]] = None) -> Tuple[List[Character], List[Character], Deque[str], Deque[str], Dict[str, Any]]:
        """
        Loads the game state from the JSON file.
        Returns: (party_list, enemies_list, combat_memory_deque, story_memory_deque, global_state)
        """
        if not settings:
            settings = self.load_settings()
        max_combat = settings.get("memory", {}).get("max_combat_events", 10)
        max_story = settings.get("memory", {}).get("max_story_events", 5)

        if not os.path.exists(self.data_path):
            print(f"❌ Error: Data file not found at {self.data_path}")
            return [], [], deque(maxlen=max_combat), deque(maxlen=max_story), self._default_global_state()

        try:
            with open(self.data_path, 'r') as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("Save payload must be a JSON object")

            party_data = data.get("party") or []
            enemy_data = data.get("enemies") or []
            combat_data = data.get("combat_memory") or data.get("event_memory") or []
            story_data = data.get("story_memory") or []

            party = [self._create_char(c) for c in party_data if isinstance(c, dict)]
            enemies = [self._create_char(c) for c in enemy_data if isinstance(c, dict)]

            # Using deque automatically handles the rolling sliding window of max N events.
            combat_memory = deque(combat_data, maxlen=max_combat)
            story_memory = deque(story_data, maxlen=max_story)

            # Global State Migration (Safe Default if old save or null field)
            raw_global = data.get("global_state")
            global_state = raw_global if isinstance(raw_global, dict) else self._default_global_state()
            if not isinstance(global_state.get("time"), dict):
                global_state["time"] = {"day": 1, "hour": 8, "phase": "Morning"}
            # Exploration state migration: inject missing keys so old saves
            # don't crash. Old saves had is_in_combat=True, so they drop into
            # COMBAT phase — preserving all previous test behavior.
            if not global_state.get("current_phase"):
                global_state["current_phase"] = "COMBAT" if global_state.get("is_in_combat", True) else "HUB"
            if "current_quest_id" not in global_state:
                global_state["current_quest_id"] = None
            if "current_node_id" not in global_state:
                global_state["current_node_id"] = None
            if global_state.get("prologue_summary") is None or "prologue_summary" not in global_state:
                pinned = ""
                for entry in story_memory:
                    text = str(entry)
                    if text.startswith("[PROLOGUE] "):
                        pinned = text[len("[PROLOGUE] "):].strip()
                        break
                global_state["prologue_summary"] = pinned
            if not isinstance(global_state.get("purchased_upgrades"), list):
                global_state["purchased_upgrades"] = []
            global_state.setdefault("inspiration_hub_awarded", False)
            global_state.setdefault("inspiration_combat_awarded", False)
            from src.logic.world_flags import ensure_world_state
            ensure_world_state(global_state)
            if not isinstance(global_state.get("campaign_arc"), dict):
                global_state["campaign_arc"] = dict(self._default_global_state()["campaign_arc"])
            else:
                arc_def = self._default_global_state()["campaign_arc"]
                for k, v in arc_def.items():
                    global_state["campaign_arc"].setdefault(k, list(v) if isinstance(v, list) else v)

            return party, enemies, combat_memory, story_memory, global_state

        except Exception as e:
            print(f"❌ Error loading game data: {e}")
            return [], [], deque(maxlen=max_combat), deque(maxlen=max_story), self._default_global_state()
            
    @staticmethod
    def _atomic_write_text(filepath: str, payload: str) -> None:
        """Atomically writes text to `filepath` via temp file + `os.replace()`."""
        target_dir = os.path.dirname(os.path.abspath(filepath)) or "."
        os.makedirs(target_dir, exist_ok=True)
        tmp_path = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=target_dir, prefix=".tmp_", suffix=".json", delete=False
            ) as tmp:
                tmp_path = tmp.name
                tmp.write(payload)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp_path, filepath)
            tmp_path = None
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def save_game(self, party: List[Character], enemies: List[Character], combat_memory: Optional[Deque[str]] = None, story_memory: Optional[Deque[str]] = None, global_state: Optional[Dict[str, Any]] = None, clear_quest_states: bool = False):
        """
        Saves the current game state atomically via temp file + os.replace() and flushes logs.
        NOTE: Preserves quest_states unless clear_quest_states=True (e.g. New Game).
        """
        existing_quest_states = {}
        if not clear_quest_states:
            try:
                if os.path.exists(self.data_path):
                    with open(self.data_path, 'r') as f:
                        existing = json.load(f)
                    existing_quest_states = existing.get("quest_states", {})
            except Exception:
                pass

        data = {
            "party": [p.to_dict() for p in party],
            "enemies": [e.to_dict() for e in enemies],
            "combat_memory": list(combat_memory) if combat_memory else [],
            "story_memory": list(story_memory) if story_memory else [],
            "global_state": global_state if global_state else {
                "time": {"day": 1, "hour": 8, "phase": "Morning"},
                "turn_counter": 0,
                "is_in_combat": False
            },
            "quest_states": existing_quest_states,
        }

        try:
            payload = json.dumps(data, indent=4)
            self._atomic_write_text(self.data_path, payload)

            # Atomic Sync: Flush log text alongside JSON state to the save's sibling log path
            DataManager.flush_log(log_path=self.log_path)
        except Exception as e:
            print(f"\u274c Error saving game data: {e}")

    def save_quest_state(self, quest_id: str, quest_data: dict) -> None:
        """
        Template-vs-Instance Pattern: Saves live quest progress (visited/cleared flags)
        into the campaign save file, leaving the master template in data/quests/ untouched.
        """
        try:
            with open(self.data_path, 'r') as f:
                data = json.load(f)
            if "quest_states" not in data:
                data["quest_states"] = {}
            data["quest_states"][quest_id] = quest_data
            payload = json.dumps(data, indent=4)
            self._atomic_write_text(self.data_path, payload)
        except Exception as e:
            print(f"\u274c Error saving quest state: {e}")

    def load_quest_state(self, quest_id: str) -> dict:
        """
        Loads saved quest progress for a specific quest from the campaign save file.
        Returns None if no saved state exists (e.g., New Game = fresh template).
        """
        try:
            with open(self.data_path, 'r') as f:
                data = json.load(f)
            return data.get("quest_states", {}).get(quest_id, None)
        except Exception:
            return None

    def delete_quest_state(self, quest_id: str) -> None:
        """
        Removes the saved quest state for a specific quest from the campaign save file.
        This forces the engine to reload the clean quest template when starting fresh.
        """
        try:
            if not os.path.exists(self.data_path):
                return
            with open(self.data_path, 'r') as f:
                data = json.load(f)
            if "quest_states" in data and quest_id in data["quest_states"]:
                del data["quest_states"][quest_id]
                payload = json.dumps(data, indent=4)
                self._atomic_write_text(self.data_path, payload)
        except Exception as e:
            print(f"⚠️ Error deleting quest state '{quest_id}': {e}")


    @staticmethod
    def append_to_log(text: str, log_path: str = "data/active/campaign_log.txt"):
        """Buffers a single line of narrative history to be atomically written during the next save."""
        DataManager._log_buffer.append(text)

    @staticmethod
    def append_phase_header(phase: str, label: str = "", log_path: str = "data/active/campaign_log.txt"):
        """
        Appends a visual phase separator to the log for readability.
        Called when the game transitions between phases (HUB → EXPLORATION → COMBAT).
        """
        separators = {
            "HUB":         f"\n{'═'*50}\n  🏠 HUB — {label or 'Adventurers Guild'}\n{'═'*50}",
            "EXPLORATION":  f"\n{'─'*50}\n  🗺️  EXPLORATION — {label or 'Dungeon'}\n{'─'*50}",
            "COMBAT":       f"\n{'─'*50}\n  ⚔️  COMBAT — {label or 'Encounter'}\n{'─'*50}",
            "PUZZLE":       f"\n{'─'*50}\n  🧩 PUZZLE — {label or 'Obstacle'}\n{'─'*50}",
        }
        header = separators.get(phase.upper(), f"\n{'─'*50}\n  [{phase}] {label}\n{'─'*50}")
        DataManager._log_buffer.append(header)

    @staticmethod
    def flush_log(log_path: str = "data/active/campaign_log.txt"):
        """Atomically appends buffered logs to disk and forces OS sync to prevent parity desync."""
        if not DataManager._log_buffer:
            return
        try:
            os.makedirs(os.path.dirname(os.path.abspath(log_path)) or ".", exist_ok=True)
            with open(log_path, 'a', encoding="utf-8") as f:
                for text in DataManager._log_buffer:
                    f.write(text + "\n")
                f.flush()
                os.fsync(f.fileno())
            DataManager._log_buffer.clear()
        except Exception as e:
            print(f"   ⚠️ Warning: Could not write to campaign log: {e}")

    @staticmethod
    def clear_log(log_path: str = "data/active/campaign_log.txt"):
        """Erases the continuous campaign log when starting a New Game/Resetting."""
        DataManager._log_buffer.clear()
        try:
            os.makedirs(os.path.dirname(os.path.abspath(log_path)) or ".", exist_ok=True)
            with open(log_path, 'w', encoding="utf-8") as f:
                f.write("")
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            pass

    @staticmethod
    def load_settings(filepath: str = "data/config/settings.json") -> Dict[str, Any]:
        """Loads configuration from JSON. If missing, clones from backup or uses defaults."""
        backup_path = "data/config/settings_backup.json"
        defaults = {
            "memory": {"max_combat_events": 25, "max_story_events": 30},
            "engine": {"debug_mode": False, "default_dc": 10, "fuzzy_match_cutoff": 0.4, "cinematic_print": True},
            "exploration": {
                "quest_board_size": 5,
                "default_puzzle_dc": 14,
                "auto_generate_quests": True,
                "max_quest_gen_retries": 2,
                "smart_exploration_router": True,
                "pre_combat_encounter": True,
            },
            "llm": {"arbiter_model": "gemini-2.5-flash-lite", "narrator_model": "gemini-2.5-flash-lite", "arbiter_temperature": 0.3, "narrator_temperature": 0.7}
        }
        
        # 1. Self-Healing: If settings.json is missing, try to clone from backup
        if not os.path.exists(filepath):
            if os.path.exists(backup_path):
                print(f"🔧 Settings missing. Cloning from {backup_path}...")
                try:
                    import shutil
                    shutil.copy2(backup_path, filepath)
                except Exception as e:
                    print(f"⚠️ Warning: Could not clone settings backup: {e}")
            else:
                # Absolute fallback: Create from hardcoded defaults
                print(f"🔨 No settings and no backup found. Regenerating defaults...")
                try:
                    with open(filepath, 'w') as f:
                        json.dump(defaults, f, indent=4)
                except Exception as e:
                    print(f"⚠️ Warning: Could not create default settings: {e}")

        # 2. Load the file
        settings = {}
        try:
            with open(filepath, 'r') as f:
                user_settings = json.load(f)
            
            # Merge defaults with user settings to ensure missing keys stay valid
            for category, options in defaults.items():
                settings[category] = options.copy()
                if category in user_settings and isinstance(user_settings[category], dict):
                    settings[category].update(user_settings[category])
            for category, value in user_settings.items():
                if category not in settings:
                    settings[category] = value
                    
        except Exception as e:
            print(f"⚠️ Error reading {filepath}: {e}. Using defaults.")
            settings = defaults
            
        return settings

    @staticmethod
    def build_story_context(
        story_memory: Optional[Deque[str]] = None,
        global_state: Optional[Dict[str, Any]] = None,
        recent_limit: int = 15,
    ) -> str:
        """
        Formats pinned campaign origin + recent non-duplicate episodic beats
        into a compact, clean string for LLM prompts.
        """
        sections = []
        pinned = ""
        if isinstance(global_state, dict):
            pinned = str(global_state.get("prologue_summary", "") or "").strip()

        beats = []
        if story_memory:
            for item in list(story_memory):
                text = str(item).strip()
                if not text:
                    continue
                if text.startswith("[PROLOGUE] "):
                    if not pinned:
                        pinned = text[len("[PROLOGUE] "):].strip()
                    continue
                beats.append(text)

        if pinned:
            sections.append(f"CAMPAIGN ORIGIN (PROLOGUE):\n{pinned}")
        if beats:
            trimmed = beats[-recent_limit:] if recent_limit > 0 else beats
            sections.append("RECENT STORY HISTORY:\n" + "\n".join(f"- {b}" for b in trimmed))
        return "\n\n".join(sections)

    @staticmethod
    def format_lore_and_clues(
        world_lore: str = "",
        active_clues: Optional[List[str]] = None,
        lore_char_limit: int = 1500,
    ) -> str:
        """
        Formats static world lore (with generous limit so settings aren't truncated)
        alongside active dungeon clues discovered by the player.
        """
        sections = []
        clean_lore = (world_lore or "").strip()
        if clean_lore:
            trimmed_lore = clean_lore[:lore_char_limit] if lore_char_limit > 0 else clean_lore
            sections.append(f"WORLD LORE:\n{trimmed_lore}")
        if active_clues:
            clues_text = "\n".join(f"- {c}" for c in active_clues)
            sections.append(f"DISCOVERED DUNGEON CLUES (Current Quest):\n{clues_text}")
        return "\n\n".join(sections)

    @staticmethod
    def load_lore(filepath: str = "data/active/world_lore.txt") -> str:
        """Loads world building text for the LLM narrator."""
        try:
            with open(filepath, 'r') as f:
                return f.read().strip()
        except FileNotFoundError:
            return "A generic dark fantasy world filled with dangerous monsters."
        except Exception as e:
            print(f"   [DEBUG] Error loading lore from {filepath}: {e}")
            return "A generic dark fantasy world filled with dangerous monsters."

    @staticmethod
    def _safe_int(val: Any, default: int, lo: Optional[int] = None, hi: Optional[int] = None) -> int:
        """Coerces untrusted JSON numeric fields cleanly without throwing on bad types/Infs."""
        if val is None or isinstance(val, bool):
            return default
        if isinstance(val, float) and not math.isfinite(val):
            return default
        try:
            res = int(val)
        except (ValueError, TypeError, OverflowError):
            return default
        if lo is not None:
            res = max(lo, res)
        if hi is not None:
            res = min(hi, res)
        return res

    def _create_char(self, data: Dict[str, Any]) -> Character:
        """
        Helper to convert raw JSON dictionary into a strongly-typed Character object.
        CRITICAL: Converts 'stats' keys and 'zone' values to Enums.
        """
        raw_stats = data.get("stats") or {}
        if not isinstance(raw_stats, dict):
            raw_stats = {}
        converted_stats = {}

        for key, value in raw_stats.items():
            try:
                stat_enum = Stat[str(key).upper()]
                converted_stats[stat_enum] = self._safe_int(value, 0, lo=-20, hi=50)
            except (KeyError, TypeError, ValueError):
                print(f"⚠️ Warning: Invalid stat key '{key}' in character {data.get('name')}")

        raw_zone = str(data.get("zone") or "NEAR")
        try:
            zone_enum = Zone[raw_zone.upper()]
        except KeyError:
            zone_enum = Zone.NEAR

        raw_condition = str(data.get("condition") or "NORMAL").upper().strip()
        try:
            condition_enum = Condition[raw_condition]
        except KeyError:
            condition_enum = Condition.NORMAL

        raw_abilities = data.get("abilities") if isinstance(data.get("abilities"), list) else []
        parsed_abilities = []
        for a_data in raw_abilities:
            if not isinstance(a_data, dict):
                continue
            try:
                rt = RechargeType(a_data.get("recharge_type") or "short_rest")
            except ValueError:
                rt = RechargeType.SHORT_REST
            max_u = self._safe_int(a_data.get("max_uses"), 1, lo=0)
            cur_u = self._safe_int(a_data.get("current_uses"), max_u, lo=0)
            parsed_abilities.append(Ability(
                name=str(a_data.get("name") or "Unknown Ability"),
                recharge_type=rt,
                max_uses=max_u,
                current_uses=cur_u,
            ))

        raw_temp_buffs = data.get("temp_buffs") or {}
        temp_buffs: Dict[str, int] = {}
        if isinstance(raw_temp_buffs, dict):
            for k, v in raw_temp_buffs.items():
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    continue
                if isinstance(v, float) and not math.isfinite(v):
                    continue
                temp_buffs[str(k)] = int(v)

        raw_inv = data.get("inventory") if isinstance(data.get("inventory"), list) else []
        clean_inv = [x for x in raw_inv if isinstance(x, str) and x.strip()]

        raw_tele = data.get("telegraph")
        telegraph = dict(raw_tele) if isinstance(raw_tele, dict) and raw_tele.get("move_name") else None

        return Character(
            id=str(data.get("id") or "unknown"),
            name=str(data.get("name") or "Unknown"),
            role=str(data.get("role") or "Commoner"),
            hp=self._safe_int(data.get("hp"), 10, lo=0),
            max_hp=self._safe_int(data.get("max_hp"), 10, lo=1),
            ac=self._safe_int(data.get("ac"), 10, lo=1),
            stats=converted_stats,
            zone=zone_enum,
            inventory=clean_inv,
            condition=condition_enum,
            abilities=parsed_abilities,
            level=self._safe_int(data.get("level"), 1, lo=1),
            xp=self._safe_int(data.get("xp"), 0, lo=0),
            gold=self._safe_int(data.get("gold"), 0, lo=0),
            attack_bonus=self._safe_int(data.get("attack_bonus"), 0, lo=0),
            spell_bonus=self._safe_int(data.get("spell_bonus"), 0, lo=0),
            used_last_stand=bool(data.get("used_last_stand", False)),
            has_inspiration=bool(data.get("has_inspiration", False)),
            temp_buffs=temp_buffs,
            telegraph=telegraph,
            lore=str(data.get("lore") or ""),
            title=str(data.get("title") or ""),
            stat_justification=str(data.get("stat_justification") or ""),
        )

if __name__ == "__main__":
    # Test Block
    dm = DataManager()
    p, e, cm, sm, gs = dm.load_game()
    print(f"Loaded {len(p)} players and {len(e)} enemies. Memory events: {len(cm)}")
    print(f"Global State: {gs}")
    if p: print(f"Player 1: {p[0]}")
