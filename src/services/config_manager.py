"""
Application configuration management for LeagueLoop.

Extracted from asset_manager for modularity and clearer ownership.
"""
from __future__ import annotations

import json
import os
from typing import Any

from utils.logger import Logger
from utils.path_utils import get_asset_path, get_data_dir

USER_DATA_DIR = get_data_dir()
USER_CONFIG_FILE = os.path.join(USER_DATA_DIR, "config.json")
#: Shipped defaults, layered under the user's own settings.
#:
#: This was `get_asset_path("config.json")` — the project root — which is the
#: *same path* the user's live config used when running from source. So the
#: "bundled defaults" and the user's settings were one file, read twice. Now
#: that user data lives in AppData, that path resolves to nothing at all.
#:
#: `config/config.json.example` is the template that was always meant for
#: this: tracked in git, never written to at runtime.
BUNDLED_CONFIG_FILE = get_asset_path(os.path.join("config", "config.json.example"))

DEFAULT_CONFIG = {
    "auto_accept": False,
    "auto_requeue": False,
    "auto_pick": "",  # Legacy/Global Fallback
    "auto_pick_backup": "",
    "auto_ban": "",
    "custom_status": "",
    "auto_aram_swap": False,
    "auto_set_roles": False,
    "auto_hover": False,
    "auto_lock_in": False,
    "auto_random_skin": True,
    "accept_delay": 2.0,
    "polling_rate_champ_select": 0.5,  # Default to Fast for CS
    # Role-Based Picks (3 slots per role)
    "pick_TOP_1": "",
    "pick_TOP_2": "",
    "pick_TOP_3": "",
    "pick_JUNGLE_1": "",
    "pick_JUNGLE_2": "",
    "pick_JUNGLE_3": "",
    "pick_MIDDLE_1": "",
    "pick_MIDDLE_2": "",
    "pick_MIDDLE_3": "",
    "pick_BOTTOM_1": "",
    "pick_BOTTOM_2": "",
    "pick_BOTTOM_3": "",
    "pick_UTILITY_1": "",
    "pick_UTILITY_2": "",
    "pick_UTILITY_3": "",
    # Role-Based Bans
    "ban_TOP_1": "",
    "ban_TOP_2": "",
    "ban_TOP_3": "",
    "ban_JUNGLE_1": "",
    "ban_JUNGLE_2": "",
    "ban_JUNGLE_3": "",
    "ban_MIDDLE_1": "",
    "ban_MIDDLE_2": "",
    "ban_MIDDLE_3": "",
    "ban_BOTTOM_1": "",
    "ban_BOTTOM_2": "",
    "ban_BOTTOM_3": "",
    "ban_UTILITY_1": "",
    "ban_UTILITY_2": "",
    "ban_UTILITY_3": "",
    "always_on_top": True,
    "poro_snacks": 0,
    "stealth_mode": False,
    "hotkey_launch_client": "ctrl+shift+l",
    "hotkey_toggle_automation": "ctrl+shift+a",
    "hotkey_find_match": "ctrl+shift+f",
    "hotkey_compact_mode": "ctrl+shift+m",
    # The bench sniper's legacy home. `enabled` defaults to False so a fresh
    # install requires intentional activation, while `list` is pre-populated with
    # the top 10 most played ARAM Mayhem champions for instant usability.
    "priority_picker": {
        "enabled": False,
        "list": [
            "Jinx",
            "Caitlyn",
            "Lux",
            "Ezreal",
            "Yasuo",
            "Teemo",
            "AurelionSol",
            "Sett",
            "Belveth",
            "Hecarim",
        ],
    },
    # Engine and UI must agree on these, or the screen shows a switch in the
    # opposite position to the behaviour. They were read with a default of
    # True in the engine and rendered with False in the UI.
    "auto_ban_enabled": False,
    "auto_ban_respect_hovers": True,
    "automation_master": True,
    "auto_join_enabled": False,
    "auto_join_list": [],
    "auto_honor_enabled": True,
    "honor_strategy": "random",
    "aram_auto_reroll": False,
    "chat_warden_enabled": False,
    "dodge_blacklist_enabled": False,
    "dodge_blacklist": "",
    "arena_pairs": [],
    "arena_auto_lock": False,
    # No Arena screen exists, so this cannot be turned off from anywhere.
    # Shipping it on meant Arena automation ran unannounced and
    # unconfigurable. See INCOMPLETE.md §2.
    "arena_synergy_enabled": False,
    "run_in_tray": True,
    "skip_stats_enabled": True,
    # Download the post-game replay (.rofl) once the match ends. Off: replays
    # expire when the patch changes, and the download is a client request the
    # user has to ask for.
    "auto_save_replays": False,
    # Champion icon under the match type during champ select. On so the
    # menu is there the first time; Settings can turn it off.
    "champ_select_swap_button": True,
    "auto_runes_enabled": False,
    "aram_auto_add_played": False
}


