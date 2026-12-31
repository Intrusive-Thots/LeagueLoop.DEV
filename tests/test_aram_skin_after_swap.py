"""ARAM-012 / ARAM-013: auto-skin after an ARAM bench swap.

PC debug log, 2026-12-31 09:29:28 ET (and 09:50, 10:54, 11:10):

    ARAM: swapped to LeeSin from the bench   (bench/swap/64 -> 204)
    Equipped skin 'Dragonslayer Trundle' (48006) for champ 48
    Bench sniper stood down: the player overrode its pick. (picked=64 now=48)

The skin step ran on the same tick as the swap with the pre-swap session, and
the skin carousel still listed the old champion's skins. Selecting a Trundle
skin put the player back on Trundle, and the sniper read that as a manual
override. The fake LCU below reproduces that: the carousel lags one request
behind a swap, and selecting a benched champion's skin swaps you back to it.
Fully offline.
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from services.automation import AutomationEngine

TRUNDLE, LEESIN, YASUO, TARIC = 48, 64, 157, 44
NAMES = {TRUNDLE: "Trundle", LEESIN: "LeeSin", YASUO: "Yasuo", TARIC: "Taric"}


class _Res:
    def __init__(self, status, payload=None):
        self.status_code = status
        self._payload = payload

    def json(self):
        return self._payload


class _Assets:
    champ_data: dict = {}

    def __init__(self):
        self.name_to_id = {v.lower(): k for k, v in NAMES.items()}

    def get_champ_name(self, cid):
        return NAMES.get(int(cid or 0), str(cid))

    def get_champ_roles(self, cid):
        return ()

    def preload_champion_icons(self, keys):
        pass


class _Config:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


def _skins_for(cid):
    return [
        {"id": cid * 1000, "championId": cid, "isBase": True, "name": "Base", "unlocked": True},
        {"id": cid * 1000 + 3, "championId": cid, "isBase": False,
         "name": f"{NAMES[cid]} skin 3", "unlocked": True},
        {"id": cid * 1000 + 6, "championId": cid, "isBase": False,
         "name": f"{NAMES[cid]} skin 6", "unlocked": True},
    ]


class _AramLcu:
    """Just enough ARAM champ select to show the race."""

    def __init__(self, me, bench, carousel_lag=1, carousel_has_champion_id=True):
        self.me = me
        self.bench = list(bench)
        self.carousel_champ = me
        self.carousel_lag = carousel_lag
        self._lag_left = 0
        self.with_cid = carousel_has_champion_id
        self.calls = []
        self.is_connected = True

    def session(self):
        return {
            "queueId": 450,
            "benchEnabled": True,
            "localPlayerCellId": 0,
            "myTeam": [{"cellId": 0, "championId": self.me}],
            "theirTeam": [],
            "benchChampions": [{"championId": c} for c in self.bench],
            "actions": [],
        }

    def request(self, method, endpoint, data=None, silent=False, **_kw):
        self.calls.append((method, endpoint, data))
        if method == "POST" and "/bench/swap/" in endpoint:
            cid = int(endpoint.rsplit("/", 1)[1])
            self.bench.remove(cid)
            self.bench.append(self.me)
            self.me = cid
            self._lag_left = self.carousel_lag
            return _Res(204)
        if method == "GET" and endpoint.endswith("/skin-carousel-skins"):
            if self._lag_left > 0:
                self._lag_left -= 1
            else:
                self.carousel_champ = self.me
            skins = _skins_for(self.carousel_champ)
            if not self.with_cid:
                skins = [{k: v for k, v in s.items() if k != "championId"} for s in skins]
            return _Res(200, skins)
        if method == "PATCH" and endpoint.endswith("/my-selection"):
            owner = int(data["selectedSkinId"]) // 1000
            if owner != self.me and owner in self.bench:
                # What the PC log shows: a benched champion's skin swaps you back.
                self.bench.remove(owner)
                self.bench.append(self.me)
                self.me = owner
            return _Res(204)
        return _Res(404)

    def skin_patches(self):
        return [d["selectedSkinId"] for m, e, d in self.calls
                if m == "PATCH" and e.endswith("/my-selection")]

    def set_in_game_mode(self, *_a):
        pass


def _engine(lcu, plist):
    eng = AutomationEngine(
        lcu=lcu, assets=_Assets(),
        config=_Config(**{
            "auto_random_skin": True,
            "auto_reroll": False,
            "priority_picker": {"enabled": True, "list": list(plist)},
        }),
        log_func=lambda *a, **k: None,
    )
    eng._log = MagicMock()
    eng._auto_equip_runes = MagicMock()
    eng._perform_draft_assistant = MagicMock()
    eng._handle_auto_dodge = MagicMock()
    eng._handle_chat_warden = MagicMock()
    eng.stats_func = None
    return eng


def _tick(eng, lcu):
    eng._handle_champ_select("ChampSelect", lcu.session())
    # Let the swap cooldown expire between ticks without sleeping.
    eng._last_priority_swap -= 10


class SkinAfterBenchSwapTests(unittest.TestCase):
    def test_swap_is_not_undone_by_a_stale_skin(self):
        lcu = _AramLcu(me=TRUNDLE, bench=[LEESIN])
        eng = _engine(lcu, ["LeeSin"])
        eng._skin_equipped = True  # Trundle already has a skin from the lock
        eng._skin_equipped_champ_id = TRUNDLE
        eng._last_champ_id = TRUNDLE
        for _ in range(4):
            _tick(eng, lcu)
        self.assertEqual(lcu.me, LEESIN, "the bench swap was undone")
        self.assertFalse(eng._sniper_overridden, "sniper stood down after its own swap")
        patches = lcu.skin_patches()
        self.assertTrue(patches, "no skin was equipped for the swapped-in champion")
        self.assertTrue(all(s // 1000 == LEESIN for s in patches), patches)
        self.assertEqual(len(patches), 1)

    def test_no_skin_patch_on_the_swap_tick(self):
        lcu = _AramLcu(me=TRUNDLE, bench=[LEESIN], carousel_lag=0)
        eng = _engine(lcu, ["LeeSin"])
        eng._skin_equipped = True
        eng._skin_equipped_champ_id = TRUNDLE
        eng._last_champ_id = TRUNDLE
        _tick(eng, lcu)
        self.assertEqual(lcu.me, LEESIN)
        self.assertEqual(lcu.skin_patches(), [], "skin equipped from the pre-swap session")
        _tick(eng, lcu)
        self.assertEqual([s // 1000 for s in lcu.skin_patches()], [LEESIN])

    def test_stale_carousel_waits_for_current_champion(self):
        lcu = _AramLcu(me=LEESIN, bench=[])
        lcu.carousel_champ = TRUNDLE
        lcu._lag_left = 2
        eng = _engine(lcu, [])
        _tick(eng, lcu)
        _tick(eng, lcu)
        self.assertEqual(lcu.skin_patches(), [])
        self.assertFalse(eng._skin_equipped)
        _tick(eng, lcu)
        self.assertEqual([s // 1000 for s in lcu.skin_patches()], [LEESIN])
        self.assertTrue(eng._skin_equipped)

    def test_carousel_without_champion_id_uses_skin_id(self):
        lcu = _AramLcu(me=LEESIN, bench=[], carousel_has_champion_id=False)
        lcu.carousel_champ = TRUNDLE
        lcu._lag_left = 1
        eng = _engine(lcu, [])
        _tick(eng, lcu)
        self.assertEqual(lcu.skin_patches(), [])
        _tick(eng, lcu)
        self.assertEqual([s // 1000 for s in lcu.skin_patches()], [LEESIN])

    def test_real_override_still_gets_a_skin(self):
        lcu = _AramLcu(me=YASUO, bench=[TARIC], carousel_lag=0)
        eng = _engine(lcu, ["Taric"])
        eng._skin_equipped = True
        eng._skin_equipped_champ_id = YASUO
        eng._last_champ_id = YASUO
        _tick(eng, lcu)  # sniper swaps to Taric
        _tick(eng, lcu)  # skin for Taric
        self.assertEqual(lcu.me, TARIC)
        # The player really takes Yasuo back from the bench.
        lcu.bench.remove(YASUO)
        lcu.bench.append(TARIC)
        lcu.me = YASUO
        lcu.carousel_champ = YASUO
        _tick(eng, lcu)
        _tick(eng, lcu)
        self.assertTrue(eng._sniper_overridden)
        self.assertEqual(lcu.me, YASUO)
        self.assertEqual(lcu.skin_patches()[-1] // 1000, YASUO)


class OneSkinPerChampionTests(unittest.TestCase):
    """ARAM-013: lock-in equipped two skins (PC log 09:13:27.800 and .919)."""

    def test_pick_intent_then_champion_id_equips_once(self):
        lcu = _AramLcu(me=TRUNDLE, bench=[])
        eng = _engine(lcu, [])
        hover = lcu.session()
        hover["myTeam"][0] = {"cellId": 0, "championId": 0, "championPickIntent": TRUNDLE}
        eng._handle_champ_select("ChampSelect", hover)
        self.assertEqual(len(lcu.skin_patches()), 1)
        for _ in range(3):
            _tick(eng, lcu)
        self.assertEqual(len(lcu.skin_patches()), 1, lcu.skin_patches())

    def test_new_champion_still_gets_a_new_skin(self):
        lcu = _AramLcu(me=TRUNDLE, bench=[])
        eng = _engine(lcu, [])
        _tick(eng, lcu)
        lcu.me = YASUO
        lcu.carousel_champ = YASUO
        _tick(eng, lcu)
        self.assertEqual([s // 1000 for s in lcu.skin_patches()], [TRUNDLE, YASUO])


if __name__ == "__main__":
    unittest.main()
