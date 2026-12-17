"""
Sidebar navigation and main layout component.
"""
import customtkinter as ctk  # type: ignore
from ui.components.scroll_autohide import autohide_scrollbar
from ui.components.glyphs import ctk_glyph, set_icon
import os
import threading
import time
from PIL import Image  # type: ignore


from utils.logger import Logger  # type: ignore
from utils.path_utils import get_asset_path  # type: ignore
from ui.components.factory import get_color, get_font, get_radius, make_button, make_card  # type: ignore
from ui.components.hotkey_label import format_hotkey  # type: ignore
from ui.ui_shared import CTkTooltip  # type: ignore
from ui.components.game_tools.arena_tool import ArenaTool  # type: ignore
from ui.components.game_tools.accounts_tool import AccountsTool  # type: ignore
from ui.components.game_tools.draft_tool import DraftTool  # type: ignore
from ui.components.game_tools.loot_tool import LootTool  # type: ignore
from ui.components.tab_bar import TabBar  # type: ignore
from utils.smooth_scroll import apply_smooth_scroll

from ui.components.lol_toggle import LolToggle  # type: ignore
from ui.components.friend_list import FriendPriorityList  # type: ignore
from core.events import EventBus  # type: ignore
from core.constants import (  # type: ignore
    SPACING_XS, SPACING_SM, SPACING_MD,
    SECTION_GAP, CARD_PAD, INNER_GAP, CARD_RADIUS, BTN_HEIGHT, FOOTER_HEIGHT
)

# Gap between Settings rows that carry a caption. At INNER_GAP (6px) a row's
# last caption line sat as close to the next row's title as to its own, so
# "TCPNoDelay" read as part of "Kill background processes" (#68).
SETTINGS_ROW_GAP = SPACING_MD

