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
from dataclasses import dataclass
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
    """The continuation plan: from which step the new turn starts.

    Artifacts and loop budgets do not travel with the plan — the engine reads
    them on the fly along the continuation chain, and the chain's composition
    is decided by `turns.resumed_from` (`chain_turn_ids`), so the plan and the
    actual reads cannot diverge.

    The broken step's inputs are not rebuilt here either: the engine's
    continuation start entry reads the declared keys non-consuming (the step
    gets back exactly what it saw in the previous link turn, including values
    it consumed back then).
    """

    start_step: str
    reason: str = ""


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


async def rebuild_rule_usage(store, chain: list[str]) -> dict[tuple[str, int], int]:
    """The loop budgets: rebuilt by accumulating the transition audits of every link on the continuation chain.

    The counting reading is consistent with the runtime: each hit rule that
    turns to a step counts once. Since the T2 split, one evaluation may have
    multiple rules hit (continuous evaluation), and the budgets are rebuilt
    from the per-rule matched marks of the audit detail; for the old-format
    detail (without the to field), fall back to the current reading of
    "matched column + a non-empty next_step_id counts once".
    """
    usage: dict[tuple[str, int], int] = {}
    for turn_id in chain:
        for row in await store.list_job_transitions_by_turn(turn_id):
            step_id = str(row.get("step_id") or "")
            matched = row.get("matched")
            try:
                detail = json.loads(row.get("detail_json") or "{}")
            except (json.JSONDecodeError, TypeError):
                detail = {}
            counted = False
            for entry in detail.get("rules") or []:
                if not isinstance(entry, dict) or not entry.get("matched"):
                    continue
                to = entry.get("to")
                # Only hits that turn to a step consume the budget (to:null / "failed" do not;
                # a non-empty to in list form also turns to a step and counts once)
                to_step = (isinstance(to, str) and to != "failed") or (
                    isinstance(to, list) and bool(to)
                )
                if to_step:
                    key = (step_id, int(entry.get("index", 0)))
                    usage[key] = usage.get(key, 0) + 1
                    counted = True
            if not counted and matched is not None and row.get("next_step_id") is not None:
                # Old-format detail fallback: the single-hit reading
                key = (step_id, int(matched))
                usage[key] = usage.get(key, 0) + 1
    return usage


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


def has_outgoing_transition(template: dict, step_id: str) -> bool:
    """Whether the step still has a follow-up path (at least one declared outgoing transition).

    `to: null` (successful ending) and `to: "failed"` (failed termination) are
    both not follow-up paths; the list form and the single-value shorthand of to
    are uniformly normalized and judged via `rule_step_targets` (target-list
    rules also produce outgoing edges — a fan-out source step being interrupted
    is not a terminal state).
    """
    steps = template.get("steps") or {}
    # Import inside the function: the templates module references this module's
    # constants back, and a top-level import would form a cycle
    from podium.conductor.templates import rule_step_targets

    for rule in template.get("transitions") or []:
        if not isinstance(rule, dict) or rule.get("from") != step_id:
            continue
        if any(target in steps for target in rule_step_targets(rule)):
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


async def find_disconnected_step(
    store, prev_turn: dict[str, Any], template: dict, exit_kind: str | None
) -> str | None:
    """Derive the broken step (None when there is none = not continuable).

    The T2-split extension (§4.2.4): the broken step = the step that is
    unfinished (goal not reached) ∪ the target steps of unconsumed pending
    activations. The latter covers "interrupted in a branch gap" — the last
    step job has finished its evaluation, but there are still unentered branch
    activations in its fan-out wave (voided ignored), the flow is parked on
    these branches, can still be continued as usual, and is not misjudged as
    restart.
    """
    # 1) Targets of unconsumed pending activations (voided ignored; take the first continuable one in registration order)
    rows = await store.list_job_activations_by_turn(prev_turn["turn_id"])
    for row in rows:
        if row.get("state") != "pending":
            continue
        step_id = str(row.get("target_step_id") or "")
        if step_id and has_outgoing_transition(template, step_id):
            return step_id
    # 2) The existing reading: a step whose goal was not reached at the abnormal ending and that still has a follow-up path
    jobs = await store.list_jobs_by_turn(prev_turn["turn_id"])
    if not jobs:
        return None
    step_jobs = [job for job in jobs if job.get("kind") == "step"] or jobs
    last = step_jobs[-1]
    step_id = str(last.get("step_id") or "")
    if not step_id:
        return None
    if not has_outgoing_transition(template, step_id):
        return None
    if goal_reached(last, exit_kind):
        return None
    return step_id


async def decide_resume(
    store,
    *,
    template: dict,
    prev_turn: dict[str, Any] | None,
    new_turn_id: str,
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

    The former "the artifact keys declared by the broken step all have values"
    guard is gone: since the omit-if-missing rule, a key without a value is a
    legal prompt (a first run / rework entry), not a broken continuation.
    """
    if resolve_on_abnormal_exit(template) != ON_ABNORMAL_EXIT_RESUME:
        return None, "模板没有声明 on_abnormal_exit=resume"
    if not prev_turn:
        return None, "会话里没有上一环 turn"
    exit_kind = classify_turn_exit(prev_turn)
    if exit_kind is None:
        return None, "上一环 turn 不是异常收尾"
    if not same_template_snapshot(prev_turn, template):
        return None, "模板快照与上一环 turn 不一致（模板已修订）"
    chain = await chain_turn_ids(store, prev_turn["turn_id"])
    limit = resolve_max_resume_depth(template)
    prospective_length = len(chain) + 1
    if prospective_length > limit:
        return None, (f"接续链长度超上限：接上后链上有 {prospective_length} 个 turn，上限 {limit}")
    step_id = await find_disconnected_step(store, prev_turn, template, exit_kind)
    if step_id is None:
        return None, "上一环 turn 没有可接续的断开步骤"
    reason = f"从断开步骤 {step_id} 接续（上一环 turn {prev_turn['turn_id']}）"
    logger.info("turn %s decided as continuation: %s", new_turn_id, reason)
    return ResumePlan(start_step=step_id, reason=reason), reason
