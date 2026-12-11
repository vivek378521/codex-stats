from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

from .config import PricingConfig
from .metrics import (
    estimate_detail_cost,
    summarize_context_hygiene_from_details,
    summarize_efficiency_from_details,
    summarize_outcomes_from_details,
    summarize_waste_from_details,
)
from .models import SessionDetails, ToolCall, WasteEntry, WasteSummary

POLICY_START_MARKER = "<!-- codex-stats:policy:start -->"
POLICY_END_MARKER = "<!-- codex-stats:policy:end -->"
POLICY_FILENAMES = ("AGENTS.md", "CLAUDE.md")
MAX_FINDINGS = 7


@dataclass(frozen=True)
class PolicyFinding:
    key: str
    category: str
    title: str
    rule: str
    evidence: str
    priority: int
    estimated_waste_usd: float = 0.0
    sessions: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "key": self.key,
            "category": self.category,
            "title": self.title,
            "rule": self.rule,
            "evidence": self.evidence,
            "priority": self.priority,
            "estimated_waste_usd": self.estimated_waste_usd,
            "sessions": self.sessions,
        }


@dataclass(frozen=True)
class PolicyReport:
    project_path: Path
    session_count: int
    total_cost_usd: float
    findings: tuple[PolicyFinding, ...] = ()

    @property
    def has_findings(self) -> bool:
        return bool(self.findings)

    def to_dict(self) -> dict[str, object]:
        return {
            "project_path": str(self.project_path),
            "session_count": self.session_count,
            "total_cost_usd": self.total_cost_usd,
            "findings": [finding.to_dict() for finding in self.findings],
        }


@dataclass(frozen=True)
class PolicyPatch:
    path: Path
    changed: bool
    content: str

    def to_dict(self) -> dict[str, object]:
        return {
            "path": str(self.path),
            "changed": self.changed,
            "content": self.content,
        }


