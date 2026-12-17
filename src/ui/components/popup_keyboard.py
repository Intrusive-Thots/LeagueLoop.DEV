"""Keyboard focus for borderless popups.

Tk delivers a key to the widget that holds focus, then walks that widget's
bindtags. It does not deliver the key to whichever window happens to be on
top. On Windows, ``CTkToplevel.__init__`` withdraws a new toplevel to recolor
its caption and schedules ``focus()`` back onto whatever was focused before.
These popups are borderless, so there is no caption to recolor, and an
overrideredirect window is not activated when Windows shows it again. The
deferred ``focus()`` puts the keyboard back on the parent. Escape is then
handled there, and the popup looks like it ignored the key.

``disarm_windows_caption`` has to run before ``CTkToplevel.__init__``: that
is when the caption pass reads the flag. ``EscapeRouter`` covers the case
that still does not hold focus (a tool window Windows will not activate).
Escape backs out of the popup until the user clicks a different window.
"""
from utils.logger import Logger


def disarm_windows_caption(widget) -> None:
    """Stop CTk's Windows caption recolor before it can run.

    The flag is read inside ``CTkToplevel.__init__``. Setting it afterwards,
    which is what a subclass body can do, is already too late: the toplevel
    has been withdrawn and the focus restore is on the after queue.
    """
    widget._deactivate_windows_window_header_manipulation = True


class EscapeRouter:
    """Route Escape to a borderless popup when it does not hold focus.

    A click in some other window opts that window back in: Escape there is
    no longer taken by this popup. The binding is removed on close so a
    destroyed popup cannot run a dead Tcl callback (that access-violates
    the Windows test process).
    """

    _stack = []

    def __init__(self, window, handler):
        self.window = window
        self.handler = handler
        self.clicked_outside = False
        self._closed = False
        self._escape_id = window.bind_all("<Escape>", self._on_escape, add="+")
        self._click_id = window.bind_all("<Button-1>", self._on_click, add="+")
        EscapeRouter._stack.append(self)

    def _on_click(self, event):
        try:
            top = event.widget.winfo_toplevel()
            self.clicked_outside = not (top == self.window)
        except Exception:
            self.clicked_outside = True

    def _on_escape(self, event):
        window = self.window
        try:
            if self._closed or not window.winfo_exists():
                return
            stack = EscapeRouter._stack
            if stack and stack[-1] is not self:
                return
            top = event.widget.winfo_toplevel()
            if not (top == window) and self.clicked_outside:
                return
            return self.handler(event)
        except Exception as exc:
            Logger.debug("EscapeRouter", "escape fallback failed", exc=exc)

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            EscapeRouter._stack.remove(self)
        except ValueError:
            pass
        window = self.window
        for sequence, funcid in (("<Escape>", self._escape_id), ("<Button-1>", self._click_id)):
            if not funcid:
                continue
            try:
                # Drop only this callback's script. Do not deletecommand: the
                # proc is owned by the Tk app, and deleting it here makes the
                # next root.destroy() abort and tear the interpreter down
                # (the rest of the suite then dies with "application has been
                # destroyed").
                what = ("bind", "all", sequence)
                lines = window.tk.call(*what).split("\n")
                prefix = 'if {"[%s ' % funcid
                keep = "\n".join(line for line in lines if not line.startswith(prefix))
                window.tk.call(*what, keep if keep.strip() else "")
            except Exception as exc:
                Logger.debug("EscapeRouter", "unbind failed", exc=exc)
