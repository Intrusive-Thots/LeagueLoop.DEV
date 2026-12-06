"""
Account Manager Service
───────────────────────
Manages multiple Riot account credentials with DPAPI encryption.
Handles secure storage, CRUD operations, and automated login/logout
via the Riot Client's local REST API.

The Riot Client (RiotClientServices.exe) exposes a local HTTPS API
on 127.0.0.1 with port + auth token discoverable from:
  1. Process command-line args (--app-port, --remoting-auth-token)
  2. Lockfile at %LocalAppData%/Riot Games/Riot Client/Config/lockfile

Key endpoints:
  PUT  /rso-auth/v1/session/credentials  — Sign in with username/password
  DELETE /rso-auth/v1/session            — Sign out
  GET  /rso-auth/v1/authorization        — Check auth status

Security: Passwords encrypted at rest using Windows DPAPI
(CryptProtectData), tied to the current Windows user account.
"""
import base64
import json
import os
import random
import subprocess
import threading
import time
import warnings
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests
import urllib3

try:
    import win32crypt  # type: ignore
except ImportError:  # pragma: no cover - Windows-only dependency
    #: A hard top-level import made this whole module unimportable wherever
    #: pywin32 is missing, and the container catches that as "the accounts
    #: service did not start" with a bare ModuleNotFoundError -- the same
    #: shape of failure the user has already been shown once. DPAPI is only
    #: needed to read or write a stored password, so defer the complaint to
    #: the two functions that actually need it, where it can name pywin32.
    win32crypt = None

from core.constants import NO_WINDOW
from utils.logger import Logger
from utils.path_utils import get_data_dir
from utils.client_detector import scan_clients

# Storage location — intentionally separate from config.json
_DATA_DIR = get_data_dir()
ACCOUNTS_FILE = os.path.join(_DATA_DIR, "accounts.json")

# Riot Client lockfile paths
_RC_LOCKFILE_PATHS = [
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Riot Games", "Riot Client", "Config", "lockfile"),
]


