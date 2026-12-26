"""
The ARAM Picker must obey its switch, and must not fight the player.

All three of these were reported together and are one experience: "sometimes
it doesn't pick, sometimes it picks and I can't turn it off, and it keeps
switching back to the champion it chose even though the icon says off."

Every number here comes from the user's own debug log.
"""
import os
import unittest

os.environ.setdefault("PYSTRAY_BACKEND", "dummy")


class Assets:
    NAMES = {38: "Kassadin", 78: "Poppy", 33: "Rammus", 17: "Teemo"}

    def get_champ_name(self, cid):
        return self.NAMES.get(cid, str(cid))


class Engine:
    """The sniper, lifted off AutomationEngine without its constructor."""

    def __init__(self):
        from services.automation import AutomationEngine

        self.assets = Assets()
        self.swaps = []
        self.logs = []
        self._last_priority_swap = 0.0
        self._sniper_picked_id = 0
        self._sniper_swap_acquired = False
        self._sniper_overridden = False
        self._skin_equipped = False
        self._perform = AutomationEngine._perform_priority_sniper.__get__(self)
        self._get_local_player = AutomationEngine._get_local_player.__get__(self)

    def _log(self, message):
        self.logs.append(message)

    def _act(self, method, endpoint, what="", **detail):
        self.swaps.append(int(endpoint.rsplit("/", 1)[-1]))
        return True


def session(my_champ, bench):
    return {
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": my_champ}],
        "benchChampions": [{"championId": c} for c in bench],
    }


PRIORITY = ["Poppy", "Rammus", "Kassadin", "Teemo"]


class SniperStandsDownTests(unittest.TestCase):
    """The log shows it swapping to Poppy at 00:39:57, 00:40:08 and 00:40:16 —
    three times in nineteen seconds, because the player kept swapping away and
    it kept swapping back."""

    def setUp(self):
        self.engine = Engine()

    def test_it_swaps_to_the_best_bench_champion(self):
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.assertEqual(self.engine.swaps, [78])

    def test_it_does_not_swap_back_after_the_player_overrides_it(self):
        """The bug, exactly: pick Poppy, player takes Teemo, Poppy is back on
        the bench and still ranked higher — so it took Poppy again."""
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.assertEqual(self.engine.swaps, [78])

        # Player swaps away; the cooldown has passed.
        self.engine._last_priority_swap = 0.0
        self.engine._perform(session(17, [78, 33]), PRIORITY)

        self.assertEqual(
            self.engine.swaps, [78], "it swapped back over the player's choice"
        )
        self.assertTrue(self.engine._sniper_overridden)

    def test_standing_down_is_explained_not_silent(self):
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.engine._last_priority_swap = 0.0
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.assertTrue(
            any("standing down" in m.lower() for m in self.engine.logs),
            self.engine.logs,
        )

    def test_it_stays_stood_down_for_the_rest_of_the_draft(self):
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.engine._last_priority_swap = 0.0
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        for _ in range(5):
            self.engine._last_priority_swap = 0.0
            self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.assertEqual(len(self.engine.swaps), 1)

    def test_keeping_the_champion_it_chose_is_not_an_override(self):
        """Standing down on its own pick would disable it for no reason."""
        self.engine._perform(session(17, [78, 33]), PRIORITY)
        self.engine._last_priority_swap = 0.0
        # Still on Poppy; only Rammus left on the bench, which is a downgrade.
        self.engine._perform(session(78, [33]), PRIORITY)
        self.assertFalse(self.engine._sniper_overridden)
        self.assertEqual(self.engine.swaps, [78])

    def test_a_cooldown_alone_could_never_have_fixed_this(self):
        """The situation is identical every time the cooldown expires, which
        is why the original guard did not help."""
        import inspect

        from services.automation import AutomationEngine

        body = inspect.getsource(AutomationEngine._perform_priority_sniper)
        self.assertIn("_sniper_overridden", body)


