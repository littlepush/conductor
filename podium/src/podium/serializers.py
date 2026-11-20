"""Row serialization (DB rows -> API/push frame shapes; pure functions shared by the internal and api layers).

A separate module: internal/baton_ws (message / turn push frames) and the api
layer (history endpoints) need the same set of row serializations, avoiding an
internal -> api cross-layer dependency.
"""

from __future__ import annotations

import json
from typing import Any

from podium.conductor.human_request import waiting_request_view
from podium.conductor.renderer import build_prompt_display_copy, redact_display_text
from podium.deep_json import loads_deep
from podium.textutil import prompt_summary


def _steps_total_from_template(template_json: Any) -> int | None:
    """Derive the total step count from the template snapshot (the m reading); None when the snapshot is missing or malformed.

    The reading (api.md §4.2b): m = the total number of steps in the template
    snapshot (including steps not executed; human steps count as well); a
    template revision does not affect historical turns (the snapshot reading).
    """
    if not template_json or not isinstance(template_json, str):
        return None
    try:
        template = loads_deep(template_json)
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
        elif key == "auto_choose_enabled":
            result[key] = bool(value)
        else:
            result[key] = value
    steps_total = _steps_total_from_template(row.get("template_json"))
    result["steps_total"] = steps_total if steps_total is not None else 1
    # prompt_summary：v0.2.0 起发布时写入；此前库里恒为 NULL——读取时从
    # prompt_json 推导（turn 行头信息完整，历史数据零迁移）
    if not result.get("prompt_summary"):
        try:
            blocks = json.loads(row["prompt_json"]) if row.get("prompt_json") else []
            result["prompt_summary"] = prompt_summary(blocks)
        except (json.JSONDecodeError, TypeError):
            result["prompt_summary"] = None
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
        if key in ("prompt_json", "prompt_history_json", "inputs_json"):
            continue
        if key == "usage_json":
            result["usage"] = json.loads(value) if value else None
        elif key == "waiting_request_json":
            # The original text of a waiting human request: stored as JSON text in the database, exposed as an object
            result["waiting_request"] = waiting_request_to_api(value)
        elif key == "inputs_json":
            # The prompt-assembly input snapshot: which declared keys were read / missing
            result["inputs"] = json.loads(value) if value else None
        else:
            result[key] = value
    if include_prompt_history:
        raw = row.get("prompt_history_json")
        result["prompt_history"] = json.loads(raw) if raw else []
    return result


# The prompt text stored on a waiting human step's job row (the placeholder the
# engine writes at wait entry; a human step has no agent prompt, so this text
# is never served as one)
HUMAN_STEP_PROMPT_PLACEHOLDER = (
    "(human confirmation step: waiting for a human to submit via the human-input endpoint)"
)

# The fixed step kinds of the execution summary (the jobs.step_type domain plus
# the formatter, which kind identifies with priority over step_type)
_SUMMARY_STEP_TYPES = ("agent", "human", "for_each", "loop_count_detector", "auto_reply")

# The preview cap of the execution summary's text fields (160 Unicode code points)
PREVIEW_MAX_CODEPOINTS = 160


def _redaction_notes(text: str, secrets: list[tuple[str, str]] | None) -> list[dict[str, Any]]:
    """The redaction notes of one text: which known values occurred and how often."""
    notes: list[dict[str, Any]] = []
    for kind, needle in secrets or []:
        if needle and needle in text:
            notes.append({"kind": kind, "occurrences": text.count(needle)})
    return notes


def _text_preview(value: Any, secrets: list[tuple[str, str]] | None) -> tuple[str | None, bool]:
    """The display form of a summary text field: redacted first, then capped at 160 code points."""
    if not isinstance(value, str):
        return None, False
    display = redact_display_text(value, secrets or [])
    if len(display) <= PREVIEW_MAX_CODEPOINTS:
        return display, False
    return display[:PREVIEW_MAX_CODEPOINTS], True


