"""Pass 19 (#71): the Loot offline card showed a disabled "Waiting for client"
button right above the real Refresh button. It is now a status line, so the
only thing that looks clickable is something you can click."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


def _walk(widget):
    stack = [widget]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        yield w


class LootOfflineStateTests(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_offline_card_has_status_line_not_disabled_button(self):
        import customtkinter as ctk
        from ui.components.game_tools.loot_tool import LootTool
        tool = LootTool(self.root, None)
        tool._show_offline()
        self.root.update_idletasks()
        card = tool._row_widgets[-1]
        buttons = [w for w in _walk(card) if isinstance(w, ctk.CTkButton)]
        self.assertEqual(buttons, [])
        labels = [w.cget("text") for w in _walk(card) if isinstance(w, ctk.CTkLabel)]
        self.assertIn("\u25cf Waiting for client", labels)

    def test_empty_and_error_cards_keep_their_action(self):
        import customtkinter as ctk
        from ui.components.game_tools.loot_tool import LootTool
        tool = LootTool(self.root, None)
        for kwargs, text in (({}, "Scan again"), ({"error": True}, "Retry")):
            tool._clear_list()
            tool._render_empty_state(**kwargs)
            card = tool._row_widgets[-1]
            buttons = [w for w in _walk(card) if isinstance(w, ctk.CTkButton)]
            self.assertEqual([b.cget("text") for b in buttons], [text])
            self.assertEqual(buttons[0].cget("state"), "normal")


if __name__ == "__main__":
    unittest.main()