class OneSwitchTests(unittest.TestCase):
    """`aram_bench_swap OR priority_picker.enabled` meant either flag could
    enable the feature and neither could disable it."""

    def test_the_engine_reads_one_key_only(self):
        import inspect

        from services.automation import AutomationEngine

        body = inspect.getsource(AutomationEngine._handle_champ_select)
        self.assertNotIn(
            'self.config.get("aram_bench_swap"', body,
            "the retired flag can still force the sniper on",
        )
        self.assertIn('priority_cfg.get("enabled"', body)


class MigrationTests(unittest.TestCase):
    """Nothing can clear `aram_bench_swap` any more — the Qt screen that wrote
    it is gone — so it must not be left able to affect anything."""

    def _manager(self, cfg):
        from services.config_manager import ConfigManager

        manager = ConfigManager.__new__(ConfigManager)
        manager.cfg = dict(cfg)
        manager.save = lambda: None
        return manager

    def test_an_enabled_legacy_flag_is_folded_into_the_live_setting(self):
        manager = self._manager({"aram_bench_swap": True})
        self.assertEqual(manager.migrate_legacy_keys(), ["aram_bench_swap"])
        self.assertTrue(manager.cfg["priority_picker"]["enabled"])
        self.assertNotIn("aram_bench_swap", manager.cfg)

    def test_a_disabled_legacy_flag_does_not_switch_anything_on(self):
        manager = self._manager(
            {"aram_bench_swap": False, "priority_picker": {"enabled": False}}
        )
        manager.migrate_legacy_keys()
        self.assertFalse(manager.cfg["priority_picker"]["enabled"])
        self.assertNotIn("aram_bench_swap", manager.cfg)

    def test_it_does_not_clobber_the_rest_of_the_priority_settings(self):
        manager = self._manager({
            "aram_bench_swap": True,
            "priority_picker": {"enabled": False, "list": ["Poppy", "Teemo"]},
        })
        manager.migrate_legacy_keys()
        self.assertEqual(manager.cfg["priority_picker"]["list"], ["Poppy", "Teemo"])

    def test_a_config_without_the_legacy_key_is_left_alone(self):
        manager = self._manager({"priority_picker": {"enabled": True}})
        self.assertEqual(manager.migrate_legacy_keys(), [])


class PulseTests(unittest.TestCase):
    """`_start_pulse` passed "" as a colour: `unknown color name ""`, caught
    and logged 6,335 times in one session."""

    def test_no_empty_colour_is_ever_passed(self):
        from pathlib import Path

        body = (Path(__file__).resolve().parent.parent / "src" / "ui" /
                "components" / "toggle_row.py").read_text(encoding="utf-8")
        self.assertNotIn('text_color=get_color("colors.accent.gold") if not', body)

    def test_both_halves_of_the_pulse_are_real_colours(self):
        from ui.components.toggle_row import PULSE_DIM_GOLD

        self.assertTrue(PULSE_DIM_GOLD.startswith("#"))
        self.assertEqual(len(PULSE_DIM_GOLD), 7)