def collect_policy_findings(
    details: list[SessionDetails],
    *,
    project_path: Path,
    pricing: PricingConfig | None = None,
) -> PolicyReport:
    """Turn repeated repo-local waste into a small set of future agent rules."""
    safe_pricing = pricing or PricingConfig()
    total_cost = round(sum(estimate_detail_cost(detail, safe_pricing) for detail in details), 4)
    if not details:
        return PolicyReport(project_path=project_path, session_count=0, total_cost_usd=0.0)

    context = summarize_context_hygiene_from_details(details)
    efficiency = summarize_efficiency_from_details(details, pricing=safe_pricing)
    outcomes = summarize_outcomes_from_details(details)
    waste = summarize_waste_from_details(details, pricing=safe_pricing)

    findings: list[PolicyFinding] = []

    verification_rate = outcomes.verification_rate
    verification_commands = _verification_commands(details)
    if outcomes.edited_sessions >= 2 and verification_rate is not None and verification_rate < 0.5:
        command_text = _join_items([f"`{name}`" for name, _ in verification_commands])
        if command_text:
            rule = (
                f"After editing files, run {command_text} before saying the task is complete; do not "
                "stop with an unverified edit."
            )
        else:
            rule = (
                "After editing files, run the repository's verification command once before saying the "
                "task is complete; do not stop with an unverified edit."
            )
        command_evidence = (
            f" Most common successful verification commands: {_target_text([(f'`{name}`', count, 0) for name, count in verification_commands])}."
            if verification_commands
            else ""
        )
        findings.append(
            PolicyFinding(
                key="verify_edits",
                category="Verification",
                title="Verify edits before stopping",
                rule=rule,
                evidence=(
                    f"Only {outcomes.verified_after_edit} of {outcomes.edited_sessions} editing sessions "
                    f"ran verification after their last edit.{command_evidence}"
                ),
                priority=30,
                sessions=outcomes.edited_sessions,
            )
        )

    retry = _waste_entry(waste, "retry")
    if retry.amount >= 3:
        retry_sessions = sum(1 for detail in details if _retry_failure_count(detail.tool_calls))
        retry_targets = _retry_targets(details, project_path)
        if retry_targets:
            top_target = retry_targets[0][0]
            if top_target.startswith("edit "):
                retry_phrase = f"while editing {top_target[5:]}"
            elif top_target.startswith("read "):
                retry_phrase = f"while reading {top_target[5:]}"
            else:
                retry_phrase = f"while running {top_target}"
            rule = (
                f"Stop after the second identical failure {retry_phrase}; re-read the current file or "
                "error before retrying, then change the approach."
            )
            target_evidence = f" Most repeated: {_target_text(retry_targets)}."
        else:
            rule = (
                "If the same command fails twice, stop retrying it unchanged; read the error, change the "
                "approach, or report the blocker."
            )
            target_evidence = ""
        findings.append(
            PolicyFinding(
                key="retry_loop",
                category="Reliability",
                title="Break repeated command failures",
                rule=rule,
                evidence=(
                    f"{retry.amount} failed calls were repeated with the same operation across "
                    f"{retry_sessions} session{'s' if retry_sessions != 1 else ''}.{target_evidence}"
                ),
                priority=28,
                estimated_waste_usd=retry.cost_usd,
                sessions=retry_sessions,
            )
        )

    if outcomes.unresolved_errors >= 2:
        abandoned = _waste_entry(waste, "abandoned")
        failure_targets = _top_failure_targets(details, project_path)
        if failure_targets:
            rule = (
                f"When {_target_text(failure_targets, with_counts=False)} keep failing, stop and report the "
                "error and its output instead of continuing with unverified work."
            )
            target_evidence = f" Most common failed operations: {_target_text(failure_targets)}."
        else:
            rule = (
                "When tool errors remain unresolved, stop and report the failing command and its output "
                "instead of continuing with unverified work."
            )
            target_evidence = ""
        findings.append(
            PolicyFinding(
                key="unresolved_errors",
                category="Reliability",
                title="Do not continue past unresolved tool errors",
                rule=rule,
                evidence=(
                    f"{outcomes.unresolved_errors} sessions ended with unresolved tool errors"
                    f" ({_money(abandoned.cost_usd)} estimated).{target_evidence}"
                ),
                priority=26,
                estimated_waste_usd=abandoned.cost_usd,
                sessions=outcomes.unresolved_errors,
            )
        )

    if context.rereads_after_compaction >= 3:
        reread_targets = _read_targets(details, project_path, after_compaction=True)
        if reread_targets:
            rule = (
                f"After compaction, do not re-read {_target_text(reread_targets, with_counts=False)} unless "
                "they changed; continue from your working set."
            )
            target_evidence = f" Most re-read: {_target_text(reread_targets)}."
        else:
            rule = (
                "After context compaction, do not re-read a file unless it changed; keep a working set "
                "of the files that matter and continue from it."
            )
            target_evidence = ""
        findings.append(
            PolicyFinding(
                key="reread_after_compaction",
                category="Context",
                title="Avoid re-reading files after compaction",
                rule=rule,
                evidence=(
                    f"{context.rereads_after_compaction} files were re-read after "
                    f"{context.compactions} compaction{'s' if context.compactions != 1 else ''} across "
                    f"{context.sessions_with_compaction} session{'s' if context.sessions_with_compaction != 1 else ''}."
                    f"{target_evidence}"
                ),
                priority=25,
                sessions=context.sessions_with_compaction,
            )
        )
    else:
        duplicate_reads = _waste_entry(waste, "reread")
        if duplicate_reads.amount >= 3:
            duplicate_targets = _read_targets(details, project_path, after_compaction=False)
            if duplicate_targets:
                rule = (
                    f"Read {_target_text(duplicate_targets, with_counts=False)} once per session and keep the "
                    "relevant parts in your working set; avoid re-reading unchanged files."
                )
                target_evidence = f" Most repeated reads: {_target_text(duplicate_targets)}."
            else:
                rule = (
                    "Read a file once per session and keep the relevant parts in your working set; avoid "
                    "re-reading unchanged files."
                )
                target_evidence = ""
            findings.append(
                PolicyFinding(
                    key="duplicate_reads",
                    category="Context",
                    title="Read each file once per session",
                    rule=rule,
                    evidence=(
                        f"{duplicate_reads.amount} files were read again with no edit in between "
                        f"({_money(duplicate_reads.cost_usd)} estimated).{target_evidence}"
                    ),
                    priority=24,
                    estimated_waste_usd=duplicate_reads.cost_usd,
                )
            )

    read_only_share = efficiency.read_only_cost_share
    if (
        efficiency.tracked
        and efficiency.read_only_sessions >= 2
        and read_only_share is not None
        and read_only_share >= 0.2
        and efficiency.read_only_cost_usd >= 0.5
    ):
        read_targets = _top_read_targets(details, project_path)
        if read_targets:
            rule = (
                f"Before editing, map {_target_text(read_targets, with_counts=False)} and stop reading once "
                "the edit set is known; do not spend the whole session exploring."
            )
            target_evidence = f" Most-read files: {_target_text(read_targets)}."
        else:
            rule = (
                "Start broad exploration with a repo map or a short plan, and stop searching once the "
                "files to edit are known; do not spend the whole session reading."
            )
            target_evidence = ""
        findings.append(
            PolicyFinding(
                key="read_only_spend",
                category="Exploration",
                title="Bound exploration before editing",
                rule=rule,
                evidence=(
                    f"{efficiency.read_only_sessions} read-only sessions cost {_money(efficiency.read_only_cost_usd)} "
                    f"({read_only_share:.0%} of tracked spend).{target_evidence}"
                ),
                priority=22,
                estimated_waste_usd=efficiency.read_only_cost_usd,
                sessions=efficiency.read_only_sessions,
            )
        )

    hotspots = [entry for entry in efficiency.hotspots if entry.sessions >= 2]
    if hotspots:
        top = hotspots[:2]
        paths = ", ".join(f"`{_display_path(entry.path, project_path)}`" for entry in top)
        first = top[0]
        net = first.net_lines
        direction = "removed" if net < 0 else "added"
        findings.append(
            PolicyFinding(
                key="churn_hotspot",
                category="Files",
                title="Stabilize churn hotspots",
                rule=(
                    f"Before editing {paths}, inspect the test or contract first, make one focused change, "
                    "and add or run a regression check."
                ),
                evidence=(
                    f"`{_display_path(first.path, project_path)}` was rewritten in {first.sessions} sessions "
                    f"across {first.edits} edits (net {abs(net)} lines {direction})."
                ),
                priority=20,
                sessions=first.sessions,
            )
        )

    failing_tool = _failing_capability(
        (call.name for detail in details for call in detail.tool_calls),
        (call.name for detail in details for call in detail.tool_calls if call.is_error),
        minimum_calls=4,
        minimum_error_rate=0.3,
    )
    if failing_tool is not None:
        name, calls, errors = failing_tool
        failure_target = _top_failure_target(details, name, project_path)
        if failure_target is not None and failure_target[0] != f"`{name}`":
            target_label, target_count, target_sessions = failure_target
            rule = (
                f"When `{name}` fails on {target_label}, stop after the second failure and re-read the file "
                "or error before changing approach."
            )
            target_evidence = (
                f" Most failures: {target_label} ({target_count}× across "
                f"{target_sessions} session{'s' if target_sessions != 1 else ''})."
            )
        else:
            rule = (
                f"When `{name}` fails in this repository, stop after the second failure and use a "
                "different approach or tool."
            )
            target_evidence = ""
        findings.append(
            PolicyFinding(
                key="failing_tool",
                category="Tools",
                title=f"Avoid retrying {name}",
                rule=rule,
                evidence=f"`{name}` failed {errors} of {calls} calls ({errors / calls:.0%}).{target_evidence}",
                priority=18,
                sessions=_sessions_with_tool(details, name),
            )
        )

    failing_subagent = _failing_capability(
        (call.subagent_type for detail in details for call in detail.tool_calls if call.subagent_type),
        (
            call.subagent_type
            for detail in details
            for call in detail.tool_calls
            if call.subagent_type and call.is_error
        ),
        minimum_calls=2,
        minimum_error_rate=0.3,
    )
    if failing_subagent is not None:
        name, calls, errors = failing_subagent
        findings.append(
            PolicyFinding(
                key="failing_subagent",
                category="Delegation",
                title=f"Do not delegate to {name}",
                rule=(
                    f"Until the failures are understood, do not delegate work in this repository to the "
                    f"`{name}` subagent; handle it directly or use a different subagent."
                ),
                evidence=f"The `{name}` subagent failed {errors} of {calls} calls ({errors / calls:.0%}).",
                priority=16,
                sessions=_sessions_with_subagent(details, name),
            )
        )

    ranked = sorted(
        findings,
        key=lambda finding: (-finding.priority, -finding.estimated_waste_usd, finding.title),
    )[:MAX_FINDINGS]
    return PolicyReport(
        project_path=project_path,
        session_count=len(details),
        total_cost_usd=total_cost,
        findings=tuple(ranked),
    )


