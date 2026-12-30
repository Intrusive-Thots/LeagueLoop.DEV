"""LeagueLoop must never sit on top of a running League match.

The sidebar is a topmost companion for the League Client. When a match
starts, that same topmost window covers the loading screen and the game
unless it is taken off the screen for the duration of the match.
"""
from types import SimpleNamespace
from unittest.mock import MagicMock

from services.automation import AutomationEngine


def _engine(**attrs):
    engine = AutomationEngine(
        lcu=MagicMock(),
        assets=MagicMock(),
        config=MagicMock(),
        log_func=MagicMock(),
    )
    engine.lcu.request.return_value = SimpleNamespace(status_code=200, text="")
    engine._log = MagicMock()
    engine.window_func = MagicMock()
    engine.queue_func = MagicMock()
    engine.config.get = MagicMock(side_effect=lambda key, default=None: {
        "stealth_mode": False,
        "always_on_top": True,
        "auto_accept": False,
        "auto_requeue": False,
    }.get(key, default))
    engine._is_game_running = MagicMock(return_value=False)
    engine._is_first_tick = False
    engine.executor = MagicMock()
    engine._stop_event = MagicMock()
    engine._stop_event.is_set.return_value = True
    engine._wake_event = MagicMock()
    for key, value in attrs.items():
        setattr(engine, key, value)
    return engine


def _phase_tick(engine, phase):
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = phase
    future = MagicMock()
    future.result.return_value = response
    engine.executor.submit.return_value = future
    engine._tick()


class TestAutomationHidesDuringMatch:
    def test_entering_inprogress_hides_even_when_always_on_top_is_on(self):
        engine = _engine(last_phase="ChampSelect")
        _phase_tick(engine, "InProgress")
        engine.window_func.assert_called_with("hide_for_match")

    def test_entering_game_start_hides_for_the_loading_screen(self):
        engine = _engine(last_phase="ChampSelect")
        _phase_tick(engine, "GameStart")
        engine.window_func.assert_called_with("hide_for_match")

    def test_mid_game_startup_hides_on_the_first_tick(self):
        engine = _engine(last_phase="None", _is_first_tick=True)
        engine._is_game_running = MagicMock(return_value=True)
        _phase_tick(engine, "InProgress")
        engine.window_func.assert_called_with("hide_for_match")

    def test_reconnect_during_a_match_keeps_the_sidebar_hidden(self):
        engine = _engine(last_phase="InProgress")
        engine._is_game_running = MagicMock(return_value=True)
        phase_resp = SimpleNamespace(status_code=200, text='"Reconnect"', json=lambda: "Reconnect")
        engine.lcu.request.return_value = phase_resp
        engine._tick()
        hide_calls = [c for c in engine.window_func.call_args_list if c.args == ("hide_for_match",)]
        restore_calls = [
            c for c in engine.window_func.call_args_list
            if c.args and c.args[0] in ("restore", "restore_quiet", "show")
        ]
        assert hide_calls, "reconnect must keep LeagueLoop off the game window"
        assert not restore_calls

    def test_process_inferred_match_hides_when_lcu_is_down(self):
        engine = _engine(last_phase="None")
        engine.lcu.is_connected = False
        engine._is_game_running = MagicMock(return_value=True)
        engine._last_disconnect_log = 0.0
        engine.running = True
        engine._stop_event = MagicMock()
        engine._stop_event.wait.return_value = True
        engine.lcu.connect.return_value = False
        engine._loop()
        engine.window_func.assert_called_with("hide_for_match")

    def test_match_end_restores_the_sidebar(self):
        engine = _engine(last_phase="InProgress")
        _phase_tick(engine, "EndOfGame")
        engine.window_func.assert_called_with("restore")

    def test_match_end_with_stealth_restores_quietly(self):
        engine = _engine(last_phase="InProgress")
        engine.config.get = MagicMock(side_effect=lambda key, default=None: {
            "stealth_mode": True,
            "always_on_top": True,
        }.get(key, default))
        _phase_tick(engine, "WaitingForStats")
        engine.window_func.assert_called_with("restore_quiet")

    def test_champ_select_does_not_hide_the_sidebar(self):
        engine = _engine(last_phase="ReadyCheck")
        session = MagicMock()
        session.status_code = 200
        session.json.return_value = {"actions": [], "benchChampions": []}
        phase = MagicMock()
        phase.status_code = 200
        phase.json.return_value = "ChampSelect"
        future_phase = MagicMock()
        future_phase.result.return_value = phase
        future_session = MagicMock()
        future_session.result.return_value = session
        engine.executor.submit.side_effect = [future_phase, future_session]
        engine._tick()
        hide_calls = [c for c in engine.window_func.call_args_list if c.args == ("hide_for_match",)]
        assert not hide_calls


