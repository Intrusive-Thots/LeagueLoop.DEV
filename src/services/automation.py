"""
Automation Engine module.
"""
import json
import random
import subprocess
import sys
import urllib.parse
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from typing import Optional, Callable

import psutil

from .api_handler import LCUClient  # type: ignore
from .asset_manager import AssetManager, ConfigManager  # type: ignore
from services.draft.priority_engine import PriorityEngine
from services.champion_names import champion_match_key, find_champion_index
from services import friend_presence
from services.draft.timer import phase_time_left_ms
from services.match_window import is_match_window_phase
from utils.logger import Logger  # type: ignore
from core.config_keys import (
    AUTO_HONOR_ENABLED,
    AUTO_JOIN_ENABLED,
    AUTO_SAVE_REPLAYS,
    CHAT_WARDEN_ENABLED,
    DODGE_BLACKLIST,
    DODGE_BLACKLIST_ENABLED,
)
from services.replay_service import ReplaySaver
from core.aram_queue import is_aram_bench_session
from core.constants import (
    QUEUE_ARAM, QUEUE_ARENA, QUEUE_ARENA_16, QUEUE_ARENA_3V3,
    TICK_SLEEP_DEFAULT, TICK_SLEEP_CHAMPSELECT,
    TICK_SLEEP_READYCHECK, TICK_SLEEP_LOBBY, TICK_SLEEP_INGAME,
    TICK_SLEEP_SPECTATING, TICK_SLEEP_SPECTATING_MAX,
    PRIORITY_SWAP_COOLDOWN, NO_WINDOW,
)

