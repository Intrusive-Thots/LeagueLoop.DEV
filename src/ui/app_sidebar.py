[... earlier output omitted: 1738 lines, 82397 characters dropped from the start ...]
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
            from core.aram_queue import is_aram_bench_session
            is_aram = bool(bench) or is_aram_bench_session(session, queue_id) or (game_mode in {"ARAM", "ARAM_MAYHEM", "KIWI", "ARURF"})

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


