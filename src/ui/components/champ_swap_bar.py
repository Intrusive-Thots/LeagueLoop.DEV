"""Champion held during champ select, and the menu to swap or trade it.

Sits under the match-type label. Hidden outside champ select, and hidden
entirely when ``champ_select_swap_button`` is off. Clicks go through
``services.champ_select_swaps``, which owns the LCU routes.
"""
from __future__ import annotations

import os
import sys
import threading
import time

import customtkinter as ctk  # type: ignore

from core.config_keys import CHAMP_SELECT_SWAP_BUTTON
from core.constants import SECTION_GAP
from services.champ_select_swaps import (
    SwapTarget,
    build_roster,
    button_caption,
    champion_label,
    execute_swap,
    follow_pending,
    swap_button_visible,
)
from ui.components.factory import get_color, get_font, get_radius
from ui.components.glyphs import ctk_glyph
from ui.components.scroll_autohide import autohide_scrollbar
from ui.ui_shared import CTkTooltip
from utils.logger import Logger

_ICON = (28, 28)
_BENCH_ICON = (36, 36)
_BENCH_TILE = 42
_BENCH_COLUMNS = 5
_MENU_MAX = 320
_CLICK_GAP_S = 0.8
_HOVER = "#1A2332"
_TILE_HOVER = "#243044"
_CHEVRON_COLOR = "#8A93A0"
_HAND = "pointinghand" if sys.platform == "darwin" else "hand2"
_SLOTS = {}
_STATUS_COLOR = {
    "success": "#2ECC71",
    "error": "#FF6B6B",
    "info": "#C8AA6E",
}


