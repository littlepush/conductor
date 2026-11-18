"""The turn endpoints (design doc §8.3, nested under the session -> turn hierarchy, review decisions 8-9).

- POST /api/sessions/{sid}/turns: append a turn (the default fallback, and the default values are fixed and not refreshed, D6);
- GET /api/sessions/{sid}/turns: the session's turn list (a sub-resource read, paginated in reverse order);
- GET /api/sessions/{sid}/turns/{tid}: the turn detail (the ownership check; a mismatch -> 404);
- POST /api/sessions/{sid}/turns/{tid}/cancel: cancel (the command first / SIGTERM fallback);
- GET /api/sessions/{sid}/turns/{tid}/transitions: the transition evaluation records (W8, audit read-only, paginated);
- The messages / tool_calls / events history queries are in api/history.py (the data source since S3 =
  the normalized messages landed by the aggregator and the tool call snapshots).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from aiohttp import web

from podium.api import history
from podium.api.errors import bad_request, error_response, not_found, parse_json_body, parse_paging
from podium.api.ownership import owned_turn
from podium.api.serializers import (
    extract_turn_params,
    resolve_workdir,
    turn_to_api,
)
from podium.appkeys import KEY_BUS, KEY_STORE, KEY_TURN_MANAGER
from podium.conductor.human_request import (
    ACTION_ANSWER,
    ACTION_DECLINE,
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    WAIT_PHASE_CHOICE,
    WAIT_PHASE_INPUT,
    choice_allowed,
    declared_followup_input_request,
    event_questions,
    step_input_values,
)
from podium.conductor.resume import ResumeUnavailable
from podium.conductor.subtemplate import TemplateRefMissing, resolve_runtime_step
from podium.deep_json import loads_deep
from podium.ids import now_ts
from podium.serializers import (
    artifact_to_api,
    build_legacy_input,
    job_api_view,
    job_transition_to_api,
    message_to_api,
    waiting_request_to_api,
)
from podium.store import Store
from podium.turn_manager import (
    InvalidPromptBlock,
    ProviderMissing,
    PublishEnqueued,
    ServerShuttingDown,
    SessionNotFound,
    StagingFileMissing,
)
from podium.uploads import UploadNameConflict

logger = logging.getLogger("podium.api.turns")


async def _job_views(
    store: Store,
    jobs: list[dict[str, Any]],
    redaction_secrets: list[tuple[str, str]],
) -> list[dict[str, Any]]:
    """Serialize one turn's jobs after loading completed transition facts once."""
    if not jobs:
        return []
    completed_job_ids = await store.completed_job_ids_by_turn(jobs[0]["turn_id"])
    return [
        await job_api_view(
            store,
            job,
            redaction_secrets=redaction_secrets,
            execution_data_ready=job["job_id"] in completed_job_ids,
        )
        for job in jobs
    ]


async def append_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns: append a turn (404 / default fallback; enqueued when busy)."""
    session_id = request.match_info["session_id"]
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body is not a valid JSON object")
    params, err = extract_turn_params(body, require_all=False)
    if err is not None:
        return err

    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    # No such session -> 404 (taking precedence over the default resolution; the final consistency is still backstopped by the publish-lock validation, D13)
    session = await store.get_session(session_id)
    if session is None:
        return not_found(f"session not found: {session_id}")
    # Default fallback: the provider / workdir defaults take the session defaults (an explicit value only overrides this turn,
    # the default values are fixed and not refreshed — D6, not rewritten after the session row is created)
    provider = params["provider"] or session.get("default_provider")
    # model (Issue #21): same default fallback reading as provider — an explicit value only overrides this turn;
    # an orchestration turn ignores it (the step configuration carries the model choice; the publish argument is not consumed)
    model = params["model"] or session.get("default_model")
    try:
        # The publish-lock validation confirms the session exists (SessionNotFound) — mutually exclusive with DELETE (D13)
        if params["conductor_template"]:
            # Orchestration publish: only the template reference is checked (404); the template body
            # is not validated here — write time is the only validation point (Issue #201)
            template_row = await store.get_template(params["conductor_template"])
            if template_row is None:
                return not_found(f"template not found: {params['conductor_template']}")
        workdir, err = resolve_workdir(params["workdir"], session.get("default_workdir"))
        if err is not None:
            return err
        # The unified publish entry (design §4.3): run directly when idle; enqueue when busy (or the queue is non-empty).
        # The provider / workdir default fallback is completed upfront in this layer (the authoritative path);
        # the resolution inside publish_or_enqueue is only a defensive fallback. Templates are not validated
        # on the publish path — write time is the only validation point (Issue #201).
        result = await turn_manager.publish_or_enqueue(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=params["blocks"],
            agent=params["agent"],
            thought_level=params["thought_level"],
            model=model if not params["conductor_template"] else None,
            template_row=template_row if params["conductor_template"] else None,
            default_provider=provider,
            auto_choose_enabled=params["auto_choose_enabled"],
        )
    except (
        InvalidPromptBlock,
        ProviderMissing,
        StagingFileMissing,
    ) as exc:
        return bad_request(str(exc))
    except TemplateRefMissing as exc:
        # A sub-template reference cannot be resolved while accepting the task
        # (reference existence handling — the stored parent keeps its name)
        return error_response(400, "template_ref_missing", str(exc))
    except ResumeUnavailable as exc:
        return error_response(409, "resume_unavailable", str(exc))
    except ServerShuttingDown as exc:
        # The shutdown marker is set: no new turn is accepted (the uniform 503 shape, design §5.2)
        return error_response(503, "server_shutting_down", str(exc))
    except UploadNameConflict as exc:
        # The duplicate-name deduplication within the session directory keeps failing (an anomalous directory, not a problem of the request itself)
        return error_response(500, "internal", str(exc))
    except SessionNotFound:
        return not_found(f"session not found: {session_id}")
    # The dual-shape response (§4.9): direct execution -> the pending shape (compatible with existing clients); enqueued -> the queued shape
    if isinstance(result, PublishEnqueued):
        return web.json_response({"status": "queued", "queue_id": result.queue_id}, status=202)
    return web.json_response({"turn_id": result.ctx.turn_id, "status": "pending"}, status=202)


async def list_turns(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns: the session's turn list (paginated, in reverse creation order).

    The filtering semantics (§4.5): ?provider= only matches single turns (the provider of an orchestration turn is
    NULL and does not participate in that filter); ?mode=single|orchestrated filters by mode.
    """
    session_id = request.match_info["session_id"]
    store = request.app[KEY_STORE]
    if not await store.session_exists(session_id):
        return not_found(f"session not found: {session_id}")
    limit, offset = parse_paging(request)
    provider = request.query.get("provider") or None
    mode = request.query.get("mode") or None
    if mode is not None and mode not in ("single", "orchestrated"):
        return bad_request("mode only allows single / orchestrated")
    rows, total = await store.list_turns(session_id, limit, offset, provider=provider, mode=mode)
    return web.json_response({"items": [turn_to_api(row) for row in rows], "total": total})


