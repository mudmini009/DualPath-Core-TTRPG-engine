"""Shared runtime facade helpers for `src.engine.*` loop modules.

Allows split engine loops (`combat_loop`, `exploration_loop`, `hub_loop`, `shared`)
to resolve symbols via `src.engine.game_loop` first so `unittest.mock.patch`
targets on `src.engine.game_loop.<SYMBOL>` work identically across all callers.
"""
import sys


def resolve(name: str, default):
    """Returns `getattr(src.engine.game_loop, name)` if loaded, else `default`."""
    gl = sys.modules.get("src.engine.game_loop")
    if gl is not None and hasattr(gl, name):
        return getattr(gl, name)
    return default


def is_debug_mode() -> bool:
    gl = sys.modules.get("src.engine.game_loop")
    if gl is not None and hasattr(gl, "DEBUG_MODE"):
        return bool(gl.DEBUG_MODE)
    return False


def set_debug_mode(enabled: bool) -> None:
    gl = sys.modules.get("src.engine.game_loop")
    if gl is not None:
        gl.DEBUG_MODE = bool(enabled)


def debug_print(*args, **kwargs) -> None:
    if is_debug_mode():
        print(*args, **kwargs)
