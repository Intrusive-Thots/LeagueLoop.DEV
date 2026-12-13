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
    """Keep CustomTkinter from polling destroyed windows during the suite.

    Once any test builds a window, CustomTkinter arms two Windows timers:
    a 100ms DPI walk (``GetDpiForMonitor`` on every past root) and a 200ms
    titlebar ``iconbitmap``. After enough create-and-destroy cycles those
    calls hit a dead HWND and the process dies with an access violation,
    partway through a later sidebar test. The app still polls. Tests do not
    need live DPI or a dark titlebar.
    """
    try:
        from customtkinter.windows.widgets.appearance_mode.appearance_mode_tracker import (
            AppearanceModeTracker,
        )
        from customtkinter.windows.widgets.scaling.scaling_tracker import ScalingTracker
        import customtkinter.windows.ctk_tk as ctk_tk
    except Exception:
        return

    ScalingTracker.deactivate_automatic_dpi_awareness = True
    ScalingTracker.update_loop_running = True
    AppearanceModeTracker.update_loop_running = True
    ctk_tk.CTk._deactivate_windows_window_header_manipulation = True

    original_init = ctk_tk.CTk.__init__

    def _init(self, *args, **kwargs):
        original_init(self, *args, **kwargs)
        try:
            pending = self.tk.splitlist(self.tk.call("after", "info"))
        except Exception:
            return
        for after_id in pending:
            try:
                self.after_cancel(after_id)
            except Exception:
                pass

    ctk_tk.CTk.__init__ = _init


_stop_ctk_windows_polling()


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
