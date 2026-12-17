"""
test_bump_version.py — Unit tests for tools.bump_version

Validates version string generation, hyphen-to-dot Inno Setup transformation,
installer.iss synchronization, and version alignment integrity verification.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools.bump_version import (
    MAJOR,
    current_version,
    to_version_info,
    read_version,
    write_version,
    read_installer_versions,
    write_installer_versions,
    read_nsi_version,
    write_nsi_version,
    check_version_alignment,
    main,
)


class TestBumpVersion(unittest.TestCase):
    def test_current_version_format(self):
        ver = current_version()
        parts = ver.split("-")
        self.assertEqual(len(parts), 4)
        self.assertEqual(parts[0], str(MAJOR))
        self.assertTrue(parts[1].isdigit())
        self.assertTrue(parts[2].isdigit())
        self.assertTrue(parts[3].isdigit())

    def test_to_version_info(self):
        self.assertEqual(to_version_info("2-10-287-1752"), "2.10.287.1752")
        self.assertEqual(to_version_info("2-01-001-1200"), "2.01.001.1200")

    def test_read_and_write_version(self):
        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f:
            f.write('__version__ = "2-10-100-1000"\n')
            temp_path = f.name

        try:
            val = read_version(temp_path)
            self.assertEqual(val, "2-10-100-1000")

            write_version("2-10-100-1001", temp_path)
            new_val = read_version(temp_path)
            self.assertEqual(new_val, "2-10-100-1001")
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_read_and_write_installer_versions(self):
        iss_content = (
            '; Installer script\n'
            '#define AppVersion "2-10-100-1000"\n'
            '#define VersionInfoVersion "2.10.100.1000"\n'
            '[Setup]\n'
        )
        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f:
            f.write(iss_content)
            temp_path = f.name

        try:
            app_ver, info_ver = read_installer_versions(temp_path)
            self.assertEqual(app_ver, "2-10-100-1000")
            self.assertEqual(info_ver, "2.10.100.1000")

            write_installer_versions("2-10-200-2000", temp_path)
            new_app, new_info = read_installer_versions(temp_path)
            self.assertEqual(new_app, "2-10-200-2000")
            self.assertEqual(new_info, "2.10.200.2000")
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_check_version_alignment_success(self):
        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f_ver:
            f_ver.write('__version__ = "2-10-100-1000"\n')
            ver_path = f_ver.name

        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f_iss:
            f_iss.write(
                '#define AppVersion "2-10-100-1000"\n'
                '#define VersionInfoVersion "2.10.100.1000"\n'
            )
            iss_path = f_iss.name

        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f_nsi:
            f_nsi.write('!define APP_VERSION "2-10-100-1000"\n')
            nsi_path = f_nsi.name

        try:
            ok, msg = check_version_alignment(ver_path, iss_path, nsi_path)
            self.assertTrue(ok)
            self.assertIn("aligned", msg)
            self.assertIn("installer.nsi", msg)
        finally:
            Path(ver_path).unlink(missing_ok=True)
            Path(iss_path).unlink(missing_ok=True)
            Path(nsi_path).unlink(missing_ok=True)

    def test_check_version_alignment_mismatch(self):
        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f_ver:
            f_ver.write('__version__ = "2-10-100-1000"\n')
            ver_path = f_ver.name

        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as f_iss:
            f_iss.write(
                '#define AppVersion "2-10-100-9999"\n'
                '#define VersionInfoVersion "2.10.100.9999"\n'
            )
            iss_path = f_iss.name

        try:
            ok, msg = check_version_alignment(ver_path, iss_path)
            self.assertFalse(ok)
            self.assertIn("does not match", msg)
        finally:
            Path(ver_path).unlink(missing_ok=True)
            Path(iss_path).unlink(missing_ok=True)

    def test_read_and_write_nsi_version(self):
        nsi_content = (
            '!define APP_NAME "LeagueLoop"\n'
            '!define APP_VERSION "1-08-135-0153"\n'
            'Caption "${APP_NAME} ${APP_VERSION} Setup"\n'
        )
        with tempfile.NamedTemporaryFile("w+", delete=False, encoding="utf-8") as handle:
            handle.write(nsi_content)
            temp_path = handle.name

        try:
            self.assertEqual(read_nsi_version(temp_path), "1-08-135-0153")
            write_nsi_version("2-12-351-1200", temp_path)
            self.assertEqual(read_nsi_version(temp_path), "2-12-351-1200")
            text = Path(temp_path).read_text(encoding="utf-8")
            self.assertIn('Caption "${APP_NAME} ${APP_VERSION} Setup"', text)
            self.assertEqual(text.count("2-12-351-1200"), 1)
        finally:
            Path(temp_path).unlink(missing_ok=True)

    def test_check_fails_when_nsi_is_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            ver = Path(tmp) / "version.py"
            iss = Path(tmp) / "installer.iss"
            nsi = Path(tmp) / "installer.nsi"
            ver.write_text('__version__ = "2-12-351-0156"\n', encoding="utf-8")
            iss.write_text(
                '#define AppVersion "2-12-351-0156"\n'
                '#define VersionInfoVersion "2.12.351.0156"\n',
                encoding="utf-8",
            )
            nsi.write_text('!define APP_VERSION "1-08-135-0153"\n', encoding="utf-8")
            ok, msg = check_version_alignment(str(ver), str(iss), str(nsi))
            self.assertFalse(ok)
            self.assertIn("installer.nsi", msg)
            self.assertIn("1-08-135-0153", msg)

    def test_main_writes_nsi_unless_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            ver = Path(tmp) / "version.py"
            iss = Path(tmp) / "installer.iss"
            nsi = Path(tmp) / "installer.nsi"
            ver.write_text('__version__ = "2-10-100-1000"\n', encoding="utf-8")
            iss.write_text(
                '#define AppVersion "2-10-100-1000"\n'
                '#define VersionInfoVersion "2.10.100.1000"\n',
                encoding="utf-8",
            )
            nsi.write_text('!define APP_VERSION "1-08-135-0153"\n', encoding="utf-8")
            paths = {
                "VERSION_FILE": str(ver),
                "INSTALLER_ISS": str(iss),
                "INSTALLER_NSI": str(nsi),
            }
            with patch.multiple("tools.bump_version", **paths):
                with patch("tools.bump_version.current_version", return_value="2-12-351-1200"):
                    code = main([])
            self.assertEqual(code, 0)
            self.assertEqual(read_version(str(ver)), "2-12-351-1200")
            self.assertEqual(read_installer_versions(str(iss))[0], "2-12-351-1200")
            self.assertEqual(read_nsi_version(str(nsi)), "2-12-351-1200")

            nsi.write_text('!define APP_VERSION "1-08-135-0153"\n', encoding="utf-8")
            ver.write_text('__version__ = "2-10-100-1000"\n', encoding="utf-8")
            with patch.multiple("tools.bump_version", **paths):
                with patch("tools.bump_version.current_version", return_value="2-12-351-1200"):
                    code = main(["--no-nsi"])
            self.assertEqual(code, 0)
            self.assertEqual(read_version(str(ver)), "2-12-351-1200")
            self.assertEqual(read_nsi_version(str(nsi)), "1-08-135-0153")

    def test_main_cli_check_success(self):
        with patch("tools.bump_version.check_version_alignment", return_value=(True, "All good")):
            with patch("sys.stdout"):
                code = main(["--check"])
                self.assertEqual(code, 0)

    def test_main_cli_check_failure(self):
        with patch("tools.bump_version.check_version_alignment", return_value=(False, "Mismatch")):
            with patch("sys.stdout"):
                code = main(["--check"])
                self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
