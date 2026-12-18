# LeagueLoop UI backlog

Prioritized UX/UI work for the CustomTkinter sidebar. Work on the `ui-polish`
branch; keep the test suite green; render with Xvfb before/after each item.
Direction: Operate mode — show only what matters mid-session, real
champion/item/rune art over text, honest offline/empty states, gold as the
single accent.

Render harness used so far: a small script that builds `SidebarWidget` in a
bare `ctk.CTk()` root with a stub config and a real `AssetManager`, run under
`xvfb-run` at 300×1000, then `switch_tab(<tab>)` and capture.

## Done
1. **Honest offline Play tab** (session 1) — header no longer claims
   "● Connected / Queue: Idle" before any client exists (now "Client not
   running / ○ Offline", muted); Friend List shows "No client connected"
   or "Loading friends…" instead of a blank box; Invite All / Export are
   disabled when there's nothing to act on.
2. **Quick icon bar + toggle legibility** (session 1) — all 7 quick automation
   icons fit in one row at sidebar width (was 6 + 1 orphan); OFF toggles now
   draw a visible track and dimmed knob instead of a lone floating dot.

3. **Tab bar** (pass 1) — full labels Play/Loot/Accounts/Auto/Settings with drawn
   icons, gold underline + bright label for the active tab; active tab now shown at startup.
4. **Header glyphs** (pass 1) — drawn lock/unlock, minimize, close icons (`ui/components/glyphs.py`);
   undocked state is neutral grey, not red.
5. **Launch Client primary when offline** (pass 1) — gold Launch above a disabled Find Match.
6. **Automations** (pass 1) — "All automations" switch row with "N of 7 on" summary;
   rows grouped into QUEUE / CHAMP SELECT / POST-GAME cards; gear sits by the toggle.
7. **Footer status** (pass 1) — footer reads "No recent actions" instead of repeating connection state.
8. **Friend rows** (pass 1) — names/status ellipsized with full-name tooltip; green/amber/grey
   presence dots (offline no longer red); gold auto-join glyph.
9. **Champ select grid** (pass 1) — portraits 40→48px; per-row count derives from `CELL_PITCH`.
10. **Loot** (pass 1) — honest "No client connected" state, actions disabled offline, emoji removed,
    single gold progress, "—" placeholders. (Item art grid needs a live client — see #20.)
11. **Accounts** (pass 1) — glyph empty state + gold "Add account"; "Loading accounts…" placeholder
    instead of a blank tab. Rank emblems: N/A, the tool has no rank data.
12. **Settings** (pass 1) — PERFORMANCE / DIAGNOSTICS sections, inline hotkey rows, secondary buttons.
13. **Contrast** (pass 2) — `colors.text.muted` #6C757D → #8A93A0 (≈5.3:1 on #0F1923), placeholder
    fallback too; League Client button now dark-on-gold (was white-on-gold ≈2.2:1).
14. **Focus rings** (pass 2) — `components/focus_ring.py`: CTk buttons/switches/checkboxes made
    Tab-focusable (Space/Return activate); 2px gold ring on keyboard focus only (focus-visible),
    incl. LolToggle and RiotButton. Verified with real xdotool Tab events.
15. **Session header states** (pass 2) — one `HEADER_STATES` table: offline / queue idle / match
    found / champ select / in game / post-game / reconnect; champ select gold (was purple).
16. **Accounts header** (pass 2) — drawn plus / launch / play glyphs replace "+", 🚀, ⚔.
17. **Loot "," artefact** (pass 2) — idle progress nub hidden (progress colour = track).
18. **Power button** (pass 2) — "▶ Active" → bolt glyph + "Auto on" / "Auto paused".
19. **Tooltip overflow** (pass 2) — wraplength 240 and clamped inside the window/screen.
20. **Loot grid (mocked)** (pass 2) — rows: chest glyph badge, neutral border, gold only when
    openable, "Ready"/"Needs key"/"Blocked" without emoji, Open button no longer squeezed out
    by long names (13-char ellipsis + tooltip). Champ select verified as header state (mocked).
21. **Kill Processes** (pass 2) — RiotButton `style="danger"` red outline.
22. **Iconography sweep** (pass 2) — Find Match/Play Again, Invite All, toggle gear, "👥 Team"
    now drawn glyphs or plain text.

24. **Disabled contrast** (pass 3) — disabled token #3A4654 → #6B7584 (≈3.8:1); RiotButton recolours
    its glyph to the disabled colour and restores it on enable; sidebar lock fallback muted.
25. **Match Found toast** (pass 3) — drawn swords glyph (emoji→glyph map for all toasts), themed tint.
26. **Motion audit** (pass 3) — toast slide-in is the one entrance; confetti off; tooltip and
    priority-grid tip slides removed; toggle ambient pulse opt-in (steady gold by default).
27. **Section chevrons** (pass 3) — `set_chevron()` drawn chevrons in all collapsible headers.
28. **Spacing rhythm** (pass 3) — 39 padx/pady literals snapped to 4/8/12.
29. **Error states** (pass 3) — Loot "Couldn't read your loot" + Retry; Accounts amber
    "Account check failed" row + Retry (mocked render; real detection failure needs live client).
30. **Account row buttons** (pass 3) — Switch dark-on-gold + play glyph, Sign in amber outline,
    Sign out red outline (no ⏻), ▲▼✎✕ → drawn chev/pencil/close glyphs; empty-state widow fixed.
31. **Remaining text glyphs** (pass 4) — friend-list menu Enable/Disable Auto-Join with drawn
    check/close image; priority grid Apply (check, dark-on-green), Delete Selected (close),
    Clear All (new trash glyph); draft "Saved" check; sidebar fix-ping/kill-proc statuses use
    drawn refresh/check/close via `SettingsRow.set_status(icon=)`; swords glyph redrawn.
32. **Toast capture** (pass 4) — toast is an in-window placed frame (not a Toplevel); harness
    `LL_TOAST="msg|icon|theme"` shows one before capture. Fixed 5px root strip above the first
    toast, lift on show, 8px stacking gap, error tint #FF7A70, wraplength 200 for the 300px window.
33. **Type scale** (pass 4) — `TYPE_SCALE` in factory.py (micro 9 / small 10 / caption 11 /
    body 12 / header 14 / title 15); 9 off-scale literals (7, 8, 13) snapped.
34. **Pressed states** (pass 4) — `pressed_state.py`: every CTkButton gets a 110ms pressed fill
    (light fills darken 18%, dark fills tint toward gold) via a first "LLPressed" bindtag; 4 tests.
35. **IconButton** (pass 4) — NOT dead: `ui.components.buttons.IconButton` exists and is used by
    collapsible Cards (loot, arena, friend list, sidebar). Kept. (Pass-3 note was wrong.)
36. **Loot empty-state clipping** (pass 4) — caption wraplength 220 overflowed the ~195px box
    (".oot shows up…"); now 160 with a non-breaking last space (no widow).

## Done (pass 5 — final)
37. Last text ✕/✓/⚡ → drawn glyphs: ban/ARAM/editor/arena close buttons, accounts Cancel/Save/
    Update, password eye (gold when shown), hotkey success check, arena labels de-emojied.
38. Harness `LL_MENU` captures the friend-list context menu; menu restyled (distinct bg, solid
    1px border, pixel font). Popup windows (ban, ARAM, editor, mini player, About) captured.
- Sweep: undo/eye/save glyphs added; priority-grid "+ Add" → plus glyph, dark-on-gold text,
  gold hover, disabled "Added" check; ✨/⇧ removed; mini-player ×/[ ] → glyphs; hand cursors
  on clickable labels; ~32 spacing values snapped to 4/8/12; editor subtitle wraps; About
  footer no longer collides with Close; fixed `lambda e=e` closure bug in app_sidebar.
- Kept deliberately: ●/○ status dots and ★ rank text (data, not chrome); About title 16
  (display); loot category emoji (live data only); friend-list/toast paddings that drive layout.

## Pass 7 audit (2026-10-29, offline fixtures, Xvfb renders of every tab/popup/toast/menu)
Priority order. #23 stays parked.

- [x] 39. **P1 Popups open off-screen** — `about_page.py`, `automation_editor.py` centred on the
  300px sidebar with no clamp (About/editor opened at negative x, title bar unreachable);
  `ban_list_window.py` / `aram_list_window.py` only clamped x/y<0 to 100 and ignored
  right/bottom edges. New `ui/components/window_place.py` (`clamp_rect`, `work_area_for` —
  Win32 monitor rcWork, so left-hand monitors with negative coords stay valid —
  `place_on_screen`, `centre_on`) used by all four; 5 tests in `tests/test_window_place.py`.
- [x] 40. **P1 Settings ghost buttons** — `app_sidebar.py` "Open Screenshots Folder" and About
  "Info & Legal" were transparent fixed-width buttons, bold text floating indented off the
  label column with no affordance. Now `SettingsActionRow`s ("Screenshots folder · Captured in
  debug mode · Open", "League Loop · Version … · Info & Legal") matching Fix Ping/Download.
- [x] 41. **P2 Settings row typography** — `SettingsActionRow` titles now regular body like
  the toggle/hotkey rows. `SettingsToggleRow` measures its label on `<Configure>` and sets a
  balanced, left-justified wraplength (`balanced_wrap`) instead of the hard-coded 170 →
  "Auto-save replays / after each match", no centred orphan.
- [x] 42. **P2 Replay-folder copy** — default + empty-path text is "Replay folder shows when
  League is open." (one line); label `height=0` so it doesn't float in CTk's 28px box.
- [x] 43. **P3 Empty-state scrollbars** — new `ui/components/scroll_autohide.py`
  (`autohide_scrollbar`) shows a CTkScrollableFrame's bar only on overflow; wired into friend
  list, accounts, loot vault, arena, AutomationEditor, priority grid, activity log and
  Settings/Automations. Pins canvas height before hiding (no flip loop) + flap guard; tests in
  `tests/test_scroll_autohide.py`.
- [x] 44. **P3 Minor** — Loot Refresh/Claim now sit in a uniform 2-column grid (pack
  `expand` only split spare space, so "Refresh" was wider). AutomationEditor puts the
  type-specific fields in a card matching the "Show Icon on Main Page" card, captions wrap at
  `FORM_WRAP` (300) with `_balance_captions` evening two-line captions (no "pop." / "on main
  page" orphans); `tests/test_editor_caption_wrap.py`.

## Pass 8 audit (2026-12-09, champ-select swap & trade menu from a9cd11b, offline fixtures)
Rendered `ChampSwapBar` under Xvfb with ARAM: Mayhem, Ranked and Arena champ-select fixtures
(harness `post_swap.py`, `execute_swap` stubbed, no LCU). Priority order. #23 stays parked.

- [x] 45. **P1 Fixed-height menu** — the open menu was a fixed 280px holder: ranked (3 teammates)
  and Arena (1) left a blank block with an empty scrollbar track, while ARAM (4 teammates +
  8 bench) cut off after the first bench row behind an always-on scrollbar, plus a ~20px gap
  above "Team". Holder now fits its rows (cap 320), `autohide_scrollbar` wired in, first
  section header sits flush.
- [x] 46. **P1 Bench as text rows** — the ARAM bench (the main swap target) was 8 stacked
  34px name rows with a "Swap" tag each. Now a 5-column grid of 42px champion icon tiles
  (click swaps, name + action in the tooltip; name text only if the icon isn't cached). The
  full ARAM roster fits without scrolling. `tests/test_champ_swap_bar_layout.py`.
- [x] 47. **P2 Missing champion icons** — `get_icon` returns None on first sight (not cached
  yet, download starts) and rows only repaint when the roster changes, so a new champion's
  row had no icon for the whole draft and its name sat ~34px left of the others. Rows and the
  champion button now reserve a 28px icon well (`_slot`) and swap in the icon via
  `get_icon_async(widget=row)`; bench tiles show the name until their icon lands. Late icons
  for rows that were rebuilt or closed are dropped.
- [x] 48. **P3 Text chevrons** — the champion button showed "▾"/"▴" characters. Now a drawn
  `chev_down`/`chev_up` glyph (#8A93A0, 12px) on the button's right edge, like the other
  collapsibles (#27); the button's image slot keeps the champion icon.
- [x] 49. **P3 Action tag affordance** — the "Trade"/"Accept"/"Locked" tag now sits inside the
  row button (`_ride`): hovering the tag lights the whole row, it has the hand cursor, and a
  release on it runs the row's click. `tests/test_champ_swap_bar_rows.py` covers #47-#49.
- [x] 50. **P3 Bench name fallback overflows** — with no icon (first run offline, or a
  download that never lands) a bench tile showed the full champion name, and two-word names
  ("Xin Zhao", "Tahm Kench") stretched their tile and broke the 5-column grid. Iconless tiles
  now show two-letter initials (`_initials`: "TK", "KS", "Ma") in caption bold on a filled
  #1A2332 well at the fixed 42px size; the name stays in the tooltip, and the well clears
  when the icon lands. `tests/test_champ_swap_bar_layout.py`.

## Pass 9 audit (2026-12-10, whole app, offline fixtures, Xvfb renders of every tab/popup/toast/menu)
Rendered Play, Loot, Accounts, Auto, Settings, the "Match found" toast, the friend-list menu,
About, all five automation editors, ARAM Priority List and Auto-Ban List (no LCU). Single-context
review: the design detector reads web markup only, so it does not apply to this Tk app.
Priority order. #23 stays parked.

- [x] 51. **P2 List windows framed on two sides only** — `aram_list_window.py` /
  `ban_list_window.py` draw a 2px gold border on `outer_frame`, but the header and footer bars
  were packed edge to edge and painted over it, so the frame showed as two gold stripes down
  the body's left and right edges (a coloured side stripe, which the craft floor refuses) with
  no top or bottom. Bars now sit inside the frame (`FRAME_W` inset), so it reads as one
  rectangle. `tests/test_list_window_chrome.py`.
- [x] 52. **P3 Red close next to Done** — both list windows had a red-outlined × beside "Done";
  both just close the window (edits are already saved), but red reads as "discard changes".
  The × is now the automation editor's quiet ghost close (muted glyph, no border, hover fill)
  at the window corner, with Done to its left as the primary action.
- [x] 53. **P3 Raw hotkey strings** — Settings → Hotkeys showed the stored value as-is
  ("ctrl+shift+l"), and the Find Match / Launch Client / power-button tooltips shouted it
  ("CTRL+SHIFT+F"). New `ui/components/hotkey_label.py` `format_hotkey` gives "Ctrl+Shift+L"
  (named keys: Esc, PgUp, F5…); the recorder (idle and success flash) and all three tooltips use
  it. The stored value is unchanged. `tests/test_hotkey_label.py`.
- [x] 54. **P3 Checkbox vs toggle in sibling windows** — the ARAM list footer used a checkbox
  for "Auto-Add Played Champions", while the Auto-Ban footer and every other on/off setting use
  a switch; footers were 36 vs 44px. The ARAM footer now uses the same gold `CTkSwitch` and
  spacing (`SPACING_MD`/`SPACING_SM`), and both windows share `FOOTER_H = 44`.
  `tests/test_list_window_chrome.py::test_footers_match`.
- [x] 55. **P3 Toggle side in the Friend Auto-Join editor** — "VIP Invites Only" put its switch
  left of the label, while "Show Icon on Main Page" above it (and every other toggle row) puts
  it on the right. New `AutomationEditor._toggle_row` (bold label left, gold switch right,
  label click flips the switch) now builds Show Icon, VIP Invites Only and the editor's
  Respect Teammate Hovers row. `tests/test_automation_editor_chrome.py`.

## Pass 11 audit (2026-12-10, whole app, offline fixtures)
Re-rendered all five tabs, the "Match found" toast, the friend-list menu, About, the
Auto Accept / Friend Auto-Join / Auto Honor / Auto Runes / Skip Stats / Auto Replays editors
and both list windows under Xvfb (no LCU). Most of the app holds up after passes 1-10; two
real issues found. The mini player did not map in the harness (1×1), so it is unreviewed.
Priority order. #23 stays parked.

- [x] 56. **P2 Automation editor frame open at the top** — the editor's 1px gold frame was
  painted over by its header bar (packed edge to edge), so every automation editor showed gold
  down the sides and bottom but none across the top — the same defect #51 fixed in the list
  windows. Header now sits inside the frame (`FRAME_W` inset); the frame is a full rectangle.
  `tests/test_automation_editor_chrome.py::test_header_sits_inside_gold_frame`.
- [x] 57. **P3 VIP list hint never shows** — the Friend Auto-Join "VIP Invite List" entry has
  `placeholder_text="e.g. Faker, Doublelift..."`, but it is bound to a `textvariable`, and
  CustomTkinter never draws a placeholder on a textvariable entry, so the empty field is a
  blank box with no example of the expected format. The entry is now unbound: the saved list
  is inserted directly and read back through a small `_EntryValue` on save (an empty field
  saves "", never the hint); the hint uses `colors.text.muted` (≈5.3:1).
  `tests/test_vip_list_placeholder.py`.

## Pass 12 audit (2026-12-11, whole app incl. mini player, offline fixtures)
Re-rendered all five tabs, the "Match found" toast, the friend-list menu, About, the Auto
Accept / Friend Auto-Join / Auto Honor / Auto Runes / Skip Stats editors and — for the first
time — the mini player (compact tracker). The harness now shows it the way `main.py`'s
orb/compact path does (`update_state` + `show()`; it starts withdrawn, hence the old 1×1).
Tabs, editors, toast and menu hold up after passes 1-11; the two real issues are both in the
mini player. Priority order. #23 stays parked.

- [x] 58. **P2 Mini player shows raw LCU phase** — the compact tracker printed the gameflow
  string as-is: "Phase: ChampSelect", "Phase: None", "Phase: WaitingForStats", while the
  sidebar header says "Champ select" / "Queue idle" / "Post-game". New
  `ui/components/phase_label.py` maps every phase to the header's words and colours (Match
  found green, Game disconnected red) and humanises unknown phases; the mini player uses it.
  `tests/test_phase_label.py`.
- [x] 59. **P3 Mini player has no edge** — it was a frameless (`overrideredirect`) 400×60
  `background.card` slab with no border, floated topmost over the League client, so its edge
  disappeared against dark client art. Its content now sits in an `outer_frame` with the same
  1px gold border (`FRAME_W = 1`, square corners) as the automation editors and list windows
  (#51/#56); drag still works from anywhere (toplevel bindings). Pass 13.
  `tests/test_mini_player_frame.py`.

## Pass 13 audit (2026-12-11, whole app incl. queue-mode menu, offline fixtures)
Re-rendered all five tabs, the "Match found" toast, the friend-list menu, About, the Auto
Accept / Friend Auto-Join / Auto Honor / Auto Runes / Skip Stats / Auto Replays editors, the
mini player and — for the first time — the session header's queue-mode menu (click "ARAM";
the harness had never posted it). Tabs, editors, toast and friend menu hold up after passes
1-12. (About has no frame in Xvfb only because there is no window manager; it is a normal
decorated window on Windows, so not an issue.) Priority order. #23 stays parked.

- [x] 60. **P2 Queue-mode menu is the one unpolished menu** — it opened at the pointer with a
  hard-coded `Segoe UI 9` style that matched nothing else (gold-filled hover, no edge), a fake
  disabled "── ARAM ──" header row drawn with box-drawing characters (Tk ignores `foreground`
  on disabled entries, so the intended gold rendered grey) that only repeated the first item,
  and no mark on the selected mode. Now styled like the friend-list menu (card surface,
  `#2A3644` hover, 1px edge, Inter 12px), header row removed, a drawn gold check marks the
  current mode (blank of the same size keeps labels aligned), and it opens directly under the
  mode label. `tests/test_mode_menu.py`.
- [x] 61. **P3 Mode label has no affordance** — "ARAM" in the session header opens the mode
  menu, but it was plain gold text; only the hand cursor hinted it was clickable. The label
  now carries the drawn gold `chev_down` glyph (12px, `compound="right"`), so it is part of
  the label: clicking the name or the chevron opens the menu, and the label text stays the
  bare mode name the menu reads to tick the current mode. Pass 14.
  `tests/test_mode_menu.py::ModeLabelChevronTests`.
- [x] 62. **P3 Auto tab master card out of line** — the "All automations" card was packed
  with `padx=0` and no border, so it was 10px wider each side than the QUEUE / CHAMP SELECT /
  POST-GAME cards. It now has their `padx=CARD_PAD` inset and 1px `#1E2838` edge. The switch
  was also out of the toggle column because its canvas was 48x24 while the track is drawn at
  32x16 (16px of blank canvas on the right); it now uses the default 32x16 canvas with the
  rows' 8px inset, so its right edge matches the row toggles, and the text column uses the
  rows' 8px icon inset with `pady=1` so it no longer covers the card's top/bottom edge.
  Pass 14. `tests/test_master_card_alignment.py`.

Pass 14 (2026-12-11): #61 and #62 closed; only #23 (live client) remains, so the next pass
should run a fresh whole-app critique/audit.

## Pass 15 audit (2026-12-14, whole app after the main sync, offline fixtures)
Re-rendered all five tabs, Settings and Auto scrolled to the bottom, the "Match found" toast,
the friend-list and queue-mode menus, About, the mini player, every automation editor, the
auto-ban and ARAM priority windows, the champ-select swap/trade menu (ARAM Mayhem, Ranked,
Arena, hover, cold and offline icons) and — new this pass — the sidebar driven through the
real phase flow (`update_queue_state`: Lobby → Matchmaking → ChampSelect → EndOfGame,
`llharness/phases.sh`, `post_swap_live.py`) instead of only forcing the header state. The
tabs, editors, menus and swap menu hold up after passes 1-14; the problems are all in the
phase action row under the swap menu. Priority order. #23 stays parked.

- [x] 63. **P1 No way to leave the queue; the queue row's "Dodge" quits the client** — during
  Matchmaking, Find Match (the Start/Cancel button) is hidden and the row shows Requeue +
  Dodge. The only visible "get me out" control was Dodge, which POSTs
  `/process-control/v1/process/quit` and closes League. The queue row is now Requeue +
  **Cancel** (`_cancel_queue`: the same `DELETE /lol-lobby/v2/lobby/matchmaking/search` the
  power button and Find Match already use, with an in-flight guard and a log line). Dodge
  is shown only in champ select. Pass 15. `tests/test_queue_actions.py`.
- [x] 64. **P1 Champ-select Dodge is one click and looks like a normal action** — it
  force-quits the client (dodge penalties apply) on a single click, drawn with the same gold
  outline as Find Match / Requeue, right under the swap menu and quick-icon row where misclicks
  happen. It was also 32px tall next to 36px Requeue. It now uses the danger style
  (red edge and text, like Kill Processes), is full `BTN_HEIGHT`, and needs two clicks: the
  first arms it ("Click again to dodge", brighter red edge) for 3 s, then it reverts; any
  phase change disarms it. Tooltip names the penalty. Pass 15.
  `tests/test_queue_actions.py`.
- [x] 65. **P2 Phase action jumps below the quick-icon row** — idle, Find Match sits above the
  quick-automation icons; in Matchmaking / ChampSelect / post-game, Requeue+Cancel, Dodge and
  Play Again were packed after the icon row, so the main action changed position between
  phases. All four now go through `_pack_phase_action`, which packs them
  `before=quick_icon_bar` when it is mapped, so the phase action always takes Find Match's
  slot. Pass 16. `tests/test_queue_actions.py`.
- [x] 66. **P3 Automation editors are a fixed 380x480** — Skip Stats left ~150px and Auto
  Accept ~70px of empty card above Save/Cancel. `_fit_to_content` sets the body's canvas to
  the form height and sizes the window to it (380 wide, 220 min, 480 max); past 480 the body
  keeps the overflow and scrolls so Save/Cancel are never squeezed out. Offline heights:
  Skip Stats 323, Auto Accept 373, Auto Honor 467, Auto Select Skin / ARAM Picker 273.
  Pass 16. `tests/test_automation_editor_fit.py`.

Pass 15 (2026-12-14): #63 and #64 closed; #65, #66 open.

Pass 16 (2026-12-14): #65 and #66 closed; only #23 (live client) remains, so the next pass
should run a fresh whole-app critique/audit.

## Pass 17 audit (2026-12-14, whole app, offline fixtures)
Re-rendered all five tabs, Settings and Auto scrolled to the bottom, the "Match found" toast,
the friend-list and queue-mode menus, About, the mini player, every automation editor, the
auto-ban and ARAM priority windows and the phase flow (idle → Matchmaking → ChampSelect →
armed Dodge → post-game). The phase row, swap menu, tabs and toasts hold up after pass 16.
What's left is consistency between the sidebar and its popups, spacing in Settings, and copy.
Priority order. #23 stays parked.

- [x] 67. **P2 Popup switches are a different control from the sidebar's** — the automation
  editors (Show Icon, VIP Invites Only) and both list-window footers (Respect Teammate Hovers,
  Auto-Add Played Champions) used `CTkSwitch`: a thin track with an oversized light-grey knob
  hanging over it. The Auto tab, the master switch and Settings all use the 32x16 `LolToggle`
  pill (gold/cream on, slate/grey off), so one setting looked like two different
  controls. All four now use `LolToggle`, with the canvas bg taken from the card or footer it
  sits on (`lol_toggle.surface_color`) so the corners blend in. The footers keep their text as
  a separate label that also flips the toggle when clicked. Pass 17.
  `tests/test_list_window_chrome.py`, `tests/test_automation_editor_chrome.py`.
- [x] 68. **P2 Settings rows with captions run into each other** — rows in Replays, Performance
  and Diagnostics were 6px apart (`INNER_GAP`), about the same as a title-to-caption gap, so
  "MTU 1428, Cloudflare DNS, & TCPNoDelay" read as part of "Kill background processes".
  Captioned rows now use `SETTINGS_ROW_GAP` (12px); the hotkey and Automation & Behavior rows
  keep 6px. Pass 17. `tests/test_settings_row_gap.py`.
- [x] 69. **P3 Editor copy says "Main Page"** — every editor opened with "Show Icon on Main Page"
  / "Displays quick action toggle icon below 'Find Match' button on main page". The app has no
  main page (it's the Play tab). Now "Show on Play Tab" / "Adds a quick on/off icon under Find
  Match." Field labels drop their asides: "Accept Delay" (the value already reads "2.0s") and
  "VIP Invite List", whose caption now ends "Separate names with commas." Pass 18.
  `tests/test_editor_and_launcher_copy.py`.
- [x] 70. **P3 Accounts launcher pair reads as a segmented toggle** — "Riot Client" (dark) and
  "League Client" (gold) sat edge to edge, so they looked like a two-way switch with League
  selected, and the gold competed with the real primary, "Add account". Both launchers now
  share the secondary card style (border, muted glyph), sit 8px apart and split the row
  evenly (110px floor each instead of CTk's 140 default). Pass 18.
  `tests/test_editor_and_launcher_copy.py`.
- [x] 71. **P3 Loot offline state has a fake button** — the empty-state card showed a disabled
  "Waiting for client" button that repeated "Loot shows up here once League is running.", and
  the enabled Refresh button sat right below it. Offline, the card now ends in a muted
  "● Waiting for client" status line (the Play tab's "● state" form) and has no button, so
  Refresh is the only thing that looks clickable. Empty and error cards keep Scan again /
  Retry. Pass 19. `tests/test_loot_offline_state.py`.

Pass 17 (2026-12-14): #67 and #68 closed; #69-#71 open.

Pass 18 (2026-12-15): #69 and #70 closed; #71 open.

Pass 19 (2026-12-15): #71 closed.

## Pass 19 audit (2026-12-15, whole app, offline fixtures)
Re-rendered all five tabs, Settings and Auto scrolled to the bottom, the "Match found" toast,
the friend-list and queue-mode menus, About, the mini player, the Auto Accept / Friend
Auto-Join / Skip Stats editors, the auto-ban and ARAM priority windows and the phase flow
(idle → Matchmaking → ChampSelect → armed Dodge → post-game), plus a runtime scan of every
disabled CTkButton's colours. Most of the app holds up; two real issues. #23 stays parked.

- [x] 72. **P2 Friend List header actions look live when disabled** — with no friends online,
  Invite All and Export are disabled, but CTk's default disabled text (gray60, #999) is
  brighter than their muted enabled colour (#8A93A0), and the person glyph kept its colour,
  so the dead Invite All read as the most clickable thing in the header. Disabled now uses
  `colors.text.disabled` for text and glyph and drops the hand cursor; re-enabling restores
  both. The runtime scan found no other buttons with the default disabled colour. Pass 19.
  `tests/test_pass19_audit.py`.
- [x] 73. **P3 Settings › Profile is buried and fails silently** — the custom-status card was
  the only collapsed card in Settings and sat below About, and pressing Enter with League
  closed did nothing (the service also swallowed request errors). The card now sits between
  Performance and Diagnostics, open, with a "Custom status" title on the same left edge and
  type as the other rows and the placeholder "Type a status, press Enter". Enter with League
  closed shows "Start League to set status" in the footer log, an empty Enter stays quiet,
  and a failed request logs "Status update failed.". Pass 19. `tests/test_pass19_audit.py`.

Pass 19 (2026-12-15): #72 and #73 closed; only #23 (live client) remains.

## Pass 20 audit (2026-12-16, whole app, offline fixtures)
Re-rendered all five tabs, Settings and Auto scrolled to the bottom, the "Match found" toast,
the friend-list and queue-mode menus, About, the mini player, the Auto Accept / Friend
Auto-Join / Skip Stats editors, the auto-ban and ARAM priority windows and the phase flow
(idle → Matchmaking → ChampSelect → armed Dodge → post-game). Tabs, phase row, editors and
toasts hold up after pass 19; the two real issues are in the list windows. #23 stays parked.

- [x] 74. **P2 List-window header tools: look-alike glyphs, live on an empty list** — Import
  and Export were the unicode glyphs ⎗ / ⎘, near-identical at 12px and drawn by whatever
  font the system falls back to, beside the drawn undo / plus icons. On an empty list
  Export and Edit stayed live: Export answered with an error toast, Edit opened an edit
  bar with nothing to edit. Both are now drawn tray glyphs (`glyphs.py` "import" /
  "export", arrow in / out); the friend list's Export uses the same glyph. On an empty list
  Export and Edit disable with `colors.text.disabled` and no hand cursor; Edit stays live
  while edit mode is on so Done always works; Import stays live (it's how an empty list
  gets filled). Pass 20. `tests/test_pass20_audit.py`.
- [x] 75. **P3 ARAM list "Append to Bottom" is live while Auto-Add is off** — the position
  selector only matters for auto-added champions, but with the Auto-Add toggle off it
  looked as clickable as Done. It now dims (disabled text, flat arrow segment) and stops
  opening until Auto-Add is on; the saved choice is kept. Pass 20.
  `tests/test_pass20_audit.py`.

Pass 20 (2026-12-16): #74 and #75 closed; only #23 (live client) remains, so the next pass
should run a fresh whole-app critique/audit.

## Pass 21 audit (2026-12-16, whole app, offline fixtures)
Re-rendered all five tabs, Settings and Auto scrolled to the bottom, the "Match found" toast,
the friend-list and queue-mode menus, About, the mini player, the Auto Accept / Friend
Auto-Join / Skip Stats editors, the auto-ban window (empty and with three bans) and the
ARAM priority window, and the phase flow (idle → Matchmaking → ChampSelect → armed Dodge →
post-game), with edge measurements on the cards and grids. Two real alignment issues, both
in shared components. #23 stays parked.

- [x] 76. **P2 List-window champion grid floats mid-window** — the grid frame is only as wide
  as its columns and was packed with the default centre anchor, so a short ranked list
  (three bans, the ten-champion ARAM list) sat in the middle of the 800px window, 30-270px
  in from the "BAN LIST" / "ARAM LIST" header and the search row, and a list read as if
  #1 were in the middle. Items now start at the content's left edge, in line with the
  search field; the empty "Add Champion" tile stays centred as an empty state. Pass 21.
  `tests/test_pass21_audit.py`.
- [x] 77. **P3 Scroll panels sit off-centre while their scrollbar is hidden** —
  CTkScrollableFrame insets its canvas on the left only (the bar's column gives the right
  inset), so once `autohide_scrollbar` hid the bar, content was ~6px off-centre: the Loot
  empty card sat 14px from the left edge and 7px from the right, Accounts' Add account and
  the Auto tab cards were 4-6px short of symmetric. While the bar is hidden the left inset
  is now mirrored on the right; a shown bar keeps CTk's layout. Pass 21.
  `tests/test_pass21_audit.py`.

Pass 21 (2026-12-16): #76 and #77 closed; only #23 (live client) remains.

## Pass 22 audit (2026-12-16, whole app, offline fixtures)
Re-rendered all five tabs, Settings scrolled to the bottom, the "Match found" toast, the
friend-list and queue-mode menus, About, the mini player, the Auto Accept / Friend
Auto-Join / Skip Stats / Auto Honor editors, the auto-ban and ARAM priority windows (idle
and in edit mode) and the phase flow (idle → Matchmaking → ChampSelect → armed Dodge →
post-game), with edge measurements on the editors, plus a keyboard check of every popup.
The tabs, phase row and toasts hold up after pass 21; the issues are in the popups.
Priority order. #23 stays parked.

- [x] 78. **P2 List windows show two "Done" buttons in edit mode** — entering edit mode
  turned the list header's "Edit" into a red "Done", a few pixels from the window's gold
  "Done" that closes the window. Two controls with one name, and the red read as
  destructive though leaving edit mode deletes nothing. The toggle now reads
  "Stop editing" in gold and goes back to "Edit". Pass 22. `tests/test_pass22_audit.py`.
- [x] 79. **P2 Borderless popups ignore Escape** — the automation editors (modal, with a
  grab) and the auto-ban / ARAM list windows have no OS title bar and no Escape binding,
  so the keyboard way out was Tab-ing to Cancel/Done (About already closed on Escape).
  Escape now cancels an editor without saving; in a list window it backs out one layer
  (import preview, then edit mode, then a typed search and its suggestions) and then
  closes like Done. Pass 22. `tests/test_pass22_audit.py`.
- [x] 80. **P3 Editor cards sit 5px inside the Save/Cancel edge** — the editor body is a
  CTkScrollableFrame packed at 12px, and its canvas adds its own ~5px inset, so the
  cards run 17px from the frame while the header title and the Save/Cancel pair sit at
  12px: Cancel's right edge overhangs the cards by 6px in every editor (measured at
  801 vs 807 in Auto Accept, Skip Stats, Auto Honor). The transparent body now has
  `corner_radius=0`, which removes CTk's corner_radius + border_width canvas inset: the
  cards run 452-807 in the rendered Auto Accept editor, flush with Save/Cancel
  (708-807), and the header-to-card gap is 12px like the card-to-footer gap. Checked
  in Auto Accept, Friend Auto-Join, Skip Stats, Auto Honor and Auto Runes. Pass 23.
  `tests/test_pass23_audit.py`.

Pass 22 (2026-12-16): #78 and #79 closed; #80 open.

Pass 23 (2026-12-17): #80 closed; only #23 (live client) remains, so the next pass
should run a fresh whole-app critique/audit rather than invent work.

## Pass 24 audit (2026-12-17, whole app, offline fixtures)
Re-rendered all five tabs, Settings scrolled to the bottom, the "Match found" toast, the
friend-list and queue-mode menus, About, the mini player, the Auto Accept / Friend
Auto-Join / Skip Stats / Auto Honor editors, the auto-ban (empty) and ARAM priority
windows and the phase flow (idle → Matchmaking → ChampSelect → armed Dodge → post-game),
plus a runtime scan of every mapped disabled CTkButton (state, colours, cursor). Tabs,
phase row, editors, list windows and toasts hold up after pass 23; two real issues.
Priority order. #23 stays parked.

- [x] 81. **P2 Loot tab's disabled actions break the disabled convention** — with League
  closed, Claim and Open All were disabled but kept the hand cursor and used the enabled
  muted colour (#8A93A0) instead of `colors.text.disabled`, the only disabled buttons in
  the app that did (the scan found the friend-list header already right, #72). A dead
  Open All also kept a filled grey block, the heaviest control in the card under the live
  Refresh, and while busy it went disabled on its gold fill (grey text on gold). One
  `_set_action_enabled` now drives offline, busy and ready: disabled = disabled-token
  text, no hand cursor, and Open All becomes the same outlined ghost as Claim; enabled
  restores the gold fill and the hand cursor. Refresh stays live offline (it is the
  re-check). Pass 24. `tests/test_pass24_audit.py`.
- [x] 82. **P3 About page: title off the body edge, text hand-wrapped short** — "INFO &
  ABOUT" sat at 16px while the body started at 20px, and every paragraph used hard line
  breaks: the waiver stopped ~100px short of its card's right edge (lines ended at 741 in
  a card ending at 840). Title and body now share one 20px edge, text wraps to the width
  it has (420px body, 396px inside the card), and the gap under the title shrinks from
  ~40px to ~24px. Copy unchanged. Pass 24. `tests/test_pass24_audit.py`.

Pass 24 (2026-12-17): #81 and #82 closed; only #23 (live client) remains.

## Blocked (needs a live League client)
23. Real LCU phase transitions + status pill; champ-select pick/ban panel and ARAM bench
    live highlight; loot opening/crafting results, item art, loot category icons; real
    account-detection failures; friend list with real friends + invite flow; arena synergy
    pairs in a live draft.

### #23 live-client pass (pass 6, 2026-10-22, real LCU on James's PC, read-only GETs)
- **Live-verified:** LCU connect via lockfile; phase `None` → status pill "Queue idle"; real friend list (70 friends) renders with avatars; signed-in-but-not-stored account detection message; Loot tab with real counts (0 openable, 6 keys) and "Nothing to open" empty state.
- **Fixed from live data:** friends on mobile / in Riot Client / playing other Riot games were counted "online" and would have been mass-invited → new `services/friend_presence.py` (kinds, colours, status text, `is_invitable`); badge + Invite All now count invitable friends only. Friend status line was clipped to nothing (two 28px labels in a 40px row) → fixed. Season-pass claim reported phantom "Claimed N rewards" every run → skip claim POST when `rewardsCount <= 0`.
- **Fixtures:** `tests/fixtures/lcu/{friends,loot,summoner,phase}.json` (anonymised live payloads), `tests/test_live_lcu_payloads.py`.
- **Still blocked (James not in phase / forbidden):** champ-select pick/ban panel, ARAM bench highlighting, arena synergy, phase transitions, loot opening art + category icons (nothing openable), real invite flow. No champ-select/lobby payloads could be captured (404 outside those phases). TFT pass claim still counts any 2xx.
### #23 live-client pass 2 (2026-10-29, ARAM: Mayhem draft on James's PC, read-only GETs + screenshots)
- **Captured:** 8 `/lol-champ-select/v1/session` snapshots (BAN_PICK → FINALIZATION → GAME_STARTING, ~4 s apart) with two bench swaps by James (Ryze → Singed); gameflow ChampSelect → InProgress; `/lol-tft-pass/v1/active-passes`. LeagueLoop was not running on the PC, so the sidebar was checked by feeding the real payloads through the app on the box.
- **Live-verified:** queue 2400 / gameMode `KIWI` is detected as ARAM; every pick action is pre-completed (no in-progress pick); after a swap `championPickIntent` is 0 and `championId` carries the pick; ARAM list highlights YOU / TEAM / BENCH match the draft exactly.
- **Fixed from live data:** the draft timer is a snapshot as of `internalNowInEpochMs` that the LCU only refreshes on draft changes (two reads 9 s apart both said 19.8 s) → new `services/draft/timer.py` ages it; used by the status timer and the arena "<2 s left" ban/lock logic. TFT pass claim PUT every run and counted any 2xx → now skips passes with no unlocked REWARDABLE milestones (James's pass: one REWARDABLE but premium-locked) and counts only milestones the response or a re-read shows as claimed. `KIWI` added to the sidebar's ARAM game modes.
- **Fixtures:** `tests/fixtures/lcu/champ_select_aram_mayhem_*.json`, `gameflow_session_champ_select.json`, `tft_active_passes.json`.
- **Still blocked:** pick/ban panel with real bans and an in-progress pick (needs a Draft/Ranked or Blind game), classic ARAM (450) reroll flow, arena synergy (needs an Arena draft), loot opening art (nothing openable), live in-game/EndOfGame payloads beyond the phase name.
- **Incident:** during live verification the app's loot automation claimed rewards on the real account (11 rewards at 23:23:04 UTC-4 incl. 2×750 BE, 25 OE, event pass rewards; an Open All that opened 0). Nothing disenchanted, crafted, queued or invited. Future live runs must use a sandbox config with all loot automation off and no GUI clicks.
### #23 live-client pass 3 (2026-10-29, Ranked Solo/Duo on James's PC, app under a read-only launcher)
- **Setup:** LeagueLoop ran from a ui-polish worktree through a launcher that patches `requests.Session.request` to block and log every non-GET call (the websocket only subscribes). Every automation toggle was off in config (backup kept). A separate GET-only poller captured lobby → matchmaking → ready check → champ select (every 2 s) → in game, with screenshots.
- **Blocked writes (would have hit the real account):** `DELETE` + `POST /lol-lobby/v2/lobby` on the first lobby event, and two hover `PATCH /lol-champ-select/v1/session/actions/{id}`. (A ready-check accept at 03:29:54 UTC-4, triggered from the app UI rather than an automation, was blocked too; James accepted in the client.) Turning toggles off in config is **not** enough for a safe live run.
- **Fixed from live data:**
  - Startup ignored `automation_master`: the engine started un-paused with "Auto on" showing. It now starts paused and draws the power button from the saved master switch. A paused engine still ticks (GET-only) so the phase/queue display keeps updating; every handler that writes already returns when paused.
  - Syncing the mode selector to the client's lobby went through `_on_mode_change`, which left and re-created the lobby (that would drop a party). It now only syncs the UI (`create_lobby=False`); only a user's pick creates a lobby.
  - The queue clock read `/lol-lobby/v2/lobby/matchmaking/search-state`, which has no `timeInQueue`/`estimatedQueueTime`, so it showed "Est 2:00" while the client said 1:08. It now reads `/lol-matchmaking/v1/search`, with the old endpoint as fallback.
  - Champ select showed "● Drafting" for the whole draft. The header now shows the turn and an aged countdown (`services/draft/status.py`): Declare intent / Your ban / Bans revealed / Your pick (gold) / Team picking / Enemy picking / Finalizing, e.g. "● Your pick · 0:18". `ChampSelectState` carries `timer_phase` and `timer_sampled_at`.
- **Live-verified:** ranked bans appear only in `actions` (all 10 at once, `hasSimultaneousBans`); `session.bans` stays empty; a `ten_bans_reveal` action follows; picks run in pairs with both `isInProgress`; PLANNING marks every ban action in progress (it's not a ban turn); the timer is still a stale snapshot (same `internalNowInEpochMs` across up to 9 reads).
- **Fixtures:** `tests/fixtures/lcu/champ_select_ranked_{planning,ban_turn,bans_reveal,my_pick,team_pick,enemy_pick,finalization}.json`, `matchmaking_search_ranked.json`, `lobby_matchmaking_search_state.json`, `ready_check_ranked.json`; `tests/test_ranked_live_pass.py`.
- **Still open:** a full pick/ban panel (portraits per ban slot) — the sidebar has only the status line; arena synergy (needs an Arena draft); classic ARAM (450) reroll; loot opening art; EndOfGame payload checks. The ready-check accept button and auto-honor were not exercised with real writes.

### #23 live-client pass 4 (Arena: Bravery Arena, queue 1740), 2026-10-29

Captured live under the read-only launcher (GET-only poller + screenshots).
Anonymized fixtures: `tests/fixtures/lcu/*arena_bravery*.json`,
`live_client_arena_bravery.json`, `end_of_game_ranked.json`.

Real shape: all 18 players in `myTeam` (`team: 1`), `theirTeam` empty, 18
simultaneous picks (40 s) then FINALIZATION (10 s), no bans. The local trio
(cells 9-11) are the only rows with visible spells/intent. `-3` = Bravery.
Live client data (`/liveclientdata/allgamedata`): every player is team ORDER;
no subteam, augment or placement fields, so in-game augments can't be shown
from that API.

Fixed:
- [x] Queue 1740 / gameMode CHERRY not detected as Arena: it ran the 5v5
  draft assistant over the 18-player lobby (old build sent 3 hover PATCHes,
  all blocked). Detection now uses `ARENA_QUEUES` or the lobby `gameMode`.
- [x] Arena "teammate" was the first other cell (a hidden stranger), so pairs
  never fired. `services/draft/arena.py` finds the visible trio/partner and
  prefers the teammate whose champion has a configured pair.
- [x] `-3` treated as a champion (target, hover, lock). Now ignored.
- [x] Banned ids read only `bannedChampions` (never present); now also
  `bans.*TeamBans` and completed ban actions.
- [x] End-of-game record: `role` was always blank (real block has
  `selectedPosition` / `detectedTeamPosition`).
- [x] Queue name map: 1740 "Bravery Arena" (the mode label read "Queue 1740").

Still open:
- [ ] Arena tool is never shown in the sidebar (`_update_game_tool_visibility`
  hides it on purpose); no live partner/synergy display yet.
- [ ] Arena in-game augments: not in the live client API; needs another source.
- [ ] Bravery: should a pair allow choosing the -3 Bravery option itself?
