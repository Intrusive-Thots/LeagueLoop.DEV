"""
Automation Editor — Popup window for editing automation parameters.
Opens as a Toplevel dialog with dark theme styling, matching the app's aesthetic.
"""
from ui.components.glyphs import ctk_glyph
import customtkinter as ctk  # type: ignore
from ui.components.scroll_autohide import autohide_scrollbar

from ui.components.factory import get_color, get_font  # type: ignore
from ui.components.lol_toggle import LolToggle, bind_toggle_label, surface_color  # type: ignore
from core.constants import SPACING_SM, SPACING_MD  # type: ignore
from utils.logger import Logger

# Gold window frame width; header sits inside it (#56).
FRAME_W = 1


def _wrapped_lines(text, measure, width):
    """Line count of greedy word wrap of *text* at *width* px (Tk-style)."""
    lines, cur = 1, ""
    for word in text.split():
        trial = f"{cur} {word}" if cur else word
        if cur and measure(trial) > width:
            lines, cur = lines + 1, word
        else:
            cur = trial
    return lines


# Editor width; height fits the content up to EDITOR_MAX_H, then the body
# scrolls (#66). EDITOR_MIN_H keeps a one-row editor from looking like a toast.
EDITOR_W = 380
EDITOR_MAX_H = 480
EDITOR_MIN_H = 220

# Caption wrap inside the 380px dialog's 12px-padded cards (body − scrollbar − padding).
FORM_WRAP = 300


class _EntryValue:
    """Read-only ``get()`` view of a CTkEntry, standing in for a StringVar.

    Lets an entry keep its placeholder (which CustomTkinter drops for entries bound
    to a textvariable) while the save path still calls ``.get()``.
    """

    def __init__(self, entry):
        self._entry = entry

    def get(self) -> str:
        return self._entry.get()