def legacy_prompt_available(row: dict[str, Any]) -> bool:
    """Whether the job's own columns can still provide a historical agent / formatter prompt (api §4.3 legacy).

    A formatter job's prompt is eligible (served only in redacted or
    withheld form); a step job is eligible when its stored prompt is an
    agent prompt: not the simple turn's _main job, not a human placeholder,
    and not a built-in step's computed description (an old built-in job is
    recognized by its provider, which is the engine's own type name).
    """
    kind = row.get("kind")
    prompt_json = row.get("prompt_json")
    if not prompt_json:
        return False
    if kind == "formatter":
        return True
    if kind != "step":
        return False
    if row.get("step_id") == "_main":
        return False
    if row.get("step_type") in ("human", "for_each", "loop_count_detector", "auto_reply"):
        return False
    if row.get("provider") in ("for_each", "loop_count_detector", "auto_reply"):
        return False
    return prompt_json != HUMAN_STEP_PROMPT_PLACEHOLDER


def build_legacy_input(
    row: dict[str, Any], *, redaction_secrets: list[tuple[str, str]] | None = None
) -> dict[str, Any] | None:
    """The legacy input of a job recorded before execution records existed (api §4.3), or None when unavailable.

    Served only when the job's columns still hold a historical prompt or
    hints (legacy_prompt_available). The initial prompt converts the stored
    block-list JSON (or the historical plain text) into blocks and applies
    the same display transformation as the new records; a formatter prompt
    embedded a submit credential that is no longer recoverable, so its raw
    text is never served (initial_prompt stays null with a reason). The
    correction hints carry completeness "hint_only": they were saved as
    correction texts only, not as full inputs.
    """
    if not legacy_prompt_available(row):
        return None
    secrets = redaction_secrets or []
    corrections: list[dict[str, Any]] = []
    raw_hints = row.get("prompt_history_json")
    if raw_hints:
        try:
            hints = json.loads(raw_hints)
        except (json.JSONDecodeError, TypeError):
            hints = None
        if isinstance(hints, list):
            for ordinal, hint in enumerate(hints, start=1):
                text = hint if isinstance(hint, str) else str(hint)
                corrections.append(
                    {
                        "ordinal": ordinal,
                        "text": redact_display_text(text, secrets),
                        "completeness": "hint_only",
                        "redactions": _redaction_notes(text, secrets),
                    }
                )
    initial_prompt: dict[str, Any] | None = None
    unavailable_reason: str | None = None
    if row.get("kind") == "formatter":
        unavailable_reason = (
            "the stored formatter prompt embedded a submit credential that is not"
            " recoverable after the fact; the raw prompt is not served"
        )
    else:
        raw = row.get("prompt_json") or ""
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            parsed = None
        if isinstance(parsed, list) and all(isinstance(block, dict) for block in parsed):
            blocks = parsed
        elif raw and not any(
            ord(character) < 32 and character not in "\n\t\r" for character in raw
        ):
            # A historical plain-text prompt converts to a single text block;
            # content with control characters is not safely explainable text
            blocks = [{"type": "text", "text": raw}]
        else:
            blocks = None
        if blocks is not None:
            display, redactions = build_prompt_display_copy(blocks, secrets)
            initial_prompt = {"blocks": display, "redactions": redactions}
        else:
            unavailable_reason = "the stored prompt is not in a readable shape"
    legacy: dict[str, Any] = {
        "source": "job_columns",
        "initial_prompt": initial_prompt,
        "corrections": corrections,
    }
    if unavailable_reason is not None:
        legacy["initial_prompt_unavailable_reason"] = unavailable_reason
    return legacy


def _legacy_hint_count(row: dict[str, Any]) -> int:
    """The number of saved correction hints (the legacy repair_count evidence; 0 when none were saved)."""
    raw = row.get("prompt_history_json")
    if not raw:
        return 0
    try:
        hints = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return 0
    return len(hints) if isinstance(hints, list) else 0


