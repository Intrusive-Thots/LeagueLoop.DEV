"""#58: the compact tracker names phases the way the sidebar header does."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ui.components.phase_label import phase_label  # noqa: E402


class PhaseLabelTests(unittest.TestCase):
    def test_known_phases_use_header_words(self):
        self.assertEqual(phase_label("ChampSelect")[0], "Champ select")
        self.assertEqual(phase_label("ReadyCheck"), ("Match found", "#2ECC71"))
        self.assertEqual(phase_label("InProgress")[0], "In game")
        self.assertEqual(phase_label("EndOfGame")[0], "Post-game")
        self.assertEqual(phase_label("Matchmaking")[0], "In queue")
        self.assertEqual(phase_label("Reconnect")[0], "Game disconnected")

    def test_idle_phases(self):
        for p in ("None", None, "", "Lobby"):
            self.assertEqual(phase_label(p)[0], "Queue idle")

    def test_unknown_phase_is_humanised(self):
        self.assertEqual(phase_label("SomeNewPhase")[0], "Some new phase")

    def test_matches_sidebar_header_titles(self):
        try:
            from ui.app_sidebar import SidebarWidget
        except Exception as exc:  # pragma: no cover - import needs Tk deps
            raise unittest.SkipTest(str(exc))
        hs = SidebarWidget.HEADER_STATES
        self.assertEqual(phase_label("ChampSelect")[0], hs["champ_select"][0])
        self.assertEqual(phase_label("ReadyCheck")[0], hs["ready"][0])
        self.assertEqual(phase_label("InProgress")[0], hs["in_game"][0])
        self.assertEqual(phase_label("EndOfGame")[0], hs["post_game"][0])
        self.assertEqual(phase_label("Reconnect")[0], hs["reconnect"][0])
        self.assertEqual(phase_label("None")[0], hs["idle"][0])


class MiniPlayerPhaseTests(unittest.TestCase):
    def test_mini_player_shows_label_not_raw_phase(self):
        try:
            import customtkinter as ctk
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        self.addCleanup(root.destroy)
        from ui.components.mini_player import MiniPlayer
        mp = MiniPlayer(root)
        self.addCleanup(mp.destroy)
        mp.update_state("ChampSelect")
        self.assertEqual(mp.lbl_status.cget("text"), "Champ select")
        mp.update_state("None")
        self.assertEqual(mp.lbl_status.cget("text"), "Queue idle")


if __name__ == "__main__":
    unittest.main()