class FailedSwapAndRerollGuardTests(unittest.TestCase):
    """ARAM-001: A failed bench swap must not trigger a false user-override
    stand-down, and auto-reroll must not fire over a manual override or on
    the same tick as a bench swap."""

    def _make_bench_engine(self, act_results=None, auto_reroll=True):
        from services.automation import AutomationEngine

        eng = AutomationEngine.__new__(AutomationEngine)
        eng.assets = Assets()
        eng.config = _DictConfig({
            "priority_picker": {"enabled": True, "list": ["Poppy", "Rammus", "Kassadin", "Teemo"]},
            "aram_auto_reroll": auto_reroll,
        })
        eng._last_priority_swap = 0.0
        eng._last_reroll_time = 0.0
        eng._sniper_picked_id = 0
        eng._sniper_swap_acquired = False
        eng._sniper_overridden = False
        eng._skin_equipped = True
        eng.logs = []
        eng.actions = []
        results = list(act_results) if act_results is not None else [True]

        def _act(method, endpoint, data=None, *, what="", **detail):
            eng.actions.append((method, endpoint))
            return results.pop(0) if results else True

        eng._log = eng.logs.append
        eng._act = _act
        return eng

    def test_failed_bench_swap_does_not_trigger_false_override(self):
        # First swap (Poppy 78) fails with HTTP 500 -> False.
        # Second swap (Rammus 33) succeeds -> True.
        eng = self._make_bench_engine(act_results=[False, True], auto_reroll=False)

        swapped = eng._perform_priority_sniper(session(17, [78, 33]), PRIORITY)
        self.assertFalse(swapped)
        self.assertEqual(eng._sniper_picked_id, 0)
        self.assertFalse(eng._sniper_overridden)
        self.assertTrue(eng._skin_equipped)

        # Next tick after cooldown: Poppy is gone, Rammus is on bench.
        # Sniper must still be active (not falsely stood down) and swap to Rammus.
        eng._last_priority_swap = 0.0
        swapped2 = eng._perform_priority_sniper(session(17, [33]), PRIORITY)
        self.assertTrue(swapped2)
        self.assertFalse(eng._sniper_overridden)
        self.assertEqual(eng._sniper_picked_id, 33)
        self.assertFalse(eng._skin_equipped)
        self.assertEqual(
            [ep for _, ep in eng.actions],
            [
                "/lol-champ-select/v1/session/bench/swap/78",
                "/lol-champ-select/v1/session/bench/swap/33",
            ],
        )

    def test_reroll_does_not_fire_on_same_tick_as_sniper_swap(self):
        # Player starts with unranked champ 99; Teemo (rank 4, outside top 3) is on bench.
        # Sniper swaps to Teemo; _maybe_reroll must NOT immediately reroll on the stale snapshot.
        eng = self._make_bench_engine(act_results=[True], auto_reroll=True)
        sess = {
            "localPlayerCellId": 0,
            "rerollsRemaining": 2,
            "myTeam": [{"cellId": 0, "championId": 99}],
            "benchChampions": [{"championId": 17}],
        }
        eng._handle_bench(sess, sess["myTeam"], sess["benchChampions"])
        self.assertEqual(
            [ep for _, ep in eng.actions],
            ["/lol-champ-select/v1/session/bench/swap/17"],
        )

    def test_reroll_respects_sniper_override(self):
        # Sniper swapped to Poppy (78); player manually swapped away to Teemo (17, outside top 3).
        # Sniper stands down AND _maybe_reroll must NOT spend a reroll on Teemo.
        eng = self._make_bench_engine(act_results=[True, True], auto_reroll=True)
        sess = {
            "localPlayerCellId": 0,
            "rerollsRemaining": 2,
            "myTeam": [{"cellId": 0, "championId": 17}],
            "benchChampions": [{"championId": 78}],
        }
        # Tick 1: sniper swaps to Poppy.
        eng._handle_bench(sess, sess["myTeam"], sess["benchChampions"])
        self.assertEqual(len(eng.actions), 1)

        # Tick 2 after cooldown: player overrode to Teemo; bench has only unranked champ 99
        # (so bench no longer blocks reroll by itself).
        eng._last_priority_swap = 0.0
        sess2 = {
            "localPlayerCellId": 0,
            "rerollsRemaining": 2,
            "myTeam": [{"cellId": 0, "championId": 17}],
            "benchChampions": [{"championId": 99}],
        }
        eng._handle_bench(sess2, sess2["myTeam"], sess2["benchChampions"])
        self.assertTrue(eng._sniper_overridden)
        # Still only the single initial swap — no reroll fired.
        self.assertEqual(len(eng.actions), 1)

        # Calling _maybe_reroll directly while overridden is also a no-op.
        eng._maybe_reroll(sess2, PRIORITY)
        self.assertEqual(len(eng.actions), 1)


class _DictConfig:
    def __init__(self, data):
        self._data = dict(data)
        self.set_calls = []

    def get(self, key, default=None):
        return self._data.get(key, default)

    def set(self, key, value):
        self.set_calls.append((key, value))
        self._data[key] = value


