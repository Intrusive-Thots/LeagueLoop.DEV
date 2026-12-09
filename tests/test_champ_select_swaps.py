"""Champ-select swap menu: bench swap and teammate trades.

Routes are the ones the current lol-champ-select plugin documents, checked
against sessions captured from a live client (tests/fixtures/lcu).
"""
import copy
import json
import os
import unittest

from core.config_keys import CHAMP_SELECT_SWAP_BUTTON
from services.champ_select_swaps import (
    BENCH_SWAP_ENDPOINT,
    PendingTrade,
    build_roster,
    button_caption,
    champion_label,
    execute_swap,
    follow_pending,
    swap_button_visible,
)
from services.config_manager import DEFAULT_CONFIG

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "lcu")


def _load(name):
    with open(os.path.join(FIX, name), encoding="utf-8") as handle:
        return json.load(handle)


def _names(champion_id):
    return "C{}".format(champion_id)


class _Response:
    def __init__(self, code, body=None):
        self.status_code = code
        self._body = body
        self.text = "" if body is None else str(body)

    def json(self):
        if self._body is None:
            raise ValueError("no body")
        return self._body


class _Lcu:
    def __init__(self, code=204, body=None, connected=True, boom=False):
        self.calls = []
        self.code = code
        self.body = body
        self.is_connected = connected
        self.boom = boom

    def request(self, method, endpoint, data=None, silent=False):
        self.calls.append((method, endpoint, data, silent))
        if self.boom:
            raise RuntimeError("socket dead")
        return _Response(self.code, self.body)


