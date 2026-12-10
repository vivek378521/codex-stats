from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.protocol import install_protocol_handler, protocol_action, protocol_url


class ProtocolTestCase(unittest.TestCase):
    def test_protocol_url_round_trip(self) -> None:
        self.assertEqual(protocol_url("calculate"), "codexstats://calculate")
        self.assertEqual(protocol_action("codexstats://calculate/"), "calculate")
        with self.assertRaises(ValueError):
            protocol_url("bogus")

    def test_install_macos_writes_app_bundle(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            home = Path(tmpdir)
            with mock.patch("codex_stats.protocol.sys.platform", "darwin"), mock.patch(
                "codex_stats.protocol.Path.home", return_value=home
            ), mock.patch("codex_stats.protocol.Path.exists", return_value=True), mock.patch(
                "codex_stats.protocol.subprocess.run"
            ) as run_mock:
                location = install_protocol_handler()
            app = home / "Applications" / "codex-stats.app"
            self.assertEqual(location, str(app))
            plist = (app / "Contents" / "Info.plist").read_text(encoding="utf-8")
            self.assertIn("<string>codexstats</string>", plist)
            script = app / "Contents" / "MacOS" / "codex-stats-helper"
            self.assertIn("--protocol-url", script.read_text(encoding="utf-8"))
            self.assertTrue(script.stat().st_mode & 0o111)
            run_mock.assert_called_once()

    def test_install_macos_falls_back_to_open_when_lsregister_is_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch("codex_stats.protocol.sys.platform", "darwin"), mock.patch(
                "codex_stats.protocol.Path.home", return_value=Path(tmpdir)
            ), mock.patch("codex_stats.protocol.Path.exists", return_value=False), mock.patch(
                "codex_stats.protocol.subprocess.run"
            ) as run_mock:
                install_protocol_handler()
            self.assertEqual(run_mock.call_args.args[0], ["open", "-a", str(Path(tmpdir) / "Applications" / "codex-stats.app")])

    def test_install_windows_registers_url_protocol(self) -> None:
        key = mock.Mock()
        winreg = SimpleNamespace(
            CreateKey=mock.Mock(return_value=key),
            CloseKey=mock.Mock(),
            SetValueEx=mock.Mock(),
            HKEY_CURRENT_USER=1,
            REG_SZ=1,
        )
        with mock.patch.dict(sys.modules, {"winreg": winreg}), mock.patch(
            "codex_stats.protocol.sys.platform", "win32"
        ):
            location = install_protocol_handler()
        self.assertIn("codexstats", location)
        command = [call.args[4] for call in winreg.SetValueEx.call_args_list if call.args[1] == ""]
        self.assertTrue(any("--protocol-url" in value for value in command))

    def test_install_linux_writes_desktop_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict("os.environ", {"XDG_DATA_HOME": tmpdir}), mock.patch(
                "codex_stats.protocol.sys.platform", "linux"
            ), mock.patch("codex_stats.protocol.subprocess.run") as run_mock:
                location = install_protocol_handler()
            desktop = Path(location)
            content = desktop.read_text(encoding="utf-8")
            self.assertIn("MimeType=x-scheme-handler/codexstats;", content)
            self.assertIn("--protocol-url", content)
            self.assertEqual(run_mock.call_count, 2)


if __name__ == "__main__":
    unittest.main()