def render_policy_block(report: PolicyReport) -> str:
    """Render only the concise rules that belong in an agent instruction file."""
    if not report.findings:
        return ""
    lines = [
        POLICY_START_MARKER,
        "## Agent policy for this repo",
        "",
        (
            f"Generated by codex-stats from {report.session_count} session"
            f"{'s' if report.session_count != 1 else ''}. Refresh with `codex-stats --policy --write`."
        ),
        "",
    ]
    categories: list[str] = []
    for finding in report.findings:
        if finding.category not in categories:
            categories.append(finding.category)
    for category in categories:
        lines.extend([f"### {category}", ""])
        for finding in report.findings:
            if finding.category == category:
                lines.append(f"- {finding.rule}")
                if finding.evidence:
                    lines.append(f"  - Evidence: {finding.evidence}")
        lines.append("")
    lines.append(POLICY_END_MARKER)
    return "\n".join(lines) + "\n"


def merge_policy_block(existing: str, block: str) -> str:
    """Replace the managed block while preserving every hand-written instruction."""
    start = existing.find(POLICY_START_MARKER)
    end = existing.find(POLICY_END_MARKER)
    if start >= 0 and end >= start:
        end += len(POLICY_END_MARKER)
        parts = [existing[:start].strip(), block.strip(), existing[end:].strip()]
        return "\n\n".join(part for part in parts if part) + "\n"
    if start >= 0 or end >= 0:
        raise ValueError("policy file contains an incomplete codex-stats policy block")
    if not existing.strip():
        return block.strip() + "\n"
    return existing.rstrip() + "\n\n" + block.strip() + "\n"


