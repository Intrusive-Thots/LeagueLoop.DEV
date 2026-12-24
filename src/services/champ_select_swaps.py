"""Champ-select bench swaps and teammate trades.

The button under the match type asks this module what a click should do.
The League client is the source of the rules; nothing here invents a route.

Verified against the lol-champ-select plugin (client 26.20, lcu.kebs.dev)
and the sessions captured in ``tests/fixtures/lcu`` on 2026-10-22:

* ``GET /lol-champ-select/v1/session`` carries ``trades``: a list of
  ``{cellId, id, state}``. ``state`` is one of ``AVAILABLE``, ``BUSY``,
  ``INVALID``, ``RECEIVED``, ``SENT``. ``BUSY`` is the cooldown (the
  contract has no separate timer). ``pickOrderSwaps`` and ``positionSwaps``
  use the same shape and are not champion trades.
* ``POST /lol-champ-select/v1/session/champion-swaps/{id}/request`` asks the
  player in that contract to trade. ``.../accept`` takes one they offered.
  ``{id}`` is ``trades[].id``, not the cell id.
* ``POST /lol-champ-select/v1/session/bench/swap/{championId}`` swaps a bench
  champion in. The automation sniper already calls this route.

The captured sessions set ``isLegacyChampSelect`` false while still living
on the lol-champ-select plugin (and the sniper already swaps the bench
there). This module stays on that plugin.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Callable, Optional

from utils.logger import Logger

BENCH_SWAP_ENDPOINT = "/lol-champ-select/v1/session/bench/swap/{champion_id}"
CHAMPION_SWAP_ENDPOINT = "/lol-champ-select/v1/session/champion-swaps/{trade_id}/{action}"

_ALLOWED_PREFIXES = (
    "/lol-champ-select/v1/session/bench/swap/",
    "/lol-champ-select/v1/session/champion-swaps/",
)

_POSITIONS = {
    "top": "Top",
    "jungle": "Jungle",
    "middle": "Mid",
    "mid": "Mid",
    "bottom": "Bottom",
    "bot": "Bottom",
    "utility": "Support",
    "support": "Support",
}


def swap_button_visible(enabled: bool, phase: Optional[str]) -> bool:
    """The control exists only during champ select, and only if the user left it on."""
    return bool(enabled) and phase == "ChampSelect"


def champion_label(assets, champion_id: int) -> str:
    """Display name for a champion id, falling back to the DDragon key."""
    if not champion_id:
        return ""
    key = ""
    getter = getattr(assets, "get_champ_name", None)
    if callable(getter):
        try:
            key = getter(champion_id) or ""
        except Exception as exc:
            Logger.debug("ChampSwap", "champion name lookup failed", exc=exc)
            key = ""
    data = getattr(assets, "champ_data", None)
    if isinstance(data, dict) and key:
        info = data.get(key)
        if isinstance(info, dict) and info.get("name"):
            return str(info["name"])
    if key and str(key) != str(champion_id):
        return str(key)
    return str(champion_id)


@dataclass(frozen=True)
class SwapTarget:
    """One icon in the menu, or the champion on the button itself."""

    kind: str
    champion_id: int
    name: str
    locked: bool = False
    cell_id: int = -1
    trade_id: int = 0
    trade_state: str = ""
    detail: str = ""
    endpoint: str = ""
    verb: str = ""
    action_label: str = ""
    blocked_reason: str = ""
    my_champion_id: int = 0

    def signature(self) -> tuple:
        return (
            self.kind, self.champion_id, self.locked, self.cell_id,
            self.trade_id, self.trade_state, self.name, self.action_label,
            self.blocked_reason, self.detail,
        )


@dataclass(frozen=True)
class Roster:
    mine: Optional[SwapTarget]
    teammates: tuple
    bench: tuple

    def signature(self) -> tuple:
        mine = self.mine.signature() if self.mine else None
        return (
            mine,
            tuple(item.signature() for item in self.teammates),
            tuple(item.signature() for item in self.bench),
        )


@dataclass(frozen=True)
class PendingTrade:
    """A request the client accepted. The next session tells us how it ended."""

    trade_id: int
    cell_id: int
    champion_id: int
    champion_name: str
    my_champion_id: int
    saw_sent: bool = False


@dataclass(frozen=True)
class SwapResult:
    ok: bool
    message: str
    pending: Optional[PendingTrade] = None


def build_roster(session, names: Callable[[int], str]) -> Roster:
    """Teammates who hold a champion, then the bench. The local player is the button."""
    if not isinstance(session, dict):
        return Roster(None, (), ())

    trades = _trades_by_cell(session)
    me_cell = _int(session.get("localPlayerCellId"), -1)
    me_player = None
    teammates = []

    team = session.get("myTeam")
    if not isinstance(team, list):
        team = []

    for player in team:
        if not isinstance(player, dict):
            continue
        if _int(player.get("cellId"), -1) == me_cell:
            me_player = player
            break

    my_id, _my_locked = _held(me_player) if me_player else (0, False)
    mine = _mine_target(me_player, names) if me_player else None

    for player in sorted(team, key=lambda p: _int(p.get("cellId"), 0) if isinstance(p, dict) else 0):
        if not isinstance(player, dict):
            continue
        cell = _int(player.get("cellId"), -1)
        if cell == me_cell:
            continue
        champ_id, locked = _held(player)
        if champ_id <= 0:
            continue
        name = _name(names, champ_id)
        trade = trades.get(cell) or {}
        state = str(trade.get("state") or "").upper()
        trade_id = _int(trade.get("id"), 0)
        endpoint, verb, label, blocked = _trade_plan(name, state, trade_id, locked)
        teammates.append(SwapTarget(
            kind="teammate",
            champion_id=champ_id,
            name=name,
            locked=locked,
            cell_id=cell,
            trade_id=trade_id,
            trade_state=state,
            detail=_detail(player, locked),
            endpoint=endpoint,
            verb=verb,
            action_label=label,
            blocked_reason=blocked,
            my_champion_id=my_id,
        ))

    bench = []
    raw_bench = session.get("benchChampions") or []
    if isinstance(raw_bench, list):
        for entry in raw_bench:
            champ_id = _int(entry.get("championId") if isinstance(entry, dict) else entry, 0)
            if champ_id <= 0:
                continue
            name = _name(names, champ_id)
            bench.append(SwapTarget(
                kind="bench",
                champion_id=champ_id,
                name=name,
                locked=True,
                endpoint=BENCH_SWAP_ENDPOINT.format(champion_id=champ_id),
                verb="swap",
                action_label="Swap",
                my_champion_id=my_id,
            ))

    return Roster(mine, tuple(teammates), tuple(bench))


def button_caption(roster: Optional[Roster]) -> str:
    """Text for the closed button: the champion the local player currently holds."""
    mine = roster.mine if roster else None
    if mine is None or mine.champion_id <= 0:
        return "No champion yet"
    if mine.locked:
        return mine.name
    return "{} (hovering)".format(mine.name)


def follow_pending(pending: PendingTrade, session) -> tuple:
    """
    Watch a sent trade across session updates.

    Returns ``(message, pending)``. A message means the trade finished and
    the pending record should be dropped. ``AVAILABLE`` before we have seen
    ``SENT`` is not a failure — the session often arrives one tick late.
    """
    if pending is None or not isinstance(session, dict):
        return None, pending

    me = _player_by_cell(session, _int(session.get("localPlayerCellId"), -1))
    my_id, _locked = _held(me) if me else (0, False)
    if (
        pending.champion_id
        and my_id == pending.champion_id
        and my_id != pending.my_champion_id
    ):
        return "Trade accepted — you're on {}.".format(pending.champion_name), None

    trade = _find_trade(session, pending.trade_id, pending.cell_id)
    if trade is None:
        return None, pending

    state = str(trade.get("state") or "").upper()
    if state == "SENT":
        return None, replace(pending, saw_sent=True)
    # AVAILABLE on the first ticks is the session we clicked, still catching
    # up. BUSY and INVALID are not that snapshot: the request already left.
    if state == "BUSY":
        return (
            "Trade for {} was declined. Wait for the cooldown.".format(pending.champion_name),
            None,
        )
    if state == "INVALID":
        return "Trade for {} is no longer available.".format(pending.champion_name), None
    if not pending.saw_sent:
        return None, pending
    if state == "AVAILABLE":
        return "Trade for {} didn't go through.".format(pending.champion_name), None
    if state == "RECEIVED":
        return None, pending
    return None, pending


def execute_swap(lcu, target: SwapTarget) -> SwapResult:
    """POST the one call this target is allowed to make. Never queues it for later."""
    if target is None or target.blocked_reason or not target.endpoint:
        reason = getattr(target, "blocked_reason", "") or "That swap isn't available."
        return SwapResult(False, reason, None)
    if not any(target.endpoint.startswith(prefix) for prefix in _ALLOWED_PREFIXES):
        return SwapResult(False, "That swap isn't available.", None)
    if lcu is None or getattr(lcu, "is_connected", True) is False:
        return SwapResult(False, "League client isn't connected.", None)
    try:
        response = lcu.request("POST", target.endpoint, None, True)
    except Exception as exc:
        Logger.error("ChampSwap", "request failed", exc=exc, endpoint=target.endpoint)
        return SwapResult(False, "Couldn't reach the League client.", None)
    return interpret_response(response, target)


def interpret_response(response, target: SwapTarget) -> SwapResult:
    """Turn the client's status into a sentence and, for a request, a pending trade."""
    if response is None:
        return SwapResult(False, "League client didn't answer.", None)
    code = getattr(response, "status_code", None)
    try:
        code = int(code)
    except (TypeError, ValueError):
        return SwapResult(False, "League client didn't answer.", None)
    if 200 <= code < 300:
        return _success(target)
    return SwapResult(False, _failure_message(response, target, code), None)