def _summary_type(row: dict[str, Any]) -> str:
    """The summary type: a formatter by kind first, then the step kind, else unknown."""
    if row.get("kind") == "formatter":
        return "formatter"
    step_type = row.get("step_type")
    if step_type in _SUMMARY_STEP_TYPES:
        return step_type
    return "unknown"


def _waiting_phase(payload: Any) -> str | None:
    """The question phase of a waiting request payload (choice / input; None when not derivable)."""
    if not isinstance(payload, dict):
        return None
    phase = payload.get("phase")
    if phase in ("choice", "input"):
        return phase
    kind = payload.get("kind")
    if kind == "verdict":
        return "choice"
    if kind == "input":
        return "input"
    return None


def _human_outcome(row: dict[str, Any], facts: dict[str, Any], waiting_payload: Any) -> str | None:
    """The outcome of a human step job, evidence-based (api §4.2); anything without evidence stays unavailable."""
    status = row.get("status")
    if status == "cancelled":
        return "cancelled"
    if status == "waiting_human":
        requested = facts.get("latest_requested")
        if requested is not None:
            phase = requested["payload"].get("phase")
            if phase in ("choice", "input"):
                return f"waiting_{phase}"
        phase = _waiting_phase(waiting_payload)
        if phase is not None:
            return f"waiting_{phase}"
        return "unavailable"
    if status == "completed":
        answered = facts.get("latest_answered")
        requested = facts.get("latest_requested")
        # The completion counts only with an answer to the CURRENT question:
        # an answer referencing an earlier question (the first stage of a
        # two-phase step) is not evidence that the current one was answered
        if answered is None or requested is None:
            return "unavailable"
        if answered["payload"].get("request_record_index") != requested["index"]:
            return "unavailable"
        source = answered["payload"].get("source")
        return "selected_automatically" if source == "default" else "answered"
    return "unavailable"


