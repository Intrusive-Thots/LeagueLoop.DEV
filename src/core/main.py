"""
Entry point for LeagueLoop application.
Restored and wired to ApplicationContainer.
"""
import ctypes
import os
import sys

_src_path = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if _src_path not in sys.path:
    sys.path.insert(0, _src_path)

import threading
import time
import traceback
import queue
import subprocess
import tkinter as tk

import customtkinter as ctk  # type: ignore
from utils.optional_keyboard import keyboard, KEYBOARD_AVAILABLE, warn_unavailable_once  # type: ignore

from typing import Optional, TYPE_CHECKING

from core.container import ApplicationContainer  # type: ignore
from services.automation import AutomationEngine  # type: ignore
from utils.logger import Logger  # type: ignore
from utils.path_utils import get_asset_path  # type: ignore
from services.lcu_session import lcu_session_key  # type: ignore
from core.constants import (  # type: ignore
    SIDEBAR_WIDTH, SIDEBAR_HEIGHT, DOCKING_POLL_INTERVAL, DOCKING_IDLE_INTERVAL,
    CONNECTION_POLL_INTERVAL, CONNECTION_ERROR_INTERVAL,
    GEOMETRY_THRESHOLD,
)

from ui.app_sidebar import SidebarWidget  # type: ignore
from ui.components.factory import get_color  # type: ignore
from ui.components.toast import ToastManager  # type: ignore
from ui.components.mini_player import MiniPlayer
from ui.components.tray_icon import SystemTrayApp
from utils.focus_states import apply_focus_states_recursive
from tkinterdnd2 import TkinterDnD  # type: ignore
from utils.client_detector import (
    get_riot_executable_path,
    get_league_executable_path,
    terminate_all_client_instances,
)

_SET_WINDOW_LONG = None
if hasattr(ctypes, "windll"):
    _SET_WINDOW_LONG = getattr(ctypes.windll.user32, "SetWindowLongPtrW", getattr(ctypes.windll.user32, "SetWindowLongW", None))

if TYPE_CHECKING:
    import ctypes.wintypes

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("dark-blue")


