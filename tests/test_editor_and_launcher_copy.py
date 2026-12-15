"""Pass 18 (#69/#70).

#69: the automation editors talked about a "Main Page" the app doesn't have
(it's the Play tab) and field labels carried "(Seconds)" / "(Comma
Separated)" asides the value and caption already cover.
#70: the Accounts launchers sat edge to edge with League in gold, so they
read as a two-way switch and competed with the real primary, Add account.
"""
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


def _texts(widget):
    out, stack = [], [widget]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        try:
            t = w.cget("text")
        except Exception:
            continue
        if isinstance(t, str) and t:
            out.append(t)
    return out


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


class EditorCopyTests(_TkCase):
    def _editor(self, key):
        from ui.components.automation_editor import AutomationEditor
        ed = AutomationEditor(self.root, key, _Config())
        self.root.update_idletasks()
        return ed

    def test_show_icon_row_names_the_play_tab(self):
        for key in ("auto_accept", "auto_join", "skip_stats"):
            text = " ".join(_texts(self._editor(key).body))
            self.assertNotIn("main page", text.lower(), key)
            self.assertIn("Show on Play Tab", text, key)
            self.assertIn("Adds a quick on/off icon under Find Match.", text, key)

    def test_field_labels_drop_parenthetical_units(self):
        texts = _texts(self._editor("auto_accept").body)
        self.assertIn("Accept Delay", texts)
        self.assertFalse(any("(Seconds)" in t for t in texts))
        texts = _texts(self._editor("auto_join").body)
        self.assertIn("VIP Invite List", texts)
        self.assertFalse(any("Comma Separated" in t for t in texts))
        self.assertTrue(any("Separate names with commas." in t for t in texts))


class AccountsLauncherTests(_TkCase):
    def test_launchers_share_one_secondary_style_with_a_gap(self):
        from ui.components.game_tools.accounts_tool import AccountsTool
        tool = AccountsTool(self.root, None)
        rc, lol = tool._btn_launch_rc, tool._btn_launch_lol
        for key in ("fg_color", "hover_color", "text_color", "border_color", "border_width"):
            self.assertEqual(str(rc.cget(key)), str(lol.cget(key)), key)
        gap = rc.pack_info()["padx"]
        gap = gap[1] if isinstance(gap, tuple) else gap
        gap2 = lol.pack_info()["padx"]
        gap2 = gap2[0] if isinstance(gap2, tuple) else gap2
        self.assertGreaterEqual(int(gap) + int(gap2), 8)


if __name__ == "__main__":
    unittest.main()