class RiotClientAPI:
    """Connects to the local Riot Client (RiotClientServices.exe) API."""

    def __init__(self):
        self.port: Optional[str] = None
        self.auth_token: Optional[str] = None
        self.base_url: Optional[str] = None
        from services.http_session_factory import create_pooled_session
        self.session = create_pooled_session(pool_connections=10, pool_maxsize=10, max_retries=1, verify_ssl=False)
        self.is_connected = False
        # Token-bucket rate limiter for Riot Client REST API
        self._tokens = 10.0
        self._token_capacity = 10.0
        self._token_rate = 5.0
        self._last_token_update = time.time()
        self._rate_lock = threading.Lock()

    def connect(self) -> bool:
        """Find and connect to the Riot Client's local API."""
        try:
            clients = scan_clients()
            riot_info = clients.get("riot", {})
            if riot_info.get("connected"):
                self._set_credentials(riot_info["port"], riot_info["token"])
                return True
        except Exception as e:
            Logger.debug("RiotClientAPI", f"Connection scan failed: {e}")
        self.is_connected = False
        return False

    def _set_credentials(self, port: str, token: str):
        """Configure the session with Riot Client API credentials."""
        self.port = port
        self.auth_token = token
        self.base_url = f"https://127.0.0.1:{port}"

        auth_str = f"riot:{token}"
        b64_auth = base64.b64encode(auth_str.encode()).decode()
        self.session.headers.update({
            "Authorization": f"Basic {b64_auth}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        self.is_connected = True
        Logger.debug("RiotClientAPI", f"Connected to Riot Client on port {port}")

    def request(
        self,
        method: str,
        endpoint: str,
        data=None,
        silent: bool = False,
        timeout: float = 3.0,
        max_attempts: int = 3,
    ) -> Optional[requests.Response]:
        """Make a request to the Riot Client API with rate-limiting and exponential back-off.

        `max_attempts=1` for requests that must not be repeated on a timeout -
        the League launch, where a slow answer usually means it worked.
        """
        if not self.is_connected:
            if not self.connect():
                return None

        # Token-bucket rate limiting to prevent overwhelming Riot Client
        sleep_time = 0.0
        with self._rate_lock:
            now = time.time()
            self._tokens = min(self._token_capacity, self._tokens + (now - self._last_token_update) * self._token_rate)
            self._last_token_update = now
            if self._tokens < 1.0:
                sleep_time = (1.0 - self._tokens) / self._token_rate
                self._tokens = 0.0
            else:
                self._tokens -= 1.0
        if sleep_time > 0:
            time.sleep(sleep_time)

        url = f"{self.base_url}{endpoint}"
        max_attempts = max(1, int(max_attempts))
        for attempt in range(max_attempts):
            try:
                if not silent and attempt == 0:
                    Logger.debug("RiotClientAPI", f"REQ -> {method} {endpoint}")

                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", urllib3.exceptions.InsecureRequestWarning)
                    response = self.session.request(
                        method=method,
                        url=url,
                        json=data,
                        timeout=timeout,
                    )

                if response.status_code == 429:
                    with self._rate_lock:
                        self._tokens = 0.0
                        self._last_token_update = time.time()
                    if attempt < max_attempts - 1:
                        backoff = 0.5 * (2 ** attempt) + random.uniform(0.05, 0.2)
                        if not silent:
                            Logger.warning("RiotClientAPI", f"HTTP 429 Rate limited on {endpoint}. Retrying after {backoff:.2f}s backoff...")
                        time.sleep(backoff)
                        continue
                elif 500 <= response.status_code <= 599:
                    if attempt < max_attempts - 1:
                        backoff = 0.2 * (2 ** attempt) + random.uniform(0.02, 0.1)
                        if not silent:
                            Logger.warning("RiotClientAPI", f"HTTP {response.status_code} Server Error on {endpoint}. Retrying after {backoff:.2f}s...")
                        time.sleep(backoff)
                        continue

                if not silent:
                    Logger.debug("RiotClientAPI", f"RES <- {response.status_code} {endpoint}")
                return response
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                if attempt < max_attempts - 1:
                    time.sleep(0.2)
                    continue
                if not silent:
                    Logger.warning("RiotClientAPI", f"Request failed ({type(exc).__name__}): {exc}")
                self.is_connected = False
                return None
            except Exception as e:
                Logger.error("RiotClientAPI", f"Request failed: {e}")
                self.is_connected = False
                return None
        return None

    def sign_out(self) -> bool:
        """
        Sign out the current account via the Riot Client API.
        NOTE: This will FAIL with 'sign_out_failed_other_games_running'
        if LeagueClient.exe is still running. Caller must kill it first.
        """
        # What the Riot Client's own "Sign out" does. It can hold the
        # request open while it tears the session down, so give it time and
        # never fire it twice on a timeout; the caller verifies the result.
        res = self.request("DELETE", "/rso-auth/v1/session", timeout=15.0, max_attempts=1)
        if res is not None and res.status_code in [200, 204]:
            Logger.info("RiotClientAPI", "Signed out successfully")
            return True

        # Log the actual error for debugging. `if res:` was wrong here: a
        # requests.Response is falsy for any 4xx/5xx, so Riot's real refusal
        # (400 while League was still closing) was logged as "no response".
        if res is not None:
            try:
                body = res.json() or {}
                msg = body.get("message", "") or body.get("errorCode", "")
                Logger.warning("RiotClientAPI", f"Sign out failed ({res.status_code}): {msg}")
            except Exception:
                Logger.warning("RiotClientAPI", f"Sign out failed: {res.status_code}")
        else:
            Logger.warning("RiotClientAPI", "Sign out failed: no response")
        return False

    def launch_league_of_legends(self) -> bool:
        """
        Trigger League of Legends launch directly through the active Riot Client.
        This corresponds to clicking the 'Play' button in the Riot Client UI.
        """
        res = self.request(
            "POST",
            "/product-launcher/v1/products/league_of_legends/patchlines/live",
            data={},
            # The client holds this request open while it starts League
            # (7-10 s seen live); 3 s timed out even when the launch went
            # through. Never repeated on a timeout: that is how one Play
            # became three.
            timeout=30.0,
            max_attempts=1,
        )
        if res is not None and res.status_code in [200, 204]:
            Logger.info("RiotClientAPI", "Successfully requested Riot Client to launch League of Legends.")
            return True

        if res is not None:
            try:
                body = res.json() or {}
                msg = body.get("message", "")
                Logger.warning("RiotClientAPI", f"Launch League failed ({res.status_code}): {msg}")
            except Exception:
                Logger.warning("RiotClientAPI", f"Launch League failed: {res.status_code}")
        else:
            Logger.warning("RiotClientAPI", "Launch League failed: no response from Riot Client API")
        return False

    #: The Riot-identity flow: start opens a prompt, complete answers it.
    RSO_RESET = "/rso-authenticator/v1/authentication"
    RSO_START = "/rso-authenticator/v1/authentication/riot-identity/start"
    RSO_COMPLETE = "/rso-authenticator/v1/authentication/riot-identity/complete"

    # ─────────── Removed: credential sign-in ───────────
    #
    # `sign_in()` and its helpers (`_reset_authentication`,
    # `_start_riot_identity`, `_log_authenticator_endpoints`) POSTed the
    # username and password to the Riot Client's local `rso-authenticator`
    # endpoints. That cannot work: Riot's credential flow now carries an
    # hCaptcha challenge, and a request without a solved token is refused
    # with `invalid_prompt` — the error this project chased through three
    # separate implementations before finding out why.
    #
    # Do not bring it back. Switching now types the stored credentials into
    # the on-screen sign-in form instead (services/accounts/form_login.py),
    # which is the path Riot accepts and lets the user solve a captcha.

    def get_authenticator_state(self) -> Optional[dict]:
        """Read (GET) the sign-in form's state: multifactor, errors, captcha.

        Read-only. Used after LeagueLoop submits the on-screen sign-in form,
        to tell "wrong password" from "2FA code needed" from "captcha".
        """
        res = self.request("GET", self.RSO_RESET, silent=True)
        if res is not None and res.status_code == 200:
            try:
                body = res.json()
                return body if isinstance(body, dict) else None
            except Exception:
                return None
        return None

    def get_session(self) -> Optional[dict]:
        """Get the current RSO session state."""
        res = self.request("GET", "/rso-auth/v1/session", silent=True)
        if res and res.status_code == 200:
            try:
                return res.json()
            except Exception as e:
                Logger.debug("RiotClientAPI", f"Failed to parse session response: {e}")
        return None

    def signed_out_state(self) -> Optional[bool]:
        """True only when the Riot Client positively reports no session.

        False = still signed in; None = no answer / unknown shape. A failed
        or timed-out request is never read as "signed out".
        """
        res = self.request("GET", "/rso-auth/v1/session", silent=True)
        if res is None:
            return None
        if res.status_code == 404:
            return True
        if res.status_code != 200:
            return None
        try:
            body = res.json()
        except Exception:
            return None
        if not isinstance(body, dict):
            return None
        kind = str(body.get("type") or "").lower()
        if kind == "authenticated":
            return False
        return True if kind else None

    def authorization_present(self) -> Optional[bool]:
        """Does the Riot Client still hold an RSO authorization? None = can't tell."""
        res = self.request("GET", "/rso-auth/v1/authorization", silent=True)
        if res is None:
            return None
        if res.status_code == 200:
            return True
        if res.status_code == 404:
            return False
        return None

    def get_current_user(self) -> Optional[dict]:
        """Get the currently logged-in user's info (game name, tag, etc)."""
        res = self.request("GET", "/riot-client-auth/v1/userinfo", silent=True)
        if res and res.status_code == 200:
            try:
                return res.json()
            except Exception as e:
                Logger.debug("RiotClientAPI", f"Failed to parse userinfo response: {e}")
        return None

    def get_auth_status(self) -> Optional[dict]:
        """Check the current authentication/authorization state."""
        res = self.request("GET", "/rso-auth/v1/authorization", silent=True)
        if res and res.status_code == 200:
            try:
                return res.json()
            except Exception as e:
                Logger.debug("RiotClientAPI", f"Failed to parse auth response: {e}")
        return None

    def is_signed_in(self) -> bool:
        """Check if a user is currently signed in."""
        session = self.get_session()
        if session and session.get("type") == "authenticated":
            return True
        return False

    def is_riot_client_running(self) -> bool:
        """Check if the Riot Client process is running."""
        try:
            clients = scan_clients()
            return clients.get("riot", {}).get("pid") is not None
        except Exception as e:
            Logger.debug("RiotClientAPI", f"Process scan error: {e}")
        return False


class CredentialEncryptionError(RuntimeError):
    """Raised when Windows DPAPI cannot protect a password.

    Callers must treat this as "the account was not saved", never as a
    warning to log and carry on past.
    """


class AccountManager:
    """Manages encrypted Riot account credentials and login automation."""

    def __init__(self, lcu=None, launch_client_func=None, state_manager=None):
        self.lcu = lcu
        self._launch_client_func = launch_client_func
        #: Shared application state. `ApplicationContainer` has passed this
        #: since it started owning composition; this class did not accept it,
        #: so every launch raised
        #: `TypeError: __init__() got an unexpected keyword argument
        #: 'state_manager'` and the whole accounts service failed to start —
        #: taking the account list, switching and the Riot Client launcher
        #: with it. Optional so the class still builds standalone in tests.
        self.state_manager = state_manager
        self.riot_client = RiotClientAPI()
        self._accounts: List[Dict[str, Any]] = []
        self._active_idx: int = -1
        #: Identity the client reports that matches no stored account. Set by
        #: detect_active_account(); the UI offers to add it.
        self._unrecognised: Optional[Dict[str, str]] = None
        self._lock = threading.Lock()
        
        # Migration: Ensure existing accounts have new fields
        self._load()
        self._migrate_accounts()

        # Switching/sign-out sequencing lives in services.accounts so the two
        # operations cannot drift apart. This class keeps ownership of
        # storage, encryption and the account list.
        self._switcher = self._build_switcher()

    def _build_switcher(self):
        """Construct the AccountSwitcher, or None if the subsystem is absent."""
        try:
            from core.events import EventBus  # type: ignore
        except Exception:
            EventBus = None  # type: ignore

        try:
            from services.accounts import AccountSwitcher, RiotSession  # type: ignore
        except Exception as exc:  # pragma: no cover - keeps the app usable
            Logger.error("AccountManager", f"Account switcher unavailable: {exc}")
            return None

        from services.accounts.form_login import RiotFormFiller  # type: ignore
        from services.accounts.vault import SessionVault  # type: ignore
        from services.accounts.league_identity import league_login_puuid as _league_login_puuid  # type: ignore

        # Diagnostics only (check_accounts); switching no longer restores
        # saved sessions - see services/accounts/switcher.py.
        self.vault = SessionVault(_DATA_DIR)

        return AccountSwitcher(
            session=RiotSession(self.riot_client),
            accounts_provider=lambda: list(self._accounts),
            password_provider=self.get_password,
            form_filler=RiotFormFiller(),
            vault=self.vault,
            on_success=self._mark_active,
            on_signed_out=self._mark_signed_out,
            kill_games=lambda: self._kill_game_processes(None),
            client_running=self.riot_client.is_riot_client_running,
            launch_client=self._launch_riot_client,
            league_running=self._league_client_running,
            launch_league_exe=self._launch_league_via_riot_client_services,
            league_identity=_league_login_puuid,
            restart_riot_client=lambda: self._stop_riot_client(None),
            bus=EventBus,
        )

    @staticmethod
    def _stop_riot_client(log_func=None) -> bool:
        """Close the Riot Client so its session files can be swapped.

        It holds `RiotClientPrivateSettings.yaml` and the cookie jar open and
        rewrites them on exit, so a swap underneath a live client is either
        refused by Windows or silently undone a moment later. Terminate first
        and only escalate to a kill if it will not go — a clean exit is what
        lets it flush the session we are about to save.
        """
        stopped = False
        try:
            import psutil  # type: ignore
        except Exception as exc:
            Logger.warning(
                "AccountManager",
                "psutil is unavailable, so the Riot Client cannot be closed "
                "for a session swap.",
                exc=exc,
            )
            return False

        for proc in psutil.process_iter(["pid", "name"]):
            if (proc.info.get("name") or "").lower() != "riotclientservices.exe":
                continue
            try:
                proc.terminate()
                stopped = True
            except (psutil.NoSuchProcess, psutil.AccessDenied) as exc:
                Logger.debug("AccountManager", "Could not terminate the client", exc=exc)

        if stopped:
            try:
                gone, alive = psutil.wait_procs(
                    [p for p in psutil.process_iter(["name"])
                     if (p.info.get("name") or "").lower() == "riotclientservices.exe"],
                    timeout=8,
                )
                for proc in alive:
                    proc.kill()
            except Exception as exc:
                Logger.debug("AccountManager", "Could not wait for the client", exc=exc)
            Logger.action("AccountManager", "Closed the Riot Client.")
        return stopped

    # ─────────── State transitions used by the switcher ───────────
    def _mark_active(self, idx: int) -> None:
        """Record a successful sign-in. Single place that sets the active index."""
        with self._lock:
            if 0 <= idx < len(self._accounts):
                self._accounts[idx]["last_used"] = datetime.now().isoformat()
            self._active_idx = idx
            self._save()

    def _mark_signed_out(self) -> None:
        with self._lock:
            self._active_idx = -1
            self._save()

    def _migrate_accounts(self):
        """
        Ensure all loaded accounts have required fields for new features.

        Only writes when something actually changed - the previous version set
        `dirty = True` unconditionally inside the loop, so it rewrote
        accounts.json on every single startup.
        """
        dirty = False
        # `wallet` is deliberately absent. It was seeded as {"be": 0, "rp": 0}
        # for every account and read by nothing in the UI, so accounts.json
        # carried a plausible zero balance for a feature that does not exist.
        # `region` is likewise not invented here — "NA1" was being written for
        # accounts nobody had told us the shard for.
        defaults = {
            "last_used": lambda: None,
            "is_default": lambda: False,
        }
        for acct in self._accounts:
            for key, make_default in defaults.items():
                if key not in acct:
                    acct[key] = make_default()
                    dirty = True
        if dirty:
            self._save()

    # ─────────── Encryption (DPAPI) ───────────
    @staticmethod
    def _encrypt(plaintext: str) -> str:
        """Encrypt a string using Windows DPAPI, return base64-encoded result."""
        if not plaintext:
            return ""
        if win32crypt is None:
            raise CredentialEncryptionError(
                "Windows password encryption is unavailable because pywin32 "
                "is not installed. The account was not saved."
            )
        try:
            encrypted = win32crypt.CryptProtectData(
                plaintext.encode("utf-8"),
                "LeagueLoop Account",
                None, None, None, 0
            )
            return base64.b64encode(encrypted).decode("ascii")
        except Exception as exc:
            # Returning "" here stored an empty password as if it had worked:
            # `add_account` reported success, the account was silently
            # unusable, and it only surfaced later as a "No password" badge
            # with no explanation — under a caption promising DPAPI
            # encryption. Fail loudly instead so the editor can say so.
            Logger.error("AccountManager", "Encryption failed.", exc=exc)
            raise CredentialEncryptionError(
                "Windows could not encrypt the password for this account. "
                "The account was not saved."
            ) from exc

    @staticmethod
    def _decrypt(encrypted_b64: str) -> str:
        """Decrypt a DPAPI-encrypted base64 string, return plaintext."""
        if not encrypted_b64:
            return ""
        if win32crypt is None:
            Logger.error(
                "AccountManager",
                "Cannot read the stored password: pywin32 is not installed.",
            )
            return ""
        try:
            encrypted = base64.b64decode(encrypted_b64)
            _, decrypted = win32crypt.CryptUnprotectData(
                encrypted, None, None, None, 0
            )
            return decrypted.decode("utf-8")
        except Exception as e:
            Logger.error("AccountManager", f"Decryption failed: {e}")
            return ""

    # ─────────── Storage ───────────
    def _load(self):
        """Load accounts from disk."""
        if not os.path.exists(ACCOUNTS_FILE):
            self._accounts = []
            self._active_idx = -1
            return

        try:
            with open(ACCOUNTS_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            self._accounts = data.get("accounts", [])
            self._active_idx = data.get("active_account_idx", -1)
        except Exception as e:
            Logger.error("AccountManager", f"Failed to load accounts: {e}")
            self._accounts = []
            self._active_idx = -1

    def _save(self):
        """Persist accounts to disk."""
        try:
            os.makedirs(os.path.dirname(ACCOUNTS_FILE), exist_ok=True)
            data = {
                "accounts": self._accounts,
                "active_account_idx": self._active_idx,
            }
            with open(ACCOUNTS_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4)
        except Exception as e:
            Logger.error("AccountManager", f"Failed to save accounts: {e}")

    # ─────────── CRUD ───────────
    def get_accounts(self) -> List[Dict[str, Any]]:
        """
        Return the stored accounts, in stored order. Pure read.

        This used to sort `self._accounts` in place by `last_used`, recompute
        `_active_idx` and call `_save()` - a *getter* that mutated and wrote
        to disk. Because `last_used` is updated on every successful sign-in,
        the list silently reordered after each login, so an index the UI had
        rendered a moment earlier could point at a different account by the
        time the user clicked it. That is how you end up switching into the
        wrong account.

        Indices returned here are stable and are what `switch_to()`,
        `get_password()` and `delete_account()` expect. For most-recent-first
        display order, use `get_accounts_display()`, which keeps the real
        index alongside each account.
        """
        with self._lock:
            return [dict(a) for a in self._accounts]

    def get_accounts_display(self) -> List[Tuple[int, Dict[str, Any]]]:
        """
        (index, account) pairs, most recently used first.

        Lets a UI show recency ordering while still carrying the stable index
        that every mutating call needs.
        """
        def parse_date(value):
            if not value:
                return datetime.min
            try:
                return datetime.fromisoformat(value)
            except Exception:
                return datetime.min

        with self._lock:
            pairs = [(i, dict(a)) for i, a in enumerate(self._accounts)]

        pairs.sort(key=lambda pair: parse_date(pair[1].get("last_used")), reverse=True)
        return pairs

    def get_account_count(self) -> int:
        return len(self._accounts)

    def get_active_index(self) -> int:
        return self._active_idx

    def should_auto_login_default(self) -> Tuple[bool, str]:
        """Is it safe to sign in to the default account at startup?

        Auto-login types into the sign-in form, which first signs out whoever
        is signed in. Opening LeagueLoop must never do that: if the Riot
        Client is already signed in - to any account - leave it alone.
        """
        idx = self.get_default_account_index()
        if idx < 0:
            return False, "no default account"
        try:
            rc = self.riot_client
            if rc.is_riot_client_running() and rc.connect() and rc.is_signed_in():
                return False, "the Riot Client is already signed in"
        except Exception as exc:
            Logger.debug("AccountManager", "Auto-login check failed", exc=exc)
            # Unknown is not "signed out": do nothing rather than sign out.
            return False, "could not read the Riot Client"
        return True, ""

    def get_default_account_index(self) -> int:
        """Return the index of the default account, or -1 if none is set."""
        with self._lock:
            for i, acct in enumerate(self._accounts):
                if acct.get("is_default", False):
                    return i
        return -1

    def set_default_account(self, idx: int):
        """Set the account at the given index as default and clear default on others."""
        with self._lock:
            for i, acct in enumerate(self._accounts):
                acct["is_default"] = (i == idx)
            self._save()

    def add_account(self, label: str, username: str, password: str, tagline: str = "", region: str = "NA1") -> int:
        """Add a new account. Returns the index of the new account.

        Raises `CredentialEncryptionError` if the password cannot be
        encrypted; nothing is stored in that case.
        
        Args:
            label: Display name for the account (e.g. 'Main')
            username: Riot login username (NOT the in-game name)
            password: Riot login password
            tagline: In-game Riot ID (e.g. 'IntrusiveThots#NTRSV'), optional
            region: The server shard region (e.g. 'NA1', 'EUW')
        """
        # Encrypt before taking the lock and before building the record, so
        # a failure cannot leave a half-written account behind.
        password_enc = self._encrypt(password)
        with self._lock:
            account = {
                "label": label.strip(),
                "username": username.strip(),
                "password_enc": password_enc,
                "tagline": tagline.strip(),
                "region": region.strip(),
                "last_used": None,
                # No wallet key. It was written as {"be": 0, "rp": 0} for
                # every account and read by nothing, so the file carried a
                # plausible-looking zero balance for a feature that was never
                # built. `_update_wallet` fills it in if it ever runs.
                "is_default": False
            }
            self._accounts.append(account)
            idx = len(self._accounts) - 1
            self._save()
            return idx

    def edit_account(self, idx: int, **fields):
        """Update fields of an existing account. Only non-None fields are changed."""
        with self._lock:
            if not (0 <= idx < len(self._accounts)):
                return
            acct = self._accounts[idx]
            if fields.get("label") is not None:
                acct["label"] = fields["label"].strip()
            if fields.get("username") is not None:
                acct["username"] = fields["username"].strip()
            if fields.get("password") is not None:
                acct["password_enc"] = self._encrypt(fields["password"])
            if fields.get("tagline") is not None:
                acct["tagline"] = fields["tagline"].strip()
            if fields.get("region") is not None:
                acct["region"] = fields["region"].strip()
            if fields.get("is_default") is not None:
                is_default = fields["is_default"]
                if is_default:
                    for i, a in enumerate(self._accounts):
                        a["is_default"] = (i == idx)
                else:
                    acct["is_default"] = False
            self._save()

    def _forget_session(self, account) -> None:
        """Drop a deleted account's saved session.

        Leaving it behind means a re-added account silently inherits an old
        identity — and it is credential-adjacent data the user asked to remove.
        """
        vault = getattr(self, "vault", None)
        switcher = getattr(self, "_switcher", None)
        if vault is None or switcher is None:
            return
        try:
            vault.forget(switcher.account_key(account))
        except Exception as exc:
            Logger.debug("AccountManager", "Could not forget the session", exc=exc)

    def delete_account(self, idx: int):
        """Remove an account by index, and its saved session with it."""
        with self._lock:
            if not (0 <= idx < len(self._accounts)):
                return
            removed = self._accounts.pop(idx)
            # Adjust active index
            if self._active_idx == idx:
                self._active_idx = -1
            elif self._active_idx > idx:
                self._active_idx -= 1
            self._save()
        # Outside the lock: forgetting touches the filesystem, and holding the
        # account lock across it would block every reader for no reason.
        self._forget_session(removed)

    def move_account(self, idx: int, direction: int):
        """Move an account up (-1) or down (+1)."""
        with self._lock:
            new_idx = idx + direction
            if not (0 <= new_idx < len(self._accounts)):
                return
            self._accounts[idx], self._accounts[new_idx] = (
                self._accounts[new_idx], self._accounts[idx]
            )
            # Track active index through the swap
            if self._active_idx == idx:
                self._active_idx = new_idx
            elif self._active_idx == new_idx:
                self._active_idx = idx
            self._save()

    def get_password(self, idx: int) -> str:
        """Decrypt and return the password for an account."""
        if not (0 <= idx < len(self._accounts)):
            return ""
        enc = self._accounts[idx].get("password_enc", "")
        if not enc:
            return ""
        return self._decrypt(enc)

    def has_valid_credentials(self, idx: int) -> bool:
        """Return True if account has a username and a password that decrypts cleanly."""
        if not (0 <= idx < len(self._accounts)):
            return False
        acct = self._accounts[idx]
        if not acct.get("username"):
            return False
        enc = acct.get("password_enc", "")
        if not enc:
            return False
        pwd = self._decrypt(enc)
        return bool(pwd)

    # ─────────── Active Account Detection ───────────
    def _read_identity(self):
        """
        Ask the Riot Client who is signed in, falling back to the LCU.

        Returns a `ClientIdentity`. The Riot Client is preferred because it is
        the only source that knows the *login* username; the LCU only knows
        the in-game name, so an LCU-derived identity can never match on
        username.
        """
        from services.accounts.identity import (
            ClientIdentity,
            from_lcu_summoner,
            from_riot_userinfo,
        )

        try:
            if self.riot_client.connect():
                identity = from_riot_userinfo(self.riot_client.get_current_user())
                if not identity.is_empty:
                    return identity
        except Exception as e:
            Logger.debug("AccountManager", f"Riot Client detection failed: {e}")

        if self.lcu and getattr(self.lcu, "is_connected", False):
            try:
                res = self.lcu.request(
                    "GET", "/lol-summoner/v1/current-summoner", silent=True
                )
                if res is not None and res.status_code == 200:
                    return from_lcu_summoner(res.json())
            except Exception as e:
                Logger.debug("AccountManager", f"LCU detection failed: {e}")

        return ClientIdentity()

    def get_unrecognised_identity(self) -> Optional[Dict[str, str]]:
        """
        The signed-in identity that matched no stored account, or None.

        This replaces the old behaviour of silently calling `add_account()`
        with an empty password and the username "Update Username". That
        created rows which could never sign in, from a background thread, with
        no way for the user to know where they came from. Surfacing the
        identity instead lets the UI offer to add it *with* a password.
        """
        with self._lock:
            return dict(self._unrecognised) if self._unrecognised else None

    def detect_active_account(self) -> int:
        """
        Detect which stored account is currently signed in.

        Returns the account index, or -1. Unlike the previous version this
        only ever *reads* the client: it does not create accounts, and it
        takes the lock before touching shared state, because it runs on a
        background thread alongside the switcher.
        """
        from services.accounts.identity import match_account, missing_tagline_update

        identity = self._read_identity()

        if identity.is_empty:
            with self._lock:
                self._unrecognised = None
            self._update_wallet()
            return self._active_idx

        with self._lock:
            accounts = list(self._accounts)
            match = match_account(identity, accounts)

            dirty = False
            if match.confident:
                if self._active_idx != match.index:
                    self._active_idx = match.index
                    dirty = True
                self._unrecognised = None

                fill = missing_tagline_update(identity, self._accounts[match.index])
                if fill:
                    self._accounts[match.index]["tagline"] = fill
                    dirty = True

            elif match.found:
                # A label that happens to equal an in-game name is a
                # coincidence, not an identification. Report it, do not act
                # on it.
                Logger.debug(
                    "AccountManager",
                    "Ignoring low-confidence account match for "
                    f"{identity.display_name()} (matched a label only)",
                )
                self._unrecognised = self._identity_dict(identity)

            else:
                self._unrecognised = self._identity_dict(identity)
                Logger.info(
                    "AccountManager",
                    f"Signed-in account {identity.display_name()} is not stored",
                )

            if dirty:
                self._save()
            active = self._active_idx

        self._update_wallet()
        return active

    @staticmethod
    def _identity_dict(identity) -> Dict[str, str]:
        return {
            "username": identity.login_name,
            "tagline": identity.riot_id,
            "display_name": identity.display_name(),
        }

    def _update_wallet(self):
        """
        Cache Blue Essence and RP for the active account.

        The index is re-read *inside* the lock: this runs on a background
        thread, and the previous version checked `_active_idx` outside the
        lock and then indexed with it, which raises IndexError if an account
        was removed in between. It also wrote accounts.json on every call;
        now it only writes when the numbers actually changed.
        """
        if not self.lcu or not getattr(self.lcu, "is_connected", False):
            return

        try:
            # The bare endpoint returns HTTP 400: the LCU requires the
            # currencies to be named. Without them this logged a 400 on every
            # poll and the wallet was never populated.
            res = self.lcu.request(
                "GET",
                '/lol-inventory/v1/wallet?currencyTypes=["lol_blue_essence","RP"]',
                silent=True,
            )
            if not (res is not None and res.status_code == 200):
                return
            wallet_data = res.json()
            wallet = {
                "be": wallet_data.get("lol_blue_essence", 0),
                "rp": wallet_data.get("RP", 0),
            }
        except Exception as e:
            Logger.debug("AccountManager", f"Wallet update failed: {e}")
            return

        with self._lock:
            idx = self._active_idx
            if not (0 <= idx < len(self._accounts)):
                return
            if self._accounts[idx].get("wallet") == wallet:
                return
            self._accounts[idx]["wallet"] = wallet
            self._save()

    # ─────────── Helper: Kill Game Processes ───────────
    @staticmethod
    def _kill_game_processes(log_func=None):
        """Kill League Client processes (required before sign-out can work)."""
        killed_any = False
        for proc_name in ["LeagueClient.exe", "LeagueClientUx.exe"]:
            try:
                result = subprocess.run(
                    ["taskkill", "/IM", proc_name, "/F"],
                    capture_output=True, text=True,
                    creationflags=NO_WINDOW,
                    shell=False,
                )
                if result.returncode == 0:
                    killed_any = True
                    if log_func:
                        log_func(f"Stopped {proc_name}")
            except Exception as exc:
                Logger.debug("AccountManager", "_kill_game_processes suppressed an error", exc=exc)
        return killed_any

    # ─────────── Account switching ───────────

    def switch_to(self, idx: int, launch_league: bool = True):
        """
        Switch to an account and return a typed SwitchResult. Blocking.

        Prefer this over `login_account` in new code: it tells you *why*
        something failed (bad credentials vs 2FA vs client not running)
        instead of just False.
        """
        if self._switcher is None:
            from services.accounts.results import SwitchOutcome, SwitchResult

            return SwitchResult(SwitchOutcome.ERROR, detail="switcher unavailable")
        return self._switcher.switch_to(idx, launch_league=launch_league)

    @property
    def is_switching(self) -> bool:
        return bool(self._switcher and self._switcher.busy)

    # ─────────── Saved sessions ───────────
    #
    # A session is the only thing that can actually sign an account in now:
    # Riot's credential flow carries a captcha, so a stored password cannot be
    # replayed. See `services/accounts/vault.py`.

    def session_info(self, idx: int):
        """What is saved for this account, and how old it is. None if absent."""
        if self._switcher is None:
            return None
        return self._switcher.session_info(idx)

    def can_switch_to(self, idx: int) -> bool:
        """True when a one-click switch can work: username + stored password."""
        return self.has_valid_credentials(idx)

    def credential_summary(self, idx: int) -> str:
        """One sentence for the account row - only when a switch cannot work."""
        if not (0 <= idx < len(self._accounts)):
            return ""
        if not self._accounts[idx].get("username"):
            return "No username saved - press Edit to add it."
        if not self._accounts[idx].get("password_enc"):
            return "No password saved - press Edit to add it."
        if not self.has_valid_credentials(idx):
            return ("The saved password can't be read on this PC - press Edit "
                    "and enter it again.")
        return ""

    def login_account(self, idx: int, log_func=None, completion_func=None,
                      launch_league: bool = True):
        """
        Log into a specific account, on a background thread.

        The sequence (services/accounts/switcher.py): make sure the Riot
        Client is up, close League, sign the current account out, wait for the
        sign-in form, type the stored username and password into it (focus
        checked before every key), submit, then wait for Riot to confirm -
        reporting 2FA, captcha, a wrong password or a timeout as such.

        `log_func` / `completion_func` are kept so existing callers keep
        working; new code should use `switch_to()` or listen for the
        account_switch_* events.
        """
        if self._switcher is None:
            if log_func:
                log_func("Account switching is unavailable.")
            if completion_func:
                completion_func(False)
            return

        def _execute():
            handle = None
            if log_func:
                handle = self._subscribe_progress(log_func)
            try:
                result = self._switcher.switch_to(idx, launch_league=launch_league)
                if log_func:
                    log_func(result.message)
                if completion_func:
                    completion_func(result.ok)
            finally:
                if handle is not None:
                    try:
                        handle.dispose()
                    except Exception as exc:
                        Logger.debug("AccountManager", "_execute suppressed an error", exc=exc)

        threading.Thread(target=_execute, daemon=True).start()

    def sign_out(self, log_func=None, completion_func=None):
        """
        Sign out the current account, on a background thread.

        Shares the switcher's lock and sequence, so a sign-out can no longer
        run in the middle of a sign-in.
        """
        if self._switcher is None:
            if log_func:
                log_func("Account switching is unavailable.")
            if completion_func:
                completion_func(False)
            return

        def _execute():
            handle = None
            if log_func:
                handle = self._subscribe_progress(log_func)
            try:
                result = self._switcher.sign_out()
                if log_func:
                    log_func(result.message)
                if completion_func:
                    completion_func(result.ok)
            finally:
                if handle is not None:
                    try:
                        handle.dispose()
                    except Exception as exc:
                        Logger.debug("AccountManager", "_execute suppressed an error", exc=exc)

        threading.Thread(target=_execute, daemon=True).start()

    @staticmethod
    def _subscribe_progress(log_func):
        """Bridge switcher progress events to a legacy log callback."""
        try:
            from core.events import EventBus  # type: ignore
            from services.accounts.results import EVENT_SWITCH_PROGRESS  # type: ignore
        except Exception:
            return None

        def _on_progress(progress=None, *_a, **_kw):
            message = getattr(progress, "message", None)
            if message:
                try:
                    log_func(message)
                except Exception as exc:
                    Logger.debug("AccountManager", "_on_progress suppressed an error", exc=exc)

        try:
            return EventBus.on(EVENT_SWITCH_PROGRESS, _on_progress)
        except Exception:
            return None

    # ─────────── Keyboard login ───────────
    #
    # The old `_keyboard_login()` used `pyautogui.write()` blind: no focus
    # check, layout-dependent keys, fixed sleeps. Its replacement is
    # `services/accounts/form_login.py`, which checks the Riot Client is the
    # foreground window before every character, sends Unicode key events,
    # retries on focus loss and never logs the password.

    @staticmethod
    def _league_client_running() -> bool:
        """Is the League client (not just the Riot Client) up?"""
        try:
            import psutil
            names = {"leagueclient.exe", "leagueclientux.exe"}
            return any((p.info.get("name") or "").lower() in names
                       for p in psutil.process_iter(["name"]))
        except Exception as exc:
            Logger.debug("AccountManager", "League process check failed", exc=exc)
            return False

    @staticmethod
    def _launch_league_via_riot_client_services() -> bool:
        """Same as pressing Play: hand the launch to RiotClientServices.exe."""
        try:
            from utils.client_detector import get_riot_executable_path
            exe = get_riot_executable_path()
            if not exe:
                Logger.warning("AccountManager", "RiotClientServices.exe not found; cannot start League")
                return False
            subprocess.Popen(
                [exe, "--launch-product=league_of_legends", "--launch-patchline=live"],
                creationflags=NO_WINDOW,
            )
            Logger.info("AccountManager", "Asked RiotClientServices.exe to launch League")
            return True
        except Exception as exc:
            Logger.warning("AccountManager", f"RiotClientServices launch failed ({type(exc).__name__})")
            return False

    def launch_league(self) -> bool:
        """Trigger League of Legends launch directly via the active Riot Client."""
        return self.riot_client.launch_league_of_legends()

    # ─────────── Helpers ───────────
    def _launch_riot_client(self, launch_league: bool = True, clean_restart: bool = False):
        """Launch the Riot Client or League of Legends Client."""
        from utils.client_detector import terminate_all_client_instances

        if clean_restart:
            terminate_all_client_instances()

        # If Riot Client is already running and League is requested, launch League directly!
        if launch_league and self.riot_client.is_riot_client_running():
            if self.riot_client.launch_league_of_legends():
                return

        if self._launch_client_func and launch_league:
            self._launch_client_func(launch_league=launch_league, clean_restart=clean_restart)
            return

        import ctypes
        primary_target = r"C:\Riot Games\Riot Client\RiotClientServices.exe"
        candidates = [primary_target] if os.path.exists(primary_target) else []

        # Additional candidates & registry lookups as fallback
        fallback_candidates = [
            r"C:\Riot Games\Riot Client\RiotClientServices.exe",
            r"D:\Riot Games\Riot Client\RiotClientServices.exe",
            r"E:\Riot Games\Riot Client\RiotClientServices.exe",
            os.path.join(
                os.environ.get("USERPROFILE", ""),
                r"Riot Games\Riot Client\RiotClientServices.exe",
            ),
        ]

        # Also check registry
        try:
            import winreg
            for hkey in [winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE]:
                try:
                    key = winreg.OpenKey(
                        hkey,
                        r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\Riot Game league_of_legends.live"
                    )
                    val, _ = winreg.QueryValueEx(key, "UninstallString")
                    if val and "RiotClientServices.exe" in val:
                        path = val.split('"')[1] if '"' in val else val.split(' ')[0]
                        if os.path.exists(path) and path not in candidates:
                            fallback_candidates.append(path)
                except Exception as exc:
                    Logger.debug("AccountManager", "_launch_riot_client suppressed an error", exc=exc)
        except Exception as exc:
            Logger.debug("AccountManager", "_launch_riot_client suppressed an error", exc=exc)

        for fc in fallback_candidates:
            if fc not in candidates:
                candidates.append(fc)

        args = "--launch-product=league_of_legends --launch-patchline=live" if launch_league else ""
        for c in candidates:
            if os.path.exists(c):
                try:
                    ctypes.windll.shell32.ShellExecuteW(
                        None, "open", c, args, None, 1
                    )
                except Exception:
                    cmd = [c] + args.split() if args else [c]
                    subprocess.Popen(
                        cmd,
                        creationflags=NO_WINDOW,
                    )
                return
