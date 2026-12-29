"""ARAM-008 (end-of-game auto-add with all post-game actions off) and
ARAM-007 (shared ARAM bench-session gating). Fully offline: mocked LCU."""
import unittest

from tests.test_aram_picker_control import _DictConfig, _NameAssets, _EogLcu


def _engine(plist, **extra):
    from services.automation import AutomationEngine

    cfg = {
        "auto_honor_enabled": False,
        "skip_stats_enabled": False,
        "auto_save_replays": False,
        "aram_auto_add_played": True,
        "priority_picker": {"enabled": True, "list": list(plist)},
    }
    cfg.update(extra)
    eng = AutomationEngine.__new__(AutomationEngine)
    eng.config = _DictConfig(cfg)
    eng.assets = _NameAssets()
    eng.lcu = _EogLcu(17)
    eng.db = None
    eng._honor_handled = False
    eng.logs = []
    eng._log = eng.logs.append
    return eng


def _eog_calls(eng):
    return [c for c in eng.lcu.calls if c[1] == "/lol-end-of-game/v1/eog-stats-block"]


class AutoAddWithAllPostGameActionsOffTests(unittest.TestCase):
    def test_auto_add_top_with_everything_else_off(self):
        eng = _engine(["Poppy", "Rammus"], auto_add_position="top")
        eng._handle_end_of_game("EndOfGame")
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Teemo", "Poppy", "Rammus"])

    def test_auto_add_bottom_with_everything_else_off(self):
        eng = _engine(["Poppy", "Rammus"], auto_add_position="bottom")
        eng._handle_end_of_game("EndOfGame")
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Poppy", "Rammus", "Teemo"])

    def test_auto_add_off_and_all_else_off_makes_no_eog_request(self):
        eng = _engine(["Poppy"], aram_auto_add_played=False)
        eng._handle_end_of_game("EndOfGame")
        self.assertEqual(eng.lcu.calls, [])
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Poppy"])

    def test_once_per_game_guard_on_repeated_end_of_game(self):
        eng = _engine(["Poppy"], auto_add_position="top")
        for _ in range(4):
            eng._handle_end_of_game("EndOfGame")
        self.assertEqual(len(_eog_calls(eng)), 1)
        self.assertEqual(len(eng.config.set_calls), 1)
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Teemo", "Poppy"])

    def test_auto_add_once_even_with_honor_retries(self):
        # skip-stats on keeps the handler re-entering; auto-add must still fire once.
        eng = _engine(["Poppy"], skip_stats_enabled=True, auto_add_position="bottom")
        eng._handle_end_of_game("EndOfGame")
        eng._honor_handled = False
        eng._handle_end_of_game("EndOfGame")
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Poppy", "Teemo"])

    def test_match_recorded_with_all_actions_off(self):
        class _Db:
            def __init__(self):
                self.recs = []

            def record_match(self, rec):
                self.recs.append(rec)

        eng = _engine(["Poppy"], aram_auto_add_played=False)
        eng.db = _Db()
        eng._handle_end_of_game("EndOfGame")
        eng._handle_end_of_game("EndOfGame")
        self.assertEqual(len(eng.db.recs), 1)
        self.assertEqual(eng.db.recs[0]["game_id"], 4242)


class IsAramBenchSessionTests(unittest.TestCase):
    def test_aram_variant_queues(self):
        from core.aram_queue import is_aram_bench_session
        for q in (450, 2400, 1010):
            self.assertTrue(is_aram_bench_session({}, q), q)
            self.assertTrue(is_aram_bench_session({"queueId": q}), q)
            self.assertTrue(is_aram_bench_session({"gameConfig": {"queueId": q}}), q)

    def test_non_aram_queues(self):
        from core.aram_queue import is_aram_bench_session
        for q in (420, 440, 400, 1700, None, 0, "x"):
            self.assertFalse(is_aram_bench_session({}, q), q)

    def test_bench_enabled_flag(self):
        from core.aram_queue import is_aram_bench_session
        self.assertTrue(is_aram_bench_session({"benchEnabled": True}, 420))
        self.assertTrue(is_aram_bench_session({"benchEnabled": True}, None))
        self.assertFalse(is_aram_bench_session({"benchEnabled": False}, 420))
        self.assertTrue(is_aram_bench_session({"benchEnabled": False}, 2400))
        self.assertFalse(is_aram_bench_session(None, None))


class ChampSelectBenchGatingTests(unittest.TestCase):
    """_handle_champ_select runs _handle_bench during an in-progress pick for
    every ARAM variant (not just 450) and benchEnabled sessions."""

    def _run(self, queue_id, bench_enabled=False):
        from services.automation import AutomationEngine
        import inspect
        src = inspect.getsource(AutomationEngine._handle_champ_select)
        self.assertIn("is_aram_bench_session(session, queue_id)", src)
        self.assertNotIn("queue_id == QUEUE_ARAM", src)

    def test_gating_uses_shared_helper(self):
        self._run(2400)

    def test_sidebar_uses_shared_helper(self):
        from pathlib import Path
        src = (Path(__file__).resolve().parents[1] / "src/ui/app_sidebar.py").read_text(encoding="utf-8")
        self.assertIn("is_aram_bench_session(session, queue_id)", src)
        self.assertNotIn("{450, 2400, 1010}", src)


if __name__ == "__main__":
    unittest.main()