def global_exception_handler(exc_type, exp_value, exp_traceback):
    """Global exception handler."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exp_value, exp_traceback)
        return
    err_str = "".join(traceback.format_exception(exc_type, exp_value, exp_traceback))
    Logger.error("SYS", f"Uncaught exception:\n{err_str}")


sys.excepthook = global_exception_handler


class LeagueLoopApp(ctk.CTk, TkinterDnD.DnDWrapper):
    """Main application window and controller for LeagueLoop."""
    def __init__(self):
        """Initializes the LeagueLoopApp via ApplicationContainer."""
        super().__init__()
        self.TkdndVersion = TkinterDnD._require(self)
        self.report_callback_exception = self._on_tk_error
        
        self.running = True
        self._manually_hidden = False
        self._hidden_for_match = False
        self._visible_before_match = True
        self._iconic_before_match = False
        self._match_hidden_children = []
        self._stop_event = threading.Event()
        self._drag_data = {"x": 0, "y": 0}
        self._ui_queue = queue.Queue()
        self._process_ui_queue()

        try:
            myappid = "league.loop.app.v1"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
        except Exception as exc:
            Logger.debug("Main", "__init__ suppressed an error", exc=exc)
            
        self.title("LeagueLoop")
        try:
            icon_path = get_asset_path("assets/app.ico")
            if os.path.exists(icon_path):
                self.iconbitmap(icon_path)
            else:
                backup = get_asset_path("assets/icon.png")
                self.iconphoto(False, tk.PhotoImage(file=backup))
        except Exception as e:
            Logger.warning("SYS", f"Could not set window icon: {e}")
        self.geometry(f"{SIDEBAR_WIDTH}x{SIDEBAR_HEIGHT}+100+100")
        self.minsize(260, 520)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.after(50, self._ensure_taskbar_presence)
        
        self.configure(fg_color=get_color("colors.background.app"))

        from utils.acrylic_blur import remove_blur
        self.after(100, lambda: remove_blur(self))

        try:
            ToastManager.get_instance(self)
        except Exception as e:
            Logger.error("SYS", f"ToastManager initialization error: {e}")
            
        # ApplicationContainer owns service construction
        self.container = ApplicationContainer()
        self.config = self.container.config
        self.assets = self.container.assets
        self.lcu = self.container.lcu
        self.scraper = self.container.scraper
        from core.state import State
        State.assets = self.assets

        self.stop_func = lambda: self.after(0, lambda: self.sidebar._on_power_click()) if hasattr(self, "sidebar") else None
        
        def _window_func(state):
            self.after(0, lambda: self._handle_window_state(state))
            
        def _queue_func(phase, state):
            if hasattr(self, "sidebar"):
                self.after(0, lambda: self.sidebar.update_queue_state(phase, state))
            if hasattr(self, "mini_player"):
                self.after(0, lambda: self.mini_player.update_state(phase))

        # Shared startup sequence (assets, automation, accounts, client
        # state). The Qt shell calls the same method, so a service added to
        # `bootstrap()` reaches both shells instead of only whichever one the
        # author happened to be editing.
        self.container.bootstrap(
            launch_client_func=self._hotkey_launch_client,
            automation_hooks=dict(
                log_func=None,
                stop_func=self.stop_func,
                stats_func=lambda team, bench, me=None, *a, **kw: self.after(
                    0, lambda: self.sidebar.update_lobby_stats(team, bench, me, *a, **kw)
                ) if hasattr(self, "sidebar") else None,
                window_func=_window_func,
                queue_func=_queue_func,
            ),
            start_assets=False,   # started below, after the UI can show progress
        )
        self.automation: Optional[AutomationEngine] = self.container.automation
        
        self.setup_ui()
        
        auto = self.automation
        if auto is not None and hasattr(self, "sidebar"):
            auto.log = self.sidebar.update_action_log
            setter = getattr(self.sidebar, "set_replay_saver", None)
            saver = getattr(auto, "replay_saver", None)
            if callable(setter) and saver is not None:
                setter(saver)

        # Already built by bootstrap(); just take the reference.
        self.account_manager = self.container.account_manager
        if hasattr(self, "sidebar"):
            # The reason travels with the None. Without it the panel could
            # only say "unavailable", which tells the user nothing they can
            # act on.
            reason = ""
            if self.account_manager is None:
                getter = getattr(self.container, "failure_reason", None)
                if callable(getter):
                    reason = getter("accounts")
            self.sidebar.set_account_manager(self.account_manager, reason)

        self._setup_window_dragging()
        self.after(500, lambda: apply_focus_states_recursive(self.sidebar))

        self._launch_hotkey = None
        self._automation_hotkey = None
        self._queue_hotkey = None
        self._bind_hotkeys()

        # Come up in the state the user left the master switch in. This
        # always started the engine un-paused and drew "Auto on", so turning
        # automation off never survived a restart (seen live: master off,
        # header said "Auto on", and the draft code tried to hover a pick).
        master_on = self._automation_master_enabled()
        if self.automation is not None:
            self.automation.start(start_paused=not master_on)  # type: ignore
        if hasattr(self, "sidebar"):
            self.sidebar.set_power_state(master_on)

        self.assets.start_loading()
        
        self.tray = SystemTrayApp(self)
        if self.config.get("run_in_tray", True):
            self.tray.start()
            
        self.protocol("WM_DELETE_WINDOW", self._on_close_request)

        threading.Thread(target=self.connection_loop, daemon=True).start()
        threading.Thread(target=self.docking_loop, daemon=True).start()

        # A restart mid-match must not flash the topmost sidebar over the game
        # while the automation loop is still connecting.
        try:
            from services.match_window import league_game_is_running
            if league_game_is_running():
                self._hide_windows_for_match()
        except Exception as exc:
            Logger.debug("Main", "mid-match startup hide failed", exc=exc)
        
        self.after(2000, self._auto_load_default_account)

    def _on_tk_error(self, *args):
        err = traceback.format_exception(*args) if len(args) == 3 else [str(args)]
        Logger.error("TK", "".join(err))

    def _process_ui_queue(self):
        try:
            while True:
                cb = self._ui_queue.get_nowait()
                try:
                    cb()
                except Exception as e:
                    Logger.debug("UI", f"queue cb: {e}")
        except queue.Empty:
            pass
        if getattr(self, "running", False):
            self.after(50, self._process_ui_queue)

    def setup_ui(self):
        self.sidebar = SidebarWidget(self, self.toggle_power, self.config, lcu=self.lcu, assets=self.assets, scraper=self.scraper)
        self.sidebar.pack(fill="both", expand=True)
        self.mini_player = MiniPlayer(self, self.config)

    def _automation_master_enabled(self) -> bool:
        ctrl = getattr(getattr(self, "container", None), "automation_controller", None)
        if ctrl is not None:
            return bool(ctrl.master_enabled())
        try:
            return bool(self.config.get("automation_master", True))
        except Exception:
            return True

    def toggle_power(self, state):
        if self.automation is not None:
            if state:
                self.automation.resume()
            else:
                self.automation.pause()

    def _auto_load_default_account(self):
        # Scheduled with `after()` at startup, so it fires whatever happened
        # during bootstrap. With the account service down this raised
        # AttributeError inside a Tk callback — swallowed into the log, and
        # the user just saw auto-login silently never happen.
        if self.account_manager is None:
            Logger.info(
                "SYS",
                "Skipping auto-login: the account service is not available "
                "this run.",
            )
            return
        if self.lcu.is_connected:
            return
        ok, why = self.account_manager.should_auto_login_default()
        if not ok:
            Logger.info("SYS", f"Skipping auto-login: {why}.")
            return
        default_idx = self.account_manager.get_default_account_index()
        Logger.info("SYS", "Auto-loading default account...")
        if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
            self.sidebar.update_action_log("Auto-loading default account...")
        if not self.account_manager.riot_client.is_riot_client_running():
            self._hotkey_launch_client()

        def _go():
            # Checked again: a Riot Client started a moment ago may have
            # signed itself in ("Stay signed in"), and typing would sign it out.
            ok_now, why_now = self.account_manager.should_auto_login_default()
            if not ok_now or self.lcu.is_connected:
                Logger.info("SYS", f"Skipping auto-login: {why_now or 'League is already running'}.")
                return
            self.account_manager.login_account(
                default_idx,
                log_func=self.sidebar.update_action_log if hasattr(self, "sidebar") else None
            )

        self.after(3000, _go)

    def _ensure_taskbar_presence(self):
        """Ensure borderless overrideredirect window is visible in the Windows taskbar."""
        try:
            if hasattr(ctypes, "windll"):
                self.update_idletasks()
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                GWL_EXSTYLE = -20
                WS_EX_APPWINDOW = 0x00040000
                WS_EX_TOOLWINDOW = 0x00000080
                style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                ctypes.windll.user32.SetWindowLongW(
                    hwnd, GWL_EXSTYLE, (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
                )
        except Exception as exc:
            Logger.debug("Main", "_ensure_taskbar_presence suppressed an error", exc=exc)

    def minimize_window(self):
        """Minimize window to taskbar using Win32 API for borderless window."""
        try:
            if hasattr(ctypes, "windll"):
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                SW_MINIMIZE = 6
                ctypes.windll.user32.ShowWindow(hwnd, SW_MINIMIZE)
            else:
                self.iconify()
        except Exception as exc:
            Logger.debug("Main", f"minimize_window exception: {exc}", exc=exc)
            self.iconify()

    def show_from_tray(self):
        """Restore window from system tray or background."""
        if getattr(self, "_hidden_for_match", False):
            Logger.info("Main", "Match is running; keeping LeagueLoop hidden.")
            return
        self._manually_hidden = False
        try:
            if hasattr(ctypes, "windll"):
                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                SW_RESTORE = 9
                ctypes.windll.user32.ShowWindow(hwnd, SW_RESTORE)
        except Exception as exc:
            Logger.debug("Main", "show_from_tray restore suppressed an error", exc=exc)
        self.deiconify()
        self.lift()
        self.focus_force()

    def apply_window_shape(self, width: int = 0, height: int = 0, docked: bool = True, dock_side: str = "right", radius: int = 0):
        """Reset window shape clipping to standard rectangle via Win32 SetWindowRgn."""
        if not hasattr(ctypes, "windll"):
            return
        try:
            hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
            ctypes.windll.user32.SetWindowRgn(hwnd, 0, True)
        except Exception as exc:
            Logger.debug("Main", f"apply_window_shape error: {exc}", exc=exc)

    def _on_close_request(self):
        if self.config.get("run_in_tray", True):
            self._manually_hidden = True
            self.withdraw()
        else:
            self._on_close()

    def _on_close(self):
        Logger.info("SYS", "Exit requested - shutting down...")
        self.running = False
        self._stop_event.set()
        try:
            if hasattr(self, "container") and self.container:
                self.container.shutdown()
            elif hasattr(self, "automation") and self.automation:
                self.automation.stop()
        except Exception as e:
            Logger.debug("SYS", f"Engine stop error: {e}")
        try:
            keyboard.unhook_all()
        except Exception as exc:
            Logger.debug("Main", "_on_close suppressed an error", exc=exc)
        try:
            self.destroy()
        except Exception as exc:
            Logger.debug("Main", "_on_close suppressed an error", exc=exc)
        Logger.info("SYS", "Shutdown complete.")
        os._exit(0)

    def _setup_window_dragging(self):
        """Enable drag for borderless window via left mouse."""
        def start_drag(event):
            self._drag_data["x"] = event.x
            self._drag_data["y"] = event.y

        def do_drag(event):
            x = self.winfo_x() + (event.x - self._drag_data["x"])
            y = self.winfo_y() + (event.y - self._drag_data["y"])
            if hasattr(ctypes, "windll"):
                try:
                    hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                    ctypes.windll.user32.SetWindowPos(hwnd, 0, x, y, 0, 0, 0x0015)  # SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE
                except Exception as exc:
                    Logger.debug("Main", "do_drag SetWindowPos suppressed error", exc=exc)
            self.geometry(f"+{x}+{y}")

        self.bind("<ButtonPress-1>", start_drag)
        self.bind("<B1-Motion>", do_drag)

    def _bind_hotkeys(self):
        """Register global hotkeys from config."""
        if not KEYBOARD_AVAILABLE:
            warn_unavailable_once()
            return
        try:
            keyboard.unhook_all_hotkeys()
        except Exception as exc:
            # Nothing registered yet is the normal case on first bind, but a
            # real failure here leaves stale hotkeys bound to the old config.
            Logger.debug("Hotkeys", f"Could not clear existing hotkeys: {exc}")

        MODIFIERS = {"ctrl", "control", "alt", "menu", "shift", "win", "windows"}

        def _normalize(h, default=""):
            if not h:
                return default
            parts = [p.strip().lower() for p in str(h).split("+") if p.strip()]
            norm = []
            non_modifiers = []
            for p in parts:
                if p == "menu":
                    norm.append("alt")
                elif p == "control":
                    norm.append("ctrl")
                elif p == "windows":
                    norm.append("win")
                else:
                    norm.append(p)
                if p not in MODIFIERS:
                    non_modifiers.append(p)

            # If there are no non-modifier trigger keys (e.g. only "alt" or "shift+alt"),
            # fall back to the safe default
            if not non_modifiers and default:
                return default

            return "+".join(norm)

        try:
            launch_key = _normalize(self.config.get("hotkey_launch_client"), "ctrl+shift+l")
            toggle_key = _normalize(self.config.get("hotkey_toggle_automation"), "ctrl+shift+a")
            find_key = _normalize(self.config.get("hotkey_find_match"), "ctrl+shift+f")
            compact_key = _normalize(self.config.get("hotkey_compact_mode"), "ctrl+shift+m")

            if launch_key:
                keyboard.add_hotkey(launch_key, self._hotkey_launch_client, suppress=False)
                self._launch_hotkey = launch_key
            if toggle_key:
                keyboard.add_hotkey(toggle_key, self._hotkey_toggle_automation, suppress=False)
                self._automation_hotkey = toggle_key
            if find_key:
                keyboard.add_hotkey(find_key, self._hotkey_find_match, suppress=False)
                self._find_hotkey = find_key
            if compact_key:
                keyboard.add_hotkey(compact_key, self._hotkey_compact, suppress=False)
                self._queue_hotkey = compact_key
            Logger.info("SYS", f"Hotkeys bound: launch={launch_key}, toggle={toggle_key}, find={find_key}, compact={compact_key}")
        except Exception as e:
            Logger.warning("SYS", f"Hotkey bind failed: {e}")

    #: What the Riot Client needs to be told to actually open League.
    #: Started bare it initialises, finds no product to show, and exits again
    #: — which looks exactly like "the button does nothing", and was.
    LEAGUE_LAUNCH_ARGS = (
        "--launch-product=league_of_legends",
        "--launch-patchline=live",
    )

    def _hotkey_launch_client(self, launch_league: bool = True, clean_restart: bool = False):
        """Start the Riot Client, and ask it to open League.

        If the Riot Client is already running and League is requested,
        triggers League launch directly via the Riot Client API without killing processes.
        """
        try:
            if clean_restart:
                terminate_all_client_instances()

            # Check if Riot Client is already running and can launch League directly
            riot_running = False
            if hasattr(self, "account_manager") and self.account_manager and hasattr(self.account_manager, "riot_client"):
                riot_running = self.account_manager.riot_client.is_riot_client_running()

            if riot_running and launch_league:
                if self.account_manager.riot_client.launch_league_of_legends():
                    Logger.action("SYS", "Triggered League of Legends launch via active Riot Client.")
                    if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                        self.after(0, lambda: self.sidebar.update_action_log("Launching League of Legends..."))
                    return

            riot = get_riot_executable_path()
            if riot and os.path.exists(riot):
                command = [riot]
                if launch_league:
                    command.extend(self.LEAGUE_LAUNCH_ARGS)
                subprocess.Popen(command, shell=False)
                Logger.action(
                    "SYS", "Launching the Riot Client.",
                    exe=riot, league=launch_league,
                )
                msg = "Launching League of Legends..." if launch_league else "Launching Riot Client..."
                if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                    self.after(0, lambda: self.sidebar.update_action_log(msg))
                return

            league = get_league_executable_path()
            if league and os.path.exists(league):
                subprocess.Popen([league], shell=False)
                Logger.action(
                    "SYS",
                    "Riot Client not found; launched League directly.",
                    exe=league,
                )
                if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                    self.after(0, lambda: self.sidebar.update_action_log("Launching League..."))
                return

            # Say which paths were tried. "No executable found" on its own
            # gives the user nothing to check.
            Logger.error(
                "SYS",
                "Could not find RiotClientServices.exe or LeagueClient.exe. "
                "Checked the standard install path and the registry.",
            )
            if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                self.after(0, lambda: self.sidebar.update_action_log(
                    "Could not find the Riot Client on this PC."
                ))
        except Exception as exc:
            Logger.error("SYS", "Could not launch the client.", exc=exc)
            if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                self.after(0, lambda: self.sidebar.update_action_log("Launching the client failed."))

    launch_client = _hotkey_launch_client

    def _hotkey_toggle_automation(self):
        """Toggle automation power via hotkey."""
        try:
            if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                self.after(0, self.sidebar._on_power_click)
        except Exception as e:
            Logger.debug("SYS", f"Toggle automation hotkey: {e}")

    def _hotkey_find_match(self):
        """Find match via hotkey or remote API."""
        try:
            if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                self.after(0, self.sidebar._find_match)
        except Exception as e:
            Logger.debug("SYS", f"Find match hotkey: {e}")


    def _hotkey_compact(self):
        """Toggle compact/orb mode."""
        try:
            if hasattr(self, "mini_player"):
                self.after(0, lambda: self.mini_player.toggle() if hasattr(self.mini_player, "toggle") else None)
        except Exception as e:
            Logger.debug("SYS", f"Compact hotkey: {e}")

    def connection_loop(self):
        """Poll LCU connection and keep state in sync."""
        last_key = None
        while self.running:
            try:
                checker = getattr(self.lcu, "check_client_changed", None)
                if callable(checker):
                    checker()
                self.lcu.connect(silent=True)
                now = bool(self.lcu.is_connected)
                # The generation moves on every new connection, so a League
                # restart between two polls (connected -> connected) still
                # counts as a change and the sidebar drops the old session.
                key = lcu_session_key(now, getattr(self.lcu, "connection_generation", None))
                if last_key != key:
                    last_key = key
                    if hasattr(self, "sidebar") and self.sidebar.winfo_exists():
                        status = "Connected" if now else "Disconnected"
                        self.after(0, lambda s=status: self.sidebar.update_action_log(f"LCU {s}") if hasattr(self.sidebar, "update_action_log") else None)
                        self.after(0, lambda c=now: self.sidebar.on_lcu_connection_changed(c) if hasattr(self.sidebar, "on_lcu_connection_changed") else None)
            except Exception as e:
                Logger.debug("LCU", f"connection_loop: {e}")
                time.sleep(CONNECTION_ERROR_INTERVAL)
                continue
            time.sleep(CONNECTION_POLL_INTERVAL)

    def docking_loop(self):
        """Companion docking loop that keeps the window anchored to the League Client."""
        from services.client_window_tracker import ClientWindowTracker
        tracker = ClientWindowTracker()
        last_pos = None
        last_minimized = False

        while self.running:
            try:
                if not self.config.get("docked", True):
                    time.sleep(DOCKING_IDLE_INTERVAL)
                    continue

                # Stay hidden after close-to-tray until the user chooses Show.
                if getattr(self, "_manually_hidden", False):
                    time.sleep(DOCKING_IDLE_INTERVAL)
                    continue

                # A live match owns the screen. Docking must not move or
                # reveal the companion over the game window.
                if getattr(self, "_hidden_for_match", False):
                    time.sleep(DOCKING_IDLE_INTERVAL)
                    continue

                window = tracker.tick()
                if not window.found or not window.visible:
                    time.sleep(DOCKING_IDLE_INTERVAL)
                    continue

                if window.minimized:
                    # Client is minimized (e.g. at -32000, -32000).
                    # Do not move LeagueLoop offscreen, and do not hide it.
                    time.sleep(DOCKING_POLL_INTERVAL)
                    continue

                # Determine docked position
                client_x, client_y, client_w, client_h = window.rect
                if client_w < 320 or client_h < 240:
                    time.sleep(DOCKING_IDLE_INTERVAL)
                    continue

                app_w = SIDEBAR_WIDTH
                target_h = max(400, client_h)  # Match League Client exact height (floor at 400 for companion)
                gap = 0  # Flush docking against client border

                # Determine monitor work area containing the client
                mon_left = 0
                mon_right = self.winfo_screenwidth() or 1920
                mon_top = 0
                mon_bottom = self.winfo_screenheight() or 1080
                if hasattr(ctypes, "windll"):
                    try:
                        class _MONITORINFO(ctypes.Structure):
                            _fields_ = [
                                ('cbSize', ctypes.wintypes.DWORD),
                                ('rcMonitor', ctypes.wintypes.RECT),
                                ('rcWork', ctypes.wintypes.RECT),
                                ('dwFlags', ctypes.wintypes.DWORD),
                            ]
                        _r = ctypes.wintypes.RECT(client_x, client_y, client_x + client_w, client_y + client_h)
                        _hmon = ctypes.windll.user32.MonitorFromRect(ctypes.byref(_r), 2)  # MONITOR_DEFAULTTONEAREST
                        if _hmon:
                            _mi = _MONITORINFO()
                            _mi.cbSize = ctypes.sizeof(_MONITORINFO)
                            if ctypes.windll.user32.GetMonitorInfoW(_hmon, ctypes.byref(_mi)):
                                mon_left = _mi.rcWork.left
                                mon_right = _mi.rcWork.right
                                mon_top = _mi.rcWork.top
                                mon_bottom = _mi.rcWork.bottom
                    except Exception as exc:
                        Logger.debug("Main", "docking_loop monitor calculation error", exc=exc)

                target_x = client_x + client_w + gap
                dock_side = "right"  # Docked to the right of the client
                if target_x + app_w > mon_right:
                    # Not enough room on the right of this monitor; check left
                    if client_x - app_w - gap >= mon_left:
                        target_x = client_x - app_w - gap
                        dock_side = "left"
                    else:
                        # If neither side fits fully, pick the side with more available space
                        right_space = mon_right - (client_x + client_w)
                        left_space = client_x - mon_left
                        if left_space >= right_space:
                            target_x = max(mon_left, client_x - app_w - gap)
                            dock_side = "left"
                        else:
                            target_x = min(mon_right - app_w, client_x + client_w + gap)
                            dock_side = "right"

                target_y = max(mon_top, client_y)
                # Keep height within work area
                if target_y + target_h > mon_bottom:
                    target_h = max(400, mon_bottom - target_y)

                force_update = getattr(self, "_force_dock_update", False)
                if (force_update
                        or last_pos is None
                        or abs(target_x - last_pos[0]) >= GEOMETRY_THRESHOLD
                        or abs(target_y - last_pos[1]) >= GEOMETRY_THRESHOLD
                        or getattr(self, "_last_docked_h", None) != target_h
                        or getattr(self, "_last_dock_side", None) != dock_side):
                    self._force_dock_update = False
                    last_pos = (target_x, target_y)
                    self._last_docked_h = target_h
                    self._last_dock_side = dock_side
                    
                    def _apply_dock_geom(w=app_w, h=target_h, tx=target_x, ty=target_y, side=dock_side):
                        Logger.info("Main", f"Docking companion to client: {w}x{h}+{tx}+{ty} (side={side})")
                        if hasattr(ctypes, "windll"):
                            try:
                                hwnd = ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
                                # SWP_NOZORDER (0x0004) | SWP_NOACTIVATE (0x0010) = 0x0014
                                ctypes.windll.user32.SetWindowPos(hwnd, 0, tx, ty, w, h, 0x0014)
                            except Exception as exc:
                                Logger.debug("Main", "_apply_dock_geom SetWindowPos error", exc=exc)
                        self.geometry(f"{w}x{h}+{tx}+{ty}")
                    
                    self.after(0, _apply_dock_geom)

                time.sleep(DOCKING_POLL_INTERVAL)
            except Exception as e:
                Logger.debug("Main", f"docking_loop exception: {e}")
                time.sleep(DOCKING_IDLE_INTERVAL)

    def _hwnd(self):
        if not hasattr(ctypes, "windll"):
            return None
        try:
            return ctypes.windll.user32.GetParent(self.winfo_id()) or self.winfo_id()
        except Exception:
            return None

    def _set_topmost(self, enabled: bool) -> None:
        try:
            self.attributes("-topmost", bool(enabled))
        except Exception as exc:
            Logger.debug("Main", f"set topmost {enabled} failed", exc=exc)

    def _saved_always_on_top(self) -> bool:
        try:
            return bool(self.config.get("always_on_top", True))
        except Exception:
            return True

    def _window_state_name(self) -> str:
        try:
            return str(self.state())
        except Exception:
            return "normal"

    def _hide_owned_windows_for_match(self) -> None:
        hidden = []
        mini = getattr(self, "mini_player", None)
        if mini is not None:
            try:
                mini_state = mini.state() if hasattr(mini, "state") else ""
            except Exception:
                mini_state = ""
            if mini_state != "withdrawn":
                try:
                    if hasattr(mini, "attributes"):
                        mini.attributes("-topmost", False)
                    if hasattr(mini, "hide"):
                        mini.hide()
                    elif hasattr(mini, "withdraw"):
                        mini.withdraw()
                    hidden.append(mini)
                except Exception as exc:
                    Logger.debug("Main", "hide mini player for match failed", exc=exc)
        try:
            children = list(self.winfo_children())
        except Exception:
            children = []
        for child in children:
            if child is mini:
                continue
            try:
                viewable = bool(child.winfo_viewable()) if hasattr(child, "winfo_viewable") else False
            except Exception:
                viewable = False
            if not viewable:
                continue
            if not hasattr(child, "withdraw"):
                continue
            try:
                if hasattr(child, "attributes"):
                    child.attributes("-topmost", False)
                child.withdraw()
                hidden.append(child)
            except Exception as exc:
                Logger.debug("Main", "hide child window for match failed", exc=exc)
        self._match_hidden_children = hidden

    def _hide_windows_for_match(self) -> None:
        """Take every LeagueLoop window off the screen for the live match.

        Hide rather than minimize: a minimized topmost tool window can still
        flash, and restoring it later would risk activating LeagueLoop over
        the game. No lift, no focus, no game-process access.
        """
        already = getattr(self, "_hidden_for_match", False)
        if not already:
            state = self._window_state_name()
            self._iconic_before_match = state == "iconic"
            self._visible_before_match = (
                not getattr(self, "_manually_hidden", False)
                and state not in ("withdrawn", "iconic")
            )
        self._hidden_for_match = True
        self._set_topmost(False)
        previously_hidden = list(getattr(self, "_match_hidden_children", []) or [])
        self._hide_owned_windows_for_match()
        if already:
            # A later in-match tick must not drop windows hidden on the first
            # pass; those children are already withdrawn and would look closed.
            merged = previously_hidden[:]
            for child in getattr(self, "_match_hidden_children", []) or []:
                if child not in merged:
                    merged.append(child)
            self._match_hidden_children = merged
        hwnd = self._hwnd()
        if hwnd:
            try:
                SW_HIDE = 0
                ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
            except Exception as exc:
                Logger.debug("Main", "SW_HIDE for match failed", exc=exc)
        try:
            self.withdraw()
        except Exception as exc:
            Logger.debug("Main", "withdraw for match failed", exc=exc)

    def _restore_owned_windows_after_match(self) -> None:
        for child in list(getattr(self, "_match_hidden_children", []) or []):
            try:
                if hasattr(child, "deiconify"):
                    child.deiconify()
                if hasattr(child, "attributes"):
                    child.attributes("-topmost", True)
            except Exception as exc:
                Logger.debug("Main", "restore child window after match failed", exc=exc)
        self._match_hidden_children = []

    def _restore_windows_after_match(self, quiet: bool = False) -> None:
        """Return the sidebar beside the client after the match.

        Never activates LeagueLoop: the client is coming back and must keep
        focus. A window the user hid or minimized stays that way.
        """
        self._hidden_for_match = False
        if getattr(self, "_manually_hidden", False) or not getattr(self, "_visible_before_match", True):
            self._set_topmost(False)
            if getattr(self, "_iconic_before_match", False) and not getattr(self, "_manually_hidden", False):
                try:
                    self.deiconify()
                    self.state("iconic")
                except Exception as exc:
                    Logger.debug("Main", "restore iconic after match failed", exc=exc)
            self._restore_owned_windows_after_match()
            return

        hwnd = self._hwnd()
        if hwnd:
            try:
                SW_SHOWNOACTIVATE = 4
                ctypes.windll.user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
            except Exception as exc:
                Logger.debug("Main", "SW_SHOWNOACTIVATE after match failed", exc=exc)
        try:
            self.deiconify()
        except Exception as exc:
            Logger.debug("Main", "deiconify after match failed", exc=exc)
        self._set_topmost(self._saved_always_on_top())
        self._restore_owned_windows_after_match()
        self._force_dock_update = True
        if quiet:
            Logger.info("SYS", "Match ended. Restored LeagueLoop without taking focus.")
        else:
            Logger.info("SYS", "Match ended. Restored LeagueLoop beside the client.")

    def _handle_window_state(self, state):
        """React to automation window state changes (hide/show/orb/match)."""
        try:
            if state in ("hide_for_match", "minimize"):
                self._hide_windows_for_match()
            elif state == "restore":
                self._restore_windows_after_match(quiet=False)
            elif state == "restore_quiet":
                self._restore_windows_after_match(quiet=True)
            elif state == "hide":
                self.withdraw()
            elif state == "show":
                if getattr(self, "_manually_hidden", False) or getattr(self, "_hidden_for_match", False):
                    return
                self.deiconify()
                self.lift()
            elif state == "orb" and hasattr(self, "mini_player"):
                self.withdraw()
                if hasattr(self.mini_player, "show"):
                    self.mini_player.show()
        except Exception as e:
            Logger.debug("UI", f"window state {state}: {e}")

    def on_settings_saved(self):
        """Rebind hotkeys after settings change."""
        try:
            keyboard.unhook_all()
            self._bind_hotkeys()
        except Exception as e:
            Logger.debug("SYS", f"settings rebind: {e}")

    def on_dock_toggled(self, docked):
        self.config.set("docked", bool(docked))
        self._force_dock_update = True
        if hasattr(self, "sidebar"):
            self.sidebar.update_dock_styling(bool(docked))



def _get_install_root() -> str:
    """Return the absolute path of the current installation root directory."""
    if getattr(sys, "frozen", False):
        return os.path.abspath(os.path.dirname(sys.executable))
    return os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))


def _is_our_entry_point(proc, root_dir: str) -> bool:
    """Determine whether proc belongs to this installation of LeagueLoop."""
    try:
        info = proc.info if hasattr(proc, "info") and proc.info else {}
        name = (info.get("name") or (proc.name() if callable(getattr(proc, "name", None)) else "") or "").lower()
    except Exception:
        name = ""

    root_dir = os.path.abspath(root_dir)
    target_run = os.path.abspath(os.path.join(root_dir, "run.py"))
    target_main = os.path.abspath(os.path.join(root_dir, "src", "core", "main.py"))

    # Frozen executable case: LeagueLoop.exe
    if name == "leagueloop.exe" or name.endswith("leagueloop.exe"):
        try:
            exe_path = info.get("exe") or (proc.exe() if callable(getattr(proc, "exe", None)) else None)
        except Exception:
            exe_path = None
        if exe_path:
            abs_exe = os.path.abspath(exe_path)
            try:
                if os.path.commonpath([root_dir, abs_exe]) == root_dir:
                    expected_exe = os.path.abspath(os.path.join(root_dir, "LeagueLoop.exe"))
                    if os.path.normcase(abs_exe) == os.path.normcase(expected_exe):
                        return True
            except ValueError:
                pass
        return False

    # Python script case
    if "python" in name:
        try:
            cmdline = info.get("cmdline") or (proc.cmdline() if callable(getattr(proc, "cmdline", None)) else []) or []
        except Exception:
            cmdline = []
        if len(cmdline) <= 1:
            return False

        try:
            proc_cwd = proc.cwd() if callable(getattr(proc, "cwd", None)) else None
        except Exception:
            proc_cwd = None

        for arg in cmdline[1:]:
            arg_str = str(arg)
            if not arg_str or arg_str.startswith("-"):
                continue
            if proc_cwd and not os.path.isabs(arg_str):
                abs_arg = os.path.abspath(os.path.join(proc_cwd, arg_str))
            else:
                abs_arg = os.path.abspath(arg_str)

            try:
                if os.path.commonpath([root_dir, abs_arg]) == root_dir:
                    if os.path.normcase(abs_arg) in (os.path.normcase(target_run), os.path.normcase(target_main)):
                        return True
            except ValueError:
                pass

    return False


def _kill_other_instances():
    """Terminate any other running instances of LeagueLoop from this install."""
    try:
        import psutil  # type: ignore
        current_proc = psutil.Process(os.getpid())
        ignored_pids = {current_proc.pid}
        try:
            for parent in current_proc.parents():
                ignored_pids.add(parent.pid)
        except Exception as exc:
            Logger.debug("Main", "_kill_other_instances suppressed parent error", exc=exc)

        root_dir = _get_install_root()
        matched_procs = []

        for proc in psutil.process_iter(["pid", "name", "cmdline", "exe"]):
            try:
                pid = proc.info.get("pid") if hasattr(proc, "info") and proc.info else getattr(proc, "pid", None)
                if pid in ignored_pids:
                    continue
                if _is_our_entry_point(proc, root_dir):
                    matched_procs.append(proc)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        if not matched_procs:
            return

        terminated_count = 0
        for proc in matched_procs:
            try:
                proc.terminate()
                terminated_count += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        gone, alive = psutil.wait_procs(matched_procs, timeout=5)
        for proc in alive:
            try:
                proc.kill()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

        if terminated_count > 0:
            Logger.info("Main", f"Terminated {terminated_count} other instance(s) of LeagueLoop from {root_dir}")

    except Exception as exc:
        Logger.debug("Main", "_kill_other_instances suppressed an error", exc=exc)
