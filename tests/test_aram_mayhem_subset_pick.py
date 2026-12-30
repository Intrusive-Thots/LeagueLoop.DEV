"""
ARAM-011: ARAM Mayhem's card phase may only pick an offered champion.

From James's PC debug log, 2026-12-30 07:32 ET (and 2026-12-29 11:57 ET): in
the ARAM Mayhem "Pick Your Champion" phase the draft assistant sent
`Draft: hovered Karthus` / `Draft: locked in Karthus` (PATCH actions/0, both
204), yet Karthus never became the player's champion and the draft ended on
someone else (Kassadin, Alistar). The session carries
`allowSubsetChampionPicks: true`; the offered cards live at
`/lol-lobby-team-builder/champ-select/v1/subset-champion-list`, and the LCU
accepts then ignores a pick for any champion outside that list.

The sessions below are offline fixtures shaped like the recorded Mayhem
sessions in tests/fixtures/lcu (queue 2400, subset picks on, pick in progress,
championId 0). The offered ids are illustrative: the log does not record them.
"""
from __future__ import annotations

import unittest
from unittest.mock import MagicMock

from core.config_keys import AUTO_HOVER, PRIORITY_LIST
from services.automation import AutomationEngine

KARTHUS, KASSADIN, ALISTAR, BRAUM, YORICK = 30, 38, 12, 201, 83
NAMES = {KARTHUS: "Karthus", KASSADIN: "Kassadin", ALISTAR: "Alistar", BRAUM: "Braum", YORICK: "Yorick"}
SUBSET = "/lol-lobby-team-builder/champ-select/v1/subset-champion-list"


class FakeConfig:
    def __init__(self, **values):
        self.values = values

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


class FakeAssets:
    name_to_id = {v.lower(): k for k, v in NAMES.items()}
    champ_data: dict = {}

    def get_champ_name(self, cid):
        return NAMES.get(int(cid), "")

    def get_champ_roles(self, cid):
        return ()

    def preload_champion_icons(self, keys):
        pass


class Res:
    def __init__(self, status, body):
        self.status_code = status
        self._body = body

    def json(self):
        return self._body


class FakeLcu:
    """Answers the subset GET from a recorded-style payload; logs the rest."""

    def __init__(self, subset=None, status=200, raises=False):
        self.subset = subset
        self.status = status
        self.raises = raises
        self.calls = []
        self.is_connected = True

    def request(self, method, endpoint, data=None, silent=False):
        self.calls.append((method, endpoint, data))
        if method == "GET" and endpoint == SUBSET:
            if self.raises:
                raise ConnectionError("client went away")
            if self.subset is None:
                return None
            return Res(self.status, self.subset)
        if method == "PATCH":
            return Res(204, None)
        return None

    def set_in_game_mode(self, *_a):
        pass

    def patches(self):
        return [(e, d) for m, e, d in self.calls if m == "PATCH" and "/actions/" in e]


def mayhem_card_phase(subset_picks=True):
    return {
        "queueId": 2400,
        "allowSubsetChampionPicks": subset_picks,
        "benchEnabled": True,
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": 0, "championPickIntent": 0, "assignedPosition": ""}],
        "theirTeam": [],
        "bannedChampions": [],
        "benchChampions": [],
        "actions": [[
            {"id": 0, "actorCellId": 0, "type": "pick",
             "isInProgress": True, "completed": False, "championId": 0},
        ]],
    }


def engine(lcu, **cfg):
    cfg.setdefault(AUTO_HOVER, True)
    cfg.setdefault("auto_lock_in", True)
    cfg.setdefault(PRIORITY_LIST, [KARTHUS, KASSADIN, BRAUM])
    cfg.setdefault("aram_priority_list", [KARTHUS, KASSADIN, BRAUM])
    cfg.setdefault("auto_random_skin", False)
    eng = AutomationEngine(lcu=lcu, assets=FakeAssets(), config=FakeConfig(**cfg),
                           log_func=lambda *a, **k: None)
    eng._log = MagicMock()
    eng._auto_equip_runes = MagicMock()
    eng._equip_random_skin = MagicMock()
    return eng


def tick(eng, session):
    eng._last_draft_action_time = 0.0
    eng._perform_draft_assistant(session)


class PicksFromTheOfferedCards(unittest.TestCase):
    def test_skips_unoffered_top_choice_and_hovers_best_offered(self):
        lcu = FakeLcu(subset=[ALISTAR, KASSADIN, YORICK])
        eng = engine(lcu)
        tick(eng, mayhem_card_phase())
        self.assertEqual(lcu.patches(), [("/lol-champ-select/v1/session/actions/0", {"championId": KASSADIN})])

    def test_never_sends_the_recorded_karthus_pick(self):
        lcu = FakeLcu(subset=[ALISTAR, KASSADIN, YORICK])
        eng = engine(lcu)
        for _ in range(3):
            tick(eng, mayhem_card_phase())
        self.assertTrue(lcu.patches())
        self.assertNotIn(KARTHUS, [d.get("championId") for _, d in lcu.patches()])

    def test_locks_the_offered_champion_on_the_next_tick(self):
        lcu = FakeLcu(subset=[ALISTAR, KASSADIN, YORICK])
        eng = engine(lcu)
        tick(eng, mayhem_card_phase())
        tick(eng, mayhem_card_phase())
        self.assertEqual(lcu.patches()[-1][1], {"championId": KASSADIN, "completed": True})

    def test_accepts_dict_shaped_subset_entries(self):
        lcu = FakeLcu(subset=[{"championId": BRAUM}, {"championId": ALISTAR}])
        eng = engine(lcu)
        tick(eng, mayhem_card_phase())
        self.assertEqual(lcu.patches()[0][1], {"championId": BRAUM})


class LeavesThePickToYou(unittest.TestCase):
    def test_no_offered_card_on_the_list_sends_nothing_and_says_so_once(self):
        lcu = FakeLcu(subset=[ALISTAR, YORICK])
        eng = engine(lcu)
        tick(eng, mayhem_card_phase())
        tick(eng, mayhem_card_phase())
        self.assertEqual(lcu.patches(), [])
        msgs = [c.args[0] for c in eng._log.call_args_list if "offered" in c.args[0]]
        self.assertEqual(len(msgs), 1)
        self.assertIn("Alistar", msgs[0])
        self.assertIn("Yorick", msgs[0])

    def test_unreadable_subset_sends_nothing(self):
        for lcu in (FakeLcu(subset=None), FakeLcu(subset=[KASSADIN], status=500),
                    FakeLcu(raises=True), FakeLcu(subset={"oops": 1})):
            with self.subTest(lcu=lcu.__dict__):
                eng = engine(lcu)
                tick(eng, mayhem_card_phase())
                self.assertEqual(lcu.patches(), [])


class NormalDraftsAreUnchanged(unittest.TestCase):
    def test_without_subset_picks_the_list_is_used_and_no_subset_get(self):
        lcu = FakeLcu(subset=[ALISTAR])
        eng = engine(lcu)
        tick(eng, mayhem_card_phase(subset_picks=False))
        self.assertEqual(lcu.patches()[0][1], {"championId": KARTHUS})
        self.assertNotIn(SUBSET, [e for _, e, _ in lcu.calls])


if __name__ == "__main__":
    unittest.main()