class ConfigManager:
    """Manages application configuration."""

    def __init__(self) -> None:
        """Initializes the ConfigManager."""
        self.cfg = DEFAULT_CONFIG.copy()

        # 1. Load bundled template first (transfers dev configurations to users)
        if os.path.exists(BUNDLED_CONFIG_FILE):
            try:
                with open(BUNDLED_CONFIG_FILE, "r", encoding="utf-8") as f:
                    self.cfg.update(json.load(f))
            except Exception as e:
                Logger.debug("Config", f"Bundled config load failed: {e}")

        # 2. Override with the user's local runtime config
        if os.path.exists(USER_CONFIG_FILE):
            try:
                with open(USER_CONFIG_FILE, "r", encoding="utf-8") as f:
                    self.cfg.update(json.load(f))
            except Exception as e:
                Logger.error("config_manager.py", f"Handled exception: {type(e).__name__}: {e}")

    def migrate_legacy_keys(self) -> list:
        """Fold retired settings into the ones still in use. Returns what moved.

        `aram_bench_swap` was the Qt ARAM screen's name for the bench sniper;
        `priority_picker.enabled` is the CustomTkinter one. The engine used to
        read `A or B`, which meant neither switch could turn the feature off.
        Now only `priority_picker.enabled` is read — so a user who had enabled
        it under the old name must not silently lose it, and must not be left
        with a dead key that nothing can clear.
        """
        moved = []
        # Popping a key that DEFAULT_CONFIG puts back on every construction is
        # a migration that never finishes: the log showed "Migrated retired
        # settings: aram_bench_swap" on every single ConfigManager(), each one
        # rewriting config.json. The key is out of the defaults now, so this
        # fires once -- for a user whose own config.json still carries it.
        legacy = self.cfg.pop("aram_bench_swap", None)
        if legacy is not None:
            if legacy:
                picker = dict(self.cfg.get("priority_picker") or {})
                picker["enabled"] = True
                self.cfg["priority_picker"] = picker
            moved.append("aram_bench_swap")

        if moved:
            self.save()
            Logger.info(
                "config_manager.py",
                "Migrated retired settings: {}".format(", ".join(moved)),
            )
        return moved

    def get(self, key: str, default: Any = None) -> Any:
        """Get a configuration value."""
        return self.cfg.get(key, default)

    def set(self, key: str, val: Any, save: bool = True) -> None:
        """Set a configuration value and optionally save to file."""
        old_val = self.cfg.get(key)
        self.cfg[key] = val
        if save:
            self.save()

        if old_val != val:
            try:
                from services.debug_tracker import DebugTracker
                tracker = DebugTracker.get_instance(self)
                if tracker.is_enabled():
                    action_type = "toggle" if isinstance(val, bool) else "setting"
                    status_text = "Enabled" if val is True else ("Disabled" if val is False else str(val))
                    tracker.record_action(
                        action_name=f"{action_type}:{key}",
                        outcome=f"{key} -> {status_text}",
                        details={"key": key, "old_value": old_val, "new_value": val},
                    )
            except Exception as exc:
                Logger.debug("ConfigManager", f"DebugTracker hook suppressed: {exc}", exc=exc)

    def set_batch(self, updates: dict, save: bool = True) -> None:
        """Set multiple configuration values and optionally save to file."""
        changed = {k: v for k, v in updates.items() if self.cfg.get(k) != v}
        self.cfg.update(updates)
        if save:
            self.save()

        if changed:
            try:
                from services.debug_tracker import DebugTracker
                tracker = DebugTracker.get_instance(self)
                if tracker.is_enabled():
                    for k, v in changed.items():
                        action_type = "toggle" if isinstance(v, bool) else "setting"
                        status_text = "Enabled" if v is True else ("Disabled" if v is False else str(v))
                        tracker.record_action(
                            action_name=f"{action_type}:{k}",
                            outcome=f"{k} -> {status_text}",
                            details={"key": k, "value": v},
                        )
            except Exception as exc:
                Logger.debug("ConfigManager", f"DebugTracker batch hook suppressed: {exc}", exc=exc)

    def save(self) -> None:
        """Save configuration to file securely in AppData using atomic write."""
        try:
            tmp_path = USER_CONFIG_FILE + ".tmp"
            os.makedirs(os.path.dirname(os.path.abspath(USER_CONFIG_FILE)), exist_ok=True)
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self.cfg, f, indent=4)
            os.replace(tmp_path, USER_CONFIG_FILE)
        except Exception as e:
            Logger.error("config_manager.py", f"Failed saving config: {e}")
