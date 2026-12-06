"""
Loot open engine (LCU).

Opens chests / capsules / orbs / mystery containers via:
  GET  /lol-loot/v1/player-loot
  GET  /lol-loot/v1/recipes/initial-item/{lootId}
  POST /lol-loot/v1/recipes/{recipeName}/craft[?repeat=N]

Only OPEN recipes are used — never disenchant, reroll, or event-shop forge.
Originally developed as standalone LootOpener; integrated for LeagueLoop.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from utils.logger import Logger

LogFn = Callable[[str], None]

_OPENABLE_ID_HINTS = re.compile(
    r"(CHEST_|CAPSULE|ORB|EGG|LOOT_MATERIAL_KEY|"
    r"MYSTERY|MATERIAL_key|MATERIAL_key_fragment|"
    r"HEXTECH|MASTERWORK|GLORIOUS|HONOR|EVENT)",
    re.IGNORECASE,
)

_SKIP_TYPES = {
    "CHAMPION",
    "CHAMPION_RENTAL",
    "SKIN",
    "SKIN_RENTAL",
    "WARDSKIN",
    "WARDSKIN_RENTAL",
    "SUMMONERICON",
    "EMOTE",
    "STATSTONE",
    "STATSTONE_SHARD",
    "COMPANION",
    "TFT_COMPANION",
    "CURRENCY",
}

_KEY_FRAGMENT_IDS = re.compile(r"key[_]?fragment", re.IGNORECASE)
_KEY_IDS = re.compile(r"(^|_)key($|_|s$)", re.IGNORECASE)


@dataclass
class LootItem:
    loot_id: str
    name: str
    count: int
    type: str
    display_categories: str
    localized_description: str = ""
    raw: Dict[str, Any] = field(default_factory=dict, repr=False)

    @classmethod
    def from_api(cls, d: Dict[str, Any]) -> "LootItem":
        return cls(
            loot_id=str(d.get("lootId") or d.get("lootName") or ""),
            name=str(
                d.get("localizedName")
                or d.get("itemDesc")
                or d.get("lootName")
                or d.get("lootId")
                or "?"
            ),
            count=int(d.get("count") or 0),
            type=str(d.get("type") or ""),
            display_categories=str(d.get("displayCategories") or ""),
            localized_description=str(d.get("localizedDescription") or ""),
            raw=d,
        )


@dataclass
class OpenPlan:
    loot_id: str
    item_name: str
    recipe_name: str
    slots_payload: List[str]
    times: int
    needs_key: bool = False
    recipe_description: str = ""


@dataclass
class ClaimResult:
    claimed: int = 0
    sources: List[str] = field(default_factory=list)


@dataclass
class OpenResult:
    opened: int = 0
    failed: int = 0
    skipped: int = 0
    keys_crafted: int = 0
    rewards_claimed: int = 0
    details: List[str] = field(default_factory=list)


def _by_id(items: List[LootItem]) -> Dict[str, LootItem]:
    return {i.loot_id: i for i in items if i.loot_id}


def is_likely_openable(item: LootItem) -> bool:
    """Heuristic filter before hitting the recipes endpoint."""
    if item.count <= 0 or not item.loot_id:
        return False
    if item.type.upper() in _SKIP_TYPES:
        return False
    if _KEY_IDS.search(item.loot_id) and not _KEY_FRAGMENT_IDS.search(item.loot_id):
        if "fragment" not in item.loot_id.lower():
            if "chest" not in item.loot_id.lower() or item.loot_id.lower().endswith("_key"):
                if re.search(r"(^|_)(key|keys)$", item.loot_id, re.I) or re.search(
                    r"MATERIAL_key$", item.loot_id, re.I
                ):
                    return False

    cats = item.display_categories.upper()
    if "CHEST" in cats:
        return True
    if item.type.upper() == "CHEST":
        return True
    if _OPENABLE_ID_HINTS.search(item.loot_id):
        if _KEY_FRAGMENT_IDS.search(item.loot_id):
            return False
        if re.search(r"(MATERIAL_key|CHEST_key)$", item.loot_id, re.I):
            return False
        return True
    return False


class LootService:
    """
    Bulk-open LCU loot using the existing LCUClient.

    Expects `lcu` to expose:
      - is_connected: bool
      - request(method, endpoint, data=None, silent=False) -> Response | None
    """

    _ready_endpoint_available: bool = True

    def __init__(self, lcu: Any, log: Optional[LogFn] = None) -> None:
        self.lcu = lcu
        self._log = log or (lambda m: Logger.info("Loot", m))
        self._recipe_cache: Dict[str, List[Dict[str, Any]]] = {}

    def log(self, msg: str) -> None:
        self._log(msg)

    # ── LCU helpers ────────────────────────────────────────────

    def _get_json(self, endpoint: str) -> Any:
        if not getattr(self.lcu, "is_connected", False):
            if hasattr(self.lcu, "connect"):
                self.lcu.connect(silent=True)
        r = self.lcu.request("GET", endpoint, silent=True)
        if r is None or r.status_code != 200:
            return None
        try:
            return r.json()
        except ValueError:
            return None

    def _post(
        self, endpoint: str, body: Any = None
    ) -> Tuple[bool, Any, str]:
        if not getattr(self.lcu, "is_connected", False):
            if hasattr(self.lcu, "connect"):
                self.lcu.connect(silent=True)
        r = self.lcu.request("POST", endpoint, data=body, silent=True)
        if r is None:
            return False, None, "no response / not connected"
        try:
            payload = r.json() if r.content else None
        except ValueError:
            payload = r.text
        if 200 <= r.status_code < 300:
            return True, payload, ""
        msg = ""
        if isinstance(payload, dict):
            msg = str(
                payload.get("message")
                or payload.get("errorCode")
                or payload
            )
        else:
            msg = str(payload) if payload else (r.reason or "error")
        return False, payload, f"HTTP {r.status_code}: {msg}"

    def _put(
        self, endpoint: str, body: Any = None
    ) -> Tuple[bool, Any, str]:
        if not getattr(self.lcu, "is_connected", False):
            if hasattr(self.lcu, "connect"):
                self.lcu.connect(silent=True)
        r = self.lcu.request("PUT", endpoint, data=body, silent=True)
        if r is None:
            return False, None, "no response / not connected"
        try:
            payload = r.json() if r.content else None
        except ValueError:
            payload = r.text
        if 200 <= r.status_code < 300:
            return True, payload, ""
        msg = ""
        if isinstance(payload, dict):
            msg = str(
                payload.get("message")
                or payload.get("errorCode")
                or payload
            )
        else:
            msg = str(payload) if payload else (r.reason or "error")
        return False, payload, f"HTTP {r.status_code}: {msg}"

    # ── inventory ──────────────────────────────────────────────

    def is_ready(self) -> bool:
        """Check if LCU loot subsystem is ready (false while client is booting/loading)."""
        if not LootService._ready_endpoint_available:
            return True
        if not getattr(self.lcu, "is_connected", False):
            if hasattr(self.lcu, "connect"):
                self.lcu.connect(silent=True)
        r = self.lcu.request("GET", "/lol-loot/v1/ready", silent=True)
        if r is None:
            return False
        if r.status_code in (404, 405):
            # Endpoint missing or method not allowed in this client version: bypass
            LootService._ready_endpoint_available = False
            return True
        if r.status_code != 200:
            return False
        try:
            data = r.json()
            if data is False or (isinstance(data, dict) and data.get("ready") is False):
                return False
        except (ValueError, AttributeError):
            pass
        return True

    def fetch_loot(self) -> List[LootItem]:
        if not self.is_ready():
            self.log("Loot subsystem is not ready yet.")
            return []
        data = self._get_json("/lol-loot/v1/player-loot")
        if not isinstance(data, list):
            # Fallback to player-loot-map if array endpoint fails (e.g. HTTP 405 Method Not Allowed)
            map_data = self._get_json("/lol-loot/v1/player-loot-map")
            if isinstance(map_data, dict):
                data = list(map_data.values())
            else:
                self.log("Failed to fetch player loot.")
                return []
        items = [LootItem.from_api(x) for x in data if isinstance(x, dict)]
        items = [i for i in items if i.count > 0]
        items.sort(key=lambda i: (i.display_categories, i.name.lower()))
        return items

    def fetch_recipes(self, loot_id: str) -> List[Dict[str, Any]]:
        if loot_id in self._recipe_cache:
            return self._recipe_cache[loot_id]
        data = self._get_json(f"/lol-loot/v1/recipes/initial-item/{loot_id}")
        recipes = data if isinstance(data, list) else []
        self._recipe_cache[loot_id] = recipes
        return recipes

    def invalidate_recipe_cache(self) -> None:
        self._recipe_cache.clear()

    # ── planning ───────────────────────────────────────────────

    def _open_recipes_for(self, loot_id: str) -> List[Dict[str, Any]]:
        out = []
        for r in self.fetch_recipes(loot_id):
            name = str(r.get("recipeName") or "")
            rtype = str(r.get("type") or "").upper()
            if rtype == "OPEN" or name.upper().endswith("_OPEN"):
                out.append(r)
        return out

    def _slot_loot_ids(self, recipe: Dict[str, Any], primary_id: str) -> List[str]:
        payload: List[str] = []
        slots = recipe.get("slots") or []
        if not slots:
            return [primary_id]
        for slot in sorted(slots, key=lambda s: int(s.get("slotNumber") or 0)):
            ids = slot.get("lootIds") or []
            qty = int(slot.get("quantity") or 1)
            if not ids:
                continue
            chosen = primary_id if primary_id in ids else ids[0]
            for _ in range(max(1, qty)):
                payload.append(chosen)
        return payload or [primary_id]

    def _recipe_needs_key(self, recipe: Dict[str, Any], primary_id: str) -> bool:
        for slot in recipe.get("slots") or []:
            ids = [str(x) for x in (slot.get("lootIds") or [])]
            if any(
                _KEY_IDS.search(i) and not _KEY_FRAGMENT_IDS.search(i) for i in ids
            ):
                if primary_id not in ids:
                    return True
        return False

    def _max_craftable(
        self,
        recipe: Dict[str, Any],
        inventory: Dict[str, LootItem],
        primary_id: str,
        requested: int,
    ) -> int:
        slots = recipe.get("slots") or []
        if not slots:
            inv = inventory.get(primary_id)
            return min(requested, inv.count if inv else 0)

        limits: List[int] = []
        for slot in slots:
            ids = [str(x) for x in (slot.get("lootIds") or [])]
            qty = max(1, int(slot.get("quantity") or 1))
            if not ids:
                continue
            available = sum(
                inventory[lid].count for lid in ids if lid in inventory
            )
            limits.append(available // qty)
        if not limits:
            return 0
        return min(requested, min(limits))

    def plan_opens(
        self,
        items: Optional[List[LootItem]] = None,
        only_ids: Optional[Set[str]] = None,
    ) -> List[OpenPlan]:
        items = items if items is not None else self.fetch_loot()
        inventory = _by_id(items)
        plans: List[OpenPlan] = []

        candidates = [i for i in items if is_likely_openable(i)]
        if only_ids is not None:
            candidates = [i for i in candidates if i.loot_id in only_ids]

        for item in candidates:
            recipes = self._open_recipes_for(item.loot_id)
            if not recipes:
                continue
            recipes = sorted(recipes, key=lambda r: len(r.get("slots") or []))
            recipe = recipes[0]
            payload = self._slot_loot_ids(recipe, item.loot_id)
            times = self._max_craftable(recipe, inventory, item.loot_id, item.count)
            plans.append(
                OpenPlan(
                    loot_id=item.loot_id,
                    item_name=item.name,
                    recipe_name=str(recipe.get("recipeName") or ""),
                    slots_payload=payload,
                    times=times,
                    needs_key=self._recipe_needs_key(recipe, item.loot_id),
                    recipe_description=str(
                        recipe.get("description")
                        or recipe.get("contextMenuText")
                        or ""
                    ),
                )
            )
        return plans

    # ── key fragments ──────────────────────────────────────────

    def count_key_fragments(self, items: Optional[List[LootItem]] = None) -> int:
        """How many key fragments are in the loot, for the preview.

        `open_all` forges these into keys *before* opening anything, and
        `is_likely_openable` excludes fragments from the preview — so the one
        irreversible step the user was never shown was the one that ran first.
        """
        total = 0
        loot = items if items is not None else self.fetch_loot()
        for item in loot:
            if _KEY_FRAGMENT_IDS.search(item.loot_id):
                total += max(0, int(item.count or 0))
        return total

    def count_keys(self, items: Optional[List[LootItem]] = None) -> int:
        """How many forged keys are in the loot."""
        total = 0
        loot = items if items is not None else self.fetch_loot()
        for item in loot:
            if _KEY_IDS.search(item.loot_id) and not _KEY_FRAGMENT_IDS.search(item.loot_id):
                total += max(0, int(item.count or 0))
        return total


    def craft_keys_from_fragments(self) -> int:
        items = self.fetch_loot()
        crafted_total = 0
        for item in items:
            if not _KEY_FRAGMENT_IDS.search(item.loot_id):
                continue
            recipes = self.fetch_recipes(item.loot_id)
            forge = None
            for r in recipes:
                name = str(r.get("recipeName") or "").upper()
                rtype = str(r.get("type") or "").upper()
                if rtype in ("FORGE", "CRAFT") or "FORGE" in name or name.endswith("_KEY"):
                    outs = r.get("outputs") or []
                    out_names = " ".join(str(o.get("lootName") or "") for o in outs)
                    if _KEY_IDS.search(out_names) or "KEY" in name:
                        forge = r
                        break
                    if forge is None:
                        forge = r
            if not forge:
                for r in recipes:
                    if str(r.get("type") or "").upper() not in ("DISENCHANT",):
                        forge = r
                        break
            if not forge:
                self.log(f"No forge recipe for {item.name} ({item.loot_id})")
                continue

            inv = _by_id(self.fetch_loot())
            times = self._max_craftable(forge, inv, item.loot_id, item.count)
            if times <= 0:
                continue
            recipe_name = str(forge.get("recipeName") or "")
            payload = self._slot_loot_ids(forge, item.loot_id)
            ok, n = self._craft(recipe_name, payload, times)
            if ok:
                crafted_total += n
                self.log(f"Crafted {n} key(s) from {item.name}")
            else:
                self.log(f"Failed crafting keys from {item.name}")
        return crafted_total

    # ── craft execution ────────────────────────────────────────

    def _craft(
        self,
        recipe_name: str,
        loot_ids: List[str],
        times: int,
        pause_s: float = 0.12,
    ) -> Tuple[bool, int]:
        if times <= 0 or not recipe_name:
            return False, 0

        base = f"/lol-loot/v1/recipes/{recipe_name}/craft"
        succeeded = 0

        # Crafting is irreversible. Every attempt is recorded before and
        # after, so the log answers "what did it open" without guesswork.
        Logger.info(
            "Loot", f"Crafting {recipe_name} x{times}",
            recipe=recipe_name, times=times, loot_ids=len(loot_ids),
        )

        if times > 1:
            ok, _payload, err = self._post(f"{base}?repeat={times}", body=loot_ids)
            if ok:
                Logger.action(
                    "Loot", f"Opened {times} x {recipe_name}",
                    recipe=recipe_name, count=times,
                )
                return True, times
            Logger.warning(
                "Loot",
                f"Bulk craft of {recipe_name} x{times} failed ({err}); "
                f"falling back to one at a time.",
                recipe=recipe_name, times=times, error=str(err),
            )
            self.log(f"Bulk craft failed ({err}); falling back to singles…")

        for i in range(times):
            ok, _payload, err = self._post(base, body=loot_ids)
            if ok:
                succeeded += 1
            elif "not connected" in err:
                # Do not keep firing at a client that is not there. Each
                # attempt used to be another chance for the transport to
                # queue it for replay later.
                Logger.error(
                    "Loot",
                    "The League Client went away mid-open; stopping here "
                    f"after {succeeded} of {times}.",
                    recipe=recipe_name, completed=succeeded, requested=times,
                )
                break
            else:
                Logger.error(
                    "Loot",
                    f"Craft {i + 1}/{times} of {recipe_name} failed: {err}",
                    recipe=recipe_name, attempt=i + 1, of=times, error=str(err),
                )
                self.log(f"Craft failed for {recipe_name} ({i + 1}/{times}): {err}")
                if "not enough" in err.lower() or "insufficient" in err.lower():
                    break
            if pause_s:
                time.sleep(pause_s)

        if succeeded:
            Logger.action(
                "Loot", f"Opened {succeeded} x {recipe_name}",
                recipe=recipe_name, count=succeeded, requested=times,
            )
        return succeeded > 0, succeeded

    def claim_mission_rewards(self) -> ClaimResult:
        """Claim all completed, unclaimed mission rewards."""
        res = ClaimResult()
        missions = self._get_json("/lol-missions/v1/missions") or []
        if isinstance(missions, list):
            for m in missions:
                if isinstance(m, dict) and m.get("status") == "COMPLETED" and m.get("rewardStatus") == "UNCLAIMED":
                    mid = m.get("id")
                    title = m.get("title", str(mid))
                    ok, _, _ = self._post(f"/lol-missions/v1/missions/{mid}/claim")
                    if ok:
                        res.claimed += 1
                        res.sources.append(f"Mission: {title}")
        return res

    def claim_loot_milestones(self) -> ClaimResult:
        """Claim eligible loot milestones."""
        res = ClaimResult()
        groups = self._get_json("/lol-loot/v1/milestones") or []
        if isinstance(groups, list):
            for g in groups:
                if isinstance(g, dict):
                    milestones = g.get("milestones", [])
                    for ms in milestones:
                        if isinstance(ms, dict) and ms.get("status") == "COMPLETED":
                            ms_id = ms.get("id")
                            ok, _, _ = self._post(f"/lol-loot/v1/milestones/{ms_id}/claim")
                            if ok:
                                res.claimed += 1
                                res.sources.append(f"Milestone {ms_id}")
        return res

    def claim_mastery_and_grants(self) -> ClaimResult:
        """Claim champion mastery milestones and reward grants."""
        res = ClaimResult()
        ok1, _, _ = self._post("/lol-champion-mastery/v1/milestones/claim")
        if ok1:
            res.claimed += 1
            res.sources.append("Mastery Milestones")
        ok2, _, _ = self._post("/lol-rewards/v1/grants/claim")
        if ok2:
            res.claimed += 1
            res.sources.append("Reward Grants")
        return res

    def claim_season_pass_rewards(self) -> ClaimResult:
        """Claim all available Season Pass and Event Pass rewards via Event Hub."""
        res = ClaimResult()
        events = self._get_json("/lol-event-hub/v1/events") or []
        if isinstance(events, list):
            for ev in events:
                if not isinstance(ev, dict):
                    continue
                eid = ev.get("id") or ev.get("eventId")
                if not eid:
                    continue
                ev_name = ev.get("name") or ev.get("title") or eid[:8]

                # Check unclaimed count
                unclaimed = self._get_json(f"/lol-event-hub/v1/events/{eid}/reward-track/unclaimed-rewards")
                uc_count = unclaimed.get("rewardsCount", 0) if isinstance(unclaimed, dict) else 0
                # Live client: every event answered claim-all with 2xx even
                # with nothing to claim, so each run "claimed" one phantom
                # reward per event. Skip events that report zero.
                if isinstance(unclaimed, dict) and uc_count <= 0:
                    continue

                ok, payload, err = self._post(f"/lol-event-hub/v1/events/{eid}/reward-track/claim-all", body={})
                if ok:
                    count = uc_count if uc_count > 0 else 1
                    res.claimed += count
                    res.sources.append(f"Season/Event Pass ({ev_name})")
                    self.log(f"Claimed {count} reward(s) from Season/Event Pass ({ev_name})")
                elif uc_count > 0:
                    self.log(f"Failed claiming Season/Event Pass ({ev_name}): {err}")
        return res

    def claim_season_progression_grants(self) -> ClaimResult:
        """Claim all pending Season Pass progression grants and choice selections."""
        res = ClaimResult()
        grants = self._get_json("/lol-rewards/v1/grants") or []
        if isinstance(grants, list):
            for g in grants:
                if not isinstance(g, dict):
                    continue
                info = g.get("info", {})
                status = info.get("status")
                gid = info.get("id")
                rgid = info.get("rewardGroupId")

                if status == "PENDING_SELECTION" and gid and rgid:
                    reward_group = g.get("rewardGroup") or {}
                    rewards = reward_group.get("rewards", [])
                    sel_ids = [r.get("id") for r in rewards if isinstance(r, dict) and r.get("id")]
                    if sel_ids:
                        sel_cfg = reward_group.get("selectionStrategyConfig") or {}
                        try:
                            min_sel = max(1, int(sel_cfg.get("minSelectionsAllowed") or 1))
                        except (TypeError, ValueError):
                            min_sel = 1
                        if len(sel_ids) < min_sel:
                            self.log(
                                f"Skipping progression grant {gid[:8]}: "
                                f"only {len(sel_ids)} option(s) for min {min_sel}"
                            )
                            continue
                        selections = sel_ids[:min_sel]
                        payload = {
                            "grantId": gid,
                            "rewardGroupId": rgid,
                            "selections": selections,
                        }
                        reward_title = (
                            rewards[0].get("localizations", {}).get("title")
                            if rewards and isinstance(rewards[0], dict)
                            else "Reward"
                        )
                        ok, _, err = self._post(f"/lol-rewards/v1/grants/{gid}/select", body=payload)
                        if not ok and err:
                            import re
                            m = re.search(r"not within range \((\d+)-(\d+)\)", str(err))
                            if m:
                                req_min = int(m.group(1))
                                if req_min > len(selections) and len(sel_ids) >= req_min:
                                    payload["selections"] = sel_ids[:req_min]
                                    ok, _, err = self._post(f"/lol-rewards/v1/grants/{gid}/select", body=payload)
                        if ok:
                            res.claimed += 1
                            res.sources.append(f"Progression: {reward_title}")
                            self.log(f"Claimed progression reward: {reward_title}")
                        else:
                            self.log(f"Failed selecting progression grant {gid[:8]}: {err}")
        return res

    @staticmethod
    def _tft_claimable_ids(tft_pass: Any) -> set:
        """Milestone ids on a TFT pass that this account can claim right now.

        Live payload (tests/fixtures/lcu/tft_active_passes.json): statuses are
        UPCOMING / ACTIVE / REWARDABLE, and a REWARDABLE premium milestone is
        still `isLocked` when the pass is not owned. Only unlocked, not
        already-pending REWARDABLE milestones count.
        """
        ids = set()
        if not isinstance(tft_pass, dict):
            return ids
        for key in ("milestones", "bonuses"):
            for ms in tft_pass.get(key) or ():
                if not isinstance(ms, dict):
                    continue
                if str(ms.get("status") or "").upper() != "REWARDABLE":
                    continue
                if ms.get("isLocked") or ms.get("isClaimRequestPending"):
                    continue
                mid = ms.get("milestoneId") or ms.get("id")
                if mid:
                    ids.add(str(mid))
        return ids

    @staticmethod
    def _tft_pass_id(tft_pass: Any) -> Optional[str]:
        if not isinstance(tft_pass, dict):
            return None
        info = tft_pass.get("info") or {}
        pid = info.get("passId") or tft_pass.get("passId") or tft_pass.get("id")
        return str(pid) if pid else None

    def claim_tft_pass_rewards(self) -> ClaimResult:
        """Claim TFT pass milestones, counting only what actually got claimed.

        This used to PUT claimAllRewards on every active pass and count any
        2xx as one claim, so a pass with nothing claimable (James's live pass:
        one REWARDABLE milestone, but premium and locked) "claimed" a phantom
        reward every run. Now: skip passes with nothing claimable, then count
        claimed milestones from the response, or, if the response does not
        list them, from a re-read of the pass.
        """
        res = ClaimResult()
        passes = self._get_json("/lol-tft-pass/v1/active-passes") or []
        if not isinstance(passes, list):
            return res
        for p in passes:
            if not isinstance(p, dict):
                continue
            pass_id = self._tft_pass_id(p)
            title = (p.get("info") or {}).get("title") or "TFT Pass"
            before = self._tft_claimable_ids(p)
            if not pass_id or not before:
                continue
            ok, payload, err = self._put(
                f"/lol-tft-pass/v1/pass/{pass_id}/milestone/claimAllRewards", body={}
            )
            if not ok:
                self.log(f"Failed claiming {title}: {err}")
                continue
            claimed = self._tft_claimed_from_response(payload, before)
            if claimed is None:
                claimed = self._tft_claimed_from_reread(pass_id, before)
            if claimed > 0:
                res.claimed += claimed
                res.sources.append(f"TFT Pass ({title})")
                self.log(f"Claimed {claimed} reward(s) from {title}")
            else:
                self.log(f"{title}: claim request accepted but nothing was claimed")
        return res

    def _tft_claimed_from_response(self, payload: Any, before: set) -> Optional[int]:
        """Claimed count read from the claim response, or None if it does not say."""
        if isinstance(payload, bool):
            return None
        if isinstance(payload, (int, float)):
            return max(0, int(payload))
        milestones = None
        if isinstance(payload, list):
            milestones = payload
        elif isinstance(payload, dict):
            for key in ("claimedMilestones", "milestones", "rewards"):
                if isinstance(payload.get(key), list):
                    milestones = payload[key]
                    break
            if milestones is None and isinstance(payload.get("info"), dict):
                # The pass itself came back: diff its claimable milestones.
                return len(before - self._tft_claimable_ids(payload))
        if milestones is None:
            return None
        if milestones and all(isinstance(m, dict) for m in milestones) and any(
            "status" in m for m in milestones
        ):
            # A milestone list with statuses: count the ones we expected to
            # claim that are no longer REWARDABLE.
            still = self._tft_claimable_ids({"milestones": milestones})
            listed = {str(m.get("milestoneId") or m.get("id")) for m in milestones}
            return len((before & listed) - still)
        return len(milestones)

    def _tft_claimed_from_reread(self, pass_id: str, before: set) -> int:
        passes = self._get_json("/lol-tft-pass/v1/active-passes")
        if not isinstance(passes, list):
            return 0
        for p in passes:
            if self._tft_pass_id(p) == pass_id:
                return len(before - self._tft_claimable_ids(p))
        return 0

    def claim_ranked_split_rewards(self) -> ClaimResult:
        """Claim ranked season split rewards."""
        res = ClaimResult()
        ok1, _, _ = self._post("/lol-ranked/v1/split-rewards/claim", body={})
        if ok1:
            res.claimed += 1
            res.sources.append("Ranked Split Rewards")
            self.log("Claimed Ranked Split rewards")
        ok2, _, _ = self._post("/lol-ranked/v1/rewards/claim", body={})
        if ok2:
            res.claimed += 1
            res.sources.append("Ranked Rewards")
            self.log("Claimed Ranked rewards")
        return res

    def claim_battle_pass_rewards(self) -> ClaimResult:
        """Claim battle pass rewards (legacy endpoint fallback)."""
        res = ClaimResult()
        ok, payload, _ = self._post("/lol-battle-pass/v1/rewards/claim")
        if ok:
            rewards = payload.get("rewards", []) if isinstance(payload, dict) else []
            count = len(rewards) if rewards else 1
            res.claimed += count
            res.sources.append("Pass (/lol-battle-pass/v1/rewards/claim)")
            self.log(f"Successfully claimed {count} reward(s) from /lol-battle-pass/v1/rewards/claim")
        return res

    def claim_all_rewards(self) -> ClaimResult:
        """Run all reward claim endpoints across Season Passes, Events, TFT, Missions, and Milestones."""
        total = ClaimResult()

        # 1. Season Pass & Event Hub Passes
        season_res = self.claim_season_pass_rewards()
        total.claimed += season_res.claimed
        total.sources.extend(season_res.sources)

        # 2. Season Progression Grants (Pending Selections)
        prog_res = self.claim_season_progression_grants()
        total.claimed += prog_res.claimed
        total.sources.extend(prog_res.sources)

        # 3. TFT Battle Pass & Season Pass
        tft_res = self.claim_tft_pass_rewards()
        total.claimed += tft_res.claimed
        total.sources.extend(tft_res.sources)

        # 4. Legacy Battle Pass Endpoint Fallback
        pass_res = self.claim_battle_pass_rewards()
        total.claimed += pass_res.claimed
        total.sources.extend(pass_res.sources)

        # 5. Missions
        miss_res = self.claim_mission_rewards()
        total.claimed += miss_res.claimed
        total.sources.extend(miss_res.sources)

        # 6. Loot Milestones
        ms_res = self.claim_loot_milestones()
        total.claimed += ms_res.claimed
        total.sources.extend(ms_res.sources)

        # 7. Mastery Milestones & Generic Grants
        grant_res = self.claim_mastery_and_grants()
        total.claimed += grant_res.claimed
        total.sources.extend(grant_res.sources)

        # 8. Ranked Season Split Rewards
        split_res = self.claim_ranked_split_rewards()
        total.claimed += split_res.claimed
        total.sources.extend(split_res.sources)

        self.log(f"Claim step completed: {total.claimed} reward(s)")
        return total

    def open_all(
        self,
        craft_keys_first: bool = True,
        max_passes: int = 4,
        only_ids: Optional[Set[str]] = None,
        stop_flag: Optional[Callable[[], bool]] = None,
        claim_rewards_first: bool = False,
    ) -> OpenResult:
        result = OpenResult()
        stop = stop_flag or (lambda: False)
        Logger.info(
            "Loot",
            "Opening loot (forge keys first: {}, max passes: {})".format(
                craft_keys_first, max_passes
            ),
            craft_keys_first=craft_keys_first, max_passes=max_passes,
        )

        if claim_rewards_first:
            claim_res = self.claim_all_rewards()
            result.rewards_claimed = claim_res.claimed

        if craft_keys_first:
            self.log("Forging key fragments → keys…")
            result.keys_crafted = self.craft_keys_from_fragments()
            if result.keys_crafted:
                result.details.append(f"Keys crafted: {result.keys_crafted}")

        for pass_no in range(1, max_passes + 1):
            if stop():
                self.log("Stopped by user.")
                break
            self.invalidate_recipe_cache()
            plans = self.plan_opens(only_ids=only_ids)
            actionable = [p for p in plans if p.times > 0]
            blocked = [p for p in plans if p.times == 0]

            for p in blocked:
                if p.needs_key:
                    msg = f"Skip {p.item_name}: needs a key (none available)."
                else:
                    msg = f"Skip {p.item_name}: missing ingredients."
                self.log(msg)
                result.skipped += 1
                result.details.append(msg)

            if not actionable:
                if pass_no == 1:
                    self.log("Nothing openable right now.")
                else:
                    self.log(f"Pass {pass_no}: no more openable loot.")
                break

            self.log(f"Pass {pass_no}: opening {len(actionable)} stack(s)…")
            opened_this_pass = 0
            for plan in actionable:
                if stop():
                    break
                self.log(
                    f"  Opening {plan.times}× {plan.item_name} [{plan.recipe_name}]"
                )
                _ok, n = self._craft(plan.recipe_name, plan.slots_payload, plan.times)
                if n:
                    result.opened += n
                    opened_this_pass += n
                    result.details.append(f"Opened {n}× {plan.item_name}")
                else:
                    result.failed += 1
                    result.details.append(f"Failed {plan.item_name}")
                time.sleep(0.15)

            if opened_this_pass == 0:
                break
            time.sleep(0.4)

        self.log(
            f"Done. Opened={result.opened} Failed={result.failed} "
            f"Skipped={result.skipped} Keys={result.keys_crafted}"
        )
        return result

    def summarize_openable(
        self, items: Optional[List[LootItem]] = None
    ) -> List[Dict[str, Any]]:
        items = items if items is not None else self.fetch_loot()
        plans = {p.loot_id: p for p in self.plan_opens(items)}
        rows: List[Dict[str, Any]] = []
        for item in items:
            if not is_likely_openable(item) and item.loot_id not in plans:
                continue
            plan = plans.get(item.loot_id)
            rows.append(
                {
                    "loot_id": item.loot_id,
                    "name": item.name,
                    "count": item.count,
                    "type": item.type,
                    "category": item.display_categories,
                    "can_open": bool(plan and plan.times > 0),
                    "will_open": plan.times if plan else 0,
                    "needs_key": bool(plan.needs_key) if plan else False,
                    "recipe": plan.recipe_name if plan else "",
                    "recipe_desc": plan.recipe_description if plan else "",
                }
            )
        return rows
