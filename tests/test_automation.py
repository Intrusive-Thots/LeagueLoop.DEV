import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

# AutomationLogic seems to be an old class name. The actual class is AutomationEngine.
from services.automation import AutomationEngine


def _engine(**attrs):
    """A real AutomationEngine with mocked collaborators.

    These tests used to build the engine with `__new__` and then hand-set the
    handful of attributes each one happened to touch. Any field added to
    `__init__` -- `_sniper_overridden`, say -- then broke twenty tests with an
    AttributeError that pointed at the guard rather than at the fixture, and a
    guard reading a field `__init__` never set would have passed here anyway.

    `AutomationEngine.__init__` starts no thread and opens no socket, so the
    real constructor is both safe and free to run.
    """
    engine = AutomationEngine(
        lcu=MagicMock(),
        assets=MagicMock(),
        config=MagicMock(),
        log_func=MagicMock(),
    )
    # `_act` now checks the client's answer instead of discarding it, so a bare
    # MagicMock response fails the `200 <= code < 300` comparison with a
    # TypeError. Hand back something shaped like the real thing; a test that
    # cares about rejection can set its own.
    engine.lcu.request.return_value = SimpleNamespace(status_code=200, text="")
    engine._log = MagicMock()
    for key, value in attrs.items():
        setattr(engine, key, value)
    return engine


class TestAutomationEngineReadyCheck(unittest.TestCase):
    def setUp(self):
        # Instantiate without calling __init__ in case the signature is unknown
        self.logic = _engine()
        self.logic.ready_check_accepted = False
        self.logic.toast_func = MagicMock()
        self.logic.ready_check_start = None
        self.logic.ready_check_delay = 2.0
        self.logic.poro_snack_func = None
        self.logic._accept_timer = None
        self.logic.queue_func = MagicMock()
        self.logic.running = True

    def test_handle_ready_check_not_in_progress(self):
        # Call with a phase that is not "ReadyCheck"
        self.logic._handle_ready_check("Lobby")

        # api.request should not be called
        self.logic.lcu.request.assert_not_called()
        self.logic._log.assert_not_called()

    @patch("threading.Timer")
    @patch("time.time", return_value=100)
    def test_handle_ready_check_in_progress_status_200(self, mock_time, mock_timer):
        self.logic.config.get.return_value = True # auto_accept
        mock_timer_instance = MagicMock()
        mock_timer.return_value = mock_timer_instance

        # Call with "ReadyCheck" - starts timer
        self.logic._handle_ready_check("ReadyCheck")

        # Get the callback function passed to Timer
        callback = mock_timer.call_args[0][1]

        # Execute the callback directly to simulate timer firing
        callback()

        # Verify the api request was made with correct arguments
        self.logic.lcu.request.assert_called_once_with("POST", "/lol-matchmaking/v1/ready-check/accept", None)

        # Verify logging was triggered
        self.logic._log.assert_called_once_with("Ready Check Accepted!")

    @patch("threading.Timer")
    @patch("time.time", return_value=100)
    def test_handle_ready_check_in_progress_status_204(self, mock_time, mock_timer):
        self.logic.config.get.return_value = True # auto_accept
        mock_timer_instance = MagicMock()
        mock_timer.return_value = mock_timer_instance

        # Call with "ReadyCheck" - starts timer
        self.logic._handle_ready_check("ReadyCheck")

        # Get the callback function passed to Timer
        callback = mock_timer.call_args[0][1]

        # Execute the callback directly to simulate timer firing
        callback()

        # Verify the api request was made
        self.logic.lcu.request.assert_called_once_with("POST", "/lol-matchmaking/v1/ready-check/accept", None)

        # Verify logging was triggered
        self.logic._log.assert_called_once_with("Ready Check Accepted!")

    def test_handle_ready_check_in_progress_other_status(self):
        # Test when auto_accept is false
        self.logic.config.get.return_value = False # auto_accept

        # Call with "ReadyCheck"
        self.logic._handle_ready_check("ReadyCheck")

        # Verify the api request was NOT made
        self.logic.lcu.request.assert_not_called()

        # Verify logging was NOT triggered
        self.logic._log.assert_not_called()


