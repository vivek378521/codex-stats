import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats import shortcuts


class ShortcutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.command = self.home / "Alice's Tools" / "agenting-desk"
        self.command.parent.mkdir()
        self.command.touch()

    @unittest.skipIf(os.name == "nt", "requires POSIX shell")
    def test_mac_launch_and_upgrade(self):
        shortcuts._mac(self.command, self.home)
        contents = self.home / "Applications/Agenting Desk.app/Contents"
        info = plistlib.loads((contents / "Info.plist").read_bytes())
        self.assertEqual((contents / "Resources" / info["CFBundleIconFile"]).read_bytes()[:4], b"icns")
        launcher = contents / "MacOS" / info["CFBundleExecutable"]
        for version in ("first", "upgrade"):
            self.command.write_text(f"#!/bin/sh\necho {version}\n")
            self.command.chmod(0o755)
            shortcuts._mac(self.command, self.home)
            self.assertEqual(subprocess.check_output([launcher], text=True).strip(), version)

    def test_linux_preserves_customizations(self):
        with mock.patch.object(sys, "argv", [str(self.command)]), mock.patch.object(
            sys, "platform", "linux"
        ), mock.patch.dict(os.environ, XDG_DATA_HOME=str(self.home)):
            shortcuts.ensure_shortcut()
            entry = self.home / "applications/agenting-desk.desktop"
            self.assertIn(f'Exec="{self.command}"', entry.read_text())
            self.assertIn("desk.png", entry.read_text())
            entry.write_text("custom")
            shortcuts.ensure_shortcut()
            self.assertEqual(entry.read_text(), "custom")

    @mock.patch("subprocess.run")
    def test_windows_shortcut(self, run):
        shortcuts._windows(self.command, self.home)
        env = run.call_args.kwargs["env"]
        self.assertEqual(env["DESK_COMMAND"], str(self.command))
        self.assertTrue(Path(env["DESK_ICON"]).is_file())
        link = Path(env["DESK_LINK"])
        self.assertEqual(link.name, "Agenting Desk.lnk")
        link.touch()
        shortcuts._windows(self.command, self.home)
        run.assert_called_once()
