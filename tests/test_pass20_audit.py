"""Pass 20 audit (#74/#75).

#74: the list windows' header tools. Import and Export were near-identical
unicode glyphs (⎗/⎘), and on an empty list Export and Edit stayed live
(Export answered with an error toast). Now drawn tray glyphs, and Export /
Edit disable on an empty list (Edit stays live in edit mode so Done works).
#75: the ARAM list's "Append to Bottom" selector stayed live with Auto-Add off.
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


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def pump(self, n=5):
        for _ in range(n):
            self.root.update()


class GlyphTests(unittest.TestCase):
    def test_import_and_export_glyphs_exist_and_differ(self):
        from ui.components.glyphs import GLYPHS, glyph_image
        self.assertIn("import", GLYPHS)
        self.assertIn("export", GLYPHS)
        a = glyph_image("import", "#FFFFFF", 16).tobytes()
        b = glyph_image("export", "#FFFFFF", 16).tobytes()
        self.assertNotEqual(a, b)


class ListToolsTests(_TkCase):
    def _grid(self, names):
        from ui.components.priority_grid import PriorityIconGrid
        cfg = _Config(auto_ban_list=list(names))
        g = PriorityIconGrid(self.root, cfg, MagicMock(), expanded=True, list_kind="ban",
                             show_section_header=False)
        g.pack()
        self.pump()
        return g, cfg

    def test_no_unicode_glyphs_in_header(self):
        g, _ = self._grid([])
        for btn in (g.btn_import, g.btn_export):
            self.assertEqual(btn.cget("text"), "")
            self.assertIsNotNone(btn.cget("image"))

    def test_empty_list_disables_export_and_edit(self):
        g, _ = self._grid([])
        for btn in (g.btn_export, g.btn_edit):
            self.assertEqual(btn.cget("state"), "disabled")
            self.assertEqual(str(btn.cget("cursor")), "")
        # Import is how you fill an empty list; it stays live.
        self.assertEqual(g.btn_import.cget("state"), "normal")

    def test_list_with_items_enables_export_and_edit(self):
        g, cfg = self._grid([])
        cfg["auto_ban_list"] = ["Jinx"]
        g._sync_list_tools()
        for btn in (g.btn_export, g.btn_edit):
            self.assertEqual(btn.cget("state"), "normal")
            self.assertEqual(str(btn.cget("cursor")), "hand2")

    def test_edit_stays_live_in_edit_mode_on_empty_list(self):
        g, _ = self._grid([])
        g._edit_mode = True
        g._sync_list_tools(0)
        self.assertEqual(g.btn_edit.cget("state"), "normal")
        self.assertEqual(g.btn_export.cget("state"), "disabled")

    def test_friend_list_export_uses_drawn_glyph(self):
        from ui.components.friend_list import FriendPriorityList
        fl = FriendPriorityList(self.root, _Config())
        self.assertEqual(fl.btn_export.cget("text"), "")
        self.assertEqual(fl.btn_export._ll_icon[0], "export")


class AramAutoAddPositionTests(_TkCase):
    def _window(self, on):
        from ui.components.aram_list_window import AramListWindow
        cfg = _Config(aram_auto_add_played=on, aram_priority_list=[])
        w = AramListWindow(self.root, cfg, MagicMock())
        self.addCleanup(w.destroy)
        self.pump()
        return w, cfg

    def test_position_selector_disabled_when_auto_add_off(self):
        w, _ = self._window(False)
        self.assertEqual(w.opt_pos.cget("state"), "disabled")

    def test_position_selector_follows_toggle(self):
        w, cfg = self._window(False)
        w.var_auto_add.set(True)
        w._sync_auto_add_position()
        self.assertEqual(w.opt_pos.cget("state"), "normal")
        w.var_auto_add.set(False)
        w._sync_auto_add_position()
        self.assertEqual(w.opt_pos.cget("state"), "disabled")
        # The saved choice is untouched by dimming.
        self.assertNotIn("auto_add_position", cfg)

    def test_toggle_click_syncs_selector(self):
        w, cfg = self._window(False)
        w.chk_auto_add.toggle()
        self.pump()
        self.assertTrue(cfg.get("aram_auto_add_played"))
        self.assertEqual(w.opt_pos.cget("state"), "normal")


if __name__ == "__main__":
    unittest.main()
