"""#62: the "All automations" card shares the group cards' inset and edge,
and its switch sits in the same column as the row toggles."""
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


class MasterCardAlignmentTests(unittest.TestCase):
    def test_master_card_matches_group_cards(self):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        for m in ("keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"):
            sys.modules.setdefault(m, MagicMock())
        root.geometry("300x1000+0+0")
        root._on_close = lambda: None
        from ui.app_sidebar import SidebarWidget
        sb = SidebarWidget(root, lambda *a: None, _Cfg(), lcu=None, assets=None, scraper=None)
        sb.pack(fill="both", expand=True)
        sb.switch_tab("Automations")
        for _ in range(5):
            root.update()
        master = sb.master_switch_frame
        group = sb._automation_groups["queue"]
        self.assertEqual(master.pack_info()["padx"], group.pack_info()["padx"])
        self.assertEqual(master.cget("border_width"), group.cget("border_width"))
        self.assertEqual(master.cget("border_color"), group.cget("border_color"))
        self.assertEqual(master.winfo_rootx(), group.winfo_rootx())
        self.assertEqual(master.winfo_width(), group.winfo_width())
        # Switch right edges line up with the row toggles' column.
        _key, _var, row = sb._automation_rows[0]
        mt, rt = sb._master_toggle, row.toggle
        self.assertEqual(mt.winfo_width(), rt.winfo_width())
        self.assertEqual(mt.winfo_rootx() + mt.winfo_width(), rt.winfo_rootx() + rt.winfo_width())


if __name__ == "__main__":
    unittest.main()
