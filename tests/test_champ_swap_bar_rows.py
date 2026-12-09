"""Swap menu rows (#47-#49): late icons, drawn chevron, one click target per row."""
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


class _ColdAssets:
    """Nothing cached: get_icon misses, get_icon_async hands the icon over later."""
    champ_data = {}

    def __init__(self):
        self.pending = []

    def get_champ_name(self, champion_id):
        return "C{}".format(champion_id)

    def get_icon(self, *_a, **_k):
        return None

    def get_icon_async(self, type_, key, callback, size=(40, 40), widget=None):
        self.pending.append((key, size, callback))

    def land(self):
        import customtkinter as ctk
        from PIL import Image
        for _key, size, callback in self.pending:
            pil = Image.new("RGBA", size, (200, 0, 0, 255))
            callback(ctk.CTkImage(light_image=pil, dark_image=pil, size=size))
        self.pending = []


class SwapMenuRowTests(unittest.TestCase):
    def _bar(self, fixture, assets):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        from ui.components.champ_swap_bar import ChampSwapBar
        self.addCleanup(root.destroy)
        root.geometry("300x900")
        bar = ChampSwapBar(root, config=_Config(), lcu=None, assets=assets)
        bar.set_phase("ChampSelect")
        bar.apply_session(_load(fixture))
        bar._toggle_menu()
        root.update()
        return bar

    def _rows(self, bar):
        import customtkinter as ctk
        return [b for f in bar._menu_body.winfo_children() if isinstance(f, ctk.CTkFrame)
                for b in f.winfo_children()
                if isinstance(b, ctk.CTkButton) and b.winfo_manager() == "pack"]

    def test_uncached_rows_reserve_the_icon_slot_and_fill_late(self):
        assets = _ColdAssets()
        bar = self._bar("champ_select_aram_mayhem_after_swap.json", assets)
        rows = self._rows(bar)
        self.assertEqual(len(rows), len(bar._roster.teammates))
        for row in rows:
            self.assertTrue(getattr(row.cget("image"), "is_slot", False))
        self.assertTrue(assets.pending)
        assets.land()
        for row in rows:
            self.assertFalse(getattr(row.cget("image"), "is_slot", False))
        self.assertFalse(getattr(bar.toggle.cget("image"), "is_slot", False))

    def test_late_icon_for_a_destroyed_row_is_ignored(self):
        assets = _ColdAssets()
        bar = self._bar("champ_select_aram_mayhem_after_swap.json", assets)
        bar._close_menu()
        assets.land()  # must not raise on the destroyed rows

    def test_toggle_uses_a_drawn_chevron_not_text(self):
        bar = self._bar("champ_select_aram_mayhem_after_swap.json", _ColdAssets())
        text = bar.toggle.cget("text")
        self.assertNotIn("▾", text)
        self.assertNotIn("▴", text)
        self.assertIsNotNone(bar._chevron.cget("image"))

    def test_action_tag_shares_the_row_hover_and_click(self):
        from ui.components.champ_swap_bar import _HOVER
        bar = self._bar("champ_select_aram_mayhem_after_swap.json", _ColdAssets())
        clicked = []
        bar.perform = clicked.append
        row = self._rows(bar)[0]
        row.configure(command=lambda: clicked.append("row"))
        tag = [w for w in row.winfo_children() if w.winfo_manager() == "place"][0]
        self.assertIn(tag.cget("cursor"), ("hand2", "pointinghand"))
        tag._label.event_generate("<Enter>", x=2, y=2)
        self.assertEqual(tag.cget("fg_color"), _HOVER)
        self.assertTrue(row._mouse_inside)
        tag._label.event_generate("<ButtonRelease-1>", x=2, y=2)
        self.assertEqual(clicked, ["row"])
        tag._label.event_generate("<Leave>", x=2, y=2)
        self.assertEqual(tag.cget("fg_color"), "transparent")


if __name__ == "__main__":
    unittest.main()
