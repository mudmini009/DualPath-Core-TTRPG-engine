from typing import List
from src.models.character import Character, Stat, Condition

def render_dashboard(party: List[Character], enemies: List[Character]):
    print("\n" + "─"*56)
    # Find the active player for Dashboard display (assuming 1 player for now)
    player = next((p for p in party if p.condition not in [Condition.DEAD, Condition.UNCONSCIOUS]), party[0])
    
    stats = f"PHYS:{player.stats.get(Stat.PHYS, 0)} MENT:{player.stats.get(Stat.MENT, 0)} SOC:{player.stats.get(Stat.SOC, 0)}"
    inventory = " | ".join(player.inventory)
    print(f"⚡ {player.name.upper()} | HP: {player.hp}/{player.max_hp} | Zone: {player.zone.name} | Cond: {player.condition.name}")
    print(f"   📊 Stats: {stats}")
    if getattr(player, "abilities", None):
        ab_str = " | ".join(f"{a.name} ({a.current_uses}/{a.max_uses})" for a in player.abilities)
        print(f"   ✨ Abilities: [{ab_str}]")
    print(f"   🎒 Bag:   [{inventory}]")
    print("─"*56)
    print("TARGETS:")
    for e in enemies:
        if e.condition not in [Condition.DEAD]:
            role_low = (e.role or "").lower()
            if role_low == "boss":
                status_icon = "👑"
            elif role_low in ("monster", "minion", "skirmisher", "brute", "enemy", "villain"):
                status_icon = "👹"
            else:
                status_icon = "👽"
            health_status = e.get_health_status()
            cond_tag = e.condition.name if e.condition != Condition.NORMAL else ""
            id_label = f"[{e.id}]"
            print(f"   {status_icon} {id_label:<5} {e.name:<24} {health_status:<10} [{e.zone.name}] {cond_tag}".rstrip())
    print("─"*56)
