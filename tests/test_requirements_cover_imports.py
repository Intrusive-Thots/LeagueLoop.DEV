"""
Every third-party package imported at module top level in src/ is in requirements.txt.

On 2026-12-31 the PC's dev .venv (built from requirements.txt) lacked keyboard,
pystray, requests, urllib3 and tkinterdnd2, all imported unconditionally on the
startup path, so the app could not launch.
"""
import os
import re
import sys
import unittest

ROOT = os.path.join(os.path.dirname(__file__), "..")
SRC = os.path.join(ROOT, "src")

# import name -> distribution name in requirements.txt
DIST = {
    "PIL": "pillow",
    "bs4": "beautifulsoup4",
    "win32crypt": "pywin32",
    "win32gui": "pywin32",
    "win32con": "pywin32",
    "win32api": "pywin32",
    "pywinctl": "pywinctl",
}
LOCAL = {"core", "services", "ui", "utils"}
IMPORT_RE = re.compile(r"^(?:import|from)\s+([A-Za-z_][A-Za-z0-9_]*)")


def _requirement_names():
    names = set()
    with open(os.path.join(ROOT, "requirements.txt"), encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                names.add(re.split(r"[<>=;\[ ]", line, maxsplit=1)[0].strip().lower())
    return names


def _top_level_imports():
    """Unindented imports only: guarded/lazy imports are allowed to be optional."""
    found = {}
    for dirpath, _dirs, files in os.walk(SRC):
        for name in files:
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            in_doc = False
            with open(path, encoding="utf-8") as fh:
                for line in fh:
                    if line.count('"""') % 2 == 1:
                        in_doc = not in_doc
                        continue
                    if in_doc:
                        continue
                    m = IMPORT_RE.match(line)
                    if m:
                        found.setdefault(m.group(1), os.path.relpath(path, SRC))
    return found


class RequirementsCoverImportsTests(unittest.TestCase):
    def test_top_level_third_party_imports_are_required(self):
        reqs = _requirement_names()
        missing = []
        for mod, where in sorted(_top_level_imports().items()):
            if mod in LOCAL or mod in sys.stdlib_module_names or mod == "__future__":
                continue
            if DIST.get(mod, mod).lower() not in reqs:
                missing.append(f"{mod} (first seen in {where})")
        self.assertEqual(missing, [], "add these to requirements.txt")


if __name__ == "__main__":
    unittest.main()
