"""
ARAM-010: the sniper must not act before the server has rolled your champion.

Recorded from James's PC debug log, 2026-12-29 11:57:37-11:57:54 (ARAM
Mayhem): champ select opened with a pick action in progress, Lucian (236) on
the bench and no champion assigned yet. The sniper POSTed
/bench/swap/236 five times (every 204, none landed), then Alistar (12) was
rolled, the sniper read that as the player overriding its pick and stood down
for the draft -- so Lucian was never taken.
"""
import os
import unittest

os.environ.setdefault("PYSTRAY_BACKEND", "dummy")

from tests.test_aram_picker_control import Engine


NAMES = {236: "Lucian", 12: "Alistar", 136: "AurelionSol", 30: "Karthus"}


class _Assets:
    def get_champ_name(self, cid):
        return NAMES.get(cid, str(cid))


def mayhem_session(my_champ, bench):
    return {
        "localPlayerCellId": 3,
        "benchEnabled": True,
        "queueId": 2400,
        "myTeam": [
            {"cellId": 3, "championId": my_champ},
            {"cellId": 4, "championId": 0},
        ],
        "benchChampions": [{"championId": c} for c in bench],
        "actions": [[{"actorCellId": 3, "type": "pick", "isInProgress": True, "championId": 30}]],
    }


PRIORITY = ["Lucian", "AurelionSol", "Karthus", "Alistar"]


class UnassignedChampionTests(unittest.TestCase):
    def setUp(self):
        self.engine = Engine()
        self.engine.assets = _Assets()

    def _tick(self, my_champ, bench):
        # Every tick in the log was ~2.4s apart, well past the cooldown.
        self.engine._last_priority_swap = 0.0
        return self.engine._perform(mayhem_session(my_champ, bench), PRIORITY)

    def test_no_swap_while_champion_is_unassigned(self):
        for _ in range(5):
            self.assertFalse(self._tick(0, [236, 136]))
        self.assertEqual(self.engine.swaps, [])
        self.assertEqual(self.engine._sniper_picked_id, 0)
        self.assertFalse(self.engine._sniper_overridden)

    def test_recorded_draft_swaps_once_after_the_roll_and_keeps_it(self):
        """Replay of the 11:57 draft: five unassigned ticks, then Alistar."""
        for _ in range(5):
            self._tick(0, [236])
        self.assertEqual(self.engine.swaps, [], "swapped before a champion was rolled")

        # Alistar rolled: Lucian is still on the bench and ranked higher.
        self.assertTrue(self._tick(12, [236]))
        self.assertEqual(self.engine.swaps, [236])
        self.assertFalse(self.engine._sniper_overridden)

        # Swap landed: we are Lucian and Alistar is on the bench (a downgrade).
        self.assertFalse(self._tick(236, [12]))
        self.assertEqual(self.engine.swaps, [236])
        self.assertFalse(self.engine._sniper_overridden)

    def test_the_rolled_champion_is_not_mistaken_for_an_override(self):
        for _ in range(3):
            self._tick(0, [236])
        self._tick(12, [236])
        self.assertFalse(
            any("standing down" in m.lower() for m in self.engine.logs),
            self.engine.logs,
        )

    def test_missing_local_player_is_treated_as_unassigned(self):
        session = mayhem_session(12, [236])
        session["localPlayerCellId"] = 99
        self.engine._last_priority_swap = 0.0
        self.assertFalse(self.engine._perform(session, PRIORITY))
        self.assertEqual(self.engine.swaps, [])

    def test_a_real_override_after_the_roll_still_stands_down(self):
        self._tick(0, [236, 136])
        self._tick(12, [236, 136])  # sniper takes Lucian
        self.assertEqual(self.engine.swaps, [236])
        self._tick(236, [12, 136])  # landed
        # Player swaps to Aurelion Sol themselves.
        self._tick(136, [12, 236])
        self.assertTrue(self.engine._sniper_overridden)
        self.assertEqual(self.engine.swaps, [236])


if __name__ == "__main__":
    unittest.main()
