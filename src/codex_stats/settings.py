"""Local dashboard settings and telemetry disclosure."""

import textwrap
from html import escape

from .telemetry import TelemetryReport


def _format_telemetry_panel(report: TelemetryReport | None) -> str:
    if report is None:
        return ""
    cards: list[str] = []
    for item in report.harnesses:
        profile = item.profile
        rows = "".join(
            f"<dt>{escape(label)}</dt><dd>{escape(value)}</dd>"
            for label, value in (
                ("Default", profile.default),
                ("Sends to", "; ".join(profile.destinations)),
                ("Data", "; ".join(profile.categories)),
                ("Prompts and code", profile.content),
                ("Opt out", profile.opt_out),
                ("Caveat", profile.caveat),
            )
        )
        here = textwrap.shorten(item.local_summary.split(";")[0], width=96, placeholder="…")
        settings = "".join(
            f"<li><code>{escape(setting.name)}</code> = {escape(setting.value)} "
            f"<span class=\"telemetry-muted\">({escape(setting.location)}, {escape(setting.state)})</span></li>"
            for setting in item.settings
        )
        observations = "".join(
            f"<li><strong>{escape(observation.label)}:</strong> {escape(observation.detail)}</li>"
            for observation in item.observations
        )
        evidence = "".join(
            f'<li><a href="{escape(source.url)}" target="_blank" rel="noreferrer">{escape(source.title)}</a> '
            f'<span class="telemetry-muted">— {escape(source.kind)}: {escape(source.detail)}</span></li>'
            for source in profile.evidence
        )
        details = "".join(
            section
            for heading, content in (
                ("Local settings", settings),
                ("Observed on this machine", observations),
                ("Sources", evidence),
            )
            if content
            for section in (
                f'<div class="telemetry-subsection"><h4>{heading}</h4><ul>{content}</ul></div>',
            )
        )
        cards.append(
            '<article class="telemetry-card">'
            f"<h3>{escape(profile.label)} <span class=\"telemetry-default\">{escape(profile.default)}</span></h3>"
            f"<p class=\"telemetry-line\">{escape(profile.summary)}</p>"
            f"<p class=\"telemetry-here\"><strong>Here:</strong> {escape(here)}</p>"
            f"<p class=\"telemetry-line\"><strong>Opt out:</strong> <code>{escape(profile.opt_out_short)}</code></p>"
            f'<details class="telemetry-more"><summary>Details and sources</summary><dl class="telemetry-dl">{rows}</dl>{details}</details>'
            "</article>"
        )
    return (
        '<details class="coverage-note telemetry-panel">'
        "<summary>Telemetry and privacy: the short version, per harness</summary>"
        '<p class="telemetry-intro">Expand a card for exact settings and sources. '
        "codex-stats does not upload this report.</p>"
        f'<div class="telemetry-grid">{"".join(cards)}</div>'
        '<div class="telemetry-actions">'
        '<button class="action-button" type="button" data-action="download-telemetry-json">Download JSON report</button>'
        '<button class="action-button" type="button" data-action="download-telemetry-md">Download Markdown report</button>'
        "</div>"
        "</details>"
    )
