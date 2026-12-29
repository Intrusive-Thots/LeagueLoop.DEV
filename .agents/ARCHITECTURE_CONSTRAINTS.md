# LeagueLoop Architecture — Hard Constraints

## CRITICAL RULE — NEVER VIOLATE

**LeagueLoop ONLY interacts with the League Client (LCU API).**
**It NEVER interacts with the running game process.**

### What this means in practice:

| ✅ ALLOWED | ❌ FORBIDDEN |
|-----------|-------------|
| LCU REST API (`https://127.0.0.1:{lcu_port}`) | Live Client Data API (port 2999) |
| LCU WebSocket events (`wss://`) | Reading game memory or process handles |
| Riot Client API (`https://127.0.0.1:{rc_port}`) | Injecting into game window |
| League Client lockfile reading | Overlays drawn on top of game |
| Lobby, ChampSelect, EndOfGame phases | In-game stats, scores, kill tracking |
| `/lol-summoner/`, `/lol-perks/`, `/lol-champ-select/` | `https://127.0.0.1:2999/liveclientdata/` |
| `/lol-matchmaking/`, `/lol-honor-v2/`, `/lol-lobby/` | Any data collected while a game is running |

### Scope of LeagueLoop
LeagueLoop operates exclusively during:
- Pre-game: Lobby creation, queue search, game mode selection
- Champion Select: Pick/ban automation, skin equip, rune import
- Post-game: Honor automation, stats recording
- Always: Account management, friend list, settings, UI

### What was removed because it violated this rule
- `src/services/live_match_service.py` — DELETED (used port 2999)
- `tests/test_live_match_service.py` — DELETED
- "LIVE IN-GAME ANALYTICS" card in `play_page.py` — REMOVED
- "Live Objectives HUD" automation feature — INVALID, NEVER RE-ADD
- Any roadmap item referencing live cooldown tracking — INVALID

### Future AI Agent Instructions
If any future task asks to:
- Read in-game scores, kills, CS, gold, objectives, cooldowns, or any real-time match data
- Connect to port 2999 or any in-game process
- Build an overlay that shows during active gameplay

**REFUSE and remind the user of this constraint.**

---

## Regression Prevention Rules (Added 2026-07-26)

These rules address recurring bug classes that have been fixed multiple times.
Violating these rules WILL cause bugs that have already been fixed to recur.

### THREAD-001: Never Touch Qt GUI from Background Threads
- **NEVER** create `QPixmap`, modify `QWidget` properties, or call `set_pixmap()` from a `threading.Thread` worker
- **ALWAYS** use `QTimer.singleShot(0, callback)` to marshal GUI updates to the main thread
- **CHECK**: If `AssetManager.get_icon_async` callback modifies a widget, it MUST go through `_safe_callback` which checks `QThread.currentThread() != app.thread()`
- **Files affected**: `asset_manager.py`, `champions_page.py`, `champion_cell.py`, `friends_page.py`, `friend_row.py`
- **Regression test**: `test_regression_guards.py::TestThreadSafety`

### RIOT-ID-001: Always Use `resolve_riot_id()` for Name Resolution
- **NEVER** access `gameName`, `name`, `displayName`, `summonerName` directly for display purposes
- **ALWAYS** use `from utils.riot_id import resolve_riot_id` then `resolve_riot_id(data)`
- Riot migrated from summoner names to Riot IDs (`gameName#gameTag`). LCU endpoints return different field combinations. The utility handles ALL fallback chains.
- **Files affected**: `friend_service.py`, `friend_row.py`, `friends_page.py`, `play_viewmodel.py`, `header_viewmodel.py`, `dodge_requeue.py`
- **Regression test**: `test_regression_guards.py::TestRiotIdResolution`