class SidebarWidget(ctk.CTkFrame):
    """The main layout component containing the sidebar navigation, header, and primary content area."""
    def __init__(self, master, toggle_callback, config, lcu=None, assets=None, scraper=None):
        self._account_manager = None  # Set externally by main.py
        super().__init__(  # type: ignore
            master, 
            corner_radius=0,  # type: ignore
            fg_color=get_color("colors.background.app"),  # type: ignore
            border_width=1,  # type: ignore
            border_color=get_color("colors.border.subtle")  # type: ignore
        )
        self.toggle_callback = toggle_callback
        self.config = config
        self.lcu = lcu
        self.assets = assets
        self.scraper = scraper
        self.power_state = False

        self.img_on = None
        self.img_off = None
        self._queue_timer_job = None
        self._last_ui_phase = None
        self._current_game_phase = "None"
        self._game_tool_visible = False
        self._accounts_tool_visible = False
        self._stats_visible = False
        self.auto_expanded = True
        self.profile_expanded = False
        self._current_queue_time = 0
        self._estimated_queue_time = 120
        self._body_expanded = True
        self._inline_subpanels = {}
        self._active_inline_key = None
        self._find_match_in_flight = False
        self._requeue_in_flight = False
        self._dodge_in_flight = False
        self._play_again_in_flight = False
        
        EventBus.on("lobby_event", self._on_lobby_event)
        # A finished switch means a different account: nothing account-scoped
        # on screen (friends, header, loot) is valid any more.
        EventBus.on("account_switch_finished", self._on_account_switch_finished)

        self._setup_ui()
        self.after(100, self._load_icons_async)

    #: Footer text when nothing has happened yet. Connection state lives in the
    #: session header only; the footer is purely the last-action log.
    ACTION_LOG_IDLE = "No recent actions"

    def _setup_ui(self):
        # ── Header / Drag Area ──
        self.header = ctk.CTkFrame(self, fg_color="transparent", height=32)
        self.header.pack(fill="x", pady=(SPACING_XS, SPACING_XS), padx=CARD_PAD)
        self.header.pack_propagate(False)
        
        # Both of these were missing the "assets/" prefix, so neither path
        # has ever existed and the header has been running without its logo
        # since the file was written. The failure is invisible: the label is
        # simply not created.
        logo_path = get_asset_path("assets/logo.png")
        if not os.path.exists(logo_path):
            logo_path = get_asset_path("assets/icon.png")

        self.logo_img = None
        if os.path.exists(logo_path):
            try:
                pil_img = Image.open(logo_path)
                self.logo_img = ctk.CTkImage(light_image=pil_img, dark_image=pil_img, size=(24, 24))
            except Exception as exc:
                Logger.debug("AppSidebar", "_setup_ui suppressed an error", exc=exc)

        if self.logo_img:
            self.lbl_logo = ctk.CTkLabel(self.header, image=self.logo_img, text="")
            self.lbl_logo.pack(side="left", padx=(SPACING_XS, 4))

        self.lbl_title = ctk.CTkLabel(
            self.header, text="LEAGUELOOP", 
            font=get_font("title", "bold"), 
            text_color=get_color("colors.accent.gold", "#C8AA6E")
        )
        self.lbl_title.pack(side="left", padx=(0, 4))
        CTkTooltip(self.lbl_title, "LeagueLoop — Never Miss a Queue Again")

        # Dock / Undock lock. Drawn glyphs (not emoji) so it renders the same on
        # every platform. Docked = gold lock; undocked = grey open lock — being
        # undocked is a choice, not an error, so it is no longer red.
        self._dock_state = self.config.get("docked", True)
        self._dock_imgs = {
            True: ctk_glyph("lock", "#C8AA6E", 14),
            False: ctk_glyph("unlock", "#A0A7B4", 14),
        }
        self.btn_dock = ctk.CTkButton(
            self.header,
            text="",
            image=self._dock_imgs[bool(self._dock_state)],
            width=26, height=22,
            corner_radius=6,
            fg_color="#1E2328",
            border_width=1,
            border_color="#C8AA6E" if self._dock_state else "#3A4654",
            hover_color="#2A3447",
            command=self._on_dock_toggle,
            cursor="hand2"
        )
        self.btn_dock.pack(side="left", padx=(2, 0))
        self.dock_tooltip = CTkTooltip(
            self.btn_dock,
            "Docked to League Client (Click to Undock)" if self._dock_state else "Undocked (Click to Dock)"
        )

        # Window controls, right-aligned in the usual order: minimize, close.
        self.btn_close = ctk.CTkButton(
            self.header, text="", image=ctk_glyph("close", "#A0A7B4", 12),
            width=24, height=22, corner_radius=6,
            fg_color="transparent", hover_color=get_color("colors.state.danger", "#e81123"),
            command=self.master._on_close, cursor="hand2",
        )
        self.btn_close.pack(side="right", padx=(2, 0))
        CTkTooltip(self.btn_close, "Close Application")

        self.btn_minimize = ctk.CTkButton(
            self.header, text="", image=ctk_glyph("minimize", "#A0A7B4", 12),
            width=24, height=22, corner_radius=6,
            fg_color="transparent", hover_color="#1E2328",
            command=self._on_minimize_click, cursor="hand2",
        )
        self.btn_minimize.pack(side="right", padx=(2, 2))
        CTkTooltip(self.btn_minimize, "Minimize Window")
        self.drag_widgets = [self.header, self.lbl_title]

        # Gold accent divider below header (pre-blended: #C8AA6E at ~12% on #091428)
        ctk.CTkFrame(self, height=1, fg_color="#1E1E2D").pack(fill="x", padx=CARD_PAD)

        # Register primary window in DebugTracker for automatic screenshot bounds
        try:
            from services.debug_tracker import DebugTracker
            DebugTracker.set_app_window(self)
        except Exception as exc:
            Logger.debug("AppSidebar", f"Failed to register window in DebugTracker: {exc}", exc=exc)

        # ── Collapsible Body ──
        # NOTE: main_body is created here but packed AFTER the footer
        # to ensure proper tkinter pack geometry (footer reserves bottom space first)
        self.main_body = ctk.CTkFrame(self, fg_color="transparent")

        self.power_state = True
        self.var_power = ctk.BooleanVar(value=True)

        # ── 5.1 Tab Navigation ──
        self.tab_frame = ctk.CTkFrame(self.main_body, fg_color="transparent")
        self.tab_frame.pack(fill="x", pady=(0, INNER_GAP))
        
        self._current_tab = "Play"
        
        def _switch_tab(tab_name):
            prev_tab = self._current_tab
            self._current_tab = tab_name
            _bar = getattr(self, "tab_bar", None)
            if _bar is not None:
                _bar.set_active(tab_name)
            # Keyboard focus rings (#14); tabs build lazily, so re-scan each switch.
            try:
                from ui.components.focus_ring import install_focus_rings
                self.after_idle(lambda: install_focus_rings(self.winfo_toplevel(), self))
                from ui.components.pressed_state import install_pressed_states
                self.after_idle(lambda: install_pressed_states(self.winfo_toplevel(), self))
            except Exception as exc:
                Logger.debug("AppSidebar", "focus rings suppressed", exc=exc)

            if prev_tab != tab_name:
                try:
                    from services.debug_tracker import DebugTracker
                    DebugTracker.get_instance(self.config).record_action(
                        action_name="tab_switch",
                        outcome=f"Switched from '{prev_tab}' to '{tab_name}' tab",
                        details={"tab": tab_name, "prev_tab": prev_tab},
                        window=self
                    )
                except Exception as exc:
                    Logger.debug("AppSidebar", f"DebugTracker tab_switch hook suppressed: {exc}", exc=exc)
            
            # Hide everything
            self.session_frame.pack_forget()
            self.action_container.pack_forget()
            swap_bar = getattr(self, "champ_swap_bar", None)
            if swap_bar is not None and hasattr(swap_bar, "park"):
                try:
                    swap_bar.park()
                except Exception as exc:
                    Logger.debug("AppSidebar", "champ swap park failed", exc=exc)
            self.game_tool_container.pack_forget()
            if getattr(self, "accounts_tool", None): self.accounts_tool.pack_forget()
            if getattr(self, "loot_tool", None): self.loot_tool.pack_forget()
            
            if getattr(self, "automations_scroll", None): self.automations_scroll.pack_forget()
            if getattr(self, "friend_list", None): self.friend_list.pack_forget()
            
            self.advanced_scroll.pack_forget()
            if hasattr(self, "stats_card"):
                self.stats_card.pack_forget()
            self.spacer.pack_forget()
            
            # Pack based on tab
            _ph = getattr(self, "_accounts_placeholder", None)
            if _ph is not None:
                _ph.pack_forget()
            if tab_name == "Accounts":
                if getattr(self, "accounts_tool", None):
                    self.accounts_tool.pack(fill="both", expand=True, pady=(0, SECTION_GAP))
                    if not getattr(self.accounts_tool, "_expanded", False):
                        self.accounts_tool._toggle_collapse()
                else:
                    # Never a blank tab: say what is happening.
                    if _ph is None:
                        _ph = ctk.CTkLabel(
                            self.main_body, text="Loading accounts…",
                            font=get_font("caption"), text_color="#A0A7B4",
                        )
                        self._accounts_placeholder = _ph
                    _ph.pack(fill="x", pady=(SECTION_GAP, 0))
                self.spacer.pack(fill="both", expand=True)

            elif tab_name == "Loot":
                if getattr(self, "loot_tool", None):
                    self.loot_tool.pack(fill="both", expand=True, pady=(0, SECTION_GAP))
                    # Expand the collapsible card if collapsed
                    try:
                        ctrl = getattr(getattr(self.loot_tool, "card", None), "_toggle_controller", None)
                        if ctrl is not None and not getattr(ctrl, "is_expanded", True):
                            ctrl.toggle()
                    except Exception as exc:
                        Logger.debug("AppSidebar", "_switch_tab suppressed an error", exc=exc)
                    try:
                        self.after(100, self.loot_tool.refresh)
                    except Exception as exc:
                        Logger.debug("AppSidebar", "_switch_tab suppressed an error", exc=exc)
                self.spacer.pack(fill="both", expand=True)

            elif tab_name == "Play":
                self.session_frame.pack(fill="x", pady=(0, SECTION_GAP))
                self.action_container.pack(fill="x", pady=(0, SECTION_GAP))
                swap_bar = getattr(self, "champ_swap_bar", None)
                if swap_bar is not None and hasattr(swap_bar, "sync_visibility"):
                    try:
                        swap_bar.sync_visibility()
                    except Exception as exc:
                        Logger.debug("AppSidebar", "champ swap restore failed", exc=exc)
                # Only show game-tool host when Arena/Draft content is active —
                # packing an empty container leaves a large dead gap under Find Match.
                self._pack_game_tool_container_if_needed()
                
                # Show tools in Play mode
                if getattr(self, "friend_list", None):
                    self.friend_list.pack(fill="x", pady=(0, SECTION_GAP))
                if getattr(self, "accounts_tool", None):
                    self.accounts_tool.pack(fill="x", pady=(0, SECTION_GAP))
                self.spacer.pack(fill="both", expand=True)
                
            elif tab_name == "Automations":
                if getattr(self, "automations_scroll", None): self.automations_scroll.pack(fill="both", expand=True, pady=(0, SPACING_XS))
                
            elif tab_name == "Settings":
                self.advanced_scroll.pack(fill="both", expand=True, pady=(0, SPACING_XS))
                self._refresh_replay_folder()
                if getattr(self, "_stats_visible", False):
                    if hasattr(self, "stats_card"):
                        self.stats_card.pack(fill="x", pady=(0, SECTION_GAP))
                    
        self.switch_tab = _switch_tab
        
        self.tab_bar = TabBar(
            self.tab_frame,
            # Internal names stay full (switch_tab keys); short labels so all
            # 5 tabs fit the ~280px sidebar without clipping Settings.
            tabs=["Play", "Loot", "Accounts", "Automations", "Settings"],
            labels={
                "Play": "Play",
                "Loot": "Loot",
                "Accounts": "Accounts",
                "Automations": "Auto",
                "Settings": "Settings",
            },
            icons={
                "Play": "play",
                "Loot": "chest",
                "Accounts": "person",
                "Automations": "bolt",
                "Settings": "gear",
            },
            default_tab=None,
            command=self.switch_tab,
        )
        self.tab_bar.pack(fill="x")

        from ui.components.session_header import SessionHeader  # type: ignore

        # ── Session Info Block (always visible) ──
        self.session_header = SessionHeader(
            self.main_body,
            config=self.config,
            on_mode_change=self._on_mode_change,
            on_power_click=self._on_power_click,
            initial_mode=self.config.get("aram_mode", "ARAM")
        )
        self.session_header.pack(fill="x", pady=(0, SECTION_GAP))
        
        # Backward compatibility for other methods
        self.queue_label = self.session_header.queue_label
        self.time_label = self.session_header.time_label
        self.estimate_label = self.session_header.estimate_label
        self.progress_bar = self.session_header.progress_bar
        self.btn_power_status = self.session_header.btn_power_status
        self.session_frame = self.session_header

        # ── Action Buttons ──
        self.action_container = ctk.CTkFrame(
            self.main_body,
            fg_color=get_color("colors.background.card", "#0F1923"),
            corner_radius=CARD_RADIUS,
            border_width=1,
            border_color="#1A2332"
        )
        self.action_container.pack(fill="x", pady=(0, SECTION_GAP))

        # Under the match type: your champion, then teammates and the bench.
        # Stays unpacked until champ select, and only if the setting is on.
        from ui.components.champ_swap_bar import ChampSwapBar
        self.champ_swap_bar = ChampSwapBar(
            self.main_body,
            config=self.config,
            lcu=self.lcu,
            assets=self.assets,
            before=self.action_container,
        )

        self.btn_frame = ctk.CTkFrame(self.action_container, fg_color="transparent")
        self.btn_frame.pack(fill="x", padx=CARD_PAD, pady=CARD_PAD)

        # Session Block relocated above self.action_container

        # ── Find Match / Quick Actions Container ──
        self.queue_actions_container = ctk.CTkFrame(self.btn_frame, fg_color="transparent")
        self.queue_actions_container.pack(fill="x", pady=0)

        # ── Find Match (primary action) ──
        self.btn_find_match = make_button(
            self.queue_actions_container, 
            text=" Find Match",
            style="primary",
            font=get_font("body", "bold"), 
            height=BTN_HEIGHT,
            border_width=1,
            border_color=get_color("colors.accent.primary", "#F0E6D2"),
            command=self._find_match
        )
        set_icon(self.btn_find_match, "play", "#0A1428", 12)
        self.btn_find_match.pack(fill="x", pady=0)
        hk_find = format_hotkey(self.config.get("hotkey_find_match", "ctrl+shift+f"))
        CTkTooltip(self.btn_find_match, f"Start or Cancel Matchmaking ({hk_find})")

        # ── Quick Automation Icons Bar (below Find Match) ──
        self.quick_icon_bar = ctk.CTkFrame(
            self.queue_actions_container,
            fg_color="transparent"
        )
        self.quick_icon_bar.pack(fill="x", pady=(8, 4))

        # ── Quick Actions Row (2-column grid, fixed height) ──
        self.quick_actions_frame = ctk.CTkFrame(
            self.queue_actions_container,
            height=BTN_HEIGHT,
            fg_color="transparent"
        )
        # Starts hidden — revealed dynamically during Matchmaking/ChampSelect
        self.quick_actions_frame.pack_propagate(False)
        self.quick_actions_frame.grid_columnconfigure((0, 1), weight=1)

        self.requeue_button = make_button(
            self.quick_actions_frame,
            text="Requeue",
            style="primary",
            font=get_font("body", "bold"),
            height=BTN_HEIGHT,
            border_width=1,
            border_color=get_color("colors.accent.primary", "#F0E6D2"),
            command=self._force_requeue,
        )
        CTkTooltip(self.requeue_button, "Cancel and re-enter matchmaking queue")

        # Queue (#63): leaving the queue is the everyday move, so the queue row
        # is Requeue + Cancel. Dodge quits the whole client and only belongs in
        # champ select.
        self.cancel_queue_button = make_button(
            self.quick_actions_frame,
            text="Cancel",
            style="secondary",
            font=get_font("body", "bold"),
            height=BTN_HEIGHT,
            border_width=1,
            border_color=get_color("colors.accent.primary", "#F0E6D2"),
            command=self._cancel_queue,
        )
        CTkTooltip(self.cancel_queue_button, "Leave the matchmaking queue")

        # Dodge (#64): destructive (quits the client, dodge penalty applies), so
        # it is drawn as a danger action at full height and needs two clicks.
        self.dodge_button = make_button(
            self.quick_actions_frame,
            text="Dodge",
            style="danger",
            font=get_font("body", "bold"),
            height=BTN_HEIGHT,
            command=self._force_dodge,
        )
        self._dodge_armed = False
        self._dodge_disarm_job = None
        CTkTooltip(self.dodge_button, "Quit the League client to dodge. Dodge penalties apply. Click twice to confirm.")

        self.play_again_button = make_button(
            self.queue_actions_container,
            text=" Play Again",
            style="primary",
            font=get_font("body", "bold"),
            height=BTN_HEIGHT,
            border_width=1,
            border_color=get_color("colors.accent.primary", "#F0E6D2"),
            command=self._play_again
        )
        set_icon(self.play_again_button, "refresh", "#0A1428", 13)
        CTkTooltip(self.play_again_button, "Return to lobby and play again")

        # ── Launch Client ──
        self.btn_launch_client = make_button(
            self.btn_frame,
            text="Launch Client",
            style="primary",
            font=get_font("body", "bold"),
            height=BTN_HEIGHT,
            command=lambda: self.master._hotkey_launch_client() if hasattr(self.master, "_hotkey_launch_client") else None
        )
        hk_launch = format_hotkey(self.config.get("hotkey_launch_client", "ctrl+shift+l"))
        CTkTooltip(self.btn_launch_client, f"Open the Riot Client and start League ({hk_launch})")
        self.update_launch_client_visibility()

        # (Divider removed — card containers provide visual separation)

        # ── Automations Tab Content (Scrollable) ──
        self.automations_scroll = ctk.CTkScrollableFrame(
            self.main_body, fg_color="transparent",
            scrollbar_button_color=get_color("colors.text.disabled"),
            scrollbar_button_hover_color=get_color("colors.text.muted"),
            scrollbar_fg_color="transparent",
        )
        autohide_scrollbar(self.automations_scroll)
        try:
            self.automations_scroll._scrollbar.configure(width=6)
        except Exception as exc:
            Logger.debug("AppSidebar", "_setup_ui suppressed an error", exc=exc)
        apply_smooth_scroll(self.automations_scroll)

        # ── Master On/Off Switch ──
        self.master_switch_frame = ctk.CTkFrame(
            self.automations_scroll, fg_color=get_color("colors.background.card", "#1E2328"),
            corner_radius=get_radius("md"), height=48,
            # Same inset and 1px edge as the QUEUE / CHAMP SELECT / POST-GAME
            # cards below, so the cards and their toggles share one column (#62).
            border_width=1, border_color="#1E2838",
        )
        self.master_switch_frame.pack(fill="x", padx=CARD_PAD, pady=(0, SECTION_GAP))
        self.master_switch_frame.pack_propagate(False)

        self.var_master = ctk.BooleanVar(value=True)
        _master_text = ctk.CTkFrame(self.master_switch_frame, fg_color="transparent")
        # pady=1 keeps the text column off the card's 1px top/bottom edge;
        # padx=8 matches the rows' icon inset in the cards below (#62).
        _master_text.pack(side="left", padx=8, pady=1, fill="y")
        self._master_label = ctk.CTkLabel(
            _master_text, text="All automations",
            font=get_font("body", "bold"),
            text_color=get_color("colors.text.primary", "#F0E6D2"),
            anchor="w", height=18,
        )
        self._master_label.pack(side="top", anchor="w", pady=(8, 0))
        self._master_summary = ctk.CTkLabel(
            _master_text, text="",
            font=get_font("caption"), text_color="#A0A7B4",
            anchor="w", height=14,
        )
        self._master_summary.pack(side="top", anchor="w")

        # Default 32x16 canvas: the track is drawn at that size, so the old
        # 48x24 canvas left blank space that pushed the switch out of the
        # rows' toggle column (#62).
        self._master_toggle = LolToggle(
            self.master_switch_frame,
            variable=self.var_master, command=self._on_master_toggle,
            bg_color=get_color("colors.background.card", "#1E2328")
        )
        self._master_toggle.pack(side="right", padx=8)

        TOGGLE_ROW_HEIGHT = 28

        from ui.components.toggle_row import ToggleRow  # type: ignore

        # Store all automation rows for master switch control
        self._automation_rows = []
        self._automation_saved_states = {}  # Saved states when master is turned off

        # Automations are grouped by the game phase they act in, so the list
        # reads in the order things happen: queue → champ select → post-game.
        self._automation_groups = {}
        for gkey, gtitle in (("queue", "QUEUE"), ("select", "CHAMP SELECT"), ("post", "POST-GAME")):
            ctk.CTkLabel(
                self.automations_scroll, text=gtitle,
                font=get_font("caption", "bold"), text_color="#A0A7B4",
                anchor="w", height=16,
            ).pack(fill="x", padx=CARD_PAD + 2, pady=(0, 2))
            gcard = ctk.CTkFrame(
                self.automations_scroll,
                fg_color=get_color("colors.background.card", "#192230"),
                corner_radius=get_radius("md"),
                border_width=1,
                border_color="#1E2838",
            )
            gcard.pack(fill="x", padx=CARD_PAD, pady=(0, SECTION_GAP))
            gcard._row_count = 0
            self._automation_groups[gkey] = gcard

        def _make_item_card(key, label_text, var, command, tooltip_text, icon_id, icon_type="item", pack_card=True, group=None):
            if group and pack_card:
                card = self._automation_groups[group]
                if card._row_count:
                    ctk.CTkFrame(card, height=1, fg_color="#1E2838").pack(fill="x", padx=8)
                card._row_count += 1
            else:
                card = ctk.CTkFrame(
                    self.automations_scroll,
                    fg_color=get_color("colors.background.card", "#192230"),
                    corner_radius=get_radius("md"),
                    border_width=1,
                    border_color="#1E2838"
                )
                if pack_card:
                    card.pack(fill="x", padx=CARD_PAD, pady=(0, INNER_GAP))

            def _edit_handler(k=key):
                if k == "priority_picker":
                    self._open_aram_list_window()
                elif k == "auto_ban":
                    self._open_ban_list_window()
                else:
                    self._open_editor(k)

            row_kwargs = {
                "master": card,
                "label_text": label_text,
                "variable": var,
                "command": command,
                "tooltip_text": tooltip_text,
                "assets": self.assets,
                "height": TOGGLE_ROW_HEIGHT,
                "on_edit": _edit_handler,
            }
            if icon_type == "champion":
                row_kwargs["icon_champion_id"] = icon_id
            else:
                row_kwargs["icon_item_id"] = icon_id

            row = ToggleRow(**row_kwargs)
            row.pack(fill="x", padx=8, pady=4)
            row.card = card
            if pack_card:
                self._automation_rows.append((key, var, row))
            return row

        # Auto Accept
        self.var_accept = ctk.BooleanVar(value=self.config.get("auto_accept", True))
        self.row_accept = _make_item_card("auto_accept", "Auto Accept", self.var_accept, self._on_toggle_accept, "Automatically accepts match queue pops", "2420", group="queue")

        # ARAM Picker
        self.var_priority = ctk.BooleanVar(value=self.config.get("priority_picker", {}).get("enabled", False))
        self.row_priority = _make_item_card("priority_picker", "ARAM Picker", self.var_priority, self._on_toggle_priority, "Attempts to pick highest available champion from ARAM List", "2010", group="select")

        self.var_auto_add_played = ctk.BooleanVar(value=self.config.get("aram_auto_add_played", False))

        # Friend Auto-Join
        self.var_auto_join = ctk.BooleanVar(value=self.config.get("auto_join_enabled", True))
        self.row_auto_join = _make_item_card("auto_join", "Friend Auto-Join", self.var_auto_join, self._on_toggle_auto_join, "Automatically joins available friend lobbies", "3109", group="queue")

        # Auto Honor
        self.var_auto_honor = ctk.BooleanVar(value=self.config.get("auto_honor_enabled", False))
        self.row_auto_honor = _make_item_card("auto_honor", "Auto Honor", self.var_auto_honor, self._on_toggle_auto_honor, "Automatically honors a teammate after each game", "3105", group="post")

        # Skip Stats
        self.var_skip_stats = ctk.BooleanVar(value=self.config.get("skip_stats_enabled", True))
        self.row_skip_stats = _make_item_card(
            "skip_stats", "Skip Stats", self.var_skip_stats, self._on_toggle_skip_stats,
            "Skips post-game stats and continuously loops: plays again and finds match automatically", "3111"
        , group="post")

        # Auto Replay
        from core.config_keys import AUTO_SAVE_REPLAYS
        self.var_auto_save_replays = ctk.BooleanVar(value=bool(self.config.get(AUTO_SAVE_REPLAYS, False)))
        self.row_auto_save_replays_card = _make_item_card(
            "auto_save_replays", "Auto Replays", self.var_auto_save_replays,
            self._on_toggle_auto_save_replays,
            "Automatically downloads match replays (.rofl) after each game (compatible with Skip Stats)",
            "3363"
        , group="post")

        # Auto Select Skin
        self.var_auto_skin = ctk.BooleanVar(value=self.config.get("auto_random_skin", True))
        self.row_auto_skin = _make_item_card("auto_skin", "Auto Select Skin", self.var_auto_skin, self._on_toggle_auto_skin, "Automatically selects a random skin when a champion is selected", "3157", icon_type="item", group="select")

        # Auto-Ban (hidden for now: ARAM focus)
        self.var_auto_ban = ctk.BooleanVar(value=self.config.get("auto_ban_enabled", False))
        self.row_auto_ban = _make_item_card("auto_ban", "Auto-Ban", self.var_auto_ban, self._on_toggle_auto_ban, "Automatically bans configured champions in champ select", "350", icon_type="champion", pack_card=False)

        self._refresh_master_summary()

        # Build quick automation icons row below Find Match
        self._build_quick_automation_icon_bar()

        # Ensure bi-directional trace updates for all active automation variables
        for _v in [self.var_accept, self.var_priority, self.var_auto_join, self.var_auto_honor,
                   self.var_skip_stats, self.var_auto_save_replays, self.var_auto_skin]:
            try:
                _v.trace_add("write", lambda *args: (self._update_all_quick_icons(), self._refresh_master_summary()))
            except Exception as exc:
                Logger.debug("AppSidebar", "_setup_ui suppressed an error", exc=exc)
        
        # (Divider removed — card containers provide visual separation)

        # ── Game Tool Module Container ──
        # This container holds the active game-mode-specific tool.
        # Currently only the ARAM Priority Grid is implemented;
        # future modules (Draft helper, Arena planner, etc.) will slot in here.
        self.game_tool_container = ctk.CTkFrame(self.main_body, fg_color="transparent")
        # Starts HIDDEN — shown conditionally by _update_game_tool_visibility()

        # ── Game Tool Modules ──
        self.arena_tool = ArenaTool(self.game_tool_container, self.config, self.assets)
        self.draft_tool = DraftTool(self.game_tool_container, self.config, self.assets)
        
        self._update_game_tool_visibility(self.config.get("aram_mode", "ARAM"))
        
        # ── Friend Auto-Join List ──
        self.friend_list = FriendPriorityList(self.main_body, config=self.config, lcu=self.lcu)

        # ── Loot Opener (chests / capsules / orbs) ──
        self.loot_tool = LootTool(self.main_body, lcu=self.lcu)

        # ── Accounts Tool ──
        # Placeholder — instantiated properly once account_manager is injected from main.py
        self.accounts_tool = None

        # UI status and dummy stats stripped for cleaner layout

        from ui.components.settings_row import SettingsActionRow, SettingsToggleRow  # type: ignore

        # ── Advanced Settings Tab Content ──
        self.advanced_scroll = ctk.CTkScrollableFrame(self.main_body, fg_color="transparent")
        autohide_scrollbar(self.advanced_scroll)
        
        # AUTOMATION & BEHAVIOR
        card_auto = make_card(self.advanced_scroll, title="AUTOMATION & BEHAVIOR", padx=0, pady=(0, SECTION_GAP))
        
        self.tray_var = ctk.BooleanVar(value=bool(self.config.get("run_in_tray", True)))
        def _on_tray_toggle():
            self.config.set("run_in_tray", self.tray_var.get())
            
        self.row_tray = SettingsToggleRow(
            card_auto,
            label_text="Run in Tray",
            variable=self.tray_var,
            command=_on_tray_toggle
        )
        self.row_tray.pack(fill="x", pady=(INNER_GAP, 0))

        from core.config_keys import CHAMP_SELECT_SWAP_BUTTON
        self.var_champ_swap_button = ctk.BooleanVar(
            value=bool(self.config.get(CHAMP_SELECT_SWAP_BUTTON, True))
        )

        def _on_champ_swap_button():
            self.config.set(CHAMP_SELECT_SWAP_BUTTON, bool(self.var_champ_swap_button.get()))
            bar = getattr(self, "champ_swap_bar", None)
            if bar is not None and hasattr(bar, "sync_visibility"):
                bar.sync_visibility()

        self.row_champ_swap_button = SettingsToggleRow(
            card_auto,
            label_text="Champion swap button",
            variable=self.var_champ_swap_button,
            command=_on_champ_swap_button,
            tooltip_text=(
                "During champ select, show your champion under the match type. "
                "Click it to swap a bench champion or ask a teammate to trade."
            ),
        )
        self.row_champ_swap_button.pack(fill="x", pady=(INNER_GAP, 0))

        # REPLAYS
        # Opt-in. The client only keeps a replay until the patch changes, and
        # ARAM: Mayhem games aren't in Riot's match API, so the .rofl is the
        # timeline. The download itself happens after the match, in ReplaySaver.
        card_replays = make_card(self.advanced_scroll, title="REPLAYS", padx=0, pady=(0, SECTION_GAP))
        self.replay_saver = None

        self.row_auto_save_replays = SettingsToggleRow(
            card_replays,
            label_text="Auto-save replays after each match",
            variable=self.var_auto_save_replays,
            command=self._on_toggle_auto_save_replays,
            tooltip_text="After a game ends, ask the League client to download the replay (.rofl). Fully compatible with Skip Stats.",
            height=46,
        )
        self.row_auto_save_replays.pack(fill="x", pady=(INNER_GAP, 0))

        self.lbl_replay_help = ctk.CTkLabel(
            card_replays,
            text="Downloads the replay (.rofl) when a match ends, before the patch removes it.",
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
            wraplength=230,
            justify="left",
            anchor="w",
        )
        self.lbl_replay_help.pack(fill="x", pady=(2, 2))

        self.lbl_replay_folder = ctk.CTkLabel(
            card_replays,
            text="Replay folder shows when League is open.",
            font=get_font("caption"),
            height=0,  # one caption line; CTkLabel's 28px default floats it
            text_color=get_color("colors.text.muted"),
            wraplength=230,
            justify="left",
            anchor="w",
        )
        self.lbl_replay_folder.pack(fill="x", pady=(0, SETTINGS_ROW_GAP))

        self.row_replay_recent = SettingsActionRow(
            card_replays,
            label_text="Recent match replays",
            description="Download replays for recent games",
            button_text="Download",
            style="secondary",
            button_width=90,
            command=self._on_download_recent_replays,
            tooltip_text="Asks the League client to save replays that are still on this patch. Older games are skipped.",
        )
        self.row_replay_recent.pack(fill="x", pady=(0, 0))
        # HOTKEYS
        from ui.components.settings_row import SettingsHotkeyRow  # type: ignore
        card_hotkeys = make_card(self.advanced_scroll, title="HOTKEYS", padx=0, pady=(0, SECTION_GAP))

        hotkeys = [
            ("Client Launch", "hotkey_launch_client", "ctrl+shift+l"),
            ("Toggle Auto", "hotkey_toggle_automation", "ctrl+shift+a"),
            ("Find Match", "hotkey_find_match", "ctrl+shift+f"),
        ]
        self.recorders = {}
        for i, (label_text, config_key, default_val) in enumerate(hotkeys):
            pad_bottom = INNER_GAP if i < len(hotkeys) - 1 else 0
            
            def _save_hk(val, key):
                self.config.set(key, val)
                if hasattr(self.master, "on_settings_saved"):
                    self.master.on_settings_saved()
                    
            row = SettingsHotkeyRow(
                card_hotkeys,
                label_text=label_text,
                config_key=config_key,
                default_val=self.config.get(config_key, default_val),
                on_change_callback=_save_hk
            )
            row.pack(fill="x", pady=(0, pad_bottom))
            self.recorders[config_key] = row.recorder

        # SYSTEM & PERFORMANCE OPTIMIZATION
        card_sys = make_card(self.advanced_scroll, title="PERFORMANCE", padx=0, pady=(0, SECTION_GAP))
        from ui.components.settings_row import SettingsActionRow, SettingsToggleRow  # type: ignore

        def _on_fix_ping():
            self.row_fix_ping.set_loading(True, "Fixing...")
            self.row_fix_ping.set_status("Optimizing network & DNS…", icon="refresh")

            def _worker():
                from services.system_optimizer import SystemOptimizer
                from services.debug_tracker import DebugTracker
                res = SystemOptimizer.fix_ping()
                outcome_msg = res.get("message", "Ping optimized")
                debug_res = DebugTracker.get_instance(self.config).record_action(
                    action_name="fix_ping",
                    outcome=outcome_msg,
                    details=res,
                    window=self
                )
                def _notify():
                    self.row_fix_ping.set_loading(False)
                    from ui.components.toast import ToastManager
                    success = bool(res.get("success", False))
                    theme = "success" if success else "error"
                    display_text = outcome_msg
                    if debug_res.get("recorded") and debug_res.get("screenshot"):
                        display_text += " · screenshot saved"
                    self.row_fix_ping.set_status(display_text, is_error=not success,
                                                 icon="check" if success else "close")
                    ToastManager.get_instance(self.winfo_toplevel()).show(
                        outcome_msg,
                        icon="bolt",
                        theme=theme,
                        duration=4000
                    )
                self.after(0, _notify)
            threading.Thread(target=_worker, daemon=True).start()

        def _on_kill_processes():
            self.row_kill_proc.set_loading(True, "Scanning...")
            self.row_kill_proc.set_status("Purging background processes…", icon="refresh")

            def _worker():
                from services.system_optimizer import SystemOptimizer
                from services.debug_tracker import DebugTracker
                res = SystemOptimizer.kill_unnecessary_processes()
                outcome_msg = res.get("message", "Processes checked")
                debug_res = DebugTracker.get_instance(self.config).record_action(
                    action_name="kill_processes",
                    outcome=outcome_msg,
                    details=res,
                    window=self
                )
                def _notify():
                    self.row_kill_proc.set_loading(False)
                    from ui.components.toast import ToastManager
                    count = res.get("killed_count", 0)
                    theme = "success" if count > 0 else "info"
                    display_text = outcome_msg
                    if debug_res.get("recorded") and debug_res.get("screenshot"):
                        display_text += " · screenshot saved"
                    self.row_kill_proc.set_status(display_text, is_error=False, icon="check")
                    ToastManager.get_instance(self.winfo_toplevel()).show(
                        outcome_msg,
                        icon="check",
                        theme=theme,
                        duration=4000
                    )
                self.after(0, _notify)
            threading.Thread(target=_worker, daemon=True).start()

        self.row_fix_ping = SettingsActionRow(
            card_sys,
            label_text="Fix Ping",
            description="MTU 1428, Cloudflare DNS, & TCPNoDelay",
            button_text="Fix Ping",
            button_width=90,
            style="secondary",
            command=_on_fix_ping,
            tooltip_text="Optimize gaming latency and eliminate cellular packet fragmentation"
        )
        self.row_fix_ping.pack(fill="x", pady=(0, SETTINGS_ROW_GAP))

        self.row_kill_proc = SettingsActionRow(
            card_sys,
            label_text="Kill background processes",
            description="Closes updaters, telemetry & idle apps",
            button_text="Kill Processes",
            button_width=105,
            style="danger",
            command=_on_kill_processes,
            tooltip_text="Terminate non-essential background processes to free CPU, RAM, & bandwidth"
        )
        self.row_kill_proc.pack(fill="x", pady=(0, 0))

        # PROFILE — a League feature, so it sits with the other features above
        # Diagnostics/About instead of collapsed below About (#73).
        self.profile_frame = make_card(
            self.advanced_scroll,
            title="PROFILE",
            padx=0,
            pady=(0, SECTION_GAP),
        )

        # Same title type and left edge as every other Settings row.
        lbl_status = ctk.CTkLabel(self.profile_frame, text="Custom status", font=get_font("body"), text_color=get_color("colors.text.primary"), anchor="w")
        lbl_status.pack(fill="x", pady=(0, 4))

        self.entry_status = ctk.CTkEntry(
            self.profile_frame,
            placeholder_text="Type a status, press Enter",
            font=get_font("body"),
            fg_color=get_color("colors.background.card"),
            text_color=get_color("colors.text.primary"),
            border_color=get_color("colors.border.subtle"),
            height=30,
        )
        self.entry_status.pack(fill="x", pady=(0, 0))
        self.entry_status.bind("<Return>", self._on_status_submit)
        CTkTooltip(self.entry_status, "Press Enter to update your League Client status")

        # DIAGNOSTICS — debug logging is not a performance tool, so it gets its
        # own card instead of sitting under Fix Ping / Kill Processes.
        card_diag = make_card(self.advanced_scroll, title="DIAGNOSTICS", padx=0, pady=(0, SECTION_GAP))

        # Debug Mode toggle
        self.debug_mode_var = ctk.BooleanVar(value=bool(self.config.get("debug_mode", False)))
        def _on_debug_mode_toggle():
            val = self.debug_mode_var.get()
            self.config.set("debug_mode", val)
            from services.debug_tracker import DebugTracker
            tracker = DebugTracker.get_instance(self.config)
            if val:
                tracker.record_action(
                    action_name="debug_mode_enabled",
                    outcome="Debug Mode activated by user",
                    details={"debug_mode": True},
                    window=self
                )
                from ui.components.toast import ToastManager
                ToastManager.get_instance(self.winfo_toplevel()).show(
                    "Debug Mode enabled: Actions & screenshots will be logged",
                    icon="check",
                    theme="info",
                    duration=3500
                )

        self.row_debug_mode = SettingsToggleRow(
            card_diag,
            label_text="Debug mode (logs + screenshots)",
            variable=self.debug_mode_var,
            command=_on_debug_mode_toggle,
            tooltip_text="When enabled, every action logs details and captures a window screenshot to disk"
        )
        self.row_debug_mode.pack(fill="x", pady=(0, SETTINGS_ROW_GAP))

        def _open_screenshots_dir():
            from services.debug_tracker import DebugTracker
            from utils.logger import Logger
            import os
            path = DebugTracker.get_instance(self.config).get_screenshots_dir()
            try:
                os.startfile(path)
            except Exception as exc:
                Logger.debug("AppSidebar", f"Could not open screenshots dir: {exc}", exc=exc)

        # A real secondary button on the label column, like Download / Fix
        # Ping, instead of a free-floating ghost label that read as text.
        self.row_debug_folder = SettingsActionRow(
            card_diag,
            label_text="Screenshots folder",
            description="Captured in debug mode",
            button_text="Open",
            button_width=90,
            style="secondary",
            command=_open_screenshots_dir,
        )
        self.row_debug_folder.pack(fill="x", pady=(0, 0))

        # ABOUT
        card_about = make_card(self.advanced_scroll, title="ABOUT", padx=0, pady=(0, SECTION_GAP))
        from core.version import __version__

        def _open_about():
            from ui.components.about_page import AboutPage
            AboutPage(self.master)

        self.row_about = SettingsActionRow(
            card_about,
            label_text="League Loop",
            description=f"Version {__version__}",
            button_text="Info & Legal",
            button_width=90,
            style="secondary",
            command=_open_about,
        )
        self.row_about.pack(fill="x", pady=(0, 0))

        # Enable mousewheel scrolling on advanced settings frame
        apply_smooth_scroll(self.advanced_scroll)

        # ── Action Log (Bottom) ──
        self.spacer = ctk.CTkFrame(self.main_body, fg_color="transparent")
        self.spacer.pack(fill="both", expand=True)

        # ── Lobby Stats (Hidden initially, packed before spacer when shown) ──
        self.stats_content = make_card(
            self.main_body, 
            title="LIVE LOBBY STATS",
            collapsible=True,
            start_collapsed=False,
            padx=0,
            pady=0
        )
        self.stats_card = self.stats_content._card
        self.stats_card.pack_forget()

        # ── Fixed Footer (pinned to bottom of sidebar, never clips) ──
        # IMPORTANT: Footer must be packed BEFORE main_body to reserve bottom space
        self.footer = ctk.CTkFrame(self, fg_color="transparent", height=FOOTER_HEIGHT)
        self.footer.pack(fill="x", side="bottom", padx=CARD_PAD, pady=(0, INNER_GAP))
        self.footer.pack_propagate(False)

        ctk.CTkFrame(self.footer, height=1, fg_color=get_color("colors.border.subtle")).pack(fill="x", side="top")

        action_row = ctk.CTkFrame(self.footer, fg_color="transparent")
        action_row.pack(fill="x", padx=SPACING_SM, pady=(SPACING_SM, 0))

        self.lbl_action = ctk.CTkLabel(
            action_row, text=self.ACTION_LOG_IDLE,
            font=get_font("caption"),
            text_color=get_color("colors.text.muted"),
            wraplength=170, anchor="w"
        )
        self.lbl_action.pack(side="left", fill="x", expand=True)

        self.btn_clear_log = ctk.CTkButton(
            action_row, text="", image=ctk_glyph("close", get_color("colors.text.muted"), 10), width=18, height=18,
            corner_radius=9, font=get_font("caption"),
            fg_color="transparent",
            text_color=get_color("colors.text.muted"),
            hover_color=get_color("colors.state.hover", "#e81123"),
            command=self._clear_action_log, cursor="hand2",
            )
        self.btn_clear_log.pack(side="right", padx=(4, 0))
        CTkTooltip(self.btn_clear_log, "Clear Log")

        # NOW pack main_body to fill remaining space between header and footer
        self.main_body.pack(fill="both", expand=True, padx=CARD_PAD, pady=(0, SPACING_XS))

        # Initialize tab state — hide Configure and Advanced widgets
        self.switch_tab("Play")

    # ── Account Manager Injection ──
    def set_account_manager(self, account_manager, unavailable_reason=""):
        """Called from main.py after sidebar is built to inject the AccountManager.

        `account_manager` may be None: the container is written to keep going
        when an optional service fails, and accounts is one of those. Passing
        the reason through means the panel can say *why* instead of showing a
        feature that silently does nothing.
        """
        self._account_manager = account_manager
        if self.accounts_tool is not None:
            self.accounts_tool.destroy()
        self.accounts_tool = AccountsTool(
            self.main_body, account_manager, lcu=self.lcu,
            unavailable_reason=unavailable_reason,
        )
        self._accounts_tool_visible = True

    def update_launch_client_visibility(self, lcu_connected: bool | None = None):
        """Toggle Launch Client Button based on whether League or Riot Client is running."""
        if not hasattr(self, "btn_launch_client") or not self.winfo_exists():
            return

        if lcu_connected is None:
            lcu_connected = bool(getattr(self, "lcu", None) and getattr(self.lcu, "is_connected", False))

        riot_running = False
        manager = getattr(self, "_account_manager", None)
        if manager is not None:
            try:
                riot_running = manager.riot_client.is_riot_client_running()
            except Exception as exc:
                Logger.debug(
                    "Sidebar", "Could not check for the Riot Client", exc=exc,
                )

        # Offline, the only useful next step is starting League, so Launch is
        # the gold primary action on top and Find Match steps back (disabled —
        # it cannot queue without a client). One primary action at a time.
        if not lcu_connected:
            if not bool(self.btn_launch_client.winfo_manager()):
                from .theme.token_loader import TOKENS
                kw = {"fill": "x", "pady": (0, TOKENS.get("spacing", "sm", 4))}
                qac = getattr(self, "queue_actions_container", None)
                if qac is not None and qac.winfo_manager() and qac.master is self.btn_launch_client.master:
                    kw["before"] = qac
                self.btn_launch_client.pack(**kw)
            self.btn_launch_client.configure(
                text="Launch League" if riot_running else "Launch Client",
            )
            self._set_find_match_enabled(False)
        else:
            if bool(self.btn_launch_client.winfo_manager()):
                self.btn_launch_client.pack_forget()
            self._set_find_match_enabled(True)

    def _set_find_match_enabled(self, enabled: bool):
        btn = getattr(self, "btn_find_match", None)
        if btn is None:
            return
        try:
            btn.configure(state="normal" if enabled else "disabled")
            btn.configure(border_color=get_color("colors.accent.primary", "#F0E6D2") if enabled else "#2A3442")
        except Exception as exc:
            Logger.debug("AppSidebar", "_set_find_match_enabled suppressed an error", exc=exc)

    def update_accounts_tool_visibility(self, lcu_connected: bool = False):
        """Account Manager is always accessible and visible."""
        self.update_launch_client_visibility(lcu_connected=lcu_connected)

        if self.accounts_tool is None or not self.winfo_exists():
            return

        self._accounts_tool_visible = True

        if hasattr(self, "switch_tab"):
            self.switch_tab(self._current_tab)

    # ── Callbacks ──
    def _load_icons_async(self):
        if not self.winfo_exists(): return  # type: ignore
        try:
            idle_path = get_asset_path("assets/icon_idle.png")
            active_path = get_asset_path("assets/icon_active.png")
            if os.path.exists(idle_path):
                self.img_off = ctk.CTkImage(Image.open(idle_path), size=(56, 56))
            if os.path.exists(active_path):
                self.img_on = ctk.CTkImage(Image.open(active_path), size=(56, 56))
        except Exception as exc:
            Logger.warning(
                "AppSidebar",
                "Could not load the tray status icons; the automation "
                "indicator will have no artwork.",
                exc=exc,
            )

    def _on_dock_toggle(self):
        """Toggle window docking mode and update button appearance."""
        self._dock_state = not self._dock_state
        self.config.set("docked", self._dock_state)
        lock_color = "#C8AA6E" if self._dock_state else "#8A93A0"
        tooltip_text = "Docked to League Client (Click to Undock)" if self._dock_state else "Undocked (Click to Dock)"
        if hasattr(self, 'btn_dock') and self.btn_dock.winfo_exists():
            self.btn_dock.configure(image=self._dock_imgs[bool(self._dock_state)], border_color=lock_color)
        if hasattr(self, 'dock_tooltip'):
            self.dock_tooltip.configure(text=tooltip_text)
        if hasattr(self.master, "on_dock_toggled"):
            self.master.on_dock_toggled(self._dock_state)

    def _on_minimize_click(self):
        """Minimize window to taskbar."""
        if hasattr(self.master, "minimize_window"):
            self.master.minimize_window()
        elif hasattr(self.master, "iconify"):
            self.master.iconify()

    def update_dock_styling(self, docked: bool):
        """Update border color and corner styling based on docked state."""
        try:
            self.configure(border_color=get_color("colors.border.subtle"))
        except Exception as exc:
            Logger.debug("AppSidebar", f"update_dock_styling error: {exc}", exc=exc)

    def _game_tool_active(self) -> bool:
        """True when a mode-specific tool is currently packed inside the host."""
        for name in ("arena_tool", "draft_tool"):
            tool = getattr(self, name, None)
            if tool is not None:
                try:
                    if bool(tool.winfo_manager()):
                        return True
                except Exception as exc:
                    Logger.debug("AppSidebar", "_game_tool_active suppressed an error", exc=exc)
        return False

    def _pack_game_tool_container_if_needed(self):
        """Pack the game-tool host only when it has visible content (Play tab)."""
        if not hasattr(self, "game_tool_container"):
            return
        if getattr(self, "_current_tab", None) != "Play":
            return
        try:
            if self._game_tool_active():
                if not bool(self.game_tool_container.winfo_manager()):
                    # Insert under Find Match / action card, above friends/accounts/spacer
                    kwargs = {"fill": "x", "pady": (0, SECTION_GAP)}
                    if getattr(self, "friend_list", None) and bool(self.friend_list.winfo_manager()):
                        kwargs["before"] = self.friend_list
                    elif getattr(self, "accounts_tool", None) and bool(self.accounts_tool.winfo_manager()):
                        kwargs["before"] = self.accounts_tool
                    elif hasattr(self, "spacer") and bool(self.spacer.winfo_manager()):
                        kwargs["before"] = self.spacer
                    self.game_tool_container.pack(**kwargs)
            else:
                self.game_tool_container.pack_forget()
        except Exception as exc:
            Logger.debug("AppSidebar", "_pack_game_tool_container_if_needed suppressed an error", exc=exc)

    def _update_game_tool_visibility(self, mode):
        if hasattr(self, "arena_tool"):
            self.arena_tool.pack_forget()
        if hasattr(self, "draft_tool"):
            self.draft_tool.pack_forget()

        # Focused exclusively on ARAM aspects: non-ARAM tools remain hidden
        self._pack_game_tool_container_if_needed()

    def _on_mode_change(self, new_mode, create_lobby=True):
        """Switch the selected mode; `create_lobby` only for a user's choice.

        Syncing the selector to a lobby the client is already in used to go
        through here too, which left and re-created that lobby (live: the
        first lobby event after launch sent DELETE + POST /lol-lobby/v2/lobby
        while James sat in a Ranked lobby — it would have dropped a party).
        """
        self.config.set("aram_mode", new_mode)
        if self.scraper:
            self.scraper.set_mode(new_mode)
        if hasattr(self, "queue_label"):
            self.queue_label.configure(text=new_mode)
        self._update_game_tool_visibility(new_mode)

        # Create LCU lobby for selected game mode
        try:
            from services.queue_manager import resolve_queue_id
            qid = resolve_queue_id(new_mode, self.lcu)
        except Exception:
            qid = self._get_queue_id_for_mode(new_mode)

        if create_lobby and qid and self.lcu and getattr(self.lcu, "is_connected", False):
            def _create_lobby_thread():
                try:
                    # If in a friend's lobby, leave it and apply 5-minute cooldown
                    if hasattr(self, "automation") and self.automation:
                        self.automation.leave_friend_lobby_and_cooldown()
                    else:
                        self.lcu.request("DELETE", "/lol-lobby/v2/lobby", silent=True)
                    time.sleep(0.2)
                    res = self.lcu.request("POST", "/lol-lobby/v2/lobby", data={"queueId": qid})
                    if res and res.status_code in [200, 201, 204]:
                        Logger.info("Lobby", f"Successfully joined {new_mode} lobby (queue {qid})")
                    else:
                        Logger.debug("Lobby", f"Lobby create response: {res.status_code if res else 'None'}")
                except Exception as e:
                    Logger.debug("Lobby", f"Failed to create lobby for {new_mode}: {e}")
            threading.Thread(target=_create_lobby_thread, daemon=True).start()

    def _on_lobby_event(self, lobby_data):
        if not self.winfo_exists() or not lobby_data:
            return
            
        queue_id = lobby_data.get("gameConfig", {}).get("queueId")
        if not queue_id:
            return
            
        try:
            queue_id = int(queue_id)
        except ValueError:
            return
            
        try:
            from services.queue_manager import resolve_mode_name
            detected_mode = resolve_mode_name(queue_id, self.lcu)
        except Exception:
            detected_mode = None

        if detected_mode:
            current_mode = self.config.get("aram_mode", "ARAM")
            if detected_mode != current_mode:
                self.after(0, lambda: self._on_mode_change(detected_mode, create_lobby=False))

    # ── Handlers ──
    def _on_account_switch_finished(self, result=None):
        """EventBus (worker thread): a switch ended - drop the old account's view."""
        if result is not None and not getattr(result, "ok", False):
            return
        try:
            EventBus.invoke_thread_safe(self, self.reset_client_scope)
        except Exception as exc:
            Logger.debug("AppSidebar", "_on_account_switch_finished suppressed an error", exc=exc)

    def reset_client_scope(self):
        """Forget everything tied to the previous League session or account.

        Without this the header kept "Client not running / Offline" after a
        reconnect (phase dedup saw None -> None and never repainted) and the
        friend list kept the previous account's friends.
        """
        try:
            if not self.winfo_exists():
                return
        except Exception:
            return
        lcu = getattr(self, "lcu", None) or getattr(self.master, "lcu", None)
        connected = bool(lcu is not None and getattr(lcu, "is_connected", False) is True)
        self._last_ui_phase = None
        self._current_game_phase = "None"
        try:
            self._stop_local_queue_timer()
        except Exception as exc:
            Logger.debug("AppSidebar", "reset_client_scope timer suppressed an error", exc=exc)
        try:
            self._set_header_state("idle" if connected else "offline")
        except Exception as exc:
            Logger.debug("AppSidebar", "reset_client_scope header suppressed an error", exc=exc)
        fl = getattr(self, "friend_list", None)
        if fl is not None and hasattr(fl, "reset_for_new_session"):
            try:
                fl.reset_for_new_session(fetch=connected)
            except Exception as exc:
                Logger.debug("AppSidebar", "reset_client_scope friends suppressed an error", exc=exc)

    def on_lcu_connection_changed(self, connected: bool):
        """Handles LCU connection state changes (incl. a new session while connected)."""
        if not self.winfo_exists(): return
        self.reset_client_scope()
        if connected:
            if not getattr(self, "_update_queues_in_flight", False):
                self._update_queues_in_flight = True

                def _update_queues_bg():
                    try:
                        from services.queue_manager import update_available_lobby_types
                        groups = update_available_lobby_types(self.lcu)
                        if hasattr(self, "session_header") and self.session_header.winfo_exists():
                            self.after(0, lambda: self.session_header.update_available_modes(groups))
                    except Exception as e:
                        Logger.debug("UI", f"Error updating queues: {e}")
                    finally:
                        self._update_queues_in_flight = False

                threading.Thread(target=_update_queues_bg, daemon=True).start()
        else:
            self._hide_quick_actions()
            self._stop_local_queue_timer()
            
            self._set_header_state("offline")

        # Show/hide accounts tool and launch button based on login state
        self.update_accounts_tool_visibility(lcu_connected=connected)

        # Refresh loot inventory when client comes online
        if connected and getattr(self, "loot_tool", None):
            try:
                self.after(400, self.loot_tool.refresh)
            except Exception as exc:
                Logger.debug("AppSidebar", "on_lcu_connection_changed suppressed an error", exc=exc)

    # One palette for every client phase shown in the session header (#15).
    # Text colours all clear 4.5:1 on the card; gold stays the only accent,
    # green/amber/red are reserved for "needs attention / good news" states.
    HEADER_STATES = {
        "offline":      ("Client not running", "○ Offline",          "#A0A7B4", "#8A93A0", 0.0, None),
        "idle":         ("Queue idle",         "● Connected",        "#F0E6D2", "#2ECC71", 0.0, None),
        "ready":        ("Match found",        "● Accept now",       "#2ECC71", "#2ECC71", 1.0, "#2ECC71"),
        "champ_select": ("Champ select",       "● Drafting",         "#F0E6D2", "#C8AA6E", 1.0, "#C8AA6E"),
        "in_game":      ("In game",            "● Playing",          "#F0E6D2", "#A0A7B4", 0.0, None),
        "post_game":    ("Post-game",          "● Waiting for stats", "#F0E6D2", "#E0A43A", 0.0, None),
        "reconnect":    ("Game disconnected",  "● Reconnect",        "#FF6B6B", "#FF6B6B", 0.0, None),
    }

    def _set_header_state(self, key: str):
        """Apply one HEADER_STATES entry to the session header labels."""
        title, status, title_col, status_col, progress, bar_col = self.HEADER_STATES[key]
        self.time_label.configure(text=title, text_color=title_col)
        self.estimate_label.configure(text=status, text_color=status_col)
        self.progress_bar.set(progress)
        self.progress_bar.configure(progress_color=bar_col or get_color("colors.accent.gold", "#C8AA6E"))

    def _champ_select_state(self):
        container = getattr(self.master, "container", None)
        manager = getattr(container, "state_manager", None)
        try:
            return manager.state.champ_select if manager is not None else None
        except Exception:
            return None

    def _refresh_draft_status(self):
        """Header line during the draft: whose turn and the time left."""
        cs = self._champ_select_state()
        if cs is None or not getattr(cs, "active", False):
            return
        try:
            from services.draft.status import draft_status
            text, my_turn = draft_status(cs)
            color = get_color("colors.accent.gold", "#C8AA6E") if my_turn else get_color("colors.text.muted")
            self.estimate_label.configure(text=text, text_color=color)
        except Exception as exc:
            Logger.debug("AppSidebar", "draft status refresh failed", exc=exc)

    def set_power_state(self, state: bool):
        """Pure visual/logical toggle without user-cancel side effects."""
        if getattr(self, "power_state", None) == state: return
        self.power_state = state
        try:
            self.var_power.set(state)
        except Exception as e:
            from utils.logger import Logger  # type: ignore
            Logger.debug("UI", f"State sync error: {e}")

        if hasattr(self, "btn_power_status") and self.btn_power_status.winfo_exists():
            from ui.components.session_header import style_power_button
            style_power_button(self.btn_power_status, state)

        if self.toggle_callback:
            self.toggle_callback(self.power_state)

    def _on_power_click(self):
        """User clicks power button (may cancel search if active)."""
        if hasattr(self, "var_power"):
            new_state = self.var_power.get()
        else:
            new_state = not getattr(self, "power_state", False)
            
        self.set_power_state(new_state)

        if self.toggle_callback:
            def _check_and_cancel():
                state_req = self.lcu.request("GET", "/lol-lobby/v2/lobby/matchmaking/search-state")
                state_data = state_req.json() if state_req and state_req.status_code == 200 else {}
                
                if state_data.get("searchState") == "Searching":
                    self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                    self.after(0, lambda: self.update_action_log("Matchmaking Cancelled."))
                    if getattr(self, "power_state", False):
                        self.after(0, lambda: self.set_power_state(False))
            threading.Thread(target=_check_and_cancel, daemon=True).start()

    def _get_queue_id_for_mode(self, mode: str) -> int:
        """Dynamically resolve the queue ID from the client via QueueManager."""
        try:
            from services.queue_manager import resolve_queue_id
            return resolve_queue_id(mode, self.lcu)
        except Exception as exc:
            Logger.debug("AppSidebar", "_get_queue_id_for_mode suppressed an error", exc=exc)
            return 450

    #: Gameflow phases in which the client owns the lobby and will refuse to
    #: make a new one. "Lobby" and "None" are the two it will accept.
    PHASES_WITHOUT_A_LOBBY = {
        "ChampSelect": "Can't queue: you're in champ select.",
        "ReadyCheck": "Can't queue: there's a ready check open.",
        "InProgress": "Can't queue: a game is still running.",
        "Reconnect": "Can't queue: the client wants you to reconnect to a game.",
        "WaitingForStats": "Can't queue: the previous game is still finishing.",
        "PreEndOfGame": "Can't queue: the honour screen is still open.",
        "EndOfGame": "Can't queue: the post-game screen is still open.",
        "Matchmaking": "Already searching.",
    }

    def _phase_blocking_a_lobby(self):
        """The reason a lobby cannot be created now, or None if it can.

        Asked before any lobby call, because the failure this prevents is
        expensive and silent: HTTP 500, retried three times as though it were
        transient, then a 400 from the search that follows.
        """
        try:
            res = self.lcu.request("GET", "/lol-gameflow/v1/gameflow-phase", silent=True)
            if not res or res.status_code != 200:
                return None          # unknown: let the call through and report honestly
            phase = res.json()
        except Exception as exc:
            Logger.debug("AppSidebar", "Could not read the gameflow phase", exc=exc)
            return None
        if isinstance(phase, str):
            return self.PHASES_WITHOUT_A_LOBBY.get(phase)
        return None

    @staticmethod
    def _lobby_refusal_message(mode, code) -> str:
        """Say what the client actually refused, not just that something failed."""
        if code is None:
            return "Can't queue: no answer from the League Client."
        if code == 500:
            return "The client refused the {} lobby. Close any game or draft first.".format(mode)
        if code in (400, 404):
            return "{} isn't available to queue for right now.".format(mode)
        return "Couldn't create the {} lobby (HTTP {}).".format(mode, code)

    @staticmethod
    def _search_refusal_message(res, mode: str = "") -> str:
        """Extract a specific, actionable refusal reason from the matchmaking search response."""
        from services.queue_manager import QueueManager
        return QueueManager.extract_search_refusal_reason(res, mode=mode)

    def _find_match(self):
        """Aggressive matchmaking: Stay in the lobby tab, just change the queue."""
        if not self.lcu:
            return

        if getattr(self, "_find_match_in_flight", False):
            Logger.debug("AppSidebar", "Find match already in flight; ignoring duplicate trigger.")
            return

        if not getattr(self.lcu, "is_connected", False) and not self.lcu.connect(silent=True):
            self.update_action_log("Can't queue: League Client is not connected.")
            return

        self._find_match_in_flight = True
        mode = self.config.get("aram_mode", "ARAM")
        self.update_action_log(f"Initiating {mode}...")

        try:
            from services.debug_tracker import DebugTracker
            DebugTracker.get_instance(self.config).record_action(
                action_name="find_match_clicked",
                outcome=f"Initiating {mode} matchmaking",
                details={"mode": mode},
                window=self
            )
        except Exception as exc:
            Logger.debug("AppSidebar", f"DebugTracker find_match hook suppressed: {exc}", exc=exc)

        def _execute_sync():
            import time

            try:
                # 0. A lobby cannot exist during a draft or a live game, and asking
                #    for one anyway is not a no-op: the client answers HTTP 500,
                #    the transport treats 5xx as transient and retries it three
                #    times, and the search that follows is then a guaranteed 400.
                #    A live log shows that whole sequence repeating while a match
                #    was in progress, with nothing on screen but "Matchmaking
                #    failed - check client".
                blocked = self._phase_blocking_a_lobby()
                if blocked:
                    self.after(0, lambda m=blocked: self.update_action_log(m))
                    return

                if not getattr(self.lcu, "is_connected", False) and not self.lcu.connect(silent=True):
                    self.after(0, lambda: self.update_action_log("Can't queue: League Client is not connected."))
                    return

                # 0b. If in a friend's lobby or auto-joined lobby, leave it and apply 5-min cooldown
                left_friend = False
                if hasattr(self, "automation") and self.automation:
                    left_friend = self.automation.leave_friend_lobby_and_cooldown()

                # 1. Check if already searching
                state_req = self.lcu.request("GET", "/lol-lobby/v2/lobby/matchmaking/search-state")
                state_data = state_req.json() if state_req and state_req.status_code == 200 else {}
                
                if state_data.get("searchState") == "Searching":
                    self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                    self.after(0, lambda: self.update_action_log("Matchmaking Cancelled."))
                    try:
                        from services.debug_tracker import DebugTracker
                        DebugTracker.get_instance(self.config).record_action(
                            action_name="matchmaking_cancelled",
                            outcome=f"Matchmaking cancelled for {mode}",
                            details={"mode": mode},
                            window=self
                        )
                    except Exception as exc:
                        Logger.debug("AppSidebar", f"DebugTracker cancel hook suppressed: {exc}", exc=exc)
                    if getattr(self, "power_state", False):
                        self.after(0, self._on_power_click)
                    return

                # 2. Resolve Queue ID
                target_q_id = self._get_queue_id_for_mode(mode)

                # 3. Check current lobby
                lobby_req = self.lcu.request("GET", "/lol-lobby/v2/lobby")
                in_lobby = lobby_req and lobby_req.status_code == 200

                should_create = True

                if in_lobby and not left_friend:
                    try:
                        data = lobby_req.json()
                        current_q = data.get("gameConfig", {}).get("queueId")
                        local_member = data.get("localMember", {})
                        is_leader = local_member.get("isLeader", True)
                        members = data.get("members", [])

                        # Only stay in current lobby if we are sole member / leader and queue matches
                        if current_q == target_q_id and is_leader and len(members) <= 1:
                            should_create = False
                        else:
                            self.lcu.request(
                                "DELETE", "/lol-lobby/v2/lobby/matchmaking/search"
                            )
                            time.sleep(0.3)
                            self.lcu.request("DELETE", "/lol-lobby/v2/lobby")
                            time.sleep(0.3)
                    except Exception:
                        should_create = True

                if should_create:
                    created = self.lcu.request(
                        "POST", "/lol-lobby/v2/lobby", {"queueId": target_q_id}
                    )
                    code = getattr(created, "status_code", None)
                    if code not in (200, 201, 204):
                        # The response used to be discarded entirely, so a refused
                        # lobby still fell through to the search below and the user
                        # was told "check client" with nothing saying what to check.
                        if code is None:
                            Logger.warning(
                                "Lobby",
                                "Could not create the {} lobby (queue {}): transport connection failure (no response from client)".format(
                                    mode, target_q_id
                                ),
                            )
                        else:
                            Logger.warning(
                                "Lobby",
                                "Could not create the {} lobby (queue {}): HTTP {}".format(
                                    mode, target_q_id, code
                                ),
                            )
                        message = self._lobby_refusal_message(mode, code)
                        self.after(0, lambda m=message: self.update_action_log(m))
                        return
                    time.sleep(0.8)

                # 4. Preflight Lobby Readiness
                lobby_check = self.lcu.request("GET", "/lol-lobby/v2/lobby")
                if not lobby_check or getattr(lobby_check, "status_code", 0) != 200:
                    fail_msg = f"Can't start matchmaking ({mode}): unable to verify lobby state."
                    self.after(0, lambda m=fail_msg: self.update_action_log(m))
                    Logger.warning(
                        "Matchmaking",
                        f"Cannot start matchmaking ({mode}): lobby check failed (status={getattr(lobby_check, 'status_code', None)})."
                    )
                    return
                try:
                    v_data = lobby_check.json()
                    if not v_data.get("canStartActivity", True):
                        fail_msg = f"Can't start matchmaking ({mode}): lobby requirements or restrictions not met."
                        self.after(0, lambda m=fail_msg: self.update_action_log(m))
                        Logger.warning(
                            "Matchmaking",
                            f"Cannot start matchmaking ({mode}): lobby canStartActivity is False."
                        )
                        return
                    local_member = v_data.get("localMember", {})
                    if not local_member.get("isLeader", True):
                        fail_msg = f"Can't start matchmaking ({mode}): player is not lobby leader."
                        self.after(0, lambda m=fail_msg: self.update_action_log(m))
                        Logger.warning(
                            "Matchmaking",
                            f"Cannot start matchmaking ({mode}): local player is not lobby leader."
                        )
                        return
                except Exception as exc:
                    Logger.debug("AppSidebar", f"Failed to check lobby readiness: {exc}")
                    fail_msg = f"Can't start matchmaking ({mode}): unable to verify lobby readiness state."
                    self.after(0, lambda m=fail_msg: self.update_action_log(m))
                    return

                # 5. Start Search
                res = self.lcu.request("POST", "/lol-lobby/v2/lobby/matchmaking/search")
                
                def _update_ui():
                    if res and res.status_code in [200, 204]:
                        self.update_action_log(f"Searching ({mode})...")
                        self.set_power_state(True)
                        try:
                            from services.debug_tracker import DebugTracker
                            DebugTracker.get_instance(self.config).record_action(
                                action_name="queue_search_started",
                                outcome=f"Queue search started ({mode})",
                                details={"mode": mode, "status_code": res.status_code},
                                window=self
                            )
                        except Exception as exc:
                            Logger.debug("AppSidebar", f"DebugTracker queue start hook suppressed: {exc}", exc=exc)
                    else:
                        fail_msg = self._search_refusal_message(res, mode)
                        self.update_action_log(fail_msg)
                        Logger.warning(
                            "Matchmaking",
                            f"Matchmaking search failed ({mode}): {fail_msg} (status={getattr(res, 'status_code', None)})"
                        )
                        try:
                            from services.debug_tracker import DebugTracker
                            DebugTracker.get_instance(self.config).record_action(
                                action_name="queue_search_failed",
                                outcome=fail_msg,
                                details={"mode": mode, "status_code": getattr(res, "status_code", None)},
                                window=self
                            )
                        except Exception as exc:
                            Logger.debug("AppSidebar", f"DebugTracker queue fail hook suppressed: {exc}", exc=exc)

                self.after(0, _update_ui)
            finally:
                self._find_match_in_flight = False

        threading.Thread(target=_execute_sync, daemon=True).start()

    #: One quick-toggle icon's footprint: the button plus its padding.
    QUICK_ICON_SIZE = 26
    QUICK_ICON_PAD = 2

    def _quick_icon_cell(self) -> int:
        """One icon's real footprint, measured rather than assumed.

        CustomTkinter applies its own widget scaling, so a button asked for
        26px is not 26px on every machine. Measuring the button we actually
        built is the difference between a column count that fits and one that
        is off by a pixel per icon — which, at nine icons, is a whole icon.
        """
        widgets = getattr(self, "_quick_icon_widgets", None) or {}
        for entry in widgets.values():
            button = entry.get("btn")
            if button is None:
                continue
            try:
                width = max(button.winfo_reqwidth(), button.winfo_width())
            except Exception:
                width = 0
            if width > 1:
                return width + 2 * self.QUICK_ICON_PAD
        return self.QUICK_ICON_SIZE + 2 * self.QUICK_ICON_PAD

    def _quick_icon_columns(self, available: int) -> int:
        """How many icons fit across `available` pixels. At least one."""
        return max(1, int(available) // self._quick_icon_cell())

    def _reflow_quick_icons(self, _event=None):
        """Lay the quick toggles out on as many rows as they need.

        Called on every resize of the bar, because the sidebar can be widened
        and the row should use the space rather than staying at whatever count
        it computed first.
        """
        bar = getattr(self, "quick_icon_bar", None)
        widgets = getattr(self, "_quick_icon_widgets", None)
        if not bar or not widgets:
            return
        try:
            if not bar.winfo_exists():
                return
            available = bar.winfo_width()
        except Exception as exc:
            Logger.debug("AppSidebar", "Could not measure the icon bar", exc=exc)
            return
        if available <= 1:
            # Before the first layout pass Tk reports 1px. Ask again once it
            # has settled instead of computing a column count from nothing.
            bar.after(50, self._reflow_quick_icons)
            return

        columns = self._quick_icon_columns(available)
        if columns == getattr(self, "_quick_icon_columns_used", None):
            return
        self._quick_icon_columns_used = columns

        # No column weights. A weighted column shares out the frame's width,
        # and when the frame itself is squeezed that shrinks the buttons —
        # 26px icons rendered at 18px. Icons keep their size; the row count
        # gives way instead. Same rule as the champion grid.
        for index in range(len(widgets) + 1):
            bar.grid_columnconfigure(index, weight=0, uniform="")

        position = 0
        for entry in widgets.values():
            button = entry.get("btn")
            if button is None:
                continue
            # Icons can be hidden individually from Settings, and a hidden one
            # must not leave a hole in the grid.
            if not bool(self.config.get("show_icon_{}".format(entry["key"]), True)):
                button.grid_remove()
                continue
            button.grid(
                row=position // columns, column=position % columns,
                padx=self.QUICK_ICON_PAD, pady=self.QUICK_ICON_PAD,
            )
            position += 1

    def _build_quick_automation_icon_bar(self):
        """Creates the row of quick automation toggle icons below the Find Match button."""
        if not hasattr(self, "quick_icon_bar") or not self.quick_icon_bar:
            return

        from PIL import ImageOps, ImageEnhance

        items = [
            ("auto_accept", "Auto Accept", self.var_accept, self._on_toggle_accept, "2420", "item"),
            ("priority_picker", "ARAM Picker", self.var_priority, self._on_toggle_priority, "2010", "item"),
            ("auto_join", "Friend Auto-Join", self.var_auto_join, self._on_toggle_auto_join, "3109", "item"),
            ("auto_honor", "Auto Honor", self.var_auto_honor, self._on_toggle_auto_honor, "3105", "item"),
            ("skip_stats", "Skip Stats", self.var_skip_stats, self._on_toggle_skip_stats, "3111", "item"),
            ("auto_save_replays", "Auto Replays", self.var_auto_save_replays, self._on_toggle_auto_save_replays, "3363", "item"),
            ("auto_skin", "Auto Select Skin", self.var_auto_skin, self._on_toggle_auto_skin, "3157", "item"),
        ]

        self._quick_icon_widgets = {}

        for key, label, var, cmd, icon_id, icon_type in items:
            btn = ctk.CTkButton(
                self.quick_icon_bar,
                text="",
                width=26,
                height=26,
                corner_radius=6,
                fg_color="#12171F",
                border_width=1,
                border_color="#1B222C",
                hover_color="#253245",
                cursor="hand2"
            )
            # Placed by `_reflow_quick_icons()` below, not packed here.
            # `pack(side="left")` fitted seven of the nine into the 260px bar,
            # squeezed the eighth to 20px and gave the ninth — Auto-Ban — a
            # width of 1px at x=0, i.e. no way to reach it at all. Tk shrinks
            # and then drops rather than complaining, which is why nothing
            # ever reported it.

            entry = {
                "key": key,
                "label": label,
                "var": var,
                "cmd": cmd,
                "btn": btn,
                "color_img": None,
                "gray_img": None,
                "tooltip": None
            }
            self._quick_icon_widgets[key] = entry

            def _make_handler(v=var, c=cmd):
                def _handle():
                    v.set(not v.get())
                    c()
                    self._update_all_quick_icons()
                return _handle

            btn.configure(command=_make_handler())
            entry["tooltip"] = CTkTooltip(btn, f"{label}: {'ON' if var.get() else 'OFF'}\nClick to toggle")

            def _make_on_loaded(e=entry):
                def _on_loaded(ctk_img):
                    e["color_img"] = ctk_img
                    try:
                        pil_light = ctk_img._light_image if hasattr(ctk_img, '_light_image') else None
                        if pil_light:
                            gray_pil = ImageOps.grayscale(pil_light).convert("RGBA")
                            gray_pil = ImageEnhance.Brightness(gray_pil).enhance(0.35)
                            e["gray_img"] = ctk.CTkImage(gray_pil, size=(18, 18))
                    except Exception:
                        e["gray_img"] = None
                    self._update_quick_icon_entry(e)
                return _on_loaded

            if self.assets and icon_id:
                self.assets.get_icon_async(
                    icon_type,
                    icon_id,
                    _make_on_loaded(),
                    size=(18, 18),
                    widget=btn
                )

            self._update_quick_icon_entry(entry)

        # Place them now, and again whenever the bar's width changes.
        self._quick_icon_columns_used = None
        self._reflow_quick_icons()
        try:
            self.quick_icon_bar.bind("<Configure>", self._reflow_quick_icons, add="+")
        except Exception as exc:
            Logger.debug(
                "AppSidebar", "Could not watch the icon bar for resizes", exc=exc,
            )

    def _update_quick_icon_entry(self, entry):
        """Updates a single quick icon button appearance based on its current ON/OFF state and visibility config."""
        if not entry or not entry.get("btn") or not entry["btn"].winfo_exists():
            return

        key = entry["key"]
        show_icon = bool(self.config.get(f"show_icon_{key}", True))
        btn = entry["btn"]

        # Placement is `_reflow_quick_icons()`'s job, not this method's.
        # This used to `pack()` the button here while the build loop had also
        # packed it — two geometry managers for one widget, and the reason a
        # row of nine 26px icons silently lost its last two in a 260px bar.
        if not show_icon:
            btn.grid_remove()
            self._quick_icon_columns_used = None
            self._reflow_quick_icons()
            return

        if not bool(btn.winfo_manager()):
            self._quick_icon_columns_used = None
            self._reflow_quick_icons()

        is_on = entry["var"].get()
        label = entry["label"]

        if is_on:
            btn.configure(
                fg_color="#1E2A3A",
                border_color="#C8AA6E",
                border_width=1,
                image=entry.get("color_img")
            )
        else:
            btn.configure(
                fg_color="#10141C",
                border_color="#1B222C",
                border_width=1,
                image=entry.get("gray_img") or entry.get("color_img")
            )

        if entry.get("tooltip") and hasattr(entry["tooltip"], "configure"):
            try:
                state_str = "ON" if is_on else "OFF"
                entry["tooltip"].configure(text=f"{label} — {state_str}\nClick to toggle")
            except Exception as exc:
                Logger.debug("AppSidebar", "_update_quick_icon_entry suppressed an error", exc=exc)

    def _update_all_quick_icons(self):
        """Refreshes all quick icon buttons to match current config/variable states."""
        if hasattr(self, "_quick_icon_widgets"):
            for entry in self._quick_icon_widgets.values():
                self._update_quick_icon_entry(entry)

    def _on_toggle_accept(self):
        self.config.set("auto_accept", self.var_accept.get())
        self._update_all_quick_icons()

    def _on_toggle_priority(self):
        cfg = self.config.get("priority_picker", {})
        cfg["enabled"] = self.var_priority.get()
        self.config.set("priority_picker", cfg)
        self._update_all_quick_icons()

    def _on_toggle_auto_join(self):
        self.config.set("auto_join_enabled", self.var_auto_join.get())
        if hasattr(self, "automation") and self.automation:
            self.automation.reset_auto_join_cooldowns()
        self._update_all_quick_icons()

    def set_replay_saver(self, saver):
        """Share the engine's saver so the settings row shows its status."""
        current = getattr(self, "replay_saver", None)
        if current is saver:
            return
        self.replay_saver = saver
        if saver is None:
            return
        saver.add_listener(self._on_replay_status)
        if getattr(saver, "last_message", ""):
            self._on_replay_status(saver.last_message, bool(getattr(saver, "last_error", False)))

    def _get_replay_saver(self):
        saver = getattr(self, "replay_saver", None)
        if saver is not None:
            return saver
        engine = getattr(getattr(self, "master", None), "automation", None)
        saver = getattr(engine, "replay_saver", None)
        if saver is not None:
            self.set_replay_saver(saver)
        return saver

    def _run_on_ui(self, callback):
        """Run ``callback`` on the UI thread.

        The replay worker is a background thread. Tk rejects ``after`` from
        any thread but the one running the main loop, so the result goes
        through the app's existing UI queue when there is one.
        """
        ui_queue = getattr(getattr(self, "master", None), "_ui_queue", None)
        if ui_queue is not None:
            ui_queue.put(callback)
            return
        try:
            self.after(0, callback)
        except Exception:
            callback()

    def _on_replay_status(self, message, is_error=False):
        """Settings-row status. Marshalled onto the UI thread."""
        def _apply():
            row = getattr(self, "row_replay_recent", None)
            if row is None:
                return
            try:
                if not self.winfo_exists():
                    return
            except Exception:
                return
            row.set_loading(False)
            row.set_status(message, is_error=bool(is_error))

        self._run_on_ui(_apply)

    def _on_download_recent_replays(self):
        row = getattr(self, "row_replay_recent", None)
        saver = self._get_replay_saver()
        if saver is None:
            if row is not None:
                row.set_status("Replay saver isn't available.", is_error=True)
            return
        if row is not None:
            row.set_loading(True, "Checking...")
            row.set_status("Checking recent games…")
        if not saver.download_recent():
            if row is not None:
                row.set_loading(False)
                row.set_status("A replay download is already running.")

    def _refresh_replay_folder(self):
        """One lookup of the client's replay directory. Not a poll."""
        if getattr(self, "_current_game_phase", "") == "InProgress":
            return
        label = getattr(self, "lbl_replay_folder", None)
        if label is None:
            return
        saver = self._get_replay_saver()
        if saver is None:
            return

        def _work():
            try:
                path = saver.replay_folder()
            except Exception as exc:
                Logger.debug("AppSidebar", "Replay folder lookup failed.", exc=exc)
                path = ""

            def _show():
                try:
                    if not self.winfo_exists():
                        return
                except Exception:
                    return
                text = (
                    f"Replay folder: {path}"
                    if path
                    else "Replay folder shows when League is open."
                )
                try:
                    label.configure(text=text)
                except Exception as exc:
                    Logger.debug("AppSidebar", "Replay folder label failed.", exc=exc)

            self._run_on_ui(_show)

        # One request, only when Settings is opened. With the app's UI queue
        # it stays off the UI thread; without one (tests) it runs here.
        ui_queue = getattr(getattr(self, "master", None), "_ui_queue", None)
        if ui_queue is None:
            _work()
        else:
            threading.Thread(target=_work, name="ReplayFolder", daemon=True).start()

    def _on_toggle_auto_honor(self):
        self.config.set("auto_honor_enabled", self.var_auto_honor.get())
        self._update_all_quick_icons()

    def _on_toggle_skip_stats(self):
        self.config.set("skip_stats_enabled", self.var_skip_stats.get())
        self._update_all_quick_icons()

    def _on_toggle_auto_save_replays(self):
        from core.config_keys import AUTO_SAVE_REPLAYS
        self.config.set(AUTO_SAVE_REPLAYS, bool(self.var_auto_save_replays.get()))
        self._update_all_quick_icons()
        
    def _on_toggle_auto_runes(self):
        self.config.set("auto_runes_enabled", self.var_auto_runes.get())
        self._update_all_quick_icons()

    def _on_toggle_auto_skin(self):
        self.config.set("auto_random_skin", self.var_auto_skin.get())
        self._update_all_quick_icons()

    def _on_toggle_auto_add_played(self):
        self.config.set("aram_auto_add_played", self.var_auto_add_played.get())
        self._update_all_quick_icons()

    def _on_toggle_auto_ban(self):
        self.config.set("auto_ban_enabled", self.var_auto_ban.get())
        self._update_all_quick_icons()

    def _refresh_master_summary(self):
        """'5 of 7 on' under the master switch, so its state is never a guess."""
        lbl = getattr(self, "_master_summary", None)
        rows = getattr(self, "_automation_rows", [])
        if lbl is None or not rows:
            return
        try:
            on = sum(1 for _k, v, _r in rows if v.get())
            if not self.var_master.get():
                lbl.configure(text="Paused — all automations off")
            else:
                lbl.configure(text=f"{on} of {len(rows)} on")
        except Exception as exc:
            Logger.debug("AppSidebar", "_refresh_master_summary suppressed an error", exc=exc)

    def _on_master_toggle(self):
        """Master switch: toggle all automations on or off."""
        master_on = self.var_master.get()
        
        if master_on:
            # Restore saved states
            self._master_label.configure(text_color=get_color("colors.text.primary", "#F0E6D2"))
            for key, var, row in self._automation_rows:
                saved = self._automation_saved_states.get(key)
                if saved is not None:
                    var.set(saved)
                row.set_enabled(True)
                row._update_icon_state()
            # Persist each restored state
            self._on_toggle_accept()
            self._on_toggle_priority()
            self._on_toggle_auto_join()
            self._on_toggle_auto_honor()
            self._on_toggle_skip_stats()
            self._on_toggle_auto_save_replays()
            self._on_toggle_auto_skin()
            self._on_toggle_auto_add_played()
        else:
            # Save current states then turn all off
            self._master_label.configure(text_color="#A0A7B4")
            for key, var, row in self._automation_rows:
                self._automation_saved_states[key] = var.get()
                var.set(False)
                row.set_enabled(False)
                row._update_icon_state()
            self._update_all_quick_icons()
            # Persist the off states
            self._on_toggle_accept()
            self._on_toggle_priority()
            self._on_toggle_auto_join()
            self._on_toggle_auto_honor()
            self._on_toggle_skip_stats()
            self._on_toggle_auto_save_replays()
            self._on_toggle_auto_skin()
            self._on_toggle_auto_add_played()

    def _open_editor(self, automation_key):
        """Open the automation parameter editor popup."""
        if automation_key == "auto_ban":
            self._open_ban_list_window()
            return
        if automation_key == "priority_picker":
            self._open_aram_list_window()
            return
        from ui.components.automation_editor import AutomationEditor
        AutomationEditor(self, automation_key, self.config, assets=self.assets)

    def _open_aram_list_window(self):
        """Open the standalone ARAM Priority List popup window."""
        from ui.components.aram_list_window import AramListWindow
        AramListWindow.open_window(self.winfo_toplevel(), self.config, self.assets)

    def _open_ban_list_window(self):
        """Open the Auto-Ban champion list editor (same UX as ARAM list)."""
        from ui.components.ban_list_window import BanListWindow
        BanListWindow.open_window(self.winfo_toplevel(), self.config, self.assets)

    def _toggle_inline_panel(self, key, parent_card):
        """Toggle inline sub-panel frame directly below an automation item (accordion rule)."""
        if getattr(self, "_active_inline_key", None) == key:
            if key in self._inline_subpanels and self._inline_subpanels[key].winfo_exists():
                self._inline_subpanels[key].pack_forget()
            self._active_inline_key = None
            return

        # Single active window accordion rule: collapse any open sub-panel
        if getattr(self, "_active_inline_key", None) and self._active_inline_key in self._inline_subpanels:
            old_panel = self._inline_subpanels[self._active_inline_key]
            if old_panel and old_panel.winfo_exists():
                old_panel.pack_forget()

        # Build sub-panel if not already created
        if key not in self._inline_subpanels or not self._inline_subpanels[key].winfo_exists():
            panel = ctk.CTkFrame(
                parent_card,
                fg_color="#121824",
                corner_radius=6,
                border_width=1,
                border_color=get_color("colors.accent.gold", "#C8AA6E")
            )
            builder = getattr(self, f"_build_inline_{key}", None)
            if builder:
                builder(panel)
            else:
                ctk.CTkLabel(
                    panel,
                    text="No additional inline settings available.",
                    font=get_font("caption"),
                    text_color=get_color("colors.text.muted")
                ).pack(padx=12, pady=8)
            self._inline_subpanels[key] = panel

        # Pack inline sub-panel inside parent_card container
        self._inline_subpanels[key].pack(fill="x", padx=8, pady=(0, 8))
        self._active_inline_key = key

    def _on_status_submit(self, event=None):
        text = self.entry_status.get().strip()
        if not text:
            return
        engine = getattr(self.master, "automation", None)
        lcu = getattr(self, "lcu", None)
        if not engine or not (lcu is not None and getattr(lcu, "is_connected", False) is True):
            # #73: Enter used to do nothing at all with League closed.
            self.update_action_log("Start League to set status")
            return
        threading.Thread(target=lambda: engine.set_custom_status(text), daemon=True).start()

    def update_action_log(self, text):
        """Updates the action log."""
        if self.winfo_exists():
            self.lbl_action.configure(text=text)

    def _clear_action_log(self):
        if self.winfo_exists():
            self.lbl_action.configure(text=self.ACTION_LOG_IDLE)

    def _force_requeue(self):
        if self.lcu:
            if getattr(self, "_requeue_in_flight", False):
                Logger.debug("AppSidebar", "Requeue already in flight; ignoring duplicate trigger.")
                return
            self._requeue_in_flight = True
            def _execute():
                try:
                    self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                    time.sleep(0.3)
                    verify_lobby = self.lcu.request("GET", "/lol-lobby/v2/lobby")
                    if not verify_lobby or getattr(verify_lobby, "status_code", 0) != 200:
                        self.after(0, lambda: self.update_action_log("Cannot re-queue: lobby not found or unreachable."))
                        return
                    try:
                        v_json = verify_lobby.json()
                        if not v_json.get("canStartActivity", True):
                            self.after(0, lambda: self.update_action_log("Cannot re-queue: lobby not ready."))
                            return
                        local_member = v_json.get("localMember", {})
                        if not local_member.get("isLeader", True):
                            self.after(0, lambda: self.update_action_log("Cannot re-queue: player is not lobby leader."))
                            return
                    except Exception as exc:
                        Logger.debug("AppSidebar", f"Failed to check lobby readiness during requeue: {exc}")
                        self.after(0, lambda: self.update_action_log("Cannot re-queue: unable to verify lobby readiness state."))
                        return
                    res = self.lcu.request("POST", "/lol-lobby/v2/lobby/matchmaking/search")
                    if res and res.status_code in (200, 204):
                        self.after(0, lambda: self.update_action_log("Re-queued Matchmaking."))
                    else:
                        fail_msg = self._search_refusal_message(res)
                        self.after(0, lambda m=fail_msg: self.update_action_log(m))
                except Exception as e:
                    self.after(0, lambda e=e: self.update_action_log(f"Requeue error: {e}"))
                finally:
                    self._requeue_in_flight = False
            threading.Thread(target=_execute, daemon=True).start()

    _DODGE_ARM_MS = 3000
    _DODGE_ARMED_EDGE = "#E0574B"

    def _arm_dodge(self):
        """First Dodge click (#64): ask for a second one instead of quitting."""
        self._dodge_armed = True
        btn = self.dodge_button
        btn.configure(text="Click again to dodge", text_color="#FFB4AD")
        try:
            ctk.CTkFrame.configure(btn, fg_color=self._DODGE_ARMED_EDGE)
        except Exception as exc:
            Logger.debug("AppSidebar", "dodge arm colour suppressed an error", exc=exc)
        self._dodge_disarm_job = self.after(self._DODGE_ARM_MS, self._disarm_dodge)

    def _disarm_dodge(self):
        job = getattr(self, "_dodge_disarm_job", None)
        self._dodge_disarm_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception as exc:
                Logger.debug("AppSidebar", "dodge disarm timer already gone", exc=exc)
        if not getattr(self, "_dodge_armed", False):
            return
        self._dodge_armed = False
        btn = getattr(self, "dodge_button", None)
        if btn is None:
            return
        try:
            btn.configure(text="Dodge", text_color="#FF7A70")
            ctk.CTkFrame.configure(btn, fg_color="#B9473D")
        except Exception as exc:
            Logger.debug("AppSidebar", "dodge disarm suppressed an error", exc=exc)

    def _cancel_queue(self):
        """Leave matchmaking (#63). Same call the power button and Find Match use."""
        if not self.lcu:
            return
        if getattr(self, "_cancel_queue_in_flight", False):
            Logger.debug("AppSidebar", "Cancel queue already in flight; ignoring duplicate trigger.")
            return
        self._cancel_queue_in_flight = True

        def _execute():
            try:
                res = self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                if res is not None and getattr(res, "status_code", 0) in (200, 204):
                    self.after(0, lambda: self.update_action_log("Matchmaking Cancelled."))
                else:
                    self.after(0, lambda: self.update_action_log("Couldn't leave the queue - check the client."))
            except Exception as e:
                self.after(0, lambda e=e: self.update_action_log(f"Cancel queue error: {e}"))
            finally:
                self._cancel_queue_in_flight = False
        threading.Thread(target=_execute, daemon=True).start()

    def _force_dodge(self):
        if not getattr(self, "_dodge_armed", False):
            self._arm_dodge()
            return
        self._disarm_dodge()
        if self.lcu:
            if getattr(self, "_dodge_in_flight", False):
                Logger.debug("AppSidebar", "Dodge already in flight; ignoring duplicate trigger.")
                return
            self._dodge_in_flight = True
            self.update_action_log("Client exiting (Dodging)...")
            def _execute():
                try:
                    self.lcu.request("POST", "/process-control/v1/process/quit")
                except Exception as e:
                    self.after(0, lambda e=e: self.update_action_log(f"Dodge error: {e}"))
                finally:
                    self._dodge_in_flight = False
            threading.Thread(target=_execute, daemon=True).start()

    def _play_again(self):
        if self.lcu:
            if getattr(self, "_play_again_in_flight", False):
                Logger.debug("AppSidebar", "Play again already in flight; ignoring duplicate trigger.")
                return
            self._play_again_in_flight = True
            self.update_action_log("Playing again...")
            def _execute():
                try:
                    res = self.lcu.request("POST", "/lol-lobby/v2/play-again")
                    if res and res.status_code in [200, 204]:
                        self.after(0, lambda: self.update_action_log("Entered Lobby."))
                        if self.config.get("skip_stats_enabled", True) and hasattr(self, "automation") and self.automation:
                            self.automation._post_game_requeue_pending = True
                    else:
                        self.after(0, lambda: self.update_action_log("Play Again failed."))
                except Exception as e:
                    self.after(0, lambda e=e: self.update_action_log(f"Play Again error: {e}"))
                finally:
                    self._play_again_in_flight = False
            threading.Thread(target=_execute, daemon=True).start()

    def _show_play_again(self):
        if hasattr(self, "btn_find_match"):
            self.btn_find_match.pack_forget()
        if hasattr(self, "btn_launch_client") and bool(self.btn_launch_client.winfo_manager()):
            self.btn_launch_client.pack_forget()
        if hasattr(self, "quick_actions_frame"):
            self.quick_actions_frame.pack_forget()
        if hasattr(self, "play_again_button"):
            self._pack_phase_action(self.play_again_button)

    def _pack_phase_action(self, widget):
        """Pack the current phase action into Find Match's slot (#65).

        Find Match, Requeue + Cancel, Dodge and Play Again are the same "main
        action" in different phases, so they all sit above the quick-icon row
        instead of jumping below it once the phase changes.
        """
        bar = getattr(self, "quick_icon_bar", None)
        if bar is not None and bool(bar.winfo_manager()):
            widget.pack(fill="x", pady=0, before=bar)
        else:
            widget.pack(fill="x", pady=0)

    def _show_quick_actions(self, show_requeue: bool = True):
        """Reveal Requeue + Cancel (queue) or Dodge (champ select) in the phase-action slot."""
        if hasattr(self, "btn_launch_client") and bool(self.btn_launch_client.winfo_manager()):
            self.btn_launch_client.pack_forget()
        if hasattr(self, "quick_actions_frame"):
            if hasattr(self, "btn_find_match"):
                self.btn_find_match.pack_forget()
            if hasattr(self, "play_again_button"):
                self.play_again_button.pack_forget()
            
            self._disarm_dodge()
            if show_requeue:
                # Queue: Requeue + Cancel (#63). No Dodge — there is nothing to dodge yet.
                self.dodge_button.grid_remove()
                self.requeue_button.grid(row=0, column=0, padx=(0, 4), pady=0, sticky="ew")
                self.cancel_queue_button.grid(row=0, column=1, padx=(4, 0), pady=0, sticky="ew")
            else:
                self.requeue_button.grid_remove()
                self.cancel_queue_button.grid_remove()
                self.dodge_button.grid(row=0, column=0, columnspan=2, padx=0, pady=0, sticky="ew")
            self._pack_phase_action(self.quick_actions_frame)

    def _hide_quick_actions(self, show_find_match=True):
        """Hide Requeue, Cancel and Dodge when idle or in-game."""
        if hasattr(self, "quick_actions_frame"):
            self._disarm_dodge()
            self.requeue_button.grid_remove()
            self.cancel_queue_button.grid_remove()
            self.dodge_button.grid_remove()
            self.quick_actions_frame.pack_forget()
            
            if hasattr(self, "play_again_button"):
                self.play_again_button.pack_forget()
            
            if show_find_match and hasattr(self, "btn_find_match"):
                # Keep Find Match above the quick-icon row (pack order matters)
                self.btn_find_match.pack_forget()
                self._pack_phase_action(self.btn_find_match)
            elif not show_find_match and hasattr(self, "btn_find_match"):
                self.btn_find_match.pack_forget()

    def _start_local_queue_timer(self, time_in_queue, estimated_time):
        """Start or re-sync the local queue timer. Idempotent — won't restart if already running."""
        self._estimated_queue_time = estimated_time if estimated_time > 0 else 120

        # If the timer is already ticking, only re-sync if drift is extreme (>5s)
        if self._queue_timer_job is not None:
            drift = abs(self._current_queue_time - time_in_queue)
            if drift <= 5:
                return  # Timer is running fine, don't touch it
        
        self._stop_local_queue_timer()
        self._current_queue_time = time_in_queue
        self._tick_local_timer()

    def _tick_local_timer(self):
        if not self.winfo_exists():
            return

        mins = int(self._current_queue_time // 60)
        secs = int(self._current_queue_time % 60)
        time_str = f"Queue: {mins}:{secs:02d}"

        self.time_label.configure(text=time_str)

        est = self._estimated_queue_time
        if est > 0:
            est_mins = int(est // 60)
            est_secs = int(est % 60)
            self.estimate_label.configure(text=f"Est: {est_mins}:{est_secs:02d}", text_color=get_color("colors.text.muted"))

            progress = min(1.0, self._current_queue_time / est)
            self.progress_bar.set(progress)

            if self._current_queue_time > est:
                # Overtime: solid warning color, no pulsing
                self.progress_bar.configure(progress_color=get_color("colors.state.danger", "#ff4444"))
                self.time_label.configure(text_color=get_color("colors.state.danger", "#ff4444"))
                self.estimate_label.configure(text="Overtime!", text_color=get_color("colors.state.danger", "#ff4444"))
            else:
                self.progress_bar.configure(progress_color=get_color("colors.accent.gold", "#C8AA6E"))
                self.time_label.configure(text_color=get_color("colors.text.primary"))
        else:
            self.progress_bar.set(0)

        self._current_queue_time += 1
        self._queue_timer_job = self.after(1000, self._tick_local_timer)

    def _stop_local_queue_timer(self):
        if hasattr(self, "_queue_timer_job") and self._queue_timer_job is not None:
            self.after_cancel(self._queue_timer_job)
            self._queue_timer_job = None
        if hasattr(self, "progress_bar"):
            self.progress_bar.set(0)
            self.progress_bar.configure(progress_color=get_color("colors.accent.gold", "#C8AA6E"))
        if hasattr(self, "time_label"):
            self.time_label.configure(text_color=get_color("colors.text.primary"))

    def update_queue_state(self, phase, search_state):
        """Updates the queue state."""
        if not self.winfo_exists():
            return

        # Persist the current phase for game-tool visibility decisions
        self._current_game_phase = phase

        if phase and phase not in ("None", "Disconnected"):
            self.update_launch_client_visibility(lcu_connected=True)

        # Track the last phase we processed to avoid redundant resets
        prev_ui_phase = self._last_ui_phase

        if phase != prev_ui_phase and prev_ui_phase is not None and phase:
            try:
                from services.debug_tracker import DebugTracker
                DebugTracker.get_instance(self.config).record_action(
                    action_name="game_phase_change",
                    outcome=f"Phase changed: '{prev_ui_phase}' -> '{phase}'",
                    details={"prev_phase": prev_ui_phase, "new_phase": phase},
                    window=self
                )
            except Exception as exc:
                Logger.debug("AppSidebar", f"DebugTracker phase change hook suppressed: {exc}", exc=exc)

        if prev_ui_phase == "ChampSelect" and phase != "ChampSelect":
            try:
                from ui.components.aram_list_window import AramListWindow
                AramListWindow.clear_champ_select_state()
            except Exception as exc:
                Logger.debug("AppSidebar", "clear_champ_select_state suppressed an error", exc=exc)

        if phase == "Matchmaking" and search_state and search_state.get("searchState") == "Searching":
            time_in_queue = search_state.get("timeInQueue", 0)
            estimated_time = search_state.get("estimatedQueueTime", 0)
            self._start_local_queue_timer(time_in_queue, estimated_time)
            self._show_quick_actions()
            self._last_ui_phase = "Matchmaking"

        elif phase == "ReadyCheck":
            if prev_ui_phase != "ReadyCheck":
                self._stop_local_queue_timer()
                self._set_header_state("ready")
                self._hide_quick_actions(show_find_match=False)

                try:
                    from ui.components.toast import ToastManager
                    ToastManager.get_instance().show("Match found", icon="swords", duration=4000, theme="success")
                except Exception as e:
                    Logger.error("UI", f"Failed to show match found toast: {e}")
            self._last_ui_phase = "ReadyCheck"

        elif phase == "ChampSelect":
            if prev_ui_phase != "ChampSelect":
                self._stop_local_queue_timer()
                self._set_header_state("champ_select")
                self._show_quick_actions(show_requeue=False)
                if getattr(self, "friend_list", None) and hasattr(self.friend_list, "_expanded") and self.friend_list._expanded:
                    try:
                        if hasattr(self.friend_list, "collapse"):
                            self.friend_list.collapse()
                        elif hasattr(self.friend_list, "_toggle_collapse"):
                            self.friend_list._toggle_collapse()
                    except Exception as exc:
                        Logger.debug("AppSidebar", "Failed to collapse friend list in champ select", exc=exc)
            self._refresh_draft_status()
            self._last_ui_phase = "ChampSelect"

        elif phase == "InProgress":
            if prev_ui_phase != "InProgress":
                self._stop_local_queue_timer()
                self._set_header_state("in_game")
                self._hide_quick_actions(show_find_match=False)
            self._last_ui_phase = phase

        elif phase in ["EndOfGame", "PreEndOfGame", "WaitingForStats"]:
            if prev_ui_phase not in ["EndOfGame", "PreEndOfGame", "WaitingForStats"]:
                self._stop_local_queue_timer()
                self._set_header_state("post_game")
                self._hide_quick_actions(show_find_match=False)
                self._show_play_again()
            elif not getattr(self, "play_again_button", None) or not bool(self.play_again_button.winfo_manager()):
                self._hide_quick_actions(show_find_match=False)
                self._show_play_again()
            self._last_ui_phase = phase
            
        elif phase == "Reconnect":
            if prev_ui_phase != "Reconnect":
                self._stop_local_queue_timer()
                self._set_header_state("reconnect")
                self._hide_quick_actions(show_find_match=False)
            self._last_ui_phase = phase

        else:
            # Lobby / None
            if prev_ui_phase not in ["Lobby", "None"] or prev_ui_phase is None:
                self._stop_local_queue_timer()
                if getattr(self.master, "lcu", None) and self.master.lcu.is_connected:
                    self._set_header_state("idle")
                else:
                    self._set_header_state("offline")
                self._hide_quick_actions(show_find_match=True)
            self._last_ui_phase = phase

        self._current_game_phase = phase
        self._sync_champ_swap_phase(phase)

    def _sync_champ_swap_phase(self, phase):
        bar = getattr(self, "champ_swap_bar", None)
        set_phase = getattr(bar, "set_phase", None)
        if not callable(set_phase):
            return
        try:
            set_phase(phase)
        except Exception as exc:
            Logger.debug("AppSidebar", "champ swap phase update failed", exc=exc)

    def update_lobby_stats(self, team, bench, me=None, session=None):
        """Called from AutomationEngine during ChampSelect to show winrate stats."""
        if not self.winfo_exists(): return
        
        # Pass hovered champion to priority grid
        champ_id = me.get("championId", 0) if me else 0
        if hasattr(self, "priority_grid") and hasattr(self.priority_grid, "set_hovered_champion"):
            self.priority_grid.set_hovered_champion(champ_id)

        # Update ARAM list window live champion select highlights if active in ARAM or ARAM variant
        try:
            from ui.components.aram_list_window import AramListWindow
            queue_id = (session.get("queueId") or (session.get("gameConfig") or {}).get("queueId")) if session else None
            master = getattr(self, "master", None)
            if not queue_id and master and hasattr(master, "automation") and master.automation:
                queue_id = getattr(master.automation, "current_queue_id", None)
            game_mode = (session.get("gameConfig") or {}).get("gameMode", "").upper() if session else ""
            bench_enabled = session.get("benchEnabled", False) if session else False
            is_aram = bool(bench) or bench_enabled or (queue_id in {450, 2400, 1010}) or (game_mode in {"ARAM", "ARAM_MAYHEM", "KIWI", "ARURF"})

            if is_aram and team and getattr(self, "assets", None):
                bench_names = []
                for b in (bench or []):
                    bid = b.get("championId") if isinstance(b, dict) else b
                    if bid:
                        bname = self.assets.get_champ_name(bid)
                        if bname and bname != str(bid):
                            bench_names.append(bname)

                my_name = None
                if me:
                    mid = me.get("championId") or me.get("championPickIntent")
                    if mid:
                        mname = self.assets.get_champ_name(mid)
                        if mname and mname != str(mid):
                            my_name = mname

                team_names = []
                my_cell_id = me.get("cellId") if me else None
                for p in team:
                    if my_cell_id is not None and p.get("cellId") == my_cell_id:
                        continue
                    tid = p.get("championId") or p.get("championPickIntent")
                    if tid:
                        tname = self.assets.get_champ_name(tid)
                        if tname and tname != str(tid):
                            team_names.append(tname)

                AramListWindow.update_champ_select_state(bench_names, my_name, team_names)
            else:
                AramListWindow.clear_champ_select_state()
        except Exception as exc:
            Logger.debug("AppSidebar", "Failed updating ARAM champ select state", exc=exc)

        bar = getattr(self, "champ_swap_bar", None)
        apply_session = getattr(bar, "apply_session", None)
        if callable(apply_session):
            try:
                apply_session(session)
            except Exception as exc:
                Logger.debug("AppSidebar", "champ swap session update failed", exc=exc)

        if not hasattr(self, "stats_card"):
            return
            
        if not getattr(self, "scraper", None) or not getattr(self, "assets", None):
            self.stats_card.pack_forget()
            return

        # Clear existing content
        for child in self.stats_content.winfo_children():
            child.destroy()

        stats_found = False
        
        for p in team:
            c_id = p.get("championId", 0)
            if c_id == 0:
                c_id = p.get("championPickIntent", 0)
            
            if c_id > 0:
                c_name = self.assets.get_champ_name(c_id)
                if c_name:
                    wr = self.scraper.get_winrate(c_name)
                    # None means "not measured", not "zero". This was
                    # `if wr > 0`, which raised TypeError out of the Tk
                    # callback 78 times in one session and dropped the whole
                    # lobby stats panel every time.
                    if wr is not None and wr > 0:
                        stats_found = True
                        row = ctk.CTkFrame(self.stats_content, fg_color="transparent")
                        row.pack(fill="x", pady=2)
                        
                        is_me = me and p.get("cellId") == me.get("cellId")
                        name_color = get_color("colors.accent.blue", "#4da6ff") if is_me else get_color("colors.text.primary")
                        ctk.CTkLabel(row, text=c_name, font=get_font("caption", "bold"), text_color=name_color).pack(side="left")
                        
                        if wr >= 53.0: wr_color = get_color("colors.state.success", "#00C853")
                        elif wr >= 50.0: wr_color = get_color("colors.text.primary", "#F0E6D2")
                        else: wr_color = get_color("colors.state.danger", "#ff4444")
                        
                        ctk.CTkLabel(row, text=f"{wr:.1f}%", font=get_font("caption"), text_color=wr_color).pack(side="right")

        if stats_found:
            self.stats_card.pack(fill="x", pady=(0, SECTION_GAP), before=self.spacer)
        else:
            self.stats_card.pack_forget()


