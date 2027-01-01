"""ARAM-015: ARAM Mayhem locked a random card immediately, then lost the priority swap.

PC debug log, 2027-01-01 (ET), installed 2-12-365-2028. Every Mayhem champ
select opened with the draft assistant hovering and locking a dealt card
within ~3 s, e.g. 12:17:15 `Draft: Hovering Pick Twitch`, 12:17:17 `Draft:
Locking Pick Twitch`. The bench sniper then swapped to a higher priority
champion (12:17:26 `ARAM: swapped to Draven from the bench`, 204), and 2 s
later 12:17:28 `Bench sniper stood down: the player overrode its pick.
(picked=119 now=29)`. No skin or other request was sent in between, and the
swapped-in champion never showed up. Same pattern at 05:51 (Blitzcrank /
Urgot), 07:29 (Talon / Amumu), 07:57 (Varus / Mordekaiser) and 11:57
(MasterYi / Malzahar).

Fully offline.
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from services.automation import AutomationEngine

KARTHUS, DRAVEN, TWITCH, KOGMAW, TEEMO = 30, 119, 29, 96, 17
NAMES = {KARTHUS: "Karthus", DRAVEN: "Draven", TWITCH: "Twitch",
         KOGMAW: "KogMaw", TEEMO: "Teemo"}
PRIORITY = ["Karthus", "Draven", "Twitch", "KogMaw", "Teemo"]
SUBSET = "/lol-lobby-team-builder/champ-select/v1/subset-champion-list"


class Res:
    def __init__(self, status, body=None):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class Assets:
    champ_data: dict = {}
    name_to_id = {v.lower(): k for k, v in NAMES.items()}

    def get_champ_name(self, cid):
        return NAMES.get(int(cid or 0), "")

    def get_champ_roles(self, cid):
        return ()

    def preload_champion_icons(self, keys):
        pass


class Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class MayhemLcu:
    """Mayhem champ select where a bench swap does not stick while our card
    pick action is locked, and sticks once we simply hold a champion."""

    def __init__(self, me=0, bench=(DRAVEN, KOGMAW), card_locked=False, pick_open=True):
        self.me = me
        self.bench = list(bench)
        self.card_locked = card_locked
        self.pick_open = pick_open
        self.calls = []
        self.is_connected = True

    def session(self):
        actions = [[{
            "id": 7, "actorCellId": 0, "type": "pick",
            "isInProgress": self.pick_open and not self.card_locked,
            "completed": self.card_locked or not self.pick_open,
            "championId": self.me if self.card_locked else 0,
        }]]
        return {
            "queueId": 2400,
            "allowSubsetChampionPicks": True,
            "benchEnabled": True,
            "localPlayerCellId": 0,
            "myTeam": [{"cellId": 0, "championId": self.me, "championPickIntent": 0}],
            "theirTeam": [],
            "bannedChampions": [],
            "benchChampions": [{"championId": c} for c in self.bench],
            "actions": actions,
        }

    def request(self, method, endpoint, data=None, silent=False, **_kw):
        self.calls.append((method, endpoint, data))
        if method == "GET" and endpoint == SUBSET:
            return Res(200, [TWITCH, TEEMO])
        if method == "PATCH" and "/actions/" in endpoint:
            if (data or {}).get("completed"):
                self.card_locked = True
                self.me = int(data.get("championId") or self.me)
            return Res(204)
        if method == "POST" and "/bench/swap/" in endpoint:
            cid = int(endpoint.rsplit("/", 1)[1])
            if self.card_locked:
                return Res(204)  # accepted, ignored: champion stays the locked card
            if cid in self.bench:
                self.bench.remove(cid)
                if self.me:
                    self.bench.append(self.me)
                self.me = cid
            return Res(204)
        return Res(404)

    def action_patches(self):
        return [(e, d) for m, e, d in self.calls if m == "PATCH" and "/actions/" in e]

    def swaps(self):
        return [e for m, e, _d in self.calls if m == "POST" and "/bench/swap/" in e]

    def set_in_game_mode(self, *_a):
        pass


def engine(lcu, picker_on=True, plist=PRIORITY):
    eng = AutomationEngine(
        lcu=lcu, assets=Assets(),
        config=Config(**{
            "auto_lock_in": True,
            "auto_hover": True,
            "auto_random_skin": False,
            "priority_picker": {"enabled": picker_on, "list": list(plist)},
        }),
        log_func=lambda *a, **k: None,
    )
    eng._log = MagicMock()
    eng._auto_equip_runes = MagicMock()
    eng._equip_random_skin = MagicMock()
    eng._handle_auto_dodge = MagicMock()
    eng._handle_chat_warden = MagicMock()
    eng.stats_func = None
    return eng


def tick(eng, lcu):
    eng._last_draft_action_time = 0.0
    eng._last_priority_swap -= 10
    eng._handle_champ_select("ChampSelect", lcu.session())


class MayhemCardPickWithPickerOn(unittest.TestCase):
    def test_card_is_not_locked_when_aram_picker_is_on(self):
        lcu = MayhemLcu(me=0)
        eng = engine(lcu)
        for _ in range(4):
            tick(eng, lcu)
        self.assertEqual(lcu.action_patches(), [], "locked a dealt card while ARAM Picker is on")
        self.assertFalse(lcu.card_locked)

    def test_after_a_champion_arrives_the_priority_bench_swap_sticks(self):
        lcu = MayhemLcu(me=0)
        eng = engine(lcu)
        for _ in range(3):
            tick(eng, lcu)
        # Card phase ends: the client hands us a champion, pick action closed.
        lcu.me = TWITCH
        lcu.pick_open = False
        for _ in range(3):
            tick(eng, lcu)
        self.assertEqual(lcu.me, DRAVEN)
        self.assertFalse(eng._sniper_overridden)

    def test_picker_off_still_picks_a_card(self):
        lcu = MayhemLcu(me=0)
        eng = engine(lcu, picker_on=False)
        for _ in range(3):
            tick(eng, lcu)
        self.assertTrue(lcu.action_patches(), "Mayhem card pick stopped with the picker off")

    def test_normal_draft_is_unaffected_by_picker_switch(self):
        lcu = MayhemLcu(me=0, bench=())
        eng = engine(lcu)
        session = lcu.session()
        session["queueId"] = 420
        session["allowSubsetChampionPicks"] = False
        session["benchEnabled"] = False
        eng._last_draft_action_time = 0.0
        eng._handle_champ_select("ChampSelect", session)
        self.assertTrue(lcu.action_patches(), "ranked draft pick was skipped")


if __name__ == "__main__":
    unittest.main()