class RosterTests(unittest.TestCase):
    def test_aram_mayhem_lists_teammates_and_the_bench(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        roster = build_roster(session, _names)
        self.assertEqual(roster.mine.champion_id, 13)
        self.assertTrue(roster.mine.locked)
        self.assertEqual(button_caption(roster), "C13")
        self.assertEqual([t.cell_id for t in roster.teammates], [0, 1, 2, 4])
        self.assertNotIn(session["localPlayerCellId"], [t.cell_id for t in roster.teammates])
        self.assertTrue(all(t.trade_state == "AVAILABLE" for t in roster.teammates))
        self.assertTrue(all(t.verb == "request" for t in roster.teammates))
        self.assertEqual(
            roster.teammates[0].endpoint,
            "/lol-champ-select/v1/session/champion-swaps/44/request",
        )
        self.assertEqual(len(roster.bench), 8)
        self.assertEqual(
            roster.bench[0].endpoint,
            BENCH_SWAP_ENDPOINT.format(champion_id=roster.bench[0].champion_id),
        )
        self.assertTrue(roster.bench[0].endpoint.endswith("/bench/swap/5"))

    def test_ranked_trade_uses_the_trade_contract_not_pick_order(self):
        session = _load("champ_select_ranked_team_pick.json")
        roster = build_roster(session, _names)
        self.assertEqual(roster.mine.champion_id, 143)
        locked = next(t for t in roster.teammates if t.cell_id == 5)
        self.assertEqual(locked.champion_id, 51)
        self.assertEqual(locked.action_label, "Trade")
        self.assertEqual(
            locked.endpoint,
            "/lol-champ-select/v1/session/champion-swaps/35/request",
        )
        self.assertNotIn("/33/", locked.endpoint)
        self.assertIn("Bottom", locked.detail)
        hovering = next(t for t in roster.teammates if t.cell_id == 7)
        self.assertFalse(hovering.locked)
        self.assertEqual(hovering.endpoint, "")
        self.assertIn("locked in", hovering.blocked_reason)
        self.assertNotIn(8, [t.cell_id for t in roster.teammates])
        self.assertEqual(roster.bench, ())
        self.assertIn("(hovering)", button_caption(build_roster(
            _hover_only(session), _names
        )))

    def test_busy_is_a_cooldown_and_does_not_call_the_client(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        session["trades"][0]["state"] = "BUSY"
        roster = build_roster(session, _names)
        target = next(t for t in roster.teammates if t.trade_id == session["trades"][0]["id"])
        self.assertEqual(target.action_label, "Cooldown")
        lcu = _Lcu()
        result = execute_swap(lcu, target)
        self.assertFalse(result.ok)
        self.assertIn("cooldown", result.message.lower())
        self.assertEqual(lcu.calls, [])

    def test_sent_invalid_and_missing_contracts_explain_themselves(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        for state, needle in (("SENT", "already out"), ("INVALID", "right now")):
            cloned = copy.deepcopy(session)
            cloned["trades"][0]["state"] = state
            target = next(
                t for t in build_roster(cloned, _names).teammates
                if t.trade_id == cloned["trades"][0]["id"]
            )
            self.assertIn(needle, target.blocked_reason)
            self.assertEqual(target.endpoint, "")
        cloned = copy.deepcopy(session)
        cloned["trades"] = [t for t in cloned["trades"] if t["cellId"] != 0]
        target = next(t for t in build_roster(cloned, _names).teammates if t.cell_id == 0)
        self.assertIn("No champion trade", target.blocked_reason)

    def test_received_trade_is_an_accept(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        session["trades"][0]["state"] = "RECEIVED"
        target = next(
            t for t in build_roster(session, _names).teammates
            if t.trade_id == session["trades"][0]["id"]
        )
        self.assertTrue(target.endpoint.endswith("/accept"))
        self.assertEqual(target.action_label, "Accept")

    def test_empty_session_has_nothing_to_click(self):
        roster = build_roster(None, _names)
        self.assertIsNone(roster.mine)
        self.assertEqual(button_caption(roster), "No champion yet")
        self.assertEqual(build_roster({}, _names).teammates, ())


class ClientCallTests(unittest.TestCase):
    def test_bench_swap_posts_the_documented_route(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        target = build_roster(session, _names).bench[0]
        lcu = _Lcu(204)
        result = execute_swap(lcu, target)
        self.assertTrue(result.ok)
        self.assertEqual(result.pending, None)
        self.assertIn("Swapped to", result.message)
        self.assertEqual(
            lcu.calls,
            [("POST", "/lol-champ-select/v1/session/bench/swap/5", None, True)],
        )

    def test_trade_request_posts_champion_swaps_and_waits(self):
        session = _load("champ_select_ranked_team_pick.json")
        target = next(t for t in build_roster(session, _names).teammates if t.cell_id == 5)
        lcu = _Lcu(200)
        result = execute_swap(lcu, target)
        self.assertTrue(result.ok)
        self.assertIn("Trade request sent", result.message)
        self.assertEqual(result.pending.trade_id, 35)
        self.assertEqual(result.pending.my_champion_id, 143)
        self.assertEqual(
            lcu.calls[0][1],
            "/lol-champ-select/v1/session/champion-swaps/35/request",
        )

    def test_bench_500_and_trade_404_are_failures(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        bench = build_roster(session, _names).bench[0]
        gone = execute_swap(_Lcu(500), bench)
        self.assertFalse(gone.ok)
        self.assertIn("left the bench", gone.message)
        trade = build_roster(session, _names).teammates[0]
        missing = execute_swap(_Lcu(404), trade)
        self.assertIn("moved on", missing.message)
        refused = execute_swap(_Lcu(400, {"message": "error_generic"}), trade)
        self.assertIn("HTTP 400", refused.message)
        told = execute_swap(_Lcu(400, {"message": "Champion is not tradable"}), trade)
        self.assertEqual(told.message, "Champion is not tradable")

    def test_no_client_and_a_dead_socket(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        target = build_roster(session, _names).bench[0]
        offline_lcu = _Lcu(connected=False)
        offline = execute_swap(offline_lcu, target)
        self.assertIn("isn't connected", offline.message)
        self.assertEqual(offline_lcu.calls, [])
        dead = execute_swap(_Lcu(boom=True), target)
        self.assertIn("Couldn't reach", dead.message)
        self.assertIn("didn't answer", execute_swap(_Lcu(code=None), target).message)

    def test_a_trade_is_not_replayed_after_reconnect(self):
        from services.api_handler import LCUClient
        self.assertFalse(LCUClient._may_queue_offline(
            "/lol-champ-select/v1/session/champion-swaps/35/request"
        ))
        self.assertFalse(LCUClient._may_queue_offline(
            "/lol-champ-select/v1/session/bench/swap/5"
        ))


class FollowUpTests(unittest.TestCase):
    def _pending(self):
        return PendingTrade(
            trade_id=35, cell_id=5, champion_id=51,
            champion_name="C51", my_champion_id=143,
        )

    def test_available_before_sent_is_not_a_failure(self):
        session = _load("champ_select_ranked_team_pick.json")
        message, pending = follow_pending(self._pending(), session)
        self.assertIsNone(message)
        self.assertFalse(pending.saw_sent)

    def test_busy_without_seeing_sent_is_still_a_decline(self):
        """The client can skip SENT and land on the cooldown in one update."""
        session = copy.deepcopy(_load("champ_select_ranked_team_pick.json"))
        for trade in session["trades"]:
            if trade["id"] == 35:
                trade["state"] = "BUSY"
        message, pending = follow_pending(self._pending(), session)
        self.assertIn("declined", message)
        self.assertIsNone(pending)

    def test_seeing_sent_then_busy_is_a_decline(self):
        session = copy.deepcopy(_load("champ_select_ranked_team_pick.json"))
        for trade in session["trades"]:
            if trade["id"] == 35:
                trade["state"] = "SENT"
        message, pending = follow_pending(self._pending(), session)
        self.assertIsNone(message)
        self.assertTrue(pending.saw_sent)
        for trade in session["trades"]:
            if trade["id"] == 35:
                trade["state"] = "BUSY"
        message, pending = follow_pending(pending, session)
        self.assertIn("declined", message)
        self.assertIn("cooldown", message.lower())
        self.assertIsNone(pending)

    def test_our_champion_changing_to_theirs_is_an_accept(self):
        session = copy.deepcopy(_load("champ_select_ranked_team_pick.json"))
        for player in session["myTeam"]:
            if player["cellId"] == session["localPlayerCellId"]:
                player["championId"] = 51
        message, pending = follow_pending(self._pending(), session)
        self.assertIn("accepted", message.lower())
        self.assertIsNone(pending)

    def test_sent_then_available_did_not_go_through(self):
        session = copy.deepcopy(_load("champ_select_ranked_team_pick.json"))
        pending = PendingTrade(
            trade_id=35, cell_id=5, champion_id=51,
            champion_name="C51", my_champion_id=143, saw_sent=True,
        )
        message, pending = follow_pending(pending, session)
        self.assertIn("didn't go through", message)
        self.assertIsNone(pending)


class SettingTests(unittest.TestCase):
    def test_the_button_is_on_by_default_and_only_during_champ_select(self):
        self.assertIs(DEFAULT_CONFIG[CHAMP_SELECT_SWAP_BUTTON], True)
        self.assertTrue(swap_button_visible(True, "ChampSelect"))
        self.assertFalse(swap_button_visible(False, "ChampSelect"))
        self.assertFalse(swap_button_visible(True, "Lobby"))
        self.assertFalse(swap_button_visible(True, None))

    def test_display_name_prefers_the_champion_name_over_the_key(self):
        class Assets:
            champ_data = {"MonkeyKing": {"name": "Wukong"}}

            def get_champ_name(self, champion_id):
                return "MonkeyKing" if champion_id == 62 else str(champion_id)

        self.assertEqual(champion_label(Assets(), 62), "Wukong")
        self.assertEqual(champion_label(Assets(), 0), "")


class SidebarHookTests(unittest.TestCase):
    def test_lobby_stats_refreshes_the_swap_bar_and_still_feeds_aram(self):
        from types import SimpleNamespace
        from ui.app_sidebar import SidebarWidget
        from ui.components.aram_list_window import AramListWindow

        session = _load("champ_select_aram_mayhem_ban_pick.json")
        me = next(p for p in session["myTeam"] if p["cellId"] == session["localPlayerCellId"])
        got = {}
        bar = SimpleNamespace(apply_session=lambda payload: got.setdefault("session", payload))
        fake = SimpleNamespace(
            winfo_exists=lambda: True,
            assets=SimpleNamespace(get_champ_name=lambda cid: "C{}".format(cid)),
            master=None,
            champ_swap_bar=bar,
        )
        original = AramListWindow.update_champ_select_state
        AramListWindow.update_champ_select_state = classmethod(
            lambda cls, b, m, t: got.update(bench=b, me=m, team=t)
        )
        try:
            SidebarWidget.update_lobby_stats(
                fake, session["myTeam"], session["benchChampions"], me, session
            )
        finally:
            AramListWindow.update_champ_select_state = original
        self.assertIs(got["session"], session)
        self.assertEqual(got["me"], "C{}".format(me["championId"]))
        self.assertEqual(
            got["bench"],
            ["C{}".format(b["championId"]) for b in session["benchChampions"]],
        )


def _hover_only(session):
    cloned = copy.deepcopy(session)
    for player in cloned["myTeam"]:
        if player["cellId"] == cloned["localPlayerCellId"]:
            player["championPickIntent"] = player["championId"]
            player["championId"] = 0
    return cloned


class _ResponseNoneCode(_Response):
    def __init__(self):
        super().__init__(0)
        self.status_code = None


class DeadCodeTests(unittest.TestCase):
    def test_missing_status_code(self):
        session = _load("champ_select_aram_mayhem_ban_pick.json")
        target = build_roster(session, _names).bench[0]
        lcu = _Lcu()
        lcu.request = lambda *a, **k: _ResponseNoneCode()
        result = execute_swap(lcu, target)
        self.assertIn("didn't answer", result.message)


try:
    import customtkinter  # noqa: F401
    HAVE_TK = True
except Exception:
    HAVE_TK = False


@unittest.skipUnless(HAVE_TK, "CustomTkinter/Tk is not available here")
class BarTests(unittest.TestCase):
    def test_the_button_tracks_phase_setting_and_explains_a_blocked_click(self):
        import customtkinter as ctk
        from ui.components.champ_swap_bar import ChampSwapBar

        class Config:
            def __init__(self, on):
                self.on = on

            def get(self, key, default=None):
                if key == CHAMP_SELECT_SWAP_BUTTON:
                    return self.on
                return default

        class Assets:
            champ_data = {"Ryze": {"name": "Ryze"}}

            def get_champ_name(self, champion_id):
                return "Ryze" if champion_id == 13 else "C{}".format(champion_id)

            def get_icon(self, *_args, **_kwargs):
                return None

        try:
            root = ctk.CTk()
        except Exception as exc:
            raise unittest.SkipTest("no display available: %s" % exc)
        root.geometry("320x520")
        try:
            bar = ChampSwapBar(root, config=Config(True), lcu=_Lcu(), assets=Assets())
            session = _load("champ_select_aram_mayhem_ban_pick.json")
            bar.apply_session(session)
            bar.set_phase("Lobby")
            root.update_idletasks()
            self.assertFalse(bar.winfo_manager())
            bar.set_phase("ChampSelect")
            root.update_idletasks()
            self.assertTrue(bar.winfo_manager())
            self.assertIn("Ryze", bar.toggle.cget("text"))
            bar._toggle_menu()
            root.update_idletasks()
            self.assertIsNotNone(bar._menu)
            self.assertTrue(bar._menu.winfo_exists())
            texts = _widget_texts(bar._menu)
            self.assertIn("Team", texts)
            self.assertIn("Bench", texts)
            self.assertTrue(any(text == "C5" for text in texts), texts)
            blocked = next(t for t in bar._roster.teammates if t.trade_state == "AVAILABLE")
            # Cooldown is a blocked target: no request, and the reason is on screen.
            cooled = next(
                t for t in build_roster(
                    _with_state(session, t_id=blocked.trade_id, state="BUSY"), _names
                ).teammates if t.trade_id == blocked.trade_id
            )
            calls = bar._lcu.calls
            bar.perform(cooled)
            root.update_idletasks()
            self.assertEqual(bar._lcu.calls, calls)
            self.assertIn("cooldown", bar.status.cget("text").lower())
            bar._config.on = False
            bar.sync_visibility()
            root.update_idletasks()
            self.assertFalse(bar.winfo_manager())
        finally:
            try:
                root.destroy()
            except Exception:
                pass


def _with_state(session, t_id, state):
    cloned = copy.deepcopy(session)
    for trade in cloned["trades"]:
        if trade["id"] == t_id:
            trade["state"] = state
    return cloned


def _widget_texts(widget):
    found = []
    try:
        found.append(widget.cget("text"))
    except Exception:
        pass
    for child in widget.winfo_children():
        found.extend(_widget_texts(child))
    return found


if __name__ == "__main__":
    unittest.main()
