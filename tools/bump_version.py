"""
Stamp `core/version.py`, `installer.iss`, and `installer.nsi` with the current time.

The version is meant to move with every source change, which means it will be
forgotten unless it is one command. Run this before committing:

    python tools/bump_version.py
    python tools/bump_version.py --check    # non-zero if out of sync or stale

`installer.nsi` is what the release workflow compiles with makensis. Leaving
APP_VERSION behind is how shipped installers kept showing 1-08-135-0153.
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
from typing import Tuple, Optional

MAJOR = 2
ROOT = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
VERSION_FILE = os.path.join(ROOT, "src", "core", "version.py")
INSTALLER_ISS = os.path.join(ROOT, "installer.iss")
INSTALLER_NSI = os.path.join(ROOT, "installer.nsi")

PATTERN = re.compile(r'^__version__ = "(?P<value>[^"]*)"', re.M)
ISS_APP_VERSION_PATTERN = re.compile(r'^#define AppVersion "(?P<value>[^"]*)"', re.M)
ISS_VERSION_INFO_PATTERN = re.compile(r'^#define VersionInfoVersion "(?P<value>[^"]*)"', re.M)
NSI_APP_VERSION_PATTERN = re.compile(r'^!define APP_VERSION "(?P<value>[^"]*)"', re.M)


def current_version() -> str:
    now = datetime.datetime.now()
    day_of_year = now.timetuple().tm_yday
    return "{}-{:02d}-{:03d}-{:02d}{:02d}".format(
        MAJOR, now.month, day_of_year, now.hour, now.minute
    )


def to_version_info(value: str) -> str:
    """Converts hyphen-separated version string to dot-separated VersionInfoVersion for Inno Setup."""
    return value.replace("-", ".")


def read_version(file_path: Optional[str] = None) -> str:
    path = file_path or VERSION_FILE
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as handle:
        match = PATTERN.search(handle.read())
    return match.group("value") if match else ""


def write_version(value: str, file_path: Optional[str] = None) -> None:
    path = file_path or VERSION_FILE
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    text = PATTERN.sub('__version__ = "{}"'.format(value), text, count=1)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)


def read_installer_versions(file_path: Optional[str] = None) -> Tuple[str, str]:
    path = file_path or INSTALLER_ISS
    if not os.path.exists(path):
        return "", ""
    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    m_app = ISS_APP_VERSION_PATTERN.search(content)
    m_info = ISS_VERSION_INFO_PATTERN.search(content)
    app_ver = m_app.group("value") if m_app else ""
    info_ver = m_info.group("value") if m_info else ""
    return app_ver, info_ver


def write_installer_versions(value: str, file_path: Optional[str] = None) -> None:
    path = file_path or INSTALLER_ISS
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    content = ISS_APP_VERSION_PATTERN.sub(f'#define AppVersion "{value}"', content, count=1)
    content = ISS_VERSION_INFO_PATTERN.sub(f'#define VersionInfoVersion "{to_version_info(value)}"', content, count=1)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)


def read_nsi_version(file_path: Optional[str] = None) -> str:
    """APP_VERSION from the NSIS script. Empty when the file or define is missing."""
    path = file_path or INSTALLER_NSI
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    match = NSI_APP_VERSION_PATTERN.search(content)
    return match.group("value") if match else ""


def write_nsi_version(value: str, file_path: Optional[str] = None) -> None:
    """Write APP_VERSION in installer.nsi. Same hyphen form as version.py."""
    path = file_path or INSTALLER_NSI
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        content = handle.read()
    content = NSI_APP_VERSION_PATTERN.sub(
        '!define APP_VERSION "{}"'.format(value), content, count=1
    )
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(content)


def check_version_alignment(
    version_file: Optional[str] = None,
    installer_file: Optional[str] = None,
    nsi_file: Optional[str] = None,
) -> Tuple[bool, str]:
    """Validates version.py, installer.iss, and installer.nsi share one version."""
    v_path = version_file or VERSION_FILE
    iss_path = installer_file or INSTALLER_ISS
    # No arguments means the real tree: installer.nsi is required. An explicit
    # installer path (the build validator's temp projects) checks the nsi
    # beside that file when one is there, and does not fall back to this repo.
    if nsi_file is not None:
        nsi_path = nsi_file
        require_nsi = True
    elif version_file is None and installer_file is None:
        nsi_path = INSTALLER_NSI
        require_nsi = True
    else:
        sibling = os.path.join(os.path.dirname(iss_path), "installer.nsi")
        nsi_path = sibling if os.path.exists(sibling) else None
        require_nsi = nsi_path is not None

    existing = read_version(v_path)
    if not existing:
        return False, f"Missing or unparseable __version__ in {v_path}"

    major = existing.split("-", 1)[0]
    if major != str(MAJOR):
        return False, f"Version {existing} does not match expected major {MAJOR}"

    if os.path.exists(iss_path):
        app_ver, info_ver = read_installer_versions(iss_path)
        if app_ver != existing:
            return False, f"installer.iss AppVersion ('{app_ver}') does not match version.py ('{existing}')"
        expected_info = to_version_info(existing)
        if info_ver != expected_info:
            return False, f"installer.iss VersionInfoVersion ('{info_ver}') does not match expected ('{expected_info}')"

    if require_nsi:
        if not nsi_path or not os.path.exists(nsi_path):
            return False, f"installer.nsi missing at {nsi_path}"
        nsi_ver = read_nsi_version(nsi_path)
        if nsi_ver != existing:
            return False, (
                f"installer.nsi APP_VERSION ('{nsi_ver}') does not match version.py ('{existing}')"
            )

    return True, f"Version {existing} aligned across version.py, installer.iss, and installer.nsi"


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true",
        help="Report without writing; exit 1 if versions are misaligned or major version is wrong.",
    )
    parser.add_argument(
        "--no-iss", action="store_true",
        help="Skip updating installer.iss when writing new version.",
    )
    parser.add_argument(
        "--no-nsi", action="store_true",
        help="Skip updating installer.nsi when writing new version.",
    )
    args = parser.parse_args(argv)

    if args.check:
        ok, msg = check_version_alignment()
        if not ok:
            print(f"[FAIL] {msg}")
            return 1
        print(f"[OK] {msg}")
        return 0

    existing = read_version()
    value = current_version()
    write_version(value)
    if not args.no_iss:
        write_installer_versions(value)
    if not args.no_nsi:
        write_nsi_version(value)
    print("{} -> {} (aligned with installer.iss and installer.nsi)".format(
        existing or "(none)", value
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
