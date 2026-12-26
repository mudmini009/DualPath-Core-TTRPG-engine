"""Shared zero-dependency ANSI + Unicode box-drawing TUI utilities.

Automatically enables rich 256/ANSI terminal colors on interactive TTYs (unless
NO_COLOR is set) and degrades cleanly to crisp plain-Unicode frames in piped
logs and automated test capture. All box alignment computes visible character
width (ignoring ANSI escapes and accounting for wide emoji variation).
"""
import os
import re
import sys
import textwrap
import unicodedata
from typing import Iterable, List, Optional

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
STANDARD_PANEL_WIDTH = 74


def _colors_enabled() -> bool:
    if os.getenv("NO_COLOR"):
        return False
    if os.getenv("FORCE_COLOR"):
        return True
    try:
        return sys.stdout.isatty()
    except Exception:
        return False


_STYLES = {
    "reset": "\x1b[0m",
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "italic": "\x1b[3m",
    "gold": "\x1b[38;5;220m",
    "amber": "\x1b[38;5;214m",
    "emerald": "\x1b[38;5;78m",
    "cyan": "\x1b[38;5;81m",
    "crimson": "\x1b[38;5;203m",
    "violet": "\x1b[38;5;141m",
    "slate": "\x1b[38;5;245m",
    "white": "\x1b[97m",
}


def c(text: str, *styles: str) -> str:
    """Applies ANSI styles when attached to an interactive TTY."""
    s = str(text)
    if not _colors_enabled() or not styles:
        return s
    prefix = "".join(_STYLES.get(st, "") for st in styles)
    return f"{prefix}{s}{_STYLES['reset']}" if prefix else s


def strip_ansi(text: str) -> str:
    return _ANSI_RE.sub("", text)


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch) or ord(ch) in (0xFE0E, 0xFE0F, 0x200D):
        return 0
    ea = unicodedata.east_asian_width(ch)
    if ea in ("W", "F"):
        return 2
    return 1


def visible_len(text: str) -> int:
    """Computes display column width after stripping ANSI SGR sequences."""
    plain = strip_ansi(text)
    total = 0
    for i, ch in enumerate(plain):
        w = _char_width(ch)
        if w == 1 and i + 1 < len(plain) and plain[i + 1] == "\ufe0f":
            w = 2
        total += w
    return total


def pad_right(text: str, width: int) -> str:
    pad_count = max(0, width - visible_len(text))
    return text + (" " * pad_count)


def truncate_visible(text: str, max_cols: int, ellipsis: str = "…") -> str:
    """Truncates plain text strictly by terminal display columns (handles wide emojis/CJK)."""
    plain = strip_ansi(str(text or ""))
    if max_cols <= 0:
        return ""
    if visible_len(plain) <= max_cols:
        return plain
    ell_w = visible_len(ellipsis)
    budget = max(0, max_cols - ell_w)
    out: List[str] = []
    used = 0
    i = 0
    n = len(plain)
    while i < n:
        ch = plain[i]
        w = _char_width(ch)
        cluster = ch
        if w == 1 and i + 1 < n and plain[i + 1] == "\ufe0f":
            w = 2
            cluster = ch + "\ufe0f"
            i += 1
        while i + 1 < n and _char_width(plain[i + 1]) == 0:
            i += 1
            cluster += plain[i]
        if used + w > budget:
            break
        out.append(cluster)
        used += w
        i += 1
    return "".join(out).rstrip() + ellipsis


def clear_status_line() -> None:
    if sys.stdout.isatty():
        print("\r\033[2K", end="", flush=True)
    else:
        print("\r" + " " * 74 + "\r", end="", flush=True)


def clear_screen() -> None:
    if sys.stdout.isatty():
        os.system("cls" if os.name == "nt" else "clear")


def _split_long_token(token: str, width: int) -> List[str]:
    """Splits a single token wider than `width` display columns safely."""
    parts: List[str] = []
    buf: List[str] = []
    used = 0
    i = 0
    n = len(token)
    while i < n:
        ch = token[i]
        w = _char_width(ch)
        cluster = ch
        if w == 1 and i + 1 < n and token[i + 1] == "\ufe0f":
            w = 2
            cluster = ch + "\ufe0f"
            i += 1
        while i + 1 < n and _char_width(token[i + 1]) == 0:
            i += 1
            cluster += token[i]
        if buf and used + w > width:
            parts.append("".join(buf))
            buf = [cluster]
            used = w
        else:
            buf.append(cluster)
            used += w
        i += 1
    if buf:
        parts.append("".join(buf))
    return parts or [""]


def wrap_lines(text: str, width: int = 66) -> List[str]:
    """Word-wraps multi-paragraph text strictly by terminal display column width."""
    cleaned = str(text or "").replace("\\n", "\n")
    out: List[str] = []
    max_w = max(4, int(width))
    for para in cleaned.splitlines():
        stripped = para.strip()
        if not stripped:
            if out and out[-1] != "":
                out.append("")
            continue
        words = stripped.split()
        cur = ""
        cur_w = 0
        for word in words:
            w_len = visible_len(word)
            if w_len > max_w:
                if cur:
                    out.append(cur)
                    cur, cur_w = "", 0
                chunks = _split_long_token(word, max_w)
                out.extend(chunks[:-1])
                cur = chunks[-1]
                cur_w = visible_len(cur)
            elif not cur:
                cur = word
                cur_w = w_len
            elif cur_w + 1 + w_len <= max_w:
                cur = f"{cur} {word}"
                cur_w += 1 + w_len
            else:
                out.append(cur)
                cur = word
                cur_w = w_len
        if cur:
            out.append(cur)
    return out or [""]


