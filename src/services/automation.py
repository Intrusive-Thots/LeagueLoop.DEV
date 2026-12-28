[... earlier output omitted: 1448 lines, 67842 characters dropped from the start ...]
        """Say why Auto Pick did nothing, in terms the user can act on."""
        priority_list = self.draft_engine.pick_priorities_for(session)

        if not priority_list:
            return "Draft: your priority list is empty, so Auto Pick has nothing to choose."

        hovered = [cid for cid in priority_list if cid in teammate_hovers]
        if hovered:
            names = ", ".join(
                self.assets.get_champ_name(cid) or str(cid) for cid in hovered
            )
            plural = "them" if len(hovered) > 1 else "it"
            return (
                f"Draft: Skipping pick {names} because a teammate is hovering {plural}."
            )

        return "Draft: no champion in your priority list is available."

    # ------------------------------------------------------- hover bookkeeping
    def _already_sent(self, action_id, champion_id) -> bool:
        """Have we already had this exact hover accepted for this action?

        The client is the wrong thing to ask. In ARAM it answers a hover PATCH
        with 204 and then reports the action's championId as 0 anyway, so
        "did it take?" cannot be read back out of the session. What we can know
        for certain is what we sent and whether the client accepted it.
        """
        return self._hovered_actions.get(action_id) == champion_id

    def _note_sent(self, action_id, champion_id) -> None:
        """Record an accepted hover. Only ever called after `_act` returns True."""
        self._hovered_actions[action_id] = champion_id

    def _already_locked(self, action_id) -> bool:
        """Have we already locked in this draft action?"""
        return action_id in self._locked_actions

    def _note_locked(self, action_id) -> None:
        """Record an action as locked."""
        self._locked_actions.add(action_id)

    def _perform_draft_assistant(self, session):
        me = self._get_local_player(session)
        if not me:
            return

        # No assigned position is normal, not a reason to stop: ARAM, blind
        # pick and most rotating modes never assign one. Returning here meant
        # the draft assistant did nothing at all in those modes — which is
        # every ARAM game. PriorityEngine already falls back to the general
        # list when the role is empty.
        assigned = (me.get("assignedPosition") or "").upper()
        
        # Find active action for me
        actions = session.get("actions", [])
        my_action = None
        for row in actions:
            for action in row:
                if (
                    action.get("actorCellId") == me.get("cellId")
                    and action.get("isInProgress")
                    and not action.get("completed")
                ):
                    my_action = action
                    break
            if my_action:
                break

        if not my_action:
            return

        action_type = my_action.get("type", "")
        action_id = my_action.get("id", 0)
        
        my_team = session.get("myTeam", [])
        banned_champ_ids = []
        for b in session.get("bannedChampions", []):
            if isinstance(b, dict): banned_champ_ids.append(b.get("championId", 0))
            else: banned_champ_ids.append(b)

        now = time.time()

        if action_type == "ban":
            my_cell_id = me.get("cellId")
            teammate_hovers = {
                champ_id
                for p in my_team
                if p.get("cellId") != my_cell_id
                for champ_id in (p.get("championPickIntent", 0), p.get("championId", 0))
                if champ_id > 0
            }
            
            # Ban candidates come from the same place the Bans screen writes,
            # via the same engine the UI previews with: PriorityEngine, keyed
            # by `core.config_keys`, working in champion **ids**.
            #
            # This block used to read `ban_{role}_1..3`, then `auto_ban_list`,
            # then `auto_ban_1..15` - three key families, none of which any
            # screen has ever written. It then resolved each entry through
            # `assets.name_to_id`, expecting champion *names*, while the UI
            # stores ids. Auto Ban could not ban anything.
            ban_candidates = []
            if self.config.get("auto_ban_enabled", False):
                try:
                    ban_candidates = self.draft_engine._get_ban_priorities_for_role(
                        assigned or ""
                    )
                except Exception as exc:
                    self._log(f"Draft: could not read your ban list ({exc})")
                    ban_candidates = []

                if not ban_candidates and not self._warned_empty_bans:
                    # Switched on with an empty list is a real state, and a
                    # silent one. Say it once rather than letting the phase
                    # pass with nothing happening.
                    self._warned_empty_bans = True
                    self._log("Draft: Auto Ban is on but your ban list is empty.")

            for ban_id in ban_candidates:
                ban_id = int(ban_id or 0)
                if ban_id <= 0:
                    continue
                ban_name = self.assets.get_champ_name(ban_id) or str(ban_id)

                if ban_id in banned_champ_ids:
                    continue
                if ban_id in teammate_hovers and self.config.get("auto_ban_respect_hovers", True):
                    self._log(f"Draft: Skipping ban {ban_name} because a teammate is hovering it.")
                    continue

                already_hovered = (
                    self._already_sent(action_id, ban_id)
                    or my_action.get("championId") == ban_id
                )
                if (not already_hovered
                        and (now - self._last_draft_action_time > 0.5)):
                    self._log(f"Draft: Hovering Ban {ban_name}")
                    if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                 {"championId": ban_id},
                                 what=f"Draft: hovered ban {ban_name}",
                                 champion_id=ban_id, role=assigned or "unassigned"):
                        self._note_sent(action_id, ban_id)
                    self._last_draft_action_time = now
                elif already_hovered and not self._already_locked(action_id):
                    # Committing a ban is gated on Auto Ban, not on Auto Lock
                    # In. They are separate decisions: someone who wanted bans
                    # handled but picks made by hand got a ban that hovered
                    # forever and was never spent.
                    if now - self._last_draft_action_time > 0.5:
                        self._log(f"Draft: Locking Ban {ban_name}")
                        if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                  {"championId": ban_id, "completed": True},
                                  what=f"Draft: banned {ban_name}",
                                  champion_id=ban_id, role=assigned or "unassigned"):
                            self._note_locked(action_id)
                        self._last_draft_action_time = now
                break

        elif action_type == "pick":
            from itertools import chain
            enemy_team = session.get("theirTeam", [])
            # Exclude my own cell: the champion I am currently hovering is not
            # "taken by someone else". Counting it meant that once the engine
            # hovered a pick, its own hover blocked it from ever locking in.
            my_cell = me.get("cellId")
            picked_ids = {
                cid
                for p in chain(my_team, enemy_team)
                if p.get("cellId") != my_cell and (cid := p.get("championId", 0)) > 0
            }
            
            my_cell_id = me.get("cellId")
            teammate_hovers = {
                champ_id
                for p in my_team
                if p.get("cellId") != my_cell_id
                for champ_id in (p.get("championPickIntent", 0), p.get("championId", 0))
                if champ_id > 0
            }
                    
            # Pick selection is delegated to PriorityEngine - the same code
            # the Champ Select screen previews with, and the only one with
            # tests. It reads `priority_list` / `aram_priority_list` (and the
            # per-role override) as champion ids, applies availability, bans,
            # teammate hovers and role validity, and falls back down the list.
            #
            # This block used to iterate `pick_{role}_1..3`, keys no screen has
            # ever written, resolving them through `assets.name_to_id` as
            # champion *names* while the UI stores ids. Auto Pick could not
            # pick anything, and the recommendation shown on screen was
            # produced by completely different code from the one acting.
            try:
                decision = self.draft_engine.evaluate_pick(session)
            except Exception as exc:
                self._log(f"Draft: could not choose a champion ({exc})")
                decision = None

            if decision is None:
                if not self._warned_empty_picks:
                    self._warned_empty_picks = True
                    # `evaluate_pick` returns None both for "your list is
                    # empty" and for "every champion on it is taken", and the
                    # single message it used to print described neither
                    # accurately. The most common cause by far is a teammate
                    # hovering your first choice, so say that, by name.
                    self._log(self._explain_no_pick(session, teammate_hovers))
            else:
                pick_id = int(decision.champion_id or 0)
                pick_name = self.assets.get_champ_name(pick_id) or str(pick_id)

                blocked = (
                    pick_id in banned_champ_ids
                    or pick_id in picked_ids
                    or pick_id in teammate_hovers
                )
                if blocked and pick_id in teammate_hovers:
                    self._log(
                        f"Draft: Skipping pick {pick_name} because a teammate is hovering it."
                    )

                if pick_id > 0 and not blocked:
                    self._warned_empty_picks = False
                    may_lock = bool(
                        self.config.get("auto_lock_in", False)
                        or self.config.get("auto_pick", False)
                        or (self.config.get("priority_picker", {}) or {}).get("enabled", False)
                    )
                    may_hover = bool(
                        self.config.get("auto_hover", False)
                        or may_lock
                    )
                    already_hovered = (
                        self._already_sent(action_id, pick_id)
                        or my_action.get("championId") == pick_id
                    )
                    if (may_hover
                            and not already_hovered
                            and (now - self._last_draft_action_time > 0.5)):
                        self._log(f"Draft: Hovering Pick {pick_name}")
                        if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                     {"championId": pick_id},
                                     what=f"Draft: hovered {pick_name}",
                                     champion_id=pick_id, role=assigned or "unassigned"):
                            self._note_sent(action_id, pick_id)
                        self._last_draft_action_time = now
                    elif (already_hovered or not may_hover) and may_lock and not self._already_locked(action_id):
                        if now - self._last_draft_action_time > 0.5:
                            self._log(f"Draft: Locking Pick {pick_name}")
                            if self._act("PATCH", f"/lol-champ-select/v1/session/actions/{action_id}",
                                      {"championId": pick_id, "completed": True},
                                      what=f"Draft: locked in {pick_name}",
                                      champion_id=pick_id,
                                      role=assigned or "unassigned"):
                                self._note_locked(action_id)
                            self._last_draft_action_time = now

    def _aram_priority_names(self):
        """
        The ARAM bench order, as champion names, from the ARAM screen.

        The bench sniper reads `priority_picker["list"]` which is a list of
        champion names written by the CustomTkinter UI.
        
        The Qt UI briefly wrote `aram_priority_list` as champion *ids*. We
        use that as a fallback.
        """
        ui_list = (self.config.get("priority_picker", {}) or {}).get("list", [])
        if ui_list:
            return [str(n) for n in ui_list if str(n).strip()]

        from core.config_keys import ARAM_PRIORITY_LIST, read_champion_ids

        ids = read_champion_ids(self.config, ARAM_PRIORITY_LIST)
        if ids:
            names = []
            for cid in ids:
                name = self.assets.get_champ_name(cid)
                if name and name != str(cid):
                    names.append(name)
            if names:
                return names
        
        return []

    #: How far down your ARAM list still counts as an acceptable champion.
    REROLL_ACCEPTABLE_RANK = 3

    def _maybe_reroll(self, session, priority_list):
        """
        Reroll when the champion you were given is not one you wanted.

        "Always Reroll Below Top 3" was a switch on the ARAM screen writing
        `aram_auto_reroll`, a key nothing read — there was no reroll logic in
        the engine at all, only a manual endpoint exposed to the mobile API.

        Rerolling is spendable and irreversible, so this is deliberately
        conservative: only with the switch on, only with points in hand, only
        when the current champion is outside the top of your list, only once
        per session tick, and never when the bench already offers something
        better (the sniper handles that case for free).
        """
        if not self.config.get("aram_auto_reroll", False):
            return
        if getattr(self, "_sniper_overridden", False):
            return
        if not priority_list:
            return
        if int(session.get("rerollsRemaining", 0) or 0) <= 0:
            return

        me = self._get_local_player(session)
        my_champ_id = me.get("championId", 0) if me else 0
        if not my_champ_id:
            return

        my_name = self.assets.get_champ_name(my_champ_id) or ""
        acceptable = priority_list[: self.REROLL_ACCEPTABLE_RANK]
        acceptable_keys = {k for k in (champion_match_key(n) for n in acceptable) if k}
        my_key = champion_match_key(my_name)
        if my_key and my_key in acceptable_keys:
            return

        # A swap is free and a reroll is not; if the bench already holds
        # something acceptable, let the sniper take it instead.
        bench_keys = {
            champion_match_key(self.assets.get_champ_name(c.get("championId")))
            for c in session.get("benchChampions", []) or []
        }
        if bench_keys & acceptable_keys:
            return

        now = time.time()
        if now - getattr(self, "_last_reroll_time", 0.0) < 2.0:
            return

        self._log(f"ARAM: Rerolling {my_name or my_champ_id} (not in your top {self.REROLL_ACCEPTABLE_RANK})")
        self._act("POST", "/lol-champ-select/v1/session/my-selection/reroll",
                  what=f"ARAM: rerolled {my_name or my_champ_id}",
                  champion_id=my_champ_id)
        self._last_reroll_time = now

    def _perform_priority_sniper(self, session, priority_list):
        """Swap to the best champion on the bench — once, unless asked again.

        The user's own choice outranks the priority list. Without the
        stand-down below, this fought them: it swapped to their top pick, they
        swapped away, the pick went back on the bench still ranked above what
        they now had, the cooldown expired, and it swapped them back. The log
        shows that happening three times in eight seconds — the champion the
        user wanted was unreachable for the whole draft.

        A time cooldown cannot fix that, because the situation is identical
        every time it expires. What ends it is remembering that we already
        acted and noticing that the champion changed to something we did not
        choose.
        """
        if not priority_list: return False
        if self._sniper_overridden: return False
        bench = session.get("benchChampions", [])
        if not bench: return False

        me = self._get_local_player(session)
        my_champ_id = me.get("championId", 0) if me else 0
        my_champ_name = self.assets.get_champ_name(my_champ_id) if my_champ_id else ""

        # Did the user move off what we picked? Then they have overruled us.
        if self._sniper_picked_id and my_champ_id > 0 and my_champ_id != self._sniper_picked_id:
            now = time.time()
            # Give the LCU state a moment to reflect our swap before assuming the user overrode it
            if now - self._last_priority_swap < PRIORITY_SWAP_COOLDOWN:
                return False
            
            self._sniper_overridden = True
            self._log(
                "Sniper: you picked your own champion, so ARAM Picker is "
                "standing down for this draft."
            )
            Logger.action(
                "Automation",
                "Bench sniper stood down: the player overrode its pick.",
                picked=self._sniper_picked_id, now=my_champ_id,
            )
            return False
        
        # ⚡ Bolt: Fast-path priority sniper early-return optimization.
        # Instead of traversing the entire bench and evaluating every champion against a priority map,
        # we index the bench for O(1) lookups, then walk down the sorted priority list.
        # The first priority champion found on the bench is mathematically guaranteed to be the best,
        # allowing an instant early-return break without further iteration.
        # Keys are normalised so "Kai'Sa" in the list matches the Data Dragon
        # key "Kaisa" returned by get_champ_name (ARAM-004).
        bench_map = {}
        for champ in bench:
            cid = champ.get("championId")
            cname = self.assets.get_champ_name(cid)
            key = champion_match_key(cname) if cname else ""
            if key and key not in bench_map:
                bench_map[key] = cid

        my_priority_idx = 9999
        found_idx = find_champion_index(priority_list, my_champ_name) if my_champ_name else None
        if found_idx is not None:
            my_priority_idx = found_idx

        best_bench_champ = None
        best_bench_id = 0
        best_bench_idx = 9999

        for i, target_name in enumerate(priority_list):
            if i >= my_priority_idx:
                # We've reached or passed our current champion's priority.
                # Any further matches would be downgrades.
                break

            target_key = champion_match_key(target_name)
            if target_key and target_key in bench_map:
                # Guaranteed best pick due to priority list ordering
                best_bench_champ = target_name
                best_bench_id = bench_map[target_key]
                best_bench_idx = i
                break

        if best_bench_id != 0:
            now = time.time()

            if now - self._last_priority_swap < PRIORITY_SWAP_COOLDOWN: return False
            
            self._log(f"Sniper: Found {best_bench_champ}! Swapping...")
            ok = self._act("POST", f"/lol-champ-select/v1/session/bench/swap/{best_bench_id}",
                           what=f"ARAM: swapped to {best_bench_champ} from the bench",
                           champion_id=best_bench_id)
            self._last_priority_swap = now
            if not ok:
                # Bench swap failed (e.g. HTTP 500 because a teammate took the
                # champion first). Keep _sniper_picked_id unchanged so the next
                # tick does not misinterpret our unchanged champion as a manual
                # override and permanently stand down.
                return False
            self._sniper_picked_id = best_bench_id
            # Reset skin flag so we re-equip for the new champion
            self._skin_equipped = False
            return True
        return False

    def leave_friend_lobby_and_cooldown(self, friend_name: Optional[str] = None) -> bool:
        """
        Leaves any current lobby and places a 5-minute auto-join cooldown on all friends/party IDs,
        pausing auto-join for 30 seconds so match search and lobby creation can complete undisturbed.
        """
        now = time.time()
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        # 1. Immediately pause auto-join for 30 seconds
        self._pause_auto_join_until = now + 30.0

        # 2. Immediately collect current auto-joined friend and party_id for 5-minute cooldown
        current_friend = getattr(self, "_current_auto_joined_friend", None)
        current_party_id = getattr(self, "_current_auto_joined_party_id", None)

        friends_to_cooldown = set()
        if friend_name:
            fn = friend_name.strip().lower()
            friends_to_cooldown.add(fn)
            friends_to_cooldown.add(fn.split("#")[0])

        if current_friend:
            cf = current_friend.strip().lower()
            friends_to_cooldown.add(cf)
            friends_to_cooldown.add(cf.split("#")[0])

        if current_party_id:
            friends_to_cooldown.add(current_party_id.strip().lower())

        # Check LCU lobby for additional members and party ID
        if self.lcu and getattr(self.lcu, "is_connected", False):
            try:
                my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
                if my_res and my_res.status_code == 200:
                    my_lobby = my_res.json()
                    p_id = my_lobby.get("partyId")
                    if p_id:
                        friends_to_cooldown.add(p_id.strip().lower())

                    local_member = my_lobby.get("localMember", {})
                    local_puuid = local_member.get("puuid")
                    local_id = local_member.get("summonerId")
                    members = my_lobby.get("members", [])

                    for m in members:
                        m_puuid = m.get("puuid")
                        m_id = m.get("summonerId")
                        if (local_puuid and m_puuid == local_puuid) or (local_id and m_id == local_id):
                            continue
                        g_name = (m.get("gameName") or m.get("summonerName") or m.get("name") or "").strip()
                        g_tag = (m.get("gameTag") or "").strip()
                        if g_name:
                            friends_to_cooldown.add(g_name.lower())
                            if g_tag:
                                friends_to_cooldown.add(f"{g_name}#{g_tag}".lower())
            except Exception as e:
                Logger.debug("Auto", f"Lobby member check error: {e}")

        # Lock in 5-minute cooldown for all identifiers
        for fn in friends_to_cooldown:
            if fn:
                self._auto_joined_friends_cooldown[fn] = now + 300.0  # 5 minutes

        self._current_auto_joined_friend = None
        self._current_auto_joined_party_id = None

        # Execute lobby leaves
        if self.lcu and getattr(self.lcu, "is_connected", False):
            try:
                self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search", silent=True)
                time.sleep(0.15)
                self.lcu.request("DELETE", "/lol-lobby/v2/lobby", silent=True)
                time.sleep(0.25)
            except Exception as exc:
                Logger.debug("Automation", "leave_friend_lobby_and_cooldown suppressed an error", exc=exc)

        if friends_to_cooldown:
            names_str = ", ".join(sorted(friends_to_cooldown))
            self._log(f"Paused auto-joining {names_str} for 5 minutes.")
            Logger.info("AutoJoin", f"Applied 5-minute auto-join cooldown to: {names_str}")

        return True

    def reset_auto_join_cooldowns(self, name: Optional[str] = None) -> None:
        """Clears 5-minute auto-join cooldown timers for a specific friend or all friends."""
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        self._pause_auto_join_until = 0.0

        if name:
            key = name.strip().lower()
            self._auto_joined_friends_cooldown.pop(key, None)
            base_key = key.split("#")[0]
            self._auto_joined_friends_cooldown.pop(base_key, None)
            self._log(f"Cleared auto-join cooldown for friend '{name}'.")
            Logger.info("AutoJoin", f"Cleared auto-join cooldown for '{name}'.")
        else:
            self._auto_joined_friends_cooldown.clear()
            self._log("Cleared all friend auto-join cooldown timers.")
            Logger.info("AutoJoin", "Cleared all friend auto-join cooldown timers.")

    def _check_friend_lobby(self, phase):
        # We only try to join when not in game/champ select/readycheck
        if phase in ("InProgress", "ChampSelect", "ReadyCheck"):
            return

        if not self.config.get(AUTO_JOIN_ENABLED, False):
            return

        now = time.time()

        # Check temporary pause flag (e.g. while match search / lobby creation is in progress)
        if now < getattr(self, "_pause_auto_join_until", 0.0):
            return

        # Defensive initialization for cooldown dict
        if getattr(self, "_auto_joined_friends_cooldown", None) is None:
            self._auto_joined_friends_cooldown = {}

        # Purge expired cooldowns
        self._auto_joined_friends_cooldown = {
            name: exp for name, exp in self._auto_joined_friends_cooldown.items()
            if exp > now
        }

        # Check if we are still in our auto-joined lobby
        if getattr(self, "_current_auto_joined_party_id", None):
            my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby", silent=True)
            if my_res and my_res.status_code == 200:
                my_lobby = my_res.json()
                if my_lobby.get("partyId") != self._current_auto_joined_party_id:
                    self._current_auto_joined_party_id = None
                    self._current_auto_joined_friend = None
            else:
                self._current_auto_joined_party_id = None
                self._current_auto_joined_friend = None

        friend_list = self.config.get("auto_join_list", [])
        active_friends = [f for f in friend_list if f.get("enabled") and f.get("name", "").strip()]
        if not active_friends:
            return

        from core.state import State
        friends = State.friends

        # Fallback if State is empty (first run before WS push)
        if not friends or not isinstance(friends, list):
            res = self.lcu.request("GET", "/lol-chat/v1/friends", silent=True)
            if res and res.status_code == 200:
                friends = res.json()
                State.friends = friends
            else:
                return

        # Fast-path priority sniper indexing
        friend_map = {}
        for f in friends:
            game_name = f.get("gameName", "") or f.get("name", "")
            game_tag = f.get("gameTag", "")
            combo_name = f"{game_name}#{game_tag}" if game_tag else game_name
            
            friend_map[game_name.lower()] = f
            if combo_name:
                friend_map[combo_name.lower()] = f

        for target_dict in active_friends:
            raw_name = target_dict.get("name", "").strip().lower()
            base_name = raw_name.split("#")[0] if "#" in raw_name else raw_name

            f = friend_map.get(raw_name) or friend_map.get(base_name)
            if not f:
                continue

            game_name = f.get("gameName", "") or f.get("name", "")
            game_tag = f.get("gameTag", "")
            combo_name = f"{game_name}#{game_tag}" if game_tag else game_name

            lol = f.get("lol", {})
            if lol.get("ptyType") == "open":
                pty_str = lol.get("pty", "")
                if pty_str:
                    try:
                        pty_data = json.loads(pty_str)
                        party_id = pty_data.get("partyId", "")

                        # Check if friend, combo name, or party_id is on 5-minute cooldown
                        on_cooldown = False
                        for name_variant in (raw_name, base_name, game_name.lower(), combo_name.lower(), party_id.lower() if party_id else ""):
                            if name_variant and name_variant in self._auto_joined_friends_cooldown:
                                if now < self._auto_joined_friends_cooldown[name_variant]:
                                    on_cooldown = True
                                    break

                        if on_cooldown:
                            continue

                        if party_id:
                            # Check if we are already in this specific party
                            my_res = self.lcu.request("GET", "/lol-lobby/v2/lobby")
                            if my_res and my_res.status_code == 200:
                                my_lobby = my_res.json()
                                if my_lobby.get("partyId") == party_id:
                                    self._current_auto_joined_party_id = party_id
                                    self._current_auto_joined_friend = combo_name
                                    return  # Already in their party

                            # If we are currently searching for a match, cancel it first
                            if phase == "Matchmaking":
                                self.lcu.request("DELETE", "/lol-lobby/v2/lobby/matchmaking/search")
                                time.sleep(0.5)

                            # Join party
                            join_res = self.lcu.request("POST", f"/lol-lobby/v2/party/{party_id}/join")
                            if join_res and join_res.status_code in [200, 204]:
                                self._log(f"Auto-joined {game_name}'s Party!")
                                self._current_auto_joined_party_id = party_id
                                self._current_auto_joined_friend = combo_name
                                break # Joined a friend, stop iterating the priority list
                    except Exception as e:
                        Logger.debug("Auto", f"Failed parsing friend party: {e}")

    # ── End Of Game ──
    @staticmethod
    def _riot_id(player: dict) -> str:
        """`gameName#tagLine`, when the payload carries them."""
        game_name = (player.get("gameName") or "").strip()
        tag_line = (player.get("tagLine") or "").strip()
        if game_name and tag_line:
            return f"{game_name}#{tag_line}"
        return game_name

    def _describe_teammate(self, player: dict) -> str:
        """Name a teammate the way the user would recognise them.

        The honor log used to read `target.get("summonerName", "teammate")`
        and nothing else. Riot has been retiring summoner names in favour of
        Riot IDs, so on current payloads that key is often an empty string --
        which is not the same as missing, so the "teammate" default never
        applied and the log read "Honored  (random)". It also never said which
        champion they played, which is usually how you remember who they were.
        """
        name = (player.get("summonerName") or "").strip() or self._riot_id(player)
        if not name:
            name = "teammate"

        champ = ""
        champ_id = player.get("championId", 0)
        assets = getattr(self, "assets", None)
        if champ_id and assets is not None:
            try:
                champ = assets.get_champ_name(champ_id) or ""
            except Exception as exc:
                Logger.debug("Auto", f"Could not name champion {champ_id}: {exc}")
        if not champ:
            champ = (player.get("championName") or "").strip()

        return f"{name} ({champ})" if champ else name

    def _handle_end_of_game(self, phase):
        if phase not in ["WaitingForStats", "PreEndOfGame", "EndOfGame"]:
            self._honor_handled = False
            self._honor_attempts = 0
            self._eog_stats_attempts = 0
            self._play_again_handled = False
            self._play_again_attempts = 0
            return

        auto_honor = self.config.get(AUTO_HONOR_ENABLED, True)
        skip_stats = self.config.get("skip_stats_enabled", False)
        auto_replays = self.config.get(AUTO_SAVE_REPLAYS, False) is True

        auto_add = bool(self.config.get("aram_auto_add_played", False))
        record_match = getattr(self, "db", None) is not None
        # Only the post-game *actions* used to keep this handler alive, so with
        # honor, skip-stats and replays all off the ARAM auto-add and the match
        # history record never ran (ARAM-008). Bail out only when nothing at
        # all needs the eog-stats-block.
        if not (auto_honor or skip_stats or auto_replays or auto_add or record_match):
            return

        if self._honor_handled:
            return

        try:
            eog = self.lcu.request("GET", "/lol-end-of-game/v1/eog-stats-block", silent=True)
            data = None
            game_id = None
            if eog and eog.status_code == 200:
                data = eog.json()
                game_id = data.get("gameId")
            else:
                self._eog_stats_attempts = getattr(self, "_eog_stats_attempts", 0) + 1

            # Persist match history to local SQLite DatabaseService (only once per game)
            if data and game_id:
                if getattr(self, "db", None) is not None and getattr(self, "_last_recorded_eog_game_id", None) != game_id:
                    self._last_recorded_eog_game_id = game_id
                    try:
                        local_player = data.get("localPlayer", {})
                        champ_id = local_player.get("championId")
                        if champ_id:
                            stats = local_player.get("stats", {})
                            is_win = False
                            for team in data.get("teams", []):
                                if team.get("isPlayerTeam", False):
                                    is_win = team.get("isWinningTeam", False) or bool(team.get("win"))
                                    break
                            champ_name = (
                                self.assets.get_champ_name(champ_id)
                                if hasattr(self.assets, "get_champ_name")
                                else str(champ_id)
                            )
                            match_rec = {
                                "game_id": game_id,
                                "timestamp": time.time(),
                                "queue_id": data.get("queueId", getattr(self, "current_queue_id", None)),
                                "champion_id": champ_id,
                                "champion_name": champ_name,
                                # Real eog-stats-block has selectedPosition/detectedTeamPosition,
                                # not role/position (ranked capture 2026-10-29).
                                "role": (local_player.get("selectedPosition") or local_player.get("detectedTeamPosition")
                                         or local_player.get("role", "") or local_player.get("position", "")),
                                "win": is_win,
                                "kills": stats.get("CHAMPIONS_KILLED", 0),
                                "deaths": stats.get("NUM_DEATHS", 0),
                                "assists": stats.get("ASSISTS", 0),
                                "duration_s": data.get("gameLength", 0),
                                "raw_json": data,
                            }
                            self.db.record_match(match_rec)
                    except Exception as db_err:
                        Logger.debug("AutoLoop", f"Match DB record error: {db_err}")

                # Auto-add played champion to ARAM list (once per game)
                if auto_add and getattr(self, "_last_auto_added_game_id", None) != game_id:
                    self._last_auto_added_game_id = game_id
                    try:
                        local_player = data.get("localPlayer", {})
                        played_champ_id = local_player.get("championId", 0)
                        if played_champ_id:
                            played_name = self.assets.get_champ_name(played_champ_id)
                            if played_name and played_name != str(played_champ_id):
                                raw_cfg = self.config.get("priority_picker", {})
                                # Copy before writing: never mutate the live config dict/list.
                                priority_cfg = dict(raw_cfg) if isinstance(raw_cfg, dict) else {}
                                raw_list = priority_cfg.get("list", [])
                                plist = list(raw_list) if isinstance(raw_list, list) else []
                                # Case/punctuation/display-name insensitive duplicate check.
                                already_in = find_champion_index(plist, played_name) is not None
                                if not already_in:
                                    position = str(self.config.get("auto_add_position", "bottom") or "bottom").strip().lower()
                                    if position == "top":
                                        plist.insert(0, played_name)
                                    else:
                                        plist.append(played_name)
                                    priority_cfg["list"] = plist
                                    self.config.set("priority_picker", priority_cfg)
                                    self._log(f"ARAM List: Auto-added {played_name}")
                    except Exception as e:
                        Logger.debug("Auto", f"Auto-add played champion error: {e}")

            # With no post-game actions enabled, the record/auto-add above is
            # all there is to do: mark the game handled once stats arrived (or
            # we gave up waiting) so later EndOfGame ticks don't re-poll.
            if not (auto_honor or skip_stats or auto_replays):
                if data or getattr(self, "_eog_stats_attempts", 0) >= 3:
                    self._honor_handled = True
                return

            # Auto-Honor handling
            if auto_honor and not self._honor_handled:
                if not data:
                    # In WaitingForStats or early post-game, stats block might take a couple ticks
                    if self._eog_stats_attempts < 3:
                        return
                    # Give up waiting for stats block so we don't stall skip_stats
                    self._honor_handled = True
                else:
                    my_puuid = data.get("localPlayer", {}).get("puuid")
                    if not my_puuid:
                        me_req = self.lcu.request("GET", "/lol-chat/v1/me")
                        if me_req and me_req.status_code == 200:
                            my_puuid = me_req.json().get("puuid")

                    teams = data.get("teams", [])
                    teammates = []
                    for team in teams:
                        players = team.get("players", [])
                        is_my_team = team.get("isPlayerTeam", False)
                        if not is_my_team and my_puuid:
                            for p in players:
                                if p.get("puuid") == my_puuid:
                                    is_my_team = True
                                    break
                        if is_my_team:
                            for p in players:
                                puuid = p.get("puuid", "")
                                if puuid and puuid != my_puuid:
                                    teammates.append(p)

                    if not teammates:
                        self._honor_handled = True
                    else:
                        friend_teammates = []
                        friends_res = self.lcu.request("GET", "/lol-chat/v1/friends", silent=True)
                        if friends_res and friends_res.status_code == 200:
                            friend_puuids = {f.get("puuid", "") for f in friends_res.json()}
                            friend_teammates = [p for p in teammates if p.get("puuid", "") in friend_puuids]

                        candidates = friend_teammates if friend_teammates else teammates
                        strategy = self.config.get("honor_strategy", "random")
                        if strategy == "best_kda":
                            def kda(p):
                                k = p.get("stats", {}).get("CHAMPIONS_KILLED", 0)
                                a = p.get("stats", {}).get("ASSISTS", 0)
                                d = max(p.get("stats", {}).get("NUM_DEATHS", 1), 1)
                                return (k + a) / d
                            target = max(candidates, key=kda)
                        elif strategy == "mvp":
                            def score(p):
                                s = p.get("stats", {})
                                return s.get("CHAMPIONS_KILLED", 0) + s.get("ASSISTS", 0)
                            target = max(candidates, key=score)
                        else:
                            target = random.choice(candidates)

                        summoner_id = target.get("summonerId", 0)
                        puuid = target.get("puuid", "")
                        honor_body = {
                            "gameId": game_id,
                            "honorCategory": "HEART",
                            "honorType": "HEART",
                            "summonerId": summoner_id,
                            "puuid": puuid
                        }
                        res = self.lcu.request("POST", "/lol-honor-v2/v1/honor-player", honor_body)
                        name = self._describe_teammate(target)
                        if res and res.status_code in [200, 204]:
                            self._log(f"Honored {name} ({strategy})")
                            self._honor_handled = True
                        elif res and res.status_code == 409:
                            self._log(f"Honor already submitted or invalid: {name}")
                            self._honor_handled = True
                        elif res and res.status_code == 429:
                            self._log("Honor rate limited (429). Retrying next tick...")
                        else:
                            Logger.debug("Auto", f"Honor request returned {res.status_code if res else 'None'}. Full target: {name}")
                            self._honor_attempts = getattr(self, "_honor_attempts", 0) + 1
                            if self._honor_attempts >= 3:
                                self._log("Honor failed after 3 attempts. Giving up.")
                                self._honor_handled = True
                                self._honor_attempts = 0
            else:
                self._honor_handled = True

            # If honor is resolved, dispatch replay saving and skip stats
            if self._honor_handled:
                if auto_replays and game_id:
                    saver = getattr(self, "replay_saver", None)
                    if saver is not None:
                        try:
                            saver.on_match_ended(game_id=game_id)
                        except Exception as e_rep:
                            Logger.debug("AutoLoop", f"Replay saver trigger error: {e_rep}")

                if skip_stats and not getattr(self, "_play_again_handled", False):
                    self._play_again_attempts = getattr(self, "_play_again_attempts", 0) + 1
                    play_again = self.lcu.request("POST", "/lol-lobby/v2/play-again", silent=True)
                    if play_again and play_again.status_code in [200, 204]:
                        self._log("Proceeded to Lobby (Skipped Stats)")
                        self._play_again_handled = True
                        self._post_game_requeue_pending = True
                        self._play_again_attempts = 0
                    elif play_again and play_again.status_code in [400, 404, 409]:
                        Logger.debug("Auto", f"Play again request returned {play_again.status_code}. Marking as handled.")
                        self._play_again_handled = True
                        self._play_again_attempts = 0
                    elif self._play_again_attempts >= 3:
                        Logger.debug("Auto", "Play again failed after 3 attempts. Giving up.")
                        self._play_again_handled = True
                        self._play_again_attempts = 0

        except Exception as e:
            Logger.debug("Auto", f"End of game error: {e}")

    # ── Mass Invite ──
    def mass_invite_friends(self):
        """Invite all online friends (or VIP list) to the current lobby."""
        # Item #170: Rate-limit mass invites to prevent API spam
        now = time.time()
        if now - self._last_mass_invite < 10:
            self._log("Mass invite on cooldown (10s).")
            return 0
        self._last_mass_invite = now

        try:
            vip_raw = self.config.get("vip_invite_list", "")
            vip_names = set()
            if vip_raw.strip():
                vip_names = {n.strip().lower() for n in vip_raw.split(",") if n.strip()}

            res = self.lcu.request("GET", "/lol-chat/v1/friends")
            if not res or res.status_code != 200:
                self._log("Failed to fetch friends.")
                return 0
            friends = res.json()

            invitations = []
            for f in friends:
                # Real payloads include mobile users and friends in VALORANT
                # or a game; a League lobby invite cannot reach them.
                if not friend_presence.is_invitable(f):
                    continue
                game_name = f.get("gameName", "")
                summoner_id = f.get("summonerId", 0)
                if not summoner_id:
                    continue
                if vip_names and game_name.lower() not in vip_names:
                    continue
                invitations.append({
                    "toSummonerId": summoner_id,
                    "state": "Requested",
                })

            if not invitations:
                self._log("No friends available to invite.")
                return 0

            inv_res = self.lcu.request("POST", "/lol-lobby/v2/lobby/invitations", invitations)
            count = len(invitations)
            if inv_res and inv_res.status_code in [200, 204]:
                self._log(f"Invited {count} friend(s) to lobby!")
            else:
                self._log(f"Invite failed (status {inv_res.status_code if inv_res else 'N/A'})")
            return count
        except Exception as e:
            Logger.debug("Auto", f"Mass invite error: {e}")
            self._log("Mass invite failed.")
            return 0

    # ── Custom Status ──
    def set_custom_status(self, status_text: str):
        """Push a custom status message to the League Client."""
        try:
            body = {"statusMessage": status_text}
            res = self.lcu.request("PUT", "/lol-chat/v1/me", body)
            if res and res.status_code in [200, 201]:
                self._log(f"Status -> \"{status_text}\"")
            else:
                self._log("Status update failed.")
        except Exception as e:
            Logger.debug("Auto", f"Set status error: {e}")
            self._log("Status update failed.")
