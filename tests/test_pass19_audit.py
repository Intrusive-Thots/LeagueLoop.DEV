"""Pass 19 audit (#72/#73).

#72: the friend list's disabled Invite All / Export used CTk's default
disabled text (gray60), which is brighter than their muted enabled colour,
so dead buttons looked live.
#73: Settings > Profile (custom status) sat collapsed below About, and
pressing Enter with League closed did nothing at all.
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


def _hex_luma(color):
    color = color.lstrip("#")
    r, g, b = (int(color[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


class FriendHeaderDisabledTests(_TkCase):
    def test_disabled_header_actions_are_dimmer_than_enabled(self):
        from ui.components.friend_list import FriendPriorityList
        fl = FriendPriorityList(self.root, _Config())
        for btn in (fl.btn_mass_invite, fl.btn_export):
            self.assertEqual(btn.cget("state"), "disabled")
            dis = btn.cget("text_color_disabled")
            self.assertIsInstance(dis, str)
            self.assertLess(_hex_luma(dis), _hex_luma(btn.cget("text_color")))
            self.assertEqual(str(btn.cget("cursor")), "")

    def test_reenabled_invite_all_gets_hand_cursor_back(self):
        from ui.components.friend_list import FriendPriorityList
        fl = FriendPriorityList(self.root, _Config())
        fl._sync_header_actions(2, 3)
        self.assertEqual(fl.btn_mass_invite.cget("state"), "normal")
        self.assertEqual(str(fl.btn_mass_invite.cget("cursor")), "hand2")


class ProfileCardTests(_TkCase):
    def _sidebar(self):
        self.root.geometry("300x1000+0+0")
        self.root._on_close = lambda: None
        from ui.app_sidebar import SidebarWidget
        cfg = _Config()
        sb = SidebarWidget(self.root, lambda *a: None, cfg, lcu=None, assets=None, scraper=None)
        sb.pack(fill="both", expand=True)
        sb.switch_tab("Settings")
        for _ in range(5):
            self.root.update()
        return sb

    def test_profile_sits_above_about_and_starts_open(self):
        sb = self._sidebar()
        self.assertTrue(sb.entry_status.winfo_ismapped())
        self.assertLess(sb.entry_status.winfo_rooty(), sb.row_about.winfo_rooty())
        self.assertLess(sb.entry_status.winfo_rooty(), sb.row_debug_mode.winfo_rooty())

    def test_enter_with_league_closed_says_so(self):
        sb = self._sidebar()
        sb.entry_status.insert(0, "brb")
        sb._on_status_submit()
        self.assertEqual(sb.lbl_action.cget("text"), "Start League to set status")

    def test_empty_enter_stays_quiet(self):
        sb = self._sidebar()
        before = sb.lbl_action.cget("text")
        sb._on_status_submit()
        self.assertEqual(sb.lbl_action.cget("text"), before)


if __name__ == "__main__":
    unittest.main()
