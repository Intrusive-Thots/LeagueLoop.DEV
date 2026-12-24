"""List-window chrome (#51/#52/#54): a full gold frame, a quiet corner close,
and matching option footers."""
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
    def _open(self, cls, root=None):
        if root is None:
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
        self._check(BanListWindow, "footer_bar")

    def test_footers_match(self):
        """Both list footers are the same height and use a switch (#54)."""
        import customtkinter as ctk
        from ui.components import aram_list_window as mod_a
        from ui.components import ban_list_window as mod_b
        from ui.components.aram_list_window import AramListWindow
        from ui.components.ban_list_window import BanListWindow
        self.assertEqual(mod_a.FOOTER_H, mod_b.FOOTER_H)
        AramListWindow._instance = None
        BanListWindow._instance = None
        aram = self._open(AramListWindow)
        ban = self._open(BanListWindow, root=aram.master)
        for win in (aram, ban):
            self.assertEqual(win.footer_bar.cget("height"), mod_a.FOOTER_H)
        # The app's own LolToggle, not CTkSwitch (#67).
        from ui.components.lol_toggle import LolToggle
        self.assertIsInstance(aram.chk_auto_add, LolToggle)
        self.assertIsInstance(ban.sw_respect_hovers, LolToggle)
        # Canvas background blends into the footer bar it sits on.
        for win, sw in ((aram, aram.chk_auto_add), (ban, ban.sw_respect_hovers)):
            self.assertEqual(sw.cget("bg").lower(), win.footer_bar.cget("fg_color").lower())
        # The switch still drives the same setting.
        aram.chk_auto_add.toggle()
        self.assertTrue(aram.config.get("aram_auto_add_played"))
        # Clicking the label flips it too.
        before = bool(ban._respect_hovers_var.get())
        ban.lbl_respect_hovers._label.event_generate("<Button-1>")
        self.assertNotEqual(bool(ban._respect_hovers_var.get()), before)
        self.assertEqual(ban.config.get("auto_ban_respect_hovers"), not before)


if __name__ == "__main__":
    unittest.main()