class TestAutomationEngineWindowState(unittest.TestCase):
    """Tests for window state transitions including stealth mode."""

    def _make_engine(self, stealth=False):
        engine = _engine()
        engine.config.get = MagicMock(side_effect=lambda key, default=None: {
            "stealth_mode": stealth,
            "auto_accept": False,
            "auto_requeue": False,
        }.get(key, default))
        engine.assets = MagicMock()
        engine.window_func = MagicMock()
        engine.log = MagicMock()
        engine._log = MagicMock()
        engine.stop_func = None
        engine.stats_func = None
        engine.toast_func = None
        engine.running = True
        engine.paused = False
        engine.setup_done = False
        engine._skin_equipped = False
        engine._requeue_handled = False
        engine._stop_event = MagicMock()
        engine.executor = MagicMock()
        engine._last_error_times = {}
        engine.last_phase = "None"
        engine.current_queue_id = None
        engine.queue_func = MagicMock()
        engine.discord_rpc = MagicMock()
        engine.ready_check_start = None
        engine.ready_check_delay = None
        engine.ready_check_accepted = False
        engine._last_countdown_log = None
        engine._last_disconnect_log = 0.0
        engine._last_priority_swap = 0.0
        engine._last_search_state_time = 0.0
        engine._cached_search_state = None
        engine._accept_timer = None
        engine._honor_handled = False
        engine._is_game_running = MagicMock(return_value=False)
        return engine

    def test_stealth_off_sends_restore(self):
        """When stealth_mode is OFF, transitioning from InProgress → EndOfGame calls restore."""
        engine = self._make_engine(stealth=False)
        engine.last_phase = "InProgress"

        # Simulate phase data
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = "EndOfGame"
        mock_future = MagicMock()
        mock_future.result.return_value = mock_response
        engine.executor.submit.return_value = mock_future

        engine._is_first_tick = False
        engine._game_pid = None
        engine._tick()

        engine.window_func.assert_called_with("restore")

    def test_stealth_on_sends_restore_quiet(self):
        """When stealth_mode is ON, transitioning from InProgress → EndOfGame calls restore_quiet."""
        engine = self._make_engine(stealth=True)
        engine.last_phase = "InProgress"

        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = "EndOfGame"
        mock_future = MagicMock()
        mock_future.result.return_value = mock_response
        engine.executor.submit.return_value = mock_future

        engine._is_first_tick = False
        engine._game_pid = None
        engine._tick()

        engine.window_func.assert_called_with("restore_quiet")

    def test_inprogress_always_minimizes(self):
        """Entering InProgress hides LeagueLoop so it cannot cover the game."""
        for stealth in (True, False):
            engine = self._make_engine(stealth=stealth)
            engine.last_phase = "ChampSelect"
            engine._is_first_tick = False
            engine._is_game_running = MagicMock(return_value=False)

            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.json.return_value = "InProgress"
            mock_future = MagicMock()
            mock_future.result.return_value = mock_response
            engine.executor.submit.return_value = mock_future

            engine._tick()

            engine.window_func.assert_called_with("hide_for_match")


class TestAutomationEnginePrioritySniper(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine._last_priority_swap = 0.0
        engine._last_priority_swap_target_id = 0
        return engine

    @patch("time.time", return_value=100)
    def test_priority_sniper_no_list(self, mock_time):
        engine = self._make_engine()
        session = {"benchChampions": [{"championId": 1}]}
        engine._perform_priority_sniper(session, [])
        engine.lcu.request.assert_not_called()

    @patch("time.time", return_value=100)
    def test_priority_sniper_no_bench(self, mock_time):
        engine = self._make_engine()
        session = {"benchChampions": []}
        engine._perform_priority_sniper(session, ["Teemo"])
        engine.lcu.request.assert_not_called()

    @patch("time.time", return_value=100)
    def test_priority_sniper_swap_better_champ(self, mock_time):
        engine = self._make_engine()
        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "championId": 10}],
            "benchChampions": [{"championId": 20}, {"championId": 30}]
        }
        engine.assets.get_champ_name.side_effect = lambda cid: {10: "Garen", 20: "Teemo", 30: "Yasuo"}.get(cid, "")

        # Yasuo is higher priority than Teemo, and Teemo is higher than Garen
        priority_list = ["Yasuo", "Teemo", "Garen"]

        engine._perform_priority_sniper(session, priority_list)

        # Should swap to Yasuo (30)
        engine.lcu.request.assert_called_once_with("POST", "/lol-champ-select/v1/session/bench/swap/30", None)
        self.assertEqual(engine._last_priority_swap, 100)
        # The skin guard must clear so a skin is re-equipped for the new
        # champion. It used to be a per-champion id (`_skin_equipped_for_champ_id`);
        # it is now a flag reset whenever the champion changes, which the
        # bench swap is one case of.
        self.assertFalse(engine._skin_equipped)

    @patch("time.time", return_value=100)
    def test_priority_sniper_no_better_champ(self, mock_time):
        engine = self._make_engine()
        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "championId": 10}],
            "benchChampions": [{"championId": 20}, {"championId": 30}]
        }
        engine.assets.get_champ_name.side_effect = lambda cid: {10: "Garen", 20: "Teemo", 30: "Yasuo"}.get(cid, "")

        # Garen is the highest priority, no need to swap
        priority_list = ["Garen", "Teemo", "Yasuo"]

        engine._perform_priority_sniper(session, priority_list)
        engine.lcu.request.assert_not_called()

    @patch("time.time", return_value=100)
    def test_priority_sniper_cooldown(self, mock_time):
        engine = self._make_engine()
        from core.constants import PRIORITY_SWAP_COOLDOWN
        engine._last_priority_swap = 100 - (PRIORITY_SWAP_COOLDOWN - 0.5) # Still in cooldown
        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "championId": 10}],
            "benchChampions": [{"championId": 30}]
        }
        engine.assets.get_champ_name.side_effect = lambda cid: {10: "Garen", 30: "Yasuo"}.get(cid, "")
        priority_list = ["Yasuo", "Garen"]

        engine._perform_priority_sniper(session, priority_list)
        engine.lcu.request.assert_not_called()


