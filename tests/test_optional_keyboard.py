"""
LeagueLoop must start when the `keyboard` package is missing.

Regression for 2026-12-31 14:35 ET (PC debug.log, sessions 86534d2a/f6ca6075):
`run.py` -> `core.main` -> `import keyboard` raised ModuleNotFoundError and the
dev build stopped before showing a window, twice.
"""
import importlib
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def _load_optional_keyboard(keyboard_module):
    """Import utils.optional_keyboard fresh with sys.modules['keyboard'] = keyboard_module.

    None makes `import keyboard` raise ImportError, as on the PC.
    """
    sys.modules.pop("utils.optional_keyboard", None)
    with mock.patch.dict(sys.modules, {"keyboard": keyboard_module}):
        mod = importlib.import_module("utils.optional_keyboard")
    sys.modules.pop("utils.optional_keyboard", None)
    return mod


class MissingKeyboardTests(unittest.TestCase):
    def test_import_does_not_raise_when_keyboard_missing(self):
        mod = _load_optional_keyboard(None)
        self.assertFalse(mod.KEYBOARD_AVAILABLE)
        self.assertIn("keyboard", mod.KEYBOARD_IMPORT_ERROR or "")

    def test_stub_accepts_every_call_leagueloop_makes(self):
        kb = _load_optional_keyboard(None).keyboard
        self.assertIsNone(kb.add_hotkey("ctrl+shift+l", lambda: None, suppress=False))
        self.assertIsNone(kb.on_press(lambda e: None))
        kb.unhook(None)
        kb.unhook_all()
        kb.unhook_all_hotkeys()

    def test_warning_logged_once(self):
        mod = _load_optional_keyboard(None)
        with mock.patch.object(mod.Logger, "warning") as warn:
            mod.warn_unavailable_once()
            mod.warn_unavailable_once()
        self.assertEqual(warn.call_count, 1)
        self.assertIn("requirements.txt", warn.call_args[0][1])

    def test_real_module_used_when_present(self):
        fake = mock.MagicMock(name="keyboard")
        mod = _load_optional_keyboard(fake)
        self.assertTrue(mod.KEYBOARD_AVAILABLE)
        self.assertIs(mod.keyboard, fake)
        with mock.patch.object(mod.Logger, "warning") as warn:
            mod.warn_unavailable_once()
        warn.assert_not_called()


class NoBareKeyboardImportTests(unittest.TestCase):
    """Startup modules must go through utils.optional_keyboard."""

    def test_no_top_level_import_keyboard_in_src(self):
        root = os.path.join(os.path.dirname(__file__), "..", "src")
        offenders = []
        for dirpath, _dirs, files in os.walk(root):
            for name in files:
                if not name.endswith(".py") or name == "optional_keyboard.py":
                    continue
                path = os.path.join(dirpath, name)
                with open(path, encoding="utf-8") as fh:
                    for i, line in enumerate(fh, 1):
                        if line.startswith(("import keyboard", "from keyboard ")):
                            offenders.append(f"{os.path.relpath(path, root)}:{i}")
        self.assertEqual(offenders, [], "import keyboard via utils.optional_keyboard")


class BindHotkeysWithoutKeyboardTests(unittest.TestCase):
    def test_bind_hotkeys_returns_quietly(self):
        """_bind_hotkeys must not touch keyboard or log 'Hotkey bind failed'."""
        src = open(
            os.path.join(os.path.dirname(__file__), "..", "src", "core", "main.py"),
            encoding="utf-8",
        ).read()
        body = src.split("def _bind_hotkeys(self):", 1)[1]
        guard = body.find("if not KEYBOARD_AVAILABLE:")
        first_use = body.find("keyboard.")
        self.assertNotEqual(guard, -1)
        self.assertLess(guard, first_use)


if __name__ == "__main__":
    unittest.main()