def policy_output_path(project_path: Path) -> Path:
    """The new file offered to the user; never an existing agent instruction file."""
    if not (project_path / "AGENTS.md").is_file() and (project_path / "CLAUDE.md").is_file():
        return project_path / "CLAUDE.codex-stats.md"
    return project_path / "AGENTS.codex-stats.md"


def policy_overwrite_targets(project_path: Path) -> list[Path]:
    existing = [project_path / name for name in POLICY_FILENAMES if (project_path / name).is_file()]
    return existing or [project_path / "AGENTS.md"]


def apply_policy(
    report: PolicyReport,
    *,
    write: bool = False,
    overwrite: bool = False,
    targets: list[Path] | None = None,
) -> list[PolicyPatch]:
    if not report.findings:
        return []
    block = render_policy_block(report)
    if targets is not None:
        selected = targets
    elif overwrite:
        selected = policy_overwrite_targets(report.project_path)
    else:
        selected = [policy_output_path(report.project_path)]
    prepared: list[PolicyPatch] = []
    for target in selected:
        existing = target.read_text(encoding="utf-8") if target.exists() else ""
        merged = merge_policy_block(existing, block)
        prepared.append(PolicyPatch(path=target, changed=merged != existing, content=merged))
    if write:
        for patch in prepared:
            if patch.changed:
                _atomic_write(patch.path, patch.content)
    return prepared


def format_policy_report(
    report: PolicyReport,
    patches: list[PolicyPatch],
    *,
    write: bool,
    overwrite: bool = False,
) -> str:
    lines = [
        f"Repo: {report.project_path}",
        f"Sessions: {report.session_count}",
        f"Estimated spend: {_money(report.total_cost_usd)}",
        "",
    ]
    if not report.findings:
        lines.append("Not enough repeated waste to generate a policy yet.")
        return "\n".join(lines) + "\n"
    lines.append("Findings:")
    for index, finding in enumerate(report.findings, start=1):
        lines.append(f"{index}. [{finding.category}] {finding.title}")
        lines.append(f"   {finding.evidence}")
    lines.extend(["", "Policy block:", "", render_policy_block(report).rstrip(), ""])
    if write:
        for patch in patches:
            state = "Updated" if patch.changed else "Unchanged"
            lines.append(f"{state}: {patch.path}")
    else:
        target_list = ", ".join(str(patch.path) for patch in patches)
        if overwrite:
            lines.append(
                f"Dry run: no files changed. Re-run with --overwrite to update {target_list}."
            )
        else:
            lines.append(
                f"Dry run: no files changed. Re-run with --write to generate {target_list}."
            )
    return "\n".join(lines) + "\n"


