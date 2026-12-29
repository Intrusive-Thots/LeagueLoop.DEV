# ARAM Champion Picker Backlog

Prioritized, evidence-backed backlog from the end-to-end audit of the ARAM champion picker (backend automation, LCU state handling, and UI highlights/controls).

## Backlog Items

### P0 — From PC error logs

- [x] **ARAM-009 (P0, from PC log): Priority-grid hover lambdas crash when Tk fires them without an event**
  - **Evidence:** `C:\Users\Malcolm\AppData\Local\LeagueLoop\logs\error.log` 2026-12-25 00:27:17 ET, two `ERROR [TK]` tracebacks: `TypeError: PriorityIconGrid._create_grid_cell.<locals>.<lambda>() missing 1 required positional argument: 'e'` (ARAM Mayhem lobby, right after a failed matchmaking search).
  - **Root cause:** The `<Enter>`/`<Leave>` lambdas on grid icons (`_create_grid_cell`) and champ-select status badges (`_apply_cell_highlight`) required the event, and `_show_tooltip` read `event.widget`. When Tk invokes a bound command with no %-substitution, tkinter's CallWrapper passes zero args, so the callback raised (the `<ButtonPress-1>` lambdas already defaulted `e=None`).
  - **Fix (Done 2026-12-28):** All four hover lambdas now default `e=None`; `_on_cell_enter` passes the cell as a fallback anchor and `_show_tooltip(event, name, idx, anchor=None)` positions on `event.widget` or the anchor (and no-ops if neither). Normal hover rendering is unchanged. Verified by `tests/test_aram_grid_hover_no_event.py` (fires every bound `<Enter>`/`<Leave>` Tcl command with zero args on the real grid under Xvfb; reproduced the exact logged TypeError before the fix); full suite 1525 passed, 26 subtests passed.

### P0 — Critical Functional & Race-Condition Fixes

- [x] **ARAM-001 (P0): Sniper ignores failed bench swap (`_act()` returning `False`) and triggers false permanent override; `_maybe_reroll` ignores `_sniper_overridden` and same-tick swaps**
  - **Files:** `src/services/automation.py` (`_handle_bench` L959–978, `_maybe_reroll` L1705–1754, `_perform_priority_sniper` L1755–1846)
  - **Root cause:**
    1. `_perform_priority_sniper` does not check the boolean return value of `self._act("POST", "/lol-champ-select/v1/session/bench/swap/{id}", ...)`. When a bench swap fails (e.g. HTTP 500 because a teammate took that champion first, or a transient client error), it still sets `self._sniper_picked_id = best_bench_id` and clears `self._skin_equipped`. On the next tick after `PRIORITY_SWAP_COOLDOWN`, `my_champ_id != self._sniper_picked_id`, so the override guard falsely concludes the user manually overrode the pick and sets `self._sniper_overridden = True`, disabling the picker for the entire draft.
    2. `_maybe_reroll` runs immediately after `_perform_priority_sniper` in `_handle_bench` without checking `self._sniper_overridden` or whether a bench swap just fired on the same tick. If the player overrides the sniper to keep a lower-ranked champion, `_maybe_reroll` spends a reroll on the player's chosen champion; if the sniper just swapped to a rank > 3 champion, `_maybe_reroll` can reroll it on the stale session snapshot.
  - **Fix (Done 2026-12-25):** Checked `_act()` return value in `_perform_priority_sniper` before setting `_sniper_picked_id` / `_skin_equipped`, returned swap success boolean, skipped `_maybe_reroll` on same-tick swaps or when `_sniper_overridden` is True, and added `_sniper_overridden` guard in `_maybe_reroll`. Verified by `FailedSwapAndRerollGuardTests` in `tests/test_aram_picker_control.py` and full pytest suite (1471 passed, 26 subtests passed).

- [x] **ARAM-002 (P0): Auto-sort on champ-select exit demotes already higher-ranked champions and mutates priority list on dodges**
  - **Files:** `src/services/automation.py` (`_handle_champ_select` L843–863)
  - **Root cause:**
    1. When `my_champ` is already ranked *above* `min_bench_idx` (e.g. `my_champ` at index 0, bench champ at index 2), `curr_list.remove(my_champ)` shifts the bench champ to index 1 and `curr_list.insert(2, my_champ)` **demotes** `my_champ` below the bench champion.
    2. Auto-sort triggers on any `phase != "ChampSelect"`, including dodges returning to `Matchmaking`, `Lobby`, or `None`, promoting whatever random champion the player happened to hold before the dodge.
    3. Mutates the config dictionary in place instead of writing a fresh copy.
  - **Fix (Done 2026-12-25):** Gated champ-select exit auto-sort on `phase in ("GameStart", "InProgress")`, prevented demotion by only moving `my_champ` when unranked or `my_idx > min_bench_idx`, and copied `priority_cfg` before writing. Verified by `AutoSortOnExitTests` in `tests/test_aram_picker_control.py` and full pytest suite (1471 passed, 26 subtests passed).

