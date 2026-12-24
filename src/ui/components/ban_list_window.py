"""
Auto-Ban Priority List Editor — same UX as the ARAM list (icons + search).
Single custom title bar; stores champions in config auto_ban_list.
"""
import ctypes
import ctypes.wintypes  # `import ctypes` alone does not provide this
from ui.components.glyphs import ctk_glyph
import customtkinter as ctk

from ui.components.factory import get_color, get_font
from ui.components.lol_toggle import LolToggle, bind_toggle_label, surface_color  # type: ignore
from ui.components.popup_keyboard import EscapeRouter, disarm_windows_caption
from ui.components.priority_grid import PriorityIconGrid, CELL_PITCH
from core.constants import SPACING_MD, SPACING_SM
from utils.logger import Logger


def _get_league_client_rect():
    try:
        user32 = getattr(ctypes.windll, "user32", None)
        if not user32:
            return None
        league_hwnd = [0]
        riot_hwnd = [0]

        def enum_callback(h, _):
            if not user32.IsWindowVisible(h):
                return True
            length = user32.GetWindowTextLengthW(h)
            if length > 0:
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(h, buf, length + 1)
                title = buf.value.lower().strip()
                if title == "league of legends":
                    league_hwnd[0] = h
                    return False
                if title == "riot client" and riot_hwnd[0] == 0:
                    riot_hwnd[0] = h
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
        )
        user32.EnumWindows(WNDENUMPROC(enum_callback), 0)
        hwnd = league_hwnd[0] or riot_hwnd[0]
        if hwnd and user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd):
            rect = ctypes.wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
    except Exception as exc:
        Logger.debug("BanListWindow", "_get_league_client_rect suppressed an error", exc=exc)
    return None


# Width of the gold window frame; header/footer bars sit inside it.
FRAME_W = 2
# Options footer height, shared with the ARAM list window (#54).
FOOTER_H = 44


