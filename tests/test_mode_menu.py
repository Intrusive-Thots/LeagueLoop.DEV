"""Queue-mode menu (#60): styled like the friend-list menu, no fake header
row, a check on the current mode, and it opens under the mode label."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class _Config(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)


class ModeMenuTests(unittest.TestCase):
    def _open(self, mode="ARAM"):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        from ui.components.session_header import SessionHeader
        self.chosen = []
        hdr = SessionHeader(root, _Config(), self.chosen.append, lambda: None, initial_mode=mode)
        hdr.pack()
        root.update()
        with mock.patch("tkinter.Menu.tk_popup") as popup:
            hdr._show_mode_menu(None)
        menu = hdr._mode_menu
        self.addCleanup(menu.destroy)
        self.popup = popup
        return hdr, menu

    def _labels(self, menu):
        return [menu.entrycget(i, "label").strip() for i in range(menu.index("end") + 1)]

    def test_no_fake_header_row(self):
        _hdr, menu = self._open()
        self.assertEqual(self._labels(menu), ["ARAM", "ARAM Mayhem"])
        for i in range(menu.index("end") + 1):
            self.assertEqual(menu.type(i), "command")
            self.assertEqual(menu.entrycget(i, "state"), "normal")
            self.assertNotIn("─", menu.entrycget(i, "label"))

    def test_current_mode_is_checked(self):
        _hdr, menu = self._open("ARAM Mayhem")
        self.assertEqual(menu._ll_current, "ARAM Mayhem")
        self.assertEqual(menu.entrycget(1, "image"), str(menu._ll_check))
        self.assertEqual(menu.entrycget(0, "image"), str(menu._ll_blank))

    def test_matches_friend_menu_style(self):
        _hdr, menu = self._open()
        self.assertEqual(str(menu.cget("bg")), "#1E2832")
        self.assertEqual(str(menu.cget("activebackground")), "#2A3644")
        self.assertEqual(int(str(menu.cget("borderwidth"))), 1)

    def test_opens_under_label_and_picks_mode(self):
        hdr, menu = self._open()
        x, y = self.popup.call_args[0]
        self.assertEqual(x, hdr.queue_label.winfo_rootx())
        self.assertGreaterEqual(y, hdr.queue_label.winfo_rooty() + hdr.queue_label.winfo_height())
        menu.invoke(1)
        self.assertEqual(self.chosen, ["ARAM Mayhem"])


if __name__ == "__main__":
    unittest.main()


class ModeLabelChevronTests(unittest.TestCase):
    """#61: the mode label carries a drawn chevron so the menu is discoverable."""

    def test_label_has_chevron_right_of_text(self):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        from ui.components.session_header import SessionHeader
        hdr = SessionHeader(root, _Config(), lambda m: None, lambda: None, initial_mode="ARAM")
        hdr.pack()
        root.update()
        self.assertIsNotNone(hdr.queue_label.cget("image"))
        self.assertEqual(hdr.queue_label.cget("compound"), "right")
        # The chevron survives a mode change and the text stays the bare mode
        # name (the menu reads it to tick the current mode).
        hdr.set_queue_mode("ARAM Mayhem")
        self.assertEqual(hdr.queue_label.cget("text"), "ARAM Mayhem")
        self.assertIsNotNone(hdr.queue_label.cget("image"))