class AutomationEditor(ctk.CTkToplevel):
    """Modal popup for editing automation-specific parameters."""

    def __init__(self, master, automation_key: str, config, assets=None, **kwargs):
        super().__init__(master, **kwargs)
        self.config = config
        self.assets = assets
        self._automation_key = automation_key
        self._result = None  # Will be set on save

        # ── Window Setup ──
        self.title(f"Edit: {self._get_display_name()}")
        try:
            self.overrideredirect(True)
        except Exception as exc:
            Logger.debug("AutomationEditor", "__init__ suppressed an error", exc=exc)
        # No OS titlebar to recolor. CTkToplevel.resizable() on Windows still
        # schedules a caption-color pass that withdraws the window; a withdrawn
        # Save button then reports a 1px box at the origin, so the fitted
        # editor looks like it has a ~475px empty gap under the footer.
        self._deactivate_windows_window_header_manipulation = True
        self._editor_h = EDITOR_MAX_H
        self.geometry(f"{EDITOR_W}x{EDITOR_MAX_H}")
        self.resizable(False, False)
        self.configure(fg_color=get_color("colors.accent.gold", "#C8AA6E"))
        
        try:
            self.attributes("-topmost", True)
        except Exception as exc:
            Logger.debug("AutomationEditor", "__init__ suppressed an error", exc=exc)

        # Center on parent and bring to front
        self.transient(master.winfo_toplevel())
        self.grab_set()
        try:
            self.lift()
        except Exception as exc:
            Logger.debug("AutomationEditor", "__init__ suppressed an error", exc=exc)
        try:
            self.focus_force()
        except Exception as exc:
            Logger.debug("AutomationEditor", "__init__ suppressed an error", exc=exc)
        self.after(10, self._center_on_parent)

        self._build_ui()
        # #79: a borderless modal with a grab had no keyboard way out; Escape
        # is Cancel (discard), like the header close button.
        self.bind("<Escape>", lambda _e: (self._on_cancel(), "break")[1])

    def _center_on_parent(self):
        """Center the popup over the main window and enforce topmost z-order."""
        try:
            parent = self.master.winfo_toplevel()
            from ui.components.window_place import centre_on
            centre_on(self, parent, EDITOR_W, self._editor_h)
            try:
                self.attributes("-topmost", True)
            except Exception as exc:
                Logger.debug("AutomationEditor", "_center_on_parent suppressed an error", exc=exc)
            try:
                self.lift()
            except Exception as exc:
                Logger.debug("AutomationEditor", "_center_on_parent suppressed an error", exc=exc)
            try:
                self.focus_force()
            except Exception as exc:
                Logger.debug("AutomationEditor", "_center_on_parent suppressed an error", exc=exc)
        except Exception as exc:
            Logger.debug("AutomationEditor", "_center_on_parent suppressed an error", exc=exc)

    def _setup_drag(self, widget):
        """Allow window dragging via the header bar."""
        self._drag_x = 0
        self._drag_y = 0

        def _on_start(e):
            self._drag_x = e.x
            self._drag_y = e.y

        def _on_motion(e):
            dx = e.x - self._drag_x
            dy = e.y - self._drag_y
            new_x = self.winfo_x() + dx
            new_y = self.winfo_y() + dy
            self.geometry(f"+{new_x}+{new_y}")

        widget.bind("<ButtonPress-1>", _on_start)
        widget.bind("<B1-Motion>", _on_motion)

    def _get_display_name(self):
        names = {
            "auto_accept": "Auto Accept",
            "priority_picker": "ARAM Picker",
            "auto_join": "Friend Auto-Join",
            "auto_honor": "Auto Honor",
            "skip_stats": "Skip Stats",
            "auto_save_replays": "Auto Replays",
            "auto_runes": "Auto Runes",
            "auto_skin": "Auto Select Skin",
            "auto_add_played": "ARAM Auto-Add Played",
            "auto_ban": "Auto-Ban",
        }
        return names.get(self._automation_key, self._automation_key)

    def _build_ui(self):
        # Outer Gold Border Frame
        self.outer_frame = ctk.CTkFrame(
            self,
            fg_color=get_color("colors.background.app", "#0A1428"),
            border_width=FRAME_W,
            border_color=get_color("colors.accent.gold", "#C8AA6E"),
            corner_radius=0
        )
        self.outer_frame.pack(fill="both", expand=True)

        # ── Header ──
        header = ctk.CTkFrame(self.outer_frame, fg_color=get_color("colors.background.card", "#1E2328"), height=46, corner_radius=0)
        # Inset by the frame width so the header doesn't paint over the gold
        # top edge: the frame reads as one rectangle, like the list windows (#56).
        header.pack(fill="x", padx=FRAME_W, pady=(FRAME_W, 0))
        self.header = header
        header.pack_propagate(False)

        ctk.CTkLabel(
            header, text=f"  {self._get_display_name()}",
            image=ctk_glyph("gear", get_color("colors.accent.gold", "#C8AA6E"), 16), compound="left",
            font=get_font("title"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
            anchor="w"
        ).pack(side="left", padx=SPACING_MD, pady=SPACING_SM)

        # Close button
        ctk.CTkButton(
            header, text="", image=ctk_glyph("close", get_color("colors.text.muted"), 14), width=28, height=28,
            corner_radius=14, font=get_font("body"),
            fg_color="transparent",
            text_color=get_color("colors.text.muted"),
            hover_color=get_color("colors.state.hover"),
            command=self._on_cancel, cursor="hand2"
        ).pack(side="right", padx=SPACING_SM)

        self._setup_drag(header)

        # Footer is packed before the expanding body. On Windows a borderless
        # toplevel stays at its default size until geometry is applied, and an
        # expand-first body then consumes that size and unmaps the footer.
        footer = ctk.CTkFrame(self.outer_frame, fg_color="transparent", height=50)
        footer.pack(fill="x", side="bottom", padx=SPACING_MD, pady=(0, SPACING_MD))

        ctk.CTkButton(
            footer, text="Cancel", width=100, height=34,
            font=get_font("body", "bold"),
            fg_color=get_color("colors.background.card", "#1E2328"),
            text_color=get_color("colors.text.primary"),
            hover_color=get_color("colors.state.hover"),
            border_width=1,
            border_color=get_color("colors.border.subtle", "#3A4654"),
            command=self._on_cancel,
            cursor="hand2",
        ).pack(side="right", padx=(SPACING_SM, 0))

        ctk.CTkButton(
            footer, text="Save", width=100, height=34,
            font=get_font("body", "bold"),
            fg_color=get_color("colors.accent.gold", "#C8AA6E"),
            text_color="#0A1428",
            hover_color="#A88B4A",
            border_width=1,
            border_color="#E0C98A",
            command=self._on_save,
            cursor="hand2",
        ).pack(side="right")

        # ── Body ──
        # corner_radius=0: CTkScrollableFrame insets its canvas by
        # corner_radius + border_width on the left and top. On a transparent
        # body that inset is invisible but pushed the cards ~5px inside the
        # 12px edge the header title and Save/Cancel share, so Cancel
        # overhung the cards (#80). With no radius the cards sit on that edge.
        self.body = ctk.CTkScrollableFrame(
            self.outer_frame, fg_color="transparent", corner_radius=0,
            scrollbar_button_color=get_color("colors.text.disabled"),
            scrollbar_button_hover_color=get_color("colors.text.muted"),
        )
        autohide_scrollbar(self.body)
        self.body.pack(fill="both", expand=True, padx=SPACING_MD, pady=SPACING_MD)

        # Common setting card: show this automation's quick icon on the Play tab
        self._build_common_show_icon()

        # Build form fields based on automation type
        builder = getattr(self, f"_build_{self._automation_key}", None)
        if builder:
            # Type-specific fields sit in the same card treatment as the
            # show-icon row above, so the dialog reads as two matching
            # sections instead of one card + loose fields (#44).
            form_card = ctk.CTkFrame(
                self.body,
                fg_color=get_color("colors.background.card", "#192230"),
                corner_radius=8,
                border_width=1,
                border_color="#1E2838",
            )
            form_card.pack(fill="x")
            self.form = ctk.CTkFrame(form_card, fg_color="transparent")
            self.form.pack(fill="x", padx=12, pady=12)
            builder()
        else:
            ctk.CTkLabel(
                self.body, text="No additional parameters for this automation.",
                font=get_font("body"),
                text_color=get_color("colors.text.muted")
            ).pack(pady=SPACING_MD)

        self._balance_captions()
        self._fit_to_content()
        # Fonts and the scrollable frame report their real height only once
        # the toplevel is mapped. Windows in particular returns the stretched
        # canvas height from winfo_reqheight until then, which left the
        # editor at the old 480px with the footer not at the bottom.
        self.bind("<Map>", self._fit_on_map, add="+")

    def _fit_on_map(self, _event=None):
        """One more fit after the window is on screen and sizes are real."""
        if getattr(self, "_fitted_on_map", False):
            return
        self._fitted_on_map = True
        self._fit_to_content()

    def _fit_to_content(self):
        """Size the editor to its form instead of a fixed 380x480 (#66).

        Short forms (Skip Stats, Auto Accept) left 70-150px of empty card
        above Save/Cancel. The body's canvas is set to the content height and
        the window follows it; past EDITOR_MAX_H the body keeps the overflow
        and scrolls, so the footer is never squeezed out.

        The canvas is collapsed before measuring. The editor opens at
        EDITOR_MAX_H with the body packed to expand, and on Windows
        ``winfo_reqheight`` of that already-stretched inner frame reports the
        stretched height, so the window never shrinks and Save sits under a
        tall empty region.
        """
        try:
            ws = self._get_window_scaling() or 1.0
            bs = self.body._get_widget_scaling() or 1.0
            self.body.configure(height=1)
            self.update_idletasks()
            content = max(1, round(self.body.winfo_reqheight() / bs))
            self.body.configure(height=content)
            self.update_idletasks()
            need = round(self.outer_frame.winfo_reqheight() / ws)
            if need > EDITOR_MAX_H:
                self.body.configure(height=max(1, content - (need - EDITOR_MAX_H)))
                self.update_idletasks()
                need = round(self.outer_frame.winfo_reqheight() / ws)
            self._editor_h = max(EDITOR_MIN_H, min(EDITOR_MAX_H, need))
            self.geometry(f"{EDITOR_W}x{self._editor_h}")
        except Exception as exc:
            Logger.debug("AutomationEditor", "_fit_to_content kept the default size", exc=exc)

    def _balance_captions(self):
        """Even out two-line captions so none ends on a one-word orphan.

        Captions wrap at FORM_WRAP; a sentence just over that width left
        "pop." / "on main page" dangling. Re-wrap single-paragraph captions
        at the balanced width the Settings rows use (#41/#44).
        """
        try:
            import tkinter.font as tkfont
            from ui.components.settings_row import SettingsToggleRow
        except Exception:
            return
        stack = list(self.body.winfo_children())
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            if not isinstance(w, ctk.CTkLabel):
                continue
            try:
                if int(w.cget("wraplength")) != FORM_WRAP:
                    continue
                text = w.cget("text") or ""
                if "\n" in text:
                    continue
                scale = w._get_widget_scaling()
                font = tkfont.Font(root=self, font=w._label.cget("font"))
                avail = int(FORM_WRAP * scale)
                wrap = SettingsToggleRow.balanced_wrap(font.measure(text), avail)
                if not wrap:
                    continue
                # Grow from the even split until greedy wrapping needs no more
                # lines than the full width does (never adds a line).
                target = _wrapped_lines(text, font.measure, avail)
                # 8px margin: Tk's own line breaking runs a few px tighter than
                # Font.measure, so a "just fits" width still spilled a word.
                while wrap < avail and _wrapped_lines(text, font.measure, wrap - 8) > target:
                    wrap += 4
                w.configure(wraplength=int(min(wrap, avail) / scale))
            except Exception as exc:
                Logger.debug("AutomationEditor", "_balance_captions skipped a label", exc=exc)

    # ── Builders for Automation Settings ──

    def _build_auto_accept(self):
        """Auto Accept settings form."""
        ctk.CTkLabel(
            self.form, text="Accept Delay",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 4))

        val = float(self.config.get("accept_delay", 2.0))
        self._delay_var = ctk.DoubleVar(value=val)
        
        self.lbl_delay = ctk.CTkLabel(
            self.form, text=f"{val:.1f}s",
            font=get_font("title", "bold"), text_color=get_color("colors.accent.gold", "#C8AA6E")
        )
        self.lbl_delay.pack(anchor="w", pady=(0, 8))

        def _update_delay_label(v):
            self.lbl_delay.configure(text=f"{round(v, 1):.1f}s")

        slider = ctk.CTkSlider(
            self.form, from_=0.0, to=8.0, number_of_steps=16,
            variable=self._delay_var, command=_update_delay_label,
            button_color=get_color("colors.accent.gold", "#C8AA6E")
        )
        slider.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            self.form,
            text="Adds a natural human-like delay before accepting the match pop.",
            font=get_font("caption"), text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP, justify="left"
        ).pack(anchor="w")

    def _build_auto_join(self):
        """Friend Auto-Join settings form."""
        self._vip_only_var = ctk.BooleanVar(value=bool(self.config.get("vip_invites_only", False)))
        
        self._toggle_row(self.form, "VIP Invites Only", self._vip_only_var).pack(
            fill="x", pady=(0, 12)
        )

        ctk.CTkLabel(
            self.form, text="VIP Invite List",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 4))

        # No textvariable: CustomTkinter never draws placeholder_text on an entry
        # bound to one, so the example hint would never show (#57). The saved list
        # is inserted directly and read back through _EntryValue on save; get()
        # returns "" while the placeholder is showing.
        entry = ctk.CTkEntry(
            self.form,
            placeholder_text="e.g. Faker, Doublelift...",
            placeholder_text_color=get_color("colors.text.muted"),
            font=get_font("body"),
            fg_color=get_color("colors.background.card"),
            text_color=get_color("colors.text.primary"),
            border_color=get_color("colors.border.subtle")
        )
        saved_vips = str(self.config.get("vip_invite_list", "") or "")
        if saved_vips:
            entry.insert(0, saved_vips)
        self._vip_list_entry = entry
        self._vip_list_var = _EntryValue(entry)
        entry.pack(fill="x", pady=(0, 16))

        ctk.CTkLabel(
            self.form,
            text="With VIP Invites Only on, Auto-Join only accepts invites from these summoners. Separate names with commas.",
            font=get_font("caption"), text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP, justify="left"
        ).pack(anchor="w")

    def _build_auto_honor(self):
        """Auto Honor settings form."""
        ctk.CTkLabel(
            self.form, text="Honor Priority Strategy",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 8))

        self._honor_var = ctk.StringVar(value=self.config.get("honor_strategy", "friends"))

        options = [
            ("friends", "Honor Friends First", "Prioritize party members & friends in your lobby"),
            ("kda", "Best KDA Teammate", "Honor the teammate with highest KDA performance"),
            ("random", "Random Teammate", "Randomly honor a non-premade teammate")
        ]

        for val, label, desc in options:
            rb = ctk.CTkRadioButton(
                self.form, text=label, value=val,
                variable=self._honor_var,
                font=get_font("body", "bold"),
                fg_color=get_color("colors.accent.gold", "#C8AA6E")
            )
            rb.pack(anchor="w", pady=(4, 0))
            ctk.CTkLabel(
                self.form, text=desc,
                font=get_font("caption"), text_color=get_color("colors.text.muted")
            ).pack(anchor="w", padx=(24, 0), pady=(0, 8))

    def _build_skip_stats(self):
        """Skip Stats settings form."""
        ctk.CTkLabel(
            self.form, text="Post-Match Screen Behavior",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            self.form,
            text="Automatically skips the post-match stats screen, clicks Play Again, and restarts matchmaking in a continuous loop without requiring manual client interaction.",
            font=get_font("caption"), text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP, justify="left"
        ).pack(anchor="w")

    def _build_auto_save_replays(self):
        """Auto Replays settings form."""
        ctk.CTkLabel(
            self.form, text="Post-Match Replay Behavior",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 8))

        ctk.CTkLabel(
            self.form,
            text="Automatically requests and downloads the match replay (.rofl) through the League Client as if clicking the download button after the match.\n\nFully compatible with Skip Stats — the replay download is dispatched and saved in the background even if the stats screen is skipped immediately.",
            font=get_font("caption"), text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP, justify="left"
        ).pack(anchor="w")

    def _build_auto_runes(self):
        """Auto Runes settings form."""
        ctk.CTkLabel(
            self.form, text="Rune Automation Mode",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 8))

        self._runes_mode_var = ctk.StringVar(value=self.config.get("runes_mode", "highest_winrate"))

        modes = [
            ("highest_winrate", "Highest Winrate Runes", "Automatically applies top winrate runes from OP.GG/Meraki"),
            ("highest_pickrate", "Most Popular Runes", "Applies the most frequently picked rune page")
        ]

        for val, label, desc in modes:
            rb = ctk.CTkRadioButton(
                self.form, text=label, value=val,
                variable=self._runes_mode_var,
                font=get_font("body", "bold"),
                fg_color=get_color("colors.accent.gold", "#C8AA6E")
            )
            rb.pack(anchor="w", pady=(4, 0))
            ctk.CTkLabel(
                self.form, text=desc,
                font=get_font("caption"), text_color=get_color("colors.text.muted")
            ).pack(anchor="w", padx=(24, 0), pady=(0, 8))

    def _build_auto_add_played(self):
        """Auto-Add Played Champions settings form."""
        ctk.CTkLabel(
            self.form, text="ARAM List Auto-Add Position",
            font=get_font("body", "bold"), text_color=get_color("colors.text.primary")
        ).pack(anchor="w", pady=(0, 8))

        self._add_pos_var = ctk.StringVar(value=self.config.get("auto_add_position", "bottom"))

        positions = [
            ("bottom", "Add to Bottom (Low Priority)", "New played champions appended to end of ARAM List"),
            ("top", "Add to Top (High Priority)", "New played champions inserted at start of ARAM List")
        ]

        for val, label, desc in positions:
            rb = ctk.CTkRadioButton(
                self.form, text=label, value=val,
                variable=self._add_pos_var,
                font=get_font("body", "bold"),
                fg_color=get_color("colors.accent.gold", "#C8AA6E")
            )
            rb.pack(anchor="w", pady=(4, 0))
            ctk.CTkLabel(
                self.form, text=desc,
                font=get_font("caption"), text_color=get_color("colors.text.muted")
            ).pack(anchor="w", padx=(24, 0), pady=(0, 8))

    def _build_auto_ban(self):
        """Auto-Ban: open full icon-grid editor (same UX as ARAM list)."""
        ctk.CTkLabel(
            self.form,
            text="Ban list is managed in the full champion editor "
                 "(icons + search), just like the ARAM Priority List.",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP,
            justify="left",
        ).pack(anchor="w", pady=(0, 12))

        ban_list = self.config.get("auto_ban_list", None)
        if not isinstance(ban_list, list):
            ban_list = [
                (self.config.get(f"auto_ban_{i}", "") or "").strip()
                for i in range(1, 4)
                if (self.config.get(f"auto_ban_{i}", "") or "").strip()
            ]
        count = len(ban_list) if isinstance(ban_list, list) else 0

        ctk.CTkLabel(
            self.form,
            text=f"Current ban list: {count} champion{'s' if count != 1 else ''}",
            font=get_font("body", "bold"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
        ).pack(anchor="w", pady=(0, 12))

        ctk.CTkButton(
            self.form,
            text="Open Ban List Editor",
            height=36,
            font=get_font("body", "bold"),
            fg_color=get_color("colors.accent.gold", "#C8AA6E"),
            hover_color="#A88B4A",
            text_color="#0A1428",
            border_width=1,
            border_color="#E0C98A",
            command=self._open_ban_list_editor,
            cursor="hand2",
        ).pack(fill="x", pady=(0, 12))

        self._respect_hovers_var = ctk.BooleanVar(
            value=bool(self.config.get("auto_ban_respect_hovers", True))
        )
        self._toggle_row(
            self.form, "Respect Teammate Hovers", self._respect_hovers_var
        ).pack(fill="x", pady=(8, 0))
        ctk.CTkLabel(
            self.form,
            text="Will not ban a champion if a teammate has hovered/selected it.",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP,
            justify="left",
        ).pack(anchor="w", pady=(2, 0))

    def _open_ban_list_editor(self):
        """Launch the full Ban List window from this settings dialog."""
        try:
            from ui.components.ban_list_window import BanListWindow
            root = self.master.winfo_toplevel() if self.master else self
            BanListWindow.open_window(root, self.config, self.assets)
        except Exception as exc:
            Logger.debug("AutomationEditor", "_open_ban_list_editor suppressed an error", exc=exc)

    def _toggle_row(self, parent, text, variable):
        """Label on the left, gold switch on the right (#55).

        Every on/off row in the editor reads the same way as the Settings
        rows: the setting's name first, its switch at the right edge. Clicking
        the label flips the switch too, like a native switch's own text.
        """
        row = ctk.CTkFrame(parent, fg_color="transparent")
        # The sidebar's own 32x16 LolToggle, not CTkSwitch (thin track and an
        # oversized grey knob): the same setting looks the same in the editor
        # as on the Auto tab (#67).
        sw = LolToggle(row, variable=variable, bg_color=surface_color(parent))
        sw.pack(side="right")
        lbl = ctk.CTkLabel(
            row, text=text,
            font=get_font("body", "bold"),
            text_color=get_color("colors.text.primary"),
            anchor="w",
            cursor="hand2",
        )
        lbl.pack(side="left", fill="x", expand=True)
        bind_toggle_label(lbl, sw.toggle)
        row.switch = sw
        row.label = lbl
        return row

    def _build_common_show_icon(self):
        """Show/hide this automation's quick on/off icon under Find Match (Play tab)."""
        card = ctk.CTkFrame(
            self.body,
            fg_color=get_color("colors.background.card", "#192230"),
            corner_radius=8,
            border_width=1,
            border_color="#1E2838"
        )
        card.pack(fill="x", pady=(0, SPACING_MD))

        inner = ctk.CTkFrame(card, fg_color="transparent")
        inner.pack(fill="x", padx=12, pady=8)

        config_key = f"show_icon_{self._automation_key}"
        val = bool(self.config.get(config_key, True))
        self._show_icon_var = ctk.BooleanVar(value=val)

        self._toggle_row(inner, "Show on Play Tab", self._show_icon_var).pack(fill="x")

        sub = ctk.CTkLabel(
            card, text="Adds a quick on/off icon under Find Match.",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
            wraplength=FORM_WRAP, justify="left",
        )
        sub.pack(anchor="w", padx=12, pady=(0, 8))

    # ── Save / Cancel ──

    def _on_save(self):
        """Save parameters back to config."""
        key = self._automation_key

        if hasattr(self, "_show_icon_var"):
            self.config.set(f"show_icon_{key}", self._show_icon_var.get())

        if key == "auto_accept":
            if hasattr(self, "_delay_var"):
                self.config.set("accept_delay", round(self._delay_var.get(), 1))

        elif key == "auto_honor":
            if hasattr(self, "_honor_var"):
                self.config.set("honor_strategy", self._honor_var.get())

        elif key == "auto_join":
            if hasattr(self, "_vip_only_var"):
                self.config.set("vip_invites_only", self._vip_only_var.get())
            if hasattr(self, "_vip_list_var"):
                self.config.set("vip_invite_list", self._vip_list_var.get().strip())

        elif key == "auto_runes":
            if hasattr(self, "_runes_mode_var"):
                self.config.set("runes_mode", self._runes_mode_var.get())

        elif key == "auto_add_played":
            if hasattr(self, "_add_pos_var"):
                self.config.set("auto_add_position", self._add_pos_var.get())

        elif key == "auto_ban":
            if hasattr(self, "_respect_hovers_var"):
                self.config.set("auto_ban_respect_hovers", self._respect_hovers_var.get())

        # Notify parent sidebar if active
        if self.master and hasattr(self.master, "_update_all_quick_icons"):
            try:
                self.master._update_all_quick_icons()
            except Exception as exc:
                Logger.debug("AutomationEditor", "_on_save suppressed an error", exc=exc)

        # Show toast
        try:
            from ui.components.toast import ToastManager
            ToastManager.get_instance().show(
                f"{self._get_display_name()} settings saved",
                theme="success", icon="check"
            )
        except Exception as exc:
            Logger.debug("AutomationEditor", "_on_save suppressed an error", exc=exc)

        self.grab_release()
        self.destroy()

    def _on_cancel(self):
        """Close without saving."""
        self.grab_release()
        self.destroy()