def _success(target: SwapTarget) -> SwapResult:
    if target.verb == "swap":
        return SwapResult(True, "Swapped to {}.".format(target.name), None)
    if target.verb == "accept":
        return SwapResult(True, "Accepted the trade for {}.".format(target.name), None)
    pending = PendingTrade(
        trade_id=target.trade_id,
        cell_id=target.cell_id,
        champion_id=target.champion_id,
        champion_name=target.name,
        my_champion_id=target.my_champion_id,
    )
    return SwapResult(True, "Trade request sent for {}.".format(target.name), pending)


def _failure_message(response, target: SwapTarget, code: int) -> str:
    if target.verb == "swap" and code == 500:
        return "That champion left the bench."
    if code == 404:
        return "Champ select moved on before that went through."
    client = _client_message(response)
    if client:
        return client
    if target.verb == "swap":
        return "Bench swap was refused (HTTP {}).".format(code)
    return "Trade was refused (HTTP {}).".format(code)


def _client_message(response) -> str:
    try:
        body = response.json()
    except Exception:
        return ""
    if not isinstance(body, dict):
        return ""
    message = str(body.get("message") or "").strip()
    if not message or " " not in message or message.startswith("error_"):
        return ""
    return message


def _swap_endpoint(trade_id: int, action: str) -> str:
    return CHAMPION_SWAP_ENDPOINT.format(trade_id=trade_id, action=action)