class TestAutomationEngineDraftAssistant(unittest.TestCase):
    def _make_engine(self):
        from services.draft.priority_engine import PriorityEngine
        engine = _engine()
        engine.assets.name_to_id = {"yasuo": 30, "teemo": 20, "garen": 10}
        engine.assets.get_champ_name = lambda cid: {30: "Yasuo", 20: "Teemo", 10: "Garen"}.get(cid, "")
        engine.draft_engine = PriorityEngine(config_manager=engine.config, asset_manager=engine.assets)
        engine.log = MagicMock()
        engine._log = MagicMock()
        engine._last_draft_action_time = 0.0
        return engine

    @patch("time.time", return_value=100)
    def test_draft_assistant_teammate_respect_ban(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {
            "auto_ban_enabled": True,
            "ban_priority_MIDDLE": [30, 20],
            "ban_list": [30, 20],
            "auto_ban_respect_hovers": True,
            "auto_lock_in": False,
        }.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle"}, {"cellId": 2, "championPickIntent": 30}], # Teammate hovering Yasuo
            "bannedChampions": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "ban", "id": 5, "championId": 0}]]
        }

        engine._perform_draft_assistant(session)

        # Yasuo is hovered, so it should skip Yasuo and hover Teemo
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 20})
        self.assertEqual(engine._last_draft_action_time, 100)

    @patch("time.time", return_value=100)
    def test_draft_assistant_teammate_respect_ban_champion_id(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {
            "auto_ban_enabled": True,
            "ban_priority_MIDDLE": [30, 20],
            "ban_list": [30, 20],
            "auto_ban_respect_hovers": True,
            "auto_lock_in": False,
        }.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle"}, {"cellId": 2, "championId": 30}], # Teammate hovering Yasuo via championId
            "bannedChampions": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "ban", "id": 5, "championId": 0}]]
        }

        engine._perform_draft_assistant(session)

        # Yasuo is hovered, so it should skip Yasuo and hover Teemo
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 20})
        self.assertEqual(engine._last_draft_action_time, 100)

    @patch("time.time", return_value=100)
    def test_draft_assistant_fallback_pick(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {
            "priority_MIDDLE": [10, 30],
            "priority_list": [10, 30],
            "auto_hover": True,
            "auto_lock_in": False,
        }.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle"}],
            "bannedChampions": [10], # Garen is banned
            "theirTeam": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "pick", "id": 5, "championId": 0}]]
        }

        engine._perform_draft_assistant(session)

        # Garen is banned, should pick Yasuo
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 30})
        self.assertEqual(engine._last_draft_action_time, 100)

    @patch("time.time", return_value=100)
    def test_draft_assistant_auto_lock_pick(self, mock_time):
        engine = self._make_engine()
        # Ensure sufficient time has passed since last action
        engine._last_draft_action_time = 0.0
        engine.config.get.side_effect = lambda key, default="": {
            "priority_MIDDLE": [30],
            "priority_list": [30],
            "auto_hover": True,
            "auto_lock_in": True,
        }.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle"}],
            "bannedChampions": [],
            "theirTeam": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "pick", "id": 5, "championId": 30}]] # Already hovering Yasuo
        }

        engine._perform_draft_assistant(session)

        # Should lock in Yasuo
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 30, "completed": True})
        self.assertEqual(engine._last_draft_action_time, 100)

    @patch("time.time", return_value=100)
    def test_draft_assistant_teammate_respect_pick(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {
            "priority_MIDDLE": [30, 20],
            "priority_list": [30, 20],
            "auto_hover": True,
            "auto_lock_in": False,
        }.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle"}, {"cellId": 2, "championPickIntent": 30}], # Teammate hovering Yasuo
            "bannedChampions": [],
            "theirTeam": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "pick", "id": 5, "championId": 0}]]
        }

        engine._perform_draft_assistant(session)

        # Yasuo is hovered by teammate, so it should skip Yasuo and hover Teemo (20)
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 20})
        self.assertEqual(engine._last_draft_action_time, 100)


class TestAutomationEngineArenaSynergy(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine.assets.name_to_id = {"yasuo": 30, "teemo": 20, "garen": 10, "yone": 40}
        engine.assets.get_champ_name = lambda cid: {30: "Yasuo", 20: "Teemo", 10: "Garen", 40: "Yone"}.get(cid, "")
        engine.log = MagicMock()
        engine._log = MagicMock()
        engine._last_synergy_patch = 0.0
        return engine

    @patch("time.time", return_value=100)
    def test_arena_synergy_ban(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {"arena_ban": "teemo", "auto_lock_in": False}.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1}],
            "bannedChampions": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "ban", "id": 5, "championId": 0}]]
        }

        engine._perform_arena_synergy(session)

        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 20})
        self.assertEqual(engine._last_synergy_patch, 100)

    @patch("time.time", return_value=100)
    def test_arena_synergy_ban_already_banned(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {"arena_ban": "teemo", "auto_lock_in": False}.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1}],
            "bannedChampions": [20], # Teemo is already banned
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "ban", "id": 5, "championId": 0}]]
        }

        engine._perform_arena_synergy(session)

        engine.lcu.request.assert_not_called()

    @patch("time.time", return_value=100)
    def test_arena_synergy_pick_fallback(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {"arena_pairs": [{"enabled": True, "teammate": "yasuo", "me": ["garen", "teemo"]}], "arena_auto_lock": False}.get(key, default)

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1}, {"cellId": 2, "championId": 30}], # Teammate picked Yasuo
            "bannedChampions": [10], # Garen is banned
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "pick", "id": 5, "championId": 0}]]
        }

        engine._perform_arena_synergy(session)

        # Garen is banned, so should hover Teemo
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 20})
        self.assertEqual(engine._last_synergy_patch, 100)

    @patch("time.time", return_value=100)
    def test_arena_synergy_pick_auto_lock(self, mock_time):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default="": {"arena_pairs": [{"enabled": True, "teammate": "yasuo", "me": ["yone"]}], "arena_auto_lock": True}.get(key, default)
        engine._last_synergy_patch = 0.0
        engine._synergy_patch_time = 0.0

        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1}, {"cellId": 2, "championId": 30}], # Teammate picked Yasuo
            "bannedChampions": [],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "pick", "id": 5, "championId": 40}]] # Already hovering Yone
        }

        engine._perform_arena_synergy(session)

        # Should auto lock Yone
        engine.lcu.request.assert_called_once_with("PATCH", "/lol-champ-select/v1/session/actions/5", {"championId": 40, "completed": True})
        self.assertEqual(engine._last_synergy_patch, 100)


