"""Swap menu layout (#45/#46): sized to its rows, bench as an icon grid."""
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from core.config_keys import CHAMP_SELECT_SWAP_BUTTON

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures", "lcu")


def _load(name):
    with open(os.path.join(FIXTURES, name), encoding="utf-8") as fh:
        return json.load(fh)


class _Config:
    def get(self, key, default=None):
        return True if key == CHAMP_SELECT_SWAP_BUTTON else default


class _Assets:
    champ_data = {}

    def get_champ_name(self, champion_id):
        return "C{}".format(champion_id)

    def get_icon(self, *_a, **_k):
        return None


class SwapMenuLayoutTests(unittest.TestCase):
    def _bar(self, fixture):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        from ui.components.champ_swap_bar import ChampSwapBar
        self.addCleanup(root.destroy)
        root.geometry("300x900")
        bar = ChampSwapBar(root, config=_Config(), lcu=None, assets=_Assets())
        bar.set_phase("ChampSelect")
        bar.apply_session(_load(fixture))
        bar._toggle_menu()
        root.update()
        return bar

    def test_short_roster_does_not_reserve_the_full_height(self):
        from ui.components.champ_swap_bar import _MENU_MAX
        bar = self._bar("champ_select_ranked_team_pick.json")
        self.assertLess(int(bar._menu.cget("height")), _MENU_MAX)

    def test_bench_is_a_grid_of_swap_tiles(self):
        bar = self._bar("champ_select_aram_mayhem_after_swap.json")
        import customtkinter as ctk
        tiles = [t for f in bar._menu_body.winfo_children() for t in f.winfo_children()
                 if isinstance(t, ctk.CTkButton) and t.winfo_manager() == "grid"]
        self.assertEqual(len(tiles), len(bar._roster.bench))

    def test_iconless_bench_tiles_show_initials_at_tile_size(self):
        # #50: the name fallback ("Tahm Kench") ran past its 42px tile.
        from ui.components.champ_swap_bar import _BENCH_TILE
        bar = self._bar("champ_select_aram_mayhem_after_swap.json")
        import customtkinter as ctk
        tiles = [t for f in bar._menu_body.winfo_children() for t in f.winfo_children()
                 if isinstance(t, ctk.CTkButton) and t.winfo_manager() == "grid"]
        self.assertTrue(tiles)
        for tile in tiles:
            self.assertLessEqual(len(tile.cget("text")), 2)
            self.assertLessEqual(tile.winfo_reqwidth(), _BENCH_TILE + 2)


class InitialsTests(unittest.TestCase):
    def test_initials(self):
        from ui.components.champ_swap_bar import _initials
        self.assertEqual(_initials("Tahm Kench"), "TK")
        self.assertEqual(_initials("Kai'Sa"), "KS")
        self.assertEqual(_initials("Dr. Mundo"), "DM")
        self.assertEqual(_initials("Nunu & Willump"), "NW")
        self.assertEqual(_initials("Maokai"), "Ma")
        self.assertEqual(_initials(""), "?")


if __name__ == "__main__":
    unittest.main()
