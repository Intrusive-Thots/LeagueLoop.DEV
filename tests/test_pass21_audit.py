"""Pass 21 audit (#76/#77).

#76: the list windows' champion grid was centred (pack's default anchor on a
frame only as wide as its columns), so a short ranked list floated mid-window
away from the header and search row. Items now start at the left edge; the
empty "Add Champion" tile stays centred.
#77: CTkScrollableFrame insets its canvas on the left only, so with the
autohidden bar gone content sat off-centre (Loot empty card 14px / 7px).
While the bar is hidden the left inset is mirrored on the right.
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
        self.root.geometry("600x500")
        self.addCleanup(self.root.destroy)

    def pump(self, n=8):
        for _ in range(n):
            self.root.update()


class PairTests(unittest.TestCase):
    def test_pair_normalises_tk_padx_forms(self):
        from ui.components.scroll_autohide import _pair
        self.assertEqual(_pair(6), (6, 6))
        self.assertEqual(_pair("6 0"), (6, 0))
        self.assertEqual(_pair((6, 0)), (6, 0))
        self.assertEqual(_pair("4"), (4, 4))


class GridAnchorTests(_TkCase):
    def _grid(self, names):
        from ui.components.priority_grid import PriorityIconGrid
        cfg = _Config(auto_ban_list=list(names))
        g = PriorityIconGrid(self.root, cfg, MagicMock(), expanded=True, list_kind="ban",
                             show_section_header=False)
        g.pack(fill="both", expand=True)
        self.pump()
        return g, cfg

    def test_short_list_starts_at_left_edge(self):
        g, _ = self._grid(["Jinx", "Lux", "Teemo"])
        self.assertEqual(g.grid_parent.pack_info()["anchor"], "w")

    def test_empty_list_tile_stays_centred(self):
        g, _ = self._grid([])
        self.assertEqual(g.grid_parent.pack_info()["anchor"], "center")

    def test_anchor_follows_list_contents(self):
        g, cfg = self._grid([])
        cfg["auto_ban_list"] = ["Jinx"]
        g._render_grid()
        self.assertEqual(g.grid_parent.pack_info()["anchor"], "w")
        cfg["auto_ban_list"] = []
        g._render_grid()
        self.assertEqual(g.grid_parent.pack_info()["anchor"], "center")


class InsetBalanceTests(_TkCase):
    def _frame(self, rows):
        import customtkinter as ctk
        from ui.components.scroll_autohide import autohide_scrollbar, _pair
        sf = ctk.CTkScrollableFrame(self.root, height=120, corner_radius=6)
        autohide_scrollbar(sf)
        sf.pack(fill="both", expand=True)
        for i in range(rows):
            ctk.CTkLabel(sf, text="row %d" % i).pack()
        self.pump(15)
        return sf, _pair(sf._parent_canvas.grid_info()["padx"])

    def test_hidden_bar_mirrors_left_inset(self):
        sf, pad = self._frame(1)
        self.assertFalse(sf._scrollbar.winfo_manager())
        self.assertGreater(pad[0], 0)
        self.assertEqual(pad[0], pad[1])

    def test_shown_bar_keeps_ctk_inset(self):
        sf, pad = self._frame(40)
        self.assertTrue(sf._scrollbar.winfo_manager())
        self.assertEqual(pad[1], 0)


if __name__ == "__main__":
    unittest.main()
