"""Build an independent, pseudonymous snapshot before any HTML or exports are generated."""

from pathlib import Path

from .config import ModelRates, PricingConfig
from .models import (
    TOOL_CATEGORY_LABELS,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_ERROR,
    FileEdit,
    SessionDetails,
    SessionRecord,
    ToolCall,
)


def _tool(call: ToolCall, index: int) -> ToolCall:
    category = call.category if call.category in TOOL_CATEGORY_LABELS else "other"
    status = call.status if call.status in (TOOL_STATUS_COMPLETED, TOOL_STATUS_ERROR) else "unknown"
    return ToolCall(category, category, f"call-{index}", status, call.duration_ms)


def presentation_rows(
    details: list[SessionDetails], pricing: PricingConfig
) -> tuple[list[SessionDetails], PricingConfig]:
    projects: dict[str, int] = {}
    files: dict[tuple[int, str], int] = {}
    models: dict[tuple[str, str | None], str] = {}
    rates: dict[str, ModelRates] = {}
    ids = {(d.session.source, d.session.session_id): str(i) for i, d in enumerate(details, 1)}
    result = []
    for item in details:
        row = item.session
        project = projects.setdefault(row.project_key, len(projects) + 1)
        model = models.setdefault((row.source, row.model), f"Model {len(models) + 1}")
        rate, fallback = pricing.rates_for(row.source, row.model)
        if not fallback:
            rates[model] = rate
        edits = []
        for edit in item.file_edits:
            number = files.setdefault((project, edit.path), len(files) + 1)
            action = edit.action if edit.action in ("added", "updated", "deleted") else "other"
            edits.append(FileEdit(f"File-{number}", action, edit.insertions, edit.deletions))
        # Construct a new record to exclude future free-text fields by default.
        record = SessionRecord(
            session_id=ids[row.source, row.session_id],
            created_at=row.created_at,
            updated_at=row.updated_at,
            cwd=f"/Project-{project}",
            model=model,
            model_provider="",
            tokens_used=row.tokens_used,
            rollout_path=Path("/redacted"),
            git_branch=None,
            git_origin_url=None,
            source=row.source,
        )
        result.append(
            SessionDetails(
                session=record,
                request_count=item.request_count,
                input_tokens=item.input_tokens,
                cached_input_tokens=item.cached_input_tokens,
                output_tokens=item.output_tokens,
                reasoning_output_tokens=item.reasoning_output_tokens,
                started_at=item.started_at,
                total_tokens_from_rollout=item.total_tokens_from_rollout,
                token_accounting=item.token_accounting,
                cache_write_tokens=item.cache_write_tokens,
                recorded_cost_usd=item.recorded_cost_usd,
                file_edits=tuple(edits),
                parent_session_id=ids.get((row.source, item.parent_session_id or "")),
                tool_calls=tuple(_tool(call, i) for i, call in enumerate(item.tool_calls)),
            )
        )
    return result, PricingConfig(model_rates=rates, default_usd_per_1k_tokens=pricing.default_usd_per_1k_tokens)