def hp_bar(current: int, maximum: int, width: int = 12) -> str:
    """Renders a color-coded Unicode HP bar."""
    if maximum <= 0:
        return "[" + c("?" * width, "slate") + "]"
    ratio = max(0.0, min(1.0, current / maximum))
    filled = int(round(ratio * width))
    empty = width - filled
    tone = "emerald" if ratio > 0.5 else ("amber" if ratio > 0.25 else "crimson")
    bar_fill = c("█" * filled, tone, "bold")
    bar_empty = c("░" * empty, "slate")
    return f"[{bar_fill}{bar_empty}]"


def diff_badge(difficulty: Optional[str]) -> str:
    diff = str(difficulty or "normal").strip().upper()
    tone_map = {
        "EASY": "emerald",
        "NORMAL": "cyan",
        "HARD": "amber",
        "DEADLY": "crimson",
    }
    return c(f"[{diff}]", tone_map.get(diff, "cyan"), "bold")


def zone_badge(zone_name: str) -> str:
    z = str(zone_name or "NEAR").upper()
    tone = {"NEAR": "crimson", "MID": "amber", "FAR": "cyan"}.get(z, "white")
    return c(f"[{z}]", tone, "bold")


def format_world_lore_lines(
    lore_text: str,
    width: int = 68,
    indent_body: str = "",
) -> List[str]:
    """Formats markdown/preset world lore into styled section headers and wrapped prose."""
    out: List[str] = []
    if not lore_text:
        return out

    body_w = max(20, width - len(indent_body))
    first_heading = True
    for raw_line in str(lore_text).splitlines():
        s = raw_line.strip()
        if not s:
            if out and out[-1] != "":
                out.append("")
            continue
        clean = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
        m_md = re.match(r"^#{1,6}\s+(.+)$", clean)
        is_colon_hdr = (
            not m_md
            and len(clean) <= 28
            and clean.endswith(":")
            and clean.count(":") == 1
        )
        if m_md or is_colon_hdr:
            heading = (m_md.group(1) if m_md else clean[:-1]).strip()
            if out and out[-1] != "" and not first_heading:
                out.append("")
            first_heading = False
            out.append(c(f"✦ {heading.upper()}", "gold", "bold"))
        else:
            first_heading = False
            for ln in wrap_lines(clean, width=body_w):
                out.append(f"{indent_body}{ln}")
    while out and out[-1] == "":
        out.pop()
    return out


def panel(
    title: str,
    lines: Iterable[str],
    width: int = STANDARD_PANEL_WIDTH,
    tone: str = "gold",
    subtitle: str = "",
) -> str:
    """Builds a framed Unicode box with accurate ANSI/emoji width alignment."""
    lines_list = list(lines)
    title_str = f" {title} " if title else ""
    sub_str = f" ({subtitle}) " if subtitle else ""
    header_label = title_str + sub_str
    inner = max(
        width,
        max((visible_len(l) for l in lines_list), default=0) + 4,
        visible_len(header_label) + 4,
    )
    top_fill = max(2, inner - visible_len(header_label) - 1)
    top = c("╭─", tone) + c(title_str, tone, "bold") + c(sub_str, "slate") + c("─" * top_fill + "╮", tone)
    bottom = c("╰" + "─" * inner + "╯", tone)

    body_lines: List[str] = []
    for raw in lines_list:
        if raw == "---":
            body_lines.append(c("├" + "─" * inner + "┤", tone))
            continue
        padded = pad_right("  " + raw, inner)
        body_lines.append(c("│", tone) + padded + c("│", tone))

    return "\n".join([top, *body_lines, bottom])


def dm_speech(text: str, label: str = "DUNGEON MASTER", width: int = STANDARD_PANEL_WIDTH + 2) -> None:
    """Renders DM prose cleanly word-wrapped inside an atmospheric story quote block."""
    lbl_clean = str(label or "DUNGEON MASTER").strip()
    if lbl_clean and ord(lbl_clean[0]) > 127:
        top_prefix = f"  ╔═ {lbl_clean} "
    else:
        top_prefix = f"  ╔═ 🎭 {lbl_clean} "
    clean_text = re.sub(r"\*\*([^*]+)\*\*", r"\1", str(text or ""))
    clean_text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", clean_text)
    outer_w = max(width, visible_len(top_prefix) + 4)
    wrapped = wrap_lines(clean_text, width=outer_w - 6)
    top_fill = max(4, outer_w - visible_len(top_prefix))
    print()
    print(c(top_prefix, "amber", "bold") + c("═" * top_fill, "amber"))
    for line in wrapped:
        print(c("  ║ ", "amber") + c(line, "white"))
    print(c("  ╚" + "═" * (outer_w - 3), "amber"))
    print()


def system_msg(icon: str, text: str, tone: str = "cyan") -> None:
    print(f"  {icon} {c(text, tone)}")


_PHASE_ICONS = {
    "Morning":   "🌅",
    "Afternoon": "🌞",
    "Evening":   "🌇",
    "Night":     "🌙",
}


def format_game_time(global_state: Optional[dict]) -> str:
    """Formats Day/Hour/Phase cleanly for Hub & Exploration HUDs."""
    if not global_state:
        return ""
    time_data = global_state.get("time", {})
    phase = time_data.get("phase", "Morning")
    icon = _PHASE_ICONS.get(phase, "⏰")
    day = time_data.get("day", 1)
    hour = time_data.get("hour", 8)
    return f"{icon} Day {day}, {hour:02d}:00 — {phase}"
