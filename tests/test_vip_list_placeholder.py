"""#57: the Friend Auto-Join VIP list entry shows its example hint when empty,
and the save path still stores exactly what was typed (never the hint)."""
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


class VipListPlaceholderTests(unittest.TestCase):
    def _open(self, cfg):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        sys.modules.pop("ui.components.automation_editor", None)
        from ui.components.automation_editor import AutomationEditor
        ed = AutomationEditor(root, "auto_join", cfg)
        ed.destroy = lambda: None  # keep widgets alive for assertions after save
        root.update_idletasks()
        return ed

    def test_empty_list_shows_placeholder(self):
        ed = self._open(_Config())
        entry = ed._vip_list_entry
        self.assertIsNone(entry.cget("textvariable"))
        self.assertEqual(entry._entry.get(), "e.g. Faker, Doublelift...")
        self.assertTrue(entry._placeholder_text_active)

    def test_empty_save_does_not_store_hint(self):
        cfg = _Config()
        ed = self._open(cfg)
        ed._on_save()
        self.assertEqual(cfg.get("vip_invite_list"), "")

    def test_saved_list_prefills_and_round_trips(self):
        cfg = _Config(vip_invite_list="Faker, Caps")
        ed = self._open(cfg)
        entry = ed._vip_list_entry
        self.assertFalse(entry._placeholder_text_active)
        self.assertEqual(entry.get(), "Faker, Caps")
        entry.insert("end", ", Doublelift ")
        ed._on_save()
        self.assertEqual(cfg.get("vip_invite_list"), "Faker, Caps, Doublelift")


if __name__ == "__main__":
    unittest.main()