### P1 — High-Impact Functional & Performance Improvements

- [x] **ARAM-003 (P1): `auto_add_position` ("Insert at Top" vs "Append to Bottom") is ignored by `aram_auto_add_played`**
  - **Files:** `src/services/automation.py` (`_handle_end_of_game` L2176–2193), `src/ui/components/aram_list_window.py` (L249–270), `src/ui/components/automation_editor.py` (L521, L690)
  - **Root cause:** Both UI editors write `auto_add_position` (`"top"` or `"bottom"`), but `_handle_end_of_game` unconditionally calls `plist.append(played_name)` and mutates `priority_cfg`/`plist` in place.
  - **Fix (Done 2026-12-25):** `_handle_end_of_game` now copies `priority_cfg` and its `list` before writing, inserts the played champion at index 0 when `auto_add_position` is `"top"` (case/whitespace-insensitive) and appends for `"bottom"`, missing, or invalid values, and skips champions already present under case/punctuation/display-name-insensitive matching. Verified by `AutoAddPositionTests` in `tests/test_aram_picker_control.py` and full pytest suite (1493 passed, 26 subtests passed).

- [x] **ARAM-004 (P1): Case-sensitive / punctuation-sensitive champion name matching across ARAM sniper, reroll, and auto-sort**
  - **Files:** `src/services/automation.py` (`_perform_priority_sniper` L1803–1830, `_maybe_reroll` L1731–1743, `_handle_champ_select` L850–861)
  - **Root cause:** `assets.get_champ_name(cid)` returns Data Dragon keys (e.g. `"Kaisa"`, `"LeeSin"`, `"MonkeyKing"`), whereas `priority_picker["list"]` may contain differently cased or punctuated names (e.g. `"Kai'Sa"`, `"Lee Sin"`). Exact string equality silently misses valid bench swaps and reroll checks.
  - **Fix (Done 2026-12-25):** Added shared helper `src/services/champion_names.py` (`normalize_champion_name`, `champion_match_key`, `champion_names_match`, `find_champion_index`: lowercase, strip non-alphanumerics, fold Wukong/MonkeyKing, Nunu & Willump/Nunu, Renata Glasc/Renata) and used it in `_perform_priority_sniper`, `_maybe_reroll`, champ-select exit auto-sort, and `aram_auto_add_played`. Exit auto-sort moves the user's existing entry in place, preserving its spelling and avoiding duplicates. Verified by `ChampionNameMatchingTests` in `tests/test_aram_picker_control.py` and full pytest suite (1493 passed, 26 subtests passed).

- [x] **ARAM-005 (P1): Redundant Tk widget reconfigurations and event re-bindings on every champ-select tick in ARAM live highlights**
  - **Files:** `src/ui/components/aram_list_window.py` (`update_champ_select_state` L326–336), `src/ui/components/priority_grid.py` (`set_aram_champ_select_highlights` L630–638, `_apply_champ_select_highlights` L739–752, `_apply_cell_highlight` L683–737)
  - **Root cause:** Neither `AramListWindow.update_champ_select_state` nor `PriorityIconGrid.set_aram_champ_select_highlights` diffs incoming `(bench, me, team)` state against the previous snapshot, causing every cell in the priority grid to be reconfigured and every badge to re-bind 5 Tk events on every champ-select tick.
  - **Fix (Done 2026-12-25):** `AramListWindow.update_champ_select_state` compares a normalized, order-independent `(bench, me, team)` snapshot (identity keys via `champion_match_key`, sets/frozensets accepted) with the previous one and skips re-applying unchanged ticks; repeated `clear_champ_select_state` calls are no-ops. `PriorityIconGrid.set_aram_champ_select_highlights` likewise returns early when the normalized snapshot is unchanged, and `clear_aram_champ_select_highlights` is a no-op when already clear. `_apply_cell_highlight` now diffs per cell (`_hl_applied`, kind, idx, name), so a changed tick only reconfigures cells whose highlight kind changed, and badges bind their 5 events once (`_cs_bound_for`). Rebuilt cells are new widgets, so `_create_grid_cell` still applies the current highlights. Highlight matching now uses `services.champion_names.champion_match_key`: `app_sidebar.update_lobby_stats` passes Data Dragon keys (`MonkeyKing`, `Nunu`, `Renata`), which previously failed to highlight display-name list entries `Wukong`, `Nunu & Willump`, `Renata Glasc`. Verified by `HighlightDiffTests` and `WindowDiffTests` in `tests/test_aram_highlight_diff.py`, Xvfb before/after renders (pixel-identical, SSIM 1.0), and full pytest suite (1511 passed, 26 subtests passed).

