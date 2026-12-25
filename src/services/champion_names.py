"""
Champion-name identity for ARAM priority-list matching.

`assets.get_champ_name(cid)` returns the Data Dragon *key* ("Kaisa",
"LeeSin", "MonkeyKing", "DrMundo"), while a user's ARAM priority list may
hold display names ("Kai'Sa", "Lee Sin", "Wukong", "Dr. Mundo"), different
casing, or curly apostrophes. Comparing those with plain `==` silently
misses bench swaps, reroll checks, auto-sort moves and auto-add duplicates.

Matching only: nothing here rewrites a saved list entry.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

_NON_ALNUM = re.compile(r"[^a-z0-9]+")

#: Normalised display name -> normalised Data Dragon key, for champions whose
#: display name is not just the key with spaces/punctuation added.
#: (Same convention as champion_list_import.build_lookup, which accepts both.)
CHAMPION_NAME_ALIASES = {
    "wukong": "monkeyking",
    "nunuwillump": "nunu",
    "renataglasc": "renata",
}


def normalize_champion_name(name: Any) -> str:
    """Lowercase and drop everything but ASCII letters/digits.

    "Kai'Sa" -> "kaisa", "Dr. Mundo" -> "drmundo", "Nunu & Willump" ->
    "nunuwillump". Empty/None -> "".
    """
    if name is None:
        return ""
    return _NON_ALNUM.sub("", str(name).lower())


def champion_match_key(name: Any) -> str:
    """Canonical identity key: normalised, with display-name aliases folded
    onto the Data Dragon key ("Wukong" -> "monkeyking")."""
    key = normalize_champion_name(name)
    return CHAMPION_NAME_ALIASES.get(key, key)


def champion_names_match(a: Any, b: Any) -> bool:
    """True when two champion names refer to the same champion."""
    ka = champion_match_key(a)
    return bool(ka) and ka == champion_match_key(b)


def find_champion_index(names: Iterable[Any], target: Any) -> Optional[int]:
    """Index of the first entry in `names` matching `target`, else None."""
    key = champion_match_key(target)
    if not key:
        return None
    for i, entry in enumerate(names or []):
        if champion_match_key(entry) == key:
            return i
    return None
