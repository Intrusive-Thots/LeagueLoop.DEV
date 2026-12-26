"""ARAM-006: champ-select icon preload must not repeat for unchanged champion sets.

Offline only: drives AutomationEngine._handle_champ_select with recorded-style
session dicts and a fake asset manager; no LCU or client is contacted.
"""
import os
import sys
import unittest
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))


class _Config(dict):
    def get(self, key, default=None):
        return dict.get(self, key, default)

    def set(self, key, value, *_a, **_k):
        self[key] = value


def _session(team, bench):
    return {
        "localPlayerCellId": 0,
        "queueId": 450,
        "myTeam": [{"cellId": i, "championId": c} for i, c in enumerate(team)],
        "benchChampions": [{"championId": c} for c in bench],
        "actions": [],
    }


class ChampSelectPreloadDedupeTests(unittest.TestCase):
    def _engine(self):
        from services.automation import AutomationEngine

        eng = AutomationEngine.__new__(AutomationEngine)
        eng.paused = False
        eng.config = _Config({"priority_picker": {"enabled": False, "list": []}})
        eng.assets = MagicMock()
        eng.assets.get_champ_name.side_effect = lambda cid: "Champ%d" % cid
        eng.stats_func = None
        eng.current_queue_id = 450
        eng._tracked_champ_select_data = None
        eng._hovered_actions = set()
        eng._locked_actions = set()
        eng._last_champ_id = 0
        eng._skin_equipped = True
        eng._runes_equipped = True
        eng._log = lambda *_a, **_k: None
        eng._handle_auto_dodge = lambda *_a, **_k: None
        eng._handle_chat_warden = lambda *_a, **_k: None
        eng._handle_bench = lambda *_a, **_k: None
        eng._get_local_player = AutomationEngine._get_local_player.__get__(eng)
        return eng

    def _calls(self, eng):
        return [set(c.args[0]) for c in eng.assets.preload_champion_icons.call_args_list]

    def test_unchanged_ticks_do_not_repreload(self):
        eng = self._engine()
        s = _session([1, 2, 3], [10, 11])
        for _ in range(6):
            eng._handle_champ_select("ChampSelect", _session([1, 2, 3], [10, 11]))
        # Same IDs in a different order is still unchanged.
        eng._handle_champ_select("ChampSelect", _session([3, 1, 2], [11, 10]))
        self.assertEqual(self._calls(eng), [{1, 2, 3, 10, 11}])
        self.assertEqual(eng._cs_preloaded_champ_ids, frozenset({1, 2, 3, 10, 11}))
        self.assertEqual(s["queueId"], 450)

    def test_new_bench_champion_preloads_only_the_delta(self):
        eng = self._engine()
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10, 12]))
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10, 12]))
        self.assertEqual(self._calls(eng), [{1, 2, 10}, {12}])

    def test_subset_after_champion_leaves_does_not_repreload(self):
        eng = self._engine()
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10, 11]))
        # 11 taken off the bench; remaining set is a subset.
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        # 11 returns: already preloaded this champ select.
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10, 11]))
        self.assertEqual(self._calls(eng), [{1, 2, 10, 11}])

    def test_leaving_champ_select_resets_tracking(self):
        eng = self._engine()
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        eng._handle_champ_select("Lobby", None)
        self.assertEqual(eng._cs_preloaded_champ_ids, frozenset())
        # Next draft with the same champions preloads again.
        eng._handle_champ_select("ChampSelect", _session([1, 2], [10]))
        self.assertEqual(self._calls(eng), [{1, 2, 10}, {1, 2, 10}])

    def test_empty_session_does_not_preload(self):
        eng = self._engine()
        eng._handle_champ_select("ChampSelect", _session([], []))
        eng.assets.preload_champion_icons.assert_not_called()


class PreloadChampionIconsCacheTests(unittest.TestCase):
    def setUp(self):
        from services.asset_manager import AssetManager
        self.assets = AssetManager.__new__(AssetManager)
        import threading
        import queue
        from collections import OrderedDict
        self.assets._lock = threading.RLock()
        self.assets._download_queue = queue.PriorityQueue()
        self.assets._queue_counter = 0
        self.assets.icons = OrderedDict()
        self.assets.id_to_key = {1: "Annie", 2: "Olaf", 3: "Galio"}
        self.assets.name_to_id = {"annie": 1, "olaf": 2, "galio": 3}
        self.assets._resolve_champion_key = AssetManager._resolve_champion_key.__get__(self.assets)

    def test_all_cached_skips_prune_and_queue(self):
        for k in ("Annie", "Olaf"):
            self.assets.icons["champion_%s_40x40" % k] = object()
        with patch.object(self.assets, "check_auto_prune_disk_cache", create=True) as prune:
            self.assets.preload_champion_icons([1, 2])
            self.assets.preload_champion_icons([1, "Olaf"])
        prune.assert_not_called()
        self.assertTrue(self.assets._download_queue.empty())
        self.assertEqual(self.assets._queue_counter, 0)

    def test_uncached_icons_still_prune_once_and_queue(self):
        self.assets.icons["champion_Annie_40x40"] = object()
        with patch.object(self.assets, "check_auto_prune_disk_cache", create=True) as prune:
            self.assets.preload_champion_icons([1, 2, 3, 2])
        prune.assert_called_once()
        queued = []
        while not self.assets._download_queue.empty():
            queued.append(self.assets._download_queue.get())
        self.assertEqual(len(queued), 2)

    def test_empty_and_unresolvable_skip_prune(self):
        with patch.object(self.assets, "check_auto_prune_disk_cache", create=True) as prune:
            self.assets.preload_champion_icons([])
            self.assets.preload_champion_icons([0, None])
            self.assets.preload_champion_icons([999])  # unknown id resolves to None
        prune.assert_not_called()
        self.assertTrue(self.assets._download_queue.empty())


if __name__ == "__main__":
    unittest.main()
