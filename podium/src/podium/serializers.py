"""Row serialization (DB rows -> API/push frame shapes; pure functions shared by the internal and api layers).

A separate module: internal/baton_ws (message / turn push frames) and the api
layer (history endpoints) need the same set of row serializations, avoiding an
internal -> api cross-layer dependency.
"""

from __future__ import annotations

import json
from typing import Any

from podium.conductor.human_request import waiting_request_view


def _steps_total_from_template(template_json: Any) -> int | None:
    """Derive the total step count from the template snapshot (the m reading); None when the snapshot is missing or malformed.

    The reading (api.md §4.2b): m = the total number of steps in the template
    snapshot (including steps not executed; human steps count as well); a
    template revision does not affect historical turns (the snapshot reading).
    """
    if not template_json or not isinstance(template_json, str):
        return None
    try:
        template = json.loads(template_json)
    except (json.JSONDecodeError, TypeError):
        return None
    steps = template.get("steps") if isinstance(template, dict) else None
    # Empty steps is treated as a malformed snapshot, uniformly falling back to 1 (consistent with the simple-turn / bad-snapshot reading)
    return len(steps) if isinstance(steps, dict) and steps else None


def turn_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """Turn row -> the API shape (§8.3: all business fields; JSON columns parsed into objects).

    prompt_json is not returned (the prompt content is read as the user
    message via the messages endpoint, avoiding repeating a large block in
    the detail); template_json is not returned (the template snapshot at
    publish time is only the reproduction basis; the template body is read
    via /api/templates); response_text is presented as "response" (C3: the
    terminal reply, null for failed / interrupted terminal states).
    Added steps_total: an orchestration turn = the total number of steps in
    the template snapshot; a simple turn is always 1 (derived from the
    snapshot at serialization time, no database column, see api.md §4.2b).
    """
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("prompt_json", "template_json"):
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "open_tool_calls_json":
            result["open_tool_calls"] = json.loads(value) if value else None
        elif key == "response_text":
            result["response"] = value
        else:
            result[key] = value
    steps_total = _steps_total_from_template(row.get("template_json"))
    result["steps_total"] = steps_total if steps_total is not None else 1
    return result


def job_to_api(row: dict[str, Any], *, include_prompt_history: bool = False) -> dict[str, Any]:
    """Job row -> the API / WS job frame shape (§8.3 jobs endpoint; JSON columns parsed into objects).

    prompt_history is not returned by default (large; list frames and WS job
    frames do not include it). Only an explicit ?include=prompt_history
    (supported by the job detail endpoint only) attaches it:
    prompt_history_json parsed as a string array (one format-repair rerun =
    one correction hint); [] when it is NULL in the database (never corrected).
    """
    result: dict[str, Any] = {}
    for key, value in row.items():
        if key in ("prompt_json", "prompt_history_json"):
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "output_json":
            result["output"] = json.loads(value) if value else None
        elif key == "waiting_request_json":
            # The original text of a waiting human request: stored as JSON text in the database, exposed as an object
            result["waiting_request"] = waiting_request_to_api(value)
        else:
            result[key] = value
    if include_prompt_history:
        raw = row.get("prompt_history_json")
        result["prompt_history"] = json.loads(raw) if raw else []
    return result


def waiting_request_to_api(value: Any) -> dict[str, Any] | None:
    """The original text of a waiting human request (the JSON text in the database -> the external object).

    Only the four fields kind / title / description / options are exposed
    externally (the client renders the question UI from them); the internal
    request_id is not exposed.
    """
    if not value:
        return None
    try:
        payload = json.loads(value) if isinstance(value, str) else value
    except (json.JSONDecodeError, TypeError):
        return None
    return waiting_request_view(payload)


def artifact_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """Artifact row -> the API shape (format_json parsed into the format object)."""
    return {
        "turn_id": row["turn_id"],
        "session_id": row["session_id"],
        "name": row["name"],
        "job_id": row["job_id"],
        "formatted": bool(row["formatted"]),
        "format": json.loads(row["format_json"]) if row["format_json"] else None,
        "update_mode": row["update_mode"],
        "content": row["content"],
        "created_at": row["created_at"],
    }


def job_transition_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """job_transitions row -> the API shape (detail_json parsed into the detail object).

    matched is the index of the first hit rule (null when there is no hit);
    detail is the evaluation detail (job_status + per-rule eligible / matched
    records, the landing reading of the engine).
    """
    return {
        "id": row["id"],
        "from_job_id": row["from_job_id"],
        "step_id": row["step_id"],
        "matched": row["matched"],
        "detail": json.loads(row["detail_json"]) if row["detail_json"] else None,
        "next_step_id": row["next_step_id"],
        "created_at": row["created_at"],
    }


def message_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """Message row -> the API shape (§7.2: content structured blocks + text concatenated text)."""
    return {
        "id": row["id"],
        "turn_id": row["turn_id"],
        "session_id": row["session_id"],
        "message_id": row["message_id"],
        "role": row["role"],
        "subagent": row["subagent"],
        "origin": row["origin"],
        "content": json.loads(row["content_json"]),
        "text": row["content_text"],
        "synthetic_message_id": bool(row["synthetic_message_id"]),
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }


def queued_task_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """Queued-task row -> the API shape (§4.9 item; the prompt returns the user's original input blocks in full).

    prompt_json is parsed as the block array (the data source for the
    frontend to refill the input box); the template only exposes the snapshot
    identity conductor_template = {name, version} (the template body is not
    exposed, same reading as the turn detail), null for simple tasks.
    """
    return {
        "queue_id": row["queue_id"],
        "session_id": row["session_id"],
        "created_at": row["created_at"],
        "provider": row["provider"],
        "agent": row["agent"],
        "thought_level": row["thought_level"],
        "model": row["model"],
        "workdir": row["workdir"],
        "prompt": json.loads(row["prompt_json"]),
        "conductor_template": (
            {"name": row["template_name"], "version": row["template_version"]}
            if row["template_name"] is not None
            else None
        ),
    }


def tool_call_to_api(row: dict[str, Any], *, include_raw: bool) -> dict[str, Any]:
    """Tool call row -> the API shape (raw is not returned by default; only an explicit ?include=raw includes it, §8.1)."""
    result = {
        "turn_id": row["turn_id"],
        "tool_call_id": row["tool_call_id"],
        "session_id": row["session_id"],
        "subagent": row["subagent"],
        "title": row["title"],
        "name": row["name"],
        "kind": row["kind"],
        "action": row["action"],
        "targets": json.loads(row["targets_json"]) if row["targets_json"] else None,
        "status": row["status"],
        "background": bool(row["background"]),
        "content": json.loads(row["content_json"]) if row["content_json"] else None,
        "locations": json.loads(row["locations_json"]) if row["locations_json"] else None,
        "started_at": row["started_at"],
        "ended_at": row["ended_at"],
    }
    if include_raw:
        result["raw"] = json.loads(row["raw_json"]) if row["raw_json"] else None
    return result