class _FakeWindow:
    """Stand-in for LeagueLoopApp so window-state tests do not need a display."""

    def __init__(self, always_on_top=True, manually_hidden=False, visible=True):
        self._attrs = {"-topmost": True}
        self._manually_hidden = manually_hidden
        self._hidden_for_match = False
        self._visible_before_match = True
        self._withdrawn = not visible
        self._iconic = False
        self.lift_calls = 0
        self.focus_calls = 0
        self.config = MagicMock()
        self.config.get = MagicMock(side_effect=lambda key, default=None: {
            "always_on_top": always_on_top,
            "stealth_mode": False,
        }.get(key, default))
        self.mini_player = SimpleNamespace(
            withdrawn=False,
            hide=lambda: setattr(self.mini_player, "withdrawn", True),
            show=lambda: setattr(self.mini_player, "withdrawn", False),
            attributes=lambda *a, **k: None,
        )
        self._child_windows = []

    def attributes(self, key, value=None):
        if value is None:
            return self._attrs.get(key)
        self._attrs[key] = value
        return None

    def withdraw(self):
        self._withdrawn = True

    def deiconify(self):
        self._withdrawn = False
        self._iconic = False

    def lift(self):
        self.lift_calls += 1

    def focus_force(self):
        self.focus_calls += 1

    def state(self, newstate=None):
        if newstate is not None:
            self._iconic = newstate == "iconic"
            if newstate == "normal":
                self._withdrawn = False
            return None
        if self._withdrawn:
            return "withdrawn"
        if self._iconic:
            return "iconic"
        return "normal"

    def winfo_children(self):
        return list(self._child_windows)

    def winfo_id(self):
        return 1

    def winfo_viewable(self):
        return not self._withdrawn

    def update_idletasks(self):
        return None


def _apply(window, state):
    from core.main import LeagueLoopApp
    for name in (
        "_hwnd",
        "_set_topmost",
        "_saved_always_on_top",
        "_window_state_name",
        "_hide_owned_windows_for_match",
        "_hide_windows_for_match",
        "_restore_owned_windows_after_match",
        "_restore_windows_after_match",
        "_handle_window_state",
    ):
        setattr(window, name, getattr(LeagueLoopApp, name).__get__(window, LeagueLoopApp))
    window._handle_window_state(state)


class TestWindowHandlerDuringMatch:
    def test_hide_for_match_drops_topmost_and_does_not_steal_focus(self):
        window = _FakeWindow(always_on_top=True)
        _apply(window, "hide_for_match")
        assert window._hidden_for_match is True
        assert window.attributes("-topmost") is False
        assert window.state() == "withdrawn"
        assert window.lift_calls == 0
        assert window.focus_calls == 0
        assert window.mini_player.withdrawn is True

    def test_restore_after_match_returns_always_on_top_without_focus_steal(self):
        window = _FakeWindow(always_on_top=True)
        _apply(window, "hide_for_match")
        assert window.state() == "withdrawn"
        _apply(window, "restore")
        assert window._hidden_for_match is False
        assert window.state() != "withdrawn"
        assert window.attributes("-topmost") is True
        assert window.focus_calls == 0

    def test_restore_honors_always_on_top_off(self):
        window = _FakeWindow(always_on_top=False)
        window._attrs["-topmost"] = True
        _apply(window, "hide_for_match")
        _apply(window, "restore")
        assert window.attributes("-topmost") is False

    def test_tray_hidden_window_stays_hidden_after_the_match(self):
        window = _FakeWindow(always_on_top=True, manually_hidden=True, visible=False)
        _apply(window, "hide_for_match")
        assert window._hidden_for_match is True
        assert window.state() == "withdrawn"
        _apply(window, "restore")
        assert window._manually_hidden is True
        assert window.state() == "withdrawn"

    def test_user_minimized_window_stays_minimized_after_the_match(self):
        window = _FakeWindow(always_on_top=True)
        window._iconic = True
        _apply(window, "hide_for_match")
        assert window._hidden_for_match is True
        _apply(window, "restore")
        assert window.state() == "iconic"
        assert window.focus_calls == 0

    def test_show_during_a_match_does_not_cover_the_game(self):
        window = _FakeWindow(always_on_top=True)
        _apply(window, "hide_for_match")
        _apply(window, "show")
        assert window.state() == "withdrawn"
        assert window.attributes("-topmost") is False
        assert window.lift_calls == 0