class TestAutomationEngineAutoHonor(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine._honor_handled = False
        return engine

    def test_auto_honor_disabled(self):
        engine = self._make_engine()
        engine.config.get.return_value = False
        engine._handle_end_of_game("EndOfGame")
        engine.lcu.request.assert_not_called()

    def test_auto_honor_handled(self):
        engine = self._make_engine()
        engine.config.get.return_value = True
        engine._honor_handled = True
        engine._handle_end_of_game("EndOfGame")
        engine.lcu.request.assert_not_called()

    def test_auto_honor_no_teammates(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True}.get(key, default)

        # Mock API responses
        mock_eog = MagicMock()
        mock_eog.status_code = 200
        mock_eog.json.return_value = {
            "gameId": 1234,
            "localPlayer": {"puuid": "player-1"},
            "teams": [
                {"isPlayerTeam": True, "players": [{"puuid": "player-1"}]} # Only me on team
            ]
        }
        engine.lcu.request.return_value = mock_eog

        engine._handle_end_of_game("EndOfGame")
        self.assertTrue(engine._honor_handled)

        # Only EOG fetched, no honor posted
        engine.lcu.request.assert_called_once_with("GET", "/lol-end-of-game/v1/eog-stats-block", silent=True)

    def test_auto_honor_success_best_kda(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "best_kda"}.get(key, default)

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.json.return_value = {
                    "gameId": 1234,
                    "localPlayer": {"puuid": "player-1"},
                    "teams": [
                        {"isPlayerTeam": True, "players": [
                            {"puuid": "player-1"},
                            {"puuid": "player-2", "summonerId": 2, "stats": {"CHAMPIONS_KILLED": 1, "ASSISTS": 1, "NUM_DEATHS": 2}}, # KDA: 1.0
                            {"puuid": "player-3", "summonerId": 3, "stats": {"CHAMPIONS_KILLED": 5, "ASSISTS": 5, "NUM_DEATHS": 1}}  # KDA: 10.0 (Best)
                        ]}
                    ]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.json.return_value = [] # No friends
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                # POST request to honor player
                pass
            return mock

        engine.lcu.request.side_effect = mock_request

        engine._handle_end_of_game("EndOfGame")

        engine.lcu.request.assert_any_call("POST", "/lol-honor-v2/v1/honor-player", {
            "gameId": 1234,
            "honorCategory": "HEART",
            "honorType": "HEART",
            "summonerId": 3,
            "puuid": "player-3"
        })

    def test_auto_honor_friend_priority(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "mvp"}.get(key, default)

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.json.return_value = {
                    "gameId": 1234,
                    "localPlayer": {"puuid": "player-1"},
                    "teams": [
                        {"isPlayerTeam": True, "players": [
                            {"puuid": "player-1"},
                            {"puuid": "player-2", "summonerId": 2, "stats": {"CHAMPIONS_KILLED": 10, "ASSISTS": 10}}, # Best MVP score
                            {"puuid": "friend-1", "summonerId": 3, "stats": {"CHAMPIONS_KILLED": 1, "ASSISTS": 1}}   # Friend, lower score
                        ]}
                    ]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.json.return_value = [{"puuid": "friend-1"}] # Friend is in match
            return mock

        engine.lcu.request.side_effect = mock_request

        engine._handle_end_of_game("EndOfGame")

        # It should honor the friend despite having lower MVP score
        engine.lcu.request.assert_any_call("POST", "/lol-honor-v2/v1/honor-player", {
            "gameId": 1234,
            "honorCategory": "HEART",
            "honorType": "HEART",
            "summonerId": 3,
            "puuid": "friend-1"
        })

    def test_auto_honor_conflict_409(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "random"}.get(key, default)

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.status_code = 200
                mock.json.return_value = {
                    "gameId": 1234,
                    "localPlayer": {"puuid": "player-1"},
                    "teams": [{"isPlayerTeam": True, "players": [{"puuid": "player-1"}, {"puuid": "player-2", "summonerId": 2}]}]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.status_code = 200
                mock.json.return_value = []
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                mock.status_code = 409
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("EndOfGame")
        
        # It should mark as handled on 409 conflict
        self.assertTrue(engine._honor_handled)

    def test_auto_honor_rate_limit_429(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "random"}.get(key, default)

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.status_code = 200
                mock.json.return_value = {
                    "gameId": 1234,
                    "localPlayer": {"puuid": "player-1"},
                    "teams": [{"isPlayerTeam": True, "players": [{"puuid": "player-1"}, {"puuid": "player-2", "summonerId": 2}]}]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.status_code = 200
                mock.json.return_value = []
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                mock.status_code = 429
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("EndOfGame")
        
        # It should NOT mark as handled on 429 so we retry
        self.assertFalse(engine._honor_handled)

    def test_auto_honor_retry_limit(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "random"}.get(key, default)

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.status_code = 200
                mock.json.return_value = {
                    "gameId": 1234,
                    "localPlayer": {"puuid": "player-1"},
                    "teams": [{"isPlayerTeam": True, "players": [{"puuid": "player-1"}, {"puuid": "player-2", "summonerId": 2}]}]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.status_code = 200
                mock.json.return_value = []
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                mock.status_code = 500
            return mock

        engine.lcu.request.side_effect = mock_request
        
        # Attempt 1
        engine._handle_end_of_game("EndOfGame")
        self.assertFalse(engine._honor_handled)
        self.assertEqual(engine._honor_attempts, 1)

        # Attempt 2
        engine._handle_end_of_game("EndOfGame")
        self.assertFalse(engine._honor_handled)
        self.assertEqual(engine._honor_attempts, 2)

        # Attempt 3 - should give up and set handled to True
        engine._handle_end_of_game("EndOfGame")
        self.assertTrue(engine._honor_handled)
        self.assertEqual(engine._honor_attempts, 0)

    def test_auto_honor_logs_champion_name(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "mvp"}.get(key, default)
        engine.assets.get_champ_name.side_effect = lambda cid: {86: "Garen", 103: "Ahri"}.get(cid, str(cid))

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.json.return_value = {
                    "gameId": 5555,
                    "localPlayer": {"puuid": "player-me"},
                    "teams": [
                        {"isPlayerTeam": True, "players": [
                            {"puuid": "player-me"},
                            {"puuid": "player-garen", "summonerName": "GarenKing", "championId": 86, "summonerId": 111, "stats": {"CHAMPIONS_KILLED": 10, "ASSISTS": 5}},
                        ]}
                    ]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.json.return_value = []
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                mock.status_code = 204
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("EndOfGame")

        self.assertTrue(engine._honor_handled)
        engine._log.assert_any_call("Honored GarenKing (Garen) (mvp)")

    def test_auto_honor_logs_riot_id_and_champion_name_fallback(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {"auto_honor_enabled": True, "honor_strategy": "random"}.get(key, default)
        engine.assets = None  # No assets manager available, rely on payload championName

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.json.return_value = {
                    "gameId": 7777,
                    "localPlayer": {"puuid": "player-me"},
                    "teams": [
                        {"isPlayerTeam": True, "players": [
                            {"puuid": "player-me"},
                            {"puuid": "player-ahri", "gameName": "Faker", "tagLine": "T1", "championName": "Ahri", "summonerId": 222, "stats": {}},
                        ]}
                    ]
                }
            elif endpoint == "/lol-chat/v1/friends":
                mock.json.return_value = []
            elif endpoint == "/lol-honor-v2/v1/honor-player":
                mock.status_code = 200
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("EndOfGame")

        self.assertTrue(engine._honor_handled)
        engine._log.assert_any_call("Honored Faker#T1 (Ahri) (random)")

    def test_end_of_game_triggers_replay_saver_before_skip_stats(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {
            "auto_honor_enabled": False,
            "skip_stats_enabled": True,
            "auto_save_replays": True,
        }.get(key, default)
        engine.replay_saver = MagicMock()

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-end-of-game/v1/eog-stats-block":
                mock.json.return_value = {
                    "gameId": 9999,
                    "localPlayer": {"puuid": "player-me"},
                    "teams": [{"isPlayerTeam": True, "players": [{"puuid": "player-me"}, {"puuid": "player-other"}]}],
                }
            elif endpoint == "/lol-lobby/v2/play-again":
                mock.status_code = 200
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("EndOfGame")

        engine.replay_saver.on_match_ended.assert_called_once_with(game_id=9999)
        self.assertTrue(engine._honor_handled)

    def test_end_of_game_waiting_for_stats_triggers_play_again_and_requeue(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {
            "auto_honor_enabled": False,
            "skip_stats_enabled": True,
            "auto_save_replays": False,
        }.get(key, default)

        called_endpoints = []
        def mock_request(method, endpoint, *args, **kwargs):
            called_endpoints.append((method, endpoint))
            mock = MagicMock()
            mock.status_code = 200
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_end_of_game("WaitingForStats")

        self.assertIn(("POST", "/lol-lobby/v2/play-again"), called_endpoints)
        self.assertTrue(engine._play_again_handled)
        self.assertTrue(engine._post_game_requeue_pending)

    def test_handle_post_game_requeue_starts_matchmaking_in_lobby(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {
            "skip_stats_enabled": True,
        }.get(key, default)
        engine._post_game_requeue_pending = True

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-lobby/v2/lobby/matchmaking/search-state":
                mock.json.return_value = {"searchState": "Invalid"}
            elif endpoint == "/lol-lobby/v2/lobby":
                mock.json.return_value = {
                    "localMember": {"isLeader": True},
                    "gameConfig": {"queueId": 450}
                }
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_post_game_requeue("Lobby", "WaitingForStats")

        engine.lcu.request.assert_any_call("POST", "/lol-lobby/v2/lobby/matchmaking/search", None)
        self.assertFalse(engine._post_game_requeue_pending)

    def test_handle_post_game_requeue_non_leader_skips_cleanly(self):
        engine = self._make_engine()
        engine.config.get.side_effect = lambda key, default=False: {
            "skip_stats_enabled": True,
        }.get(key, default)
        engine._post_game_requeue_pending = True

        def mock_request(method, endpoint, *args, **kwargs):
            mock = MagicMock()
            mock.status_code = 200
            if endpoint == "/lol-lobby/v2/lobby/matchmaking/search-state":
                mock.json.return_value = {"searchState": "Invalid"}
            elif endpoint == "/lol-lobby/v2/lobby":
                mock.json.return_value = {
                    "localMember": {"isLeader": False},
                    "gameConfig": {"queueId": 450}
                }
            return mock

        engine.lcu.request.side_effect = mock_request
        engine._handle_post_game_requeue("Lobby", "WaitingForStats")

        # Must not start search if not leader
        search_calls = [c for c in engine.lcu.request.call_args_list if c[0] == ("POST", "/lol-lobby/v2/lobby/matchmaking/search")]
        self.assertEqual(len(search_calls), 0)
        self.assertFalse(engine._post_game_requeue_pending)



class TestAutomationEngineDraftAssistantCoverage(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine._last_draft_action_time = 0
        return engine

    @patch('time.time')
    def test_perform_draft_assistant_teammate_hover_dodge(self, mock_time):
        mock_time.return_value = 1000
        engine = self._make_engine()
        engine.assets.name_to_id = {"yasuo": 157}
        engine.config.get.side_effect = lambda k, d=None: "yasuo" if "ban" in k else d

        session = {
            "myTeam": [
                {"cellId": 1, "assignedPosition": "mid"},
                {"cellId": 2, "championPickIntent": 157} # Teammate hovering yasuo
            ],
            "actions": [[{"actorCellId": 1, "isInProgress": True, "type": "ban", "id": 1, "championId": 0}]],
            "bannedChampions": []
        }

        engine._get_local_player = MagicMock(return_value={"cellId": 1, "assignedPosition": "mid"})

        engine._perform_draft_assistant(session)

        # It should skip banning yasuo because teammate hovered it
        engine.lcu.request.assert_not_called()

class TestAutomationEngineArenaPickCoverage(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine._last_synergy_patch = 0
        return engine

    @patch('time.time')
    def test_handle_arena_pick_success(self, mock_time):
        mock_time.return_value = 1000
        engine = self._make_engine()

        engine.config.get.side_effect = lambda k, d=None: [
            {"enabled": True, "teammate": "yasuo", "me": ["yone"]}
        ] if k == "arena_pairs" else d

        engine.assets.get_champ_name.return_value = "Yasuo"
        engine.assets.name_to_id = {"yone": 777, "yasuo": 157}

        session = {
            "myTeam": [
                {"cellId": 1, "championId": 0},
                {"cellId": 2, "championId": 157} # Teammate picked Yasuo
            ]
        }
        me = {"cellId": 1, "championId": 0}
        action = {"id": 1, "championId": 0}
        banned_ids = []

        engine._handle_arena_pick(session, me, action, banned_ids)

        engine.lcu.request.assert_called_with("PATCH", "/lol-champ-select/v1/session/actions/1", {"championId": 777})

class TestAutomationEngineChampSelect(unittest.TestCase):
    def _make_engine(self):
        engine = _engine()
        engine.paused = False
        engine._skin_equipped = True  # starts as if a skin was already equipped
        engine._runes_equipped = True
        engine._last_champ_id = 0
        engine.stats_func = None
        engine.current_queue_id = 0

        # Mock sub-handlers to avoid running unrelated logic
        engine._handle_auto_dodge = MagicMock()
        engine._handle_chat_warden = MagicMock()
        engine._perform_priority_sniper = MagicMock()
        engine._perform_arena_synergy = MagicMock()
        engine._perform_draft_assistant = MagicMock()
        engine._equip_random_skin = MagicMock()
        engine._auto_equip_runes = MagicMock()
        return engine

    def test_champ_select_champion_change_resets_flags(self):
        engine = self._make_engine()

        # Mock _get_local_player to return cellId and championId
        session = {
            "localPlayerCellId": 1,
            "myTeam": [{"cellId": 1, "assignedPosition": "middle", "championId": 10}]  # Garen
        }

        # First call — champ 10 is "new" to _last_champ_id (was 0); runes should reset.
        # Skin guard already says 10 is equipped, so _equip_random_skin should NOT fire.
        engine._handle_champ_select("ChampSelect", session)
        self.assertEqual(engine._last_champ_id, 10)
        self.assertFalse(engine._runes_equipped)

        # Set runes back to True; skin guard still says a skin was equipped.
        engine._skin_equipped = True
        engine._runes_equipped = True

        # Second call with same champion ID — no change expected.
        engine._handle_champ_select("ChampSelect", session)
        self.assertTrue(engine._skin_equipped)
        self.assertTrue(engine._runes_equipped)

        # Third call with new champion ID (e.g. swap or picker), runes should reset.
        # Skin guard clears because _equip_random_skin will be called for champ 20.
        session["myTeam"][0]["championId"] = 20  # Teemo
        engine._handle_champ_select("ChampSelect", session)
        self.assertEqual(engine._last_champ_id, 20)
        self.assertFalse(engine._runes_equipped)


class TestAutomationEngineSpectatorThrottle(unittest.TestCase):
    def test_spectator_polling_throttle_and_reset(self):
        """Spectator phase initializes spectate_start_time and calculates adaptive sleep throttle."""
        engine = _engine()
        engine.executor = MagicMock()
        mock_future = MagicMock()
        mock_req = MagicMock()
        mock_req.status_code = 200
        mock_req.json.return_value = "Spectating"
        mock_future.result.return_value = mock_req
        engine.executor.submit.return_value = mock_future
        engine.lcu = MagicMock()
        engine.queue_func = None
        engine.window_func = None
        engine.last_phase = "None"
        engine._spectate_start_time = None
        engine._game_pid = None
        engine._last_game_scan = 0.0
        engine._handle_ready_check = MagicMock()
        engine._handle_champ_select = MagicMock()
        engine._handle_dodge_requeue = MagicMock()
        engine._handle_end_of_game = MagicMock()
        engine._check_friend_lobby = MagicMock()
        engine._update_discord_rpc = MagicMock()
        engine.lcu.request.return_value.status_code = 200
        engine.lcu.request.return_value.json.return_value = "Spectating"

        # Mock time and stop_event
        engine._stop_event = MagicMock()
        engine._stop_event.is_set.return_value = True

        engine._tick()
        self.assertIsNotNone(engine._spectate_start_time)
        self.assertEqual(engine.last_phase, "Spectating")


class TestAutomationEngineAutoJoinAndSkin(unittest.TestCase):
    def setUp(self):
        self.engine = _engine()
        self.engine._auto_joined_friends_cooldown = {}
        self.engine._current_auto_joined_friend = None
        self.engine._current_auto_joined_party_id = None
        self.engine._skin_equipped = False
        self.engine._honor_handled = False

    def test_leave_friend_lobby_applies_5min_cooldown(self):
        self.engine._current_auto_joined_friend = "Alice"
        self.engine.lcu.is_connected = True

        mock_res = MagicMock()
        mock_res.status_code = 200
        mock_res.json.return_value = {
            "partyId": "party-123",
            "localMember": {"isLeader": False},
            "members": [{"cellId": 0}, {"cellId": 1}]
        }
        self.engine.lcu.request.return_value = mock_res

        left = self.engine.leave_friend_lobby_and_cooldown()

        self.assertTrue(left)
        self.assertIn("alice", self.engine._auto_joined_friends_cooldown)
        self.assertIsNone(self.engine._current_auto_joined_friend)
        self.assertIsNone(self.engine._current_auto_joined_party_id)

    def test_reset_auto_join_cooldowns_clears_timers(self):
        self.engine._auto_joined_friends_cooldown = {"alice": 9999999999.0, "bob": 9999999999.0}
        self.engine.reset_auto_join_cooldowns("alice")
        self.assertNotIn("alice", self.engine._auto_joined_friends_cooldown)
        self.assertIn("bob", self.engine._auto_joined_friends_cooldown)

        self.engine.reset_auto_join_cooldowns()
        self.assertEqual(len(self.engine._auto_joined_friends_cooldown), 0)

    def test_equip_random_skin_respects_config_toggle(self):
        self.engine.config.get.side_effect = lambda key, default=None: False if key == "auto_random_skin" else default
        session = {"localPlayerCellId": 0, "myTeam": [{"cellId": 0, "championId": 10}]}
        self.engine._equip_random_skin(session)
        self.engine.lcu.request.assert_not_called()

    def test_equip_random_skin_selects_unlocked_skin(self):
        self.engine.config.get.side_effect = lambda key, default=None: True if key == "auto_random_skin" else default
        session = {"localPlayerCellId": 0, "myTeam": [{"cellId": 0, "championId": 10}]}

        mock_skins_res = MagicMock()
        mock_skins_res.status_code = 200
        mock_skins_res.json.return_value = [
            {"id": 10000, "isBase": True, "name": "Base Garen"},
            {"id": 10001, "isBase": False, "name": "Dreadknight Garen", "unlocked": True}
        ]
        mock_patch_res = MagicMock()
        mock_patch_res.status_code = 200

        def mock_request(method, endpoint, **kwargs):
            if method == "GET" and endpoint == "/lol-champ-select/v1/skin-carousel-skins":
                return mock_skins_res
            if method == "PATCH":
                return mock_patch_res
            return None

        self.engine.lcu.request.side_effect = mock_request
        self.engine._equip_random_skin(session)

        # See the note in the sniper test: the guard is a flag now, not an id.
        self.assertTrue(self.engine._skin_equipped)

    def test_handle_end_of_game_records_match_to_database(self):
        """Verify _handle_end_of_game records completed match details into DatabaseService."""
        mock_db = MagicMock()
        self.engine.db = mock_db
        self.engine.config.get.side_effect = lambda key, default=None: {
            "skip_stats_enabled": True,
            "auto_honor_enabled": False,
        }.get(key, default)

        eog_data = {
            "gameId": 888999,
            "queueId": 420,
            "gameLength": 1620,
            "localPlayer": {
                "puuid": "my-puuid-123",
                "championId": 266,
                "role": "TOP",
                "stats": {
                    "CHAMPIONS_KILLED": 9,
                    "NUM_DEATHS": 3,
                    "ASSISTS": 7,
                }
            },
            "teams": [
                {
                    "isPlayerTeam": True,
                    "isWinningTeam": True,
                    "players": [{"puuid": "my-puuid-123", "championId": 266}]
                }
            ]
        }
        mock_eog_res = MagicMock()
        mock_eog_res.status_code = 200
        mock_eog_res.json.return_value = eog_data
        self.engine.lcu.request.return_value = mock_eog_res

        self.engine._handle_end_of_game("EndOfGame")

        self.assertTrue(mock_db.record_match.called)
        recorded = mock_db.record_match.call_args[0][0]
        self.assertEqual(recorded["game_id"], 888999)
        self.assertEqual(recorded["champion_id"], 266)
        self.assertEqual(recorded["kills"], 9)
        self.assertEqual(recorded["deaths"], 3)
        self.assertTrue(recorded["win"])


class TestAutomationAct(unittest.TestCase):
    def test_act_handles_bench_swap_500_cleanly(self):
        engine = _engine()
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = '{"message":"Unable to swap with ChampionBench"}'
        engine.lcu.request.return_value = mock_resp

        with patch("utils.logger.Logger.error") as mock_err, patch("utils.logger.Logger.info") as mock_info:
            success = engine._act("POST", "/lol-champ-select/v1/session/bench/swap/115", what="ARAM swap")
            self.assertFalse(success)
            mock_err.assert_not_called()
            mock_info.assert_called_once()
            self.assertIn("bench champion no longer available", mock_info.call_args[0][1])

    def test_act_handles_ready_check_404_cleanly(self):
        engine = _engine()
        mock_resp = MagicMock()
        mock_resp.status_code = 404
        mock_resp.text = '{"message":"Not found"}'
        engine.lcu.request.return_value = mock_resp

        with patch("utils.logger.Logger.error") as mock_err, patch("utils.logger.Logger.debug") as mock_debug:
            success = engine._act("POST", "/lol-matchmaking/v1/ready-check/accept", what="Accept match")
            self.assertFalse(success)
            mock_err.assert_not_called()
            mock_debug.assert_called_once()


    def test_act_handles_champ_select_action_405_cleanly(self):
        engine = _engine()
        mock_resp = MagicMock()
        mock_resp.status_code = 405
        mock_resp.text = '{"errorCode":"WRONG_METHOD","httpStatus":405,"message":"Wrong HTTP method for this URI"}'
        engine.lcu.request.return_value = mock_resp

        with patch("utils.logger.Logger.error") as mock_err, patch("utils.logger.Logger.debug") as mock_debug:
            success = engine._act("PATCH", "/lol-champ-select/v1/session/actions/4", what="Draft: hovered TwistedFate")
            self.assertFalse(success)
            mock_err.assert_not_called()
            mock_debug.assert_called_once()
            self.assertIn("champ select action not yet open to modifications", mock_debug.call_args[0][1])


class TestReadyCheck500AndPhaseGuard(unittest.TestCase):
    def test_act_handles_ready_check_accept_500_without_error(self):
        """Concluded ready check HTTP 500 must debug-log and avoid error escalation."""
        engine = _engine()
        mock_resp = MagicMock()
        mock_resp.status_code = 500
        mock_resp.text = '{"errorCode":"RPC_ERROR","message":"Failed to accept team builder ready check"}'
        engine.lcu.request.return_value = mock_resp

        with patch("services.automation.Logger") as mock_logger:
            success = engine._act(
                "POST",
                "/lol-matchmaking/v1/ready-check/accept",
                what="Accepted the ready check",
            )

        self.assertFalse(success)
        mock_logger.error.assert_not_called()
        mock_logger.debug.assert_called()

    def test_do_accept_aborts_if_phase_exited_ready_check_or_timer_cleared(self):
        """Accept timer callback must abort if phase already moved to ChampSelect or timer was cleared."""
        for scenario in ("phase_changed", "timer_cleared"):
            engine = _engine()
            engine.running = True
            engine.paused = False
            engine.last_phase = "ReadyCheck"
            engine.config.get.side_effect = lambda k, d=None: {
                "auto_accept": True,
                "accept_delay": 1.0,
            }.get(k, d)

            with patch("services.automation.threading.Timer") as mock_timer_cls:
                engine._handle_ready_check("ReadyCheck")
                accept_cb = mock_timer_cls.call_args[0][1]

            if scenario == "phase_changed":
                engine.last_phase = "ChampSelect"
            else:
                engine._handle_ready_check("ChampSelect")

            accept_cb()
            engine.lcu.request.assert_not_called()


if __name__ == '__main__':
    unittest.main()

