"""State transitions for task elapsed-time accounting.

The module owns the persisted timing document and every operation that changes
it. Callers supply the server timestamp used by their database transaction;
the module first adds the elapsed interval to the previous phase, then applies
the requested state change.

Usage examples:
    state = new_timing_state("2026-11-24T00:00:00.000Z")
    execution_index = allocate_execution(
        state,
        job_id="jb_example",
        launch_id="f6fd7b7d-5c2c-4c33-8c06-fd2d20c3fd83",
        at="2026-11-24T00:00:01.000Z",
    )
    start_tool(
        state,
        job_id="jb_example",
        execution_index=execution_index,
        subagent=None,
        tool_call_id="call_1",
        at="2026-11-24T00:00:02.000Z",
    )
"""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

TimingPhase = Literal["agent", "tool", "human"]
TimingQuality = Literal["complete", "incomplete", "interrupted"]

_QUALITY_RANK: dict[TimingQuality, int] = {
    "complete": 0,
    "incomplete": 1,
    "interrupted": 2,
}


def new_timing_state(started_at: str) -> dict[str, Any]:
    """Create the version 1 timing state at a task's persisted start time."""
    _parse_timestamp(started_at)
    return {
        "version": 1,
        "started_at": started_at,
        "cursor_at": started_at,
        "agent_ms": 0,
        "tool_ms": 0,
        "human_ms": 0,
        "quality": "complete",
        "reason": None,
        "instances": {},
        "declared_waits": [],
        "detached_waits": [],
        "current_phase": "agent",
    }


