from typing import List, Dict, Any, Optional
import re
import sys
import os
sys.path.append(os.getcwd())
from src.models.character import Character, Stat, Condition

class TOONConverter:
    """
    Converts Game State objects into TOON (Token-Oriented Object Notation) strings.
    Ref: Thesis Section 3.3.1 - Reduces token usage by ~40% vs JSON.
    Standard: key[N]{columns}: followed by CSV-style rows.
    """
    
    @staticmethod
    def _clean_field(val: Any) -> str:
        """Sanitizes field values so ANSI escapes, newlines, commas, and pipes never corrupt TOON rows."""
        stripped = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", str(val or ""))
        return stripped.replace("\r", " ").replace("\n", " ").replace(",", ";").replace("|", "/").strip()

    @staticmethod
    def convert(players: List[Character], enemies: List[Character], global_state: Dict[str, Any] = None) -> str:
        toon_output = []
        clean = TOONConverter._clean_field

        # --- 0. CONVERT GLOBAL STATE ---
        # TOON Format: world{day,hour,phase,turn,combat}:
        if global_state:
            time_data = global_state.get("time", {})
            header = "world{day,hour,phase,turn,combat}:"
            line = f"  {time_data.get('day', 1)},{time_data.get('hour', 8)},{clean(time_data.get('phase', 'Morning'))},{global_state.get('turn_counter', 0)},{global_state.get('is_in_combat', True)}"
            toon_output.extend([header, line, ""])
        # TOON Format: players[N]{id,name,role,hp,zone,phys,ment,soc,gold,title,abilities,items}:
        if players:
            header = f"players[{len(players)}]{{id,name,role,hp,zone,phys,ment,soc,gold,title,abilities,items}}:"
            toon_output.append(header)

            for p in players:
                clean_inv = [clean(it) for it in (p.inventory or [])]
                items = f"[{'|'.join(clean_inv)}]" if clean_inv else "[]"

                # Stats: Force sign formatting (+3, -1)
                phys = f"{p.stats.get(Stat.PHYS, 0):+d}"
                ment = f"{p.stats.get(Stat.MENT, 0):+d}"
                soc = f"{p.stats.get(Stat.SOC, 0):+d}"
                gold_str = f"{max(0, int(getattr(p, 'gold', 0)))}g"

                clean_name = clean(p.name)
                clean_role = clean(p.role)
                clean_title = clean(p.title) if p.title else "None"

                abs_list = [f"{clean(a.name)}({a.current_uses}/{a.max_uses})" for a in p.abilities]
                abilities_str = f"[{'|'.join(abs_list)}]" if abs_list else "[]"

                line = f"  {p.id},{clean_name},{clean_role},{p.hp}/{p.max_hp},{p.zone.name},{phys},{ment},{soc},{gold_str},{clean_title},{abilities_str},{items}"
                toon_output.append(line)

            toon_output.append("")  # Spacer

        # --- 2. CONVERT ENEMIES ---
        # TOON Format: enemies[N]{id,name,hp,zone,condition}:
        if enemies:
            header = f"enemies[{len(enemies)}]{{id,name,hp,zone,condition}}:"
            toon_output.append(header)

            active_pairs = []
            for e in enemies:
                clean_name = clean(e.name).replace(":", "")
                line = f"  {e.id},{clean_name},{e.hp}/{e.max_hp}({e.get_health_status()}),{e.zone.name},{e.condition.name}"
                toon_output.append(line)
                if e.condition not in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED):
                    active_pairs.append(f"{e.id}:{clean_name}")

            if active_pairs:
                toon_output.append(f"valid_enemy_ids: {'|'.join(active_pairs)}")

            tele_notes = []
            enraged_ids = []
            for e in enemies:
                if e.condition in (Condition.DEAD, Condition.UNCONSCIOUS, Condition.PACIFIED):
                    continue
                is_enr = int((getattr(e, "temp_buffs", None) or {}).get("enraged", 0)) > 0
                if is_enr:
                    enraged_ids.append(f"{e.id}:{clean(e.name)}")
                tele = getattr(e, "telegraph", None)
                if isinstance(tele, dict) and tele.get("move_name"):
                    tele_notes.append(
                        f"{e.id}:{clean(e.name)}|move:{clean(tele.get('move_name'))}"
                        f"|zone:{clean(tele.get('target_zone', e.zone.name))}"
                        f"|save:{clean(tele.get('save_stat', 'PHYS'))}"
                        f"|enraged:{str(is_enr).lower()}"
                    )
            if tele_notes:
                toon_output.append("boss_telegraph: " + " ; ".join(tele_notes))
            elif enraged_ids:
                toon_output.append("enraged_bosses: " + "|".join(enraged_ids))

        if players:
            def_ids = [
                p.id for p in players
                if int((getattr(p, "temp_buffs", None) or {}).get("defend_ac_bonus", 0)) > 0
            ]
            if def_ids:
                toon_output.append("defending_heroes: " + "|".join(def_ids))

        return "\n".join(toon_output)

    @staticmethod
    def convert_room(
        node: Dict[str, Any],
        quest_data: Optional[Dict[str, Any]] = None,
        include_exits: bool = True,
    ) -> str:
        """
        Converts an exploration room node dict into compact TOON format.
        Resolves exit node IDs to display names so the DM never sees raw node_XX IDs.
        """
        if not isinstance(node, dict):
            return ""
        clean = lambda s: str(s or "").replace(",", ";").replace("|", "/").replace("\n", " ").strip()
        name = clean(node.get("name", "Unknown Room"))
        etype = clean(node.get("event_type", "safe"))
        cleared = bool(node.get("cleared", False))
        desc = str(node.get("base_description", "") or "").replace("\n", " ").strip()

        if include_exits:
            connected = node.get("connected_to", []) or []
            exit_names = []
            for nid in connected:
                if quest_data:
                    n = quest_data.get("nodes", {}).get(nid)
                    exit_names.append(clean(n.get("name", nid) if n else nid))
                else:
                    exit_names.append(clean(nid))
            exits_str = f"[{'|'.join(exit_names)}]" if exit_names else "[]"
            header = "room{name,type,cleared,exits}:"
            row = f"  {name},{etype},{cleared},{exits_str}"
        else:
            header = "room{name,type,cleared}:"
            row = f"  {name},{etype},{cleared}"

        lines = [header, row]
        if desc:
            lines.append(f"scene: {desc}")
        obj_tags = []
        trap = node.get("trap")
        if isinstance(trap, dict) and trap.get("detected") and not trap.get("disarmed") and not trap.get("triggered"):
            obj_tags.append(f"trap:{clean(trap.get('name', 'Trap'))}")
        for obj in (node.get("interactables") or []):
            if not isinstance(obj, dict):
                continue
            kind = obj.get("kind", "")
            if kind == "chest" and not obj.get("opened") and not obj.get("broken"):
                obj_tags.append(f"chest:{clean(obj.get('name', 'Chest'))}")
            elif kind == "shrine" and not obj.get("used"):
                obj_tags.append(f"shrine:{clean(obj.get('name', 'Shrine'))}")
        if obj_tags:
            lines.append(f"objects: [{'|'.join(obj_tags)}]")
        return "\n".join(lines)

    @staticmethod
    def convert_merchant_context(
        player: Character,
        event_type: str,
        item_name: str = "",
        global_state: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Compact TOON snapshot for Hub Quartermaster voice flavor (zero prices leaked)."""
        from src.logic.world_flags import format_world_flags_toon

        clean = TOONConverter._clean_field
        header = "hero{name,role,lvl,gold,hp}:"
        row = f"  {clean(player.name)},{clean(player.role)},{getattr(player, 'level', 1)},{getattr(player, 'gold', 0)},{player.hp}/{player.max_hp}"
        clean_item = clean(item_name)
        wire_event = "cannot_afford" if str(event_type or "").strip().lower() == "broke" else clean(event_type)
        event_line = f"shop_event: {wire_event}" + (f"|item:{clean_item}" if clean_item else "")
        lines = [header, row, event_line]
        wf_toon = format_world_flags_toon(global_state, limit=3)
        if wf_toon:
            lines.append(wf_toon)
        return "\n".join(lines)

    @staticmethod
    def convert_npc_context(
        player: Character,
        npc_spec: Dict[str, Any],
        global_state: Optional[Dict[str, Any]] = None,
        active_chapter: Optional[Dict[str, Any]] = None,
    ) -> str:
        """Compact TOON snapshot for Hub NPC dialogue grounded in campaign progress & hero stats."""
        from src.logic.world_flags import format_world_flags_toon

        clean = TOONConverter._clean_field
        lines = [
            "hero{name,role,lvl,gold,hp,ac,atk,mag,title}:",
            (
                f"  {clean(player.name)},{clean(player.role)},{getattr(player, 'level', 1)},"
                f"{getattr(player, 'gold', 0)},{player.hp}/{player.max_hp},{player.ac},"
                f"+{getattr(player, 'attack_bonus', 0)},+{getattr(player, 'spell_bonus', 0)},"
                f"{clean(getattr(player, 'title', '') or 'Initiate')}"
            ),
            "npc{id,name,role}:",
            f"  {clean(npc_spec.get('id', 'npc'))},{clean(npc_spec.get('name', 'Guild NPC'))},{clean(npc_spec.get('role', 'Ally'))}",
        ]
        if isinstance(global_state, dict):
            arc = global_state.get("campaign_arc") or {}
            stage = int(arc.get("current_stage", 0))
            completed = bool(arc.get("completed", False))
            ch_name = clean(active_chapter.get("name", "None")) if isinstance(active_chapter, dict) else "Completed"
            lines.append("campaign{arc,stage,total,active_quest,completed}:")
            lines.append(f"  {clean(arc.get('arc_name', 'The Shattered Signet Conspiracy'))},{min(stage + 1, 3)},3,{ch_name},{completed}")
            done_stages = [clean(s) for s in (arc.get("completed_stages") or []) if s]
            if done_stages:
                lines.append(f"completed_chapters: [{'|'.join(done_stages)}]")
            wf_toon = format_world_flags_toon(global_state, limit=6)
            if wf_toon:
                lines.append(wf_toon)
        return "\n".join(lines)

    @staticmethod
    def decode(toon_string: str) -> Dict[str, Any]:
        """
        Parses a 1-line TOON output string back into a Python dictionary.
        Expected format: key:value|key2:value2
        Handles basic arrays (e.g. action_order:[MOVE,ATTACK])
        """
        result: Dict[str, Any] = {}
        if not toon_string or not isinstance(toon_string, str):
            return result
            
        # Clean up Markdown artifacts if LLM accidentally wrapped it
        toon_string = toon_string.replace('```text', '').replace('```', '').strip()

        # Use strictly the first non-empty TOON line so multi-line LLM replies never overwrite/corrupt keys
        non_empty_lines = [ln.strip() for ln in toon_string.splitlines() if ln.strip()]
        if non_empty_lines:
            toon_line = next((ln for ln in non_empty_lines if ':' in ln), non_empty_lines[0])
        else:
            toon_line = ""

        # Split by the primary delimiter |
        pairs = toon_line.split('|')
        
        for pair in pairs:
            if ':' not in pair:
                continue
                
            key, val = pair.split(':', 1)
            key = key.strip().strip('"').strip("'").lower()
            val = val.strip().strip('"').strip("'")
            
            # Handle Nulls
            if val.lower() == 'null' or val == '':
                result[key] = None
                continue
                
            # Handle Booleans
            if val.lower() == 'true':
                result[key] = True
                continue
            if val.lower() == 'false':
                result[key] = False
                continue
                
            # Handle Integers including negative values (ASCII digits only — rejects Unicode superscripts like '²')
            if (val.isascii() and val.isdigit()) or (
                val.startswith("-") and len(val) > 1 and val[1:].isascii() and val[1:].isdigit()
            ):
                result[key] = int(val)
                continue
                
            # Handle Arrays (e.g. action_order:[MOVE,ATTACK] or [MOVE, ATTACK])
            if val.startswith('[') and val.endswith(']'):
                # remove brackets
                inner = val[1:-1].strip()
                if not inner:
                    result[key] = []
                else:
                    # split by comma, strip spaces and quotes from elements
                    arr = [item.strip().strip('"').strip("'") for item in inner.split(',')]
                    result[key] = arr
                continue
                
            # String fallback
            result[key] = val
            
        return result

if __name__ == "__main__":
    # Internal Test
    from src.models.character import Character, Stat, Condition, Zone, Condition
    p1 = Character("p1", "Valen", "Fighter", 20, 20, 16, {Stat.PHYS: 3, Stat.MENT: 0, Stat.SOC: 1}, inventory=["Sword"])
    print("--- TOON OUTPUT PREVIEW ---")
    print(TOONConverter.convert([p1], []))
