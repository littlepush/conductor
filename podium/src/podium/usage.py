"""Canonical usage writes and aggregation for Podium jobs and turns."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_INCONSISTENT,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    UsageValidationError,
    build_usage_v2,
    validate_usage_v2,
)

UNKNOWN_PROVIDER = "unknown"


@dataclass(frozen=True)
class UsageAggregation:
    """Canonical usage for one turn and its actual providers."""

    total: dict[str, Any]
    by_provider: tuple[dict[str, Any], ...]


def prepare_reported_usage(reported: object) -> dict[str, Any]:
    """Validate one provider report and return a value safe to persist.

    Invalid reports do not change the task result. They are saved as
    unavailable usage so later statistics can report the missing coverage.

    Example::

        prepare_reported_usage(
            build_usage_v2(
                {key: 0 for key in TOKEN_KEYS},
                status="complete",
                error=None,
            )
        )
    """

    if reported is None:
        return build_usage_v2(
            None,
            status=USAGE_STATUS_UNAVAILABLE,
            error=USAGE_ERROR_MISSING,
        )
    if not isinstance(reported, Mapping):
        return build_usage_v2(
            None,
            status=USAGE_STATUS_UNAVAILABLE,
            error=USAGE_ERROR_INCONSISTENT,
        )
    try:
        validate_usage_v2(reported)
    except UsageValidationError:
        return build_usage_v2(
            None,
            status=USAGE_STATUS_UNAVAILABLE,
            error=USAGE_ERROR_INCONSISTENT,
        )
    return dict(reported)


def merge_usage(*usages: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Merge canonical usage without adding schema and status fields.

    Token categories and numeric cost accumulate. ``used`` and ``size`` keep
    the latest reported value because they describe current context state.

    Example::

        merge_usage(first_round, second_round)
    """

    values = [dict(usage) for usage in usages if usage is not None]
    if not values:
        return None

    tokens: dict[str, int] = {}
    metadata: dict[str, Any] = {}
    cost: int | float | None = None
    all_complete = True
    error: str | None = None
    for usage in values:
        status = usage.get("usage_status")
        if status != USAGE_STATUS_COMPLETE:
            all_complete = False
            if error is None and isinstance(usage.get("usage_error"), str):
                error = usage["usage_error"]
        for key in TOKEN_KEYS:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                tokens[key] = tokens.get(key, 0) + value
        for key in ("used", "size"):
            if usage.get(key) is not None:
                metadata[key] = usage[key]
        value = usage.get("cost")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cost = value if cost is None else cost + value

    if cost is not None:
        metadata["cost"] = cost
    if all_complete:
        status = USAGE_STATUS_COMPLETE
        error = None
    elif tokens:
        status = USAGE_STATUS_PARTIAL
        error = error or USAGE_ERROR_MISSING
    else:
        status = USAGE_STATUS_UNAVAILABLE
        error = error or USAGE_ERROR_MISSING
    return build_usage_v2(tokens or None, status=status, error=error, metadata=metadata)


def aggregate_job_usage(job_rows: Sequence[Mapping[str, Any]]) -> UsageAggregation:
    """Aggregate each model execution once for a turn and for each provider.

    Formatter jobs execute a model and are included. Human steps, built-in
    steps, and sub-template container jobs do not execute a model and are
    excluded. Repeated rows with the same job ID use the last row.

    Example::

        aggregate_job_usage(
            [{"job_id": "job-1", "kind": "step", "step_type": "agent",
              "provider": "codex", "usage_json": json.dumps(usage)}]
        )
    """

    billable_rows = _latest_billable_rows(job_rows)
    if not billable_rows:
        return UsageAggregation(total=_complete_zero_usage(), by_provider=())

    total_parts: list[dict[str, Any]] = []
    provider_parts: dict[str, list[dict[str, Any]]] = {}
    for row in billable_rows:
        usage = _usage_from_row(row)
        total_parts.append(usage)
        provider = _provider_name(row.get("provider"))
        provider_parts.setdefault(provider, []).append(usage)

    total = _merge_saved_usage(total_parts)
    if total is None:
        total = _complete_zero_usage()
    by_provider = tuple(
        {
            "provider": provider,
            "usage": _merge_saved_usage(parts) or _complete_zero_usage(),
        }
        for provider, parts in provider_parts.items()
    )
    return UsageAggregation(total=total, by_provider=by_provider)