### P2 — Optimization & Edge-Case Hardening

- [x] **ARAM-006 (P2): Redundant `preload_champion_icons` and disk-cache prune checks on unchanged champ-select ticks**
  - **Files:** `src/services/automation.py` (`_handle_champ_select` L904–915), `src/services/asset_manager.py` (`preload_champion_icons` L3383–3405)
  - **Root cause:** `preload_champion_icons` is called on every champ-select tick even when the set of champion IDs on team and bench is unchanged, repeating `check_auto_prune_disk_cache()` and lock/queue work.
  - **Fix (Done 2026-12-25):** `AutomationEngine._handle_champ_select` tracks `_cs_preloaded_champ_ids` (frozenset) for the current champ select, calls `preload_champion_icons` only with champion IDs not yet preloaded (skipping unchanged sets and subsets), and resets the tracking when leaving ChampSelect. `AssetManager.preload_champion_icons` now resolves which icons are missing from memory first and returns before `check_auto_prune_disk_cache()` and any lock/queue work when nothing needs fetching (empty, unresolvable, or already-cached requests). Verified by `ChampSelectPreloadDedupeTests` and `PreloadChampionIconsCacheTests` in `tests/test_aram_preload_dedupe.py` and full pytest suite (1511 passed, 26 subtests passed).

- [x] **ARAM-007 (P2): Align ARAM bench gating in `_handle_champ_select` with ARAM variants (ARAM Mayhem / Kiwi / ARURF)**
  - **Files:** `src/services/automation.py` (`_handle_champ_select` L949–950), `src/ui/app_sidebar.py` (L2647)
  - **Root cause:** Backend bench gating checks `queue_id == QUEUE_ARAM` (450 only) when `has_in_progress_pick` is true, whereas `app_sidebar.py` recognizes `benchEnabled` and ARAM variant queue IDs (`450, 2400, 1010`).
  - **Fix (Done 2026-12-28):** Added shared helper `is_aram_bench_session(session, queue_id)` in `src/core/aram_queue.py` (benchEnabled True, or queue in 450/2400/1010). `_handle_champ_select` now gates on it instead of `queue_id == QUEUE_ARAM`; `app_sidebar.py` uses the same helper for its ARAM check (logic only, no rendering changes). Verified by `IsAram`enchSessionTests` and `ChampSelect`enchGatingTests` in `tests/test_aram_eog_and_bench_gating.py`; full suite 1522 passed, 26 subtests passed.

- [x] **ARAM-008 (P1): `aram_auto_add_played` is skipped when auto-honor, skip-stats, and auto-save-replays are all off**
  - **Files:** `src/services/automation.py` (`_handle_end_of_game` L2141-2151, auto-add block ~L2221)
  - **Root cause:** `_handle_end_of_game` returns early with `if not auto_honor and not skip_stats and not auto_replays: return` before fetching the eog-stats-block. The `aram_auto_add_played` block lives after that return, so with Auto-Honor disabled and both skip-stats and auto-save-replays off, the played ARAM champion is never auto-added. The early return also skips the match-history DB record in that case.
  - **Evidence (offline, 2026-12-25):** driving `_handle_end_of_game("EndOfGame")` with `aram_auto_add_played=True`, `auto_add_position="top"`, played Teemo, list `["Poppy", "Rammus"]`: honor off + skip-stats on -> `["Teemo", "Poppy", "Rammus"]`; honor on + skip-stats off -> added; honor off + skip-stats off + replays off -> `["Poppy", "Rammus"]` (no eog request made).
  - **Suggested fix:** include `aram_auto_add_played` (and match recording) in the early-return condition, or move those steps ahead of it, keeping the once-per-game guard.
  - **Fix (Done 2026-12-28):** The early return in `_handle_end_of_game` now also stays alive for `aram_auto_add_played` and match recording (db present). Auto-add has its own per-game guard (`_last_auto_added_game_id`); with honor/skip-stats/replays all off the handler marks the game handled once stats arrive (or after 3 failed attempts) so repeated EndOfGame ticks don't re-poll. Verified by `AutoAddWithAllPostGameActionsOffTests` in `tests/test_aram_eog_and_bench_gating.py`; full suite 1522 passed, 26 subtests passed.