class ChampSwapBar(ctk.CTkFrame):
    """Button showing the local player's champion. Opens the swap menu."""

    def __init__(self, master, config, lcu=None, assets=None, before=None, **kwargs):
        super().__init__(
            master,
            fg_color=get_color("colors.background.card", "#0F1923"),
            corner_radius=get_radius("md"),
            border_width=1,
            border_color="#1A2332",
            **kwargs,
        )
        self._config = config
        self._lcu = lcu
        self._assets = assets
        self._before = before
        self._phase = None
        self._session = None
        self._roster = None
        self._signature = None
        self._pending = None
        self._menu = None
        self._menu_body = None
        self._inflight = False
        self._last_click = {}
        self._button_icon = None
        self._outside_bind = None
        self._icons = []

        path = os.environ.get("LEAGUELOOP_TRACE_FILE")
        if path:
            try:
                with open(path, "a", encoding="utf-8") as handle:
                    handle.write("swap-bar init\n")
                    handle.flush()
                    os.fsync(handle.fileno())
            except Exception:
                pass
        self.toggle = ctk.CTkButton(
            self,
            text="No champion yet",
            anchor="w",
            height=36,
            fg_color="transparent",
            hover_color="#1A2332",
            text_color=get_color("colors.text.primary", "#F0E6D2"),
            font=get_font("body", "bold"),
            command=self._toggle_menu,
        )
        self.toggle.pack(fill="x", padx=6, pady=6)
        # Drawn chevron on the right edge, like the other collapsibles (#27).
        # The button's own image slot holds the champion icon.
        self._chevron = ctk.CTkLabel(self.toggle, text="", width=16, height=16, fg_color="transparent")
        self._chevron.place(relx=1.0, rely=0.5, x=-10, anchor="e")
        _ride(self.toggle, self._chevron)
        CTkTooltip(
            self.toggle,
            "Your champion. Click for teammates and the bench — "
            "a bench icon swaps, a teammate icon asks them to trade.",
        )

        self.status = ctk.CTkLabel(
            self,
            text="",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted", "#A0A7B4"),
            anchor="w",
            justify="left",
            wraplength=250,
        )

    def set_phase(self, phase):
        self._phase = phase
        if phase != "ChampSelect":
            self._pending = None
            self._close_menu()
        self.sync_visibility()

    def apply_session(self, session):
        """Live champ-select payload. Safe to call on every session tick."""
        self._session = session if isinstance(session, dict) else None
        self._refresh_from_session()
        self.sync_visibility()

    def park(self):
        """Leave the screen when the user opens another tab. Champ select itself is unchanged."""
        self._close_menu()
        if self.winfo_manager():
            self.pack_forget()

    def sync_visibility(self):
        show = swap_button_visible(self._enabled(), self._phase)
        # Other tabs unpack the match-type card. Don't drop the button onto
        # Settings just because champ select started while that tab was open.
        if show and self._before is not None:
            try:
                show = bool(self._before.winfo_manager())
            except Exception as exc:
                Logger.debug("ChampSwap", "tab visibility check failed", exc=exc)
        mapped = bool(self.winfo_manager())
        if show and not mapped:
            options = {"fill": "x", "pady": (0, SECTION_GAP)}
            if self._before is not None:
                options["before"] = self._before
            try:
                self.pack(**options)
            except Exception as exc:
                Logger.debug("ChampSwap", "pack failed", exc=exc)
                try:
                    self.pack(fill="x", pady=(0, SECTION_GAP))
                except Exception as pack_exc:
                    Logger.debug("ChampSwap", "pack fallback failed", exc=pack_exc)
        elif not show and mapped:
            self._close_menu()
            self.pack_forget()

    def perform(self, target: SwapTarget):
        """Run the click. Blocked targets only explain themselves."""
        if target is None:
            return
        if self._inflight:
            self._announce("Still waiting on the last request.", "info")
            return
        if target.blocked_reason or not target.endpoint:
            self._announce(target.blocked_reason or "That swap isn't available.", "error")
            return
        now = time.time()
        key = (target.kind, target.champion_id, target.trade_id)
        if now - self._last_click.get(key, 0.0) < _CLICK_GAP_S:
            self._announce("Give that a moment.", "info")
            return
        self._last_click[key] = now
        self._inflight = True
        self._announce("Sending…", "info")

        def work():
            result = execute_swap(self._lcu_client(), target)

            def done():
                self._inflight = False
                if not self.winfo_exists():
                    return
                if result.pending is not None:
                    self._pending = result.pending
                self._announce(result.message, "success" if result.ok else "error")

            try:
                self.after(0, done)
            except Exception as exc:
                self._inflight = False
                Logger.debug("ChampSwap", "could not report the result", exc=exc)

        threading.Thread(target=work, name="ChampSwap", daemon=True).start()

    def _enabled(self) -> bool:
        getter = getattr(self._config, "get", None)
        if not callable(getter):
            return True
        try:
            return bool(getter(CHAMP_SELECT_SWAP_BUTTON, True))
        except Exception as exc:
            Logger.debug("ChampSwap", "setting lookup failed", exc=exc)
            return True

    def _lcu_client(self):
        if self._lcu is not None:
            return self._lcu
        return getattr(self.master, "lcu", None)

    def _names(self, champion_id: int) -> str:
        return champion_label(self._assets, champion_id)

    def _refresh_from_session(self):
        roster = build_roster(self._session, self._names)
        if self._pending is not None and self._session is not None:
            message, pending = follow_pending(self._pending, self._session)
            self._pending = pending
            if message:
                self._announce(message, "success" if message.startswith("Trade accepted") else "error")
        signature = roster.signature()
        changed = signature != self._signature
        self._roster = roster
        self._signature = signature
        if changed:
            self._paint_button()
            if self._menu is not None and self._menu.winfo_exists():
                self._fill_menu()

    def _paint_button(self):
        caption = button_caption(self._roster)
        expanded = self._menu is not None and self._menu.winfo_exists()
        icon = None
        late = False
        mine = self._roster.mine if self._roster else None
        champion_id = mine.champion_id if mine is not None else 0
        if champion_id > 0:
            icon = self._load_icon(champion_id)
            if icon is None:
                icon, late = _slot(_ICON), True
        self._button_icon = icon
        try:
            self._chevron.configure(image=ctk_glyph("chev_up" if expanded else "chev_down", _CHEVRON_COLOR, 12))
            if icon is not None:
                self.toggle.configure(text=caption, image=icon)
            else:
                self.toggle.configure(text=caption)
        except Exception as exc:
            Logger.debug("ChampSwap", "button refresh failed", exc=exc)
        if late:
            def ready(img, cid=champion_id):
                mine_now = self._roster.mine if self._roster else None
                if mine_now is not None and mine_now.champion_id == cid:
                    self._button_icon = img
                    self.toggle.configure(image=img)
            self._fill_late(self.toggle, champion_id, _ICON, ready)

    def _toggle_menu(self):
        if self._menu is not None and self._menu.winfo_exists():
            self._close_menu()
            return
        self._open_menu()

    def _open_menu(self):
        # Inside the card, under the champion button. The holder is sized to
        # its rows (capped) so the rest of the sidebar cannot squeeze the list
        # down to a scrollbar, and a short list doesn't leave a blank block.
        holder = ctk.CTkFrame(self, fg_color="transparent", height=_MENU_MAX)
        holder.pack_propagate(False)
        if self.status.winfo_manager():
            holder.pack(fill="x", padx=2, pady=(0, 4), before=self.status)
        else:
            holder.pack(fill="x", padx=2, pady=(0, 6))
        menu = ctk.CTkScrollableFrame(holder, fg_color="transparent")
        menu.pack(fill="both", expand=True)
        autohide_scrollbar(menu)
        self._menu = holder
        self._list = menu
        self._fill_menu()
        self._arm_outside_click()
        self._paint_button()

    def _fill_menu(self):
        if self._menu is None or not self._menu.winfo_exists():
            return
        if self._menu_body is not None:
            try:
                self._menu_body.destroy()
            except Exception as exc:
                Logger.debug("ChampSwap", "menu clear failed", exc=exc)
        self._icons = []
        body = ctk.CTkFrame(self._list, fg_color="transparent")
        body.pack(fill="x")
        self._menu_body = body
        roster = self._roster or build_roster(self._session, self._names)
        wrote = False
        if roster.teammates:
            self._section(body, "Team", first=not wrote)
            for target in roster.teammates:
                self._row(body, target)
            wrote = True
        if roster.bench:
            self._section(body, "Bench", first=not wrote)
            self._bench_grid(body, roster.bench)
            wrote = True
        if not wrote:
            ctk.CTkLabel(
                body,
                text="No teammates or bench champions yet.",
                font=get_font("caption"),
                text_color=get_color("colors.text.muted", "#A0A7B4"),
                anchor="w",
            ).pack(fill="x", padx=8, pady=8)
        self._fit_menu(body)

    def _fit_menu(self, body):
        """Size the holder to its rows, up to ``_MENU_MAX``; past that it scrolls."""
        try:
            body.update_idletasks()
            want = body.winfo_reqheight() + 16  # scrollable frame insets
            self._menu.configure(height=max(48, min(_MENU_MAX, want)))
        except Exception as exc:
            Logger.debug("ChampSwap", "menu fit failed", exc=exc)

    def _section(self, parent, title: str, first: bool = False):
        ctk.CTkLabel(
            parent,
            text=title,
            height=18,
            font=get_font("caption", "bold"),
            text_color=get_color("colors.accent.gold", "#C8AA6E"),
            anchor="w",
        ).pack(fill="x", padx=8, pady=(0 if first else 12, 4))

    def _bench_grid(self, parent, targets):
        """Bench champions as icons: one click swaps, the name is on hover."""
        grid = ctk.CTkFrame(parent, fg_color="transparent")
        grid.pack(fill="x", padx=6, pady=(0, 4))
        for index, target in enumerate(targets):
            icon = self._load_icon(target.champion_id, _BENCH_ICON)
            if icon is not None:
                self._icons.append(icon)
            # No icon yet: initials on a filled well, never the full name,
            # which pushed two-word names past the tile (#50).
            tile = ctk.CTkButton(
                grid,
                text="" if icon is not None else _initials(target.name),
                image=icon,
                width=_BENCH_TILE,
                height=_BENCH_TILE,
                corner_radius=get_radius("sm"),
                fg_color="transparent" if icon is not None else _HOVER,
                hover_color=_TILE_HOVER if icon is None else _HOVER,
                border_width=1,
                border_color=_HOVER,
                text_color=get_color("colors.text.secondary", "#C9CED6"),
                font=get_font("caption", "bold"),
                command=lambda t=target: self.perform(t),
            )
            tile.grid(row=index // _BENCH_COLUMNS, column=index % _BENCH_COLUMNS, padx=2, pady=2, sticky="w")
            CTkTooltip(tile, target.blocked_reason or _hint(target))
            if icon is None:
                # Name until the download lands, then the icon (#47).
                self._fill_late(tile, target.champion_id, _BENCH_ICON,
                                lambda img, t=tile: t.configure(
                                    image=img, text="", fg_color="transparent", hover_color=_HOVER))

    def _row(self, parent, target: SwapTarget):
        row = ctk.CTkFrame(parent, fg_color="transparent", height=34)
        row.pack(fill="x", padx=2, pady=1)
        row.pack_propagate(False)
        icon = self._load_icon(target.champion_id)
        late = icon is None and target.champion_id > 0
        if icon is not None:
            self._icons.append(icon)
        elif late:
            # Keep the icon column: a reserved slot, filled when it downloads (#47).
            icon = _slot(_ICON)
        muted = bool(target.blocked_reason)
        button_kwargs = {}
        if icon is not None:
            button_kwargs["image"] = icon
        button = ctk.CTkButton(
            row,
            text=target.name,
            anchor="w",
            height=32,
            fg_color="transparent",
            hover_color=_HOVER,
            text_color=(
                get_color("colors.text.muted", "#A0A7B4")
                if muted else get_color("colors.text.primary", "#F0E6D2")
            ),
            font=get_font("caption"),
            command=lambda t=target: self.perform(t),
            **button_kwargs,
        )
        button.pack(side="left", fill="x", expand=True)
        # The action tag sits inside the button so the whole row is one
        # target: one hover fill, one cursor, one click (#49).
        tag = ctk.CTkLabel(
            button,
            text=target.action_label,
            width=64,
            height=24,
            anchor="e",
            fg_color="transparent",
            font=get_font("caption", "bold"),
            text_color=(
                get_color("colors.text.muted", "#8A93A0")
                if muted else get_color("colors.accent.gold", "#C8AA6E")
            ),
        )
        tag.place(relx=1.0, rely=0.5, x=-8, anchor="e")
        _ride(button, tag)
        hint = target.blocked_reason or _hint(target)
        CTkTooltip(button, hint)
        CTkTooltip(tag, hint)
        if late:
            self._fill_late(button, target.champion_id, _ICON, lambda img, b=button: b.configure(image=img))

    def _arm_outside_click(self):
        try:
            top = self.winfo_toplevel()
            self._outside_bind = top.bind("<Button-1>", self._on_root_click, add="+")
        except Exception as exc:
            Logger.debug("ChampSwap", "outside click bind failed", exc=exc)

    def _on_root_click(self, event):
        menu = self._menu
        if menu is None or not menu.winfo_exists():
            return
        widget = getattr(event, "widget", None)
        path = str(widget) if widget is not None else ""
        if path.startswith(str(menu)):
            return
        # The button toggles on release. Closing on this press would reopen it.
        if path.startswith(str(self.toggle)):
            return
        self._close_menu()

    def _close_menu(self):
        bind_id = self._outside_bind
        self._outside_bind = None
        if bind_id is not None:
            try:
                self.winfo_toplevel().unbind("<Button-1>", bind_id)
            except Exception as exc:
                Logger.debug("ChampSwap", "outside click unbind failed", exc=exc)
        menu = self._menu
        self._menu = None
        self._menu_body = None
        if menu is not None:
            try:
                if menu.winfo_exists():
                    menu.destroy()
            except Exception as exc:
                Logger.debug("ChampSwap", "menu destroy failed", exc=exc)
        if self.winfo_exists():
            self._paint_button()

    def _load_icon(self, champion_id: int, size=_ICON):
        getter = getattr(self._assets, "get_icon", None)
        if not callable(getter) or champion_id <= 0:
            return None
        try:
            return getter("champion", champion_id, size=size)
        except Exception as exc:
            Logger.debug("ChampSwap", "icon load failed", exc=exc)
            return None

    def _fill_late(self, widget, champion_id: int, size, apply):
        """Swap in the real icon once ``get_icon_async`` has it. Widget may be gone by then."""
        getter = getattr(self._assets, "get_icon_async", None)
        if not callable(getter) or champion_id <= 0:
            return

        def ready(img):
            try:
                if img is None or not widget.winfo_exists():
                    return
                self._icons.append(img)
                apply(img)
            except Exception as exc:
                Logger.debug("ChampSwap", "late icon failed", exc=exc)

        try:
            getter("champion", champion_id, ready, size=size, widget=widget)
        except Exception as exc:
            Logger.debug("ChampSwap", "icon request failed", exc=exc)

    def _announce(self, message: str, kind: str):
        color = _STATUS_COLOR.get(kind, _STATUS_COLOR["info"])
        try:
            self.status.configure(text=message, text_color=color)
            if message and not self.status.winfo_manager():
                self.status.pack(fill="x", padx=10, pady=(0, 8))
            elif not message and self.status.winfo_manager():
                self.status.pack_forget()
        except Exception as exc:
            Logger.debug("ChampSwap", "status update failed", exc=exc)
        self._toast(message, kind)
        Logger.info("ChampSwap", message, kind=kind)

    def _toast(self, message: str, kind: str):
        if not message or message == "Sending…":
            return
        theme = "success" if kind == "success" else ("error" if kind == "error" else "primary")
        try:
            from ui.components.toast import ToastManager
            ToastManager.get_instance().show(message, theme=theme, duration=3500)
        except Exception as exc:
            Logger.debug("ChampSwap", "toast unavailable", exc=exc)


def _slot(size):
    """Empty icon well, so a row keeps its icon column while the icon downloads.

    The PIL image is cached; the CTkImage is not, since it binds to one Tk root.
    """
    pil = _SLOTS.get(size)
    try:
        if pil is None:
            from PIL import Image, ImageDraw
            scale = 2
            pil = Image.new("RGBA", (size[0] * scale, size[1] * scale), (0, 0, 0, 0))
            ImageDraw.Draw(pil).rounded_rectangle(
                (0, 0, size[0] * scale - 1, size[1] * scale - 1), radius=4 * scale, fill=_HOVER)
            _SLOTS[size] = pil
        image = ctk.CTkImage(light_image=pil, dark_image=pil, size=size)
    except Exception as exc:
        Logger.debug("ChampSwap", "icon slot failed", exc=exc)
        return None
    image.is_slot = True
    return image


def _ride(button, label):
    """Make *label* (placed inside *button*) part of it: shared hover, cursor and click."""
    def lit(on: bool):
        try:
            label.configure(fg_color=_HOVER if on and button.cget("state") == "normal" else "transparent")
        except Exception as exc:
            Logger.debug("ChampSwap", "hover sync failed", exc=exc)

    def enter(_event=None):
        button._on_enter()
        # 5.2.2 does not track this. 6.0 sets it inside _on_enter. The row
        # test and pressed-state restore both read it while the pointer is here.
        button._mouse_inside = True
        lit(True)

    def leave(_event=None):
        button._on_leave()
        button._mouse_inside = False
        lit(False)

    def release(_event=None):
        # 6.0 fires the command from _on_release, and only while the pointer
        # is still inside. 5.2.2 has no _on_release; invoke() is that click.
        handler = getattr(button, "_on_release", None)
        if callable(handler):
            handler()
        else:
            button.invoke()

    try:
        label.configure(cursor=_HAND)
        label.bind("<Enter>", enter)
        label.bind("<Leave>", leave)
        label.bind("<ButtonRelease-1>", release)
        button.bind("<Enter>", lambda _e: lit(True), add="+")
        button.bind("<Leave>", lambda _e: lit(False), add="+")
    except Exception as exc:
        Logger.debug("ChampSwap", "row binding failed", exc=exc)


def _initials(name: str) -> str:
    """Two-letter stand-in for a champion icon: "Tahm Kench" -> "TK", "Kai'Sa" -> "KS",
    "Maokai" -> "Ma". The full name stays in the tile's tooltip."""
    words = [w for w in "".join(c if c.isalnum() else " " for c in name or "").split() if w]
    if not words:
        return "?"
    if len(words) == 1:
        return words[0][:2].capitalize()
    return (words[0][0] + words[1][0]).upper()


def _hint(target: SwapTarget) -> str:
    if target.verb == "swap":
        text = "Swap to {}".format(target.name)
    elif target.verb == "accept":
        text = "Accept their trade for {}".format(target.name)
    elif target.verb == "request":
        text = "Ask for a trade to {}".format(target.name)
    else:
        text = target.name
    if target.detail:
        return "{} — {}".format(target.detail, text)
    return text