def summarize_saved_provider_usage(
    job_rows: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Sum saved job token fields by provider without creating usage objects.

    This function is for statistics reads. Usage validation and quality
    assignment already happened before each job value was saved. A missing
    report contributes no provider tokens here; the task-level saved usage
    records that missing coverage.

    Example::

        summarize_saved_provider_usage(
            [{"job_id": "job-1", "kind": "step", "step_type": "agent",
              "provider": "codex", "usage_json": json.dumps(usage)}]
        )
    """

    provider_tokens: dict[str, dict[str, int]] = {}
    for row in _latest_billable_rows(job_rows):
        raw = row.get("usage_json")
        if not raw:
            continue
        usage = json.loads(raw)
        provider = _provider_name(row.get("provider"))
        totals = provider_tokens.setdefault(provider, {key: 0 for key in TOKEN_KEYS})
        for key in TOKEN_KEYS:
            totals[key] += usage.get(key, 0)
    return tuple(
        {"provider": provider, "usage": tokens} for provider, tokens in provider_tokens.items()
    )


def usage_json(usage: Mapping[str, Any]) -> str:
    """Serialize canonical usage for a database JSON column."""

    return json.dumps(dict(usage), ensure_ascii=False)


def _latest_billable_rows(
    job_rows: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    rows_by_id: dict[str, Mapping[str, Any]] = {}
    rows_without_id: list[Mapping[str, Any]] = []
    for row in job_rows:
        if not _job_reports_usage(row):
            continue
        job_id = row.get("job_id")
        if isinstance(job_id, str) and job_id:
            rows_by_id[job_id] = row
        else:
            rows_without_id.append(row)
    return [*rows_by_id.values(), *rows_without_id]


def _job_reports_usage(row: Mapping[str, Any]) -> bool:
    if row.get("kind") == "formatter":
        return True
    if row.get("kind") != "step":
        return False
    return row.get("step_type") in (None, "agent")


def _usage_from_row(row: Mapping[str, Any]) -> dict[str, Any]:
    raw = row.get("usage_json")
    if not isinstance(raw, str) or not raw:
        return prepare_reported_usage(None)
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return dict(value) if isinstance(value, Mapping) else {}


def _merge_saved_usage(usages: Sequence[Mapping[str, Any]]) -> dict[str, Any] | None:
    if not usages:
        return None
    if all(usage.get("usage_schema_version") == 2 for usage in usages):
        return merge_usage(*usages)
    return _merge_unverified_usage(usages)


def _merge_unverified_usage(usages: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum saved legacy fields without assigning a v2 quality status."""

    result: dict[str, Any] = {}
    cost: int | float | None = None
    for usage in usages:
        for key in TOKEN_KEYS:
            value = usage.get(key)
            if isinstance(value, int) and not isinstance(value, bool):
                result[key] = result.get(key, 0) + value
        for key in ("used", "size"):
            if usage.get(key) is not None:
                result[key] = usage[key]
        value = usage.get("cost")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            cost = value if cost is None else cost + value
    if cost is not None:
        result["cost"] = cost
    return result


def _provider_name(value: object) -> str:
    if isinstance(value, str) and value:
        return value
    return UNKNOWN_PROVIDER


def _complete_zero_usage() -> dict[str, Any]:
    return build_usage_v2(
        {key: 0 for key in TOKEN_KEYS},
        status=USAGE_STATUS_COMPLETE,
        error=None,
    )