class AutoSortOnExitTests(unittest.TestCase):
    """ARAM-002: Auto-sort when ARAM Picker is OFF must only promote on match
    start, must never demote an already higher-ranked champion, and must ignore
    dodges."""

    def _make_engine(self, priority_list, my_champ, bench_champs):
        from services.automation import AutomationEngine

        eng = AutomationEngine.__new__(AutomationEngine)
        eng.paused = False
        eng.config = _DictConfig({
            "priority_picker": {"enabled": False, "list": list(priority_list)},
        })
        eng._tracked_champ_select_data = {
            "my_champ": my_champ,
            "bench": list(bench_champs),
        }
        eng._hovered_actions = set()
        eng._locked_actions = set()
        eng.stats_func = None
        eng.logs = []
        eng._log = eng.logs.append
        return eng

    def test_promotes_lower_ranked_champ_on_game_start(self):
        eng = self._make_engine(
            ["Poppy", "Rammus", "Kassadin", "Teemo"],
            my_champ="Teemo",
            bench_champs=["Rammus", "Kassadin"],
        )
        eng._handle_champ_select("GameStart", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Teemo", "Rammus", "Kassadin"],
        )
        self.assertIsNone(eng._tracked_champ_select_data)

    def test_promotes_unranked_champ_on_in_progress(self):
        eng = self._make_engine(
            ["Poppy", "Rammus", "Kassadin"],
            my_champ="Teemo",
            bench_champs=["Rammus"],
        )
        eng._handle_champ_select("InProgress", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Teemo", "Rammus", "Kassadin"],
        )

    def test_does_not_demote_already_higher_ranked_champ(self):
        eng = self._make_engine(
            ["Poppy", "Rammus", "Kassadin", "Teemo"],
            my_champ="Poppy",
            bench_champs=["Kassadin", "Teemo"],
        )
        eng._handle_champ_select("GameStart", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Rammus", "Kassadin", "Teemo"],
        )
        self.assertEqual(eng.config.set_calls, [])

    def test_does_not_mutate_priority_list_on_dodge(self):
        for dodge_phase in ("Matchmaking", "Lobby", "None"):
            eng = self._make_engine(
                ["Poppy", "Rammus", "Kassadin", "Teemo"],
                my_champ="Teemo",
                bench_champs=["Poppy"],
            )
            eng._handle_champ_select(dodge_phase, None)
            self.assertEqual(
                eng.config.get("priority_picker")["list"],
                ["Poppy", "Rammus", "Kassadin", "Teemo"],
                f"Dodge phase {dodge_phase!r} should not mutate priority list",
            )
            self.assertEqual(eng.config.set_calls, [])
            self.assertIsNone(eng._tracked_champ_select_data)


class _NameAssets:
    """Data Dragon keys, as the real AssetManager.get_champ_name returns."""

    NAMES = {
        38: "Kassadin", 78: "Poppy", 33: "Rammus", 17: "Teemo",
        145: "Kaisa", 64: "LeeSin", 36: "DrMundo", 62: "MonkeyKing",
        20: "Nunu", 888: "Renata", 4: "TwistedFate", 99: "Garen",
    }

    def get_champ_name(self, cid):
        return self.NAMES.get(cid, str(cid))


class _EogResponse:
    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class _EogLcu:
    def __init__(self, champ_id, game_id=4242):
        self.champ_id = champ_id
        self.game_id = game_id
        self.calls = []

    def request(self, method, endpoint, *args, **kwargs):
        self.calls.append((method, endpoint))
        if endpoint == "/lol-end-of-game/v1/eog-stats-block":
            return _EogResponse({
                "gameId": self.game_id,
                "localPlayer": {"championId": self.champ_id, "puuid": "me", "stats": {}},
                "teams": [],
            })
        return None


