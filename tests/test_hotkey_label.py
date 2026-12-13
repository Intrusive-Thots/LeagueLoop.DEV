"""Hotkey display labels (#53): stored "ctrl+shift+l" shows as "Ctrl+Shift+L"."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ui.components.hotkey_label import format_hotkey  # noqa: E402


class FormatHotkeyTests(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(format_hotkey("ctrl+shift+l"), "Ctrl+Shift+L")
        self.assertEqual(format_hotkey("ctrl+shift+a"), "Ctrl+Shift+A")
        self.assertEqual(format_hotkey("ctrl+shift+f"), "Ctrl+Shift+F")

    def test_named_and_function_keys(self):
        self.assertEqual(format_hotkey("alt+f5"), "Alt+F5")
        self.assertEqual(format_hotkey("win+page up"), "Win+PgUp")
        self.assertEqual(format_hotkey("ctrl+esc"), "Ctrl+Esc")
        self.assertEqual(format_hotkey("shift+space"), "Shift+Space")
        self.assertEqual(format_hotkey("ctrl+num lock"), "Ctrl+Num Lock")

    def test_already_formatted_is_stable(self):
        self.assertEqual(format_hotkey("Ctrl+Shift+L"), "Ctrl+Shift+L")
        self.assertEqual(format_hotkey(" ctrl + shift + l "), "Ctrl+Shift+L")

    def test_empty_and_non_string(self):
        self.assertEqual(format_hotkey(""), "")
        self.assertEqual(format_hotkey(None), "")
        self.assertEqual(format_hotkey(object()), "")


class RecorderLabelTests(unittest.TestCase):
    def test_recorder_shows_label_keeps_value(self):
        from unittest.mock import MagicMock
        sys.modules.setdefault("keyboard", MagicMock())
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        from ui.components.hotkey_recorder import HotkeyRecorder
        rec = HotkeyRecorder(root, initial_value="ctrl+shift+l")
        self.assertEqual(rec.cget("text"), "Ctrl+Shift+L")
        self.assertEqual(rec.get(), "ctrl+shift+l")
        empty = HotkeyRecorder(root, initial_value="")
        self.assertEqual(empty.cget("text"), "Click to set")


if __name__ == "__main__":
    unittest.main()
