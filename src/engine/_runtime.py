"""Shared runtime facade helpers for `src.engine.*` loop modules.

Allows split engine loops (`combat_loop`, `exploration_loop`, `hub_loop`, `shared`)
to resolve symbols via `src.engine.game_loop` first so `unittest.mock.patch`
targets on `src.engine.game_loop.<SYMBOL>` work identically across all callers.
"""
import contextlib
import contextvars
import sys

_INSPIRATION_PROMPTER = contextvars.ContextVar("dualpath_inspiration_prompter", default=None)
_PROACTIVE_INSPIRATION_ACTIVE = contextvars.ContextVar("dualpath_proactive_inspiration", default=False)
_CLIMAX_PROMPTER = contextvars.ContextVar("dualpath_climax_prompter", default=None)


@contextlib.contextmanager
def active_climax_prompter(prompter):
    """Activates a Climax Moral Choice prompt callback cleanly for interactive/test scopes."""
    token = _CLIMAX_PROMPTER.set(prompter)
    try:
        yield
    finally:
        _CLIMAX_PROMPTER.reset(token)


def get_climax_prompter():
    """Returns the active Climax Choice prompt callback (None outside explicit scopes)."""
    return _CLIMAX_PROMPTER.get()


@contextlib.contextmanager
def active_inspiration_prompter(prompter):
    """Activates a UI Inspiration reroll prompt callback within a loop scope cleanly."""
    token = _INSPIRATION_PROMPTER.set(prompter)
    try:
        yield
    finally:
        _INSPIRATION_PROMPTER.reset(token)


@contextlib.contextmanager
def active_proactive_inspiration(enabled: bool = True):
    """Enables proactive 2d20-keep-higher Heroic Inspiration Advantage for one roll."""
    token = _PROACTIVE_INSPIRATION_ACTIVE.set(bool(enabled))
    try:
        yield
    finally:
        _PROACTIVE_INSPIRATION_ACTIVE.reset(token)


def consume_proactive_inspiration() -> bool:
    """Returns True and clears the proactive flag when invoked on the next hero roll."""
    if _PROACTIVE_INSPIRATION_ACTIVE.get():
        _PROACTIVE_INSPIRATION_ACTIVE.set(False)
        return True
    return False


def set_proactive_inspiration(enabled: bool) -> None:
    """Explicitly sets or clears the per-turn proactive Inspiration Advantage flag."""
    _PROACTIVE_INSPIRATION_ACTIVE.set(bool(enabled))


def get_inspiration_prompter():
    """Returns the currently active Inspiration prompt callback (None outside interactive loops)."""
    return _INSPIRATION_PROMPTER.get()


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
