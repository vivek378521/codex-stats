from __future__ import annotations

import re
import subprocess
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .config import PricingConfig
from .metrics import estimate_detail_cost
from .models import CommitSession, RecentCommit, SessionDetails

GIT_HISTORY_LIMIT = 500
DEFAULT_COMMIT_LIMIT = 8


@dataclass(frozen=True)
class GitCommit:
    hash: str
    short_hash: str
    committed_at: datetime
    subject: str


def github_repository(path: Path) -> str | None:
    """Only link ordinary GitHub origins. Never embed credentials or arbitrary remotes."""
    try:
        remote = subprocess.run(
            ["git", "config", "--get", "remote.origin.url"], cwd=path, text=True, capture_output=True, timeout=2
        ).stdout.strip().removesuffix("/").removesuffix(".git")
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return None
    match = re.fullmatch(r"(?:https://github[.]com/|git@github[.]com:)([A-Za-z0-9_-]+/[A-Za-z0-9_.-]+)", remote)
    return f"https://github.com/{match[1]}" if match and match[1].split("/")[1] not in (".", "..") else None


def collect_recent_commits(
    details: list[SessionDetails],
    *,
    project_path: Path,
    pricing: PricingConfig,
    limit: int = DEFAULT_COMMIT_LIMIT,
) -> list[RecentCommit]:
    if not details or limit <= 0:
        return []
    commits = _read_git_commits(project_path)
    if not commits:
        return []
    return summarize_commit_costs(commits, details, pricing=pricing, limit=limit)


def summarize_commit_costs(
    commits: list[GitCommit],
    details: list[SessionDetails],
    *,
    pricing: PricingConfig,
    limit: int = DEFAULT_COMMIT_LIMIT,
) -> list[RecentCommit]:
    if not commits or not details or limit <= 0:
        return []
    costs: defaultdict[str, float] = defaultdict(float)
    sessions: defaultdict[str, list[CommitSession]] = defaultdict(list)
    for detail in details:
        session_end = _session_end(detail)
        nearest = min(
            commits,
            key=lambda commit: abs((commit.committed_at - session_end).total_seconds()),
        )
        costs[nearest.hash] += estimate_detail_cost(detail, pricing)
        sessions[nearest.hash].append(_commit_session(detail, pricing))
    recent = sorted(commits, key=lambda commit: commit.committed_at, reverse=True)[:limit]
    return [
        RecentCommit(
            hash=commit.hash,
            short_hash=commit.short_hash,
            committed_at=commit.committed_at,
            subject=commit.subject,
            estimated_cost_usd=round(costs[commit.hash], 2),
            sessions=len(sessions[commit.hash]),
            session_details=tuple(
                sorted(
                    sessions[commit.hash],
                    key=lambda session: session.estimated_cost_usd,
                    reverse=True,
                )
            ),
        )
        for commit in recent
    ]


def _commit_session(detail: SessionDetails, pricing: PricingConfig) -> CommitSession:
    top_files = Counter(
        Path(edit.path).name or edit.path for edit in detail.file_edits
    ).most_common(3)
    top_tools = Counter(call.name for call in detail.tool_calls).most_common(3)
    return CommitSession(
        session_id=detail.session.session_id,
        started_at=detail.started_at or detail.session.created_at,
        model=detail.session.model,
        source=detail.session.source,
        estimated_cost_usd=round(estimate_detail_cost(detail, pricing), 2),
        total_tokens=detail.effective_total_tokens(),
        requests=detail.request_count,
        edit_count=len(detail.file_edits),
        file_count=len({Path(edit.path).name or edit.path for edit in detail.file_edits}),
        top_files=tuple(name for name, _ in top_files),
        top_tools=tuple(name for name, _ in top_tools),
        tool_calls=len(detail.tool_calls),
    )


def _read_git_commits(project_path: Path) -> list[GitCommit]:
    try:
        result = subprocess.run(
            [
                "git",
                "-C",
                str(project_path),
                "log",
                "--first-parent",
                f"-n{GIT_HISTORY_LIMIT}",
                "--format=%H%x1f%h%x1f%cI%x1f%s%x1e",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
    except OSError:
        return []
    if result.returncode != 0:
        return []
    commits: list[GitCommit] = []
    for record in result.stdout.split("\x1e"):
        record = record.strip("\n")
        if not record:
            continue
        parts = record.split("\x1f")
        if len(parts) < 4:
            continue
        try:
            committed_at = datetime.fromisoformat(parts[2])
        except ValueError:
            continue
        if committed_at.tzinfo is None:
            committed_at = committed_at.replace(tzinfo=UTC)
        commits.append(
            GitCommit(
                hash=parts[0],
                short_hash=parts[1],
                committed_at=committed_at.astimezone(UTC),
                subject=parts[3],
            )
        )
    return commits


def _session_end(detail: SessionDetails) -> datetime:
    ended = detail.session.updated_at or detail.started_at or detail.session.created_at
    if ended.tzinfo is None:
        return ended.replace(tzinfo=UTC)
    return ended.astimezone(UTC)
