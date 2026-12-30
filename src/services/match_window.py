"""Match-phase window policy: LeagueLoop must not cover a running game.

The companion is topmost so it stays beside the League Client. A match
window (loading screen through the end of the game) sits above ordinary
windows, so a topmost sidebar would cover it. These helpers name the
phases that count as a live match and detect the game process without
touching that process.
"""
from __future__ import annotations

from typing import Optional

#: Loading screen, live match, and reconnect-into-match. Champ Select is
#: still the client, so the sidebar stays docked there.
MATCH_WINDOW_PHASES = frozenset({"GameStart", "InProgress", "Reconnect", "Spectating"})

#: Phases that mean the match window is gone and the client is back.
POST_MATCH_PHASES = frozenset({
    "EndOfGame", "Lobby", "None", "PreEndOfGame", "WaitingForStats", "Matchmaking",
})

GAME_PROCESS_NAME = "league of legends.exe"


def is_match_window_phase(phase: Optional[str]) -> bool:
    return bool(phase) and phase in MATCH_WINDOW_PHASES


def league_game_is_running() -> bool:
    """True when League of Legends.exe is present. Does not open the process."""
    try:
        import psutil
    except Exception:
        return False
    try:
        for proc in psutil.process_iter(attrs=["name"]):
            try:
                name = (proc.info.get("name") or "").lower()
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, KeyError):
                continue
            if name == GAME_PROCESS_NAME:
                return True
    except Exception:
        return False
    return False