_VERIFICATION_NOISE = {
    "cd",
    "source",
    "ls",
    "pwd",
    "sed",
    "cat",
    "head",
    "tail",
    "wc",
    "git",
}


def _verification_commands(
    details: list[SessionDetails],
    limit: int = 3,
) -> list[tuple[str, int]]:
    counts: Counter[str] = Counter()
    for detail in details:
        for call in detail.tool_calls:
            if not call.is_verification or call.is_error or not call.verb:
                continue
            verb = call.verb.strip()
            if verb and verb.lower() not in _VERIFICATION_NOISE:
                counts[verb] += 1
    return counts.most_common(limit)


def _operation_label(call: ToolCall, project_path: Path) -> str:
    if call.file_path:
        if call.is_file_edit:
            action = "edit"
        elif call.is_file_read:
            action = "read"
        else:
            action = call.verb or call.name
        return f"{action} `{_display_path(call.file_path, project_path)}`"
    if call.verb:
        return f"`{call.verb}` command"
    return f"`{call.name}`"


def _operation_location(call: ToolCall, project_path: Path) -> str:
    if call.file_path:
        return f"`{_display_path(call.file_path, project_path)}`"
    if call.verb:
        return f"`{call.verb}`"
    return f"`{call.name}`"


def _retry_targets(
    details: list[SessionDetails],
    project_path: Path,
    limit: int = 3,
) -> list[tuple[str, int, int]]:
    counts: Counter[str] = Counter()
    sessions: defaultdict[str, set[str]] = defaultdict(set)
    for detail in details:
        calls = detail.tool_calls
        for index, call in enumerate(calls):
            if not call.is_error:
                continue
            for later in calls[index + 1 : index + 4]:
                if later.fingerprint != call.fingerprint:
                    continue
                label = _operation_label(call, project_path)
                counts[label] += 1
                sessions[label].add(detail.session.session_id)
                break
    return _rank_targets(counts, sessions, limit)


def _read_targets(
    details: list[SessionDetails],
    project_path: Path,
    *,
    after_compaction: bool,
    limit: int = 3,
) -> list[tuple[str, int, int]]:
    counts: Counter[str] = Counter()
    sessions: defaultdict[str, set[str]] = defaultdict(set)
    for detail in details:
        paths = _reread_paths(detail) if after_compaction else _duplicate_read_paths(detail)
        for path in paths:
            label = f"`{_display_path(path, project_path)}`"
            counts[label] += 1
            sessions[label].add(detail.session.session_id)
    return _rank_targets(counts, sessions, limit)


def _top_read_targets(
    details: list[SessionDetails],
    project_path: Path,
    limit: int = 3,
) -> list[tuple[str, int, int]]:
    counts: Counter[str] = Counter()
    sessions: defaultdict[str, set[str]] = defaultdict(set)
    for detail in details:
        for call in detail.tool_calls:
            if not call.is_file_read or not call.file_path:
                continue
            label = f"`{_display_path(call.file_path, project_path)}`"
            counts[label] += 1
            sessions[label].add(detail.session.session_id)
    return _rank_targets(counts, sessions, limit)


def _top_failure_targets(
    details: list[SessionDetails],
    project_path: Path,
    limit: int = 3,
) -> list[tuple[str, int, int]]:
    counts: Counter[str] = Counter()
    sessions: defaultdict[str, set[str]] = defaultdict(set)
    for detail in details:
        for call in detail.tool_calls:
            if not call.is_error:
                continue
            label = _operation_label(call, project_path)
            counts[label] += 1
            sessions[label].add(detail.session.session_id)
    return _rank_targets(counts, sessions, limit)


