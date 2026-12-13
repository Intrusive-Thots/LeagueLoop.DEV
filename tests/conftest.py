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


def _photo_finalizer_owner(image):
    """The Tcl photo inside a PIL ImageTk image, or None."""
    for attr in ("_PhotoImage__photo", "_BitmapImage__photo"):
        photo = getattr(image, attr, None)
        if photo is not None:
            return photo
    return None


def _release_photos_for_interpreter(tk):
    """Stop PIL photo finalizers from calling into a dead Tcl interpreter.

    ImageTk.PhotoImage.__del__ always calls ``image delete``, and it only
    skips that call when the photo's ``name`` attribute is missing. Setting
    the name to None still enters Tcl. On Windows that access-violates once
    the test window is gone and a later GC collects the glyph, chevron, or
    menu check. Deleting the attribute makes the finalizer return immediately.
    """
    import gc

    try:
        from PIL import ImageTk
    except Exception:
        return
    kinds = tuple(
        kind for kind in (
            getattr(ImageTk, "PhotoImage", None),
            getattr(ImageTk, "BitmapImage", None),
        )
        if kind is not None
    )
    if not kinds:
        return
    for obj in gc.get_objects():
        if not isinstance(obj, kinds):
            continue
        photo = _photo_finalizer_owner(obj)
        if photo is None:
            continue
        # Only images that belong to the interpreter being destroyed.
        # Others are still on screen.
        if tk is not None and getattr(photo, "tk", None) is not tk:
            continue
        try:
            del photo.name
        except Exception:
            pass


def _stop_ctk_windows_polling():
    """Keep destroyed Tk windows from crashing the Windows suite.

    Two separate timers in CustomTkinter call into a HWND after the tests
    have moved on: a 100ms DPI walk and a 200ms titlebar icon. And PIL photo
    images created for glyphs and menu checks finalize into a dead Tcl
    interpreter, which is an access violation on Windows. The app still
    polls and still finalizes images while its window is open. The suite
    creates and destroys many windows.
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

    def _trace_init(cls, label):
        original = cls.__init__

        def _init(self, *args, **kwargs):
            _suite_trace("ctor " + label)
            return original(self, *args, **kwargs)

        cls.__init__ = _init

    import customtkinter as _ctk
    _trace_init(tkinter.Canvas, "tk.Canvas")
    _trace_init(_ctk.CTkScrollbar, "CTkScrollbar")
    _trace_init(_ctk.CTkScrollableFrame, "CTkScrollableFrame")
    _trace_init(_ctk.CTkFrame, "CTkFrame")

    original_destroy = tkinter.Tk.destroy

    def _destroy(self, *args, **kwargs):
        try:
            _release_photos_for_interpreter(self.tk)
        except Exception:
            pass
        result = original_destroy(self, *args, **kwargs)
        try:
            _release_photos_for_interpreter(getattr(self, "tk", None))
        except Exception:
            pass
        return result

    tkinter.Tk.destroy = _destroy


_stop_ctk_windows_polling()


_TRACE_PATH = os.path.join(os.getcwd(), "ll_pytest_trace.txt")
os.environ["LEAGUELOOP_TRACE_FILE"] = _TRACE_PATH


def _suite_trace(msg: str) -> None:
    """Append a line that survives a Windows access violation.

    pytest's capture pipe dies with the process. This file is flushed and
    the workflow prints the tail even when the suite is killed.
    """
    try:
        with open(_TRACE_PATH, "a", encoding="utf-8") as handle:
            handle.write(msg + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        pass


def _gdi_count() -> str:
    if not sys.platform.startswith("win"):
        return ""
    try:
        import ctypes
        count = ctypes.windll.user32.GetGuiResources(
            ctypes.windll.kernel32.GetCurrentProcess(), 0)
        return " gdi=" + str(count)
    except Exception:
        return ""


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_setup(item):
    _suite_trace("SETUP " + item.nodeid + _gdi_count())
    yield


def pytest_runtest_logfinish(nodeid, location):
    _suite_trace("END " + nodeid)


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
