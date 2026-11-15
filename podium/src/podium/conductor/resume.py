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
  unfinished, or the job completed but was terminated by a human request
  (the output is only the question text, and the business goal of the step
  was not achieved);
- **continuation chain**: the chain formed by the new turn's `resumed_from`
  pointing at the previous link turn. The newest turn on the chain comes
  first. The continuation chain length = the number of turns on the chain
  (including the new turn); the template-level cap `max_resume_depth`
  defaults to 3, and exceeding it is handled as restart.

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
# The value range of the continuation chain length cap (the static validation admits against this range)
MAX_RESUME_DEPTH_RANGE = (1, 10)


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


@dataclass
class ResumePlan:
    """The continuation plan: from which step(s) the new turn starts.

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


def has_outgoing_transition(template: dict, step_id: str) -> bool:
    """Whether the step still has a follow-up path (at least one branch of its routing tables entering a step).

    A to:"end" branch is not a follow-up path (the successful ending is not a
    step); a fan-out source step being interrupted is not a terminal state
    (target-list branches also produce outgoing edges).
    """
    steps = template.get("steps") or {}
    # Import inside the function: the templates module references this module's
    # constants back, and a top-level import would form a cycle
    from podium.conductor.templates import branch_step_targets, step_routing_tables

    step = steps.get(step_id)
    if not isinstance(step, dict):
        return False
    for table in step_routing_tables(step_id, step):
        for branch in table["rules"]:
            if any(target in steps for target in branch_step_targets(branch)):
                return True
    return False


def goal_reached(job: dict[str, Any], exit_kind: str | None) -> bool:
    """Whether the goal of the step the job belongs to was reached (one of the criteria of the broken step).

    Whether the job is completed is not the criterion; whether the goal was
    reached is: on a human-request close, the job may be completed, but the
    output is only the question text and the business goal of the step was not
    reached.
    """
    if exit_kind == ABNORMAL_EXIT_HUMAN_REQUEST:
        return False
    return str(job.get("status") or "") == "completed"


def same_template_snapshot(prev_turn: dict[str, Any], template: dict) -> bool:
    """Whether the template snapshot is fully identical to the previous link turn.

    What is stored in the previous link turn row is the template snapshot at
    publish time (the template body + the version number). Once the template
    has been revised (the version auto-increments), it is treated as
    inconsistent — the old flow is not continued, avoiding the snapshot
    reproducibility being broken.
    """
    raw = prev_turn.get("template_json")
    if not raw:
        return False
    try:
        old = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return False
    if not isinstance(old, dict):
        return False
    return old == template


async def find_disconnected_steps(
    store, prev_turn: dict[str, Any], template: dict, exit_kind: str | None
) -> tuple[list[str], list[str]]:
    """Derive the broken steps: (start steps, extra start steps) — ([], []) when not continuable.

    The primary reading (unchanged behavior): the start step = the first
    continuable target of unconsumed pending activations (registration order),
    else the last step job whose goal was not reached and that still has a
    follow-up path (the T2-split extension and the for_each same-entry rule
    live here). The remaining pending targets are NOT part of the plan — the
    engine's pending-activation restore path re-enters them with their
    arrival payloads (decision #21).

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
    if start is None and step_jobs:
        # 2) The existing reading: the last step job's goal was not reached and it
        # still has a follow-up path (the for_each same-entry rule short-circuits
        # the goal / follow-up checks)
        last = step_jobs[-1]
        last_sid = str(last.get("step_id") or "")
        if (template.get("steps") or {}).get(last_sid, {}).get("type") == "for_each" or (
            last_sid
            and has_outgoing_transition(template, last_sid)
            and not goal_reached(last, exit_kind)
        ):
            start = last_sid
    if start is None:
        # Not continuable at all (no broken step): restart, exactly as before —
        # extras alone never rescue a turn the primary reading gave up on
        return [], []
    # 3) The other broken branches (Task #235): last job per step, not completed,
    # follow-up path still declared; order follows job seq. The criterion is the
    # plain completed status — NOT goal_reached: the human-request special case
    # (completed but the goal was not reached) belongs to the asking job, which
    # the primary reading already picks as the start; applying it to siblings
    # would re-run every step that had finished before the question
    last_by_step: dict[str, dict[str, Any]] = {}
    for job in step_jobs:
        sid = str(job.get("step_id") or "")
        if sid:
            last_by_step[sid] = job
    extras: list[str] = []
    for sid, job in last_by_step.items():
        if sid == start or not has_outgoing_transition(template, sid):
            continue
        if (template.get("steps") or {}).get(sid, {}).get("type") == "for_each":
            continue
        if str(job.get("status") or "") == "completed":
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
    """Decide whether this new input continues or restarts.

    Returns (plan, explanation). A None plan means handling as restart (the
    reason is spelled out in the explanation for troubleshooting). The trigger
    conditions (a continuation requires all of them; any unmet one means
    restart):

    1. the template declares `on_abnormal_exit: "resume"`;
    2. the most recent turn in the session ended abnormally;
    3. a broken step exists (goal not reached and still has outgoing transitions);
    4. the template snapshot is fully identical to the previous link turn;
    5. the continuation chain length has not exceeded the cap.

    Parallel waves are continuable since Task #235: the plan carries the
    entered-but-unfinished branches as extra_starts and the engine re-enters
    every broken branch of the interrupted wave (completed branches never
    re-run; pending siblings keep the pending-activation restore path).

    ignore_mode_declaration=True skips condition 1: it is set by the startup
    auto-continue (Issue #234), where the input is not a user decision — a
    service restart is an infrastructure event, and recovery must try to
    continue from the broken step regardless of how the template wants USER
    re-entry handled. The remaining conditions stay objective: a template
    revised across the restart, a missing broken step, or an over-long chain
    still falls back to restart, with the reason logged.

    The former "the artifact keys declared by the broken step all have values"
    guard is gone: since the omit-if-missing rule, a key without a value is a
    legal prompt (a first run / rework entry), not a broken continuation.
    """
    if (
        not ignore_mode_declaration
        and resolve_on_abnormal_exit(template) != ON_ABNORMAL_EXIT_RESUME
    ):
        return None, "the template does not declare on_abnormal_exit=resume"
    if not prev_turn:
        return None, "the session has no previous link turn"
    exit_kind = classify_turn_exit(prev_turn)
    if exit_kind is None:
        return None, "the previous link turn did not end abnormally"
    if not same_template_snapshot(prev_turn, template):
        return (
            None,
            "the template snapshot does not match the previous link turn (the template was revised)",
        )
    chain = await chain_turn_ids(store, prev_turn["turn_id"])
    limit = resolve_max_resume_depth(template)
    prospective_length = len(chain) + 1
    if prospective_length > limit:
        return None, (
            f"the continuation chain is too long: it would have {prospective_length} turns, limit is {limit}"
        )
    starts, extras = await find_disconnected_steps(store, prev_turn, template, exit_kind)
    if not starts:
        return None, "the previous link turn has no broken step to continue from"
    step_ids = [*starts, *extras]
    listing = ", ".join(step_ids)
    reason = f"continue from broken step(s) {listing} (previous link turn {prev_turn['turn_id']})"
    logger.info("turn %s decided as continuation: %s", new_turn_id, reason)
    return ResumePlan(start_step=starts[0], extra_starts=extras, reason=reason), reason