class BanListWindow(ctk.CTkToplevel):
    """Dedicated Auto-Ban champion list editor (icon grid + text search)."""

    _instance = None

    def __init__(self, master, config, assets, **kwargs):
        # Before CTkToplevel.__init__. On Windows that init withdraws the
        # window to recolor a caption and then focuses the parent again.
        # Escape would be delivered there. See popup_keyboard.
        disarm_windows_caption(self)
        super().__init__(master, **kwargs)
        self.config = config
        self.assets = assets

        self.title("Auto-Ban List")
        try:
            self.overrideredirect(True)
        except Exception as exc:
            Logger.debug("BanListWindow", "__init__ suppressed an error", exc=exc)
        self.resizable(True, True)
        self.configure(fg_color=get_color("colors.accent.gold", "#C8AA6E"))

        try:
            self.attributes("-topmost", True)
        except Exception as exc:
            Logger.debug("BanListWindow", "__init__ suppressed an error", exc=exc)

        self._build_ui()
        self._setup_dragging()
        # Size immediately. The deferred call only recenters once the parent
        # has a real position; without a size now, Windows never grows the
        # borderless window to fit the footer.
        self._set_initial_geometry()
        self.after(50, self._set_initial_geometry)
        # Map the borderless window now. update_idletasks is not enough for
        # Windows to realize an overrideredirect toplevel, and a click on a
        # not-yet-viewable label does nothing.
        try:
            self.update()
            self.lbl_respect_hovers._label.lift()
            self.lift()
        except Exception as exc:
            Logger.debug("BanListWindow", "initial map failed", exc=exc)
        self.bind("<Configure>", self._on_resize)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Escape>", self._on_escape)
        # Keys go to the focus widget. Claim it, and if Windows leaves focus
        # on the parent anyway, still treat Escape as this window's until the
        # user clicks somewhere else.
        self._escape_router = EscapeRouter(self, self._on_escape)
        self._claim_keyboard()
        self.after_idle(self._claim_keyboard)

    def _claim_keyboard(self):
        try:
            if self.winfo_exists():
                self.lift()
                self.focus_force()
        except Exception as exc:
            Logger.debug("BanListWindow", "claim keyboard failed", exc=exc)

    def _build_ui(self):
        self.outer_frame = ctk.CTkFrame(
            self,
            fg_color="#0A1428",
            border_width=FRAME_W,
            border_color=get_color("colors.accent.gold", "#C8AA6E"),
            corner_radius=0,
        )
        self.outer_frame.pack(fill="both", expand=True)

        # Single title bar (no OS chrome)
        self.header = ctk.CTkFrame(
            self.outer_frame, fg_color="#121C2A", height=36, corner_radius=0
        )
        self.header.pack(fill="x", side="top", padx=FRAME_W, pady=(FRAME_W, 0))
        self.header.pack_propagate(False)

        ctk.CTkLabel(
            self.header,
            text="AUTO-BAN LIST",
            font=get_font("body", "bold"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
        ).pack(side="left", padx=12)

        # Window-corner close: a quiet ghost like the automation editor's.
        # It only closes (same as Done), so it carries no red "discard" colour.
        self.btn_close = ctk.CTkButton(
            self.header,
            text="",
            image=ctk_glyph("close", get_color("colors.text.muted", "#8A93A0"), 14),
            width=28,
            height=28,
            corner_radius=14,
            fg_color="transparent",
            hover_color=get_color("colors.state.hover", "#1A2332"),
            command=self._on_close,
            cursor="hand2",
        )
        self.btn_close.pack(side="right", padx=(0, 6))

        self.btn_done = ctk.CTkButton(
            self.header,
            text="Done",
            width=64,
            height=26,
            corner_radius=6,
            font=get_font("caption", "bold"),
            fg_color=get_color("colors.accent.gold", "#C8AA6E"),
            hover_color="#A88B4A",
            text_color="#0A1428",
            border_width=1,
            border_color="#E0C98A",
            command=self._on_close,
            cursor="hand2",
        )
        self.btn_done.pack(side="right", padx=(0, 4))

        # Pack the footer before the expanding body. A borderless window on
        # Windows keeps its default (often ~200px) size until geometry runs,
        # and an expand-first body then unmaps this bar: the label is not
        # viewable, so a click never reaches the toggle.
        opts = ctk.CTkFrame(self.outer_frame, fg_color="#121C2A", height=FOOTER_H, corner_radius=0)
        self.footer_bar = opts
        opts.pack(fill="x", side="bottom", padx=FRAME_W, pady=(0, FRAME_W))
        opts.pack_propagate(False)

        self._respect_hovers_var = ctk.BooleanVar(
            value=bool(self.config.get("auto_ban_respect_hovers", True))
        )
        # The app's LolToggle (#67), with its own clickable label.
        sw = LolToggle(
            opts,
            variable=self._respect_hovers_var,
            command=self._on_respect_toggle,
            bg_color=surface_color(opts),
        )
        self.sw_respect_hovers = sw
        sw.pack(side="left", padx=(SPACING_MD, 8), pady=SPACING_SM)
        self.lbl_respect_hovers = ctk.CTkLabel(
            opts,
            text="Respect Teammate Hovers",
            font=get_font("caption", "bold"),
            text_color=get_color("colors.text.primary"),
            anchor="w",
            cursor="hand2",
        )
        self.lbl_respect_hovers.pack(side="left", padx=(0, 8))
        bind_toggle_label(self.lbl_respect_hovers, sw.toggle)

        ctk.CTkLabel(
            opts,
            text="Won't ban champs hovered by teammates",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
        ).pack(side="left", padx=(0, 8))

        self.body_frame = ctk.CTkFrame(self.outer_frame, fg_color="transparent")
        self.body_frame.pack(fill="both", expand=True, padx=8, pady=(4, 4))

        self.grid_widget = PriorityIconGrid(
            self.body_frame,
            self.config,
            self.assets,
            expanded=True,
            list_kind="ban",
            show_section_header=False,
        )
        self.grid_widget.pack(fill="both", expand=True)

    def _on_respect_toggle(self):
        self.config.set("auto_ban_respect_hovers", bool(self._respect_hovers_var.get()))

    def _setup_dragging(self):
        self._drag_data = {"x": 0, "y": 0}
        self.header.bind("<ButtonPress-1>", self._on_drag_start)
        self.header.bind("<B1-Motion>", self._on_drag_motion)
        for child in self.header.winfo_children():
            if isinstance(child, ctk.CTkButton):
                continue
            child.bind("<ButtonPress-1>", self._on_drag_start)
            child.bind("<B1-Motion>", self._on_drag_motion)

    def _on_drag_start(self, event):
        self._drag_data["x"] = event.x
        self._drag_data["y"] = event.y

    def _on_drag_motion(self, event):
        x = self.winfo_x() - self._drag_data["x"] + event.x
        y = self.winfo_y() - self._drag_data["y"] + event.y
        self.geometry(f"+{x}+{y}")

    def _on_resize(self, event):
        if event.widget != self:
            return
        w = event.width
        if w > 100 and hasattr(self, "grid_widget"):
            self.grid_widget.set_icons_per_row(max(4, (w - 48) // CELL_PITCH))

    def _set_initial_geometry(self):
        w, h = 800, 520
        rect = _get_league_client_rect()
        if rect:
            cx, cy, cw, ch = rect
            x = cx + (cw - w) // 2
            y = cy + (ch - h) // 2
        else:
            try:
                mx = self.master.winfo_rootx()
                my = self.master.winfo_rooty()
                x = mx + 40
                y = my + 40
            except Exception:
                x, y = 200, 150
        try:
            from ui.components.window_place import place_on_screen
            place_on_screen(self, x, y, w, h, anchor=self.master.winfo_toplevel())
        except Exception as exc:
            Logger.debug("BanListWindow", "_set_initial_geometry suppressed an error", exc=exc)
            try:
                self.geometry(f"{w}x{h}+{x}+{y}")
            except Exception as exc2:
                Logger.debug("BanListWindow", "fallback geometry failed", exc=exc2)

    def _on_escape(self, _event=None):
        """#79: borderless, so Escape is the keyboard way out. It first backs
        out of whatever the list is doing (import, edit mode, a search), then
        closes like Done."""
        grid = getattr(self, "grid_widget", None)
        if grid is not None and grid.handle_escape():
            return "break"
        self._on_close()
        return "break"

    def _on_close(self):
        self.destroy()

    def destroy(self):
        router = getattr(self, "_escape_router", None)
        if router is not None:
            self._escape_router = None
            router.close()
        BanListWindow._instance = None
        super().destroy()

    @classmethod
    def open_window(cls, master, config, assets):
        if cls._instance is not None and cls._instance.winfo_exists():
            cls._instance.lift()
            cls._instance.focus_force()
        else:
            cls._instance = cls(master, config, assets)
        return cls._instance
