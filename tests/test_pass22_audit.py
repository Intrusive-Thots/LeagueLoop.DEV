"""Pass 22 audit (#78/#79).

#78: in a list window's edit mode the list header's "Edit" turned into a red
"Done" beside the window's gold "Done" (which closes the window). Two Dones,
one red as if destructive. The toggle now reads "Stop editing" in gold.
#79: the automation editors (a modal grab) and the auto-ban / ARAM list
windows are borderless, and none answered Escape. Escape is Cancel in an
editor; in a list window it backs out of import / edit mode / a search
first, then closes like Done.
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
        self.root.geometry("600x500")
        self.addCleanup(self._destroy_root)

    def _destroy_root(self):
        try:
            self.root.destroy()
        except Exception:
            pass

    def pump(self, n=8):
        for _ in range(n):
            self.root.update()

    @staticmethod
    def escape(widget):
        widget.event_generate("<KeyPress-Escape>")


class EditToggleLabelTests(_TkCase):
    def _grid(self, names):
        from ui.components.priority_grid import PriorityIconGrid
        cfg = _Config(auto_ban_list=list(names))
        g = PriorityIconGrid(self.root, cfg, MagicMock(), expanded=True, list_kind="ban",
                             show_section_header=False)
        g.pack()
        self.pump()
        return g

    def test_edit_mode_label_is_not_a_red_done(self):
        from ui.components.factory import get_color
        g = self._grid(["Jinx", "Yasuo"])
        self.assertEqual(g.btn_edit.cget("text"), "Edit")
        g._toggle_edit_mode()
        self.pump()
        self.assertEqual(g.btn_edit.cget("text"), "Stop editing")
        self.assertNotEqual(g.btn_edit.cget("text_color"),
                            get_color("colors.state.danger", "#ff4444"))
        g._toggle_edit_mode()
        self.pump()
        self.assertEqual(g.btn_edit.cget("text"), "Edit")


class ListWindowEscapeTests(_TkCase):
    def _window(self):
        from ui.components.ban_list_window import BanListWindow
        cfg = _Config(auto_ban_list=["Jinx", "Yasuo"])
        w = BanListWindow(self.root, cfg, MagicMock())
        self.addCleanup(lambda: w.winfo_exists() and w.destroy())
        self.pump()
        return w

    def test_escape_leaves_edit_mode_before_closing(self):
        w = self._window()
        g = w.grid_widget
        g._toggle_edit_mode()
        self.pump()
        self.escape(w)
        self.pump()
        self.assertTrue(w.winfo_exists())
        self.assertFalse(g._edit_mode)
        self.escape(w)
        self.pump()
        self.assertFalse(w.winfo_exists())

    def test_escape_clears_search_before_closing(self):
        w = self._window()
        g = w.grid_widget
        g.add_entry.insert(0, "Ahr")
        self.escape(g.add_entry._entry)
        self.pump()
        self.assertTrue(w.winfo_exists())
        self.assertEqual(g.add_entry.get(), "")
        # List untouched.
        self.assertEqual(g._get_priority_list(), ["Jinx", "Yasuo"])

    def test_escape_closes_idle_window(self):
        w = self._window()
        self.escape(w)
        self.pump()
        self.assertFalse(w.winfo_exists())

    def test_aram_window_escape_closes(self):
        from ui.components.aram_list_window import AramListWindow
        w = AramListWindow(self.root, _Config(aram_priority_list=[]), MagicMock())
        self.addCleanup(lambda: w.winfo_exists() and w.destroy())
        self.pump()
        self.escape(w)
        self.pump()
        self.assertFalse(w.winfo_exists())

    def test_escape_closes_when_parent_kept_focus(self):
        # Windows puts focus back on the parent (caption recolor, and a
        # borderless tool window is not activated). The key is delivered
        # there. Escape still has to back out of the popup.
        w = self._window()
        self.root.focus_force()
        self.pump()
        focused = self.root.focus_get()
        self.assertIsNotNone(focused)
        self.assertEqual(focused.winfo_toplevel(), self.root)
        self.escape(w)
        self.pump()
        self.assertFalse(w.winfo_exists())

    def test_escape_leaves_edit_mode_when_parent_kept_focus(self):
        w = self._window()
        g = w.grid_widget
        g._toggle_edit_mode()
        self.pump()
        self.root.focus_force()
        self.pump()
        self.escape(w)
        self.pump()
        self.assertTrue(w.winfo_exists())
        self.assertFalse(g._edit_mode)
        self.escape(w)
        self.pump()
        self.assertFalse(w.winfo_exists())

    def test_escape_clears_search_when_parent_kept_focus(self):
        w = self._window()
        g = w.grid_widget
        g.add_entry.insert(0, "Ahr")
        self.root.focus_force()
        self.pump()
        self.escape(g.add_entry._entry)
        self.pump()
        self.assertTrue(w.winfo_exists())
        self.assertEqual(g.add_entry.get(), "")
        self.assertEqual(g._get_priority_list(), ["Jinx", "Yasuo"])

    def test_escape_after_clicking_parent_does_not_close(self):
        w = self._window()
        self.root.focus_force()
        self.root.event_generate("<Button-1>", x=4, y=4)
        self.pump()
        self.escape(self.root)
        self.pump()
        self.assertTrue(w.winfo_exists())

    def test_caption_recolor_is_disarmed_before_toplevel_init(self):
        import customtkinter as ctk
        from ui.components.aram_list_window import AramListWindow
        seen = {}
        real = ctk.CTkToplevel.__init__

        def wrapped(win, *args, **kwargs):
            seen[type(win).__name__] = bool(getattr(
                win, "_deactivate_windows_window_header_manipulation", False))
            return real(win, *args, **kwargs)

        with unittest.mock.patch.object(ctk.CTkToplevel, "__init__", wrapped):
            ban = self._window()
            aram = AramListWindow(self.root, _Config(aram_priority_list=[]), MagicMock())
            self.addCleanup(lambda: aram.winfo_exists() and aram.destroy())
        self.assertTrue(seen.get("BanListWindow"))
        self.assertTrue(seen.get("AramListWindow"))
        self.assertTrue(ban.winfo_exists())


class EditorEscapeTests(_TkCase):
    def test_escape_cancels_without_saving(self):
        from ui.components.automation_editor import AutomationEditor
        cfg = _Config()
        ed = AutomationEditor(self.root, "auto_accept", cfg)
        self.pump()
        ed._on_save = MagicMock()
        self.escape(ed)
        self.pump()
        self.assertFalse(ed.winfo_exists())
        ed._on_save.assert_not_called()
        self.assertEqual(dict(cfg), {})


if __name__ == "__main__":
    unittest.main()
