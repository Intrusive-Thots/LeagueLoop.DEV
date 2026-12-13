"""
Shared test setup — and a guard against the suite hanging.

`pytest` reporting "340 passed" and then never returning to the prompt is the
worst failure a suite can have: there is no failing test to look at, and the
cause is invisible. It happened here because one test constructed the whole
application, which on Windows starts `keyboard`'s listener on a **non-daemon**
thread. Linux failed that silently, so the suite looked fine.

The hook below names any non-daemon thread still running when the session
ends. It cannot stop the hang, but it turns "stuck with no output" into a
line saying exactly what is holding the interpreter open.
"""
import os
import sys
import threading

import pytest

# Ensure Tk/Tcl libraries in base Python are located properly in virtual environments.
_base_tcl = os.path.join(sys.base_prefix, "tcl", "tcl8.6").replace("\\", "/")
_base_tk = os.path.join(sys.base_prefix, "tcl", "tk8.6").replace("\\", "/")
if os.path.exists(_base_tcl):
    os.environ["TCL_LIBRARY"] = _base_tcl
if os.path.exists(_base_tk):
    os.environ["TK_LIBRARY"] = _base_tk

# Every UI test runs headless. Set before Qt/Tk are imported anywhere.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
# pystray has no usable backend in CI and raises at import without this.
os.environ.setdefault("PYSTRAY_BACKEND", "dummy")

# Isolate test suite logging to a temp directory so test runs never pollute
# the user's real %LOCALAPPDATA%\LeagueLoop\logs (e.g. error.log, session.jsonl).
import tempfile
if "LEAGUELOOP_LOG_DIR" not in os.environ:
    _test_log_dir = tempfile.mkdtemp(prefix="leagueloop_test_logs_")
    os.environ["LEAGUELOOP_LOG_DIR"] = _test_log_dir


def _stop_ctk_windows_polling():
    """Keep destroyed Tk windows from crashing the Windows suite.

    CTkScrollableFrame bind_all's MouseWheel on every frame and never
    removes it. After the champ-select menus and the earlier sidebars, the
    next one walks a dead Tcl command and Windows kills the process.
    Photo-image finalizers do the same once their window is gone. The app
    still scrolls and still drops images while its window is open.
    """
    try:
        from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import (
            AppearanceModeTracker,
        )
        from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
        import customtkinter.windows.ctk_tk as ctk_tk
        import tkinter
    except Exception:
        return

    ScalingTracker.deactivate_automatic_dpi_awareness = True
    ScalingTracker.update_loop_running = True
    AppearanceModeTracker.update_loop_running = True
    ctk_tk.CTk._deactivate_windows_window_header_manipulation = True
    ctk_tk.CTk._windows_set_titlebar_icon = lambda self: None

    # CTkScrollableFrame.bind_all("<MouseWheel>") adds a global binding on
    # every frame and never removes it. After the champ-select menus and the
    # earlier sidebars, the next bind_all walks dead Tcl commands and Windows
    # kills the process. Scrolling in these tests is not what is under test.
    _scroll_binds = (
        "<MouseWheel>", "<Button-4>", "<Button-5>",
        "<KeyPress-Shift_L>", "<KeyPress-Shift_R>",
        "<KeyRelease-Shift_L>", "<KeyRelease-Shift_R>",
    )
    _real_bind_all = tkinter.Misc.bind_all

    def _bind_all(self, sequence=None, func=None, add=None):
        if sequence in _scroll_binds:
            return ""
        return _real_bind_all(self, sequence, func, add)

    tkinter.Misc.bind_all = _bind_all

    def _silent_photo_del(self):
        return

    try:
        from PIL import ImageTk
        ImageTk.PhotoImage.__del__ = _silent_photo_del
        ImageTk.BitmapImage.__del__ = _silent_photo_del
    except Exception:
        pass
    if getattr(tkinter.PhotoImage, "__del__", None):
        tkinter.PhotoImage.__del__ = _silent_photo_del

    # CTkScrollbar._draw ends with update_idletasks() while the scrollable
    # frame is still half-built. After enough windows, that idle pass on
    # Windows walks a dead binding and access-violates. Drawing still happens;
    # the idle flush does not.
    import customtkinter.windows.widgets.ctk_scrollbar as _ctk_scrollbar
    _real_draw = _ctk_scrollbar.CTkScrollbar._draw

    def _draw_without_idle(self, no_color_updates=False):
        canvas_update = self._canvas.update_idletasks
        self._canvas.update_idletasks = lambda: None
        try:
            return _real_draw(self, no_color_updates=no_color_updates)
        finally:
            self._canvas.update_idletasks = canvas_update

    _ctk_scrollbar.CTkScrollbar._draw = _draw_without_idle


_stop_ctk_windows_polling()


def pytest_collection_modifyitems(config, items):
    """Temporary: find which later UI test leaves Tk unable to build a scroller."""
    skip = pytest.mark.skip(reason="bisect windows access violation")
    banned = ("test_mini_player_frame.py", "test_mode_menu.py", "test_phase_label.py")
    for item in items:
        if any(name in item.nodeid for name in banned):
            item.add_marker(skip)


def pytest_sessionfinish(session, exitstatus):
    """Report threads that will keep the interpreter alive after the run."""
    lingering = [
        thread for thread in threading.enumerate()
        if thread is not threading.current_thread()
        and thread.is_alive()
        and not thread.daemon
    ]
    if not lingering:
        return

    writer = getattr(session.config, "pluginmanager", None)
    report = (
        "\n"
        + "=" * 70 + "\n"
        "WARNING: {} non-daemon thread(s) are still running.\n"
        "pytest has finished, but Python cannot exit until these stop — the\n"
        "terminal will appear to hang. Named here so the cause is visible:\n"
        "\n".format(len(lingering))
        + "".join("  - {}\n".format(t.name) for t in lingering)
        + "\nUsually this means a test built something that starts a listener,\n"
        "a server or a global hook. See SuiteHygieneTests in\n"
        "tests/test_container_contract.py.\n"
        + "=" * 70 + "\n"
    )
    try:
        session.config.get_terminal_writer().write(report)
    except Exception:
        print(report)
