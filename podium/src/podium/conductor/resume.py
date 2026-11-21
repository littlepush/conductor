"""Dimension two: continuation (resume) after an abnormal ending.

After a turn ends abnormally before the flow has run through (user cancel /
step failure / unfinished due to a process restart / an agent human-request
close), when the user inputs again in the same session, the template can
declare how this input is handled via `on_abnormal_exit`:

- `restart` (default): the new turn runs from the entry step from the
  beginning (the current behavior; behavior is fully unchanged when the
  attribute is not declared);
- `resume`: the new turn keeps running from the broken step, with artifacts
  and loop budgets inherited along the continuation chain.

This module is the concentrated place of the continuation semantics: the
attribute values, the derivation of the broken step, the reads of the
continuation chain (artifacts / transition audit), and the "continue or
restart" decision.

Terminology (consistent with the design doc):

- **abnormal ending**: the turn ends before the flow has run through; the
  judgment is in `turn_exit.classify_turn_exit` (the explicit failed
  termination of a `to:"failed"` rule is not among them — that is the "no
  path here" declared explicitly by the template author);
- **broken step**: a step whose goal was not reached at the abnormal ending
  and that still has a follow-up path (at least one declared outgoing
  transition); "goal not reached" = the job failed / was cancelled / is
  unfinished, the job completed but was terminated by a human request
  (the output is only the question text, and the business goal of the step
  was not achieved), or the job completed but the step's output processing
  did not complete (the engine recorded the output_failed flag on the job
  row at the failure location);
- **continuation chain**: the chain formed by the new turn's `resumed_from`
  pointing at the previous link turn. The newest turn on the chain comes
  first. The continuation chain length = the number of turns on the chain
  (including the new turn); the template-level cap `max_resume_depth`
  defaults to 3, and exceeding it stops continuation without restarting.

Usage examples:
    plan, reason = await decide_resume(
        store, template=body, prev_turn=prev_row, new_turn_id=turn_id
    )
    if plan is not None:
        ...  # start running from plan.start_step; plan.prev_output is the "previous step output" section
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from typing import Any

from podium.conductor.turn_exit import ABNORMAL_EXIT_HUMAN_REQUEST, classify_turn_exit
from podium.deep_json import loads_deep

logger = logging.getLogger("podium.resume")

# The two values of the template-level on_abnormal_exit attribute
ON_ABNORMAL_EXIT_RESTART = "restart"
ON_ABNORMAL_EXIT_RESUME = "resume"
# Default: restart (templates not declaring the attribute behave exactly as before)
DEFAULT_ON_ABNORMAL_EXIT = ON_ABNORMAL_EXIT_RESTART
# The static validation admits against this set
SUPPORTED_ON_ABNORMAL_EXIT_MODES = (ON_ABNORMAL_EXIT_RESTART, ON_ABNORMAL_EXIT_RESUME)

# The continuation chain length cap (configurable at the template level; default 3)
DEFAULT_MAX_RESUME_DEPTH = 3

# The turn-level / job-level failure code of a step's output processing (the
# structured extraction and the structured artifact writes after the agent
# finished). The engine writes it at the failure location together with the
# job row's output_failed flag; the resume judgment reads both saved facts.
OUTPUT_FORMAT_ERROR_CODE = "output_format_error"


def resolve_on_abnormal_exit(template: dict) -> str:
    """The abnormal-ending handling mode declared by the template (default restart)."""
    mode = template.get("on_abnormal_exit")
    if isinstance(mode, str) and mode:
        return mode
    return DEFAULT_ON_ABNORMAL_EXIT


def resolve_max_resume_depth(template: dict) -> int:
    """The continuation chain length cap declared by the template (default 3)."""
    value = template.get("max_resume_depth")
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return DEFAULT_MAX_RESUME_DEPTH


class ResumeUnavailable(Exception):
    """The existing execution cannot continue; starting over requires a new session."""


@dataclass
class ResumePlan:
    """The continuation plan: original declarations and the steps to restart.

    Artifacts and loop budgets do not travel with the plan — the engine reads
    them on the fly along the continuation chain, and the chain's composition
    is decided by `turns.resumed_from` (`chain_turn_ids`), so the plan and the
    actual reads cannot diverge.

    The broken step's inputs are not rebuilt here either: the engine's
    continuation start entry reads the declared keys non-consuming (the step
    gets back exactly what it saw in the previous link turn, including values
    it consumed back then).

    extra_starts (Task #235): the remaining broken branches of the same
    interrupted parallel wave. An entered-but-unfinished branch re-runs whole
    (its partial agent output died with the process); the engine re-enters
    every extra step in its original wave. Empty for serial flows — the
    primary start_step alone reproduces the previous behavior exactly.
    """

    start_step: str
    template: dict
    reason: str = ""
    extra_starts: list[str] = field(default_factory=list)


async def chain_turn_ids(store, turn_id: str) -> list[str]:
    """The list of turn identifiers on the continuation chain (newest first).

    Walk back along `resumed_from`; stop on a cycle (a data anomaly) instead of
    looping forever.
    """
    result: list[str] = []
    seen: set[str] = set()
    current: str | None = turn_id
    while current and current not in seen:
        seen.add(current)
        result.append(current)
        row = await store.get_turn(current)
        if row is None:
            break
        nxt = row.get("resumed_from")
        current = str(nxt) if nxt else None
    return result


async def rebuild_iterations(store, chain: list[str]) -> dict[str, int]:
    """The iteration count of each step (accumulated over the job rows of every link on the continuation chain, taking the maximum)."""
    iterations: dict[str, int] = {}
    for turn_id in chain:
        for job in await store.list_jobs_by_turn(turn_id):
            step_id = str(job.get("step_id") or "")
            iteration = int(job.get("iteration") or 0)
            if step_id and iteration > iterations.get(step_id, 0):
                iterations[step_id] = iteration
    return iterations


async def rebuild_bases(store, chain: list[str]) -> dict[str, int]:
    """The round base of each loop-count detector (Issue #158).

    The reset events are read back from the transition audit rows: the engine
    records what it applied into detail_json.resets (detector / watch / base /
    kind) at the moment of the reset, so the rebuild replays the recorded
    values instead of deriving them from the job rows — under parallel waves
    the recorded value is the authoritative one. Links replay oldest first and
    rows in ascending id (the evaluation order); the last reset of a detector
    wins.
    """
    bases: dict[str, int] = {}
    for turn_id in reversed(chain):
        for row in await store.list_job_transitions_by_turn(turn_id):
            try:
                detail = json.loads(str(row.get("detail_json") or "{}"))
            except json.JSONDecodeError:
                continue
            resets = detail.get("resets") if isinstance(detail, dict) else None
            if not isinstance(resets, list):
                continue
            for item in resets:
                if not isinstance(item, dict):
                    continue
                detector = item.get("detector")
                base = item.get("base")
                if isinstance(detector, str) and isinstance(base, int):
                    bases[detector] = base
    return bases


def _continuable_step(template: dict, step_id: str) -> tuple[dict, dict] | None:
    """Resolve a step id (possibly a sub-template child step) to (owner body, step definition).

    A namespaced id (a child step of a sub-template call) walks the embedded
    copies: the routing targets of a child step live in its own body. An id
    naming a call's synthetic return step resolves to the parent sub-template
    step instead — its routing is exactly what runs after the return step, so
    the continuation start re-enters the completion of the parent step. None
    when nothing resolves.
    """
    # Import inside the function: the templates module references this module's
    # constants back, and a top-level import would form a cycle
    from podium.conductor.subtemplate import SUB_NS_SEP, resolve_step

    owner, step = resolve_step(template, step_id)
    if isinstance(owner, dict) and isinstance(step, dict):
        return owner, step
    if SUB_NS_SEP in step_id:
        parts = step_id.split(SUB_NS_SEP)
        if len(parts) >= 3:
            # A call's return step: the parent step id drops the call ordinal
            # and the return segment
            parent_id = SUB_NS_SEP.join(parts[:-2])
            owner, step = resolve_step(template, parent_id)
            if isinstance(owner, dict) and isinstance(step, dict):
                return owner, step
    return None


def has_outgoing_transition(template: dict, step_id: str) -> bool:
    """Whether the step still has a follow-up path (at least one branch of its routing tables entering a step).

    A to:"end" branch is not a follow-up path (the successful ending is not a
    step); a fan-out source step being interrupted is not a terminal state
    (target-list branches also produce outgoing edges). Namespaced step ids
    (sub-template child steps and call return steps) resolve through the
    embedded copies.
    """
    from podium.conductor.templates import branch_step_targets, step_routing_tables

    resolved = _continuable_step(template, step_id)
    if resolved is None:
        return False
    owner, step = resolved
    owner_steps = owner.get("steps") or {}
    for table in step_routing_tables(step_id, step):
        for branch in table["rules"]:
            if any(target in owner_steps for target in branch_step_targets(branch)):
                return True
    return False


def goal_reached(job: dict[str, Any], exit_kind: str | None) -> bool:
    """Whether the goal of the step the job belongs to was reached (one of the criteria of the broken step).

    Whether the job is completed is not the criterion; whether the goal was
    reached is: on a human-request close, the job may be completed, but the
    output is only the question text and the business goal of the step was not
    reached; with the output_failed flag set (Issue #282), the agent exited
    successfully but the step's output processing did not complete — the
    structured artifacts and the routing evaluation of that run are missing,
    so the goal was not reached either.
    """
    if exit_kind == ABNORMAL_EXIT_HUMAN_REQUEST:
        return False
    if job.get("output_failed"):
        return False
    return str(job.get("status") or "") == "completed"


def _sub_template_call_namespace(
    job: dict[str, Any], activation_rows: list[dict[str, Any]]
) -> str | None:
    """Return the call namespace started by one sub-template parent job."""
    job_id = str(job.get("job_id") or "")
    step_id = str(job.get("step_id") or "")
    prefix = f"{step_id}#"
    if not job_id or not step_id:
        return None
    for row in activation_rows:
        if str(row.get("source_job_id") or "") != job_id:
            continue
        target = str(row.get("target_step_id") or "")
        if not target.startswith(prefix):
            continue
        call_ordinal, separator, _child_step = target[len(prefix) :].partition("#")
        if call_ordinal and separator:
            return f"{prefix}{call_ordinal}"
    return None


async def find_disconnected_steps(
    store, prev_turn: dict[str, Any], template: dict, exit_kind: str | None
) -> tuple[list[str], list[str]]:
    """Derive the broken steps: (start steps, extra start steps) — ([], []) when not continuable.

    The primary reading: the start step = the first
    continuable target of unconsumed pending activations (registration order),
    else the job that recorded a human-request close, or the last step job for
    other abnormal endings. The selected job must still have a follow-up path.
    When a human-request job is terminal, another unfinished step with a
    follow-up path becomes the start instead (the T2-split extension and the
    for_each same-entry rule live here). The remaining pending targets are NOT
    part of the plan — the engine's
    pending-activation restore path re-enters them with their arrival payloads
    (decision #21).

    extra_starts (Task #235): the OTHER steps whose last job did not reach its
    goal — the entered-but-unfinished branches of an interrupted parallel
    wave. Each of them re-runs whole in its original wave; steps whose goal
    was reached never re-run. for_each steps only ever enter through the
    primary rule (their same-entry / cursor semantics are a last-job rule),
    so they never become extra starts.
    """
    rows = await store.list_job_activations_by_turn(prev_turn["turn_id"])
    start: str | None = None
    # 1) Targets of unconsumed pending activations (voided ignored; the first continuable one in registration order)
    for row in rows:
        if row.get("state") != "pending":
            continue
        step_id = str(row.get("target_step_id") or "")
        if step_id and has_outgoing_transition(template, step_id):
            start = step_id
            break
    jobs = await store.list_jobs_by_turn(prev_turn["turn_id"])
    step_jobs = [job for job in jobs if job.get("kind") == "step"] or jobs
    human_request_jobs = (
        [job for job in step_jobs if job.get("stop_reason") == ABNORMAL_EXIT_HUMAN_REQUEST]
        if exit_kind == ABNORMAL_EXIT_HUMAN_REQUEST
        else []
    )
    human_request_job_ids = {str(job.get("job_id") or "") for job in human_request_jobs}
    # The jobs whose step's output processing failed after the agent finished
    # (the engine wrote the flag at the failure location): the known unfinished
    # positions of this execution.
    output_failed_jobs = [job for job in step_jobs if job.get("output_failed")]
    if start is None:
        # 2) Human-request turns select the job that persisted the request.
        # Other abnormal endings select the last job whose output processing
        # failed when there is one (a later parallel sibling may have completed
        # meanwhile — the recorded failure is the authoritative unfinished
        # position), otherwise the existing last-job reading. The for_each
        # same-entry rule short-circuits the goal / follow-up checks.
        primary = None
        if human_request_jobs:
            primary = human_request_jobs[-1]
        elif step_jobs and exit_kind != ABNORMAL_EXIT_HUMAN_REQUEST:
            primary = output_failed_jobs[-1] if output_failed_jobs else step_jobs[-1]
        primary_sid = str((primary or {}).get("step_id") or "")
        primary_resolved = _continuable_step(template, primary_sid)
        primary_type = primary_resolved[1].get("type") if primary_resolved else None
        if primary is not None and (
            primary_type == "for_each"
            or (
                primary_sid
                and has_outgoing_transition(template, primary_sid)
                and not goal_reached(primary, exit_kind)
            )
        ):
            start = primary_sid
        if start is None and exit_kind == ABNORMAL_EXIT_HUMAN_REQUEST:
            # A terminal question cannot continue itself, but it must not hide
            # another interrupted branch that can still make progress.
            for job in reversed(step_jobs):
                job_id = str(job.get("job_id") or "")
                if job_id in human_request_job_ids or str(job.get("status") or "") == "completed":
                    continue
                step_id = str(job.get("step_id") or "")
                resolved = _continuable_step(template, step_id)
                step_type = resolved[1].get("type") if resolved else None
                if step_type == "for_each" or (
                    step_id and has_outgoing_transition(template, step_id)
                ):
                    start = step_id
                    break
    if start is None:
        # Not continuable at all (no broken step): restart, exactly as before —
        # extras alone never rescue a turn the primary reading gave up on
        return [], []
    # 3) The other broken branches (Task #235): last job per step, not completed,
    # follow-up path still declared; order follows job seq. A human-request turn
    # also includes the job whose own stop reason records that request, and an
    # output-failed job (the flag marks a goal not reached, Issue #282) counts
    # as unfinished too, even when a pending activation from another branch
    # became the primary start. Other completed siblings remain excluded.
    last_by_step: dict[str, dict[str, Any]] = {}
    for job in step_jobs:
        sid = str(job.get("step_id") or "")
        if sid:
            last_by_step[sid] = job
    candidates: list[tuple[str, dict[str, Any], tuple[dict, dict] | None]] = []
    for sid, job in last_by_step.items():
        if sid == start or not has_outgoing_transition(template, sid):
            continue
        resolved = _continuable_step(template, sid)
        if resolved is not None and resolved[1].get("type") == "for_each":
            continue
        is_human_request_job = str(job.get("job_id") or "") in human_request_job_ids
        if str(job.get("status") or "") == "completed" and not (
            is_human_request_job or job.get("output_failed")
        ):
            continue
        candidates.append((sid, job, resolved))

    recovered_steps = {start}
    recovered_steps.update(sid for sid, _job, _resolved in candidates)
    recovered_steps.update(
        str(row.get("target_step_id") or "") for row in rows if row.get("state") == "pending"
    )
    extras: list[str] = []
    for sid, job, resolved in candidates:
        if resolved is not None and resolved[1].get("type") == "sub_template":
            call_namespace = _sub_template_call_namespace(job, rows)
            if call_namespace is not None and any(
                step_id.startswith(f"{call_namespace}#") for step_id in recovered_steps
            ):
                # This exact call continues through one of its child steps or
                # its pending return step. Starting its parent job again would
                # create another call. A different call at the same parent
                # position remains an extra start.
                continue
        extras.append(sid)
    return [start], extras


async def decide_resume(
    store,
    *,
    template: dict,
    prev_turn: dict[str, Any] | None,
    new_turn_id: str,
    ignore_mode_declaration: bool = False,
) -> tuple[ResumePlan | None, str]:
    """Continue the previous execution using its saved template declarations.

    Return (plan, explanation). A plan includes the original template for the
    caller to persist and execute. A different template or a normally finished
    execution starts a new flow using the supplied catalog entry.

    The saved policy controls user continuation; startup recovery ignores that
    policy. Exceeding the saved chain limit raises ResumeUnavailable, so callers
    must report the failure instead of running the entry step.

    Example: plan, reason = await decide_resume(
        store, template=body, prev_turn=previous, new_turn_id=turn_id
    )
    """
    if not prev_turn:
        return None, "the session has no previous link turn"
    exit_kind = classify_turn_exit(prev_turn)
    if exit_kind is None:
        return None, "the previous link turn did not end abnormally"
    if prev_turn.get("template_name") != template.get("name"):
        return None, "a different template was selected"
    raw = prev_turn.get("template_json")
    if not raw:
        raise ResumeUnavailable("The previous turn has no template snapshot. Start a new session.")
    # Saved declarations already passed write-time validation. Continuation uses
    # the execution's copy, including its resume policy, never the edited catalog entry.
    template = loads_deep(raw)
    if (
        not ignore_mode_declaration
        and resolve_on_abnormal_exit(template) != ON_ABNORMAL_EXIT_RESUME
    ):
        return None, "the template does not declare on_abnormal_exit=resume"
    chain = await chain_turn_ids(store, prev_turn["turn_id"])
    limit = resolve_max_resume_depth(template)
    prospective_length = len(chain) + 1
    if prospective_length > limit:
        raise ResumeUnavailable(
            f"The continuation chain would have {prospective_length} turns; the limit is {limit}. "
            "Start a new session to run the latest template from the beginning."
        )
    starts, extras = await find_disconnected_steps(store, prev_turn, template, exit_kind)
    if not starts:
        if str(prev_turn.get("error_code") or "") == OUTPUT_FORMAT_ERROR_CODE:
            # The turn failed in a step's output processing but no continuable
            # step can be located (an older row without the output_failed flag,
            # a step without a follow-up path, an id that no longer resolves).
            # Silently starting over would rerun finished steps as if nothing
            # happened (Issue #282); report the dead end instead.
            raise ResumeUnavailable(
                "The previous turn failed in a step's output processing and no step "
                "to continue from could be located. "
                "Start a new session to run the template from the beginning."
            )
        return None, "the previous link turn has no broken step to continue from"
    step_ids = [*starts, *extras]
    listing = ", ".join(step_ids)
    reason = f"continue from broken step(s) {listing} (previous link turn {prev_turn['turn_id']})"
    logger.info("turn %s decided as continuation: %s", new_turn_id, reason)
    return ResumePlan(
        start_step=starts[0], template=template, extra_starts=extras, reason=reason
    ), reason