def _trade_plan(name: str, state: str, trade_id: int, locked: bool) -> tuple:
    if trade_id <= 0:
        return "", "", "No trade", "No champion trade is open with that player."
    if state == "AVAILABLE":
        return _swap_endpoint(trade_id, "request"), "request", "Trade", ""
    if state == "RECEIVED":
        return _swap_endpoint(trade_id, "accept"), "accept", "Accept", ""
    if state == "SENT":
        return "", "", "Sent", "Trade request for {} is already out.".format(name)
    if state == "BUSY":
        return "", "", "Cooldown", "Trade for {} is on cooldown.".format(name)
    if state == "INVALID":
        if not locked:
            return "", "", "Locked", "Can't trade for {} until it's locked in.".format(name)
        return "", "", "Locked", "Can't trade for {} right now.".format(name)
    return "", "", "No trade", "Can't trade for {} right now.".format(name)


def _mine_target(player: dict, names: Callable[[int], str]) -> Optional[SwapTarget]:
    champ_id, locked = _held(player)
    if champ_id <= 0:
        return SwapTarget(kind="mine", champion_id=0, name="", locked=False, cell_id=_int(player.get("cellId"), -1))
    return SwapTarget(
        kind="mine",
        champion_id=champ_id,
        name=_name(names, champ_id),
        locked=locked,
        cell_id=_int(player.get("cellId"), -1),
    )


def _held(player: Optional[dict]) -> tuple:
    """``(champion_id, locked)``. A hover counts; a locked pick wins."""
    if not isinstance(player, dict):
        return 0, False
    champ_id = _int(player.get("championId"), 0)
    if champ_id > 0:
        return champ_id, True
    intent = _int(player.get("championPickIntent"), 0)
    if intent > 0:
        return intent, False
    return 0, False


def _detail(player: dict, locked: bool) -> str:
    parts = []
    position = _POSITIONS.get(str(player.get("assignedPosition") or "").strip().lower())
    if position:
        parts.append(position)
    summoner = str(player.get("gameName") or "").strip()
    if summoner:
        parts.append(summoner)
    if not locked:
        parts.append("hovering")
    return " · ".join(parts)


def _trades_by_cell(session: dict) -> dict:
    out = {}
    raw = session.get("trades")
    if not isinstance(raw, list):
        return out
    for trade in raw:
        if not isinstance(trade, dict):
            continue
        cell = _int(trade.get("cellId"), -1)
        if cell < 0:
            continue
        out[cell] = trade
    return out


def _find_trade(session: dict, trade_id: int, cell_id: int):
    raw = session.get("trades")
    if not isinstance(raw, list):
        return None
    by_cell = None
    for trade in raw:
        if not isinstance(trade, dict):
            continue
        if _int(trade.get("id"), 0) == trade_id:
            return trade
        if _int(trade.get("cellId"), -1) == cell_id:
            by_cell = trade
    return by_cell


def _player_by_cell(session: dict, cell_id: int):
    team = session.get("myTeam")
    if not isinstance(team, list):
        return None
    for player in team:
        if isinstance(player, dict) and _int(player.get("cellId"), -1) == cell_id:
            return player
    return None


def _name(names: Callable[[int], str], champion_id: int) -> str:
    try:
        label = names(champion_id)
    except Exception as exc:
        Logger.debug("ChampSwap", "name resolver failed", exc=exc)
        label = ""
    label = str(label or "").strip()
    return label or str(champion_id)


def _int(value, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default
