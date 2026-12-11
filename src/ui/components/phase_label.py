"""Plain-language names for LCU gameflow phases (#58).

The compact tracker used to print the raw phase ("Phase: ChampSelect",
"Phase: None"). These are the same words the sidebar's session header uses
(``SidebarWidget.HEADER_STATES``), so both surfaces describe a phase alike.
"""
import re

_PRIMARY = "#F0E6D2"

# phase -> (label, text colour); colours match the header's title colours.
PHASE_LABELS = {
    "None": ("Queue idle", _PRIMARY),
    "Lobby": ("Queue idle", _PRIMARY),
    "Matchmaking": ("In queue", _PRIMARY),
    "CheckedIntoTournament": ("In queue", _PRIMARY),
    "ReadyCheck": ("Match found", "#2ECC71"),
    "ChampSelect": ("Champ select", _PRIMARY),
    "GameStart": ("Loading game", _PRIMARY),
    "InProgress": ("In game", _PRIMARY),
    "WaitingForStats": ("Post-game", _PRIMARY),
    "PreEndOfGame": ("Post-game", _PRIMARY),
    "EndOfGame": ("Post-game", _PRIMARY),
    "Reconnect": ("Game disconnected", "#FF6B6B"),
    "Disconnected": ("Client not running", "#A0A7B4"),
}


def phase_label(phase) -> tuple:
    """Return ``(label, colour)`` for a gameflow phase string."""
    if not phase:
        return PHASE_LABELS["None"]
    key = str(phase)
    if key in PHASE_LABELS:
        return PHASE_LABELS[key]
    # Unknown future phase: "SomeNewPhase" -> "Some new phase", never raw CamelCase.
    words = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", key).split()
    text = " ".join([words[0]] + [w.lower() for w in words[1:]]) if words else key
    return (text, _PRIMARY)
