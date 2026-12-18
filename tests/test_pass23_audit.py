"""Pass 23 audit (#80).

#80: the automation editor body is a CTkScrollableFrame packed at the 12px
edge the header title and the Save/Cancel pair use, but CTk insets its canvas
by corner_radius + border_width, so the cards ran ~5px inside that edge and
Cancel's right edge overhung them. The body now has no radius, so the cards
share the footer's left and right edges.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

for _m in ["keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"]:
    sys.modules.setdefault(_m, MagicMock())


class _Config(dict):
    def __getattr__(self, n):
        return MagicMock()

    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value, *_a, **_k):
        self[key] = value

    def save(self, *_a, **_k):
        pass


class EditorEdgeTests(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.geometry("600x500")
        self.addCleanup(self._destroy_root)

    def _destroy_root(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def pump(self, n=12):
        for _ in range(n):
            self.root.update()

    def _edges(self, key):
        import customtkinter as ctk
        from ui.components.automation_editor import AutomationEditor
        ed = AutomationEditor(self.root, key, _Config())
        self.addCleanup(lambda: ed.winfo_exists() and ed.destroy())
        self.pump()
        cards = [w for w in ed.body.winfo_children()
                 if isinstance(w, ctk.CTkFrame) and w.winfo_ismapped()]
        self.assertTrue(cards)
        buttons = [w for w in ed.winfo_children()[0].winfo_children()
                   if isinstance(w, ctk.CTkFrame)]
        footer = next(f for f in buttons
                      if any(isinstance(c, ctk.CTkButton) and c.cget("text") == "Cancel"
                             for c in f.winfo_children()))
        cancel = next(c for c in footer.winfo_children()
                      if isinstance(c, ctk.CTkButton) and c.cget("text") == "Cancel")
        left = min(c.winfo_rootx() for c in cards)
        right = max(c.winfo_rootx() + c.winfo_width() for c in cards)
        return (left, right, footer.winfo_rootx(),
                cancel.winfo_rootx() + cancel.winfo_width())

    def test_cards_share_the_footer_edges(self):
        for key in ("auto_accept", "skip_stats", "auto_honor", "auto_join"):
            with self.subTest(key=key):
                left, right, f_left, c_right = self._edges(key)
                self.assertLessEqual(abs(left - f_left), 1)
                self.assertLessEqual(abs(right - c_right), 1)

    def test_body_has_no_canvas_inset(self):
        from ui.components.automation_editor import AutomationEditor
        ed = AutomationEditor(self.root, "auto_accept", _Config())
        self.addCleanup(lambda: ed.winfo_exists() and ed.destroy())
        self.assertEqual(ed.body._parent_frame.cget("corner_radius"), 0)


if __name__ == "__main__":
    unittest.main()
