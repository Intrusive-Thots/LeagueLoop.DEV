"""ARAM-005: live champ-select highlights must not redo Tk work on unchanged ticks.

Offline only: builds the real PriorityIconGrid / AramListWindow under the
headless display and counts cell reconfigures and badge event bindings.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

for _m in ["keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"]:
    sys.modules.setdefault(_m, MagicMock())

from ui.components.priority_grid import PriorityIconGrid
from ui.components.aram_list_window import AramListWindow

LIST = ["Kaisa", "Sion", "Yuumi", "Singed", "Leona", "XinZhao", "Ryze", "Maokai",
        "Braum", "TahmKench", "Illaoi", "Gwen", "Aurora", "Aatrox", "Ahri", "Akali"]
BENCH = ["XinZhao", "Ryze", "Maokai", "Braum", "TahmKench", "Illaoi", "Gwen", "Aurora"]
TEAM = ["Kaisa", "Sion", "Yuumi", "Leona"]
ME = "Singed"


class _Config(dict):
    def __getattr__(self, n):
        return MagicMock()

    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value, *_a, **_k):
        self[key] = value

    def save(self, *_a, **_k):
        pass


class _Counter:
    """Counts cell.configure calls and badge.bind calls across the grid."""

    def __init__(self):
        self.configure = 0
        self.bind = 0
        self.configured_cells = []

    def watch(self, grid):
        for cell, _lbl, idx in grid._icon_widgets:
            if idx < 0:
                continue
            self._wrap_configure(cell)
            badge = getattr(cell, "_status_badge", None)
            if badge is not None:
                self._wrap_bind(badge)

    def _wrap_configure(self, cell):
        if getattr(cell, "_counted_configure", False):
            return
        cell._counted_configure = True
        orig = cell.configure

        def configure(*a, **k):
            self.configure += 1
            self.configured_cells.append(getattr(cell, "_champ_name", None))
            return orig(*a, **k)

        cell.configure = configure

    def _wrap_bind(self, badge):
        if getattr(badge, "_counted_bind", False):
            return
        badge._counted_bind = True
        orig = badge.bind

        def bind(*a, **k):
            self.bind += 1
            return orig(*a, **k)

        badge.bind = bind


class _BindSpy:
    EVENTS = {"<Enter>", "<Leave>", "<ButtonPress-1>", "<B1-Motion>", "<ButtonRelease-1>"}

    """Counts Tk event bindings on any widget (catches newly created badges)."""

    def __init__(self):
        import tkinter
        self.count = 0
        self._tk = tkinter
        self._orig = tkinter.Misc.bind
        spy = self

        def bind(widget, *a, **k):
            seq = a[0] if a else k.get("sequence")
            if seq in spy.EVENTS:
                spy.count += 1
            return spy._orig(widget, *a, **k)

        tkinter.Misc.bind = bind

    def stop(self):
        self._tk.Misc.bind = self._orig


class _TkCase(unittest.TestCase):
    def setUp(self):
        try:
            import customtkinter as ctk
            self.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.root.withdraw()
        self.addCleanup(self._destroy)
        AramListWindow._last_aram_champ_select_state = None
        AramListWindow._instance = None

    def _destroy(self):
        try:
            self.root.destroy()
        except Exception:
            pass
        AramListWindow._last_aram_champ_select_state = None
        AramListWindow._instance = None

    def pump(self, n=10):
        for _ in range(n):
            self.root.update()

    def grid(self, names=None, kind="aram"):
        cfg = _Config(priority_picker={"list": list(names or LIST), "enabled": False},
                      auto_ban_list=list(names or LIST))
        g = PriorityIconGrid(self.root, cfg, None, expanded=True, list_kind=kind,
                             show_section_header=False)
        g.pack(fill="both", expand=True)
        self.pump(30)
        return g, cfg

    @staticmethod
    def kinds(grid):
        out = {}
        for cell, _lbl, idx in grid._icon_widgets:
            if idx < 0:
                continue
            badge = getattr(cell, "_status_badge", None)
            shown = bool(badge is not None and badge.winfo_exists() and badge.winfo_manager())
            out[cell._champ_name] = getattr(cell, "_highlight_kind", None) if shown or getattr(cell, "_highlight_kind", None) is None else "HIDDEN"
        return out


class HighlightDiffTests(_TkCase):
    def test_unchanged_ticks_do_no_cell_work(self):
        g, _ = self.grid()
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.pump()
        c = _Counter()
        c.watch(g)
        for _ in range(5):
            # Fresh lists each tick, as app_sidebar builds them.
            g.set_aram_champ_select_highlights(list(BENCH), ME, list(TEAM))
        # Same champions, different order / spelling: still unchanged.
        g.set_aram_champ_select_highlights(list(reversed(BENCH)), "singed", tuple(TEAM))
        self.pump()
        self.assertEqual(c.configure, 0)
        self.assertEqual(c.bind, 0)

    def test_single_champ_delta_only_touches_affected_cells(self):
        g, _ = self.grid()
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.pump()
        c = _Counter()
        c.watch(g)
        binds = _BindSpy()
        # Ryze leaves the bench (taken by someone), Aatrox appears on it.
        new_bench = [b for b in BENCH if b != "Ryze"] + ["Aatrox"]
        g.set_aram_champ_select_highlights(new_bench, ME, TEAM)
        self.pump()
        self.assertEqual(sorted(c.configured_cells), ["Aatrox", "Ryze"])
        kinds = self.kinds(g)
        self.assertIsNone(kinds["Ryze"])
        self.assertEqual(kinds["Aatrox"], "bench")
        self.assertEqual(kinds["Singed"], "me")
        # Aatrox's new badge got its 5 event bindings exactly once (CTk
        # forwards each bind to both its canvas and its inner label).
        self.assertEqual(binds.count, 10)
        binds.stop()

        # Kind change on one cell (bench -> team) rebinds nothing: the badge
        # already has its bindings for this index/champion.
        c.configured_cells.clear()
        c.configure = 0
        binds2 = _BindSpy()
        g.set_aram_champ_select_highlights([b for b in new_bench if b != "Aatrox"], ME, TEAM + ["Aatrox"])
        self.pump()
        binds2.stop()
        self.assertEqual(c.configured_cells, ["Aatrox"])
        self.assertEqual(binds2.count, 0)
        self.assertEqual(self.kinds(g)["Aatrox"], "team")

    def test_grid_rebuild_reapplies_active_highlights(self):
        g, _ = self.grid()
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.pump()
        before = self.kinds(g)
        g._render_grid()
        self.pump(40)
        self.assertEqual(self.kinds(g), before)
        self.assertEqual(before["Singed"], "me")
        self.assertEqual(before["Ryze"], "bench")
        self.assertEqual(before["Kaisa"], "team")
        # And an unchanged tick after the rebuild still does nothing, while
        # the rebuilt cells keep their highlights.
        c = _Counter()
        c.watch(g)
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.assertEqual((c.configure, c.bind), (0, 0))
        # A real change after rebuild still lands on rebuilt cells.
        g.set_aram_champ_select_highlights(BENCH + ["Ahri"], ME, TEAM)
        self.pump()
        self.assertEqual(self.kinds(g)["Ahri"], "bench")

    def test_clear_resets_cleanly_and_is_idempotent(self):
        g, _ = self.grid()
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.pump()
        g.clear_aram_champ_select_highlights()
        self.pump()
        for name, kind in self.kinds(g).items():
            self.assertIsNone(kind, name)
            cell = next(c for c, _l, i in g._icon_widgets if i >= 0 and c._champ_name == name)
            self.assertEqual(int(cell.cget("border_width")), 1, name)
        c = _Counter()
        c.watch(g)
        g.clear_aram_champ_select_highlights()
        self.assertEqual((c.configure, c.bind), (0, 0))
        # Re-applying the same state after a clear brings highlights back.
        g.set_aram_champ_select_highlights(BENCH, ME, TEAM)
        self.pump()
        self.assertEqual(self.kinds(g)["Ryze"], "bench")

    def test_display_name_list_entries_match_ddragon_keys(self):
        g, _ = self.grid(names=["Kai'Sa", "Wukong", "Nunu & Willump", "Renata Glasc", "Dr. Mundo", "Jinx"])
        g.set_aram_champ_select_highlights(["Nunu", "DrMundo"], "MonkeyKing", ["Kaisa", "Renata"])
        self.pump()
        k = self.kinds(g)
        self.assertEqual(k["Kai'Sa"], "team")
        self.assertEqual(k["Wukong"], "me")
        self.assertEqual(k["Nunu & Willump"], "bench")
        self.assertEqual(k["Renata Glasc"], "team")
        self.assertEqual(k["Dr. Mundo"], "bench")
        self.assertIsNone(k["Jinx"])

    def test_accepts_sets_and_frozensets(self):
        g, _ = self.grid()
        g.set_aram_champ_select_highlights(frozenset(BENCH), ME, set(TEAM))
        self.pump()
        self.assertEqual(self.kinds(g)["Ryze"], "bench")
        c = _Counter()
        c.watch(g)
        g.set_aram_champ_select_highlights(set(BENCH), ME, frozenset(TEAM))
        self.assertEqual((c.configure, c.bind), (0, 0))


class WindowDiffTests(_TkCase):
    def _window(self):
        cfg = _Config(priority_picker={"list": list(LIST), "enabled": False})
        w = AramListWindow.open_window(self.root, cfg, None)
        self.pump(40)
        return w

    def test_unchanged_updates_skip_apply_changed_updates_apply(self):
        w = self._window()
        AramListWindow.update_champ_select_state(BENCH, ME, TEAM)
        self.pump()
        calls = []
        orig = w._apply_live_champ_select_state
        w._apply_live_champ_select_state = lambda: (calls.append(1), orig())[1]
        for _ in range(4):
            AramListWindow.update_champ_select_state(list(BENCH), ME, list(TEAM))
        AramListWindow.update_champ_select_state(list(reversed(BENCH)), ME, TEAM)
        self.assertEqual(calls, [])
        c = _Counter()
        c.watch(w.grid_widget)
        AramListWindow.update_champ_select_state(list(BENCH), ME, list(TEAM))
        self.assertEqual((c.configure, c.bind), (0, 0))

        AramListWindow.update_champ_select_state([b for b in BENCH if b != "Gwen"], ME, TEAM)
        self.assertEqual(calls, [1])
        self.assertEqual(c.configured_cells, ["Gwen"])

    def test_cached_state_kept_for_late_opened_window(self):
        AramListWindow.update_champ_select_state(BENCH, ME, TEAM)
        AramListWindow.update_champ_select_state(list(BENCH), ME, list(TEAM))
        self.assertEqual(
            AramListWindow._last_aram_champ_select_state,
            {"bench": list(BENCH), "me": ME, "team": list(TEAM)},
        )
        w = self._window()
        kinds = self.kinds(w.grid_widget)
        self.assertEqual(kinds["Singed"], "me")
        self.assertEqual(kinds["Ryze"], "bench")

    def test_clear_then_same_state_reapplies(self):
        w = self._window()
        AramListWindow.update_champ_select_state(BENCH, ME, TEAM)
        self.pump()
        AramListWindow.clear_champ_select_state()
        self.pump()
        self.assertIsNone(self.kinds(w.grid_widget)["Ryze"])
        # Repeated clears are no-ops.
        cleared = []
        orig = w._clear_live_champ_select_state
        w._clear_live_champ_select_state = lambda: (cleared.append(1), orig())[1]
        AramListWindow.clear_champ_select_state()
        self.assertEqual(cleared, [])
        AramListWindow.update_champ_select_state(BENCH, ME, TEAM)
        self.pump()
        self.assertEqual(self.kinds(w.grid_widget)["Ryze"], "bench")

    def test_snapshot_normalizes(self):
        snap = AramListWindow._champ_select_snapshot
        self.assertEqual(snap(["Kai'Sa"], "Wukong", None), snap(frozenset(["Kaisa"]), "MonkeyKing", []))
        self.assertNotEqual(snap(["Kaisa"], None, []), snap([], None, ["Kaisa"]))


if __name__ == "__main__":
    unittest.main()