class AutoAddPositionTests(unittest.TestCase):
    """ARAM-003: aram_auto_add_played must honor auto_add_position ("top" /
    "bottom") and must not mutate the live config dict/list in place."""

    def _make_engine(self, priority_list, played_id=17, **extra):
        from services.automation import AutomationEngine

        cfg = {
            "aram_auto_add_played": True,
            "auto_honor_enabled": False,
            "skip_stats_enabled": True,
            "priority_picker": {"enabled": True, "list": list(priority_list)},
        }
        cfg.update(extra)
        eng = AutomationEngine.__new__(AutomationEngine)
        eng.config = _DictConfig(cfg)
        eng.assets = _NameAssets()
        eng.lcu = _EogLcu(played_id)
        eng.db = None
        eng._honor_handled = False
        eng.logs = []
        eng._log = eng.logs.append
        return eng

    def _run(self, eng):
        eng._handle_end_of_game("EndOfGame")
        return eng.config.get("priority_picker")["list"]

    def test_top_inserts_at_index_zero(self):
        eng = self._make_engine(["Poppy", "Rammus"], played_id=17, auto_add_position="top")
        self.assertEqual(self._run(eng), ["Teemo", "Poppy", "Rammus"])

    def test_bottom_appends(self):
        eng = self._make_engine(["Poppy", "Rammus"], played_id=17, auto_add_position="bottom")
        self.assertEqual(self._run(eng), ["Poppy", "Rammus", "Teemo"])

    def test_missing_position_defaults_to_bottom(self):
        eng = self._make_engine(["Poppy", "Rammus"], played_id=17)
        self.assertNotIn("auto_add_position", eng.config._data)
        self.assertEqual(self._run(eng), ["Poppy", "Rammus", "Teemo"])

    def test_invalid_position_defaults_to_bottom(self):
        for bad in ("middle", "", None, 3):
            eng = self._make_engine(["Poppy"], played_id=17, auto_add_position=bad)
            self.assertEqual(self._run(eng), ["Poppy", "Teemo"], repr(bad))

    def test_top_is_case_insensitive(self):
        eng = self._make_engine(["Poppy"], played_id=17, auto_add_position=" Top ")
        self.assertEqual(self._run(eng), ["Teemo", "Poppy"])

    def test_top_into_empty_list(self):
        eng = self._make_engine([], played_id=17, auto_add_position="top")
        self.assertEqual(self._run(eng), ["Teemo"])

    def test_does_not_mutate_original_config_in_place(self):
        for pos in ("top", "bottom"):
            eng = self._make_engine(["Poppy", "Rammus"], played_id=17, auto_add_position=pos)
            original_cfg = eng.config.get("priority_picker")
            original_list = original_cfg["list"]
            self._run(eng)
            self.assertEqual(original_list, ["Poppy", "Rammus"], pos)
            self.assertEqual(original_cfg["list"], ["Poppy", "Rammus"], pos)
            self.assertIsNot(eng.config.get("priority_picker"), original_cfg, pos)
            self.assertEqual(len(eng.config.set_calls), 1, pos)

    def test_skips_already_present_champion(self):
        eng = self._make_engine(["Poppy", "Teemo"], played_id=17, auto_add_position="top")
        self.assertEqual(self._run(eng), ["Poppy", "Teemo"])
        self.assertEqual(eng.config.set_calls, [])

    def test_skips_differently_cased_or_punctuated_match(self):
        cases = [
            (17, ["teemo"]),
            (145, ["Kai'Sa"]),
            (145, ["kai sa"]),
            (64, ["Lee Sin"]),
            (36, ["Dr. Mundo"]),
            (62, ["Wukong"]),
            (20, ["Nunu & Willump"]),
            (888, ["Renata Glasc"]),
            (4, ["Twisted Fate"]),
        ]
        for cid, plist in cases:
            for pos in ("top", "bottom"):
                eng = self._make_engine(plist, played_id=cid, auto_add_position=pos)
                self.assertEqual(self._run(eng), plist, (cid, plist, pos))
                self.assertEqual(eng.config.set_calls, [], (cid, plist, pos))

    def test_disabled_auto_add_does_nothing(self):
        eng = self._make_engine(["Poppy"], played_id=17, aram_auto_add_played=False,
                                auto_add_position="top")
        self.assertEqual(self._run(eng), ["Poppy"])
        self.assertEqual(eng.config.set_calls, [])