def build_execution_summary(
    row: dict[str, Any],
    facts: dict[str, Any],
    *,
    availability: str,
    legacy_hint_count: int,
    redaction_secrets: list[tuple[str, str]] | None = None,
) -> dict[str, Any]:
    """The execution summary of one job (api §4.2): typed facts without the full input text.

    `facts` comes from Store.execution_summary_inputs (targeted reads). The
    common fields are the type and the availability; the type fields follow
    the contract per type — an agent / formatter carries the prompt state and
    the repair count, a human the current question and its answer, a built-in
    step the actual computation (source and output), and an unknown job none
    of those. Fields without historical evidence are null, never 0 or false
    standing in for an unknown value.
    """
    summary: dict[str, Any] = {"type": _summary_type(row), "availability": availability}
    recorded = facts["revision"] > 0
    secrets = redaction_secrets or []
    if summary["type"] in ("agent", "formatter"):
        if recorded:
            latest_prepared = facts["latest_prepared_index"]
            latest_attempted = facts["latest_attempted_index"]
            summary["latest_prompt_record_index"] = latest_prepared
            if latest_prepared is None:
                summary["prompt_state"] = "unavailable"
            elif latest_attempted is not None and latest_attempted >= latest_prepared:
                summary["prompt_state"] = "dispatch_attempted"
            else:
                summary["prompt_state"] = "prepared"
            summary["repair_count"] = facts["format_retry_count"]
        else:
            summary["latest_prompt_record_index"] = None
            summary["prompt_state"] = "legacy" if availability == "legacy" else "unavailable"
            summary["repair_count"] = legacy_hint_count if availability == "legacy" else None
        inputs = row.get("inputs")
        if inputs is None:
            raw_inputs = row.get("inputs_json")
            if raw_inputs:
                try:
                    inputs = json.loads(raw_inputs)
                except (json.JSONDecodeError, TypeError):
                    inputs = None
        summary["input_count"] = (
            sum(1 for entry in inputs if isinstance(entry, dict) and entry.get("present"))
            if isinstance(inputs, list)
            else None
        )
    elif summary["type"] == "human":
        requested = facts["latest_requested"]
        answered = facts["latest_answered"]
        waiting_payload = None
        raw_waiting = row.get("waiting_request_json")
        if raw_waiting:
            try:
                parsed = json.loads(raw_waiting)
            except (json.JSONDecodeError, TypeError):
                parsed = None
            waiting_payload = parsed if isinstance(parsed, dict) else None
        if requested is not None:
            summary["request_record_index"] = requested["index"]
            summary["phase"] = requested["payload"].get("phase")
            summary["request_preview"], summary["request_preview_truncated"] = _text_preview(
                requested["payload"].get("title"), secrets
            )
        else:
            summary["request_record_index"] = None
            summary["phase"] = _waiting_phase(waiting_payload)
            summary["request_preview"], summary["request_preview_truncated"] = _text_preview(
                waiting_payload.get("title") if waiting_payload else None, secrets
            )
        # Only an answer to the CURRENT question counts: after a two-phase
        # switch the first stage's choice answers an older question, and the
        # follow-up question has no answer yet — showing the old choice as the
        # current answer would fake a completion that did not happen
        if (
            answered is not None
            and requested is not None
            and answered["payload"].get("request_record_index") == requested["index"]
        ):
            summary["answer_source"] = answered["payload"].get("source")
            answer_text = answered["payload"].get("value") or answered["payload"].get("text")
            summary["answer_preview"], summary["answer_preview_truncated"] = _text_preview(
                answer_text, secrets
            )
        else:
            summary["answer_source"] = None
            summary["answer_preview"] = None
            summary["answer_preview_truncated"] = False
        summary["outcome"] = _human_outcome(row, facts, waiting_payload)
    elif summary["type"] in ("for_each", "loop_count_detector", "auto_reply"):
        builtin = facts["latest_builtin"]
        payload = builtin["payload"] if builtin is not None else {}
        inputs = payload.get("inputs")
        source = inputs[0] if isinstance(inputs, list) and inputs else {}
        output = payload.get("output")
        output = output if isinstance(output, dict) else {}
        if summary["type"] == "for_each":
            summary["source_name"] = source.get("name")
            summary["source_version"] = source.get("version")
            summary["index"] = output.get("index")
            summary["total"] = output.get("total")
            summary["has_item"] = output.get("has_item")
        elif summary["type"] == "loop_count_detector":
            summary["watch"] = source.get("watch")
            summary["limit"] = source.get("limit")
            summary["count"] = output.get("count")
            summary["reached"] = output.get("reached")
        else:
            # auto_reply (api §4.2c-1): the fact fields come only from the saved
            # builtin_completed record; a missing record leaves them null, while
            # an empty step_response is a recorded result and stays ""
            summary["max_reply_count"] = source.get("max_reply_count")
            summary["replied_count_before"] = output.get("replied_count_before")
            summary["replied_count_after"] = output.get("replied_count_after")
            summary["auto_reply"] = output.get("auto_reply")
            summary["step_response"] = output.get("step_response")
    return summary


def _step_type_from_snapshot(template_json: Any, step_id: str) -> str | None:
    """The step kind of one step from the turn's saved template snapshot (None when the snapshot or the step is missing).

    Old job rows carry step_type NULL; the snapshot taken at publish time is
    the read-path evidence for their kind (a declared human / for_each /
    loop_count_detector type as-is, everything else an agent step). The
    result never guesses from the provider.
    """
    if not template_json or not isinstance(template_json, str):
        return None
    try:
        template = json.loads(template_json)
    except (json.JSONDecodeError, TypeError):
        return None
    steps = template.get("steps") if isinstance(template, dict) else None
    step = steps.get(step_id) if isinstance(steps, dict) else None
    if not isinstance(step, dict):
        return None
    declared = step.get("type")
    if declared in _SUMMARY_STEP_TYPES and declared != "agent":
        return declared
    return "agent"


