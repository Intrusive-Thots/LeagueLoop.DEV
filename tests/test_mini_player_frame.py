"""Mini player edge (#59): the frameless, topmost compact tracker carries the
same 1px gold frame as the automation editors and list windows, and all of
its content sits inside that frame so nothing paints over the edge."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class MiniPlayerFrameTests(unittest.TestCase):
    def _open(self):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        from ui.components.mini_player import MiniPlayer
        mp = MiniPlayer(root)
        self.addCleanup(mp.destroy)
        root.update_idletasks()
        return mp

    def test_gold_frame_wraps_window(self):
        from ui.components.factory import get_color
        from ui.components.mini_player import FRAME_W
        mp = self._open()
        frame = mp.outer_frame
        self.assertEqual(FRAME_W, 1)
        self.assertEqual(frame.cget("border_width"), FRAME_W)
        self.assertEqual(frame.cget("corner_radius"), 0)
        self.assertEqual(frame.cget("border_color"),
                         get_color("colors.accent.gold", "#C8AA6E"))
        info = frame.pack_info()
        self.assertEqual(info["fill"], "both")
        self.assertTrue(info["expand"])

    def test_content_sits_inside_frame(self):
        mp = self._open()
        for w in (mp.lbl_status, mp.btn_close, mp.btn_restore):
            self.assertIs(w.master, mp.outer_frame)
        # Only the frame is packed directly in the toplevel.
        self.assertEqual(mp.pack_slaves(), [mp.outer_frame])


if __name__ == "__main__":
    unittest.main()
