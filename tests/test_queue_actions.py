"""#63/#64: the queue row offers Cancel (not Dodge), and champ-select Dodge
is a danger action that needs a second click before it quits the client.
#65: whichever phase action is showing sits above the quick-icon row."""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class _Cfg(dict):
    def get(self, k, d=None):
        return dict.get(self, k, d)

    def set(self, k, v, *a, **kw):
        self[k] = v

    def save(self, *a, **k):
        pass

    def __getattr__(self, n):
        return MagicMock()


class _SyncThread:
    def __init__(self, target=None, daemon=None, **kw):
        self._target = target

    def start(self):
        self._target()


class QueueActionTests(unittest.TestCase):
    # One sidebar for the whole class: the Windows suite is sensitive to how
    # many sidebars (and their scrollable frames) get built and torn down.
    @classmethod
    def setUpClass(cls):
        try:
            import customtkinter as ctk
            cls.root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        for m in ("keyboard", "pywinctl", "win32gui", "win32con", "win32api", "pystray"):
            sys.modules.setdefault(m, MagicMock())
        cls.root.geometry("300x1000+0+0")
        cls.root._on_close = lambda: None
        from ui.app_sidebar import SidebarWidget
        cls.sb = SidebarWidget(cls.root, lambda *a: None, _Cfg(), lcu=None, assets=None, scraper=None)
        cls.sb.pack(fill="both", expand=True)
        cls.sb.update_action_log = MagicMock()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.sb.lcu = None
        self.sb._hide_quick_actions(show_find_match=True)
        self._pump()

    def _pump(self):
        for _ in range(5):
            self.root.update()

    def _gridded(self, w):
        return bool(w.winfo_manager())

    def test_queue_row_is_requeue_and_cancel(self):
        self.sb._show_quick_actions(show_requeue=True)
        self._pump()
        self.assertTrue(self._gridded(self.sb.requeue_button))
        self.assertTrue(self._gridded(self.sb.cancel_queue_button))
        self.assertFalse(self._gridded(self.sb.dodge_button))
        self.assertEqual(self.sb.cancel_queue_button.winfo_height(), self.sb.requeue_button.winfo_height())

    def test_champ_select_row_is_dodge_only(self):
        self.sb._show_quick_actions(show_requeue=False)
        self._pump()
        self.assertTrue(self._gridded(self.sb.dodge_button))
        self.assertFalse(self._gridded(self.sb.requeue_button))
        self.assertFalse(self._gridded(self.sb.cancel_queue_button))

    def test_cancel_deletes_the_search(self):
        lcu = MagicMock()
        lcu.request.return_value = MagicMock(status_code=204)
        self.sb.lcu = lcu
        with patch("ui.app_sidebar.threading.Thread", _SyncThread):
            self.sb._cancel_queue()
        lcu.request.assert_called_once_with("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")

    def test_dodge_needs_two_clicks(self):
        lcu = MagicMock()
        self.sb.lcu = lcu
        self.sb._show_quick_actions(show_requeue=False)
        with patch("ui.app_sidebar.threading.Thread", _SyncThread):
            self.sb._force_dodge()
            lcu.request.assert_not_called()
            self.assertEqual(self.sb.dodge_button.cget("text"), "Click again to dodge")
            self.sb._force_dodge()
        lcu.request.assert_called_once_with("POST", "/process-control/v1/process/quit")
        self.assertEqual(self.sb.dodge_button.cget("text"), "Dodge")

    def test_dodge_disarms_when_the_row_changes(self):
        lcu = MagicMock()
        self.sb.lcu = lcu
        self.sb._show_quick_actions(show_requeue=False)
        self.sb._force_dodge()
        self.sb._hide_quick_actions(show_find_match=False)
        self.assertFalse(self.sb._dodge_armed)
        self.assertEqual(self.sb.dodge_button.cget("text"), "Dodge")
        self.sb._show_quick_actions(show_requeue=False)
        self.sb._force_dodge()  # first click after a phase change only arms again
        lcu.request.assert_not_called()


    # #65: every phase action takes Find Match's slot, above the quick-icon row.
    def _assert_above_icons(self, widget):
        self._pump()
        order = self.sb.queue_actions_container.pack_slaves()
        self.assertIn(widget, order)
        self.assertIn(self.sb.quick_icon_bar, order)
        self.assertLess(order.index(widget), order.index(self.sb.quick_icon_bar))
        self.assertLess(widget.winfo_y(), self.sb.quick_icon_bar.winfo_y())

    def test_find_match_sits_above_the_icon_row(self):
        self._assert_above_icons(self.sb.btn_find_match)

    def test_queue_row_takes_find_match_slot(self):
        self.sb._show_quick_actions(show_requeue=True)
        self._assert_above_icons(self.sb.quick_actions_frame)

    def test_dodge_row_takes_find_match_slot(self):
        self.sb._show_quick_actions(show_requeue=False)
        self._assert_above_icons(self.sb.quick_actions_frame)

    def test_play_again_takes_find_match_slot(self):
        self.sb._show_play_again()
        self._assert_above_icons(self.sb.play_again_button)
        self.assertFalse(bool(self.sb.quick_actions_frame.winfo_manager()))

if __name__ == "__main__":
    unittest.main()
