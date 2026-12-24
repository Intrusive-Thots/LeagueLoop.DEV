"""Automation editor chrome (#55/#56): toggle rows read label-left /
switch-right everywhere, and the gold frame is a full rectangle."""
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


class AutomationEditorChromeTests(unittest.TestCase):
    def _open(self, key):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        sys.modules.pop("ui.components.automation_editor", None)
        from ui.components.automation_editor import AutomationEditor
        ed = AutomationEditor(root, key, _Config())
        root.update_idletasks()
        return ed

    def _switch_rows(self, ed):
        from ui.components.lol_toggle import LolToggle
        rows, stack = [], list(ed.body.winfo_children())
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if isinstance(w, LolToggle):
                rows.append(w)
        return rows

    def test_switches_sit_right_of_their_label(self):
        ed = self._open("auto_join")
        switches = self._switch_rows(ed)
        self.assertEqual(len(switches), 2)  # Show Icon + VIP Invites Only
        for sw in switches:
            # The sidebar's 32x16 LolToggle (#67), blended into its card.
            self.assertEqual((int(sw.cget("width")), int(sw.cget("height"))), (32, 16))
            from ui.components.lol_toggle import surface_color
            self.assertEqual(sw.cget("bg").lower(), surface_color(sw.master).lower())
            self.assertNotEqual(sw.cget("bg").lower(), "transparent")
            self.assertEqual(sw.pack_info()["side"], "right")
            row = sw.master
            self.assertIs(row.switch, sw)
            self.assertEqual(row.label.pack_info()["side"], "left")

    def test_label_click_toggles_switch(self):
        ed = self._open("auto_join")
        before = ed._vip_only_var.get()
        row = next(s.master for s in self._switch_rows(ed)
                   if s.master.label.cget("text") == "VIP Invites Only")
        # A real click lands on the label's inner Tk label.
        row.label._label.event_generate("<Button-1>")
        self.assertNotEqual(ed._vip_only_var.get(), before)

    def test_header_sits_inside_gold_frame(self):
        from ui.components import automation_editor as mod
        ed = self._open("auto_accept")
        self.assertEqual(ed.outer_frame.cget("border_width"), mod.FRAME_W)
        info = ed.header.pack_info()
        self.assertEqual(int(info["padx"]), mod.FRAME_W)
        self.assertEqual(info["pady"], (mod.FRAME_W, 0))


if __name__ == "__main__":
    unittest.main()