class AutomationEngine:
    """Core engine for executing automation tasks like auto-accept, priority sniper, draft assistant, and arena synergy."""
    def __init__(
        self,
        lcu: LCUClient,
        assets: AssetManager,
        config: ConfigManager,
        **kwargs
    ):
        """Initializes the AutomationEngine with LCU client, asset manager, and config manager."""
        self.lcu = lcu
        self.assets = assets
        self.config = config
        self.log: Optional[Callable] = kwargs.get("log_func")
        self.stop_func: Optional[Callable] = kwargs.get("stop_func")
        self.stats_func: Optional[Callable] = kwargs.get("stats_func")
        self.window_func: Optional[Callable] = kwargs.get("window_func")
        self.toast_func: Optional[Callable] = kwargs.get("toast_func")
        self.queue_func: Optional[Callable] = kwargs.get("queue_func")
        self.db = kwargs.get("db")
        self.draft_engine = PriorityEngine(config_manager=self.config, asset_manager=self.assets)
        self._last_db_telemetry_snapshot = 0.0
        #: One-shot log guards, so an empty list is reported once per draft
        #: rather than every tick or not at all.
        self._warned_empty_bans = False
        self._warned_empty_picks = False
        self._last_reroll_time = 0.0
        self.running: bool = False
        self.paused: bool = False
        self.thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._wake_event = threading.Event()
        self.executor = ThreadPoolExecutor(max_workers=5)
        self._last_error_times: dict = {}
        self.setup_done: bool = False
        self.last_phase: str = "None"
        self.current_queue_id: Optional[int] = None
        # Read per draft, not once at construction: the list was previously
        # frozen at startup, so editing it required restarting the app.
        self._blacklist: list = []
        self._toxic_keywords = ["kys", "int", "troll", "run it down", "nword", "f slur"]
        self._chat_warden_warned = False

        self.ready_check_start: Optional[float] = None
        self.ready_check_delay: Optional[float] = None
        self.ready_check_accepted: bool = False
        self._accept_timer = None  # Item #46: Init in __init__ instead of getattr guard
        self._last_countdown_log: Optional[float] = None
        self._last_mass_invite: float = 0.0  # Item #170: Init rate-limit timer

        self._last_disconnect_log: float = 0.0
        self._requeue_handled: bool = False
        self._skin_equipped: bool = False
        self._skin_equipped_champ_id: int = 0
        self._last_priority_swap: float = 0.0
        #: The champion the bench sniper last swapped us to, this champ select.
        #: 0 when it has not acted yet.
        self._sniper_picked_id: int = 0
        self._sniper_swap_acquired: bool = False
        self._warned_mayhem_card_pick: bool = False
        #: True once the user has changed champion after the sniper acted. The
        #: sniper then leaves them alone for the rest of the draft.
        self._sniper_overridden: bool = False
        #: What we last successfully hovered, per champ-select action id.
        self._hovered_actions: dict = {}
        self._locked_actions: set = set()
        self._last_search_state_time: float = 0.0
        self._honor_handled: bool = False
        self._runes_equipped: bool = False
        self._last_champ_id: int = 0
        self._cached_search_state: Optional[dict] = None
        # Item #40: Consecutive error killswitch
        self._consecutive_errors: int = 0
        self._first_error_time: float = 0.0

        # Synergy / Draft / Friend action throttles (Items #163-165)
        self._last_synergy_patch: float = 0.0
        self._last_draft_action_time: float = 0.0
        self._last_friend_check: float = 0.0

        # Game process & spectator tracking
        self._game_pid: Optional[int] = None
        self._last_game_scan: float = 0.0
        self._spectate_start_time: Optional[float] = None

        # Friend auto-join cooldown & tracking
        self._auto_joined_friends_cooldown: dict = {}  # friend_name.lower() -> expiry_timestamp
        self._current_auto_joined_friend: Optional[str] = None
        self._current_auto_joined_party_id: Optional[str] = None

        # Continuous loop post-match requeue tracking
        self._post_game_requeue_pending: bool = False
        self._post_game_requeue_attempts: int = 0
        self._dodge_requeue_attempts: int = 0
        self._play_again_handled: bool = False
        self._play_again_attempts: int = 0
        self._eog_stats_attempts: int = 0
        self._last_recorded_eog_game_id: Optional[int] = None
        self._last_auto_added_game_id: Optional[int] = None

        # Post-game replay download. Off until the user opts in. The saver
        # itself refuses to run while a game is in progress.
        self.replay_saver = ReplaySaver(
            self.lcu,
            self.config,
            phase_getter=lambda: self.last_phase,
        )
        self.replay_saver.add_listener(self._on_replay_status)

    def start(self, start_paused: bool = False) -> None:
        """Starts the automation loop in a background thread."""
        if self.running: return
        self.running = True
        self.paused = start_paused
        self._stop_event.clear()
        self._wake_event.clear()
        
        # Subscribe to LCU WebSocket events to wake the loop instantly on state changes
        try:
            self.lcu.start_websocket()
            self.lcu.subscribe("OnJsonApiEvent_lol-gameflow_v1_gameflow-phase", self._on_ws_event)
            self.lcu.subscribe("OnJsonApiEvent_lol-champ-select_v1_session", self._on_ws_event)
            self.lcu.subscribe("OnJsonApiEvent_lol-lobby_v2_lobby", self._on_ws_event)
            self.lcu.subscribe("OnJsonApiEvent_lol-matchmaking_v1_search", self._on_ws_event)
            self.lcu.subscribe("OnJsonApiEvent_lol-chat_v1_friends", self._on_ws_event)
        except Exception as e:
            Logger.debug("Auto", f"WebSocket init error: {e}")

        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()  # type: ignore

    def _on_ws_event(self, event_name, payload):
        """Called whenever the LCU pushes a state change we care about."""
        # In-game: only wake on gameflow phase changes (e.g. EndOfGame).
        # Friend list / lobby chatter must not force HTTP ticks mid-match.
        if self.last_phase == "InProgress":
            name = event_name or ""
            if "gameflow-phase" not in name and "gameflow_phase" not in name:
                return
        self._wake_event.set()

    def stop(self) -> None:
        """Stop the automation engine and clean up resources."""
        self.running = False
        self._stop_event.set()
        self._wake_event.set()
        self._cancel_accept_timer()
        try:
            if hasattr(self.lcu, "unsubscribe_all"):
                self.lcu.unsubscribe_all(self._on_ws_event)
        except Exception as e:
            Logger.debug("Auto", f"WebSocket unsubscribe error (safe to ignore): {e}")
        try:
            self.lcu.stop_websocket()
        except Exception as e:
            Logger.debug("Auto", f"WebSocket stop error (safe to ignore): {e}")

    def pause(self) -> None:
        """Pauses automation actions without stopping the loop."""
        self.paused = True
        self._cancel_accept_timer()

    def _cancel_accept_timer(self) -> None:
        """A pending ready-check accept must not survive stop or pause."""
        timer, self._accept_timer = getattr(self, "_accept_timer", None), None
        if timer is not None:
            try:
                timer.cancel()
            except Exception as exc:
                Logger.debug("Automation", "_cancel_accept_timer suppressed an error", exc=exc)

    def resume(self) -> None:
        """Resumes automation actions."""
        self.paused = False

    def _log(self, msg: str) -> None:
        log_hook = self.log
        if log_hook is not None:
            log_hook(msg)
        Logger.debug("Auto", msg)

    def _on_replay_status(self, message: str, is_error: bool) -> None:
        """One line in the action log when a replay was actually saved.

        Failures stay in the log file and on the settings row. A missing
        replay (old patch, custom game) should not take over the status line
        the user is watching for honor and queue.
        """
        if is_error or not message:
            return
        self._log(message)

    def _maybe_autosave_replay(self, phase: str, prev_phase: str) -> None:
        """Start one download when the post-game screen opens.

        Staying on that screen does not ask again. In-progress, lobby, and
        champ select do not ask at all.
        """
        if phase not in ("PreEndOfGame", "EndOfGame"):
            return
        if prev_phase in ("PreEndOfGame", "EndOfGame"):
            return
        # `is True` so a MagicMock config (tests) or a missing key stays off.
        try:
            enabled = self.config.get(AUTO_SAVE_REPLAYS, False) is True
        except Exception:
            enabled = False
        if not enabled:
            return
        saver = getattr(self, "replay_saver", None)
        if saver is None:
            return
        try:
            saver.on_match_ended()
        except Exception as exc:
            Logger.debug("AutoLoop", "Replay auto-save did not start.", exc=exc)

    def _is_game_running(self) -> bool:
        """Check if League of Legends.exe (the game) is running.

        This is the actual game process — a different PID from LeagueClient.exe.
        We cache the PID to avoid full process scans every tick.
        """
        now = time.time()

        # Fast-path: reuse cached process if still alive
        game_proc = getattr(self, "_game_proc", None)
        if game_proc is not None:
            if game_proc.is_running():
                return True
            self._game_proc = None
            self._game_pid = None

        # Throttle full scans to every 3 seconds
        last_scan = getattr(self, "_last_game_scan", 0.0)
        if now - last_scan < 3.0:
            return False
        self._last_game_scan = now

        for p in psutil.process_iter(attrs=["name"]):
            try:
                if (p.info["name"] or "").lower() == "league of legends.exe":
                    self._game_proc = p
                    self._game_pid = p.pid
                    return True
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, KeyError):
                continue
        return False

    def _loop(self):
        while self.running:
            # Paused still ticks: the tick is read-only until its own pause
            # check, and the sidebar's phase/queue display is fed from here.
            # Skipping the whole tick froze the status while automation was
            # off. Every handler that writes returns early when paused.

            if not self.lcu.is_connected:
                if time.time() - self._last_disconnect_log > 30:
                    Logger.debug("AutoLoop", "LCU Disconnected. Attempting Self-Heal...")
                    self._last_disconnect_log = time.time()

                if self.lcu.connect(silent=True):
                    Logger.debug("AutoLoop", "Self-Heal Successful: Reconnected to LCU.")
                else:
                    # ── Fallback game-process tracking ──
                    # LCU is down but the game (League of Legends.exe) might still
                    # be running under a different PID.  Keep the UI informed.
                    game_alive = self._is_game_running()
                    inferred_phase = "InProgress" if game_alive else "None"

                    # Fire callbacks so the UI / window state stay accurate
                    wf = self.window_func
                    if inferred_phase != self.last_phase:
                        if inferred_phase == "InProgress":
                            Logger.info("AutoLoop", "Game detected (process). Hiding windows so they cannot cover the match.")
                            if wf is not None:
                                wf("hide_for_match")
                            try:
                                self.lcu.set_in_game_mode(True)
                            except Exception as exc:
                                Logger.debug("Automation", "_loop suppressed an error", exc=exc)
                        elif is_match_window_phase(self.last_phase) or self.last_phase == "InProgress":
                            try:
                                self.lcu.set_in_game_mode(False)
                            except Exception as exc:
                                Logger.debug("Automation", "_loop suppressed an error", exc=exc)
                            if wf is not None:
                                if self.config.get("stealth_mode", False):
                                    wf("restore_quiet")
                                else:
                                    wf("restore")
                            Logger.info("AutoLoop", "Game ended (process). Restoring.")

                    qf = self.queue_func
                    if qf is not None:
                        qf(inferred_phase, None)

                    self.last_phase = inferred_phase
                    if self._stop_event.wait(5.0 if game_alive else 2.0):
                        break
                continue

            try:
                self._tick()
                self._consecutive_errors = 0  # Reset on success
            except Exception as e:
                # Item #40: Safety killswitch — auto-pause if 5+ errors within 10s
                now = time.time()
                if now - self._first_error_time > 10:
                    self._consecutive_errors = 0
                    self._first_error_time = now
                self._consecutive_errors += 1
                if self._consecutive_errors >= 5:
                    Logger.error("AutoLoop", f"KILLSWITCH: {self._consecutive_errors} consecutive errors in 10s. Auto-pausing.")
                    self._log("[!] Automation paused (error killswitch).")
                    self.paused = True
                    self._consecutive_errors = 0
                    continue

                # Flood-suppress: only log identical errors once per 30s
                err_key = str(e)
                last_time = self._last_error_times.get(err_key, 0)
                if now - last_time > 30:
                    tb = traceback.format_exc()
                    Logger.error("AutoLoop", f"Critical Error: {e}\n{tb}")
                    self._last_error_times[err_key] = now
                if self._stop_event.wait(3.0):
                    break

    def _tick(self):
        # In-game: process check first; avoid hammering LCU HTTP every tick
        if self.last_phase == "InProgress" and self._is_game_running():
            phase = "InProgress"
            f_lobby = None
            f_session = None
            # Lightweight phase probe only (no lobby/friends/session)
            phase_req = self.lcu.request("GET", "/lol-gameflow/v1/gameflow-phase", None, True)
            if phase_req and phase_req.status_code == 200:
                try:
                    text = phase_req.text
                    if text != getattr(self, "_last_phase_text", None):
                        polled = phase_req.json()
                        if isinstance(polled, str) and polled:
                            self._cached_phase = polled
                        else:
                            self._cached_phase = None
                        self._last_phase_text = text

                    if getattr(self, "_cached_phase", None):
                        phase = self._cached_phase
                except Exception as exc:
                    Logger.debug("Automation", "_tick suppressed an error", exc=exc)
        else:
            f_phase = self.executor.submit(self.lcu.request, "GET", "/lol-gameflow/v1/gameflow-phase", None, True)

            f_lobby = None
            if self.last_phase in ("None", "EndOfGame", "Lobby", "Matchmaking", "PreEndOfGame", "WaitingForStats"):
                f_lobby = self.executor.submit(self.lcu.request, "GET", "/lol-lobby/v2/lobby", None, True)

            f_session = None
            if self.last_phase in ("Matchmaking", "ReadyCheck", "ChampSelect"):
                f_session = self.executor.submit(self.lcu.request, "GET", "/lol-champ-select/v1/session", None, True)

            phase_req = f_phase.result()
            phase = phase_req.json() if phase_req and phase_req.status_code == 200 else "None"

        # LCU Ghost ChampSelect Workaround: if gameflow says we're in ChampSelect but we have no session, we're actually in the Lobby
        if phase == "ChampSelect":
            if not f_session:
                f_session = self.executor.submit(self.lcu.request, "GET", "/lol-champ-select/v1/session", None, True)
            try:
                sess_req = f_session.result()
                if not sess_req or sess_req.status_code in [404, 500]:
                    Logger.debug("AutoLoop", "Ghost ChampSelect phase detected. Correcting to Lobby.")
                    phase = "Lobby"
            except Exception as e:
                Logger.debug("AutoLoop", f"Ghost ChampSelect check failed: {e}")

        # Cross-check: LCU says "None" but the game process is alive → correct to InProgress.
        # This catches race conditions during game launch / LCU restart transitions.
        if phase == "None" and self._is_game_running():
            Logger.debug("AutoLoop", "LCU reports None but League of Legends.exe is running. Correcting to InProgress.")
            phase = "InProgress"

        search_state = None
        if phase == "Matchmaking":
            search_state = self._read_search_state()

        qf = self.queue_func
        if qf is not None:
            qf(phase, search_state)

        # Keep LeagueLoop off the game window for the whole match, including
        # the loading screen, reconnects, and a start mid-game. always_on_top
        # is restored afterwards from the saved setting.
        wf = self.window_func
        in_match = is_match_window_phase(phase)
        was_in_match = is_match_window_phase(self.last_phase)
        if in_match:
            if not was_in_match:
                Logger.info("AutoLoop", f"Game phase transition to {phase}. Hiding windows so they cannot cover the match.")
            if wf is not None:
                wf("hide_for_match")
            if phase == "InProgress":
                try:
                    self.lcu.set_in_game_mode(True)
                except Exception as e:
                    Logger.debug("AutoLoop", f"set_in_game_mode(True) failed: {e}")
        elif was_in_match and phase in ["EndOfGame", "Lobby", "None", "PreEndOfGame", "WaitingForStats"]:
            try:
                self.lcu.set_in_game_mode(False)
            except Exception as e:
                Logger.debug("AutoLoop", f"set_in_game_mode(False) failed: {e}")
            if wf is not None:
                if self.config.get("stealth_mode", False):
                    wf("restore_quiet")
                else:
                    wf("restore")
            self._game_pid = None

        # Keep in-game flag consistent even if we entered via process inference
        try:
            self.lcu.set_in_game_mode(phase == "InProgress")
        except Exception as exc:
            Logger.debug("Automation", "_tick suppressed an error", exc=exc)

        if phase != "ChampSelect" and self.last_phase == "ChampSelect":
            # Leaving the draft resets the once-per-draft log guards, so the
            # next draft reports an empty list again instead of staying quiet
            # for the rest of the session.
            self._warned_empty_bans = False
            self._warned_empty_picks = False

        # `_handle_dodge_requeue` needs the phase we were in *before* this
        # tick. Overwriting `last_phase` first made its only guard compare the
        # phase against itself, so auto-requeue-after-dodge never once fired.
        prev_phase = self.last_phase
        self.last_phase = phase
        self._is_first_tick = False

        # Periodic telemetry snapshot to local SQLite DatabaseService
        if getattr(self, "db", None) is not None:
            now_ts = time.time()
            if now_ts - getattr(self, "_last_db_telemetry_snapshot", 0.0) >= 30.0:
                self._last_db_telemetry_snapshot = now_ts
                hist = self.lcu.get_http_latency_histogram() if hasattr(self.lcu, "get_http_latency_histogram") else {}
                ws_tel = self.lcu.get_ws_telemetry() if hasattr(self.lcu, "get_ws_telemetry") else {}
                try:
                    self.db.record_telemetry_snapshot({
                        "timestamp": now_ts,
                        "phase": phase,
                        "latency_avg_ms": hist.get("avg_latency_ms", 0.0),
                        "latency_p95_ms": hist.get("p95_latency_ms", 0.0),
                        "ws_events_total": ws_tel.get("total_events", 0),
                    })
                except Exception as e:
                    Logger.debug("AutoLoop", f"Telemetry DB snapshot failed: {e}")

        lobby_data = None
        if f_lobby:
            try:
                l_req = f_lobby.result()
                if l_req and l_req.status_code == 200:
                    lobby_data = l_req.json()
                    self.current_queue_id = lobby_data.get("gameConfig", {}).get("queueId")
                    self.current_game_mode = lobby_data.get("gameConfig", {}).get("gameMode")
                    # Emit so UI components stay in sync even on startup
                    try:
                        from core.events import EventBus
                        EventBus.emit("lobby_event", lobby_data)
                    except Exception as e:
                        Logger.debug("Automation", "_tick suppressed an error", exc=e)
            except Exception as e:
                Logger.debug("AutoLoop", f"Lobby data fetch error: {e}")

        session_data = None
        if f_session:
            try:
                sess_req = f_session.result()
                if sess_req and sess_req.status_code == 200:
                    session_data = sess_req.json()
            except Exception as e:
                Logger.debug("AutoLoop", f"Session data fetch error: {e}")

        # Replay saving is its own opt-in, not an automation action. It has to
        # run when the engine is paused (the power switch) or the toggle does
        # nothing for anyone who doesn't also run auto-honor. It only acts on
        # the transition into the post-game screen, so an in-progress game
        # still makes no extra requests.
        self._maybe_autosave_replay(phase, prev_phase)

        if self.paused:
            # Pause used to be checked inside `_handle_champ_select` alone, so
            # a "paused" engine still accepted ready checks, honored, skipped
            # stats and joined friend lobbies.
            return

        self._handle_ready_check(phase)
        self._handle_champ_select(phase, session_data)
        self._handle_dodge_requeue(phase, prev_phase)
        self._handle_post_game_requeue(phase, prev_phase)
        self._handle_end_of_game(phase)
        self._check_friend_lobby(phase)

        # Optimization: Websockets will wake us instantly on updates. 
        # These sleep times act as long-polling safety fallbacks.
        sleep_time = TICK_SLEEP_DEFAULT
        if phase == "ChampSelect":
            sleep_time = max(2.0, TICK_SLEEP_CHAMPSELECT)
            self._spectate_start_time = None
        elif phase == "ReadyCheck":
            sleep_time = max(2.0, TICK_SLEEP_READYCHECK)
            self._spectate_start_time = None
        elif phase in ["Lobby", "Matchmaking"]:
            sleep_time = max(5.0, TICK_SLEEP_LOBBY)
            self._spectate_start_time = None
        elif phase == "InProgress":
            # Prefer WS phase events; HTTP is a slow safety net only
            sleep_time = max(30.0, TICK_SLEEP_INGAME)
            self._spectate_start_time = None
        elif phase == "Spectating":
            now = time.time()
            if self._spectate_start_time is None:
                self._spectate_start_time = now
            duration = now - self._spectate_start_time
            # Adaptive spectate polling: start at TICK_SLEEP_SPECTATING (15s), scale up to TICK_SLEEP_SPECTATING_MAX (30s)
            adaptive_sleep = TICK_SLEEP_SPECTATING + min(15.0, (duration / 60.0) * 5.0)
            sleep_time = min(adaptive_sleep, TICK_SLEEP_SPECTATING_MAX)
        else:
            self._spectate_start_time = None

        # Wait for either stop event, wake event (websocket ping), or timeout
        # We check both to exit cleanly on stop()
        timeout_time = time.time() + sleep_time
        while time.time() < timeout_time:
            if self._stop_event.is_set():
                break
            if self._wake_event.wait(0.1):
                self._wake_event.clear()
                # Throttled wake: avoid slamming if websocket sends 10 events a second
                time.sleep(0.1) 
                break

    def _read_search_state(self):
        """Matchmaking search state with the queue clock.

        `/lol-lobby/v2/lobby/matchmaking/search-state` carries only
        `searchState` (captured live: no `timeInQueue`, no
        `estimatedQueueTime`), so the sidebar always started at 0:00 and
        estimated 2:00. `/lol-matchmaking/v1/search` has all three.
        """
        try:
            req = self.lcu.request("GET", "/lol-matchmaking/v1/search", None, True)
            if req and req.status_code == 200:
                data = req.json()
                if isinstance(data, dict) and data.get("searchState"):
                    return data
        except Exception as exc:
            Logger.debug("Automation", "matchmaking search read failed", exc=exc)
        try:
            req = self.lcu.request("GET", "/lol-lobby/v2/lobby/matchmaking/search-state")
            if req and req.status_code == 200:
                return req.json()
        except Exception as exc:
            Logger.debug("Automation", "search-state read failed", exc=exc)
        return None

    def _handle_ready_check(self, phase):
        if phase != "ReadyCheck":
            if self._accept_timer:
                self._accept_timer.cancel()
                self._accept_timer = None
            self.ready_check_start = None
            self.ready_check_delay = None
            self.ready_check_accepted = False
            self._last_countdown_log = None
            return

        if not self.config.get("auto_accept"): return
        if self._accept_timer or self.ready_check_accepted: return

        self.ready_check_start = time.time()
        base_delay = self.config.get("accept_delay", 2.0)
        delay = base_delay + random.uniform(0.0, 1.5) if base_delay > 0 else 0.0
        self.ready_check_delay = delay
        entry_phase = self.last_phase
        accept_timer = None

        def _do_accept():
            # The timer fires seconds later. Emergency stop, pause, phase exit,
            # timer cancellation, or auto-accept disablement must abort cleanly.
            if not self.running or self.paused:
                return
            if accept_timer is not None and self._accept_timer is not accept_timer:
                return
            if self.last_phase not in (entry_phase, "ReadyCheck"):
                return
            if not self.config.get("auto_accept"):
                return
            if not self._act("POST", "/lol-matchmaking/v1/ready-check/accept",
                             what="Accepted the ready check",
                             delay_s=round(delay, 2)):
                return
            self.ready_check_accepted = True
            self._log("Ready Check Accepted!")

        accept_timer = threading.Timer(delay, _do_accept)
        accept_timer.daemon = True
        self._accept_timer = accept_timer
        accept_timer.start()

    # ------------------------------------------------------------ actions
    def _act(self, method, endpoint, data=None, *, what="", **detail):
        """Perform a mutating LCU call and record what actually happened.

        Every draft PATCH in this file used to discard its result.
        `LCUClient.request` returns `None` on transport failure and never
        raises, so "Draft: Locking Pick Ahri" was logged whether or not the
        client accepted it — a rejected lock was invisible and never retried.

        Returns True only when the client accepted the call.
        """
        label = what or f"{method} {endpoint}"
        try:
            resp = self.lcu.request(method, endpoint, data)
        except Exception as exc:
            Logger.error("Automation", f"{label} - request failed", exc=exc,
                         endpoint=endpoint, **detail)
            self._log(f"{label} failed: {exc}")
            return False

        if resp is None:
            Logger.warning(
                "Automation",
                f"{label} - no response from the League Client "
                f"(not connected, or the request was queued)",
                endpoint=endpoint, **detail,
            )
            self._log(f"{label} did not reach the client.")
            return False

        code = getattr(resp, "status_code", None)
        if code is not None and not 200 <= code < 300:
            body = ""
            try:
                body = (resp.text or "")[:200]
            except Exception as exc:
                Logger.debug("Automation", "_act suppressed an error", exc=exc)
            if endpoint == "/lol-matchmaking/v1/ready-check/accept" and code in (404, 500):
                Logger.debug("Automation", f"{label} - queue was already aborted or concluded (HTTP {code})")
                return False
            if "bench/swap" in endpoint and code == 500:
                Logger.info("Automation", f"{label} - bench champion no longer available (HTTP 500)")
                return False
            if "/lol-champ-select/v1/session/actions/" in endpoint and code == 405:
                Logger.debug("Automation", f"{label} - champ select action not yet open to modifications (HTTP 405 transient)")
                return False
            if endpoint == "/lol-lobby/v2/lobby/matchmaking/search" and code == 400:
                Logger.warning("Automation", f"{label} - matchmaking search refused (HTTP 400): {body}".strip())
                self._log(f"{label} refused: queue unavailable or party requirements not met.")
                return False
            Logger.error(
                "Automation",
                f"{label} - the client refused it (HTTP {code}) {body}".strip(),
                endpoint=endpoint, status=code, **detail,
            )
            self._log(f"{label} was refused by the client (HTTP {code}).")
            return False

        Logger.action("Automation", label, endpoint=endpoint, status=code, **detail)
        return True

    def _handle_dodge_requeue(self, phase, prev_phase=None):
        """Re-enter matchmaking when somebody else dodges the draft.

        Gated on the Auto Requeue switch, which is shown on two screens and
        until now reached nothing at all.
        """
        if not self.config.get("auto_requeue", False):
            return
        if phase != "Lobby":
            self._dodge_requeue_attempts = 0
            return
        if prev_phase is None:
            prev_phase = self.last_phase
        if prev_phase not in ("ChampSelect", "ReadyCheck"):
            return

        if getattr(self, "_dodge_requeue_attempts", 0) >= 3:
            return

        # Check if lobby exists and verify leader permissions
        lobby_resp = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
        if not lobby_resp or getattr(lobby_resp, "status_code", 0) != 200:
            Logger.debug("Automation", f"Dodge detected but lobby check failed (status={getattr(lobby_resp, 'status_code', None)}).")
            return
        try:
            lobby_data = lobby_resp.json()
            local_member = lobby_data.get("localMember", {})
            if not local_member.get("isLeader", True):
                Logger.debug("Automation", "Dodge detected but local player is not lobby leader; skipping matchmaking restart.")
                return
            game_cfg = lobby_data.get("gameConfig", {})
            if not game_cfg.get("queueId"):
                return
            if not lobby_data.get("canStartActivity", True):
                Logger.debug("Automation", "Dodge detected but lobby cannot start activity.")
                return
        except Exception as exc:
            Logger.debug("Automation", "Failed to query lobby state for dodge requeue", exc=exc)
            return

        now = time.time()
        if self._cached_search_state and (now - self._last_search_state_time < 3.0):
            state = self._cached_search_state
        else:
            search_state = self.lcu.request("GET", "/lol-lobby/v2/lobby/matchmaking/search-state", silent=True)
            state = search_state.json() if search_state and getattr(search_state, "status_code", 0) == 200 else None
            self._cached_search_state = state
            self._last_search_state_time = now

        if not state or state.get("searchState") != "Searching":
            success = self._act("POST", "/lol-lobby/v2/lobby/matchmaking/search",
                                what="Restarted matchmaking after a dodge")
            if success:
                self._log("Dodge detected. Restarting Matchmaking...")
                self._dodge_requeue_attempts = 0
                self._last_search_state_time = 0
            else:
                self._dodge_requeue_attempts = getattr(self, "_dodge_requeue_attempts", 0) + 1
                if self._dodge_requeue_attempts >= 3:
                    Logger.warning("Automation", "Dodge requeue failed after 3 attempts; giving up.")
                    self._last_search_state_time = 0

    def _handle_post_game_requeue(self, phase, prev_phase=None):
        """Continuous loop requeue: when skip_stats is enabled, restarts matchmaking search after match ends."""
        if self.paused:
            self._post_game_requeue_pending = False
            return
        if not self.config.get("skip_stats_enabled", True):
            return

        if prev_phase is None:
            prev_phase = self.last_phase

        # Trigger requeue flag if transitioning from match/post-game directly into Lobby
        if phase == "Lobby" and prev_phase in ("InProgress", "WaitingForStats", "PreEndOfGame", "EndOfGame"):
            self._post_game_requeue_pending = True

        if phase != "Lobby" or not getattr(self, "_post_game_requeue_pending", False):
            if phase in ("Matchmaking", "ReadyCheck", "ChampSelect", "InProgress", "None"):
                self._post_game_requeue_pending = False
                self._post_game_requeue_attempts = 0
            return

        # Check if already searching
        search_state = self.lcu.request("GET", "/lol-lobby/v2/lobby/matchmaking/search-state", silent=True)
        if search_state and getattr(search_state, "status_code", 0) == 200:
            try:
                st = search_state.json()
                if st and st.get("searchState") == "Searching":
                    Logger.info("Automation", "Already searching matchmaking; continuous loop requeue satisfied.")
                    self._post_game_requeue_pending = False
                    self._post_game_requeue_attempts = 0
                    return
            except Exception as exc:
                Logger.debug("Automation", f"Failed to parse search-state JSON in post-game requeue: {exc}")

        # Check lobby exists and verify leader permissions
        lobby_resp = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
        if not lobby_resp or getattr(lobby_resp, "status_code", 0) != 200:
            # Lobby still initializing; retry next tick
            return

        try:
            lobby_data = lobby_resp.json()
        except Exception as exc:
            Logger.debug("Automation", f"Failed to parse lobby JSON in post-game requeue: {exc}")
            return

        local_member = lobby_data.get("localMember", {})
        if not local_member.get("isLeader", True):
            Logger.debug("Automation", "Continuous loop: Local player is not lobby leader; skipping matchmaking search.")
            self._post_game_requeue_pending = False
            self._post_game_requeue_attempts = 0
            return

        game_cfg = lobby_data.get("gameConfig", {})
        if not game_cfg.get("queueId"):
            # Queue ID not yet populated in lobby config; retry next tick
            return

        if not lobby_data.get("canStartActivity", True):
            Logger.debug("Automation", "Continuous loop: Lobby cannot start activity yet; retrying next tick.")
            return

        # Hit Find Match
        success = self._act("POST", "/lol-lobby/v2/lobby/matchmaking/search",
                            what="Started matchmaking search (Continuous Loop)")
        if success:
            self._log("Started matchmaking search (Continuous Loop)")
            self._post_game_requeue_pending = False
            self._post_game_requeue_attempts = 0
        else:
            self._post_game_requeue_attempts = getattr(self, "_post_game_requeue_attempts", 0) + 1
            if self._post_game_requeue_attempts >= 5:
                Logger.warning("Automation", "Continuous loop: Failed to start matchmaking search after 5 attempts.")
                self._post_game_requeue_pending = False
                self._post_game_requeue_attempts = 0

    def _handle_champ_select(self, phase, session):
        if self.paused: return
        if phase != "ChampSelect":
            # Champ select ended! If Auto-Pick was OFF and the match is actually
            # starting (not a dodge back to Matchmaking/Lobby), promote the
            # champion the player kept above any higher-ranked bench champions.
            tracked = getattr(self, "_tracked_champ_select_data", None)
            if tracked:
                if phase in ("GameStart", "InProgress"):
                    priority_cfg = dict(self.config.get("priority_picker", {}) or {})
                    if not priority_cfg.get("enabled", False):
                        my_champ = tracked.get("my_champ")
                        bench_champs = tracked.get("bench", [])
                        if my_champ and bench_champs:
                            raw_list = priority_cfg.get("list", [])
                            curr_list = list(raw_list) if isinstance(raw_list, list) else []
                            # Match case/punctuation/display-name insensitively:
                            # the tracked names are Data Dragon keys ("Kaisa")
                            # while the saved list may say "Kai'Sa".
                            bench_indices = [
                                idx for idx in (find_champion_index(curr_list, c) for c in bench_champs)
                                if idx is not None
                            ]
                            if bench_indices:
                                min_bench_idx = min(bench_indices)
                                my_idx = find_champion_index(curr_list, my_champ)
                                # Only promote when unranked or ranked below the best bench champ;
                                # never demote a champion already ranked above the bench.
                                if my_idx is None or my_idx > min_bench_idx:
                                    if my_idx is not None:
                                        # Keep the user's own spelling of the entry.
                                        entry = curr_list.pop(my_idx)
                                    else:
                                        entry = my_champ
                                    curr_list.insert(min_bench_idx, entry)
                                    priority_cfg["list"] = curr_list
                                    self.config.set("priority_picker", priority_cfg)
                                    self._log(f"Auto-Sorted Priority: Promoted '{my_champ}' above bench champions.")
                self._tracked_champ_select_data = None

            self.setup_done = False
            self._skin_equipped = False
            self._skin_equipped_champ_id = 0
            self._runes_equipped = False  # Item #167: Reset so runes re-equip next game
            self._chat_warden_warned = False  # Item #166: Reset so toxicity is re-checked next game
            self._bravery_pick_id = 0
            self._last_champ_id = 0
            # ARAM-006: forget which champ-select icons were preloaded so the
            # next draft preloads its own team/bench again.
            self._cs_preloaded_champ_ids = frozenset()
            # A stand-down lasts one champ select, not forever.
            self._sniper_picked_id = 0
            self._sniper_swap_acquired = False
            self._sniper_overridden = False
            self._warned_mayhem_card_pick = False
            self._hovered_actions.clear()
            self._locked_actions.clear()
            sf = self.stats_func
            if sf is not None:
                sf([], [])
            return
            
        if not session:
            sf = self.stats_func
            if sf is not None:
                sf([], [])
            return

        # Track champion changes to re-equip runes and skins
        me = self._get_local_player(session)
        my_champ_id = me.get("championId", 0) if me else 0
        if my_champ_id != 0 and my_champ_id != getattr(self, "_last_champ_id", 0):
            self._last_champ_id = my_champ_id
            # ARAM-013: a skin equipped from the hover/pick intent already
            # belongs to this champion; when championId then fills in (0 ->
            # same id) the old reset equipped a second random skin.
            if my_champ_id != getattr(self, "_skin_equipped_champ_id", 0):
                self._skin_equipped = False
            self._runes_equipped = False

        # 2.2 Blacklist Dodging
        self._handle_auto_dodge(session)
        # 2.3 Chat Warden
        self._handle_chat_warden(session)

        my_team = session.get("myTeam", [])
        bench = session.get("benchChampions", [])
        
        # Pre-fetch champion icons during champ select roll phase
        cs_champ_keys = []
        for p in my_team:
            cid = p.get("championId") or p.get("championPickIntent")
            if cid:
                cs_champ_keys.append(cid)
        for b in bench:
            cid = b.get("championId")
            if cid:
                cs_champ_keys.append(cid)
        if cs_champ_keys:
            # ARAM-006: champ-select ticks repeat the same team/bench for long
            # stretches. Only preload when an ID appears that has not been
            # preloaded yet in this champ select.
            cs_champ_ids = frozenset(cs_champ_keys)
            preloaded = getattr(self, "_cs_preloaded_champ_ids", frozenset())
            if not cs_champ_ids <= preloaded:
                self.assets.preload_champion_icons(list(cs_champ_ids - preloaded))
                self._cs_preloaded_champ_ids = preloaded | cs_champ_ids

        sf2 = self.stats_func
        if sf2 is not None:
            local_cell_id = session.get("localPlayerCellId")
            me = next((p for p in my_team if p.get("cellId") == local_cell_id), None)
            sf2(my_team, bench, me, session)

        has_bench = len(bench) > 0
        # The draft session carries its own queue id. Reading it only from the
        # lobby meant that starting the app mid-draft left `current_queue_id`
        # unset and neither the Arena nor the draft path ever ran.
        queue_id = (
            session.get("queueId")
            or (session.get("gameConfig") or {}).get("queueId")
            or self.current_queue_id
        )
        if queue_id:
            self.current_queue_id = queue_id
        # Queue ids alone missed Bravery Arena (1740), which then ran the 5v5
        # draft assistant over an 18-player lobby. The lobby's gameMode
        # (CHERRY) catches Arena queues we don't have an id for yet.
        from services.draft.arena import is_arena as _is_arena
        is_arena = _is_arena(queue_id, getattr(self, "current_game_mode", None))

        if is_arena:
            if self.config.get("arena_synergy_enabled", True):
                self._perform_arena_synergy(session)
        else:
            actions = session.get("actions", [])
            local_cell_id = session.get("localPlayerCellId")
            has_in_progress_pick = any(
                a.get("actorCellId") == local_cell_id and a.get("type") == "pick" and a.get("isInProgress")
                for row in actions for a in row
            )
            if has_bench and (not has_in_progress_pick or is_aram_bench_session(session, queue_id)):
                self._handle_bench(session, my_team, bench)
            # Anything with an action to take -- pick or ban -- goes to the
            # draft assistant, whatever the queue is.
            self._perform_draft_assistant(session)

        # Auto-equip a non-default skin
        if self.config.get("auto_random_skin", True) and not self._skin_equipped:
            # ARAM-012: right after a bench swap this session still shows the
            # champion we swapped away from. Equipping from it chose a skin of
            # the old champion, and that PATCH put the player back on it (PC
            # log 2026-12-31: swapped to LeeSin, equipped Dragonslayer Trundle,
            # 2 s later back on Trundle, sniper stood down). Wait for a session
            # that shows the swapped-in champion.
            pending = getattr(self, "_sniper_picked_id", 0)
            if (pending and not getattr(self, "_sniper_overridden", False)
                    and my_champ_id != pending):
                return
            self._equip_random_skin(session)

    def _handle_bench(self, session, my_team, bench):
        """The ARAM bench: swap toward the priority list, or note what you kept.

        One switch, not two. This used to read
        `aram_bench_swap OR priority_picker.enabled` -- a merge written so that
        an orphaned Qt control would keep working. But two flags joined by OR
        make a feature that **cannot be turned off**: either one enables it,
        neither one disables it. The ARAM Picker icon writes
        `priority_picker.enabled`, so turning it off left `aram_bench_swap`
        still true and the sniper still swapping, with the icon reading OFF.
        That is the worst kind of control -- one that reports a state it does
        not have. The Qt screen that wrote the old key is gone, so nothing can
        clear it any more either; it is migrated once and then ignored.
        """
        priority_cfg = self.config.get("priority_picker", {}) or {}
        if bool(priority_cfg.get("enabled", False)):
            names = self._aram_priority_names()
            swapped = self._perform_priority_sniper(session, names)
            if not swapped and not self._sniper_overridden:
                self._maybe_reroll(session, names)
            return

        # Picker off: remember what you chose and what was on the bench, so the
        # list can be re-sorted around it when the draft ends.
        local_cell_id = session.get("localPlayerCellId")
        me = next((p for p in my_team if p.get("cellId") == local_cell_id), None)
        my_champ_id = me.get("championId", 0) if me else 0
        my_champ_name = self.assets.get_champ_name(my_champ_id) if my_champ_id else ""

        bench_names = []
        for entry in bench:
            cid = entry.get("championId")
            if not cid:
                continue
            name = self.assets.get_champ_name(cid)
            if name and name != str(cid):
                bench_names.append(name)

        if my_champ_name and my_champ_name != str(my_champ_id):
            self._tracked_champ_select_data = {
                "my_champ": my_champ_name,
                "bench": bench_names,
            }


    def _get_local_player(self, session):
        local_cell_id = session.get("localPlayerCellId")
        my_team = session.get("myTeam", [])
        return next((p for p in my_team if p["cellId"] == local_cell_id), None)

    def _equip_random_skin(self, session):
        """Pick a random non-default skin from the available skins for the current champion."""
        if not self.config.get("auto_random_skin", True):
            return

        try:
            me = self._get_local_player(session)
            if not me:
                return
            champ_id = me.get("championId", 0) or me.get("championPickIntent", 0)
            if not champ_id:
                return

            # Get available skins for this champion
            skins_req = self.lcu.request("GET", "/lol-champ-select/v1/skin-carousel-skins")
            if not skins_req or skins_req.status_code != 200:
                Logger.debug("Auto", f"Skin carousel request failed: {getattr(skins_req, 'status_code', 'None')}")
                return

            skins = skins_req.json()
            if not skins or not isinstance(skins, list):
                return

            base_skin_id = champ_id * 1000

            # ARAM-012: the carousel can lag a bench swap and still list the
            # previous champion's skins. Selecting one of those swaps you back,
            # so only ever choose a skin that belongs to this champion.
            def _belongs(s):
                owner = s.get("championId")
                if isinstance(owner, int) and owner > 0:
                    return owner == champ_id
                sid = s.get("id", 0)
                return isinstance(sid, int) and sid // 1000 == champ_id

            own_skins = [s for s in skins if isinstance(s, dict) and _belongs(s)]
            if not own_skins:
                Logger.debug("Auto", f"Skin carousel does not show champ {champ_id} yet "
                             f"({len(skins)} entries); retrying next tick")
                return
            skins = own_skins

            # Filter to owned/available non-default skins for this champion.
            def _is_selectable(s):
                if s.get("isBase", False):
                    return False
                if s.get("disabled", False):
                    return False
                if s.get("id", 0) == base_skin_id:
                    return False
                if s.get("unlocked") is True or s.get("isSelectable") is True or s.get("selected") is True:
                    return True
                ownership = s.get("ownership") or {}
                if isinstance(ownership, dict):
                    if ownership.get("owned") is True or ownership.get("rental", {}).get("rented") is True:
                        return True
                if s.get("owned") is True:
                    return True
                return False

            eligible_skins = [s for s in skins if _is_selectable(s)]
            if not eligible_skins:
                # Fallback: Any non-base, non-disabled skin in carousel
                eligible_skins = [
                    s for s in skins
                    if not s.get("isBase", False)
                    and s.get("id", 0) != base_skin_id
                    and not s.get("disabled", False)
                ]

            if not eligible_skins:
                Logger.debug("Auto", f"No non-default skins found for champ {champ_id} "
                             f"(total carousel entries: {len(skins)})")
                return

            chosen = random.choice(eligible_skins)
            skin_id = chosen.get("id", 0)
            if not skin_id:
                return

            skin_name = chosen.get("name", f"Skin #{skin_id}")
            success = False

            # 1. Primary Endpoint: /lol-champ-select/v1/session/my-selection
            res1 = self.lcu.request("PATCH", "/lol-champ-select/v1/session/my-selection", data={"selectedSkinId": skin_id})
            if res1 and res1.status_code in (200, 201, 204):
                success = True

            # 2. Secondary Endpoint: /lol-champ-select/v1/current-champion/skin
            if not success:
                res2 = self.lcu.request("PATCH", "/lol-champ-select/v1/current-champion/skin", data={"skinId": skin_id, "selectedSkinId": skin_id})
                if res2 and res2.status_code in (200, 201, 204):
                    success = True

            # 3. Action Endpoint: /lol-champ-select/v1/session/actions/{action_id}
            if not success and session:
                try:
                    local_cell_id = session.get("localPlayerCellId")
                    actions = session.get("actions", [])
                    for action_group in actions:
                        for act in action_group:
                            if act.get("actorCellId") == local_cell_id and act.get("type") in ("pick", "intent"):
                                act_id = act.get("id")
                                if act_id:
                                    res3 = self.lcu.request("PATCH", f"/lol-champ-select/v1/session/actions/{act_id}", data={"selectedSkinId": skin_id})
                                    if res3 and res3.status_code in (200, 201, 204):
                                        success = True
                                        break
                except Exception as exc:
                    Logger.debug("Automation", "_equip_random_skin suppressed an error", exc=exc)

            if success:
                self._log(f"Equipped: {skin_name}")
                self._skin_equipped = True
                self._skin_equipped_champ_id = champ_id
                Logger.info("Auto", f"Equipped skin '{skin_name}' ({skin_id}) for champ {champ_id}")
            else:
                Logger.debug("Auto", f"Skin PATCH failed for '{skin_name}' ({skin_id}) via all LCU endpoints")

        except Exception as e:
            Logger.error("Auto", f"Skin equip error: {e}")


    def _auto_equip_runes(self, session):
        """No-op: Runes feature removed to focus app exclusively on ARAM aspects."""
        self._runes_equipped = True
        return

    def _dodge_blacklist(self) -> list:
        """The blacklist as it is configured right now."""
        raw = self.config.get(DODGE_BLACKLIST, "") or ""
        if isinstance(raw, (list, tuple)):
            entries = list(raw)
        else:
            entries = str(raw).split(",")
        self._blacklist = [e.strip().lower() for e in entries if str(e).strip()]
        return self._blacklist

    def _force_close_client(self, reason: str) -> bool:
        """Close the League Client.

        This is the most destructive thing the engine does — it terminates
        the client mid-draft. It used to run unguarded: no switch, no
        try/except, and Windows-only `creationflags` that raise on any other
        platform straight into the tick's error killswitch.
        """
        if sys.platform != "win32":
            Logger.warning(
                "Automation",
                "Refusing to force-close the client: that is Windows-only.",
                reason=reason,
            )
            return False
        try:
            subprocess.run(
                ["taskkill", "/IM", "LeagueClient.exe", "/F"],
                creationflags=NO_WINDOW,
                timeout=10,
                shell=False,
            )
        except Exception as exc:
            Logger.error(
                "Automation", f"Could not close the client ({reason}).", exc=exc
            )
            return False
        Logger.action(
            "Automation", f"Force-closed the League Client: {reason}",
            reason=reason,
        )
        return True

    def _handle_auto_dodge(self, session):
        # Two gates, deliberately. The list alone used to be enough, so a
        # stale value left in config.json would kill the client mid-draft
        # with no way to see the list, let alone clear it.
        if not self.config.get(DODGE_BLACKLIST_ENABLED, False):
            return
        if not self._dodge_blacklist():
            return
        
        my_cell = session.get("localPlayerCellId")
        my_team = session.get("myTeam", [])
        
        su_ids = []
        for p in my_team:
            if p.get("cellId") == my_cell: continue
            su_id = p.get("summonerId", 0)
            if su_id:
                su_ids.append(su_id)

        if su_ids:
            encoded_ids = urllib.parse.quote(json.dumps(su_ids))
            req = self.lcu.request("GET", f"/lol-summoner/v2/summoners?ids={encoded_ids}", silent=True)
            if req and req.status_code == 200:
                for summoner_data in req.json():
                    name = summoner_data.get("gameName", "").lower()
                    tag = summoner_data.get("tagLine", "").lower()
                    full_name = f"{name}#{tag}"

                    if name in self._blacklist or full_name in self._blacklist:
                        self._log(f"BLACKLIST MATCH: {full_name}. Dodging immediately.")
                        self._force_close_client(f"blacklisted player {full_name}")
                        return

    def _handle_chat_warden(self, session):
        # Reads every message in the lobby. That is a thing to opt into, not
        # something to do by default with no switch and no screen admitting
        # it happens.
        if not self.config.get(CHAT_WARDEN_ENABLED, False):
            return
        chat_room = session.get("chatDetails", {}).get("chatRoomName")
        if not chat_room: return
        
        if self._chat_warden_warned: return

        req = self.lcu.request("GET", f"/lol-chat/v1/conversations/{chat_room}/messages", silent=True)
        if not req or req.status_code != 200: return
        
        msgs = req.json()
        for m in msgs:
            text = m.get("body", "").lower()
            for kw in self._toxic_keywords:
                if kw in text:
                    self._chat_warden_warned = True
                    self._log(f"Toxicity detected in lobby: '{kw}'")
                    try:
                        from core.events import EventBus
                        EventBus.emit("toast_requested", f"Toxicity Warning: A teammate typed '{kw}'", "Toxicity Warning", "warning")
                    except Exception as e:
                        Logger.debug("Auto", f"Toast notification failed: {e}")
                    return

    def _perform_arena_synergy(self, session):
        me = self._get_local_player(session)
        if not me:
            return

        actions = session.get("actions", [])
        my_action = None
        for row in actions:
            for action in row:
                if action.get("actorCellId") == me.get("cellId") and not action.get("completed"):
                    my_action = action
                    break
            if my_action:
                break

        if not my_action:
            return

        # Cache banned IDs once for both phases
        # Real sessions carry bans in `bans.{myTeamBans,theirTeamBans}` and as
        # completed ban actions; `bannedChampions` never appeared in a capture.
        banned_ids = [
            b.get("championId", 0) if isinstance(b, dict) else b
            for b in session.get("bannedChampions", [])
        ]
        bans = session.get("bans") or {}
        banned_ids += list(bans.get("myTeamBans") or []) + list(bans.get("theirTeamBans") or [])
        banned_ids += [
            a.get("championId", 0)
            for row in actions for a in row
            if a.get("type") == "ban" and a.get("completed")
        ]
        banned_ids = [b for b in banned_ids if isinstance(b, int) and b > 0]

        action_type = my_action.get("type", "")
        if action_type == "ban":
            self._handle_arena_ban(session, my_action, banned_ids)
        elif action_type == "pick":
            self._handle_arena_pick(session, me, my_action, banned_ids)
        else:
            # Fallback for empty or unknown action types
            if my_action.get("isAllyAction", True) and not my_action.get("completed"):
                self._log(f"Arena: Unknown action type '{action_type}'. Assuming pick.")
                self._handle_arena_pick(session, me, my_action, banned_ids)

    def _handle_arena_ban(self, session, action, banned_ids):
        arena_ban = self.config.get("arena_ban", "")
        if not arena_ban:
            return
            
        ban_id = self.assets.name_to_id.get(arena_ban.lower(), 0)
        if not ban_id or ban_id in banned_ids:
            return

        now = time.time()
        action_id = action.get("id", 0)
        current_hover = action.get("championId", 0)
        
        timer = session.get("timer", {})
        time_left_ms = phase_time_left_ms(timer, default=15000)
        instant_ban = self.config.get("arena_instant_ban", False)
        
        if current_hover != ban_id and (now - getattr(self, "_last_synergy_patch", 0) > 0.5):
            self._log(f"Arena: Hovering Ban {arena_ban}")
            self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                      {"championId": ban_id},
                      what=f"Arena: hovered ban {arena_ban}", champion_id=ban_id)
            self._last_synergy_patch = now
            self._synergy_patch_time = now
            
        elif current_hover == ban_id:
            time_since_patch = now - getattr(self, "_synergy_patch_time", 0)
            if time_since_patch > 0.5 and (instant_ban or time_left_ms <= 2000) and (now - getattr(self, "_last_synergy_patch", 0) > 0.5):
                log_msg = "(Instant)" if instant_ban else "(<2s left)"
                self._log(f"Arena: Locking Ban {arena_ban} {log_msg}")
                self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                          {"championId": ban_id, "completed": True},
                          what=f"Arena: banned {arena_ban}", champion_id=ban_id)
                self._last_synergy_patch = now

    def _handle_arena_pick(self, session, me, action, banned_ids):
        action_id = action.get("id", 0)
        # -3 is the Bravery placeholder; never hover or lock it as a champion.
        current_hover = max(0, int(action.get("championId") or 0))
        now = time.time()
        
        pairs = self.config.get("arena_pairs", []) or []
        from services.draft.arena import champion_of, partner_target
        pair_names = {str(p.get("teammate", "")).lower() for p in pairs if p.get("enabled", True)}
        teammate = partner_target(session, pair_names, self.assets.get_champ_name)
        target_id = champion_of(teammate) if teammate else 0

        mapped_me_list = []
        
        if target_id != 0:
            teammate_champ_name = self.assets.get_champ_name(target_id)
            if teammate_champ_name:
                teammate_name_lower = teammate_champ_name.lower()
                for pair in pairs:
                    if pair.get("enabled", True) and pair.get("teammate", "").lower() == teammate_name_lower:
                        val = pair.get("me", [])
                        mapped_me_list = val if isinstance(val, list) else [val]
                        break

        if not mapped_me_list:
            fallback = self.config.get("arena_fallback_pick", "")
            if not fallback:
                fallback = self.config.get("auto_pick", "") # Try legacy auto_pick
                
            if fallback:
                mapped_me_list = [fallback]
                
        mapped_my_id, mapped_me_champ = 0, ""
        
        # Try arena pairs or arena fallback first
        if mapped_me_list:
            for champ_name in mapped_me_list:
                if champ_name.lower() in ("bravery", "random"):
                    if getattr(self, "_bravery_pick_id", 0) in banned_ids or getattr(self, "_bravery_pick_id", 0) == target_id:
                        self._bravery_pick_id = 0
                    if not getattr(self, "_bravery_pick_id", 0):
                        req = self.lcu.request("GET", "/lol-champ-select/v1/pickable-champion-ids", silent=True)
                        if req and req.status_code == 200:
                            pickable = req.json()
                            valid = [cid for cid in pickable if cid not in banned_ids and cid != target_id]
                            if valid:
                                self._bravery_pick_id = random.choice(valid)
                    if getattr(self, "_bravery_pick_id", 0):
                        mapped_my_id = self._bravery_pick_id
                        mapped_me_champ = self.assets.get_champ_name(mapped_my_id) or "Random"
                        break
                else:
                    cid = self.assets.name_to_id.get(champ_name.lower())
                    if cid and cid not in banned_ids and cid != target_id:
                        mapped_my_id = cid
                        mapped_me_champ = champ_name
                        break
                    
        # If still 0, try global auto_pick
        if mapped_my_id == 0:
            legacy_fallback = self.config.get("auto_pick", "")
            if legacy_fallback:
                cid = self.assets.name_to_id.get(legacy_fallback.lower())
                if cid and cid not in banned_ids and cid != target_id:
                    mapped_my_id = cid
                    mapped_me_champ = legacy_fallback
                
        timer = session.get("timer", {})
        time_left_ms = phase_time_left_ms(timer, default=15000)
        
        # Check if teammate has locked by inspecting their action
        teammate_locked = False
        if teammate:
            actions = session.get("actions", [])
            for row in actions:
                for act in row:
                    if act.get("actorCellId") == teammate.get("cellId") and act.get("type") == "pick":
                        if act.get("completed", False):
                            teammate_locked = True
                        break
                if teammate_locked:
                    break
                    
        # Fallback to championId check just in case
        if not teammate_locked and target_id != 0 and teammate and (teammate.get("championId") or 0) > 0:
            teammate_locked = True

        # Handle Hovering
        if mapped_my_id != 0 and current_hover != mapped_my_id:
            if now - getattr(self, "_last_synergy_patch", 0) > 0.5:
                self._log(f"Arena: Selecting {mapped_me_champ}...")
                self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                          {"championId": mapped_my_id},
                          what=f"Arena: hovered {mapped_me_champ}",
                          champion_id=mapped_my_id)
                self._last_synergy_patch = now
                self._synergy_patch_time = now
        else:
            # Handle Locking
            if self.config.get("arena_auto_lock", False):
                # Lock if we are hovering something valid, AND (it's our target OR we have no target)
                lock_target = mapped_my_id if mapped_my_id != 0 else current_hover
                
                if lock_target != 0 and current_hover == lock_target:
                    time_since_patch = now - getattr(self, "_synergy_patch_time", 0)
                    if time_since_patch > 0.5 and (time_left_ms <= 2000 or teammate_locked) and (now - getattr(self, "_last_synergy_patch", 0) > 0.5):
                        champ_str = mapped_me_champ if mapped_my_id != 0 else self.assets.get_champ_name(current_hover)
                        log_msg = "(Teammate Locked)" if teammate_locked else "(<2s left)"
                        self._log(f"Arena: Locking Pick {champ_str} {log_msg}")
                        self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                  {"championId": lock_target, "completed": True},
                                  what=f"Arena: locked in {champ_str}",
                                  champion_id=lock_target)
                        self._last_synergy_patch = now

    def _explain_no_pick(self, session, teammate_hovers) -> str:
        """Say why Auto Pick did nothing, in terms the user can act on."""
        priority_list = self.draft_engine.pick_priorities_for(session)

        if not priority_list:
            return "Draft: your priority list is empty, so Auto Pick has nothing to choose."

        hovered = [cid for cid in priority_list if cid in teammate_hovers]
        if hovered:
            names = ", ".join(
                self.assets.get_champ_name(cid) or str(cid) for cid in hovered
            )
            plural = "them" if len(hovered) > 1 else "it"
            return (
                f"Draft: Skipping pick {names} because a teammate is hovering {plural}."
            )

        return "Draft: no champion in your priority list is available."

    # ------------------------------------------------------- hover bookkeeping
    def _already_sent(self, action_id, champion_id) -> bool:
        """Have we already had this exact hover accepted for this action?

        The client is the wrong thing to ask. In ARAM it answers a hover PATCH
        with 204 and then reports the action's championId as 0 anyway, so
        "did it take?" cannot be read back out of the session. What we can know
        for certain is what we sent and whether the client accepted it.
        """
        return self._hovered_actions.get(action_id) == champion_id

    def _note_sent(self, action_id, champion_id) -> None:
        """Record an accepted hover. Only ever called after `_act` returns True."""
        self._hovered_actions[action_id] = champion_id

    def _already_locked(self, action_id) -> bool:
        """Have we already locked in this draft action?"""
        return action_id in self._locked_actions

    def _note_locked(self, action_id) -> None:
        """Record an action as locked."""
        self._locked_actions.add(action_id)

    def _perform_draft_assistant(self, session):
        me = self._get_local_player(session)
        if not me:
            return

        # No assigned position is normal, not a reason to stop: ARAM, blind
        # pick and most rotating modes never assign one. Returning here meant
        # the draft assistant did nothing at all in those modes — which is
        # every ARAM game. PriorityEngine already falls back to the general
        # list when the role is empty.
        assigned = (me.get("assignedPosition") or "").upper()
        
        # Find active action for me
        actions = session.get("actions", [])
        my_action = None
        for row in actions:
            for action in row:
                if (
                    action.get("actorCellId") == me.get("cellId")
                    and action.get("isInProgress")
                    and not action.get("completed")
                ):
                    my_action = action
                    break
            if my_action:
                break

        if not my_action:
            return

        action_type = my_action.get("type", "")
        action_id = my_action.get("id", 0)
        
        my_team = session.get("myTeam", [])
        banned_champ_ids = []
        for b in session.get("bannedChampions", []):
            if isinstance(b, dict): banned_champ_ids.append(b.get("championId", 0))
            else: banned_champ_ids.append(b)

        now = time.time()

        if action_type == "ban":
            my_cell_id = me.get("cellId")
            teammate_hovers = {
                champ_id
                for p in my_team
                if p.get("cellId") != my_cell_id
                for champ_id in (p.get("championPickIntent", 0), p.get("championId", 0))
                if champ_id > 0
            }
            
            # Ban candidates come from the same place the Bans screen writes,
            # via the same engine the UI previews with: PriorityEngine, keyed
            # by `core.config_keys`, working in champion **ids**.
            #
            # This block used to read `ban_{role}_1..3`, then `auto_ban_list`,
            # then `auto_ban_1..15` - three key families, none of which any
            # screen has ever written. It then resolved each entry through
            # `assets.name_to_id`, expecting champion *names*, while the UI
            # stores ids. Auto Ban could not ban anything.
            ban_candidates = []
            if self.config.get("auto_ban_enabled", False):
                try:
                    ban_candidates = self.draft_engine._get_ban_priorities_for_role(
                        assigned or ""
                    )
                except Exception as exc:
                    self._log(f"Draft: could not read your ban list ({exc})")
                    ban_candidates = []

                if not ban_candidates and not self._warned_empty_bans:
                    # Switched on with an empty list is a real state, and a
                    # silent one. Say it once rather than letting the phase
                    # pass with nothing happening.
                    self._warned_empty_bans = True
                    self._log("Draft: Auto Ban is on but your ban list is empty.")

            for ban_id in ban_candidates:
                ban_id = int(ban_id or 0)
                if ban_id <= 0:
                    continue
                ban_name = self.assets.get_champ_name(ban_id) or str(ban_id)

                if ban_id in banned_champ_ids:
                    continue
                if ban_id in teammate_hovers and self.config.get("auto_ban_respect_hovers", True):
                    self._log(f"Draft: Skipping ban {ban_name} because a teammate is hovering it.")
                    continue

                already_hovered = (
                    self._already_sent(action_id, ban_id)
                    or my_action.get("championId") == ban_id
                )
                if (not already_hovered
                        and (now - self._last_draft_action_time > 0.5)):
                    self._log(f"Draft: Hovering Ban {ban_name}")
                    if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                 {"championId": ban_id},
                                 what=f"Draft: hovered ban {ban_name}",
                                 champion_id=ban_id, role=assigned or "unassigned"):
                        self._note_sent(action_id, ban_id)
                    self._last_draft_action_time = now
                elif already_hovered and not self._already_locked(action_id):
                    # Committing a ban is gated on Auto Ban, not on Auto Lock
                    # In. They are separate decisions: someone who wanted bans
                    # handled but picks made by hand got a ban that hovered
                    # forever and was never spent.
                    if now - self._last_draft_action_time > 0.5:
                        self._log(f"Draft: Locking Ban {ban_name}")
                        if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                  {"championId": ban_id, "completed": True},
                                  what=f"Draft: banned {ban_name}",
                                  champion_id=ban_id, role=assigned or "unassigned"):
                            self._note_locked(action_id)
                        self._last_draft_action_time = now
                break

        elif action_type == "pick":
            # ARAM-015: in ARAM Mayhem the pick action is the "Pick Your
            # Champion" card. With the ARAM Picker on, locking a card the
            # moment champ select opens took a dealt champion instead of
            # waiting for the priority pick, and the bench sniper's later swap
            # to a priority champion did not stick (PC log 2027-01-01: locked
            # Twitch, swapped to Draven, back on Twitch 2 s later, sniper
            # stood down). Leave the card alone and let the bench sniper pick
            # by priority once you hold a champion.
            if self._mayhem_card_pick_left_to_sniper(session):
                if not self._warned_mayhem_card_pick:
                    self._warned_mayhem_card_pick = True
                    self._log(
                        "ARAM: ARAM Picker is on, so the Mayhem card pick is left "
                        "alone and the bench decides by your priority list."
                    )
                return
            from itertools import chain
            enemy_team = session.get("theirTeam", [])
            # Exclude my own cell: the champion I am currently hovering is not
            # "taken by someone else". Counting it meant that once the engine
            # hovered a pick, its own hover blocked it from ever locking in.
            my_cell = me.get("cellId")
            picked_ids = {
                cid
                for p in chain(my_team, enemy_team)
                if p.get("cellId") != my_cell and (cid := p.get("championId", 0)) > 0
            }
            
            my_cell_id = me.get("cellId")
            teammate_hovers = {
                champ_id
                for p in my_team
                if p.get("cellId") != my_cell_id
                for champ_id in (p.get("championPickIntent", 0), p.get("championId", 0))
                if champ_id > 0
            }
                    
            # Pick selection is delegated to PriorityEngine - the same code
            # the Champ Select screen previews with, and the only one with
            # tests. It reads `priority_list` / `aram_priority_list` (and the
            # per-role override) as champion ids, applies availability, bans,
            # teammate hovers and role validity, and falls back down the list.
            #
            # This block used to iterate `pick_{role}_1..3`, keys no screen has
            # ever written, resolving them through `assets.name_to_id` as
            # champion *names* while the UI stores ids. Auto Pick could not
            # pick anything, and the recommendation shown on screen was
            # produced by completely different code from the one acting.
            # ARAM-011: in subset-pick modes (ARAM Mayhem's "Pick Your
            # Champion" cards) only the offered champions can be picked. The
            # LCU answers 204 to a PATCH for any other champion and then
            # ignores it, so picking straight off the priority list "locked
            # in" Karthus while the draft ended on whatever card was left.
            offered = self._subset_pick_ids(session)
            try:
                if offered is None:
                    decision = self.draft_engine.evaluate_pick(session)
                else:
                    ranked = [
                        cid for cid in self.draft_engine.pick_priorities_for(session)
                        if cid in offered
                    ]
                    # An empty custom list would fall back to the full list,
                    # which is exactly the ignored pick this guards against.
                    decision = (
                        self.draft_engine.evaluate_pick(session, custom_priorities=ranked)
                        if ranked else None
                    )
            except Exception as exc:
                self._log(f"Draft: could not choose a champion ({exc})")
                decision = None

            if decision is None and offered is not None:
                if not self._warned_empty_picks:
                    self._warned_empty_picks = True
                    if offered:
                        names = ", ".join(
                            self.assets.get_champ_name(cid) or str(cid) for cid in sorted(offered)
                        )
                        self._log(
                            f"Draft: none of the offered champions ({names}) is on your list, "
                            "so the pick is yours."
                        )
                    else:
                        self._log(
                            "Draft: could not read the offered champions, so the pick is yours."
                        )
            elif decision is None:
                if not self._warned_empty_picks:
                    self._warned_empty_picks = True
                    # `evaluate_pick` returns None both for "your list is
                    # empty" and for "every champion on it is taken", and the
                    # single message it used to print described neither
                    # accurately. The most common cause by far is a teammate
                    # hovering your first choice, so say that, by name.
                    self._log(self._explain_no_pick(session, teammate_hovers))
            else:
                pick_id = int(decision.champion_id or 0)
                pick_name = self.assets.get_champ_name(pick_id) or str(pick_id)

                blocked = (
                    pick_id in banned_champ_ids
                    or pick_id in picked_ids
                    or pick_id in teammate_hovers
                )
                if blocked and pick_id in teammate_hovers:
                    self._log(
                        f"Draft: Skipping pick {pick_name} because a teammate is hovering it."
                    )

                if pick_id > 0 and not blocked:
                    self._warned_empty_picks = False
                    may_lock = bool(
                        self.config.get("auto_lock_in", False)
                        or self.config.get("auto_pick", False)
                        or (self.config.get("priority_picker", {}) or {}).get("enabled", False)
                    )
                    may_hover = bool(
                        self.config.get("auto_hover", False)
                        or may_lock
                    )
                    already_hovered = (
                        self._already_sent(action_id, pick_id)
                        or my_action.get("championId") == pick_id
                    )
                    if (may_hover
                            and not already_hovered
                            and (now - self._last_draft_action_time > 0.5)):
                        self._log(f"Draft: Hovering Pick {pick_name}")
                        if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                     {"championId": pick_id},
                                     what=f"Draft: hovered {pick_name}",
                                     champion_id=pick_id, role=assigned or "unassigned"):
                            self._note_sent(action_id, pick_id)
                        self._last_draft_action_time = now
                    elif (already_hovered or not may_hover) and may_lock and not self._already_locked(action_id):
                        if now - self._last_draft_action_time > 0.5:
                            self._log(f"Draft: Locking Pick {pick_name}")
                            if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                      {"championId": pick_id, "completed": True},
                                      what=f"Draft: locked in {pick_name}",
                                      champion_id=pick_id,
                                      role=assigned or "unassigned"):
                                self._note_locked(action_id)
                            self._last_draft_action_time = now

    def _mayhem_card_pick_left_to_sniper(self, session) -> bool:
        """True when the ARAM Picker, not the Mayhem card pick, should choose."""
        session = session or {}
        priority_cfg = self.config.get("priority_picker", {}) or {}
        if not isinstance(priority_cfg, dict) or not bool(priority_cfg.get("enabled", False)):
            return False
        if not self._aram_priority_names():
            return False
        if session.get("allowSubsetChampionPicks") is True:
            return True
        queue_id = (
            session.get("queueId")
            or (session.get("gameConfig") or {}).get("queueId")
            or getattr(self, "current_queue_id", None)
        )
        try:
            from core.aram_queue import QUEUE_ARAM_MAYHEM
            return int(queue_id) == QUEUE_ARAM_MAYHEM
        except (TypeError, ValueError):
            return False

    def _subset_pick_ids(self, session):
        """The champions you may pick when the mode offers a subset, else None.

        ARAM Mayhem (and other modes with `allowSubsetChampionPicks`) deal
        each player a few champion cards; the offered ids live at
        `/lol-lobby-team-builder/champ-select/v1/subset-champion-list`, not in
        the session. Returns None for normal drafts, and an empty frozenset
        when the subset could not be read, so callers never fall back to
        picking a champion the client will silently ignore.
        """
        if not (session or {}).get("allowSubsetChampionPicks"):
            return None
        try:
            res = self.lcu.request(
                "GET", "/lol-lobby-team-builder/champ-select/v1/subset-champion-list",
                silent=True,
            )
        except Exception:
            return frozenset()
        if res is None or getattr(res, "status_code", 0) != 200:
            return frozenset()
        try:
            raw = res.json()
        except Exception:
            return frozenset()
        ids = set()
        for item in raw if isinstance(raw, list) else ():
            cid = item.get("championId", 0) if isinstance(item, dict) else item
            try:
                cid = int(cid or 0)
            except (TypeError, ValueError):
                continue
            if cid > 0:
                ids.add(cid)
        return frozenset(ids)

    def _aram_priority_names(self):
        """
        The ARAM bench order, as champion names, from the ARAM screen.

        The bench sniper reads `priority_picker["list"]` which is a list of
        champion names written by the CustomTkinter UI.
        
        The Qt UI briefly wrote `aram_priority_list` as champion *ids*. We
        use that as a fallback.
        """
        ui_list = (self.config.get("priority_picker", {}) or {}).get("list", [])
        if ui_list:
            return [str(n) for n in ui_list if str(n).strip()]

        from core.config_keys import ARAM_PRIORITY_LIST, read_champion_ids

        ids = read_champion_ids(self.config, ARAM_PRIORITY_LIST)
        if ids:
            names = []
            for cid in ids:
                name = self.assets.get_champ_name(cid)
                if name and name != str(cid):
                    names.append(name)
            if names:
                return names
        
        return []

    #: How far down your ARAM list still counts as an acceptable champion.
    REROLL_ACCEPTABLE_RANK = 3

    def _maybe_reroll(self, session, priority_list):
        """
        Reroll when the champion you were given is not one you wanted.

        "Always Reroll Below Top 3" was a switch on the ARAM screen writing
        `aram_auto_reroll`, a key nothing read — there was no reroll logic in
        the engine at all, only a manual endpoint exposed to the mobile API.

        Rerolling is spendable and irreversible, so this is deliberately
        conservative: only with the switch on, only with points in hand, only
        when the current champion is outside the top of your list, only once
        per session tick, and never when the bench already offers something
        better (the sniper handles that case for free).
        """
        if not self.config.get("aram_auto_reroll", False):
            return
        if getattr(self, "_sniper_overridden", False):
            return
        if not priority_list:
            return
        if int(session.get("rerollsRemaining", 0) or 0) <= 0:
            return

        me = self._get_local_player(session)
        my_champ_id = me.get("championId", 0) if me else 0
        if not my_champ_id:
            return

        my_name = self.assets.get_champ_name(my_champ_id) or ""
        acceptable = priority_list[: self.REROLL_ACCEPTABLE_RANK]
        acceptable_keys = {k for k in (champion_match_key(n) for n in acceptable) if k}
        my_key = champion_match_key(my_name)
        if my_key and my_key in acceptable_keys:
            return

        # A swap is free and a reroll is not; if the bench already holds
        # something acceptable, let the sniper take it instead.
        bench_keys = {
            champion_match_key(self.assets.get_champ_name(c.get("championId")))
            for c in session.get("benchChampions", []) or []
        }
        if bench_keys & acceptable_keys:
            return

        now = time.time()
        if now - getattr(self, "_last_reroll_time", 0.0) < 2.0:
            return

        self._log(f"ARAM: Rerolling {my_name or my_champ_id} (not in your top {self.REROLL_ACCEPTABLE_RANK})")
        self._act("POST", "/lol-champ-select/v1/session/my-selection/reroll",
                  what=f"ARAM: rerolled {my_name or my_champ_id}",
                  champion_id=my_champ_id)
        self._last_reroll_time = now

    def _perform_priority_sniper(self, session, priority_list):
        """Swap to the best champion on the bench — once, unless asked again.

        The user's own choice outranks the priority list. Without the
        stand-down below, this fought them: it swapped to their top pick, they
        swapped away, the pick went back on the bench still ranked above what
        they now had, the cooldown expired, and it swapped them back. The log
        shows that happening three times in eight seconds — the champion the
        user wanted was unreachable for the whole draft.

        A time cooldown cannot fix that, because the situation is identical
        every time it expires. What ends it is remembering that we already
        acted and noticing that the champion changed to something we did not
        choose.
        """
        if not priority_list: return False
        if self._sniper_overridden: return False
        bench = session.get("benchChampions", [])
        if not bench: return False

        me = self._get_local_player(session)
        my_champ_id = me.get("championId", 0) if me else 0
        # ARAM-010: ARAM Mayhem opens champ select with a pick action in
        # progress and championId 0 until you hold a champion (card phase), but
        # the bench is already visible. A bench swap in that window returns
        # 204 and does nothing, so the sniper fired the same swap every tick
        # (Lucian x5, Aurelion Sol x5 in the 2026-12-29 PC log), then a
        # champion arrived, looked like a manual override, and the
        # sniper stood down without ever getting the priority pick. Wait for
        # a real champion before acting.
        if not my_champ_id or my_champ_id <= 0:
            return False
        my_champ_name = self.assets.get_champ_name(my_champ_id) if my_champ_id else ""

        # Did the user move off what we picked? Then they have overruled us.
        if self._sniper_picked_id and my_champ_id > 0 and my_champ_id != self._sniper_picked_id:
            now = time.time()
            # Give the LCU state a moment to reflect our swap before assuming the user overrode it
            if now - self._last_priority_swap < PRIORITY_SWAP_COOLDOWN:
                return False
            
            self._sniper_overridden = True
            self._log(
                "Sniper: you picked your own champion, so ARAM Picker is "
                "standing down for this draft."
            )
            Logger.action(
                "Automation",
                "Bench sniper stood down: the player overrode its pick.",
                picked=self._sniper_picked_id, now=my_champ_id,
            )
            return False
        
        # ⚡ Bolt: Fast-path priority sniper early-return optimization.
        # Instead of traversing the entire bench and evaluating every champion against a priority map,
        # we index the bench for O(1) lookups, then walk down the sorted priority list.
        # The first priority champion found on the bench is mathematically guaranteed to be the best,
        # allowing an instant early-return break without further iteration.
        # Keys are normalised so "Kai'Sa" in the list matches the Data Dragon
        # key "Kaisa" returned by get_champ_name (ARAM-004).
        bench_map = {}
        for champ in bench:
            cid = champ.get("championId")
            cname = self.assets.get_champ_name(cid)
            key = champion_match_key(cname) if cname else ""
            if key and key not in bench_map:
                bench_map[key] = cid

        my_priority_idx = 9999
        found_idx = find_champion_index(priority_list, my_champ_name) if my_champ_name else None
        if found_idx is not None:
            my_priority_idx = found_idx

        best_bench_champ = None
        best_bench_id = 0
        best_bench_idx = 9999

        for i, target_name in enumerate(priority_list):
            if i >= my_priority_idx:
                # We've reached or passed our current champion's priority.
                # Any further matches would be downgrades.
                break

            target_key = champion_match_key(target_name)
            if target_key and target_key in bench_map:
                # Guaranteed best pick due to priority list ordering
                best_bench_champ = target_name
                best_bench_id = bench_map[target_key]
                best_bench_idx = i
                break

        if best_bench_id != 0:
            now = time.time()

            if now - self._last_priority_swap < PRIORITY_SWAP_COOLDOWN: return False
            
            self._log(f"Sniper: Found {best_bench_champ}! Swapping...")
            ok = self._act("POST", f"/lol-champ-select/v1/session/bench/swap/{best_bench_id}",
                           what=f"ARAM: swapped to {best_bench_champ} from the bench",
                           champion_id=best_bench_id)
            self._last_priority_swap = now
            if not ok:
                # Bench swap failed (e.g. HTTP 500 because a teammate took the
                # champion first). Keep _sniper_picked_id unchanged so the next
                # tick does not misinterpret our unchanged champion as a manual
                # override and permanently stand down.
                return False
            self._sniper_picked_id = best_bench_id
            # Reset skin flag so we re-equip for the new champion
            self._skin_equipped = False
            return True
        return False

    def leave_friend_lobby_and_cooldown(self, friend_name: Optional[str] = None) -> bool:
        """
        Leaves any current lobby and places a 5-minute auto-join cooldown on all friends/party IDs,
        pausing auto-join for 30 seconds so match search and lobby creation can complete undisturbed.
        """
        now = time.time()
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        # 1. Immediately pause auto-join for 30 seconds
        self._pause_auto_join_until = now + 30.0

        # 2. Immediately collect current auto-joined friend and party_id for 5-minute cooldown
        current_friend = getattr(self, "_current_auto_joined_friend", None)
        current_party_id = getattr(self, "_current_auto_joined_party_id", None)

        friends_to_cooldown = set()
        if friend_name:
            fn = friend_name.strip().lower()
            friends_to_cooldown.add(fn)
            friends_to_cooldown.add(fn.split("#")[0])

        if current_friend:
            cf = current_friend.strip().lower()
            friends_to_cooldown.add(cf)
            friends_to_cooldown.add(cf.split("#")[0])

        if current_party_id:
            friends_to_cooldown.add(current_party_id.strip().lower())

        # Check LCU lobby for additional members and party ID
        if self.lcu and getattr(self.lcu, "is_connected", False):
            try:
                my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
                if my_res and my_res.status_code == 200:
                    my_lobby = my_res.json()
                    p_id = my_lobby.get("partyId")
                    if p_id:
                        friends_to_cooldown.add(p_id.strip().lower())

                    local_member = my_lobby.get("localMember", {})
                    local_puuid = local_member.get("puuid")
                    local_id = local_member.get("summonerId")
                    members = my_lobby.get("members", [])

                    for m in members:
                        m_puuid = m.get("puuid")
                        m_id = m.get("summonerId")
                        if (local_puuid and m_puuid == local_puuid) or (local_id and m_id == local_id):
                            continue
                        g_name = (m.get("gameName") or m.get("summonerName") or m.get("name") or "").strip()
                        g_tag = (m.get("gameTag") or "").strip()
                        if g_name:
                            friends_to_cooldown.add(g_name.lower())
                            if g_tag:
                                friends_to_cooldown.add(f"{g_name}#{g_tag}".lower())
            except Exception as e:
                Logger.debug("Auto", f"Lobby member check error: {e}")

        # Lock in 5-minute cooldown for all identifiers
        for fn in friends_to_cooldown:
            if fn:
                self._auto_joined_friends_cooldown[fn] = now + 300.0  # 5 minutes

        self._current_auto_joined_friend = None
        self._current_auto_joined_party_id = None

        # Execute lobby leaves
        if self.lcu and getattr(self.lcu, "is_connected", False):
            try:
                self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search", silent=True)
                time.sleep(0.15)
                self.lcu.request("DELETE", "/lol-lobby/v2/lobby", silent=True)
                time.sleep(0.25)
            except Exception as exc:
                Logger.debug("Automation", "leave_friend_lobby_and_cooldown suppressed an error", exc=exc)

        if friends_to_cooldown:
            names_str = ", ".join(sorted(friends_to_cooldown))
            self._log(f"Paused auto-joining {names_str} for 5 minutes.")
            Logger.info("AutoJoin", f"Applied 5-minute auto-join cooldown to: {names_str}")

        return True

    def reset_auto_join_cooldowns(self, name: Optional[str] = None) -> None:
        """Clears 5-minute auto-join cooldown timers for a specific friend or all friends."""
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        self._pause_auto_join_until = 0.0

        if name:
            key = name.strip().lower()
            self._auto_joined_friends_cooldown.pop(key, None)
            base_key = key.split("#")[0]
            self._auto_joined_friends_cooldown.pop(base_key, None)
            self._log(f"Cleared auto-join cooldown for friend '{name}'.")
            Logger.info("AutoJoin", f"Cleared auto-join cooldown for '{name}'.")
        else:
            self._auto_joined_friends_cooldown.clear()
            self._log("Cleared all friend auto-join cooldown timers.")
            Logger.info("AutoJoin", "Cleared all friend auto-join cooldown timers.")

    def _check_friend_lobby(self, phase):
        # We only try to join when not in game/champ select/readycheck
        if phase in ("InProgress", "ChampSelect", "ReadyCheck"):
            return

        if not self.config.get(AUTO_JOIN_ENABLED, False):
            return

        now = time.time()

        # Check temporary pause flag (e.g. while match search / lobby creation is in progress)
        if now < getattr(self, "_pause_auto_join_until", 0.0):
            return

        # Defensive initialization for cooldown dict
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        # Purge expired cooldowns
        self._auto_joined_friends_cooldown = {
            name: exp for name, exp in self._auto_joined_friends_cooldown.items()
            if exp > now
        }

        # Check if we are still in our auto-joined lobby
        if getattr(self, "_current_auto_joined_party_id", None):
            my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
            if my_res and my_res.status_code == 200:
                my_lobby = my_res.json()
                if my_lobby.get("partyId") != self._current_auto_joined_party_id:
                    self._current_auto_joined_party_id = None
                    self._current_auto_joined_friend = None
            else:
                self._current_auto_joined_party_id = None
                self._current_auto_joined_friend = None

        friend_list = self.config.get("auto_join_list", [])
        active_friends = [f for f in friend_list if f.get("enabled") and f.get("name", "").strip()]
        if not active_friends:
            return

        from core.state import State
        friends = State.friends

        # Fallback if State is empty (first run before WS push)
        if not friends or not isinstance(friends, list):
            res = self.lcu.request("GET", "/lol-chat/v1/friends", silent=True)
            if res and res.status_code == 200:
                friends = res.json()
                State.friends = friends
            else:
                return

        # Fast-path priority sniper indexing
        friend_map = {}
        for f in friends:
            game_name = f.get("gameName", "") or f.get("name", "")
            game_tag = f.get("gameTag", "")
            combo_name = f"{game_name}#{game_tag}" if game_tag else game_name
            
            friend_map[game_name.lower()] = f
            if combo_name:
                friend_map[combo_name.lower()] = f

        for target_dict in active_friends:
            raw_name = target_dict.get("name", "").strip().lower()
            base_name = raw_name.split("#")[0] if "#" in raw_name else raw_name

            f = friend_map.get(raw_name) or friend_map.get(base_name)
            if not f:
                continue

            game_name = f.get("gameName", "") or f.get("name", "")
            game_tag = f.get("gameTag", "")
            combo_name = f"{game_name}#{game_tag}" if game_tag else game_name

            lol = f.get("lol", {})
            if lol.get("ptyType") == "open":
                pty_str = lol.get("pty", "")
                if pty_str:
                    try:
                        pty_data = json.loads(pty_str)
                        party_id = pty_data.get("partyId", "")

                        # Check if friend, combo name, or party_id is on 5-minute cooldown
                        on_cooldown = False
                        for name_variant in (raw_name, base_name, game_name.lower(), combo_name.lower(), party_id.lower() if party_id else ""):
                            if name_variant and name_variant in self._auto_joined_friends_cooldown:
                                if now < self._auto_joined_friends_cooldown[name_variant]:
                                    on_cooldown = True
                                    break

                        if on_cooldown:
                            continue

                        if party_id:
                            # Check if we are already in this specific party
                            my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby")
                            if my_res and my_res.status_code == 200:
                                my_lobby = my_res.json()
                                if my_lobby.get("partyId") == party_id:
                                    self._current_auto_joined_party_id = party_id
                                    self._current_auto_joined_friend = combo_name
                                    return  # Already in their party

                            # If we are currently searching for a match, cancel it first
                            if phase == "Matchmaking":
                                self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                                time.sleep(0.5)

                            # Join party
                            join_res = self.lcu.request("POST", f"/lol-lobby/v2/party/{party_id}/join")
                            if join_res and join_res.status_code in [200, 204]:
                                self._log(f"Auto-joined {game_name}'s Party!")
                                self._current_auto_joined_party_id = party_id
                                self._current_auto_joined_friend = combo_name
                                break # Joined a friend, stop iterating the priority list
                    except Exception as e:
                        Logger.debug("Auto", f"Failed parsing friend party: {e}")

    # ── End Of Game ──
    @staticmethod
    def _riot_id(player: dict) -> str:
        """`gameName#tagLine`, when the payload carries them."""
        game_name = (player.get("gameName") or "").strip()
        tag_line = (player.get("tagLine") or "").strip()
        if game_name and tag_line:
            return f"{game_name}#{tag_line}"
        return game_name

    def _describe_teammate(self, player: dict) -> str:
        """Name a teammate the way the user would recognise them.

        The honor log used to read `target.get("summonerName", "teammate")`
        and nothing else. Riot has been retiring summoner names in favour of
        Riot IDs, so on current payloads that key is often an empty string --
        which is not the same as missing, so the "teammate" default never
        applied and the log read "Honored  (random)". It also never said which
        champion they played, which is usually how you remember who they were.
        """
        name = (player.get("summonerName") or "").strip() or self._riot_id(player)
        if not name:
            name = "teammate"

        champ = ""
        champ_id = player.get("championId", 0)
        assets = getattr(self, "assets", None)
        if champ_id and assets is not None:
            try:
                champ = assets.get_champ_name(champ_id) or ""
            except Exception as exc:
                Logger.debug("Auto", f"Could not name champion {champ_id}: {exc}")
        if not champ:
            champ = (player.get("championName") or "").strip()

        return f"{name} ({champ})" if champ else name

    def _handle_end_of_game(self, phase):
        if phase not in ["WaitingForStats", "PreEndOfGame", "EndOfGame"]:
            self._honor_handled = False
            self._honor_attempts = 0
            self._eog_stats_attempts = 0
            self._play_again_handled = False
            self._play_again_attempts = 0
            return

        auto_honor = self.config.get(AUTO_HONOR_ENABLED, True)
        skip_stats = self.config.get("skip_stats_enabled", False)
        auto_replays = self.config.get(AUTO_SAVE_REPLAYS, False) is True

        auto_add = bool(self.config.get("aram_auto_add_played", False))
        record_match = getattr(self, "db", None) is not None
        # Only the post-game *actions* used to keep this handler alive, so with
        # honor, skip-stats and replays all off the ARAM auto-add and the match
        # history record never ran (ARAM-008). Bail out only when nothing at
        # all needs the eog-stats-block.
        if not (auto_honor or skip_stats or auto_replays or auto_add or record_match):
            return

        if self._honor_handled:
            return

        try:
            eog = self.lcu.request("GET", "/lol-end-of-game/v1/eog-stats-block", silent=True)
            data = None
            game_id = None
            if eog and eog.status_code == 200:
                data = eog.json()
                game_id = data.get("gameId")
            else:
                self._eog_stats_attempts = getattr(self, "_eog_stats_attempts", 0) + 1

            # Persist match history to local SQLite DatabaseService (only once per game)
            if data and game_id:
                if getattr(self, "db", None) is not None and getattr(self, "_last_recorded_eog_game_id", None) != game_id:
                    self._last_recorded_eog_game_id = game_id
                    try:
                        local_player = data.get("localPlayer", {})
                        champ_id = local_player.get("championId")
                        if champ_id:
                            stats = local_player.get("stats", {})
                            is_win = False
                            for team in data.get("teams", []):
                                if team.get("isPlayerTeam", False):
                                    is_win = team.get("isWinningTeam", False) or bool(team.get("win"))
                                    break
                            champ_name = (
                                self.assets.get_champ_name(champ_id)
                                if hasattr(self.assets, "get_champ_name")
                                else str(champ_id)
                            )
                            match_rec = {
                                "game_id": game_id,
                                "timestamp": time.time(),
                                "queue_id": data.get("queueId", getattr(self, "current_queue_id", None)),
                                "champion_id": champ_id,
                                "champion_name": champ_name,
                                # Real eog-stats-block has selectedPosition/detectedTeamPosition,
                                # not role/position (ranked capture 2026-10-29).
                                "role": (local_player.get("selectedPosition") or local_player.get("detectedTeamPosition")
                                         or local_player.get("role", "") or local_player.get("position", "")),
                                "win": is_win,
                                "kills": stats.get("CHAMPIONS_KILLED", 0),
                                "deaths": stats.get("NUM_DEATHS", 0),
                                "assists": stats.get("ASSISTS", 0),
                                "duration_s": data.get("gameLength", 0),
                                "raw_json": data,
                            }
                            self.db.record_match(match_rec)
                    except Exception as db_err:
                        Logger.debug("AutoLoop", f"Match DB record error: {db_err}")

                # Auto-add played champion to ARAM list (once per game)
                if auto_add and getattr(self, "_last_auto_added_game_id", None) != game_id:
                    self._last_auto_added_game_id = game_id
                    try:
                        local_player = data.get("localPlayer", {})
                        played_champ_id = local_player.get("championId", 0)
                        if played_champ_id:
                            played_name = self.assets.get_champ_name(played_champ_id)
                            if played_name and played_name != str(played_champ_id):
                                raw_cfg = self.config.get("priority_picker", {})
                                # Copy before writing: never mutate the live config dict/list.
                                priority_cfg = dict(raw_cfg) if isinstance(raw_cfg, dict) else {}
                                raw_list = priority_cfg.get("list", [])
                                plist = list(raw_list) if isinstance(raw_list, list) else []
                                # Case/punctuation/display-name insensitive duplicate check.
                                already_in = find_champion_index(plist, played_name) is not None
                                if not already_in:
                                    position = str(self.config.get("auto_add_position", "bottom") or "bottom").strip().lower()
                                    if position == "top":
                                        plist.insert(0, played_name)
                                    else:
                                        plist.append(played_name)
                                    priority_cfg["list"] = plist
                                    self.config.set("priority_picker", priority_cfg)
                                    self._log(f"ARAM List: Auto-added {played_name}")
                    except Exception as e:
                        Logger.debug("Auto", f"Auto-add played champion error: {e}")

            # With no post-game actions enabled, the record/auto-add above is
            # all there is to do: mark the game handled once stats arrived (or
            # we gave up waiting) so later EndOfGame ticks don't re-poll.
            if not (auto_honor or skip_stats or auto_replays):
                if data or getattr(self, "_eog_stats_attempts", 0) >= 3:
                    self._honor_handled = True
                return

            # Auto-Honor handling
            if auto_honor and not self._honor_handled:
                if not data:
                    # In WaitingForStats or early post-game, stats block might take a couple ticks
                    if self._eog_stats_attempts < 3:
                        return
                    # Give up waiting for stats block so we don't stall skip_stats
                    self._honor_handled = True
                else:
                    my_puuid = data.get("localPlayer", {}).get("puuid")
                    if not my_puuid:
                        me_req = self.lcu.request("GET", "/lol-chat/v1/me")
                        if me_req and me_req.status_code == 200:
                            my_puuid = me_req.json().get("puuid")

                    teams = data.get("teams", [])
                    teammates = []
                    for team in teams:
                        players = team.get("players", [])
                        is_my_team = team.get("isPlayerTeam", False)
                        if not is_my_team and my_puuid:
                            for p in players:
                                if p.get("puuid") == my_puuid:
                                    is_my_team = True
                                    break
                        if is_my_team:
                            for p in players:
                                puuid = p.get("puuid", "")
                                if puuid and puuid != my_puuid:
                                    teammates.append(p)

                    if not teammates:
                        self._honor_handled = True
                    else:
                        friend_teammates = []
                        friends_res = self.lcu.request("GET", "/lol-chat/v1/friends", silent=True)
                        if friends_res and friends_res.status_code == 200:
                            friend_puuids = {f.get("puuid", "") for f in friends_res.json()}
                            friend_teammates = [p for p in teammates if p.get("puuid", "") in friend_puuids]

                        candidates = friend_teammates if friend_teammates else teammates
                        strategy = self.config.get("honor_strategy", "random")
                        if strategy == "best_kda":
                            def kda(p):
                                k = p.get("stats", {}).get("CHAMPIONS_KILLED", 0)
                                a = p.get("stats", {}).get("ASSISTS", 0)
                                d = max(p.get("stats", {}).get("NUM_DEATHS", 1), 1)
                                return (k + a) / d
                            target = max(candidates, key=kda)
                        elif strategy == "mvp":
                            def score(p):
                                s = p.get("stats", {})
                                return s.get("CHAMPIONS_KILLED", 0) + s.get("ASSISTS", 0)
                            target = max(candidates, key=score)
                        else:
                            target = random.choice(candidates)

                        summoner_id = target.get("summonerId", 0)
                        puuid = target.get("puuid", "")
                        honor_body = {
                            "gameId": game_id,
                            "honorCategory": "HEART",
                            "honorType": "HEART",
                            "summonerId": summoner_id,
                            "puuid": puuid
                        }
                        res = self.lcu.request("POST", "/lol-honor-v2/v1/honor-player", honor_body)
                        name = self._describe_teammate(target)
                        if res and res.status_code in [200, 204]:
                            self._log(f"Honored {name} ({strategy})")
                            self._honor_handled = True
                        elif res and res.status_code == 409:
                            self._log(f"Honor already submitted or invalid: {name}")
                            self._honor_handled = True
                        elif res and res.status_code == 429:
                            self._log("Honor rate limited (429). Retrying next tick...")
                        else:
                            Logger.debug("Auto", f"Honor request returned {res.status_code if res else 'None'}. Full target: {name}")
                            self._honor_attempts = getattr(self, "_honor_attempts", 0) + 1
                            if self._honor_attempts >= 3:
                                self._log("Honor failed after 3 attempts. Giving up.")
                                self._honor_handled = True
                                self._honor_attempts = 0
            else:
                self._honor_handled = True

            # If honor is resolved, dispatch replay saving and skip stats
            if self._honor_handled:
                if auto_replays and game_id:
                    saver = getattr(self, "replay_saver", None)
                    if saver is not None:
                        try:
                            saver.on_match_ended(game_id=game_id)
                        except Exception as e_rep:
                            Logger.debug("AutoLoop", f"Replay saver trigger error: {e_rep}")

                if skip_stats and not getattr(self, "_play_again_handled", False):
                    self._play_again_attempts = getattr(self, "_play_again_attempts", 0) + 1
                    play_again = self.lcu.request("POST", "/lol-lobby/v2/play-again", silent=True)
                    if play_again and play_again.status_code in [200, 204]:
                        self._log("Proceeded to Lobby (Skipped Stats)")
                        self._play_again_handled = True
                        self._post_game_requeue_pending = True
                        self._play_again_attempts = 0
                    elif play_again and play_again.status_code in [400, 404, 409]:
                        Logger.debug("Auto", f"Play again request returned {play_again.status_code}. Marking as handled.")
                        self._play_again_handled = True
                        self._play_again_attempts = 0
                    elif self._play_again_attempts >= 3:
                        Logger.debug("Auto", "Play again failed after 3 attempts. Giving up.")
                        self._play_again_handled = True
                        self._play_again_attempts = 0

        except Exception as e:
            Logger.debug("Auto", f"End of game error: {e}")

    # ── Mass Invite ──
    def mass_invite_friends(self):
        """Invite all online friends (or VIP list) to the current lobby."""
        # Item #170: Rate-limit mass invites to prevent API spam
        now = time.time()
        if now - self._last_mass_invite < 10:
            self._log("Mass invite on cooldown (10s).")
            return 0
        self._last_mass_invite = now

        try:
            vip_raw = self.config.get("vip_invite_list", "")
            vip_names = set()
            if vip_raw.strip():
                vip_names = {n.strip().lower() for n in vip_raw.split(",") if n.strip()}

            res = self.lcu.request("GET", "/lol-chat/v1/friends")
            if not res or res.status_code != 200:
                self._log("Failed to fetch friends.")
                return 0
            friends = res.json()

            invitations = []
            for f in friends:
                # Real payloads include mobile users and friends in VALORANT
                # or a game; a League lobby invite cannot reach them.
                if not friend_presence.is_invitable(f):
                    continue
                game_name = f.get("gameName", "")
                summoner_id = f.get("summonerId", 0)
                if not summoner_id:
                    continue
                if vip_names and game_name.lower() not in vip_names:
                    continue
                invitations.append({
                    "toSummonerId": summoner_id,
                    "state": "Requested",
                })

            if not invitations:
                self._log("No friends available to invite.")
                return 0

            inv_res = self.lcu.request("POST", "/lol-lobby/v2/lobby/invitations", invitations)
            count = len(invitations)
            if inv_res and inv_res.status_code in [200, 204]:
                self._log(f"Invited {count} friend(s) to lobby!")
            else:
                self._log(f"Invite failed (status {inv_res.status_code if inv_res else 'N/A'})")
            return count
        except Exception as e:
            Logger.debug("Auto", f"Mass invite error: {e}")
            self._log("Mass invite failed.")
            return 0

    # ── Custom Status ──
    def set_custom_status(self, status_text: str):
        """Push a custom status message to the League Client."""
        try:
            body = {"statusMessage": status_text}
            res = self.lcu.request("PUT", "/lol-chat/v1/me", body)
            if res and res.status_code in [200, 201]:
                self._log(f"Status -> \"{status_text}\"")
            else:
                self._log("Status update failed.")
        except Exception as e:
            Logger.debug("Auto", f"Set status error: {e}")
            self._log("Status update failed.")
