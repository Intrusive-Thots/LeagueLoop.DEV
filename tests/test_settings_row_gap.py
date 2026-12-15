"""#68: Settings rows that carry a caption are spaced so the last caption
line is clearly closer to its own title than to the next row's title."""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class _Cfg(dict):
    def get(self, k, d=None):
        return dict.get(self, k, d)

    def set(self, k, v, *a, **kw):
        self[k] = v

    def save(self, *a, **k):
        pass

    def __getattr__(self, n):
        return MagicMock()


class SettingsRowGapTests(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(self.root.destroy)
        for m in ("keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"):
            sys.modules.setdefault(m, MagicMock())
        self.root.geometry("300x1000+0+0")
        self.root._on_close = lambda: None
        from ui.app_sidebar import SidebarWidget
        self.sb = SidebarWidget(self.root, lambda *a: None, _Cfg(), lcu=None, assets=None, scraper=None)
        self.sb.pack(fill="both", expand=True)
        self.sb.switch_tab("Settings")
        for _ in range(5):
            self.root.update()

    def test_captioned_rows_use_the_row_gap(self):
        from ui import app_sidebar as mod
        from core.constants import INNER_GAP
        self.assertGreater(mod.SETTINGS_ROW_GAP, INNER_GAP)
        for w in (self.sb.row_fix_ping, self.sb.lbl_replay_folder, self.sb.row_debug_mode):
            pady = w.pack_info()["pady"]
            bottom = pady[1] if isinstance(pady, (tuple, list)) else pady
            self.assertEqual(int(bottom), mod.SETTINGS_ROW_GAP, w)

    def test_caption_sits_closer_to_its_own_title(self):
        fix, kill = self.sb.row_fix_ping, self.sb.row_kill_proc
        desc = fix.desc_label
        own_gap = desc.winfo_rooty() - (fix.text_label.winfo_rooty() + fix.text_label.winfo_height())
        next_gap = kill.winfo_rooty() - (desc.winfo_rooty() + desc.winfo_height())
        self.assertGreater(next_gap, own_gap + 6)


if __name__ == "__main__":
    unittest.main()