def load_timing_state(value: str | None, *, started_at: str) -> dict[str, Any]:
    """Load a persisted state, or create one when timing has not started."""
    if value is None:
        return new_timing_state(started_at)
    try:
        state = json.loads(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("timing_state_json must contain valid JSON") from exc
    _validate_state(state)
    return copy.deepcopy(state)


def dump_timing_state(state: dict[str, Any]) -> str:
    """Validate and serialize a timing state for a database write."""
    _validate_state(state)
    return json.dumps(state, ensure_ascii=False, separators=(",", ":"))


def allocate_execution(
    state: dict[str, Any],
    *,
    job_id: str,
    launch_id: str,
    at: str,
) -> int:
    """Return a stable per-job execution index for one successful launch.

    A repeated write with the same launch identifier returns the existing
    index. A different launch identifier receives one greater than the largest
    index already stored for that job.
    """
    if not job_id or ":" in job_id:
        raise ValueError("job_id must be a non-empty string without ':'")
    if not launch_id:
        raise ValueError("launch_id must be a non-empty string")
    _advance(state, at)
    highest = 0
    for key, instance in state["instances"].items():
        existing_job_id, execution_index = _split_instance_key(key)
        if existing_job_id != job_id:
            continue
        highest = max(highest, execution_index)
        if instance["launch_id"] == launch_id:
            return execution_index
    execution_index = highest + 1
    state["instances"][_instance_key(job_id, execution_index)] = {
        "launch_id": launch_id,
        "baton_instance": None,
        "active": True,
        "tools": [],
        "waits": [],
    }
    _refresh_phase(state)
    return execution_index


def attach_baton_instance(
    state: dict[str, Any],
    *,
    job_id: str,
    execution_index: int,
    baton_instance: str,
    at: str,
) -> None:
    """Bind a baton instance once; reconnects may repeat the same binding."""
    if not baton_instance:
        raise ValueError("baton_instance must be a non-empty string")
    _advance(state, at)
    instance = _instance(state, job_id, execution_index)
    existing = instance["baton_instance"]
    if existing is not None and existing != baton_instance:
        _degrade(state, "incomplete", "connection_gap")
        return
    instance["baton_instance"] = baton_instance


def start_tool(
    state: dict[str, Any],
    *,
    job_id: str,
    execution_index: int,
    subagent: str | None,
    tool_call_id: str,
    at: str,
) -> None:
    """Mark a tool call in progress for an active execution."""
    if not tool_call_id:
        raise ValueError("tool_call_id must be a non-empty string")
    _advance(state, at)
    instance = _active_instance(state, job_id, execution_index)
    key = _tool_key(subagent, tool_call_id)
    if key not in instance["tools"]:
        instance["tools"].append(key)
    _refresh_phase(state)


def finish_tool(
    state: dict[str, Any],
    *,
    job_id: str,
    execution_index: int,
    subagent: str | None,
    tool_call_id: str,
    at: str,
) -> None:
    """Close a tool call, marking a missing start as incomplete timing."""
    _advance(state, at)
    instance = _instance(state, job_id, execution_index)
    key = _tool_key(subagent, tool_call_id)
    if key not in instance["tools"]:
        _degrade(state, "incomplete", "missing_boundary")
    else:
        instance["tools"].remove(key)
    _refresh_phase(state)


def start_instance_wait(
    state: dict[str, Any],
    *,
    job_id: str,
    execution_index: int,
    request_id: str,
    at: str,
) -> None:
    """Mark a blocking human request owned by an active execution."""
    if not request_id:
        raise ValueError("request_id must be a non-empty string")
    _advance(state, at)
    instance = _active_instance(state, job_id, execution_index)
    if request_id not in instance["waits"]:
        instance["waits"].append(request_id)
    _refresh_phase(state)


def finish_instance_wait(
    state: dict[str, Any],
    *,
    job_id: str,
    execution_index: int,
    request_id: str,
    at: str,
) -> None:
    """Close an execution-owned human request."""
    _advance(state, at)
    instance = _instance(state, job_id, execution_index)
    if request_id not in instance["waits"]:
        _degrade(state, "incomplete", "missing_boundary")
    else:
        instance["waits"].remove(request_id)
    _refresh_phase(state)


def start_declared_wait(state: dict[str, Any], *, job_id: str, request_id: str, at: str) -> None:
    """Start a human wait that has no agent execution."""
    _change_task_wait(state, "declared_waits", job_id, request_id, at, add=True)


def finish_declared_wait(state: dict[str, Any], *, job_id: str, request_id: str, at: str) -> None:
    """Finish a human wait that has no agent execution."""
    _change_task_wait(state, "declared_waits", job_id, request_id, at, add=False)


def finish_detached_wait(state: dict[str, Any], *, job_id: str, request_id: str, at: str) -> None:
    """Finish a human wait retained after its execution stopped."""
    _change_task_wait(state, "detached_waits", job_id, request_id, at, add=False)


def deactivate_execution(
    state: dict[str, Any], *, job_id: str, execution_index: int, at: str
) -> None:
    """Stop an execution and retain its unresolved human waits at task level."""
    _advance(state, at)
    instance = _instance(state, job_id, execution_index)
    if not instance["active"]:
        return
    for request_id in instance["waits"]:
        key = _wait_key(job_id, request_id)
        if key not in state["detached_waits"]:
            state["detached_waits"].append(key)
    instance["waits"] = []
    if instance["tools"]:
        instance["tools"] = []
        _degrade(state, "incomplete", "missing_boundary")
    instance["active"] = False
    _refresh_phase(state)


def mark_interrupted(state: dict[str, Any], *, resumed_at: str) -> None:
    """Record a process restart without charging the unobserved time gap."""
    resumed = _parse_timestamp(resumed_at)
    cursor = _parse_timestamp(state["cursor_at"])
    if resumed < cursor:
        _degrade(state, "interrupted", "clock_reversal")
        return
    state["cursor_at"] = resumed_at
    for key, instance in state["instances"].items():
        if not instance["active"]:
            continue
        job_id, _ = _split_instance_key(key)
        for request_id in instance["waits"]:
            wait_key = _wait_key(job_id, request_id)
            if wait_key not in state["detached_waits"]:
                state["detached_waits"].append(wait_key)
        instance["active"] = False
        instance["tools"] = []
        instance["waits"] = []
    _degrade(state, "interrupted", "process_restart")
    _refresh_phase(state)


def finish_timing(state: dict[str, Any], *, finished_at: str) -> dict[str, Any]:
    """Create the final timing summary at a task terminal state."""
    _advance(state, finished_at)
    started = _parse_timestamp(state["started_at"])
    finished = _parse_timestamp(finished_at)
    wall_ms = max(0, _milliseconds(finished - started))
    total = state["agent_ms"] + state["tool_ms"] + state["human_ms"]
    if state["quality"] == "complete" and total != wall_ms:
        _degrade(state, "incomplete", "missing_boundary")
    complete = state["quality"] == "complete"
    return {
        "version": 1,
        "status": state["quality"],
        "reason": state["reason"],
        "started_at": state["started_at"],
        "finished_at": finished_at,
        "wall_ms": wall_ms,
        "agent_ms": state["agent_ms"] if complete else None,
        "tool_ms": state["tool_ms"] if complete else None,
        "human_ms": state["human_ms"] if complete else None,
    }


def finish_missing_timing(*, started_at: str | None, finished_at: str) -> dict[str, Any]:
    """Create an incomplete summary when no live timing state was saved."""
    effective_start = started_at or finished_at
    started = _parse_timestamp(effective_start)
    finished = _parse_timestamp(finished_at)
    return {
        "version": 1,
        "status": "incomplete",
        "reason": "missing_boundary",
        "started_at": effective_start,
        "finished_at": finished_at,
        "wall_ms": max(0, _milliseconds(finished - started)),
        "agent_ms": None,
        "tool_ms": None,
        "human_ms": None,
    }


def _change_task_wait(
    state: dict[str, Any],
    collection: str,
    job_id: str,
    request_id: str,
    at: str,
    *,
    add: bool,
) -> None:
    if not job_id or not request_id:
        raise ValueError("job_id and request_id must be non-empty strings")
    _advance(state, at)
    key = _wait_key(job_id, request_id)
    waits = state[collection]
    if add:
        if key not in waits:
            waits.append(key)
    elif key not in waits:
        _degrade(state, "incomplete", "missing_boundary")
    else:
        waits.remove(key)
    _refresh_phase(state)


def _advance(state: dict[str, Any], at: str) -> None:
    _validate_state(state)
    current = _parse_timestamp(at)
    cursor = _parse_timestamp(state["cursor_at"])
    if current < cursor:
        _degrade(state, "incomplete", "clock_reversal")
        return
    elapsed_ms = _milliseconds(current - cursor)
    state[f"{state['current_phase']}_ms"] += elapsed_ms
    state["cursor_at"] = at


def _refresh_phase(state: dict[str, Any]) -> None:
    phases = [_instance_phase(item) for item in state["instances"].values() if item["active"]]
    if "agent" in phases:
        state["current_phase"] = "agent"
    elif "tool" in phases:
        state["current_phase"] = "tool"
    elif "human" in phases or state["declared_waits"] or state["detached_waits"]:
        state["current_phase"] = "human"
    else:
        state["current_phase"] = "agent"


def _instance_phase(instance: dict[str, Any]) -> TimingPhase:
    if instance["waits"]:
        return "human"
    if instance["tools"]:
        return "tool"
    return "agent"


def _instance(state: dict[str, Any], job_id: str, execution_index: int) -> dict[str, Any]:
    key = _instance_key(job_id, execution_index)
    try:
        return state["instances"][key]
    except KeyError as exc:
        raise ValueError(f"timing instance {key!r} does not exist") from exc


def _active_instance(state: dict[str, Any], job_id: str, execution_index: int) -> dict[str, Any]:
    instance = _instance(state, job_id, execution_index)
    if not instance["active"]:
        raise ValueError("an inactive timing instance cannot accept new activity")
    return instance


def _instance_key(job_id: str, execution_index: int) -> str:
    if not isinstance(execution_index, int) or isinstance(execution_index, bool):
        raise ValueError("execution_index must be a positive integer")
    if execution_index < 1:
        raise ValueError("execution_index must be a positive integer")
    return f"{job_id}:{execution_index}"


def _split_instance_key(key: str) -> tuple[str, int]:
    try:
        job_id, raw_index = key.rsplit(":", 1)
        execution_index = int(raw_index)
    except (AttributeError, ValueError) as exc:
        raise ValueError("timing instance keys must end with a positive integer") from exc
    if not job_id or execution_index < 1:
        raise ValueError("timing instance keys must contain a job id and positive index")
    return job_id, execution_index


def _tool_key(subagent: str | None, tool_call_id: str) -> str:
    return json.dumps([subagent, tool_call_id], ensure_ascii=False, separators=(",", ":"))


def _wait_key(job_id: str, request_id: str) -> str:
    return json.dumps([job_id, request_id], ensure_ascii=False, separators=(",", ":"))


def _degrade(state: dict[str, Any], quality: TimingQuality, reason: str) -> None:
    current = state["quality"]
    if _QUALITY_RANK[quality] > _QUALITY_RANK[current]:
        state["quality"] = quality
        state["reason"] = reason
    elif _QUALITY_RANK[quality] == _QUALITY_RANK[current] and state["reason"] is None:
        state["reason"] = reason


def _validate_state(state: Any) -> None:
    if not isinstance(state, dict) or state.get("version") != 1:
        raise ValueError("timing state must be a version 1 object")
    for key in ("started_at", "cursor_at"):
        if not isinstance(state.get(key), str):
            raise ValueError(f"timing state {key} must be a timestamp string")
        _parse_timestamp(state[key])
    for key in ("agent_ms", "tool_ms", "human_ms"):
        value = state.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise ValueError(f"timing state {key} must be a nonnegative integer")
    quality = state.get("quality")
    if quality not in _QUALITY_RANK:
        raise ValueError("timing state quality is invalid")
    reason = state.get("reason")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("timing state reason must be a string or null")
    if state.get("current_phase") not in {"agent", "tool", "human"}:
        raise ValueError("timing state current_phase is invalid")
    instances = state.get("instances")
    if not isinstance(instances, dict):
        raise ValueError("timing state instances must be an object")
    for key, instance in instances.items():
        _split_instance_key(key)
        if not isinstance(instance, dict):
            raise ValueError("timing instances must be objects")
        if not isinstance(instance.get("launch_id"), str) or not instance["launch_id"]:
            raise ValueError("timing instance launch_id must be a non-empty string")
        baton_instance = instance.get("baton_instance")
        if baton_instance is not None and not isinstance(baton_instance, str):
            raise ValueError("timing instance baton_instance must be a string or null")
        if not isinstance(instance.get("active"), bool):
            raise ValueError("timing instance active must be a boolean")
        for collection in ("tools", "waits"):
            values = instance.get(collection)
            if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
                raise ValueError(f"timing instance {collection} must be a string list")
            if len(values) != len(set(values)):
                raise ValueError(f"timing instance {collection} cannot contain duplicates")
    for collection in ("declared_waits", "detached_waits"):
        values = state.get(collection)
        if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
            raise ValueError(f"timing state {collection} must be a string list")
        if len(values) != len(set(values)):
            raise ValueError(f"timing state {collection} cannot contain duplicates")


def _parse_timestamp(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("timing timestamps must use RFC3339 format") from exc
    if parsed.tzinfo is None:
        raise ValueError("timing timestamps must include a UTC offset")
    return parsed.astimezone(UTC)


def _milliseconds(delta: timedelta) -> int:
    return delta.days * 86_400_000 + delta.seconds * 1_000 + delta.microseconds // 1_000
