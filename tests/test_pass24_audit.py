"""Pass 24 audit (#81/#82).

#81: the Loot tab's disabled Claim / Open All kept the hand cursor and used
the enabled muted colour, and a dead Open All kept a heavy grey fill (grey
text on gold while busy); disabled actions now follow the app convention.
#82: the About page's title sat 4px left of its body and the text was
hand-wrapped short of its card; it now shares one edge and wraps to width.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

for _m in ["keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"]:
    sys.modules.setdefault(_m, MagicMock())


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.addCleanup(self.root.destroy)


class LootDisabledActionTests(_TkCase):
    def _tool(self):
        from ui.components.game_tools.loot_tool import LootTool
        return LootTool(self.root, lcu=None)

    def _assert_disabled(self, btn):
        from ui.components.factory import get_color
        self.assertEqual(btn.cget("state"), "disabled")
        self.assertEqual(str(btn.cget("cursor")), "")
        self.assertEqual(btn.cget("text_color_disabled"), get_color("colors.text.disabled", "#6B7584"))

    def test_offline_actions_use_disabled_convention(self):
        tool = self._tool()
        tool._show_offline()
        for btn in (tool.btn_open, tool.btn_claim):
            self._assert_disabled(btn)
        # Dead Open All is an outlined ghost like Claim, not a filled block.
        self.assertEqual(tool.btn_open.cget("fg_color"), tool.btn_claim.cget("fg_color"))
        self.assertEqual(tool.btn_open.cget("border_width"), 1)
        # Refresh stays live: it is how the tab re-checks for League.
        self.assertEqual(tool.btn_refresh.cget("state"), "normal")

    def test_reenabled_open_all_restores_gold_and_cursor(self):
        from ui.components.factory import get_color
        tool = self._tool()
        tool._show_offline()
        tool._render_rows([])
        self.assertEqual(tool.btn_open.cget("state"), "normal")
        self.assertEqual(str(tool.btn_open.cget("cursor")), "hand2")
        self.assertEqual(tool.btn_open.cget("fg_color"), get_color("colors.accent.gold", "#C8AA6E"))
        self.assertEqual(tool.btn_open.cget("border_width"), 0)
        self.assertEqual(str(tool.btn_claim.cget("cursor")), "hand2")

    def test_busy_never_shows_grey_text_on_gold(self):
        tool = self._tool()
        tool._render_rows([])
        tool._set_busy(True)
        for btn in (tool.btn_open, tool.btn_claim, tool.btn_refresh):
            self._assert_disabled(btn)
        self.assertNotEqual(tool.btn_open.cget("fg_color"), tool.btn_open.cget("text_color"))
        self.assertEqual(tool.btn_open.cget("border_width"), 1)
        tool._set_busy(False)
        for btn in (tool.btn_open, tool.btn_claim, tool.btn_refresh):
            self.assertEqual(btn.cget("state"), "normal")
            self.assertEqual(str(btn.cget("cursor")), "hand2")


class AboutPageEdgeTests(_TkCase):
    def _labels(self, w):
        import customtkinter as ctk
        out = []
        for c in w.winfo_children():
            if isinstance(c, ctk.CTkLabel):
                out.append(c)
            out.extend(self._labels(c))
        return out

    def test_title_and_body_share_one_edge(self):
        from ui.components import about_page
        page = about_page.AboutPage(self.root)
        self.addCleanup(page.destroy)
        page.update()
        title = next(l for l in self._labels(page) if l.cget("text") == "INFO & ABOUT")
        intro = next(l for l in self._labels(page) if l.cget("text").startswith("LeagueLoop is"))
        self.assertEqual(title.winfo_rootx(), intro.winfo_rootx())

    def test_text_wraps_to_width_not_hand_breaks(self):
        from ui.components import about_page
        page = about_page.AboutPage(self.root)
        self.addCleanup(page.destroy)
        page.update()
        for lbl in self._labels(page):
            text = lbl.cget("text")
            if text.startswith("LeagueLoop") or text.startswith("How it works"):
                self.assertLessEqual(text.count("\n"), 1, text)
                self.assertGreater(lbl.cget("wraplength"), 0)
        self.assertEqual(about_page.CARD_WRAP, about_page.TEXT_WRAP - 2 * about_page.CARD_PAD)


if __name__ == "__main__":
    unittest.main()
