"""
The `keyboard` package, or a do-nothing stand-in when it is not installed.

Global hotkeys are a convenience. On 2026-12-31 the dev checkout on James's PC
refused to start at all - `ModuleNotFoundError: No module named 'keyboard'`
from `core.main` - because its .venv had been built from a requirements.txt
that never listed `keyboard`. A missing optional input library must cost the
hotkeys, not the whole app, so every caller imports `keyboard` from here.
"""
from __future__ import annotations

from utils.logger import Logger  # type: ignore

try:
    import keyboard as _keyboard  # type: ignore
    KEYBOARD_AVAILABLE = True
    KEYBOARD_IMPORT_ERROR: str | None = None
except Exception as exc:  # ImportError, or the lib failing to hook on this OS
    _keyboard = None
    KEYBOARD_AVAILABLE = False
    KEYBOARD_IMPORT_ERROR = f"{type(exc).__name__}: {exc}"


class _MissingKeyboard:
    """Same calls LeagueLoop makes on `keyboard`; each one does nothing."""

    available = False

    def add_hotkey(self, *args, **kwargs):
        return None

    def on_press(self, *args, **kwargs):
        return None

    def unhook(self, *args, **kwargs):
        return None

    def unhook_all(self, *args, **kwargs):
        return None

    def unhook_all_hotkeys(self, *args, **kwargs):
        return None


keyboard = _keyboard if _keyboard is not None else _MissingKeyboard()

_warned = False


def warn_unavailable_once() -> None:
    """Log, once per process, why global hotkeys are off."""
    global _warned
    if KEYBOARD_AVAILABLE or _warned:
        return
    _warned = True
    Logger.warning(
        "Hotkeys",
        "Global hotkeys are off: the 'keyboard' package could not be loaded "
        f"({KEYBOARD_IMPORT_ERROR}). Install it with: pip install -r requirements.txt",
    )