def _top_failure_target(
    details: list[SessionDetails],
    name: str,
    project_path: Path,
) -> tuple[str, int, int] | None:
    counts: Counter[str] = Counter()
    sessions: defaultdict[str, set[str]] = defaultdict(set)
    for detail in details:
        for call in detail.tool_calls:
            if call.name != name or not call.is_error:
                continue
            label = _operation_location(call, project_path)
            counts[label] += 1
            sessions[label].add(detail.session.session_id)
    ranked = _rank_targets(counts, sessions, 1)
    return ranked[0] if ranked else None


def _rank_targets(
    counts: Counter[str],
    sessions: defaultdict[str, set[str]],
    limit: int,
) -> list[tuple[str, int, int]]:
    ranked = [
        (label, count, len(sessions[label]))
        for label, count in counts.items()
    ]
    ranked.sort(key=lambda item: (-item[1], -item[2], item[0]))
    return ranked[:limit]


def _reread_paths(detail: SessionDetails) -> list[str]:
    compaction_at = {event.after_call for event in detail.compaction_events}
    compacted = False
    read_before: set[str] = set()
    paths: list[str] = []
    for index, call in enumerate(detail.tool_calls):
        if index in compaction_at:
            compacted = True
        path = call.file_path
        if path and call.is_file_edit:
            read_before.discard(path)
        elif path and call.is_file_read:
            if compacted and path in read_before:
                paths.append(path)
                read_before.discard(path)
            else:
                read_before.add(path)
    return paths


def _duplicate_read_paths(detail: SessionDetails) -> list[str]:
    read_paths: set[str] = set()
    paths: list[str] = []
    for call in detail.tool_calls:
        path = call.file_path
        if not path:
            continue
        if call.is_file_edit:
            read_paths.discard(path)
        elif call.is_file_read:
            if path in read_paths:
                paths.append(path)
            read_paths.add(path)
    return paths


def _target_text(targets: list[tuple[str, int, int]], *, with_counts: bool = True) -> str:
    parts = [
        f"{label} ({count}×)" if with_counts else label
        for label, count, _ in targets
    ]
    return _join_items(parts)


def _join_items(items: list[str]) -> str:
    if not items:
        return ""
    if len(items) == 1:
        return items[0]
    if len(items) == 2:
        return f"{items[0]} and {items[1]}"
    return f"{', '.join(items[:-1])}, and {items[-1]}"


def _retry_failure_count(calls: tuple[ToolCall, ...]) -> int:
    count = 0
    for index, call in enumerate(calls):
        if not call.is_error:
            continue
        for later in calls[index + 1 : index + 4]:
            if later.fingerprint == call.fingerprint:
                count += 1
                break
    return count


_ZERO_WASTE = WasteEntry(bucket="", label="", cost_usd=0.0, amount=0, detail="")


def _waste_entry(waste: WasteSummary, bucket: str) -> WasteEntry:
    return next((entry for entry in waste.entries if entry.bucket == bucket), _ZERO_WASTE)


def _failing_capability(
    calls: Iterable[str],
    errors: Iterable[str],
    *,
    minimum_calls: int,
    minimum_error_rate: float,
) -> tuple[str, int, int] | None:
    call_counts = Counter(calls)
    error_counts = Counter(errors)
    candidates = [
        (name, count, error_counts[name])
        for name, count in call_counts.items()
        if count >= minimum_calls and error_counts[name] / count >= minimum_error_rate
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda item: (item[2] / item[1], item[2], item[1], item[0]))


def _sessions_with_tool(details: list[SessionDetails], name: str) -> int:
    return sum(1 for detail in details if any(call.name == name for call in detail.tool_calls))


def _sessions_with_subagent(details: list[SessionDetails], name: str) -> int:
    return sum(1 for detail in details if any(call.subagent_type == name for call in detail.tool_calls))


def _display_path(path: str, project_path: Path) -> str:
    candidate = Path(path)
    if not candidate.is_absolute():
        return candidate.as_posix()
    try:
        return candidate.resolve().relative_to(project_path.resolve()).as_posix()
    except (OSError, ValueError):
        return path


def _money(value: float) -> str:
    return f"${value:,.2f}"


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.codex-stats.tmp")
    temporary.write_text(content, encoding="utf-8")
    temporary.replace(path)
