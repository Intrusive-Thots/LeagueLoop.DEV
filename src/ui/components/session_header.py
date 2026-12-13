import tkinter as tk
import customtkinter as ctk  # type: ignore

from ui.components.factory import get_color, get_font, get_radius, make_button, make_divider  # type: ignore
from ui.ui_shared import CTkTooltip  # type: ignore
from ui.components.hotkey_label import format_hotkey  # type: ignore
from utils.logger import Logger

CARD_PAD = 10

class SessionHeader(ctk.CTkFrame):
    """Component for displaying the current session status, queue mode, and queue timers."""
    
    def __init__(self, master, config, on_mode_change, on_power_click, initial_mode="ARAM", **kwargs):
        super().__init__(
            master,
            height=64,
            fg_color=get_color("colors.background.card", "#0F1923"),
            corner_radius=get_radius("md"),
            border_width=1,
            border_color="#1A2332",
            **kwargs
        )
        self.pack_propagate(False)
        self.config = config
        self.on_mode_change = on_mode_change
        self.on_power_click = on_power_click
        
        self._setup_ui(initial_mode)
        
    def _setup_ui(self, initial_mode):
        self.inner_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.inner_frame.pack(fill="both", expand=True)
        
        self.inner_frame.grid_columnconfigure(0, weight=3)
        self.inner_frame.grid_columnconfigure(1, weight=1)

        # Queue Mode Label
        self.queue_label = ctk.CTkLabel(
            self.inner_frame,
            text=initial_mode,
            font=get_font("body", "bold"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
            anchor="w",
            cursor="hand2"
        )
        # A drawn gold chevron right of the mode name says "this opens a
        # menu" (#61); it is part of the label, so clicking either opens it.
        try:
            from ui.components.glyphs import ctk_glyph
            self.queue_label.configure(
                image=ctk_glyph("chev_down", get_color("colors.accent.gold", "#C8AA6E"), 12),
                compound="right",
            )
        except Exception as exc:
            Logger.debug("SessionHeader", "mode chevron unavailable", exc=exc)
        self.queue_label.grid(row=0, column=0, padx=(CARD_PAD, 2), pady=(CARD_PAD, 2), sticky="w")
        self.queue_label.bind("<Button-1>", self._show_mode_menu)

        # Power Status Button
        # Initial state is Active
        self.btn_power_status = make_button(
            self.inner_frame, 
            text="Auto on",
            style="ghost",
            font=get_font("body", "bold"),
            text_color=get_color("colors.accent.primary"),
            width=100,
            height=24,
            command=self.on_power_click
        )
        style_power_button(self.btn_power_status, True)
        self.btn_power_status.grid(row=0, column=1, padx=(2, CARD_PAD), pady=(CARD_PAD, 2), sticky="e")
        
        hk_auto = format_hotkey(self.config.get("hotkey_toggle_automation", "ctrl+shift+a"))
        CTkTooltip(self.btn_power_status, f"Pause or resume all automations ({hk_auto})")

        # Time Label
        self.time_label = ctk.CTkLabel(
            self.inner_frame,
            # Honest first frame: nothing is known about the client yet, so do
            # not claim an idle queue. LCU callbacks replace this on connect.
            text="Client not running",
            font=get_font("caption"),
            text_color="#A0A7B4",
            anchor="w"
        )
        self.time_label.grid(row=1, column=0, padx=(CARD_PAD, 2), pady=(0, CARD_PAD), sticky="w")

        # Estimate / Status Label
        self.estimate_label = ctk.CTkLabel(
            self.inner_frame,
            text="○ Offline",
            font=get_font("caption"),
            text_color="#8A93A0",
            anchor="e"
        )
        self.estimate_label.grid(row=1, column=1, padx=(2, CARD_PAD), pady=(0, CARD_PAD), sticky="e")

        # Bottom Progress Bar
        make_divider(self, side="top")

        self.progress_bar = ctk.CTkProgressBar(
            self,
            height=3,
            corner_radius=0,
            progress_color=get_color("colors.accent.gold", "#C8AA6E")
        )
        self.progress_bar.set(0)
        self.progress_bar.pack(fill="x", side="bottom")

    def update_available_modes(self, categorized_groups=None):
        """Update the available mode groups for the menu, restricted to ARAM."""
        self._mode_groups = [("ARAM", ["ARAM", "ARAM Mayhem"])]

    def _mode_menu_items(self):
        """Flat list of selectable modes (one group today: ARAM)."""
        groups = getattr(self, "_mode_groups", None) or [("ARAM", ["ARAM", "ARAM Mayhem"])]
        return [mode for _name, modes in groups for mode in modes]

    def _show_mode_menu(self, event=None):
        # Styled like the friend-list menu (#60): card surface, quiet hover,
        # 1px edge, app body size. No fake "── ARAM ──" header row (it only
        # repeated the first item and rendered grey, not gold); the current
        # mode carries a drawn gold check instead, so the menu says which
        # mode is selected.
        menu = tk.Menu(
            self, tearoff=0,
            bg="#1E2832", fg=get_color("colors.text.primary", "#F0E6D2"),
            activebackground="#2A3644",
            activeforeground=get_color("colors.text.primary", "#F0E6D2"),
            relief="solid", borderwidth=1, activeborderwidth=0,
            font=("Inter", -12),
        )
        current = self.queue_label.cget("text")
        try:
            from PIL import Image, ImageTk
            from ui.components.glyphs import glyph_image
            check = glyph_image("check", get_color("colors.accent.gold", "#C8AA6E"), 12)
            menu._ll_check = ImageTk.PhotoImage(check, master=menu)
            # Same-size blank keeps unchecked labels aligned with the checked one.
            menu._ll_blank = ImageTk.PhotoImage(Image.new("RGBA", check.size, (0, 0, 0, 0)), master=menu)
        except Exception as exc:
            Logger.debug("SessionHeader", "mode menu glyph unavailable", exc=exc)
            menu._ll_check = menu._ll_blank = None
        for mode in self._mode_menu_items():
            img = menu._ll_check if mode == current else menu._ll_blank
            kw = {"image": img, "compound": "left"} if img is not None else {}
            menu.add_command(label="  " + mode, command=lambda m=mode: self.on_mode_change(m), **kw)
        menu._ll_current = current

        # Open under the mode label rather than wherever the pointer landed.
        try:
            x = self.queue_label.winfo_rootx()
            y = self.queue_label.winfo_rooty() + self.queue_label.winfo_height() + 2
        except Exception:
            x, y = getattr(event, "x_root", 0), getattr(event, "y_root", 0)
        self._mode_menu = menu
        menu.tk_popup(x, y)

    def update_power_state(self, is_active: bool):
        style_power_button(self.btn_power_status, is_active)

    def set_queue_mode(self, text: str):
        self.queue_label.configure(text=text)

    def set_time_text(self, text: str):
        self.time_label.configure(text=text)

    def set_estimate_text(self, text: str, color: str = None):
        self.estimate_label.configure(text=text)
        if color:
            self.estimate_label.configure(text_color=color)

    def set_progress(self, value: float):
        self.progress_bar.set(value)


def style_power_button(btn, active: bool):
    """Automation master state (#18): a bolt + "Auto on" / "Auto paused".

    It used to read "▶ Active", which looked like client connection status.
    """
    try:
        from ui.components.glyphs import set_icon
        color = "#C8AA6E" if active else "#8A93A0"
        btn.configure(text=" Auto on" if active else " Auto paused", text_color=color)
        set_icon(btn, "bolt", color, 13)
    except Exception:
        btn.configure(text="Auto on" if active else "Auto paused")