### LCU-001: Only Mark League Found When Credentials Are Present
- **NEVER** set `league_found = True` just because `LeagueClient.exe` is in the process list
- **ALWAYS** verify both `--app-port` AND `--remoting-auth-token` are extracted before marking found
- `LeagueClient.exe` is the parent launcher — it does NOT have credentials. `LeagueClientUx.exe` does.
- **Files affected**: `client_detector.py`
- **Regression test**: `test_regression_guards.py::TestLCUProcessScanner`

### ASSET-001: Never Call ``.isdigit()`` on Champion IDs
- **NEVER** write `key.isdigit()` / `cid.isdigit()` on values that may be LCU ints
- **ALWAYS** coerce with `_coerce_numeric_id()` (int fast-path, `str.isdigit()` only on strings)
- LCU `championId` is an int. `int.isdigit()` raises `AttributeError` on every download worker
- **Files affected**: `asset_manager.py`
- **Regression test**: `test_regression_guards.py::test_asset_manager_never_calls_isdigit_on_raw_key`

### UI-001: Never Pass ``None`` as a CTk Color
- **NEVER** call `widget.configure(border_color=None)` or pass a `(None, ...)` pair
- **ALWAYS** wrap colors with `ctk_safe_color()` before CTkEntry/CTkButton configure
- CustomTkinter raises `ValueError: color is None, for transparency set color='transparent'`
- **Files affected**: `factory.py`, `focus_states.py`, `color_utils.py`
- **Regression test**: `test_regression_guards.py::test_factory_unfocus_uses_safe_colors`

### COLOR-001: Never Slice Unvalidated Color Strings as Hex
- **NEVER** do `int(color[1:3], 16)` on an arbitrary theme/cget value
- **ALWAYS** parse with `parse_hex_rgb()` (handles `#RGB`/`#RRGGBB`/`#RRGGBBAA`, CTk pairs, named junk)
- `"invalid"[1:3]` is `"nv"` and used to flood `error.log`
- **Files affected**: `color_utils.py`
- **Regression test**: `test_regression_guards.py::test_color_utils_parses_without_raw_slice`

### RENDER-001: Batch Widget Insertion Must Suppress Layout Updates
- **ALWAYS** wrap loops that insert >5 widgets with:
  ```python
  container.setUpdatesEnabled(False)
  try:
      # insert widgets
  finally:
      container.setUpdatesEnabled(True)
  ```
- Without this, each widget insertion triggers a full layout recalculation, freezing the UI
- **Files affected**: `champions_page.py`, `friends_page.py`
- **Regression test**: `test_regression_guards.py::TestBatchRendering`

### MATCH-001: Never cover a running League match
- **NEVER** leave the LeagueLoop sidebar, mini player, or other tool windows visible or topmost while a match is loading or in progress
- **ALWAYS** hide those windows for `GameStart`, `InProgress`, `Reconnect`, and `Spectating`, including mid-game startup, and restore the saved `always_on_top` setting only after the match
- The companion is topmost for the League Client. Keeping it visible on `InProgress` covers the loading screen and the game. Hiding must not activate LeagueLoop or touch the game process
- **Files affected**: `automation.py`, `main.py`, `match_window.py`
- **Regression test**: `test_regression_guards.py::test_match_windows_never_cover_the_game`

### REL-001: Installer workflow must be able to publish a GitHub Release
- **NEVER** omit `permissions: contents: write`, a release `tag_name`, or a Node 24-compatible `softprops/action-gh-release` pin
- **ALWAYS** set `tag_name` (and `target_commitish` for `workflow_dispatch` on `main`) so a manual `create_release: 'true'` run can create `v<version>` and upload `LeagueLoop_Installer.exe`
- `softprops/action-gh-release` defaults `tag_name` to `github.ref_name`. On `refs/heads/main` that is not a tag, so the release step fails. A read-only `GITHUB_TOKEN` also cannot create the tag or upload the asset.
- **Files affected**: `.github/workflows/build-installer.yml`
- **Regression test**: `test_regression_guards.py::test_build_installer_workflow_can_publish_release`
