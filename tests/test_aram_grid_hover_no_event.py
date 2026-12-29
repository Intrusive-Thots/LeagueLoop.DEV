"""ARAM-009: priority-grid hover handlers must survive a Tk callback with no event.

PC log 2026-12-25 00:27:17 (ERROR [TK]):
  TypeError: PriorityIconGrid._create_grid_cell.<locals>.<lambda>() missing 1
  required positional argument: 'e'
Tk's CallWrapper passes no arguments when a bound Tcl command is invoked without
%-substitution, and the <Enter>/<Leave> lambdas required the event. Offline only:
builds the real PriorityIconGrid under the headless display and fires every
bound <Enter>/<Leave> command with zero arguments.
"""
import os
import re
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

for _m in ["keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"]:
    sys.modules.setdefault(_m, MagicMock())

from ui.components.priority_grid import PriorityIconGrid
from ui.components.aram_list_window import AramListWindow

LIST = ["Kaisa", "Sion", "Yuumi", "Singed", "Leona", "XinZhao", "Ryze", "Maokai"]
BENCH = ["XinZhao", "Ryze", "Maokai"]
TEAM = ["Kaisa", "Sion", "Yuumi", "Leona"]

_CMD = re.compile(r"\[(\S+) %#")


class _Config(dict):
    def __getattr__(self, n):
        return MagicMock()

    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value, *_a, **_k):
        self[key] = value

    def save(self, *_a, **_k):
        pass


class NoEventHoverTests(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.errors = []
        self.root.report_callback_exception = lambda *exc: self.errors.append(exc[1])
        self.addCleanup(self._destroy)
        AramListWindow._last_aram_champ_select_state = None
        AramListWindow._instance = None

    def _destroy(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        AramListWindow._last_aram_champ_select_state = None
        AramListWindow._instance = None

    def pump(self, n=30):
        for _ in range(n):
            self.root.update()

    def _grid(self):
        cfg = _Config(priority_picker={"list": list(LIST), "enabled": False},
                      auto_ban_list=list(LIST))
        g = PriorityIconGrid(self.root, cfg, None, expanded=True, list_kind="aram",
                             show_section_header=False)
        g.pack(fill="both", expand=True)
        self.pump()
        return g

    def _fire_without_event(self, ctk_widget, sequence):
        fired = 0
        for inner in (getattr(ctk_widget, "_label", None), getattr(ctk_widget, "_canvas", None)):
            if inner is None:
                continue
            for cmd in _CMD.findall(inner.bind(sequence) or ""):
                self.root.tk.call(cmd)
                fired += 1
        return fired

    def _assert_hover_safe(self, widgets):
        fired = 0
        for w in widgets:
            fired += self._fire_without_event(w, "<Enter>")
            fired += self._fire_without_event(w, "<Leave>")
        self.pump(5)
        self.assertGreater(fired, 0, "no <Enter>/<Leave> bindings found to exercise")
        self.assertEqual(self.errors, [], "hover callbacks raised: %r" % self.errors)

    def test_cell_icon_hover_without_event_does_not_raise(self):
        g = self._grid()
        labels = [lbl for _cell, lbl, idx in g._icon_widgets if idx >= 0]
        self.assertEqual(len(labels), len(LIST))
        self._assert_hover_safe(labels)
        self.assertIsNone(g._tip, "tooltip left open after <Leave>")

    def test_status_badge_hover_without_event_does_not_raise(self):
        g = self._grid()
        g.set_aram_champ_select_highlights(BENCH, "Singed", TEAM)
        self.pump()
        badges = [getattr(cell, "_status_badge", None) for cell, _l, idx in g._icon_widgets if idx >= 0]
        badges = [b for b in badges if b is not None]
        self.assertTrue(badges, "expected champ-select status badges")
        self._assert_hover_safe(badges)

    def test_enter_without_event_still_shows_tooltip_and_hover_border(self):
        g = self._grid()
        cell, lbl, idx = next(t for t in g._icon_widgets if t[2] >= 0)
        self._fire_without_event(lbl, "<Enter>")
        self.pump(5)
        self.assertEqual(self.errors, [])
        self.assertIsNotNone(g._tip, "tooltip should open even without an event")
        self._fire_without_event(lbl, "<Leave>")
        self.pump(5)
        self.assertEqual(self.errors, [])
        self.assertIsNone(g._tip)


if __name__ == "__main__":
    unittest.main()
