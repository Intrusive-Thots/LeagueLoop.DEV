"""Display labels for stored hotkey strings (#53).

Hotkeys are stored the way the ``keyboard`` library takes them
("ctrl+shift+l"). The UI shows them the way Windows menus and the League
client write shortcuts ("Ctrl+Shift+L"). Only the label changes; the stored
value is never rewritten.
"""

_NAMES = {
    "ctrl": "Ctrl", "control": "Ctrl", "shift": "Shift", "alt": "Alt",
    "win": "Win", "windows": "Win", "cmd": "Cmd",
    "esc": "Esc", "escape": "Esc", "enter": "Enter", "return": "Enter",
    "space": "Space", "tab": "Tab", "backspace": "Backspace",
    "delete": "Del", "del": "Del", "insert": "Ins", "ins": "Ins",
    "home": "Home", "end": "End", "page up": "PgUp", "page down": "PgDn",
    "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "caps lock": "Caps Lock", "print screen": "PrtSc",
    "plus": "Plus",
}


def _key_label(part: str) -> str:
    key = part.strip().lower()
    if not key:
        return ""
    if key in _NAMES:
        return _NAMES[key]
    if len(key) == 1:
        return key.upper()
    if key[0] == "f" and key[1:].isdigit():
        return key.upper()  # f5 -> F5
    return " ".join(w[:1].upper() + w[1:] for w in key.split())


def format_hotkey(value) -> str:
    """Return the display label for a stored hotkey, e.g. "Ctrl+Shift+L".

    Empty or non-string values return "" so callers can show their own
    placeholder.
    """
    if not isinstance(value, str) or not value.strip():
        return ""
    parts = [_key_label(p) for p in value.split("+")]
    return "+".join(p for p in parts if p)
