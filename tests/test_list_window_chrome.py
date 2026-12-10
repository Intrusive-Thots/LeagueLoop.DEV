"""List-window chrome (#51/#52): a full gold frame, and a quiet corner close."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class _Config(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value, *_a, **_k):
        self[key] = value

    def save(self, *_a, **_k):
        pass


class ListWindowChromeTests(unittest.TestCase):
    def _open(self, cls):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        win = cls(root, _Config(), None)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        root.update_idletasks()
        return win

    def _check(self, cls, footer_attr):
        from ui.components import aram_list_window as mod_a
        win = self._open(cls)
        frame_w = mod_a.FRAME_W
        self.assertEqual(win.outer_frame.cget("border_width"), frame_w)
        # The bars sit inside the frame, so it reads as a full rectangle and
        # not as two gold stripes down the sides (#51).
        bars = [win.header, getattr(win, footer_attr) if footer_attr else None]
        for bar in [b for b in bars if b is not None]:
            info = bar.pack_info()
            self.assertEqual(int(info["padx"]), frame_w)
        self.assertEqual(win.header.pack_info()["pady"], (frame_w, 0))
        # The close only closes, like Done: no red "discard" styling, and it
        # sits at the window corner after Done (#52).
        self.assertEqual(win.btn_close.cget("border_width"), 0)
        self.assertEqual(win.btn_close.cget("fg_color"), "transparent")
        children = win.header.pack_slaves()
        self.assertLess(children.index(win.btn_close), children.index(win.btn_done))
        return win

    def test_aram_list_window(self):
        from ui.components.aram_list_window import AramListWindow
        AramListWindow._instance = None
        win = self._check(AramListWindow, "footer_bar")
        self.assertEqual(win.footer_bar.pack_info()["pady"], (0, 2))

    def test_ban_list_window(self):
        from ui.components.ban_list_window import BanListWindow
        BanListWindow._instance = None
        self._check(BanListWindow, None)


if __name__ == "__main__":
    unittest.main()
