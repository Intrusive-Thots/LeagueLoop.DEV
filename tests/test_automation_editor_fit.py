"""#66: automation editors size to their content (max 480, then scroll)
instead of a fixed 380x480 that left empty card above Save/Cancel."""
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


class AutomationEditorFitTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import customtkinter as ctk
            cls.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        sys.modules.pop("ui.components.automation_editor", None)
        import ui.components.automation_editor as mod
        cls.mod = mod

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def _open(self, key):
        ed = self.mod.AutomationEditor(self.root, key, _Config())
        self.addCleanup(ed.destroy)
        for _ in range(5):
            self.root.update()
        return ed

    def _footer_bottom_gap(self, ed):
        """Pixels between the Save button's bottom and the window's bottom."""
        import customtkinter as ctk
        stack, save = list(ed.outer_frame.winfo_children()), None
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if isinstance(w, ctk.CTkButton) and w.cget("text") == "Save":
                save = w
        self.assertIsNotNone(save)
        return ed.winfo_rooty() + ed.winfo_height() - (save.winfo_rooty() + save.winfo_height())

    def test_short_form_is_shorter_than_the_old_fixed_size(self):
        for key in ("skip_stats", "auto_accept"):
            ed = self._open(key)
            self.assertLess(ed.winfo_height(), self.mod.EDITOR_MAX_H, key)
            self.assertEqual(ed.winfo_width(), self.mod.EDITOR_W, key)

    def test_body_shows_all_content_without_scrolling(self):
        ed = self._open("auto_honor")
        canvas = ed.body._parent_canvas
        self.assertEqual(canvas.yview(), (0.0, 1.0))
        self.assertGreaterEqual(canvas.winfo_height(), ed.body.winfo_reqheight())
        # Footer sits at the bottom with its normal inset, not under empty card.
        self.assertLessEqual(self._footer_bottom_gap(ed), 16)

    def test_long_form_caps_at_max_and_scrolls(self):
        import customtkinter as ctk
        orig = self.mod.AutomationEditor._build_skip_stats

        def _tall(ed):
            orig(ed)
            for i in range(30):
                ctk.CTkLabel(ed.form, text=f"row {i}").pack(anchor="w")

        self.mod.AutomationEditor._build_skip_stats = _tall
        try:
            ed = self._open("skip_stats")
        finally:
            self.mod.AutomationEditor._build_skip_stats = orig
        self.assertEqual(ed.winfo_height(), self.mod.EDITOR_MAX_H)
        self.assertLess(ed.body._parent_canvas.yview()[1], 1.0)
        # Save/Cancel stay fully inside the window.
        self.assertGreaterEqual(self._footer_bottom_gap(ed), 0)


if __name__ == "__main__":
    unittest.main()
