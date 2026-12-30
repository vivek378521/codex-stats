from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from codex_stats.cli import (
    _handle_protocol_url,
    _open_report_in_browser,
    _path_matches_project,
    _write_dashboard_output,
    build_parser,
    main,
)
from codex_stats.protocol import protocol_action


class CliTestCase(unittest.TestCase):
    def test_windows_bundle_launch_without_stdin(self):
        from codex_stats.desktop import launch_window

        def spawn(args, **options):
            self.assertNotIn(target, args)
            self.assertEqual(options["env"]["CODEX_STATS_WINDOW_TARGET"], target)
            Path(options["env"]["CODEX_STATS_WINDOW_READY"]).touch()
            return mock.Mock(stdin=None)

        target = "http://127.0.0.1:1234/#private"
        with (
            mock.patch.object(sys, "platform", "win32"),
            mock.patch.object(sys, "frozen", True, create=True),
            mock.patch("codex_stats.desktop.subprocess.Popen", side_effect=spawn),
        ):
            launch_window(target)

    def test_parser_exposes_helper_options(self) -> None:
        parser = build_parser()
        self.assertEqual(
            vars(parser.parse_args([])),
            {
                "live": False,
                "menu_status": False,
                "private": False,
                "snapshot": False,
                "install_helper": False,
                "protocol_url": None,
                "calculate_total": False,
                "telemetry_report": False,
                "policy": False,
                "write": False,
                "overwrite": False,
            },
        )
        self.assertTrue(parser.parse_args(["--private"]).private)
        self.assertTrue(parser.parse_args(["--menu-status"]).menu_status)
        self.assertTrue(parser.parse_args(["--install-helper"]).install_helper)
        self.assertEqual(parser.parse_args(["--protocol-url", "codexstats://calculate"]).protocol_url, "codexstats://calculate")
        self.assertTrue(parser.parse_args(["--calculate-total"]).calculate_total)
        self.assertTrue(parser.parse_args(["--telemetry-report"]).telemetry_report)
        self.assertTrue(parser.parse_args(["--policy"]).policy)
        self.assertTrue(parser.parse_args(["--policy", "--write"]).write)
        self.assertTrue(parser.parse_args(["--policy", "--overwrite"]).overwrite)
        for removed in ("--output", "--no-open", "--source", "export"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                parser.parse_args([removed])

    def test_protocol_action_parses_and_rejects_urls(self) -> None:
        self.assertEqual(protocol_action("codexstats://calculate?rid=1"), "calculate")
        self.assertEqual(protocol_action("codexstats://dashboard"), "dashboard")
        with self.assertRaises(ValueError):
            protocol_action("https://example.com/calculate")
        with self.assertRaises(ValueError):
            protocol_action("codexstats://unknown")

    def test_main_installs_helper(self) -> None:
        stdout = io.StringIO()
        with mock.patch("codex_stats.cli.install_protocol_handler", return_value="/tmp/helper"), contextlib.redirect_stdout(stdout):
            exit_code = main(["--install-helper"])
        self.assertEqual(exit_code, 0)
        self.assertIn("codexstats://calculate", stdout.getvalue())
        self.assertIn("/tmp/helper", stdout.getvalue())

    def test_protocol_url_dispatches_to_total_flow(self) -> None:
        with mock.patch("codex_stats.cli._run_total_flow", return_value=7) as total_mock:
            self.assertEqual(_handle_protocol_url("codexstats://calculate"), 7)
        total_mock.assert_called_once_with()

    def test_protocol_url_dispatches_to_dashboard_flow(self) -> None:
        with mock.patch("codex_stats.cli._run_dashboard_flow", return_value=0) as dashboard_mock:
            self.assertEqual(_handle_protocol_url("codexstats://dashboard"), 0)
        dashboard_mock.assert_called_once_with()

    def test_protocol_url_ignores_invalid_urls(self) -> None:
        stdout = io.StringIO()
        with contextlib.redirect_stdout(stdout):
            self.assertEqual(_handle_protocol_url(""), 2)
        self.assertIn("Ignoring invalid helper URL", stdout.getvalue())

    def test_total_flow_opens_publish_dialog(self) -> None:
        stats = mock.Mock(total_tokens=1234, cost_micros=1_250_000, clis={"codex": 1234})
        server = mock.MagicMock()
        server.page_url = "http://127.0.0.1:54321/"
        server.submit_path = "/submit/abc"
        stdout = io.StringIO()
        with mock.patch("codex_stats.cli.compute_total_stats", return_value=stats), mock.patch(
            "codex_stats.cli.LeaderboardConfig.for_helper", return_value=mock.Mock()
        ), mock.patch("codex_stats.cli.LeaderboardSubmitServer", return_value=server), mock.patch(
            "codex_stats.cli.webbrowser.open_new", return_value=True
        ) as open_mock, contextlib.redirect_stdout(stdout):
            self.assertEqual(main(["--calculate-total"]), 0)
        server.bind.assert_called_once_with()
        server.set_page_html.assert_called_once()
        self.assertIn("Estimated cost: $1.25", server.set_page_html.call_args.args[0])
        server.serve_until_idle.assert_called_once()
        server.close.assert_called_once_with()
        open_mock.assert_called_once_with("http://127.0.0.1:54321/")
        self.assertIn("1,234", stdout.getvalue())

    def test_dashboard_flow_opens_full_dashboard(self) -> None:
        paths = mock.Mock(dashboard_file=Path("/tmp/dashboard.html"))
        stdout = io.StringIO()
        with mock.patch("codex_stats.cli.Paths.discover", return_value=paths), mock.patch(
            "codex_stats.cli._build_dashboard", return_value=mock.Mock()
        ), mock.patch("codex_stats.cli.format_dashboard_html", return_value="<html></html>"), mock.patch(
            "codex_stats.cli._write_dashboard_output", return_value=Path("/tmp/dashboard.html")
        ), mock.patch("codex_stats.cli._open_report_in_browser", return_value=True) as open_mock, contextlib.redirect_stdout(
            stdout
        ):
            self.assertEqual(_handle_protocol_url("codexstats://dashboard"), 0)
        open_mock.assert_called_once_with(Path("/tmp/dashboard.html"))
        self.assertIn("Opened dashboard in browser", stdout.getvalue())

    def test_write_dashboard_output_reuses_one_stable_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "cache" / "codex-stats" / "dashboard.html"
            first = _write_dashboard_output("<html>one</html>", target)
            second = _write_dashboard_output("<html>two</html>", target)
            # Overwriting in place is what lets a reopened bookmark refresh rather
            # than keep showing the previous run.
            self.assertEqual(first, second)
            self.assertEqual(second.read_text(encoding="utf-8"), "<html>two</html>\n")
            self.assertEqual(list(target.parent.iterdir()), [target])

    def test_write_dashboard_output_defaults_to_discovered_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            with mock.patch.dict(os.environ, {"XDG_CACHE_HOME": tmpdir}):
                output_path = _write_dashboard_output("<html></html>")
            self.assertEqual(output_path, Path(tmpdir) / "codex-stats" / "dashboard.html")
            self.assertTrue(output_path.exists())

    def test_open_report_in_browser_cache_busts_on_change(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            target = Path(tmpdir) / "dashboard.html"
            target.write_text("<html>one</html>", encoding="utf-8")
            with mock.patch("codex_stats.cli.webbrowser.open") as open_mock:
                _open_report_in_browser(target)
            first_uri = open_mock.call_args[0][0]
            self.assertTrue(first_uri.endswith(f"?v={target.stat().st_mtime_ns}"))

            # Rewriting the same path must produce a different URL, or the browser
            # would serve its cached copy of the old dashboard.
            target.write_text("<html>two, and longer</html>", encoding="utf-8")
            with mock.patch("codex_stats.cli.webbrowser.open") as open_mock:
                _open_report_in_browser(target)
            second_uri = open_mock.call_args[0][0]
            self.assertNotEqual(first_uri, second_uri)
            self.assertTrue(second_uri.endswith(f"?v={target.stat().st_mtime_ns}"))

    def test_open_report_in_browser(self) -> None:
        with mock.patch("codex_stats.cli.webbrowser.open") as open_mock:
            _open_report_in_browser(Path("/tmp/dashboard.html"))
        open_mock.assert_called_once()

    def test_default_opens_detached_workspace_without_browser(self) -> None:
        url = "http://127.0.0.1:3333/#one-time"
        with (
            mock.patch("codex_stats.cli.Paths.discover"),
            mock.patch("codex_stats.cli._build_dashboard") as build,
            mock.patch("codex_stats.cli._start_leaderboard", return_value=None),
            mock.patch("codex_stats.cli.format_dashboard_html", return_value=""),
            mock.patch("codex_stats.cli._write_dashboard_output", return_value=Path("/tmp/dashboard.html")),
            mock.patch("codex_stats.canvas.server.launch", return_value=url),
            mock.patch("codex_stats.cli.launch_window") as window,
            mock.patch("codex_stats.cli.webbrowser.open") as browser,
            contextlib.redirect_stdout(io.StringIO()) as stdout,
        ):
            self.assertEqual(main([]), 0)
            build.assert_not_called()
            window.assert_called_once_with(url)
            self.assertEqual(main(["--new-agent"]), 0)
            window.assert_called_with(url.replace("/#", "/?launch#"))
            self.assertEqual(main(["--snapshot"]), 0)
            window.assert_called_with(Path("/tmp/dashboard.html"))
            window.side_effect = OSError("No display")
            self.assertEqual(main([]), 1)
            browser.assert_not_called()
            self.assertNotIn("one-time", stdout.getvalue())
            self.assertEqual(main(["--browser"]), 0)
            browser.assert_called_once_with(url)

    def test_main_builds_and_opens_dashboard(self) -> None:
        stdout = io.StringIO()
        # Keep this test focused on the dashboard flow by disabling the submit
        # endpoint.
        with mock.patch("codex_stats.cli.Paths.discover") as discover, mock.patch(
            "codex_stats.cli.format_dashboard_html", return_value="<html></html>"
        ), mock.patch("codex_stats.cli._open_report_in_browser") as open_mock, mock.patch(
            "codex_stats.cli._build_dashboard"
        ) as build_mock, mock.patch(
            "codex_stats.cli.LeaderboardConfig.from_env", return_value=None
        ), contextlib.redirect_stdout(stdout):
            exit_code = main(["--browser", "--snapshot"])
        self.assertEqual(exit_code, 0)
        build_mock.assert_called_once()
        discover.assert_called_once()
        open_mock.assert_called_once()
        self.assertIn("Opened dashboard in browser", stdout.getvalue())


    def test_main_policy_runs_for_current_repo(self) -> None:
        paths = mock.Mock()
        stdout = io.StringIO()
        with mock.patch("codex_stats.cli.Paths.discover", return_value=paths), mock.patch(
            "codex_stats.cli._run_policy", return_value=7
        ) as policy_mock, contextlib.redirect_stdout(stdout):
            self.assertEqual(main(["--policy"]), 7)
        policy_mock.assert_called_once_with(paths, write=False, overwrite=False)

    def test_main_policy_write_and_overwrite_flags(self) -> None:
        paths = mock.Mock()
        with mock.patch("codex_stats.cli.Paths.discover", return_value=paths), mock.patch(
            "codex_stats.cli._run_policy", return_value=0
        ) as policy_mock, contextlib.redirect_stdout(io.StringIO()):
            main(["--policy", "--write", "--overwrite"])
        policy_mock.assert_called_once_with(paths, write=True, overwrite=True)

    def test_main_policy_write_requires_policy(self) -> None:
        for flag in ("--write", "--overwrite"):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                main([flag])


class ProjectMatchingTest(unittest.TestCase):
    def test_path_match_includes_repo_and_children(self) -> None:
        from types import SimpleNamespace

        detail = SimpleNamespace(session=SimpleNamespace(cwd="/tmp/repo/pkg"))
        self.assertTrue(_path_matches_project(detail, Path("/tmp/repo")))
        self.assertFalse(_path_matches_project(detail, Path("/tmp/other")))

    def test_path_match_excludes_blank_cwd(self) -> None:
        from types import SimpleNamespace

        detail = SimpleNamespace(session=SimpleNamespace(cwd=""))
        self.assertFalse(_path_matches_project(detail, Path("/tmp/repo")))


if __name__ == "__main__":
    unittest.main()
