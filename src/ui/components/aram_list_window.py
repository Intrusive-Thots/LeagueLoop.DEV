"""
ARAM Top Drawer Window — dedicated champion priority list editor.
Single custom title bar (no OS chrome double-header).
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

_LEAGUE_TITLES = {"league of legends"}
_RIOT_TITLES = {"riot client"}
_CLIENT_TITLES = _LEAGUE_TITLES | _RIOT_TITLES


def _get_league_client_rect():
    """Find position and dimensions of the League Client window."""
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
                if title in _LEAGUE_TITLES:
                    league_hwnd[0] = h
                    return False
                elif title in _RIOT_TITLES:
                    if riot_hwnd[0] == 0:
                        riot_hwnd[0] = h
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.wintypes.BOOL, ctypes.wintypes.HWND, ctypes.wintypes.LPARAM
        )
        user32.EnumWindows(WNDENUMPROC(enum_callback), 0)
        hwnd = league_hwnd[0] if league_hwnd[0] != 0 else riot_hwnd[0]

        if hwnd != 0 and user32.IsWindow(hwnd) and user32.IsWindowVisible(hwnd):
            rect = ctypes.wintypes.RECT()
            user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
    except Exception as exc:
        Logger.debug("AramListWindow", "_get_league_client_rect suppressed an error", exc=exc)
    return None


# Width of the gold window frame; header/footer bars sit inside it.
FRAME_W = 2
# Options footer height, shared with the Auto-Ban list window (#54).
FOOTER_H = 44


class AramListWindow(ctk.CTkToplevel):
    """Top-drawer overlay window for the ARAM Champion Priority List."""

    _instance = None
    _last_aram_champ_select_state = None  # {"bench": [...], "me": ..., "team": [...]}

    def __init__(self, master, config, assets, **kwargs):
        # Before CTkToplevel.__init__. On Windows that init withdraws the
        # window to recolor a caption and then focuses the parent again.
        # Escape would be delivered there. See popup_keyboard.
        disarm_windows_caption(self)
        super().__init__(master, **kwargs)
        self.config = config
        self.assets = assets

        self.title("ARAM Priority List")
        # Borderless: single custom header only (no Windows title bar double-header)
        try:
            self.overrideredirect(True)
        except Exception as exc:
            Logger.debug("AramListWindow", "__init__ suppressed an error", exc=exc)
        self.resizable(True, True)
        self.configure(fg_color=get_color("colors.accent.gold", "#C8AA6E"))

        try:
            self.attributes("-topmost", True)
        except Exception as exc:
            Logger.debug("AramListWindow", "__init__ suppressed an error", exc=exc)

        self._build_ui()
        self._setup_dragging()

        # Size immediately; the deferred call recenters once the parent is placed.
        self._set_initial_geometry()
        self.after(50, self._set_initial_geometry)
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
            Logger.debug("AramListWindow", "claim keyboard failed", exc=exc)

    def _build_ui(self):
        self.outer_frame = ctk.CTkFrame(
            self,
            fg_color="#0A1428",
            border_width=FRAME_W,
            border_color=get_color("colors.accent.gold", "#C8AA6E"),
            corner_radius=0,
        )
        self.outer_frame.pack(fill="both", expand=True)

        # Single title bar
        self.header = ctk.CTkFrame(
            self.outer_frame, fg_color="#121C2A", height=36, corner_radius=0
        )
        self.header.pack(fill="x", side="top", padx=FRAME_W, pady=(FRAME_W, 0))
        self.header.pack_propagate(False)

        ctk.CTkLabel(
            self.header,
            text="ARAM PRIORITY LIST",
            font=get_font("body", "bold"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
        ).pack(side="left", padx=12)

        # Live ARAM Champ Select Legend (visible during active draft)
        self.cs_legend_frame = ctk.CTkFrame(self.header, fg_color="transparent")
        ctk.CTkLabel(
            self.cs_legend_frame,
            text="Bench",
            font=get_font("caption", "bold"),
            text_color="#00D4FF",
            fg_color="#003D4D",
            corner_radius=4,
            width=58,
            height=20,
        ).pack(side="left", padx=4)
        ctk.CTkLabel(
            self.cs_legend_frame,
            text="You",
            font=get_font("caption", "bold"),
            text_color="#00FF88",
            fg_color="#0A3D24",
            corner_radius=4,
            width=48,
            height=20,
        ).pack(side="left", padx=4)
        ctk.CTkLabel(
            self.cs_legend_frame,
            text="Team",
            font=get_font("caption", "bold"),
            text_color="#FFC107",
            fg_color="#3D2E0A",
            corner_radius=4,
            width=54,
            height=20,
        ).pack(side="left", padx=4)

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


        # Footer Bar with ARAM Picker sub-settings. Same height and switch as
        # the Auto-Ban list footer (#54): every on/off setting is a switch.
        self.footer_bar = ctk.CTkFrame(
            self.outer_frame, fg_color="#121C2A", height=FOOTER_H, corner_radius=0
        )
        self.footer_bar.pack(fill="x", side="bottom", padx=FRAME_W, pady=(0, FRAME_W))
        self.footer_bar.pack_propagate(False)

        self.var_auto_add = ctk.BooleanVar(
            value=self.config.get("aram_auto_add_played", False)
        )

        def _on_toggle_auto_add():
            val = self.var_auto_add.get()
            self.config.set("aram_auto_add_played", val)
            if hasattr(self.master, "var_auto_add_played"):
                self.master.var_auto_add_played.set(val)
            self._sync_auto_add_position()

        # The app's LolToggle (#67), with its own clickable label.
        self.chk_auto_add = LolToggle(
            self.footer_bar,
            variable=self.var_auto_add,
            command=_on_toggle_auto_add,
            bg_color=surface_color(self.footer_bar),
        )
        self.chk_auto_add.pack(side="left", padx=(SPACING_MD, 8), pady=SPACING_SM)
        self.lbl_auto_add = ctk.CTkLabel(
            self.footer_bar,
            text="Auto-Add Played Champions to ARAM List",
            font=get_font("caption", "bold"),
            text_color=get_color("colors.text.primary"),
            cursor="hand2",
        )
        self.lbl_auto_add.pack(side="left")
        bind_toggle_label(self.lbl_auto_add, self.chk_auto_add.toggle)

        def _on_pos_change(choice):
            pos = "top" if "Top" in choice else "bottom"
            self.config.set("auto_add_position", pos)

        current_pos = self.config.get("auto_add_position", "bottom")
        pos_display = "Insert at Top" if current_pos == "top" else "Append to Bottom"

        self.opt_pos = ctk.CTkOptionMenu(
            self.footer_bar,
            values=["Append to Bottom", "Insert at Top"],
            command=_on_pos_change,
            width=140,
            height=24,
            font=get_font("caption"),
            fg_color="#1A2332",
            button_color="#243042",
            button_hover_color="#2F3E55",
            dropdown_fg_color="#1A2332",
        )
        self.opt_pos.set(pos_display)
        self.opt_pos.pack(side="right", padx=SPACING_MD, pady=SPACING_SM)
        self._sync_auto_add_position()

        self.body_frame = ctk.CTkFrame(self.outer_frame, fg_color="transparent")
        self.body_frame.pack(fill="both", expand=True, padx=8, pady=(4, 8))

        self.grid_widget = PriorityIconGrid(
            self.body_frame,
            self.config,
            self.assets,
            expanded=True,
            list_kind="aram",
            show_section_header=False,
        )
        self.grid_widget.pack(fill="both", expand=True)

        if AramListWindow._last_aram_champ_select_state:
            self._apply_live_champ_select_state()

    def _sync_auto_add_position(self):
        """#75: where auto-added champions go only matters while Auto-Add is
        on. With it off the selector looked as live as the Done button, so it
        now dims and stops opening; the saved choice is kept."""
        opt = getattr(self, "opt_pos", None)
        if opt is None:
            return
        on = bool(self.var_auto_add.get())
        try:
            opt.configure(
                state="normal" if on else "disabled",
                text_color=get_color("colors.text.primary"),
                text_color_disabled=get_color("colors.text.disabled", "#6B7584"),
                button_color="#243042" if on else "#1A2332",
            )
        except Exception as exc:
            Logger.debug("AramListWindow", "_sync_auto_add_position suppressed an error", exc=exc)

    def _apply_live_champ_select_state(self):
        state = AramListWindow._last_aram_champ_select_state
        if not state:
            self._clear_live_champ_select_state()
            return
        if hasattr(self, "grid_widget"):
            self.grid_widget.set_aram_champ_select_highlights(
                state.get("bench", []),
                state.get("me"),
                state.get("team", []),
            )
        if hasattr(self, "cs_legend_frame") and not self.cs_legend_frame.winfo_viewable():
            self.cs_legend_frame.pack(side="left", padx=(8, 0))

    def _clear_live_champ_select_state(self):
        if hasattr(self, "grid_widget"):
            self.grid_widget.clear_aram_champ_select_highlights()
        if hasattr(self, "cs_legend_frame") and self.cs_legend_frame.winfo_viewable():
            self.cs_legend_frame.pack_forget()

    @staticmethod
    def _champ_select_snapshot(bench_names, my_name, team_names):
        """Comparable (bench, me, team) snapshot: champion identity keys
        (case/punctuation/display-name insensitive, same matching the grid
        uses for highlights), order-independent, as frozensets."""
        from services.champion_names import champion_match_key

        def _keys(names):
            if isinstance(names, str):
                names = [names]
            return frozenset(k for k in (champion_match_key(n) for n in (names or []) if n) if k)

        me = champion_match_key(my_name) if my_name else ""
        return (_keys(bench_names), me or None, _keys(team_names))

    @classmethod
    def update_champ_select_state(cls, bench_names, my_name, team_names):
        prev = cls._last_aram_champ_select_state
        cls._last_aram_champ_select_state = {
            "bench": bench_names or [],
            "me": my_name,
            "team": team_names or [],
        }
        # ARAM-005: champ select ticks arrive repeatedly with the same
        # bench/me/team. Re-applying an unchanged snapshot reconfigured every
        # grid cell and re-bound every badge, so skip it. Newly opened windows
        # and rebuilt grids apply the cached state themselves.
        if isinstance(prev, dict) and cls._champ_select_snapshot(
            prev.get("bench"), prev.get("me"), prev.get("team")
        ) == cls._champ_select_snapshot(bench_names, my_name, team_names):
            return
        if cls._instance is not None and cls._instance.winfo_exists():
            try:
                cls._instance._apply_live_champ_select_state()
            except Exception as exc:
                Logger.debug("AramListWindow", "Failed applying live champ select state", exc=exc)

    @classmethod
    def clear_champ_select_state(cls):
        # Already cleared (e.g. repeated non-ARAM lobby ticks): nothing to undo.
        if cls._last_aram_champ_select_state is None:
            return
        cls._last_aram_champ_select_state = None
        if cls._instance is not None and cls._instance.winfo_exists():
            try:
                cls._instance._clear_live_champ_select_state()
            except Exception as exc:
                Logger.debug("AramListWindow", "Failed clearing live champ select state", exc=exc)

    def _setup_dragging(self):
        self._drag_data = {"x": 0, "y": 0}
        self.header.bind("<ButtonPress-1>", self._on_drag_start)
        self.header.bind("<B1-Motion>", self._on_drag_motion)
        for child in self.header.winfo_children():
            # Don't steal clicks from buttons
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
            icons_per_row = max(4, (w - 48) // CELL_PITCH)
            self.grid_widget.set_icons_per_row(icons_per_row)

    def _apply_geometry(self, drawer_w, drawer_h, target_x, target_y):
        try:
            if self.winfo_exists():
                self.geometry(f"{drawer_w}x{drawer_h}+{target_x}+{target_y}")
        except Exception as exc:
            Logger.debug("AramListWindow", "_apply_geometry suppressed an error", exc=exc)

    def _set_initial_geometry(self):
        w, h = 800, 480
        rect = _get_league_client_rect()
        if rect:
            cx, cy, cw, ch = rect
            x = cx + (cw - w) // 2
            y = cy + (ch - h) // 2
        else:
            try:
                mw = self.master.winfo_width()
                mh = self.master.winfo_height()
                mx = self.master.winfo_rootx()
                my = self.master.winfo_rooty()
                x = mx + (mw - w) // 2
                y = my + (mh - h) // 2
            except Exception:
                x, y = 200, 150

        try:
            from ui.components.window_place import clamp_rect, work_area_for
            x, y = clamp_rect(x, y, w, h, work_area_for(self.master.winfo_toplevel()))
        except Exception as exc:
            Logger.debug("AramListWindow", "screen clamp failed", exc=exc)
        self._apply_geometry(w, h, x, y)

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
        AramListWindow._instance = None
        super().destroy()

    @classmethod
    def open_window(cls, master, config, assets):
        if cls._instance is not None and cls._instance.winfo_exists():
            cls._instance.lift()
            cls._instance.focus_force()
        else:
            cls._instance = cls(master, config, assets)
        return cls._instance