async def job_api_view(
    store: Any,
    row: dict[str, Any],
    *,
    include_prompt_history: bool = False,
    redaction_secrets: list[tuple[str, str]] | None = None,
    execution_data_ready: bool | None = None,
) -> dict[str, Any]:
    """The job API view with the execution fields (api §4.2): jobs list, job detail and the WS job frame share this shape.

    execution_revision is the job's largest persisted record_index (0 on old
    data); input_availability is recorded / legacy / unavailable;
    execution_summary is the typed summary built from targeted record reads.
    A row written before step_type existed (NULL column) gets its kind
    derived from the turn's saved template snapshot (never from the
    provider); when even the snapshot cannot say, step_type stays null and
    the summary type is unknown. `redaction_secrets` (the known injected
    values, e.g. the server address) apply to the summary's preview texts.
    `store` needs execution_summary_inputs, has_completed_job_transition and
    get_turn (duck-typed, so the api and the internal layers share one
    implementation). A caller serializing every job in a turn can pass the
    preloaded execution_data_ready value to avoid one transition query per job.
    """
    effective = dict(row)
    if (
        effective.get("kind") == "step"
        and effective.get("step_type") is None
        and effective.get("step_id") not in (None, "_main")
    ):
        turn_row = await store.get_turn(effective["turn_id"])
        derived = _step_type_from_snapshot(
            turn_row.get("template_json") if turn_row else None, effective["step_id"]
        )
        if derived is not None:
            effective["step_type"] = derived
    facts = await store.execution_summary_inputs(effective["job_id"])
    legacy_available = legacy_prompt_available(effective)
    if facts["revision"]:
        availability = "recorded"
    elif legacy_available:
        availability = "legacy"
    else:
        availability = "unavailable"
    api = job_to_api(row, include_prompt_history=include_prompt_history)
    api["step_type"] = effective.get("step_type")
    api["execution_revision"] = facts["revision"]
    api["input_availability"] = availability
    api["execution_summary"] = build_execution_summary(
        effective,
        facts,
        availability=availability,
        legacy_hint_count=_legacy_hint_count(row) if availability == "legacy" else 0,
        redaction_secrets=redaction_secrets,
    )
    if execution_data_ready is None:
        execution_data_ready = await store.has_completed_job_transition(
            effective["turn_id"], effective["job_id"]
        )
    api["execution_data_ready"] = execution_data_ready
    return api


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
    """Artifact row -> the API shape (format_json parsed into the format object).

    consume / consumed_at expose the read behavior and the consumption mark
    (consumed_cohort stays internal — activation ids are engine plumbing).
    """
    result = {
        "turn_id": row["turn_id"],
        "session_id": row["session_id"],
        "name": row["name"],
        "job_id": row["job_id"],
        "formatted": bool(row["formatted"]),
        "format": json.loads(row["format_json"]) if row["format_json"] else None,
        "update_mode": row["update_mode"],
        "consume": row.get("consume") or "always",
        "version": row["version"],
        "content": row["content"],
        "created_at": row["created_at"],
        "source_turn_id": row.get("source_turn_id"),
    }
    if row.get("consumed_at"):
        result["consumed_at"] = row["consumed_at"]
    return result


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
        "job_id": row["job_id"],
        "request_id": row["request_id"],
    }


def queued_task_to_api(row: dict[str, Any]) -> dict[str, Any]:
    """Queued-task row -> the API shape (§4.9 item; the prompt returns the user's original input blocks in full).

    prompt_json is parsed as the block array (the data source for the
    frontend to refill the input box); the template only exposes the snapshot
    identity conductor_template = {name} (the template body is not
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
        "input_source": row.get("input_source"),
        "conductor_template": (
            {"name": row["template_name"]} if row["template_name"] is not None else None
        ),
        "auto_choose_enabled": bool(row["auto_choose_enabled"]),
    }