async def get_turn(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}: the turn detail (the ownership check).

    The C3 extension (§4.5): attaches jobs (all job rows). During a wait
    (§4.4): the turn stays running, with wait_kind and waiting_request given
    additionally — the client judges "human intervention needed" from them
    (the criterion is the wait kind of the job, not the turn state).
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    redaction_secrets = _job_redaction_secrets(turn_manager)
    row = await owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    detail = turn_to_api(row)
    detail["jobs"] = await _job_views(
        store, await store.list_jobs_by_turn(turn_id), redaction_secrets
    )
    waiting = await store.get_waiting_human_job(turn_id)
    detail["wait_kind"] = (waiting.get("wait_kind") or WAIT_KIND_DECLARED) if waiting else None
    detail["waiting_request"] = (
        waiting_request_to_api(waiting.get("waiting_request_json")) if waiting else None
    )
    return web.json_response(detail)


async def cancel_turn(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns/{tid}/cancel: cancel an in-flight turn (§6.5).

    The command first (an active connection), SIGTERM as the fallback without one; a terminal state -> 409 turn_not_cancellable.
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    row = await owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    ctx = turn_manager.active_turn_by_id(turn_id)
    if ctx is None:
        return error_response(
            409,
            "turn_not_cancellable",
            f"turn is already in a terminal state ({row['status']}), cannot cancel",
        )
    via = await turn_manager.cancel(ctx)
    return web.json_response({"turn_id": turn_id, "cancel_via": via}, status=202)


async def list_jobs(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/jobs: the job list of the turn (in ascending seq)."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    turn_manager = request.app[KEY_TURN_MANAGER]
    redaction_secrets = [("server_address", turn_manager.server_base_url)]
    jobs = await store.list_jobs_by_turn(turn_id)
    items = await _job_views(store, jobs, redaction_secrets)
    return web.json_response({"items": items, "total": len(items)})


async def get_job(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}: the job detail (the ownership check).

    Only ?include=prompt_history attaches prompt_history (the correction hint
    history, not included by default).
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    job_id = request.match_info["job_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    job = await store.get_job(job_id)
    if job is None or job["turn_id"] != turn_id:
        return not_found(f"job not found: {job_id}")
    include_prompt_history = request.query.get("include") == "prompt_history"
    turn_manager = request.app[KEY_TURN_MANAGER]
    view = await job_api_view(
        store,
        job,
        include_prompt_history=include_prompt_history,
        redaction_secrets=[("server_address", turn_manager.server_base_url)],
    )
    return web.json_response(view)


async def list_artifacts(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/artifacts: the artifact list of the turn (sorted by name)."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    rows = await store.list_artifacts(turn_id)
    return web.json_response({"items": [artifact_to_api(row) for row in rows], "total": len(rows)})


async def get_artifact(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/artifacts/{name}: a single artifact (404 when absent)."""
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    name = request.match_info["name"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    row = await store.get_artifact(turn_id, name)
    if row is None:
        return not_found(f"artifact not found: {name}")
    return web.json_response(artifact_to_api(row))


async def list_transitions(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/transitions: the transition evaluation records (W8 / G8).

    The data comes from the job_transitions audit table (the orchestration
    engine writes one row per transition evaluation, including the per-rule
    detail of non-hit rules); returned paginated in ascending id (= the
    evaluation order), with detail_json parsed into an object. Under fan-out /
    parallel scenarios, the frontend shows the hit and the target of every rule
    from this.
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    limit, offset = parse_paging(request)
    rows, total = await store.list_job_transitions_page(turn_id, limit, offset)
    return web.json_response(
        {"items": [job_transition_to_api(row) for row in rows], "total": total}
    )


async def submit_human_input(request: web.Request) -> web.Response:
    """POST /api/sessions/{sid}/turns/{tid}/human-input: the human answer (C5 §4.10 / dimension one).

    The endpoint splits into two processing paths by the wait kind (jobs.wait_kind):

    - `declared` (the wait of a template-declared human step): the current
      path — contract validation + text materialized as an origin=human message
      + the job written completed + the waiter woken. A two-phase human step
      (input_values, Issue #219) waits twice in the same job: the choice phase
      takes a verdict, and an input_values pick switches the wait to the
      follow-up text phase (202 waiting_input) instead of completing; the text
      phase takes text and completes;
    - `agent_question` (an agent-requested pause): the passthrough path —
      an option answer carries a choice that must belong to the options of
      the request (400 on validation failure); a free-text answer (choice
      empty + text non-empty) is allowed for question-kind requests only
      (Issue #69) and passed down as-is — how the text reaches the agent
      (direct translation or decline + same-connection follow-up) is baton's
      per-provider decision, invisible here. Either way the job is written
      back to running + the action=answer decision command delivered;
      `{"decline": true}` is the reject form (question-kind requests only —
      e.g. a plan approval that offers a lone Approve) — the job is written
      back to running + the action=decline decision command delivered; no
      message materialization, no contract validation, no participation in
      the transition decision.

    Each path has one required field (declared takes text or verdict —
    either-or, Issue #204, by phase for the two-phase form; agent_question
    requires choice or decline); the generic validation runs first here:
    neither present -> 400.
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    row = await owned_turn(store, session_id, turn_id)
    if row is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    body = await parse_json_body(request)
    if body is None:
        return bad_request("request body must be a JSON object")
    choice = body.get("choice")
    text = body.get("text")
    decline = body.get("decline")
    answers = body.get("answers")
    verdict = body.get("verdict")
    if decline is not None and not isinstance(decline, bool):
        return bad_request("decline must be a boolean")
    if decline and _has_content(choice):
        return bad_request(
            "decline must not carry choice: declining means giving no answer; use choice to answer"
        )
    if decline and _has_content(text):
        return bad_request(
            "decline must not carry text: the decline form has no free-text field, notes cannot reach the agent"
        )
    if decline and answers is not None:
        return bad_request(
            "decline must not carry answers: declining means giving no answer; use answers to answer"
        )
    if verdict is not None and (not isinstance(verdict, str) or not verdict.strip()):
        return bad_request("verdict must be a non-empty string")
    has_answers = isinstance(answers, list) and len(answers) > 0
    if (
        not decline
        and not _has_content(choice)
        and not _has_content(text)
        and not has_answers
        and not _has_content(verdict)
    ):
        return bad_request(
            "missing answer content: a template-declared human confirmation requires text or verdict; an agent question answer requires choice, answers, or decline"
        )

    job = await store.get_waiting_human_job(turn_id)
    if job is None:
        return error_response(
            409, "not_waiting", "this turn has no waiting human confirmation step"
        )
    # The wait kind (wait_kind): old data without this field (NULL) is handled as declared
    wait_kind = job.get("wait_kind") or WAIT_KIND_DECLARED
    if decline and wait_kind != WAIT_KIND_AGENT_QUESTION:
        return bad_request(
            "decline only applies to agent question waits; a template-declared human confirmation has no request to decline"
        )
    bus = request.app[KEY_BUS]
    try:
        if wait_kind == WAIT_KIND_AGENT_QUESTION:
            return await _submit_agent_answer(request, store, turn_manager, bus, job, body)
        return await _submit_declared_human_input(request, store, turn_manager, bus, row, job, body)
    except ServerShuttingDown as exc:
        # Caught at the entry layer: covers both branches (the declared branch resumes
        # the orchestration via resume_orchestrated_turn, which raises the exception)
        return error_response(503, "server_shutting_down", str(exc))


def _has_content(value: object) -> bool:
    """Whether the answer content is a non-empty string."""
    return isinstance(value, str) and bool(value.strip())


def _job_redaction_secrets(turn_manager) -> list[tuple[str, str]]:
    """The known injected values of this deployment's prompts (the loopback server address).

    A runner without a known address (some test doubles) simply yields no
    secret: nothing is redacted and nothing breaks."""
    return [("server_address", getattr(turn_manager, "server_base_url", "") or "")]


async def _publish_job_frame(
    bus,
    store,
    session_id: str,
    turn_id: str,
    job_id: str,
    redaction_secrets: list[tuple[str, str]] | None = None,
) -> None:
    """Broadcast a job frame to web clients after a human answer lands in the database (the full job view).

    baton_ws broadcasts a job frame when the wait starts; leaving the wait /
    completion after the answer must be broadcast too — the web client's human
    request banner visibility follows the job state, and without the broadcast
    the banner stays up and the user cannot tell whether the submit took effect
    (user feedback, 2026-11-04). The frame carries the execution fields (the
    summary and revision), so a summary change alone is enough to broadcast.
    """
    row = await store.get_job(job_id)
    if row is not None:
        view = await job_api_view(store, row, redaction_secrets=redaction_secrets)
        bus.publish(
            session_id=session_id,
            turn_id=turn_id,
            frame={"frame": "job", "turn_id": turn_id, "job": view},
        )


async def list_execution_records(request: web.Request) -> web.Response:
    """GET /api/sessions/{sid}/turns/{tid}/jobs/{job_id}/execution-records: the recorded execution facts of one job (api §4.2).

    Read-only: consumes nothing and recomputes nothing. `after` is the last
    seen record_index (0 on the first page); `limit` caps the page (at most
    100; higher values are clamped). The response carries the page (items in
    ascending record_index), `next_after` (the cursor to continue from, the
    request's `after` on an empty page), `has_more` (within this response's
    snapshot), `revision` (the snapshot's largest persisted record_index, 0
    when the job has no records) and `legacy` — the historical input from the
    job's own columns, served only on the first page of a job without
    records (never mixed into items).
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    job_id = request.match_info["job_id"]
    store = request.app[KEY_STORE]
    turn_manager = request.app[KEY_TURN_MANAGER]
    if await owned_turn(store, session_id, turn_id) is None:
        return not_found(f"turn not found or does not belong to this session: {turn_id}")
    job = await store.get_job(job_id)
    if job is None or job["turn_id"] != turn_id:
        return not_found(f"job not found: {job_id}")
    try:
        after = int(request.query.get("after", "0"))
        limit = int(request.query.get("limit", "50"))
    except ValueError:
        return bad_request("after and limit must be integers")
    if after < 0 or limit < 1:
        return bad_request("after must be at least 0 and limit at least 1")
    limit = min(limit, 100)
    # The page and its snapshot facts come from one read: a concurrent append
    # cannot split has_more and revision across two moments (the contract has
    # both come from the same snapshot)
    page = await store.execution_records_page(job_id, after=after, limit=limit)
    items = page["items"]
    revision = page["revision"]
    legacy = None
    if revision == 0 and after == 0:
        legacy = build_legacy_input(job, redaction_secrets=_job_redaction_secrets(turn_manager))
    return web.json_response(
        {
            "items": items,
            "next_after": page["next_after"],
            "has_more": page["has_more"],
            "revision": revision,
            "legacy": legacy,
        }
    )


async def _submit_declared_human_input(
    request: web.Request, store, turn_manager, bus, row: dict, job: dict, body: dict
) -> web.Response:
    """The submit of a declared wait (a template-declared human step): the current path.

    Either-or submit body (the protocol alignment of Issue #204, 2026-11-14 —
    the original both-required validation was an implementation drift from the
    protocol's intent):

    - a step declaring an enum output entry (the human_enum_choice formatter's
      domain — rendered as a choice control by the frontend) accepts only
      {"verdict"}: verdict required and ∈ the enum, a non-blank text is
      rejected (400) — the two never coexist;
    - a step without an enum entry accepts only {"text"}: required non-empty,
      a verdict is rejected (400);
    - on a successful submit: the verdict (when present) is written into the
      entry (the artifacts table), and the submitted body is materialized as a
      message attributed to the human job (role=user / origin=human — the text
      for a non-enum step, the chosen verdict value for an enum step; the
      engine then writes it as the built-in step_response entry), and the job
      is completed;
    - no waiting human confirmation -> 409 (a duplicate / late submit).

    The two-phase form (a step declaring input_values, Issue #219): the same
    job waits twice. The choice phase submits a verdict as above; when the
    picked value is one of input_values, the job is NOT completed — the enum
    entry and the verdict message land, the wait payload switches to the
    follow-up text phase (kind=input, options empty — the client switches to
    the free-text form with no code change), and the answer is 202 with
    status=waiting_input. The follow-up phase accepts {"text"} only; the text
    message lands, the job completes, and step_response takes the last
    materialized human message (the text on this path, the verdict on every
    other path).
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    text = body.get("text")
    verdict = body.get("verdict")
    verdict = verdict.strip() if isinstance(verdict, str) else None

    # The wait phase of a two-phase human step (waiting_request.phase); a
    # missing field reads as a single-phase wait (the same convention as
    # wait_kind on old rows)
    waiting_payload: dict = {}
    if job.get("waiting_request_json"):
        try:
            loaded = json.loads(job["waiting_request_json"])
        except ValueError:
            loaded = None
        if isinstance(loaded, dict):
            waiting_payload = loaded
    phase = waiting_payload.get("phase")

    if phase == WAIT_PHASE_INPUT:
        return await _submit_declared_followup_text(
            request, store, turn_manager, bus, job, waiting_payload, body
        )

    # Entry validation: verdict is taken directly from the submit parameters, no text extraction
    template_body = loads_deep(row["template_json"]) if row.get("template_json") else {}
    _, step = resolve_runtime_step(template_body, job["step_id"])
    if step is None:
        return error_response(
            409,
            "step_missing",
            f"the waiting human step is missing from the turn template: {job['step_id']}",
        )
    enum_entry = None
    for entry in step.get("outputs") or []:
        if not isinstance(entry, dict):
            continue
        fmt = entry.get("format")
        if isinstance(fmt, dict) and fmt.get("type") == "enum" and enum_entry is None:
            enum_entry = entry
    if enum_entry is not None:
        if isinstance(text, str) and text.strip():
            return bad_request(
                "this step declares an enum output entry; it accepts verdict only, not text"
            )
        if verdict is None:
            return bad_request("this step declares an enum output entry; verdict is required")
        enums = [str(v) for v in enum_entry["format"]["values"]]
        if verdict not in enums:
            return bad_request(f"verdict must be one of: {enums}")
    else:
        if verdict is not None:
            return bad_request(
                "this step does not declare an enum output entry; verdict is not allowed"
            )
        if not isinstance(text, str) or not text.strip():
            return bad_request("text is required and must not be blank")

    now = now_ts()
    if enum_entry is not None:
        from podium.conductor import artifacts as artifacts_mod

        writes = [
            (
                str(enum_entry["name"]),
                json.dumps(verdict, ensure_ascii=False),
                True,
                enum_entry["format"],
                str(enum_entry.get("consume") or "always"),
            )
        ]
        for name, content, formatted, format_spec, consume in writes:
            await artifacts_mod.write_artifact(
                store,
                turn_id=turn_id,
                session_id=session_id,
                name=name,
                job_id=job["job_id"],
                content=content,
                formatted=formatted,
                format_spec=format_spec,
                update_mode="overwrite",
                consume=consume,
                created_at=now,
                chain_turn_ids=[turn_id],
            )

    # The choice phase of a two-phase step: an input_values pick keeps the same
    # job waiting for the follow-up text instead of completing it. The verdict
    # entry is already written above (it stays on record even when the turn is
    # later cancelled during the text phase).
    if phase == WAIT_PHASE_CHOICE and verdict is not None and verdict in step_input_values(step):
        followup = declared_followup_input_request(
            step, verdict=verdict, previous_inputs=waiting_payload.get("inputs")
        )
        if not await store.switch_waiting_human_request(
            job["job_id"],
            waiting_request_json=json.dumps(followup, ensure_ascii=False),
            # The committed choice is an answer: it lands with the switch, so
            # the execution history keeps it even when the follow-up text
            # phase is later cancelled
            answer={"value": verdict, "source": "user"},
            # The follow-up question is its own record: the same job asked
            # twice, and the second ask never overwrites the first
            record_payload={
                "phase": followup.get("phase") or "input",
                "title": str(followup.get("title") or ""),
                "options": list(followup.get("options") or []),
                "inputs": list(followup.get("inputs") or []),
            },
        ):
            return error_response(
                409, "not_waiting", "this human confirmation has already been submitted"
            )
        await store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"hc_{job['job_id']}",
            role="user",
            origin="human",
            content_blocks=[{"type": "text", "text": verdict}],
            content_text=verdict,
            started_at=now,
            ended_at=now,
            job_id=job["job_id"],
        )
        await _publish_job_frame(
            bus,
            store,
            session_id,
            turn_id,
            job["job_id"],
            redaction_secrets=_job_redaction_secrets(turn_manager),
        )
        return web.json_response({"job_id": job["job_id"], "status": "waiting_input"}, status=202)

    if not await store.complete_human_job(
        job["job_id"],
        finished_at=now,
        # The answer lands with the completed state: the chosen value for an
        # enum step, the submitted text otherwise (the question's phase and
        # reference come from the job's question record)
        answer=(
            {"value": verdict, "source": "user"}
            if enum_entry is not None
            else {"text": text, "source": "user"}
        ),
    ):
        return error_response(
            409, "not_waiting", "this human confirmation has already been submitted"
        )
    await _publish_job_frame(
        bus,
        store,
        session_id,
        turn_id,
        job["job_id"],
        redaction_secrets=_job_redaction_secrets(turn_manager),
    )
    # The human input materialization (§4.10.3): the submitted body is written into the message record attributed to the human job —
    # the text for a non-enum step, the chosen verdict value for an enum step (Issue #204:
    # step_response and the timeline display take the submitted content, whichever form it came in);
    # "previous step output" / final_response / artifact downstream uniformly take their values from this record
    content = text if enum_entry is None else verdict
    await store.insert_message(
        turn_id=turn_id,
        session_id=session_id,
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": content}],
        content_text=content,
        started_at=now,
        ended_at=now,
        job_id=job["job_id"],
    )
    payload = {"text": text, "verdict": verdict}
    # T3 multiple in flight: wake precisely by job (when parallel double human steps wait at the same time, each submit
    # wakes its own corresponding one, without the ambiguous inference of "the unique waiter within the turn")
    if not turn_manager.resolve_human_input(turn_id, payload, job_id=job["job_id"]):
        # No in-flight waiter (a process restart): continue the flow from the submitted job
        # Shutdown-window note: the submit above has already landed (the job is completed and
        # the message is materialized) — when resume_orchestrated_turn raises ServerShuttingDown
        # the API answers 503 while the data is saved, and a client retry gets 409 (already
        # submitted). This combination is expected, not a half-written state
        await turn_manager.resume_orchestrated_turn(turn_id, job["job_id"])
    return web.json_response({"job_id": job["job_id"], "status": "completed"}, status=202)


async def _submit_declared_followup_text(
    request: web.Request,
    store,
    turn_manager,
    bus,
    job: dict,
    waiting_payload: dict,
    body: dict,
) -> web.Response:
    """The follow-up text submit of a two-phase human step (the second wait, Issue #219).

    Text only (a verdict no longer applies — the choice already landed in the
    first phase and stays on record). The text message takes the hu_ message id
    (the final submit id), so get_job_response_text — which reads the last
    human message of the job — returns the text; the verdict keeps its own hc_
    message from the choice phase. Completion, wake, and the restart recovery
    path are identical to the single-phase text submit.
    """
    session_id = request.match_info["session_id"]
    turn_id = request.match_info["turn_id"]
    text = body.get("text")
    recorded_verdict = waiting_payload.get("verdict")
    if not isinstance(recorded_verdict, str):
        recorded_verdict = None
    if body.get("verdict") is not None:
        return bad_request(
            "this step already recorded a choice and is waiting for the follow-up text;"
            " submit text only"
        )
    if not isinstance(text, str) or not text.strip():
        return bad_request(
            "this step is waiting for the follow-up text; submit text only (the choice has"
            " already been recorded)"
        )
    now = now_ts()
    if not await store.complete_human_job(
        job["job_id"],
        finished_at=now,
        # The follow-up answer lands with the completed state; the choice of
        # the first phase keeps its own earlier record
        answer={"text": text, "source": "user"},
    ):
        return error_response(
            409, "not_waiting", "this human confirmation has already been submitted"
        )
    await _publish_job_frame(
        bus,
        store,
        session_id,
        turn_id,
        job["job_id"],
        redaction_secrets=_job_redaction_secrets(turn_manager),
    )
    await store.insert_message(
        turn_id=turn_id,
        session_id=session_id,
        message_id=f"hu_{job['job_id']}",
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": text}],
        content_text=text,
        started_at=now,
        ended_at=now,
        job_id=job["job_id"],
    )
    payload = {"text": text, "verdict": recorded_verdict}
    if not turn_manager.resolve_human_input(turn_id, payload, job_id=job["job_id"]):
        await turn_manager.resume_orchestrated_turn(turn_id, job["job_id"])
    return web.json_response({"job_id": job["job_id"], "status": "completed"}, status=202)


def _compose_agent_answer_text(
    request_payload: dict, *, decline: bool, choice: str, text: str, answers: list[dict] | None
) -> str:
    """The user's original answer text for an agent_question submit (kept on record for Issue #120).

    Same shape as baton's follow-up text (protocol §7.1.7): one line per question,
    "header: chose \"...\", added \"...\""; decline is the fixed auto-reply text,
    identical to what the agent actually receives.
    """
    if decline:
        return "The user declined to choose; use the recommended answer."
    questions = event_questions(request_payload) or []

    def _label_of(question: dict) -> str:
        return (
            str(question.get("header") or "").strip() or str(question.get("question") or "").strip()
        )

    def _line(label: str, head: str, tail: str) -> str:
        if head and tail:
            value = f'chose "{head}", added "{tail}"'
        elif head:
            value = f'chose "{head}"'
        else:
            value = f'answered "{tail}"'
        return f"{label}: {value}"

    if len(questions) > 1 and answers is not None:
        lines = []
        for question, answer in zip(questions, answers, strict=True):
            raw_choice = answer.get("choice")
            head = (
                ", ".join(raw_choice)
                if isinstance(raw_choice, list)
                else str(raw_choice or "").strip()
            )
            lines.append(_line(_label_of(question), head, str(answer.get("text") or "").strip()))
        return "\n".join(lines)
    if questions:
        label = _label_of(questions[0])
    else:
        label = str(request_payload.get("title") or "").strip() or "question"
    return _line(label, choice.strip(), text.strip())


async def _submit_agent_answer(
    request: web.Request, store, turn_manager, bus, job: dict, body: dict
) -> web.Response:
    """The submit of an agent_question wait (an agent-requested pause): the passthrough path.

    - answer form: an option answer requires a choice that belongs to the
      options of the request (otherwise 400); a free-text answer (choice
      empty + text non-empty) is question-kind only and passes through
      as-is (baton routes the delivery, Issue #69); text is an optional
      supplement for option answers; a multi-question request answers with
      the answers array — one {choice, text} object per question (Issue
      #102: per-question options + free input; a multiSelect question takes
      a choice array);
    - decline form (`{"decline": true}`): question-kind requests only — the
      user refuses to pick and wants the recommended answer to carry on;
      the action passes through to baton, which synthesizes it into the
      fixed text answer DECLINE_TEXT (Issue #102 — not the provider's
      native decline form anymore); permission-kind requests carry their
      own deny options and are rejected through them (400 here otherwise);
    - on a successful submit: the job is written back to running (the wait
      released) + the decision command (action=answer / action=decline) is
      delivered, sending the decision back to the waiting agent;
    - no message materialization, no contract validation, no participation in
      the transition decision — the answer only goes to this agent;
    - the job is no longer waiting (a duplicate submit / already cancelled) -> 409.
    """
    turn_id = request.match_info["turn_id"]
    decline = body.get("decline") is True
    request_payload = _waiting_request_payload(job)
    questions = _request_questions(request_payload)
    body_answers = body.get("answers")
    if decline:
        if str(request_payload.get("kind") or "") != "question":
            return bad_request(
                "decline only applies to question-kind requests; reject permission-kind requests with their deny option"
            )
        if body_answers is not None:
            return bad_request(
                "decline must not carry answers: declining means giving no answer; use answers to answer"
            )
        action, choice, text, answers = ACTION_DECLINE, "", "", None
    elif len(questions) > 1 and (body_answers is not None or body.get("choice") is not None):
        # 多问题请求（questions 带 2 问及以上）：逐问作答（answers，每问一个
        # {choice, text} 对象，Issue #102）——choice 是该问的选项（多选问题给
        # 字符串数组），text 是该问的自由输入或补充，每问至少给一项；送达方式
        # （按字段写回 / 拒绝后接续）由 baton 按请求形态分流，服务端不感知
        # provider 差异。单选 choice 形态一律拒绝——zcode 对多问题请求不认裸
        # answer，choice 形态送到底也会被 baton 回绝、turn 直接失败（2026-11-05
        # 实测）。门槛必须是数量而非非空：zcode 单问题请求也带 questions[]
        # （恰好 1 条，ExitPlanMode 只发一个 Approve 时就是这形态），按非空判定
        # 会把单问题的 choice 误判成多问题 400，横幅里点批准就没反应
        # （2026-11-06 实测）；单问题放行 choice，baton 对单问题回裸 answer，
        # 正是 zcode 认的形态。
        if body_answers is None:
            return bad_request(
                "this request has multiple questions; answer them one by one (answers array, same order as questions)"
            )
        if not isinstance(body_answers, list):
            return bad_request("answers must be an array (one {choice, text} object per question)")
        if body.get("text") not in (None, ""):
            return bad_request(
                "multi-question answers do not support an overall text; give notes per question"
            )
        if len(body_answers) != len(questions):
            return bad_request(
                f"answers count must equal the number of questions: {len(questions)}"
            )
        cleaned_answers: list[dict] = []
        for index, (question, item) in enumerate(
            zip(questions, body_answers, strict=True)  # 数量已在上一行校验相等
        ):
            where = f"question {index + 1}:"
            if isinstance(item, str):
                item = {"choice": item}  # 旧形态（纯选项文字）按该问只选了它处理
            if not isinstance(item, dict):
                return bad_request(f"{where} answer must be a {{choice, text}} object")
            raw_choice = item.get("choice")
            raw_text = item.get("text")
            if raw_text is not None and not isinstance(raw_text, str):
                return bad_request(f"{where} text must be a string")
            answer_text = raw_text.strip() if isinstance(raw_text, str) else ""
            multi = question.get("multiSelect") is True
            choices: list[str] = []
            if isinstance(raw_choice, str):
                choices = [raw_choice.strip()] if raw_choice.strip() else []
            elif isinstance(raw_choice, list):
                choices = [
                    str(value).strip()
                    for value in raw_choice
                    if isinstance(value, str) and value.strip()
                ]
            elif raw_choice is not None:
                return bad_request(f"{where} choice must be a string or an array of strings")
            if not choices and not answer_text:
                return bad_request(f"{where} needs at least one of choice or text")
            for one in choices:
                if not choice_allowed(one, question["options"]):
                    return bad_request(
                        f"{where} answer must be one of the question options: {question['options']}"
                    )
            if not multi and len(choices) > 1:
                return bad_request(f"{where} is single-select; choice allows one option only")
            entry: dict = {}
            if choices:
                entry["choice"] = choices if multi else choices[0]
            if answer_text:
                entry["text"] = answer_text
            cleaned_answers.append(entry)
        action, choice, text = ACTION_ANSWER, "", ""
        answers = cleaned_answers
    else:
        if body_answers is not None:
            return bad_request(
                "answers only applies to multi-question requests; this request has one question, use choice"
            )
        choice = body.get("choice")
        text = body.get("text")
        if not isinstance(choice, str):
            choice = ""
        choice = choice.strip()
        if text is not None and not isinstance(text, str):
            return bad_request("text must be a string or null")
        if not choice and not (text or "").strip():
            return bad_request(
                "give at least one of choice or text: choice for an option answer, text for a free-text answer"
            )
        if not choice:
            # 自由文本应答（baton 协议 §7.1.3 / §7.1.7，Issue #69）：多问题
            # 请求不支持整体自由文本（自由输入逐问给，answers）；授权类的
            # 应答必须是选项；提问类原样下发 baton，送达方式（直达 / 拒绝后
            # 接续）由 baton 按请求形态分流，服务端不感知 provider 差异
            if len(questions) > 1:
                return bad_request(
                    "answer multi-question requests one question at a time (answers array, same order as questions)"
                )
            if str(request_payload.get("kind") or "") != "question":
                return bad_request("permission requests must be answered with an option (choice)")
        else:
            options = request_payload.get("options") or []
            if not choice_allowed(choice, options):
                return bad_request(f"choice must be one of the request options: {options}")
        action, text = ACTION_ANSWER, text or ""
        answers = None
    request_id = str(request_payload.get("request_id") or "")

    # The in-flight context: the decision command is delivered through it (without it = this wait has already gone stale).
    # T3 multiple in flight: precise attribution by turn + job (each parallel branch holds its own context)
    ctx = turn_manager.job_context(turn_id, job["job_id"])
    if ctx is None or ctx.job_id != job["job_id"]:
        return error_response(
            409,
            "not_waiting",
            "this turn has no in-flight execution context; the wait has gone stale",
        )
    # Land: the wait is released and the job goes back to running (a state guard — only one of concurrent submits takes effect)
    if not await store.resume_waiting_agent_job(job["job_id"]):
        return error_response(409, "not_waiting", "this human request has already been handled")
    await _publish_job_frame(
        bus,
        store,
        request.match_info["session_id"],
        turn_id,
        job["job_id"],
        redaction_secrets=_job_redaction_secrets(turn_manager),
    )
    answer = {
        "request_id": request_id,
        "action": action,
        "choice": choice,
        "text": text,
        "delivered": False,
    }
    if answers is not None:
        answer["answers"] = answers
    ctx.human_answer = answer
    # 应答留痕（Issue #120）：提交成功即物化 origin=human 消息（与 declared
    # 路径的实体化同型），用户交了什么在消息区域立即可见、turn 取消也不丢。
    # baton 的 §7.1.7 接续原文 chunk 由摄取处的 human_answer_recorded 标记
    # 去重（internal/baton_ws.py），不会出现第二条重复的用户消息。
    answer_text = _compose_agent_answer_text(
        request_payload, decline=decline, choice=choice, text=text, answers=answers
    )
    now = now_ts()
    message_id = f"ha_{job['job_id']}_{now}"
    row_id = await store.insert_message(
        turn_id=turn_id,
        session_id=request.match_info["session_id"],
        message_id=message_id,
        role="user",
        origin="human",
        content_blocks=[{"type": "text", "text": answer_text}],
        content_text=answer_text,
        started_at=now,
        ended_at=now,
        job_id=job["job_id"],
        request_id=request_id,
    )
    message_row = await store.get_message(row_id)
    if message_row is not None:
        bus.publish(
            session_id=request.match_info["session_id"],
            turn_id=turn_id,
            frame={
                "frame": "message",
                "turn_id": turn_id,
                "message": message_to_api(message_row),
            },
        )
    ctx.human_answer_recorded = True
    delivered = await turn_manager.deliver_human_answer(
        ctx, request_id=request_id, choice=choice, text=text, action=action, answers=answers
    )
    if delivered:
        answer["delivered"] = True
        request = ctx.human_request
        if request and request.get("request_id") == request_id:
            request["delivered"] = True
    else:
        # The WS is down: the answer is stored in the context and resent after baton reconnects
        logger.warning(
            "turn %s human answer cannot be delivered yet (no active connection), resending after reconnect",
            turn_id,
        )
    return web.json_response({"job_id": job["job_id"], "status": "running"}, status=202)


def _request_questions(request_payload: dict) -> list[dict]:
    """The per-question list of a waiting request (empty when the request carries none).

    Reuses the guard of event_questions (only well-formed entries pass) so the
    submit validation never sees an unanswerable group. 注意返回的非空列表不
    等于多问题请求：zcode 单问题也带恰好 1 条，调用方必须以数量 > 1 为多
    问题的门槛。
    """
    questions = event_questions(request_payload)
    return questions if questions else []


def _waiting_request_payload(job: dict) -> dict:
    """The original text of the waiting human request in the job row (JSON text in the database)."""
    raw = job.get("waiting_request_json")
    if not raw:
        return {}
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return {}
    return payload if isinstance(payload, dict) else {}


async def output_submit(request: web.Request) -> web.Response:
    """The receiving endpoint of the formatter job channel (an internal endpoint, double-protected by the auth middleware).

    The formatter agent POSTs the extracted result here with the one-shot submit token
    embedded in its prompt; the engine validates the value against the entry's format
    declaration and wakes the waiting formatter job. The token itself is the credential —
    no session credential is required on top of it.
    """
    try:
        body = await request.json()
    except (json.JSONDecodeError, TypeError):
        return bad_request("request body must be JSON")
    if not isinstance(body, dict):
        return bad_request("request body must be a JSON object")
    token = body.get("token")
    if not isinstance(token, str) or token == "":
        _, _, header_token = request.headers.get("Authorization", "").partition("Bearer ")
        token = header_token.strip() or None
    if not token:
        return bad_request("missing submit token")
    if "value" not in body:
        return bad_request("missing value field")
    turn_manager = request.app[KEY_TURN_MANAGER]
    accepted, error = turn_manager.resolve_output_submit(token, body["value"])
    if not accepted:
        return error_response(404, "unknown_token", error or "unknown submit token")
    if error == "output already submitted":
        return error_response(409, "output_already_submitted", error)
    if error is not None:
        return error_response(400, "output_format_error", error)
    return web.json_response({"ok": True})


def register_routes(app: web.Application) -> None:
    """Mount the turn routes (the /api/turns path does not exist — everything is navigated through the session hierarchy)."""
    app.router.add_post("/api/sessions/{session_id}/turns", append_turn)
    app.router.add_post("/api/internal/output-submit", output_submit)
    app.router.add_get("/api/sessions/{session_id}/turns", list_turns)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}", get_turn)
    app.router.add_post("/api/sessions/{session_id}/turns/{turn_id}/cancel", cancel_turn)
    app.router.add_post(
        "/api/sessions/{session_id}/turns/{turn_id}/human-input", submit_human_input
    )
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/jobs", list_jobs)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}", get_job)
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}/execution-records",
        list_execution_records,
    )
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/artifacts", list_artifacts)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/artifacts/{name}", get_artifact)
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/transitions", list_transitions)
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/messages", history.get_turn_messages
    )
    app.router.add_get("/api/sessions/{session_id}/turns/{turn_id}/events", history.get_turn_events)
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/chunks",
        history.get_recent_message_chunks,
    )
    app.router.add_get(
        "/api/sessions/{session_id}/turns/{turn_id}/snapshot", history.get_turn_snapshot
    )
    app.router.add_get("/api/sessions/{session_id}/messages", history.get_session_messages)