class ChampionNameMatchingTests(unittest.TestCase):
    """ARAM-004: priority list entries match regardless of case, spaces,
    punctuation, or Data Dragon key vs display name."""

    def test_helper_normalizes_special_names(self):
        from services.champion_names import champion_names_match, find_champion_index

        pairs = [
            ("Kaisa", "Kai'Sa"), ("Kaisa", "Kai\u2019Sa"), ("LeeSin", "Lee Sin"),
            ("DrMundo", "Dr. Mundo"), ("MonkeyKing", "Wukong"),
            ("Nunu", "Nunu & Willump"), ("Renata", "Renata Glasc"),
            ("Chogath", "Cho'Gath"), ("KogMaw", "Kog'Maw"), ("Khazix", "Kha'Zix"),
            ("Velkoz", "Vel'Koz"), ("Belveth", "Bel'Veth"), ("KSante", "K'Sante"),
            ("RekSai", "Rek'Sai"), ("JarvanIV", "Jarvan IV"), ("MasterYi", "Master Yi"),
            ("MissFortune", "Miss Fortune"), ("TahmKench", "Tahm Kench"),
            ("TwistedFate", "Twisted Fate"), ("XinZhao", "Xin Zhao"),
            ("AurelionSol", "Aurelion Sol"), ("Leblanc", "LeBlanc"),
            ("Teemo", "TEEMO"),
        ]
        for key, display in pairs:
            self.assertTrue(champion_names_match(key, display), (key, display))
            self.assertTrue(champion_names_match(display, key), (key, display))
        self.assertFalse(champion_names_match("Kaisa", "Kassadin"))
        self.assertFalse(champion_names_match("", ""))
        self.assertFalse(champion_names_match(None, "Poppy"))
        self.assertEqual(find_champion_index(["Poppy", "Kai'Sa"], "Kaisa"), 1)
        self.assertIsNone(find_champion_index(["Poppy"], "Kaisa"))

    def _sniper_engine(self):
        from services.automation import AutomationEngine

        eng = Engine()
        eng.assets = _NameAssets()
        return eng

    def test_sniper_matches_display_names_on_bench(self):
        eng = self._sniper_engine()
        # Bench: Kaisa (145), LeeSin (64). List uses display names.
        eng._perform(session(17, [64, 145]), ["Kai'Sa", "Lee Sin", "Teemo"])
        self.assertEqual(eng.swaps, [145])

    def test_sniper_matches_wukong_alias(self):
        eng = self._sniper_engine()
        eng._perform(session(17, [62]), ["Wukong", "Teemo"])
        self.assertEqual(eng.swaps, [62])

    def test_sniper_recognizes_current_champion_by_display_name(self):
        """Holding Kai'Sa (rank 1, spelled as display name) must not swap down
        to Lee Sin (rank 2) just because the names are spelled differently."""
        eng = self._sniper_engine()
        eng._perform(session(145, [64]), ["Kai'Sa", "Lee Sin", "Teemo"])
        self.assertEqual(eng.swaps, [])

    def test_sniper_still_swaps_up_with_display_name_current(self):
        eng = self._sniper_engine()
        eng._perform(session(64, [145]), ["Kai'Sa", "Lee Sin"])
        self.assertEqual(eng.swaps, [145])

    def _reroll_engine(self, plist):
        from services.automation import AutomationEngine

        eng = AutomationEngine.__new__(AutomationEngine)
        eng.assets = _NameAssets()
        eng.config = _DictConfig({"aram_auto_reroll": True})
        eng._sniper_overridden = False
        eng._last_reroll_time = 0.0
        eng.logs = []
        eng.actions = []
        eng._log = eng.logs.append

        def _act(method, endpoint, data=None, *, what="", **detail):
            eng.actions.append(endpoint)
            return True

        eng._act = _act
        eng.plist = plist
        return eng

    def _reroll_session(self, my_champ, bench=()):
        return {
            "localPlayerCellId": 0,
            "rerollsRemaining": 2,
            "myTeam": [{"cellId": 0, "championId": my_champ}],
            "benchChampions": [{"championId": c} for c in bench],
        }

    def test_reroll_keeps_top3_champion_spelled_differently(self):
        for my_champ, plist in [
            (145, ["Kai'Sa", "Poppy", "Rammus", "Teemo"]),
            (36, ["Poppy", "Dr. Mundo", "Rammus"]),
            (62, ["Poppy", "Rammus", "Wukong"]),
            (20, ["Nunu & Willump", "Poppy", "Rammus"]),
        ]:
            eng = self._reroll_engine(plist)
            eng._maybe_reroll(self._reroll_session(my_champ), plist)
            self.assertEqual(eng.actions, [], (my_champ, plist))

    def test_reroll_defers_when_bench_has_acceptable_display_name(self):
        plist = ["Kai'Sa", "Poppy", "Rammus", "Teemo"]
        eng = self._reroll_engine(plist)
        eng._maybe_reroll(self._reroll_session(99, bench=[145]), plist)
        self.assertEqual(eng.actions, [])

    def test_reroll_still_fires_for_unwanted_champion(self):
        plist = ["Kai'Sa", "Poppy", "Rammus", "Teemo"]
        eng = self._reroll_engine(plist)
        eng._maybe_reroll(self._reroll_session(99, bench=[17]), plist)
        self.assertEqual(eng.actions, ["/lol-champ-select/v1/session/my-selection/reroll"])

    def _sort_engine(self, priority_list, my_champ, bench_champs):
        from services.automation import AutomationEngine

        eng = AutomationEngine.__new__(AutomationEngine)
        eng.paused = False
        eng.config = _DictConfig({
            "priority_picker": {"enabled": False, "list": list(priority_list)},
        })
        eng._tracked_champ_select_data = {"my_champ": my_champ, "bench": list(bench_champs)}
        eng._hovered_actions = set()
        eng._locked_actions = set()
        eng.stats_func = None
        eng.logs = []
        eng._log = eng.logs.append
        return eng

    def test_exit_sort_does_not_duplicate_display_name_entry(self):
        # Held Kaisa ranked below bench LeeSin; list spells both as display names.
        eng = self._sort_engine(
            ["Poppy", "Lee Sin", "Rammus", "Kai'Sa"],
            my_champ="Kaisa",
            bench_champs=["LeeSin"],
        )
        eng._handle_champ_select("GameStart", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Kai'Sa", "Lee Sin", "Rammus"],
        )

    def test_exit_sort_does_not_demote_display_name_entry(self):
        eng = self._sort_engine(
            ["Kai'Sa", "Poppy", "Lee Sin"],
            my_champ="Kaisa",
            bench_champs=["LeeSin"],
        )
        eng._handle_champ_select("GameStart", None)
        self.assertEqual(eng.config.get("priority_picker")["list"], ["Kai'Sa", "Poppy", "Lee Sin"])
        self.assertEqual(eng.config.set_calls, [])

    def test_exit_sort_promotes_unranked_champ_above_display_name_bench(self):
        eng = self._sort_engine(
            ["Poppy", "Dr. Mundo", "Rammus"],
            my_champ="Teemo",
            bench_champs=["DrMundo"],
        )
        eng._handle_champ_select("InProgress", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Teemo", "Dr. Mundo", "Rammus"],
        )

    def test_exit_sort_wukong_alias_no_duplicate(self):
        eng = self._sort_engine(
            ["Poppy", "Lee Sin", "Wukong"],
            my_champ="MonkeyKing",
            bench_champs=["LeeSin"],
        )
        eng._handle_champ_select("GameStart", None)
        self.assertEqual(
            eng.config.get("priority_picker")["list"],
            ["Poppy", "Wukong", "Lee Sin"],
        )


if __name__ == "__main__":
    unittest.main()
