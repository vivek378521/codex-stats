from dataclasses import replace
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from test_canvas import NOW, session

from codex_stats.cli import _menu_status
from codex_stats.commits import github_repository
from codex_stats.config import BudgetConfig, Paths, PricingConfig
from codex_stats.insights import comparison_data
from codex_stats.models import FileEdit


class InsightsTest(TestCase):
    def test_same_basename_separate_cost_and_cache(self):
        item = replace(
            session(project="a/project"),
            recorded_cost_usd=1.25,
            file_edits=(FileEdit("private.py", "updated", 1, 0),) * 12,
        )
        data = comparison_data([item, session(project="b/project")], NOW, PricingConfig(), BudgetConfig())
        self.assertEqual(len(set(data["projects"])), 2)
        self.assertNotIn("private.py", str(data))
        self.assertNotIn("/tmp", str(data))
        first = data["rows"][0]
        self.assertEqual(first["maxEdits"], 12)
        self.assertEqual(first["editCost"], 1250000)
        self.assertEqual(first["input"], 6000)
        self.assertEqual(first["cached"], 1000)

    def test_absent_breakdown_is_not_free(self):
        item = replace(session(), input_tokens=None, output_tokens=None, cached_input_tokens=None)
        row = comparison_data([item], NOW, PricingConfig(), BudgetConfig())["rows"][0]
        self.assertEqual(row["missing"], 1)
        self.assertNotIn("cached", row)

    def test_menu_aggregates_without_identity(self):
        with (
            patch("codex_stats.cli._ingest_sources", return_value=([], {}, [])),
            patch("codex_stats.cli.load_pricing_or_default", return_value=(PricingConfig(), None)),
        ):
            self.assertEqual(_menu_status(Paths.discover()), "$0.00 · 0 active · 0 waiting")

    def test_remote_links(self):
        with patch("codex_stats.commits.subprocess.run") as run:
            run.return_value.stdout = "git@github.com:team/project.git"
            self.assertEqual(github_repository(Path(".")), "https://github.com/team/project")
            run.return_value.stdout = "https://user:token@github.com/team/project.git"
            self.assertIsNone(github_repository(Path(".")))

    def test_private_html_excludes_source_identity(self):
        from codex_stats.cli import _private_dashboard
        from codex_stats.display import format_dashboard_html
        from codex_stats.models import ToolCall

        item = replace(
            session(project="HIDDEN-project", session_id="HIDDEN-session"),
            title="HIDDEN-title",
            file_edits=(FileEdit("HIDDEN-file", "updated", 3, 1),),
            tool_calls=(ToolCall("HIDDEN-command", "exec", "HIDDEN-args"),),
        )
        with (
            patch("codex_stats.cli._ingest_sources", return_value=([], {"codex": [item]}, [])),
            patch("codex_stats.cli.load_pricing_or_default", return_value=(PricingConfig(), None)),
        ):
            report = _private_dashboard(Paths.discover())
            html = format_dashboard_html(report)
            self.assertNotIn("HIDDEN-", html)
            self.assertIn("Project-1", html)
            self.assertNotIn("missing", report.comparisons["rows"][0])

    def test_opt_in_prices_and_nonfinite_fallback(self):
        import tempfile

        from codex_stats.config import load_pricing_or_default

        with tempfile.TemporaryDirectory() as home:
            rates = Path(home) / "prices.toml"
            with patch.dict("os.environ", {"CODEX_STATS_PRICING_FILE": str(rates)}):
                rates.write_text("[pricing.source_usd_per_1k_tokens]\ncodex=0.042")
                pricing, error = load_pricing_or_default(Paths.discover())
                self.assertIsNone(error)
                self.assertEqual(pricing.rates_for("codex", None)[0].input_usd_per_1k, 0.042)
                rates.write_text("[pricing]\ndefault_usd_per_1k_tokens=nan")
                self.assertIn("finite", load_pricing_or_default(Paths.discover())[1])
