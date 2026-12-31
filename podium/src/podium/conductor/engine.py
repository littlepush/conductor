"""Orchestration engine: the multi-agent scheduling state machine of a single turn (design doc §4.2 / §4.3 / §4.4 / §6).

An orchestration turn is a loop of "three-part assembly -> step-by-step
scheduling -> contract extraction -> transition evaluation -> terminal-state
decision":

- **Step-by-step scheduling**: steps are entered one after another per the
  transition rules, one step job per step (conversation slot = step id; the
  agent session continues across jobs on the same slot); a step that declares
  a format gets a formatter job appended after the step job finishes
  (kind=formatter, slot <step_id>__formatter);
- **Context assembly**: three-part style (renderer); step-to-step data flows
  only through named artifacts — extra_inputs read keys by name (the
  consume=once entries are consumed by the entering wave, and keys without a
  value are omitted from the prompt); every completed step's final message is
  also auto-written as the reserved `<step_id>.step_response` artifact
  (the built-in execution-output entry), so any step is referenceable
  without declaring an output entry;
- **Transition evaluation**: rules are evaluated in declaration order
  (condition equality + loop budget); the first hit takes effect; every
  evaluation writes a job_transitions audit row, committed in the same
  transaction as the activation registration rows produced by this hit
  (job_activations, the aggregation structure from T1); no hit -> the
  no_transition failure;
- **Terminal-state decision**: to=null ends in success (the reply is
  computed per final_response) / to=failed ends in a failed termination
  (terminated) / finishing a terminal step ends the turn; user cancel ->
  cancelled;
- **Timeouts**: step level (timeout_seconds, cancels the current job, and
  transitions may route on cancelled) and turn level (template
  timeout_seconds, the total-duration cap of the whole flow ->
  turn_timeout); cancel propagation: after the user cancels the current job
  the remaining steps no longer run.

The execution body is an injected runner (JobRunner protocol:
async run_job(ctx, retry_decider=…) -> JobOutcome); tests can inject a
scripted double for the full matrix of unit tests.

Usage examples:
    engine = Engine(store=store, bus=bus, runner=runner, manager=manager)
    await engine.run_turn(turn_id=..., session_id=..., template=body,
                          workdir=..., prompt_blocks=[...],
                          default_provider=...)
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from typing import Any

from podium.bus import Bus
from podium.conductor import artifacts as artifacts_mod
from podium.conductor.contracts import condition_matches
from podium.conductor.formats import check_format_value
from podium.conductor.human_request import (
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_TERMINATE,
    WAIT_KIND_DECLARED,
    declared_waiting_request,
    question_reply,
)
from podium.conductor.input_protocol import ORIGINAL_REQUIREMENT_ARTIFACT
from podium.conductor.jobs import ActiveTurn, startup_failure_signature
from podium.conductor.llm_extract import extract_via_tool_call
from podium.conductor.renderer import (
    PROMPT_ASSEMBLY_ERROR,
    PromptAssemblyError,
    append_environment_hint,
    ensure_prompt_size,
    render_additional_input,
    render_bridge_sections,
    render_continuation_note,
    render_formatter_prompt,
    render_fresh_session_note,
    render_step_prompt,
)
from podium.conductor.resume import OUTPUT_FORMAT_ERROR_CODE, ResumePlan
from podium.conductor.resume import chain_turn_ids as resume_chain_turn_ids
from podium.conductor.resume import rebuild_bases as resume_rebuild_bases
from podium.conductor.resume import rebuild_iterations as resume_rebuild_iterations
from podium.conductor.subtemplate import (
    SUB_NS_SEP,
    SUB_TEMPLATE_TYPE,
    conversation_activation,
    namespaced,
    parse_step_path,
    rewrite_sub_template,
)
from podium.conductor.templates import (
    AUTO_REPLY_ENTRY,
    AUTO_REPLY_KEY,
    AUTO_REPLY_TYPE,
    BUILTIN_RESPONSE_KEY_SUFFIX,
    DEFAULT_MAX_PARALLEL,
    DETECTOR_LOOP_ENTRY,
    END_LITERAL,
    EVENT_GAP_TIMEOUT_SECONDS,
    FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE,
    FOR_EACH_TYPE,
    FORMATTER_SLOT_SUFFIX,
    LOOP_COUNT_DETECTOR_TYPE,
    branch_step_targets,
    resolve_first_token_timeout_seconds,
    step_provider_candidates,
    step_routing_tables,
)
from podium.ids import new_job_id, now_ts
from podium.llm_title import load_llm_config
from podium.serializers import (
    HUMAN_STEP_PROMPT_PLACEHOLDER,
    job_api_view,
    turn_to_api,
)
from podium.store import LockedRetryStore, Store, duration_ms
from podium.textutil import attachment_hint_blocks, text_content
from podium.usage import aggregate_job_usage, usage_json

logger = logging.getLogger("podium.engine")

# The bounded excerpt of an earlier attempt's output carried by the
# fresh-native-session fallback's Saved Progress section (Issue #289): enough
# to show what was already produced, without re-copying whole histories into
# the prompt (the history API stays the way to read the rest).
FRESH_SESSION_PROGRESS_CHARS = 4000

# Authoritative correction hints for the output-submit repair rerun ({reason} is the concrete failure)
SUBMIT_MISSING_HINT = (
    "You have not submitted the formatted result to the upstream service yet. "
    "Follow the HTTP API instructions given by the system, make the request with a tool, "
    "POST a result that satisfies the format requirements, and only then finish."
)
SUBMIT_INVALID_HINT = (
    "The formatted result you submitted does not satisfy the requirements (failure reason: {reason}). "
    "Submit a new JSON result that satisfies the requirements."
)
# Non-terminal job states (waiting to run / running)
JOB_NONTERMINAL = ("pending", "running")


@dataclass(slots=True)
class _JobPosition:
    """Track the most recently allocated job in one turn."""

    seq: int = 0
    step_id: str | None = None
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False, repr=False)

    @classmethod
    def from_jobs(cls, jobs: list[dict[str, Any]]) -> _JobPosition:
        """Restore the position from the job with the greatest sequence number."""
        latest = max(jobs, key=lambda job: int(job["seq"]), default=None)
        if latest is None:
            return cls()
        return cls(seq=int(latest["seq"]), step_id=str(latest["step_id"]))

    def reserve(self, step_id: str) -> _JobReservation:
        """Reserve the next sequence number until its database write finishes."""
        return _JobReservation(position=self, step_id=step_id)


@dataclass(slots=True)
class _JobReservation:
    """Update a job position only after the corresponding row is saved."""

    position: _JobPosition
    step_id: str
    seq: int = field(init=False)
    previous_step_id: str | None = field(init=False)

    async def __aenter__(self) -> _JobReservation:
        await self.position._lock.acquire()
        self.seq = self.position.seq + 1
        self.previous_step_id = self.position.step_id
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: object | None,
    ) -> None:
        self.position._lock.release()

    def commit(self) -> None:
        """Record the reserved job after its row has been saved."""
        self.position.seq = self.seq
        self.position.step_id = self.step_id


# The grace window after the formatter agent's final message for its POST submit to land
SUBMIT_GRACE_SECONDS = 10
_DEFAULT_SUBMIT_GRACE = object()

# Activation registration state enum (defined with the table; voided in use since the T2 split)
ACTIVATION_PENDING = "pending"  # registered, not yet entered
ACTIVATION_ENTERED = "entered"  # entered execution
ACTIVATION_VOIDED = "voided"  # voided (in use since T2)


class ActivationLedger:
    """In-memory mirror of the activation registrations (the database job_activations table is authoritative; built by the T1 aggregation).

    An activation = one "enter step X" registration produced by a transition
    hit: source job, wave number, state. Since the T2 split, the wait
    decision is implemented by the engine in the "forward" sense
    (`Engine._entry_satisfied`): the wait set of a step is complete when no
    other step exists that has been activated but has not finished its
    transition evaluation and whose in-budget rules point at that step. This
    mirror only keeps the in-memory view of states and registration order
    (the arrival payloads needed for rendering are maintained in the engine's
    arrivals table).
    """

    def __init__(self) -> None:
        self._items: dict[int, dict] = {}  # activation_id -> registration item

    def register(self, activation_id: int, *, wave_seq: int, target: str, state: str) -> None:
        """Register one activation (called at the same point as the database write)."""
        self._items[activation_id] = {
            "activation_id": activation_id,
            "wave_seq": wave_seq,
            "target": target,
            "state": state,
        }

    def mark(self, activation_id: int, state: str) -> None:
        """Update the state of one activation (pending -> entered when the step is entered; pending -> voided when removed from the queue on a failed termination)."""
        item = self._items.get(activation_id)
        if item is not None:
            item["state"] = state

    def wait_set(self, step_id: str) -> list[dict]:
        """The wait set of step X: all activations pointing at X (in registration order)."""
        return [item for item in self._items.values() if item["target"] == step_id]

    def pending_items(self) -> list[dict]:
        """All activations still pending (used to void queue removals on a failed termination)."""
        return [item for item in self._items.values() if item["state"] == ACTIVATION_PENDING]


class OrchestrationHandle:
    """Run handle of one orchestration: the user-cancel flag (cancel propagation §4.2) + context registration.

    A user cancel (cancel API) sets user_cancel_requested; the engine checks
    it after the current job reaches a terminal state — once set, no more
    transition evaluations and no more step entries, and the turn ends as
    cancelled. A step-level timeout (job cancelled) does not go through this
    flag; transition rules may route on status=cancelled (§4.8).
    deadline_exceeded is the turn-level timeout flag (total duration cap):
    once set, the engine also stops advancing and the turn ends as
    failed(turn_timeout). contexts registers every job context created by
    this orchestration (tokens / active mappings are released uniformly at
    the terminal state).
    """

    def __init__(self) -> None:
        self.user_cancel_requested = False
        self.deadline_exceeded = False
        # Issue #231: the stop came from the server shutting down, not from the
        # user. The engine stops advancing exactly like a user cancel, but the
        # terminal write is the interrupted state (incomplete +
        # error_code=server_restarted) so the restart recovery / auto-continue
        # treat it as interrupted work instead of a user decision.
        self.shutdown_requested = False
        self.contexts: list[ActiveTurn] = []


def blocks_to_user_text(blocks: list[dict]) -> str:
    """Render prompt blocks for the user-input section."""
    lines: list[str] = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            lines.append(str(block.get("text", "")))
        elif block.get("type") == "resource_link":
            uri = str(block.get("uri", ""))
            lines.append(uri if uri.startswith("file://") else f"file://{uri}")
    return "\n".join(line for line in lines if line)


def render_sub_template_inputs(inputs: list[tuple[str, str, str | None]]) -> str:
    """Render explicit call materials without treating them as turn input."""
    return "\n\n".join(
        render_additional_input(name=name, content=content, prompt_title=prompt_title)
        for name, content, prompt_title in inputs
    )


def merge_prompt_inputs(
    *groups: list[tuple[str, str, str | None]],
) -> list[tuple[str, str, str | None]]:
    """Merge prompt inputs while keeping the built-in original requirement once."""
    merged: list[tuple[str, str, str | None]] = []
    original_requirement_seen = False
    for group in groups:
        for key, content, prompt_title in group:
            if key == ORIGINAL_REQUIREMENT_ARTIFACT:
                if original_requirement_seen:
                    continue
                original_requirement_seen = True
            merged.append((key, content, prompt_title))
    return merged


def additional_input_title(step: dict, name: str) -> str | None:
    """Return the configured prompt title for one additional input, if present."""
    titles = step.get("extra_input_titles")
    if not isinstance(titles, dict):
        return None
    title = titles.get(name)
    return title if isinstance(title, str) else None


def input_snapshot_entry(*, name: str, present: bool, prompt_title: str | None = None) -> dict:
    """Build one stored input snapshot entry without changing the title text."""
    entry: dict = {"name": name, "present": present}
    if prompt_title is not None:
        entry["prompt_title"] = prompt_title
    return entry


def call_input_for_turn(user_input: str, call: dict | None) -> str:
    """Keep a restored call's saved context while showing the current turn input first."""
    if call is None:
        return user_input
    saved_input = str(call.get("user_input", user_input))
    if call.get("restored"):
        return f"{user_input}\n\n# Saved Call Input\n{saved_input}"
    return saved_input


def prompt_text_block(prompt_json: str) -> str | None:
    """Read a single saved text block, or report that the execution state is absent."""
    try:
        blocks = json.loads(prompt_json)
    except (json.JSONDecodeError, TypeError):
        return None
    if not isinstance(blocks, list) or len(blocks) != 1:
        return None
    block = blocks[0]
    if not isinstance(block, dict) or block.get("type") != "text":
        return None
    text = block.get("text")
    return text if isinstance(text, str) else None


class Engine:
    """The orchestration state machine: step advancement, transition evaluation, output entries processing, terminal-state decisions."""

    def __init__(
        self,
        *,
        store: Store,
        bus: Bus,
        runner,
        manager=None,
        home=None,
        submit_grace_seconds: float | None | object = _DEFAULT_SUBMIT_GRACE,
    ) -> None:
        # Locked statements retried at the store-call boundary: every Store
        # method is atomic, so one retry redoes only the failed call instead of
        # failing the whole turn with engine_error (Issue #328).
        self._store = LockedRetryStore(store)
        self._bus = bus
        self._runner = runner
        self._manager = manager
        # The podium home directory (for reading llm.json of the llm_endpoint channel); None disables the channel
        self._home = home
        # The grace window after the formatter agent's final message for its POST submit to land.
        # An explicit argument wins; otherwise the PODIUM_SUBMIT_GRACE_SECONDS env var (the e2e hook);
        # otherwise the default.
        if submit_grace_seconds is not _DEFAULT_SUBMIT_GRACE:
            self._submit_grace_seconds = submit_grace_seconds
        else:
            env_grace = os.environ.get("PODIUM_SUBMIT_GRACE_SECONDS")
            try:
                self._submit_grace_seconds = float(env_grace) if env_grace else SUBMIT_GRACE_SECONDS
            except ValueError:
                self._submit_grace_seconds = SUBMIT_GRACE_SECONDS
        # Output-submit waiters of formatter jobs (submit_token -> waiter dict with an
        # asyncio.Event and the validation outcome; the receiving endpoint resolves them)
        self._submit_waiters: dict[str, dict[str, Any]] = {}
        # Commit waiters of human steps (job_id -> (turn_id, Future); the
        # submit endpoint resolves them, C5 §4.10.2). Stored per job since
        # T3: when two branches pause at the same time, each waits and each
        # is answered. In the recovery scenario the waiter does not exist and
        # the submit endpoint goes down the resume path.
        self._human_waiters: dict[str, tuple[str, asyncio.Future]] = {}

    def resolve_output_submit(self, token: str, value: Any) -> tuple[bool, str | None]:
        """The receiving endpoint hands a submit to the waiting formatter job. Returns (known_token, error); a known token may reject an invalid or conflicting value."""
        waiter = self._submit_waiters.get(token)
        if waiter is None:
            return False, "unknown submit token (the job may have already finished)"
        error = check_format_value(waiter["format_spec"], value)
        if error is not None:
            if not waiter.get("accepted", False):
                waiter["error"] = error
            return True, error
        if waiter.get("accepted", False):
            if json.dumps(waiter["value"], sort_keys=True) == json.dumps(value, sort_keys=True):
                return True, None
            return True, "output already submitted"
        waiter["value"] = value
        waiter["error"] = None
        waiter["accepted"] = True
        waiter["event"].set()
        return True, None

    # ---- human-input waits (C5 / T3 multiple in flight) ----

    def resolve_human_input(self, turn_id: str, payload: dict, job_id: str | None = None) -> bool:
        """The submit endpoint wakes an in-flight wait. Returns False when the turn has no in-flight waiter (a submit after a process restart goes down the resume path).

        T3: waiters are stored per job (when two branches wait for a human
        submit at the same time, each waits and each is answered); with a
        job_id given, exactly that job's waiter is woken, otherwise the
        turn's single waiter is woken (same behavior as before for the
        single-wait scenario)."""
        target_job_id = job_id
        if target_job_id is None:
            candidates = [jid for jid, (tid, _) in self._human_waiters.items() if tid == turn_id]
            if len(candidates) != 1:
                return False
            target_job_id = candidates[0]
        entry = self._human_waiters.get(target_job_id)
        if entry is None or entry[0] != turn_id or entry[1].done():
            return False
        entry[1].set_result(payload)
        return True

    def has_human_waiter(self, turn_id: str) -> bool:
        """Whether the turn has an in-flight human waiter (used by the resume takeover decision)."""
        return any(
            tid == turn_id and not future.done() for tid, future in self._human_waiters.values()
        )

    def abandon_human_waiters(self, turn_id: str) -> None:
        """Abandon all waits of the turn (used by the turn-level timeout to end the waits): wake them with None (T3 multicast: parallel branches may hold several waiters at once)."""
        for tid, future in list(self._human_waiters.values()):
            if tid == turn_id and not future.done():
                future.set_result(None)

    def cancel_human_wait(self, turn_id: str) -> bool:
        """Wait termination triggered by the cancel API (C5 §4.10.3): wake all waiters of the turn with the None sentinel.

        The engine side closes the turn with a guarded update setting the job
        to cancelled and finishing per user_cancel_requested; if a submit has
        already landed concurrently (the job is already completed) this call
        has no effect. Returns whether any in-flight waiter was woken.
        """
        woke = False
        for tid, future in list(self._human_waiters.values()):
            if tid == turn_id and not future.done():
                future.set_result(None)
                woke = True
        return woke

    def abandon_human_waiter(self, turn_id: str) -> None:
        """Compatibility alias (historical singular name for existing call sites): same as abandon_human_waiters."""
        self.abandon_human_waiters(turn_id)

    # ---- public entry ----

    async def run_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        handle: OrchestrationHandle | None = None,
        resume_job_id: str | None = None,
        bridge: dict | None = None,
        resume_plan: ResumePlan | None = None,
    ) -> None:
        """Drive one orchestration turn to its terminal state (called by the TurnManager task; a single exit catches everything).

        The handle is created by the publisher (TurnManager) and hung on the
        placeholder context — the cancel window between publishing and engine
        start is closed through it (P2: a placeholder ctx without a handle
        makes the cancel ineffective in that window).
        resume_job_id (C5): after a process restart, continue from a submitted
        waiting_human job (transition evaluation continues; executed steps are
        not replayed).
        resume_plan (dimension two): the continuation plan after an abnormal
        ending — start running from the broken step, with artifacts and loop
        budgets inherited along the continuation chain.
        """
        if handle is None:
            handle = OrchestrationHandle()
        try:
            await self._run(
                handle,
                turn_id=turn_id,
                session_id=session_id,
                template=template,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                default_provider=default_provider,
                resume_job_id=resume_job_id,
                bridge=bridge,
                resume_plan=resume_plan,
            )
        except Exception as exc:  # noqa: BLE001 - engine internal exception guard: the turn must reach a terminal state
            logger.exception("orchestration turn %s engine exception", turn_id)
            # sqlite_errorname separates SQLITE_BUSY (the busy-handler wait was
            # spent) from SQLITE_BUSY_SNAPSHOT (a stale read snapshot) without
            # reproducing the statement timing (Issue #328)
            sqlite_errorname = getattr(exc, "sqlite_errorname", None)
            if sqlite_errorname:
                logger.error(
                    "orchestration turn %s engine exception sqlite error name: %s",
                    turn_id,
                    sqlite_errorname,
                )
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="failed",
                error_code="engine_error",
                error_message=str(exc)[:4096],
                jobs=[],
                template=template,
            )

    # ---- main loop ----

    async def resume_turn(
        self,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        resume_job_id: str,
        handle: OrchestrationHandle | None = None,
    ) -> None:
        """Continue from a submitted waiting_human job after a process restart (C5 §4.10.3).

        The state is rebuilt from the database: jobs / iterations / seq / loop
        budgets (transition audit); executed steps are not replayed — the
        engine goes straight into that job's transition evaluation and the
        subsequent advancement.
        """
        await self.run_turn(
            turn_id=turn_id,
            session_id=session_id,
            template=template,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            default_provider=default_provider,
            resume_job_id=resume_job_id,
            handle=handle,
        )

    # ---- main loop ----

    async def _insert_allocated_job(self, *, job_position: _JobPosition, **job: Any) -> int:
        """Insert one job and update the turn position after the row is saved."""
        step_id = str(job["step_id"])
        async with job_position.reserve(step_id) as reservation:
            return await self._insert_reserved_job(reservation=reservation, **job)

    async def _insert_reserved_job(self, *, reservation: _JobReservation, **job: Any) -> int:
        """Insert a job with an existing reservation and commit its turn position."""
        await self._store.insert_job(seq=reservation.seq, **job)
        reservation.commit()
        return reservation.seq

    async def _create_allocated_sub_template_call(
        self,
        *,
        job_position: _JobPosition,
        job: dict[str, Any],
        **call: Any,
    ) -> list[int] | None:
        """Create a sub-template job and update its position only when committed."""
        step_id = str(job["step_id"])
        async with job_position.reserve(step_id) as reservation:
            activation_ids = await self._store.create_sub_template_call(
                job={**job, "seq": reservation.seq}, **call
            )
            if activation_ids is not None:
                reservation.commit()
            return activation_ids

    async def _run(
        self,
        handle: OrchestrationHandle,
        *,
        turn_id: str,
        session_id: str,
        template: dict,
        workdir: str,
        prompt_blocks: list[dict],
        default_provider: str | None,
        resume_job_id: str | None = None,
        bridge: dict | None = None,
        resume_plan: ResumePlan | None = None,
    ) -> None:
        # The runtime step registry starts as a copy of the template's own
        # steps: entries join when sub-template calls are injected (a rewritten
        # child body's steps enter the same scheduling machinery under
        # namespaced ids, so the engine below never distinguishes them)
        steps: dict = dict(template.get("steps") or {})
        turn_row = await self._store.get_turn(turn_id)
        turn_number = await self._store.get_turn_number(session_id, turn_id)
        auto_choose_enabled = bool(turn_row and turn_row.get("auto_choose_enabled"))
        # The v4 routing tables (protocol of Issue #151): one ordered rule
        # table per step (step.routing; conditions self-describe their signal
        # entry) — the plural reader wraps it for the graph helpers
        tables_by_step: dict[str, list[dict]] = {}
        for step_id, step in steps.items():
            if not isinstance(step, dict):
                continue
            step_tables = step_routing_tables(step_id, step)
            if step_tables:
                tables_by_step[step_id] = step_tables
        # The live sub-template calls of this run: namespace -> call info
        # (parent step / rewritten child body / the synthetic return step /
        # the parent step's job row and wave). return_steps keys the synthetic
        # completion steps; template_of_step remembers which rewritten child
        # template owns an injected step, so formatter fallbacks and detector
        # reset lookups stay scoped to the child body they belong to
        sub_calls: dict[str, dict] = {}
        return_steps: dict[str, dict] = {}
        template_of_step: dict[str, dict] = {}
        call_of_step: dict[str, dict] = {}
        # Continuation chain (newest first): an ordinary turn is just itself; a
        # continuation turn is the whole chain. Artifact reads, append
        # accumulation, and loop budget rebuilds all follow this chain.
        chain: list[str] = await resume_chain_turn_ids(self._store, turn_id)
        startup_paths = {
            row["path_index"]: row for row in await self._store.list_turn_startup_paths(turn_id)
        }
        call_histories = await self._store.sub_template_histories(session_id, chain[-1])
        sub_call_job_ids: dict[str, str] = {}
        saved_sub_call_inputs: dict[str, str] = {}
        saved_sub_call_materials: dict[str, list[tuple[str, str, str | None]]] = {}
        saved_sub_call_materials_are_full: set[str] = set()
        for prior_turn_id in reversed(chain):
            for transition in await self._store.list_job_transitions_by_turn(prior_turn_id):
                try:
                    detail = json.loads(str(transition.get("detail_json") or "{}"))
                except json.JSONDecodeError:
                    continue
                namespace = detail.get("sub_call") if isinstance(detail, dict) else None
                from_job_id = transition.get("from_job_id")
                if isinstance(namespace, str) and isinstance(from_job_id, str):
                    sub_call_job_ids[namespace] = from_job_id
        for namespace, call_job_id in sub_call_job_ids.items():
            call_job = await self._store.get_job(call_job_id)
            if call_job is None:
                continue
            try:
                input_rows = json.loads(str(call_job.get("inputs_json") or "[]"))
            except (json.JSONDecodeError, TypeError):
                input_rows = []
            if isinstance(input_rows, list) and any(
                isinstance(row, dict) and row.get("material_scope") == "call" for row in input_rows
            ):
                saved_sub_call_materials[namespace] = [
                    (
                        str(row.get("display_name") or row.get("name")),
                        str(row["content"]),
                        row.get("prompt_title")
                        if isinstance(row.get("prompt_title"), str)
                        else None,
                    )
                    for row in input_rows
                    if isinstance(row, dict)
                    and row.get("material_scope") == "call"
                    and row.get("present") is True
                    and isinstance(row.get("content"), str)
                ]
                saved_sub_call_materials_are_full.add(namespace)
                continue
            if isinstance(input_rows, list) and any(
                isinstance(row, dict) and row.get("kind") == "extra" for row in input_rows
            ):
                saved_sub_call_materials[namespace] = [
                    (
                        str(row.get("display_name") or row.get("name")),
                        str(row["content"]),
                        row.get("prompt_title")
                        if isinstance(row.get("prompt_title"), str)
                        else None,
                    )
                    for row in input_rows
                    if isinstance(row, dict)
                    and row.get("kind") == "extra"
                    and isinstance(row.get("content"), str)
                ]
                continue
            saved_input = prompt_text_block(str(call_job.get("prompt_json") or ""))
            if saved_input is not None:
                saved_sub_call_inputs[namespace] = saved_input

        async def _conversation_for_entry(
            item: dict,
            step_id: str,
            step: dict,
            *,
            merged_ids: tuple[int, ...] = (),
            restoring: bool = False,
        ) -> str | None:
            activation_ids = list(merged_ids)
            if item.get("activation_id") is not None:
                activation_ids.append(item["activation_id"])
            # A join enters once for all arrivals. Later registrations already
            # include every earlier New selection through the persisted head.
            for activation_id in sorted(activation_ids, reverse=True):
                selected = await self._store.activation_conversation(activation_id)
                if selected is not None:
                    return selected
            if restoring:
                for prior_turn in chain:
                    rows = await self._store.list_jobs_by_turn(prior_turn)
                    for row in reversed(rows):
                        if (
                            row["kind"] == "step"
                            and row["step_id"] == step_id
                            and row.get("conversation")
                        ):
                            return row["conversation"]
            choice = conversation_activation(step_id, step)
            if not choice:
                return None
            return await self._store.reuse_conversation(
                session_id, choice["history_key"], choice["conversation_default"]
            )

        def _register_sub_call(call: dict) -> None:
            """Inject one rewritten sub-template call into the runtime step tables."""
            namespace = call["namespace"]
            if namespace in sub_calls:
                return
            sub_calls[namespace] = call
            rewritten = call["template"]
            for step_id, step_def in rewritten["steps"].items():
                # Old interrupted calls keep the pre-upgrade history identity.
                step_def["_history_scope"] = call_histories.get(
                    namespace, f"{chain[-1]}:{namespace}"
                )
                steps[step_id] = step_def
                template_of_step[step_id] = rewritten
                call_of_step[step_id] = call
                step_tables = step_routing_tables(step_id, step_def)
                if step_tables:
                    tables_by_step[step_id] = step_tables
            return_steps[call["return_step"]] = call
            call_of_step[call["return_step"]] = call

        def _ensure_step_present(step_id: str) -> None:
            """Inject the sub-template calls a namespaced step id walks through (resume restore).

            The start items and restored activations of a continuation turn may
            name child steps before any sub-template branch has run in this
            run; the namespace path pins the exact calls (parent step + entry
            ordinal, both persisted in the activation rows), so the same
            rewrite reproduces the same step ids, artifacts and conversation
            identities as the interrupted run.
            """
            if not isinstance(step_id, str) or step_id in steps or SUB_NS_SEP not in step_id:
                return
            parts = parse_step_path(step_id)
            if parts is None:
                return
            holder = parts[0]
            index = 1
            while index < len(parts):
                step_def = steps.get(holder)
                if not isinstance(step_def, dict) or step_def.get("type") != SUB_TEMPLATE_TYPE:
                    return
                namespace = f"{holder}{SUB_NS_SEP}{parts[index]}"
                if namespace not in sub_calls:
                    child = step_def.get("template")
                    if not isinstance(child, dict):
                        return
                    rewritten, return_id = rewrite_sub_template(child, namespace)
                    owner_call = call_of_step.get(holder)
                    selected_inputs = step_def.get("extra_inputs") or []
                    owner_materials = list((owner_call or {}).get("input_data") or [])
                    restored_materials = saved_sub_call_materials.get(namespace)
                    legacy_user_input = None
                    input_error = None
                    if restored_materials is None and selected_inputs:
                        legacy_user_input = saved_sub_call_inputs.get(namespace)
                        if legacy_user_input is None:
                            input_error = (
                                f"step {holder}: the saved input for sub-template call"
                                f" {namespace} is missing"
                            )
                    _register_sub_call(
                        {
                            "namespace": namespace,
                            "parent_step": holder,
                            "template": rewritten,
                            "source": child,
                            "return_step": return_id,
                            # The parent step's job row and wave are unknown
                            # here (the entry ran in a previous link turn); the
                            # return step completes the row left on the chain
                            "job_id": sub_call_job_ids.get(namespace),
                            "wave": None,
                            "input_data": (
                                list(restored_materials or [])
                                if namespace in saved_sub_call_materials_are_full
                                else merge_prompt_inputs(
                                    owner_materials, list(restored_materials or [])
                                )
                            ),
                            "legacy_user_input": legacy_user_input,
                            "restored": legacy_user_input is not None,
                            "input_error": input_error,
                        }
                    )
                index += 2
                if index >= len(parts):
                    break
                holder = f"{namespace}{SUB_NS_SEP}{parts[index - 1]}"

        def _sub_call_input_error(step_id: str) -> str | None:
            """Return the first missing saved input from this call or an outer call."""
            call = call_of_step.get(step_id)
            while call is not None:
                if call.get("input_error"):
                    return str(call["input_error"])
                call = call_of_step.get(str(call["parent_step"]))
            return None

        user_text = blocks_to_user_text(prompt_blocks)
        existing_jobs = await self._store.list_jobs_by_turn(turn_id)
        job_position = _JobPosition.from_jobs(existing_jobs)
        iterations: dict[str, int] = {}

        bases: dict[str, int] = {}
        # Activation registration counters: wave_seq is the wave number (T2
        # semantics: waves are only created by fan-out evaluations; a
        # single-target arrival belongs to the wave of its source job; the
        # entry's first job is wave 0) and activation seq is the registration
        # order; rebuilt from the database in continuation scenarios
        wave_box = {"value": 0}
        activation_seq_box = {"value": 0}
        ledger = ActivationLedger()
        # The activation ids alive in this run (registered, not yet irrelevant): the basis of
        # the consume=once cohort (the first prompt read marks the value as consumed by
        # exactly this set — parallel siblings read it, activations created later do not)
        live_activation_ids: set[int] = set()
        jobs: list[
            dict
        ] = []  # executed job rows (usage aggregation and the default final_response value)

        # ---- T2/T3 scheduling state (§4.2.3 / §4.3.2) ----
        # Ready queue: activations not yet entered (including the entry start
        # item / continuation start item) in activation order; admission is by
        # scanning (skipping activations that are not ready — never strict head-of-line)
        queue: list[dict] = []
        # Arrival payloads: step -> [arrivals] (source step, source job terminal
        # state, full output text, source iteration number) in arrival
        # registration order; a step consumes its whole group when entered
        # (merged into a single entry across waves)
        arrivals: dict[str, list[dict]] = {}
        # Set of steps that have been activated but not yet finished their transition evaluation (the forward-join wait decision's view)
        active_steps: set[str] = set()
        # Wave completion decision: a successful ending has been seen (a to:null hit or a terminal step finishing)
        success_seen = False
        # T3 running set: in-flight branch tasks -> branch info (item / wave / cancel flag / current jctx)
        running: dict[asyncio.Task, dict] = {}
        # How each wave runs and the parent-child relations between waves (the basis of subtree cancellation):
        # wave_modes[wave] = the mode (parallel / serial) of the wave's source step;
        # wave_parent[child wave] = the wave whose evaluation produced it (source_wave)
        wave_modes: dict[int, str] = {}
        wave_parent: dict[int, int | None] = {}
        # Cancelled waves (same-wave cancellation triggered by join=any / subtree cancellation; cancelled waves admit nothing more)
        cancelled_waves: set[int] = set()
        # In-flight process registration (multicast termination for the turn-level timeout; branches remove themselves when done)
        live_ctxs: list[ActiveTurn] = []
        # Template-level concurrency cap (§4.3.1: 1–8, default 3; formatters
        # count — while a branch task is alive, both its step and its formatter
        # job hold one in-flight slot)
        try:
            max_parallel = int(template.get("max_parallel") or DEFAULT_MAX_PARALLEL)
        except (TypeError, ValueError):
            max_parallel = DEFAULT_MAX_PARALLEL

        async def _fail(code: str, message: str) -> None:
            await self._finalize_turn(
                handle=handle,
                turn_id=turn_id,
                session_id=session_id,
                status="failed",
                error_code=code,
                error_message=message,
                jobs=jobs,
                template=template,
                chain=chain,
            )

        async def _void_remaining_queue() -> None:
            """On a failed / deadlock termination, register the activations not yet entered from the queue as voided."""
            for item in queue:
                activation_id = item["activation_id"]
                if activation_id is None:
                    continue
                ledger.mark(activation_id, ACTIVATION_VOIDED)
                await self._store.update_job_activation_state(activation_id, ACTIVATION_VOIDED)
            queue.clear()

        def _points_to(source_step: str, target_step: str) -> bool:
            """Whether any rule of source_step's routing table points at target_step (the outgoing edge of the forward decision)."""
            for table in tables_by_step.get(source_step, []):
                for branch in table["rules"]:
                    if target_step in branch_step_targets(branch):
                        return True
            return False

        def _entry_satisfied(item: dict) -> bool:
            """Forward-join wait decision (§4.2.3): there is no step S (S != this step) that has been activated but has not finished its transition evaluation and whose in-budget rules point at this step.

            Entry items triggered by join=any (force_ready) skip the forward
            wait — the first completed arrival enters immediately. Only the
            static outgoing edges of currently in-flight / not-yet-entered
            steps are checked; no full-graph reachability computation; a
            sibling branch stops blocking once it has finished its evaluation.
            """
            if item.get("force_ready"):
                return True
            step_id = item["step"]
            if step_id in return_steps:
                # A call's completion step waits until every other step of the
                # call has left the schedule (nothing of the namespace running,
                # queued or still activated): the sub-template's completion
                # event is produced only after all of its due branches ended
                prefix = namespaced(return_steps[step_id]["namespace"], "")
                for other in active_steps:
                    if other != step_id and str(other).startswith(prefix):
                        return False
                for queued_item in queue:
                    if queued_item["step"] != step_id and str(queued_item["step"]).startswith(
                        prefix
                    ):
                        return False
                for branch_info in running.values():
                    if branch_info["step"] != step_id and str(branch_info["step"]).startswith(
                        prefix
                    ):
                        return False
                return True
            for source in active_steps:
                if source == step_id:
                    continue
                if _points_to(source, step_id):
                    return False
            return True

        def _step_mode(step_id: str) -> str:
            """The execution mode declared by the step (default serial)."""
            return (steps.get(step_id) or {}).get("mode") or "serial"

        def _wave_descendants(wave: int) -> set[int]:
            """A wave and all its child waves (the scope of a subtree cancellation, §4.3.2 cancellation scope a)."""
            result = {wave}
            frontier = [wave]
            while frontier:
                current = frontier.pop()
                for child, parent in wave_parent.items():
                    if parent == current and child not in result:
                        result.add(child)
                        frontier.append(child)
            return result

        async def _cancel_branch(info: dict) -> None:
            """Cancel one in-flight branch: set the cancel flag and terminate its current process (the baton of the step or the formatter). The branch coroutine closes its books after the job reconciliation lands and then finishes per the flag — no transition evaluation and no new activations.

            A human step has no process (the branch task is parked on the
            future waiting for a human submit): wake that branch job's waiter
            with None (waiters are stored per job) so the branch coroutine
            reaches its reconciliation close — otherwise a fail-fast
            termination / join=any same-wave cancellation / human terminate
            close would deadlock on this never-returning wait (decision #16 a:
            subtree recursive cancellation covers the waits inside the subtree)."""
            info["ctl"]["cancelled"] = True
            jctx = info.get("jctx")
            if jctx is not None:
                await self._stop_job(jctx, cause="branch_cancel")
                if jctx.job_id is not None:
                    entry = self._human_waiters.get(jctx.job_id)
                    if entry is not None and not entry[1].done():
                        entry[1].set_result(None)

        async def _void_queue_item(item: dict) -> None:
            activation_id = item["activation_id"]
            if activation_id is None:
                return
            ledger.mark(activation_id, ACTIVATION_VOIDED)
            await self._store.update_job_activation_state(activation_id, ACTIVATION_VOIDED)

        async def _cancel_round_siblings(keep_item: dict, wave: int) -> None:
            """Same-wave cancellation after a join=any-triggered entry (§4.3.2 / decision #16):
            a) the cancellation scope = each branch of this wave and its whole subtree of child waves;
            b) arrivals already consumed / entered by other joins are not recalled (in-flight joins that declared join still run and are out of the cancellation scope);
            c) cross-wave pending arrivals pointing at the same step are voided without cancelling their source branches;
            d) serial waves apply equally (queue removal registers voided)."""
            waves = _wave_descendants(wave)
            cancelled_waves.update(waves)
            remaining: list[dict] = []
            for other in queue:
                if other is keep_item:
                    remaining.append(other)
                    continue
                if other["wave_seq"] in waves or other["step"] == keep_item["step"]:
                    await _void_queue_item(other)  # same-wave siblings / cross-wave pending voided
                else:
                    remaining.append(other)
            queue[:] = remaining
            await asyncio.gather(
                *(
                    _cancel_branch(info)
                    for task, info in running.items()
                    if not task.done()
                    and info["wave"] in waves
                    and (steps.get(info["step"]) or {}).get("join") is None
                )
            )

        def _copy_startup_marker(item: dict, result: dict) -> None:
            """Carry an unclaimed startup path through a non-agent step."""
            markers = item.get("startup_markers") or []
            if not markers:
                return
            result["startup_markers"] = [
                {**marker, "path": list(marker["path"])} for marker in markers
            ]

        async def _claim_startup_input(item: dict, step_id: str) -> None:
            """Bind one startup path to its first agent entry."""
            for marker in item.pop("startup_markers", []):
                path = list(marker["path"])
                if not path or path[-1] != step_id:
                    path.append(step_id)
                await self._store.set_startup_input_activation(
                    turn_id=turn_id,
                    path_index=marker["path_index"],
                    path=path,
                    activation_id=int(marker["activation_id"]),
                )

        async def _ensure_startup_agent_activation(item: dict, step_id: str) -> None:
            """Ensure every startup marker points at a job activation row."""
            markers = item.get("startup_markers") or []
            if not markers:
                return
            if item.get("activation_id") is None:
                activation_seq_box["value"] += 1
                activation_id = await self._store.create_startup_job_activation(
                    turn_id=turn_id,
                    seq=activation_seq_box["value"],
                    wave_seq=item["wave_seq"],
                    target_step_id=step_id,
                    created_at=now_ts(),
                )
                item["activation_id"] = activation_id
                ledger.register(
                    activation_id,
                    wave_seq=item["wave_seq"],
                    target=step_id,
                    state=ACTIVATION_PENDING,
                )
                live_activation_ids.add(activation_id)
            for marker in markers:
                marker.setdefault("activation_id", item["activation_id"])

        original_input_cache: tuple[str | None, list[dict]] | None = None

        async def _original_requirement_input() -> tuple[str | None, list[dict]]:
            """Read the source blocks of the built-in original requirement."""
            nonlocal original_input_cache
            if original_input_cache is not None:
                return original_input_cache
            for artifact_turn_id in chain:
                artifact = await self._store.get_artifact(
                    artifact_turn_id, ORIGINAL_REQUIREMENT_ARTIFACT
                )
                if artifact is None:
                    continue
                source_turn_id = artifact.get("source_turn_id")
                source_turn = (
                    await self._store.get_turn(str(source_turn_id))
                    if source_turn_id is not None
                    else None
                )
                try:
                    blocks = json.loads(str((source_turn or {}).get("prompt_json") or "[]"))
                except (json.JSONDecodeError, TypeError):
                    blocks = []
                original_input_cache = (
                    str(source_turn_id) if source_turn_id is not None else None,
                    blocks if isinstance(blocks, list) else [],
                )
                return original_input_cache
            original_input_cache = (None, [])
            return original_input_cache

        async def _run_branch(
            item: dict,
            merged_ids: tuple[int, ...],
            info: dict,
            *,
            branch_resume_job: str | None = None,
            apply_bridge: bool = False,
            snapshot_inputs: bool = False,
        ) -> dict:
            """Execute one branch: enter the step -> run the job (including formatting and artifact writes) -> transition evaluation. Returns the branch result (targets / waves / finish etc.); the turn terminal-state decision and the activation registration belong to the scheduling loop (§4.3.2 running set + completion-event driven).

            snapshot_inputs (the continuation start entry): the declared keys
            are read non-consuming — the broken step gets back exactly what
            it saw in the previous link turn (a value it consumed back then
            is still visible to it, but stays marked for everyone else)."""
            current_step = item["step"]
            extracted_output = None
            prev_output: str | None = None
            human_request: dict | None = None
            # The provider of the current attempt (set by the agent-step block; the
            # successful one is the formatter's fallback executor). Other step kinds
            # declare no provider.
            provider: str | None = None
            # Per failed provider attempt of this step entry (the multi-candidate
            # switch): "provider: reason" summaries for the all-candidates-failed
            # turn message; empty for every other step kind
            attempt_summaries: list[str] = []
            branch_ctxs: list[ActiveTurn] = []
            try:
                call_input_error = _sub_call_input_error(current_step)
                if call_input_error is not None:
                    return _branch_result(
                        item,
                        current_step,
                        "failed",
                        None,
                        None,
                        finish=(
                            "failed",
                            "sub_template_input_missing",
                            call_input_error,
                        ),
                    )
                if branch_resume_job is not None:
                    # ---- C5 recovery: a submitted human job goes straight into the shared close ----
                    job_row = jobs[-1]
                    job_id = branch_resume_job
                    status = job_row["status"]
                    prev_output = await self._job_response_text(turn_id, job_id)
                    extracted_output = await self._extracted_from_outputs(
                        turn_id, steps[current_step]
                    )
                elif current_step in return_steps:
                    # ---- the call's completion step (the rewritten child flow
                    # reached its successful ending): complete the parent step
                    # with the sub-template's final_response value and fall
                    # through to the shared completion path (the built-in
                    # step_response write + the parent step's routing) ----
                    call = return_steps[current_step]
                    parent_step = call["parent_step"]
                    final_text = await self._sub_template_final_response(chain, call)
                    job_id = call.get("job_id")
                    if job_id is None:
                        # A call continued after an interruption: complete the
                        # row the interrupted run left open on the chain (its
                        # interruption close was provisional; the row represents
                        # the call as a whole)
                        job_id = await self._locate_open_sub_job(chain, parent_step)
                    if job_id is None:
                        # Defensive: no open row exists; write a fresh completed row
                        job_id = new_job_id()
                        await self._insert_allocated_job(
                            job_position=job_position,
                            job_id=job_id,
                            turn_id=turn_id,
                            session_id=session_id,
                            kind="step",
                            step_id=parent_step,
                            iteration=iterations.get(parent_step, 1),
                            provider=SUB_TEMPLATE_TYPE,
                            agent=None,
                            workdir=workdir,
                            conversation=parent_step,
                            prompt_json="[]",
                            status="completed",
                            created_at=now_ts(),
                            step_type=SUB_TEMPLATE_TYPE,
                        )
                    else:
                        await self._store.update_job(
                            job_id, status="completed", finished_at=now_ts()
                        )
                    await self._publish_job_frame(job_id)
                    iterations[parent_step] = iterations.get(parent_step, 1)
                    current_step = parent_step
                    status = "completed"
                    prev_output = final_text
                    extracted_output = None
                    provider = None
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    # The parent step's transition continues its own wave (the
                    # return item rode a wave inside the call)
                    call_wave = call.get("wave")
                    if call_wave is not None:
                        item["wave_seq"] = call_wave
                    await _mark_entered(item, merged_ids)
                elif steps[current_step].get("type") == "human":
                    # ---- human step (§4.10): no spawn, waits for a human submit ----
                    step = steps[current_step]
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    job_id = new_job_id()
                    now = now_ts()
                    # The banner's input snapshot (D9): the declared keys' values at the
                    # moment of entering the wait. The read consumes (once entries are
                    # shown to the human and thereby delivered — the golden loop relies
                    # on this); re-rendering reads the snapshot stored in
                    # waiting_request_json, never the artifact again, so a parallel
                    # branch writing the same key cannot change what the confirming
                    # human sees
                    banner_inputs: list[tuple[str, str]] = []
                    human_inputs_snapshot: list[dict] = []
                    for key in step.get("extra_inputs") or []:
                        prompt_title = additional_input_title(step, key)
                        content = await artifacts_mod.read_artifact_for_prompt(
                            self._store,
                            chain,
                            key,
                            reader_activation_id=item["activation_id"],
                            live_activation_ids=live_activation_ids,
                        )
                        human_inputs_snapshot.append(
                            input_snapshot_entry(
                                name=key,
                                present=content is not None,
                                prompt_title=prompt_title,
                            )
                        )
                        if content is not None:
                            banner_inputs.append((key, content))
                    # jobs.provider is always set (NOT NULL): a human step declares no provider,
                    # so the session default provider is stored (or an empty string as a placeholder)
                    human_provider = default_provider or ""
                    # The request fact is composed once and saved twice in the same
                    # shape: the banner payload (waiting_request_json) and the
                    # job's first execution record (the question asked). A wait
                    # with options is a choice question, one without is a free
                    # input; the phase field is filled even for the single
                    # question form.
                    waiting_payload = declared_waiting_request(step, inputs=banner_inputs)
                    request_record_payload = {
                        "phase": waiting_payload.get("phase")
                        or ("choice" if waiting_payload.get("options") else "input"),
                        "title": str(waiting_payload.get("title") or ""),
                        "options": list(waiting_payload.get("options") or []),
                        "inputs": list(waiting_payload.get("inputs") or []),
                    }
                    await self._insert_allocated_job(
                        job_position=job_position,
                        job_id=job_id,
                        turn_id=turn_id,
                        session_id=session_id,
                        kind="step",
                        step_id=current_step,
                        iteration=iterations[current_step],
                        provider=human_provider,
                        agent=None,
                        workdir=step.get("workdir") or workdir,
                        conversation=current_step,
                        thought_level=None,
                        prompt_json=HUMAN_STEP_PROMPT_PLACEHOLDER,
                        status="waiting_human",
                        created_at=now,
                        inputs_json=json.dumps(human_inputs_snapshot, ensure_ascii=False),
                        # Wait kind: declared = the wait of a template-declared human step
                        # (no process, can survive a restart; one of the two wait kinds in §4.4).
                        # The request text is written into waiting_request_json (title = the
                        # step config summary, options = the marker enum, inputs = the
                        # snapshot of the declared keys), same path as agent_question; the
                        # client renders the full banner from it; see
                        # human_request.declared_waiting_request
                        wait_kind=WAIT_KIND_DECLARED,
                        waiting_request_json=json.dumps(waiting_payload, ensure_ascii=False),
                        # The template branch is the type fact: a human step never
                        # spawns, so the branch condition itself fixes step_type
                        # (jobs.provider stays the session-default placeholder and
                        # must not be read as the step type)
                        step_type="human",
                        # The question lands with the job row, never after it
                        record_type="human_requested",
                        record_payload=request_record_payload,
                    )
                    # the turn stays running (§4.10.3: the session-occupied semantics during the wait)
                    await self._store.update_turn(turn_id, status="running")
                    jctx = ActiveTurn(
                        turn_id=turn_id,
                        session_id=session_id,
                        provider=human_provider,
                        agent=None,
                        workdir=step.get("workdir") or workdir,
                        prompt_blocks=[],
                        token=secrets.token_urlsafe(32),
                        created_at=now,
                        job_id=job_id,
                        job_provider=human_provider,
                        conversation=current_step,
                        orchestration=handle,
                    )
                    handle.contexts.append(jctx)
                    info["jctx"] = jctx
                    branch_ctxs.append(jctx)
                    live_ctxs.append(jctx)
                    if self._manager is not None:
                        self._manager.adopt_job_context(jctx)
                    default_value = step.get("default_value") if auto_choose_enabled else None
                    if default_value is not None:
                        enum_entry = next(
                            entry
                            for entry in step["outputs"]
                            if entry["format"]["type"] == "enum"
                            and default_value in entry["format"]["values"]
                        )
                        await artifacts_mod.write_artifact(
                            self._store,
                            turn_id=turn_id,
                            session_id=session_id,
                            name=enum_entry["name"],
                            job_id=job_id,
                            content=json.dumps(default_value, ensure_ascii=False),
                            formatted=True,
                            format_spec=enum_entry["format"],
                            update_mode="overwrite",
                            consume=enum_entry.get("consume") or "always",
                            created_at=now_ts(),
                            chain_turn_ids=[turn_id],
                        )
                        # The answer fact lands with the completed state: the
                        # auto-picked choice is an answer with its own source
                        await self._store.complete_human_job(
                            job_id,
                            finished_at=now_ts(),
                            answer={"value": default_value, "source": "default"},
                        )
                        await self._store.insert_message(
                            turn_id=turn_id,
                            session_id=session_id,
                            message_id=f"ac_{job_id}",
                            role="system",
                            origin="auto_choose",
                            content_blocks=[{"type": "text", "text": default_value}],
                            content_text=default_value,
                            started_at=now_ts(),
                            ended_at=now_ts(),
                            job_id=job_id,
                        )
                    await self._publish_job_frame(job_id)
                    # Entry backfill mark (the job row exists by now, entry failure can no longer happen)
                    await _mark_entered(item, merged_ids)
                    # A configured default is applied immediately; otherwise the human
                    # step waits until a submit or an explicit turn cancellation.
                    payload = (
                        {"text": default_value, "verdict": default_value}
                        if default_value is not None
                        else await self._wait_human_submit(handle, turn_id, job_id)
                    )
                    if payload is None:
                        # The wait was terminated (cancel API / wave cancellation /
                        # turn-level timeout wake): guardedly land cancelled — if a
                        # submit landed concurrently, continue as completed.
                        # A shutdown wake lands the interrupted state instead
                        # (Issue #231): a restart is not a user decision, so the
                        # wait must survive into the recovery / auto-continue world
                        # as server_restarted, never as cancelled.
                        if handle.shutdown_requested:
                            applied = await self._store.interrupt_waiting_human_job(
                                job_id, error_code="server_restarted", finished_at=now_ts()
                            )
                        else:
                            applied = await self._store.cancel_waiting_human_job(
                                job_id, finished_at=now_ts()
                            )
                        if applied:
                            await self._publish_job_frame(job_id)
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = job_row["status"] if job_row else "failed"
                    prev_output = await self._job_response_text(turn_id, job_id)
                    if status == "completed":
                        # The transition values are read from the step's output entries (the artifacts table)
                        extracted_output = await self._extracted_from_outputs(turn_id, step)

                elif steps[current_step].get("type") == FOR_EACH_TYPE:
                    step = steps[current_step]
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    job_id = new_job_id()
                    now = now_ts()
                    snapshot_key = f"{current_step}.snapshot"
                    entries = await self._store.count_activations_to_step(chain, current_step)
                    snapshot = await artifacts_mod.read_artifact_chain(
                        self._store, chain, snapshot_key
                    )
                    saved = json.loads(snapshot) if snapshot is not None else None
                    if saved is not None and "version" not in saved:
                        # A snapshot written before artifact versions existed keeps
                        # its current position during the upgrade.
                        saved["version"] = (
                            await artifacts_mod.check_version(
                                self._store,
                                chain,
                                step["items"],
                                reader_activation_id=item["activation_id"],
                            )
                            or "legacy-unavailable"
                        )
                        await self._store.upsert_artifact(
                            turn_id=turn_id,
                            session_id=session_id,
                            name=snapshot_key,
                            job_id=job_id,
                            content=json.dumps(saved, ensure_ascii=False),
                            formatted=False,
                            format_json=None,
                            update_mode="overwrite",
                            consume="always",
                            created_at=now,
                        )
                    local_version = saved.get("version") if saved is not None else None
                    visible_version = (
                        await artifacts_mod.check_version(
                            self._store,
                            chain,
                            step["items"],
                            reader_activation_id=item["activation_id"],
                        )
                        if local_version is not None
                        else None
                    )
                    if local_version is None or (
                        visible_version is not None and visible_version != local_version
                    ):
                        source = await artifacts_mod.read_artifact_versioned(
                            self._store,
                            chain,
                            step["items"],
                            reader_activation_id=item["activation_id"],
                            live_activation_ids=live_activation_ids,
                        )
                        if source is None and saved is None:
                            return _branch_result(
                                item,
                                current_step,
                                "failed",
                                None,
                                None,
                                finish=(
                                    "failed",
                                    "for_each_missing_list",
                                    f"step {current_step}: the list artifact does not exist",
                                ),
                            )
                        if source is not None:
                            try:
                                values = json.loads(source[0])
                            except (TypeError, ValueError):
                                values = None
                            if not isinstance(values, list):
                                return _branch_result(
                                    item,
                                    current_step,
                                    "failed",
                                    None,
                                    None,
                                    finish=(
                                        "failed",
                                        "for_each_invalid_list",
                                        f"step {current_step}: the list artifact is not a valid JSON list",
                                    ),
                                )
                            saved = {"values": values, "version": source[1], "base": entries}
                            await self._store.upsert_artifact(
                                turn_id=turn_id,
                                session_id=session_id,
                                name=snapshot_key,
                                job_id=job_id,
                                content=json.dumps(saved, ensure_ascii=False),
                                formatted=False,
                                format_json=None,
                                update_mode="overwrite",
                                consume="always",
                                created_at=now,
                            )
                    values = saved["values"]
                    # Each entry to this step advances its own cursor. Once the
                    # list is exhausted, further entries keep reporting no item.
                    index = min(len(values), max(0, entries - saved["base"]))
                    has_item = index < len(values)
                    output = {
                        "index": index,
                        "total": len(values),
                        "has_item": has_item,
                        "item": values[index] if has_item else None,
                    }
                    item_format = next(
                        output_entry["format"]["items"]
                        for writer in steps.values()
                        for output_entry in writer.get("outputs") or []
                        if output_entry.get("name") == step["items"]
                    )
                    await self._insert_allocated_job(
                        job_position=job_position,
                        job_id=job_id,
                        turn_id=turn_id,
                        session_id=session_id,
                        kind="step",
                        step_id=current_step,
                        iteration=iterations[current_step],
                        provider=FOR_EACH_TYPE,
                        agent=None,
                        workdir=workdir,
                        conversation=current_step,
                        thought_level=None,
                        model=None,
                        prompt_json=json.dumps(
                            [
                                {
                                    "type": "text",
                                    "text": f"{step['items']}: {index + 1 if has_item else 0}/{len(values)}",
                                }
                            ],
                            ensure_ascii=False,
                        ),
                        status="completed",
                        created_at=now,
                        inputs_json=json.dumps(
                            [{"name": step["items"], "present": True}], ensure_ascii=False
                        ),
                        step_type=FOR_EACH_TYPE,
                        # The computation lands with the completed state: the
                        # actual input source (list entry and its version) plus
                        # this entry's output — the current item only, never
                        # the whole list
                        record_type="builtin_completed",
                        record_payload={
                            "step_type": FOR_EACH_TYPE,
                            "inputs": [{"name": step["items"], "version": str(saved["version"])}],
                            "output": output,
                        },
                    )
                    await self._publish_job_frame(job_id)
                    await _mark_entered(item, merged_ids)
                    for name, value in output.items():
                        await artifacts_mod.write_artifact(
                            self._store,
                            turn_id=turn_id,
                            session_id=session_id,
                            name=f"{current_step}.{name}",
                            job_id=job_id,
                            content=json.dumps(value, ensure_ascii=False),
                            formatted=True,
                            format_spec=item_format
                            if name == "item" and has_item
                            else {
                                "type": "boolean"
                                if name == "has_item"
                                else "number"
                                if name in ("index", "total")
                                else "string"
                            },
                            created_at=now_ts(),
                            chain_turn_ids=chain,
                        )
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = "completed"
                    prev_output = json.dumps(output, ensure_ascii=False)
                    extracted_output = {"has_item": has_item}
                elif steps[current_step].get("type") == LOOP_COUNT_DETECTOR_TYPE:
                    # ---- loop-count detector (v4 §4.4; expression executor):
                    # synchronous engine-side evaluation, no provider / process /
                    # agent resource. Reads the watched step's iteration count
                    # (inherited along the continuation chain via
                    # resume_rebuild_iterations); the expression output lands
                    # as the built-in string entry step_response ("true"/
                    # "false") and the hidden string→bool formatter writes the
                    # built-in boolean entry `loop`; routing follows the same
                    # table evaluation as any other step.
                    step = steps[current_step]
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    watch = str(step.get("watch"))
                    limit = int(step.get("limit", 1))

                    round_count = iterations.get(watch, 0) - bases.get(current_step, 0)
                    reached = round_count >= limit
                    value = "true" if reached else "false"
                    job_id = new_job_id()
                    now = now_ts()
                    await self._insert_allocated_job(
                        job_position=job_position,
                        job_id=job_id,
                        turn_id=turn_id,
                        session_id=session_id,
                        kind="step",
                        step_id=current_step,
                        iteration=iterations[current_step],
                        provider=LOOP_COUNT_DETECTOR_TYPE,
                        agent=None,
                        workdir=workdir,
                        conversation=current_step,
                        thought_level=None,
                        model=None,
                        prompt_json=json.dumps(
                            [
                                {
                                    "type": "text",
                                    "text": f"{watch} ran {round_count} times this turn "
                                    f"(total {iterations.get(watch, 0)}), limit is {limit}",
                                }
                            ],
                            ensure_ascii=False,
                        ),
                        status="completed",
                        created_at=now,
                        inputs_json="[]",
                        step_type=LOOP_COUNT_DETECTOR_TYPE,
                        # The computation lands with the completed state: the
                        # watch parameters plus the actual count this entry
                        # computed (the count is never recalculated on read)
                        record_type="builtin_completed",
                        record_payload={
                            "step_type": LOOP_COUNT_DETECTOR_TYPE,
                            "inputs": [
                                {
                                    "watch": watch,
                                    "limit": limit,
                                    "round_base": bases.get(current_step, 0),
                                }
                            ],
                            "output": {
                                "count": round_count,
                                "total": iterations.get(watch, 0),
                                "reached": reached,
                            },
                        },
                    )
                    await self._publish_job_frame(job_id)
                    # Entry backfill mark (same as the other step kinds: the job row exists)
                    await _mark_entered(item, merged_ids)
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = "completed"
                    prev_output = value
                    # The built-in step_response entry is written by the shared
                    # completion path below (same as any step); here only the
                    # hidden string→bool conversion lands (the boolean entry loop)
                    await artifacts_mod.write_artifact(
                        self._store,
                        turn_id=turn_id,
                        session_id=session_id,
                        name=f"{current_step}.{DETECTOR_LOOP_ENTRY}",
                        job_id=job_id,
                        content=json.dumps(reached, ensure_ascii=False),
                        formatted=True,
                        format_spec={"type": "boolean"},
                        update_mode="overwrite",
                        consume="always",
                        created_at=now_ts(),
                        chain_turn_ids=chain,
                    )
                    extracted_output = {DETECTOR_LOOP_ENTRY: reached}
                elif steps[current_step].get("type") == AUTO_REPLY_TYPE:
                    # ---- auto-reply (GitLab #276, templates.md §4.4.4):
                    # synchronous engine-side evaluation, no provider / agent /
                    # formatter resource. The reply count is read back from the
                    # newest completed record of this step instance on the
                    # continuation chain; the job row, its builtin_completed
                    # record and the two built-in entries (<step>.step_response
                    # + the boolean <step>.auto_reply) commit in ONE
                    # transaction, so parallel entries of the same instance are
                    # serialized and none of them computes from a stale count.
                    # Routing follows the same table evaluation as any step ----
                    step = steps[current_step]
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    job_id = new_job_id()
                    now = now_ts()
                    max_reply_count = int(step["max_reply_count"])
                    auto_reply_content = str(step["auto_reply_content"])
                    async with job_position.reserve(current_step) as reservation:
                        try:
                            outcome = await self._store.insert_auto_reply_completion(
                                job={
                                    "job_id": job_id,
                                    "turn_id": turn_id,
                                    "session_id": session_id,
                                    "kind": "step",
                                    "step_id": current_step,
                                    "iteration": iterations[current_step],
                                    "seq": reservation.seq,
                                    "provider": AUTO_REPLY_TYPE,
                                    "agent": None,
                                    "workdir": workdir,
                                    "conversation": current_step,
                                    "thought_level": None,
                                    "model": None,
                                    "prompt_json": json.dumps(
                                        [
                                            {
                                                "type": "text",
                                                "text": f"auto_reply: max {max_reply_count}"
                                                " replies allowed",
                                            }
                                        ],
                                        ensure_ascii=False,
                                    ),
                                    "status": "completed",
                                    "created_at": now,
                                    "wait_kind": None,
                                    "waiting_request_json": None,
                                    "attempt_no": None,
                                    "previous_job_id": None,
                                    "inputs_json": json.dumps(
                                        [
                                            {
                                                "max_reply_count": max_reply_count,
                                                "auto_reply_content": auto_reply_content,
                                            }
                                        ],
                                        ensure_ascii=False,
                                    ),
                                    "step_type": AUTO_REPLY_TYPE,
                                },
                                chain_turn_ids=chain,
                                step_id=current_step,
                                response_name=f"{current_step}{BUILTIN_RESPONSE_KEY_SUFFIX}",
                                boolean_name=f"{current_step}{AUTO_REPLY_KEY}",
                                step_response_consume=(step.get("step_response") or {}).get(
                                    "consume", "always"
                                ),
                                max_reply_count=max_reply_count,
                                auto_reply_content=auto_reply_content,
                            )
                        except artifacts_mod.ArtifactOverflow as exc:
                            # The size cap is enforced on the actual output at
                            # the write entry; an oversized reply fails the
                            # branch exactly like the shared completion path.
                            return _branch_result(
                                item,
                                current_step,
                                "failed",
                                None,
                                None,
                                finish=("failed", "artifact_overflow", str(exc)),
                            )
                        reservation.commit()
                    await self._publish_job_frame(job_id)
                    # Entry backfill mark (same as the other step kinds: the job row exists)
                    await _mark_entered(item, merged_ids)
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    status = "completed"
                    prev_output = outcome["step_response"]
                    # The routing boolean for the table evaluation (the same
                    # extracted-value shape the detector uses for `loop`)
                    extracted_output = {AUTO_REPLY_ENTRY: outcome["auto_reply"]}
                elif steps[current_step].get("type") == SUB_TEMPLATE_TYPE:
                    # ---- sub-template call entry (the parent step starts one
                    # call of the referenced template): resolve the call
                    # identity from the persistent entry count, inject the
                    # rewritten child body, snapshot the mapped inputs into the
                    # call's namespace and activate the child entry. The parent
                    # step's completion (job row / step_response / routing)
                    # belongs to the synthetic return step once the child flow
                    # ends ----
                    step = steps[current_step]
                    child_template = step.get("template")
                    if not isinstance(child_template, dict):
                        return _branch_result(
                            item,
                            current_step,
                            "failed",
                            None,
                            None,
                            finish=(
                                "failed",
                                "sub_template_snapshot_missing",
                                f"step {current_step}: the embedded sub-template copy is missing"
                                " from the execution snapshot",
                            ),
                        )
                    entries = await self._store.count_activations_to_step(chain, current_step)
                    namespace = f"{current_step}{SUB_NS_SEP}{entries}"
                    call_conversation = await _conversation_for_entry(
                        item, current_step, step, merged_ids=merged_ids, restoring=snapshot_inputs
                    )
                    await self._store.save_sub_template_history(
                        session_id, chain[-1], namespace, call_conversation
                    )
                    call_histories[namespace] = call_conversation
                    rewritten, return_id = rewrite_sub_template(child_template, namespace)
                    history_scope = call_histories.get(namespace, f"{chain[-1]}:{namespace}")
                    for rewritten_step in rewritten["steps"].values():
                        rewritten_step["_history_scope"] = history_scope
                    iterations[current_step] = iterations.get(current_step, 0) + 1
                    job_id = new_job_id()
                    now = now_ts()
                    # Each source is read once at call entry. Named mappings
                    # write the child's declared inputs, while extra_inputs are
                    # saved as explicit call materials shared by the child.
                    # Missing values are omitted from both uses. Consume-once
                    # marks and every durable call record are committed
                    # together, so an interruption cannot keep one without
                    # the other.
                    mapped_inputs = step.get("inputs") or {}
                    selected_inputs = step.get("extra_inputs") or []
                    source_keys = list(mapped_inputs.values()) + list(selected_inputs)
                    owner_call = call_of_step.get(current_step)
                    owner_materials = merge_prompt_inputs(
                        list((owner_call or {}).get("input_data") or [])
                    )
                    entry_target = str(rewritten["entry"])
                    next_activation_seq = activation_seq_box["value"] + 1
                    while True:
                        inputs_snapshot: list[dict] = []
                        input_values: list[tuple[str, str]] = []
                        source_values: dict[str, str | None] = {}
                        consumptions: list[dict] = []
                        for source_key in dict.fromkeys(source_keys):
                            preview = await artifacts_mod.preview_artifact_for_prompt(
                                self._store,
                                chain,
                                source_key,
                                reader_activation_id=item["activation_id"],
                                live_activation_ids=live_activation_ids,
                            )
                            source_values[source_key] = preview[0] if preview is not None else None
                            if preview is not None and preview[2] is not None:
                                consumptions.append(preview[2])
                        for input_name, source_key in mapped_inputs.items():
                            content = source_values[source_key]
                            inputs_snapshot.append(
                                {
                                    "name": input_name,
                                    "source": source_key,
                                    "kind": "mapped",
                                    "present": content is not None,
                                    **({"content": content} if content is not None else {}),
                                }
                            )
                            if content is not None:
                                input_values.append((input_name, content))
                        selected_contents: list[tuple[str, str, str | None]] = []
                        selected_material_rows: list[dict] = []
                        missing_selected_rows: list[dict] = []
                        original_requirement_seen = any(
                            name == ORIGINAL_REQUIREMENT_ARTIFACT
                            for name, _content, _title in owner_materials
                        )
                        for source_key in selected_inputs:
                            content = source_values[source_key]
                            prompt_title = additional_input_title(step, source_key)
                            display_key = (
                                source_key.removeprefix(f"{owner_call['namespace']}{SUB_NS_SEP}")
                                if owner_call
                                else source_key
                            )
                            if content is not None:
                                if (
                                    display_key == ORIGINAL_REQUIREMENT_ARTIFACT
                                    and original_requirement_seen
                                ):
                                    continue
                                selected_contents.append((display_key, content, prompt_title))
                                selected_material_rows.append(
                                    {
                                        "name": source_key,
                                        "display_name": display_key,
                                        "kind": "extra",
                                        "material_scope": "call",
                                        "present": True,
                                        "content": content,
                                        **(
                                            {"prompt_title": prompt_title}
                                            if prompt_title is not None
                                            else {}
                                        ),
                                    }
                                )
                                if display_key == ORIGINAL_REQUIREMENT_ARTIFACT:
                                    original_requirement_seen = True
                            else:
                                missing_selected_rows.append(
                                    {
                                        "name": source_key,
                                        "display_name": display_key,
                                        "kind": "extra",
                                        "material_scope": "call",
                                        "present": False,
                                        **(
                                            {"prompt_title": prompt_title}
                                            if prompt_title is not None
                                            else {}
                                        ),
                                    }
                                )
                        call_materials = merge_prompt_inputs(owner_materials, selected_contents)
                        inputs_snapshot.extend(missing_selected_rows)
                        inputs_snapshot.extend(
                            {
                                "name": name,
                                "display_name": name,
                                "kind": "inherited",
                                "material_scope": "call",
                                "present": True,
                                "content": content,
                                **(
                                    {"prompt_title": prompt_title}
                                    if prompt_title is not None
                                    else {}
                                ),
                            }
                            for name, content, prompt_title in owner_materials
                        )
                        inputs_snapshot.extend(selected_material_rows)
                        call_text = (
                            render_sub_template_inputs(call_materials)
                            if call_materials
                            else (
                                f"sub-template call {step.get('template_ref') or ''}: {namespace}"
                            )
                        )
                        try:
                            ensure_prompt_size(call_text)
                        except PromptAssemblyError as exc:
                            return _branch_result(
                                item,
                                current_step,
                                "failed",
                                None,
                                None,
                                finish=("failed", PROMPT_ASSEMBLY_ERROR, str(exc)),
                            )
                        call_prompt = [{"type": "text", "text": call_text}]
                        activation_created_at = now_ts()
                        activation_ids = await self._create_allocated_sub_template_call(
                            job_position=job_position,
                            job={
                                "job_id": job_id,
                                "turn_id": turn_id,
                                "session_id": session_id,
                                "kind": "step",
                                "step_id": current_step,
                                "iteration": iterations[current_step],
                                "provider": SUB_TEMPLATE_TYPE,
                                "agent": None,
                                "workdir": workdir,
                                "conversation": call_conversation,
                                "thought_level": None,
                                "model": None,
                                "prompt_json": json.dumps(call_prompt, ensure_ascii=False),
                                "status": "running",
                                "created_at": now,
                                "wait_kind": None,
                                "waiting_request_json": None,
                                "inputs_json": json.dumps(inputs_snapshot, ensure_ascii=False),
                                "attempt_no": None,
                                "previous_job_id": None,
                                "step_type": SUB_TEMPLATE_TYPE,
                            },
                            consumptions=consumptions,
                            mapped_artifacts=[
                                {
                                    "turn_id": turn_id,
                                    "session_id": session_id,
                                    "name": namespaced(namespace, input_name),
                                    "job_id": job_id,
                                    "formatted": False,
                                    "format_json": None,
                                    "update_mode": "overwrite",
                                    "content": content,
                                    "created_at": activation_created_at,
                                    "consume": "always",
                                }
                                for input_name, content in input_values
                            ],
                            transition={
                                "turn_id": turn_id,
                                "from_job_id": job_id,
                                "step_id": current_step,
                                "matched": 0,
                                "detail_json": json.dumps(
                                    {
                                        "job_status": "running",
                                        "sub_call": namespace,
                                        "rules": [
                                            {
                                                "index": 0,
                                                "when": True,
                                                "to": entry_target,
                                                "matched": True,
                                            }
                                        ],
                                    },
                                    ensure_ascii=False,
                                ),
                                "next_step_id": entry_target,
                                "created_at": activation_created_at,
                            },
                            activations=[
                                {
                                    **conversation_activation(
                                        entry_target, rewritten["steps"][entry_target]
                                    ),
                                    "seq": next_activation_seq,
                                    "wave_seq": item["wave_seq"],
                                    "source_job_id": job_id,
                                    "target_step_id": entry_target,
                                    "state": ACTIVATION_PENDING,
                                    "created_at": activation_created_at,
                                }
                            ],
                        )
                        if activation_ids is not None:
                            break
                    activation_seq_box["value"] = next_activation_seq
                    _register_sub_call(
                        {
                            "namespace": namespace,
                            "parent_step": current_step,
                            "template": rewritten,
                            "source": child_template,
                            "return_step": return_id,
                            "job_id": job_id,
                            "wave": item["wave_seq"],
                            "iteration": iterations[current_step],
                            "input_data": call_materials,
                            "legacy_user_input": None,
                            "restored": False,
                            "input_error": None,
                        }
                    )
                    for activation_id in activation_ids:
                        ledger.register(
                            activation_id,
                            wave_seq=item["wave_seq"],
                            target=entry_target,
                            state=ACTIVATION_PENDING,
                        )
                        live_activation_ids.add(activation_id)
                    await _mark_entered(item, merged_ids)
                    await self._publish_job_frame(job_id)
                    job_row = await self._store.get_job(job_id)
                    if job_row is not None:
                        jobs.append(job_row)
                    # The branch result mirrors a transition evaluation: the
                    # child entry is the single activation produced; the parent
                    # step itself is not completed (not a turn-level success)
                    result = {
                        "step": current_step,
                        "wave": item["wave_seq"],
                        "status": "completed",
                        "job_id": job_id,
                        "prev_output": None,
                        "iteration": iterations[current_step],
                        "human_request": None,
                        "skipped": False,
                        "finish": None,
                        "success": False,
                        "targets": [entry_target],
                        "waves": {entry_target: item["wave_seq"]},
                        "activation_ids": activation_ids,
                        "extracted_output": None,
                    }
                    _copy_startup_marker(item, result)
                    return result
                else:
                    # ---- agent step ----
                    step = steps[current_step]
                    selected_conversation = await _conversation_for_entry(
                        item, current_step, step, merged_ids=merged_ids, restoring=snapshot_inputs
                    )
                    conversation = selected_conversation or current_step
                    if selected_conversation is None and step.get("conversation_scope") == "item":
                        source_step = next(
                            key[:-5]
                            for key in step.get("extra_inputs") or []
                            if key.endswith(".item")
                            and (steps.get(key[:-5]) or {}).get("type") == FOR_EACH_TYPE
                        )
                        current_index = await artifacts_mod.read_artifact_chain(
                            self._store, chain, f"{source_step}.index"
                        )
                        if current_index is None:
                            return _branch_result(
                                item,
                                current_step,
                                "failed",
                                None,
                                None,
                                finish=(
                                    "failed",
                                    "for_each_item_missing",
                                    f"step {current_step}: current list item not found",
                                ),
                            )
                        identity = f"{chain[-1]}:{current_step}:{source_step}:{current_index}"
                        conversation = (
                            "item_" + hashlib.blake2s(identity.encode(), digest_size=12).hexdigest()
                        )
                    # The candidates come from the step's own declaration only (write-time
                    # validation guarantees the shape for saved templates, Issue #201); no
                    # session-default fallback. The guard below stays as the execution
                    # result for legacy templates lacking a provider — not a validation.
                    candidates = step_provider_candidates(step)
                    if not candidates:
                        return _branch_result(
                            item,
                            current_step,
                            "failed",
                            None,
                            None,
                            finish=(
                                "failed",
                                "provider_missing",
                                f"step {current_step}: no provider could be resolved",
                            ),
                        )
                    await _ensure_startup_agent_activation(item, current_step)
                    iterations[current_step] = iterations.get(current_step, 0) + 1

                    # ---- three-part assembly (§4.1): inputs are read per the declared
                    # keys from the artifact table; a key without a value is omitted
                    # (the omit-if-missing rule — a first run / rework entry may
                    # legitimately have no fresh value for a key) ----
                    extra: list[tuple[str, str, str | None]] = []
                    inputs_snapshot: list[dict] = []
                    for key in step.get("extra_inputs") or []:
                        prompt_title = additional_input_title(step, key)
                        # Artifacts are read along the continuation chain: artifacts
                        # within a chain inherit across turns (an ordinary turn's
                        # chain is just itself, behavior unchanged). The prompt read
                        # honors the consume declaration (once = consumed by the
                        # reader cohort — this activation plus the alive siblings);
                        # the continuation start entry reads non-consuming (the broken
                        # step gets back exactly what it saw in the previous link)
                        if snapshot_inputs:
                            content = await artifacts_mod.read_artifact_chain(
                                self._store, chain, key
                            )
                        else:
                            content = await artifacts_mod.read_artifact_for_prompt(
                                self._store,
                                chain,
                                key,
                                reader_activation_id=item["activation_id"],
                                live_activation_ids=live_activation_ids,
                            )
                        inputs_snapshot.append(
                            input_snapshot_entry(
                                name=key,
                                present=content is not None,
                                prompt_title=prompt_title,
                            )
                        )
                        if content is not None:
                            extra.append((key, content, prompt_title))
                    owning_call = call_of_step.get(current_step)
                    call_materials = list((owning_call or {}).get("input_data") or [])
                    prompt_inputs = merge_prompt_inputs(call_materials, extra)
                    receives_turn_input = bool(item.get("startup_markers"))
                    legacy_call_input = (owning_call or {}).get("legacy_user_input")
                    legacy_delivery = not startup_paths
                    selected_original_requirement = any(
                        key == ORIGINAL_REQUIREMENT_ARTIFACT
                        for key, _content, _title in prompt_inputs
                    )
                    original_source_turn_id: str | None = None
                    original_blocks: list[dict] = []
                    if selected_original_requirement:
                        (
                            original_source_turn_id,
                            original_blocks,
                        ) = await _original_requirement_input()
                    same_source = (
                        receives_turn_input
                        and selected_original_requirement
                        and original_source_turn_id == turn_id
                    )
                    if legacy_call_input is not None:
                        step_user_input = call_input_for_turn(
                            user_text,
                            {
                                "user_input": legacy_call_input,
                                "restored": bool((owning_call or {}).get("restored")),
                            },
                        )
                    elif (receives_turn_input or legacy_delivery) and not same_source:
                        step_user_input = user_text
                    else:
                        step_user_input = None
                    # C6 orchestration-switch bridge: only the first job of the entry step consumes it, once
                    bridge_text = None
                    if apply_bridge:
                        bridge_text = render_bridge_sections(
                            prev_response=bridge.get("prev_response"),
                            history_url=bridge.get("history_url", ""),
                        )
                    # The base prompt (original input + step instruction + inputs +
                    # attachments) is assembled once per entry: every provider attempt
                    # delivers the same original objective, only the execution
                    # environment hint names its own provider. The consume=once inputs
                    # stay readable for the later attempts — the reading cohort is this
                    # entry's activation, and an attempt reuses it.
                    base_prompt = render_step_prompt(
                        user_input=step_user_input,
                        config=str(step.get("config", "")),
                        extra_inputs=prompt_inputs,
                        bridge_text=bridge_text,
                    )
                    # W3 attachment path assembly: the extra section is appended as an
                    # independent text block after the initial block list (generated
                    # from the file:// resource_link blocks of the turn's original
                    # blocks; with no attachments it equals the current single-text-block
                    # list). The extra section only rides with the initial block list —
                    # neither the format-repair correction hint of a rerun
                    # (prompt_blocks fully replaced by STEP_CORRECTION_HINT) nor the
                    # formatter prompt gets it attached
                    base_prompt_blocks = [
                        {"type": "text", "text": base_prompt},
                        *(
                            attachment_hint_blocks(prompt_blocks)
                            if (receives_turn_input or legacy_delivery) and not same_source
                            else []
                        ),
                        *(
                            attachment_hint_blocks(original_blocks)
                            if selected_original_requirement
                            else []
                        ),
                    ]

                    # ---- ordered candidate attempts (one pass per step entry) ----
                    # The first candidate runs by default; on its failure the next one
                    # takes over, so the template flow survives a single provider's
                    # problem (quota exhaustion being the common case). Strictly one
                    # attempt per candidate, in the declared order; a step re-entry
                    # (routing back) starts from the first candidate again.
                    # The step-level timeout is a deadline for the whole entry: the
                    # remaining time is carried across attempts, never reset by a switch.
                    step_deadline = (
                        time.monotonic() + step.get("timeout_seconds")
                        if step.get("timeout_seconds")
                        else None
                    )
                    previous_job_id: str | None = None
                    previous_provider: str | None = None
                    previous_reason: str | None = None
                    # The attempt plan starts as the declared candidates; the one
                    # fresh-native-session fallback (Issue #289) is appended at
                    # runtime after a startup failure, so it never appears in
                    # template validation (duplicate providers stay rejected there).
                    attempt_plan: list[dict] = list(candidates)
                    fresh_fallback_used = False
                    for attempt_no, candidate in enumerate(attempt_plan, start=1):
                        provider = candidate["provider"]
                        agent_value = candidate.get("agent")
                        thought_value = candidate.get("thought_level")
                        model_value = candidate.get("model")
                        # Continuation note (a switched or fallback attempt only): an
                        # independent English text block appended after the original
                        # task and the attachments, before the generic execution rules
                        # and the environment hint — the original task stays the first
                        # block (baton's skill-token translation). A provider switch
                        # gets the continuation note (inspect records, do not repeat
                        # completed actions); the fresh-native-session fallback gets
                        # its own note (nothing ran before — start from the
                        # beginning). podium does not copy the previous attempt's
                        # history into the prompt.
                        attempt_blocks = base_prompt_blocks
                        if previous_job_id is not None and candidate.get("new_session"):
                            # Fresh-native-session fallback prompt (Issue #289): the
                            # new thread inherits no native context, so the prompt must
                            # deliver the task context, not point at query addresses
                            # alone. Two additions on top of the base blocks:
                            # - the original requirement (text + attachment section)
                            #   when the step does not already declare it as an input;
                            # - the entry's saved progress: the latest non-empty output
                            #   of this step's earlier attempts (bounded excerpt), so
                            #   the fresh session knows what was already produced.
                            fresh_extra_blocks: list[dict] = []
                            if not selected_original_requirement:
                                _src_turn, requirement_blocks = await _original_requirement_input()
                                if requirement_blocks:
                                    fresh_extra_blocks.append(
                                        {
                                            "type": "text",
                                            "text": render_additional_input(
                                                name=ORIGINAL_REQUIREMENT_ARTIFACT,
                                                content=text_content(requirement_blocks),
                                                prompt_title="Original Requirement",
                                            ),
                                        }
                                    )
                                    fresh_extra_blocks.extend(
                                        attachment_hint_blocks(requirement_blocks)
                                    )
                            progress_text = ""
                            for earlier in reversed(jobs):
                                earlier_text = (
                                    await self._job_response_text(turn_id, earlier["job_id"])
                                ) or ""
                                if earlier_text.strip():
                                    progress_text = earlier_text.strip()[
                                        :FRESH_SESSION_PROGRESS_CHARS
                                    ]
                                    break
                            attempt_blocks = [
                                *base_prompt_blocks,
                                *fresh_extra_blocks,
                                render_fresh_session_note(
                                    previous_job_id=previous_job_id,
                                    session_id=session_id,
                                    turn_id=turn_id,
                                    server_base_url=getattr(self._runner, "server_base_url", ""),
                                    progress_text=progress_text or None,
                                ),
                            ]
                        elif previous_job_id is not None:
                            attempt_blocks = [
                                *base_prompt_blocks,
                                render_continuation_note(
                                    previous_provider=previous_provider or "",
                                    error_summary=previous_reason or "",
                                    previous_job_id=previous_job_id,
                                    session_id=session_id,
                                    turn_id=turn_id,
                                    step_id=current_step,
                                    server_base_url=getattr(self._runner, "server_base_url", ""),
                                ),
                            ]
                        async with job_position.reserve(current_step) as reservation:
                            # Execution environment hint (implicit injection): appended to
                            # the end (after the attachment section), carrying this job's
                            # reserved sequence and the preceding job's step. The length
                            # check and database write run under the same reservation, so a
                            # rejected prompt does not advance the turn position.
                            job_prompt_blocks = append_environment_hint(
                                attempt_blocks,
                                session_id=session_id,
                                turn_id=turn_id,
                                provider=provider,
                                server_base_url=getattr(self._runner, "server_base_url", ""),
                                step_id=current_step,
                                turn_number=turn_number,
                                job_number=reservation.seq,
                                previous_job_step_id=reservation.previous_step_id,
                            )
                            # The length protection covers the full delivered content (§4.1):
                            # prompt text + attachment sections over 1 MiB fail with
                            # prompt_assembly_error, never truncated. A prompt assembly error
                            # is not a provider failure: no switch, the entry closes failed.
                            try:
                                ensure_prompt_size(
                                    "".join(str(b.get("text", "")) for b in job_prompt_blocks)
                                )
                            except PromptAssemblyError as exc:
                                return _branch_result(
                                    item,
                                    current_step,
                                    "failed",
                                    None,
                                    None,
                                    finish=("failed", PROMPT_ASSEMBLY_ERROR, str(exc)),
                                )

                            # ---- job row and execution context (one row per attempt) ----
                            job_id = new_job_id()
                            now = now_ts()
                            await self._insert_reserved_job(
                                reservation=reservation,
                                job_id=job_id,
                                turn_id=turn_id,
                                session_id=session_id,
                                kind="step",
                                step_id=current_step,
                                iteration=iterations[current_step],
                                provider=provider,
                                agent=agent_value,
                                workdir=step.get("workdir") or workdir,
                                conversation=conversation,
                                thought_level=thought_value,
                                model=model_value,
                                prompt_json=json.dumps(job_prompt_blocks, ensure_ascii=False),
                                status="pending",
                                created_at=now,
                                inputs_json=json.dumps(inputs_snapshot, ensure_ascii=False),
                                attempt_no=attempt_no,
                                previous_job_id=previous_job_id,
                                # The engine's fall-through branch is the agent step
                                # (every non-human / for_each / detector step spawns);
                                # provider-switch attempts belong to the same step, so
                                # every attempt row carries the same step_type
                                step_type="agent",
                            )
                        if attempt_no == 1:
                            await _claim_startup_input(item, current_step)
                        jctx = ActiveTurn(
                            turn_id=turn_id,
                            session_id=session_id,
                            provider=provider,
                            agent=agent_value,
                            workdir=step.get("workdir") or workdir,
                            prompt_blocks=job_prompt_blocks,
                            token=secrets.token_urlsafe(32),
                            created_at=now,
                            thought_level=thought_value,
                            model=model_value,
                            first_token_timeout_seconds=resolve_first_token_timeout_seconds(
                                step, candidates, attempt_no
                            ),
                            event_gap_timeout_seconds=EVENT_GAP_TIMEOUT_SECONDS,
                            job_id=job_id,
                            job_provider=provider,
                            conversation=conversation,
                            # The fresh-native-session fallback attempt (Issue #289):
                            # spawn argv carries --new-session=true so baton starts a
                            # new native session instead of resuming the failed one
                            new_session=bool(candidate.get("new_session")),
                            orchestration=handle,
                            # The dispatch record hides the injected server
                            # address (the environment hint / the continuation
                            # note embed it); nothing else in a step prompt is
                            # a known-injected secret
                            prompt_redaction_secrets=[
                                ("server_address", getattr(self._runner, "server_base_url", ""))
                            ],
                        )
                        handle.contexts.append(jctx)
                        info["jctx"] = jctx
                        branch_ctxs.append(jctx)
                        live_ctxs.append(jctx)
                        if self._manager is not None:
                            self._manager.adopt_job_context(jctx)
                        await self._publish_job_frame(job_id)
                        if attempt_no == 1:
                            # Entry backfill mark (supplementary registration C: entered
                            # is marked only after the job row exists; the switch attempts
                            # belong to the same activation — already marked)
                            await _mark_entered(item, merged_ids)

                        # ---- execution (no in-job contract parsing anymore: structured results arrive by submit) ----
                        remaining = (
                            step_deadline - time.monotonic() if step_deadline is not None else None
                        )
                        outcome = await self._run_with_step_timeout(jctx, None, remaining)
                        # Human-request close flag (written by baton_ws after the
                        # terminate decision is delivered; baton closes only after
                        # receiving the decision, so the value is settled by now)
                        human_request = jctx.human_request
                        job_row = await self._store.get_job(job_id)
                        if job_row is not None:
                            jobs.append(job_row)
                        status = job_row["status"] if job_row else outcome.status
                        prev_output = await self._job_response_text(turn_id, job_id)
                        if status == "completed":
                            break
                        # ---- switch decision: the execution reasons first, then the job
                        # status ----. A user cancel / turn deadline / wave cancellation /
                        # human-request terminate closes the entry regardless of the job
                        # status (an incomplete from those reasons never switches); a step
                        # timeout lands as job status cancelled with none of the flags —
                        # also no switch. failed / error switch; an in-engine incomplete is
                        # an unexpected process exit while the service is running (the
                        # restart / startup-recovery incompletes are closed outside this
                        # loop and reach a new turn as a fresh entry) — also switches.
                        if info["ctl"]["cancelled"]:
                            break
                        if handle.user_cancel_requested:
                            break
                        if handle.deadline_exceeded:
                            break
                        if (
                            human_request is not None
                            and human_request.get("action") == ON_HUMAN_REQUEST_TERMINATE
                        ):
                            break
                        if status not in ("failed", "error", "incomplete"):
                            break
                        # ---- the one fresh-native-session fallback (Issue #289) ----
                        # A failure to resume the stored native session (nothing
                        # ever executed: session_started never arrived, the terminal
                        # state is one of the two establishment-failure shapes, and
                        # a stored binding existed for this step's conversation) gets
                        # exactly one same-provider retry in a brand-new native
                        # session, inserted as the next attempt of this entry. The
                        # normal switch guards above have already ruled out a user
                        # cancel, the turn/step deadline and a human-request
                        # terminate; the step deadline carries over, so the retry
                        # never resets the entry's time budget. Only the first such
                        # failure in an entry qualifies — a fallback that fails again
                        # ends the entry by the normal rules.
                        if not fresh_fallback_used and startup_failure_signature(
                            status=status,
                            error_code=(job_row or {}).get("error_code"),
                            exit_code=(job_row or {}).get("exit_code"),
                            session_started=jctx.session_started.is_set(),
                            resumed_native_session=(
                                await self._store.get_binding(
                                    session_id, provider, conversation or "main"
                                )
                                is not None
                            ),
                            failure_message=(job_row or {}).get("error_message"),
                        ):
                            fresh_fallback_used = True
                            # Inserted immediately after the failed attempt (not
                            # appended): the flow agreed for Issue #289 is that a
                            # startup failure of one provider is retried once in a
                            # fresh session of the SAME provider before any other
                            # candidate takes over.
                            attempt_plan.insert(attempt_no, {**candidate, "new_session": True})
                            logger.info(
                                "step %s: startup failure on job %s, scheduling one "
                                "fresh-native-session retry with provider %s",
                                current_step,
                                job_id,
                                provider,
                            )
                        reason_text = (
                            ((job_row or {}).get("error_message") or "").strip()[:200]
                            or (job_row or {}).get("error_code")
                            or status
                        )
                        attempt_summaries.append(f"{provider}: {reason_text}")
                        previous_job_id = job_id
                        previous_provider = provider
                        previous_reason = reason_text

                # ---- close-out decision after the job terminal state ----
                if info["ctl"]["cancelled"]:
                    # The branch was cancelled by a wave (join=any same-wave
                    # cancellation / fail-fast termination): no transition
                    # evaluation and no new activations (cancelled branches close here)
                    return _branch_result(
                        item, current_step, status, job_id, prev_output, skipped=True
                    )
                if handle.user_cancel_requested:
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                        finish=("__cancel__",),
                    )
                if handle.deadline_exceeded:
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                        finish=("__deadline__",),
                    )
                if human_request is not None and human_request.get("action") == (
                    ON_HUMAN_REQUEST_TERMINATE
                ):
                    # Human-request close (terminate): takes precedence over the
                    # job status decision (the question must still be delivered
                    # even if the agent crashes on the terminate error code); no
                    # transition evaluation and no artifact writes — the close
                    # belongs to the scheduling loop (all other branches are terminated too)
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        extracted=extracted_output,
                    )
                if status != "completed":
                    # v3 three-case exception model (#134 §4.3): a job-level
                    # failure (baton error code / agent error return / cancel)
                    # never enters routing — the turn closes failed; the
                    # follow-up input is governed by the template's
                    # on_abnormal_exit (resume / restart)
                    # Turn-level failure text (Issue #205): the reason prefers
                    # a truncated error_message summary from the job row and
                    # falls back to the code when the row or the message is
                    # unavailable. With several candidates tried, the message
                    # lists every attempt's provider and failure reason.
                    job_error_code = (job_row or {}).get("error_code")
                    code = str(job_error_code or f"step_{status}")
                    reason = ((job_row or {}).get("error_message") or "").strip()[:200] or code
                    message = (
                        f"step {current_step} failed ({code}): {reason}"
                        + "; the orchestration stops (failures bypass routing)"
                    )
                    if attempt_summaries:
                        joined = "; ".join(attempt_summaries)
                        noun = "attempt" if len(attempt_summaries) == 1 else "attempts"
                        message = (
                            f"step {current_step} failed ({code}) after"
                            f" {len(attempt_summaries)} provider {noun} ({joined})"
                            + "; the orchestration stops (failures bypass routing)"
                        )
                    return _branch_result(
                        item,
                        current_step,
                        status,
                        job_id,
                        prev_output,
                        human_request=human_request,
                        finish=("failed", code, message),
                    )
                result = await self._run_completed_path(
                    turn_id=turn_id,
                    session_id=session_id,
                    turn_number=turn_number,
                    # A child step of a sub-template call completes against its
                    # own rewritten body (the formatter fallback and the
                    # detector reset lookups stay scoped to the child)
                    template=template_of_step.get(current_step, template),
                    workdir=workdir,
                    default_provider=default_provider,
                    step=steps[current_step],
                    step_provider=provider,
                    current_step=current_step,
                    job_id=job_id,
                    status=status,
                    job_error_code=(job_row or {}).get("error_code"),
                    extracted_output=extracted_output,
                    prev_output=prev_output,
                    iteration=iterations[current_step],
                    tables=tables_by_step.get(current_step, []),
                    iterations=iterations,
                    bases=bases,
                    source_wave=item["wave_seq"],
                    wave_box=wave_box,
                    activation_seq_box=activation_seq_box,
                    ledger=ledger,
                    job_position=job_position,
                    jobs=jobs,
                    live_activation_ids=live_activation_ids,
                    chain=chain,
                    orchestration=handle,
                    info=info,
                    branch_ctxs=branch_ctxs,
                    live_ctxs=live_ctxs,
                )
                await self._publish_job_frame(job_id)
                result.setdefault("step", current_step)
                result["wave"] = item["wave_seq"]
                result["status"] = status
                result["job_id"] = job_id
                result["prev_output"] = prev_output
                result["iteration"] = iterations.get(current_step, 1)
                result["human_request"] = human_request
                result["skipped"] = False
                _copy_startup_marker(item, result)
                return result
            finally:
                for ctx in branch_ctxs:
                    if ctx in live_ctxs:
                        live_ctxs.remove(ctx)

        def _branch_result(
            item: dict,
            step: str,
            status: str,
            job_id: str | None,
            prev_output: str | None,
            *,
            human_request: dict | None = None,
            extracted: dict | None = None,
            skipped: bool = False,
            finish: tuple | None = None,
        ) -> dict:
            """The unified skeleton of a branch result (no activations produced)."""
            return {
                "step": step,
                "wave": item["wave_seq"],
                "status": status,
                "job_id": job_id,
                "prev_output": prev_output,
                "iteration": 0,
                "human_request": human_request,
                "skipped": skipped,
                "finish": finish,
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
                "extracted_output": extracted,
            }

        async def _mark_entered(item: dict, merged_ids: tuple[int, ...]) -> None:
            """Entry backfill mark (supplementary registration C: moved to after the job row creation — on an
            entry failure (provider_missing etc.) the activation stays pending and is not marked as executed).
            Activations consumed by the merge into the same step are marked together."""
            ids: list[int] = []
            if item["activation_id"] is not None:
                ids.append(item["activation_id"])
            ids.extend(merged_ids)
            for activation_id in ids:
                ledger.mark(activation_id, ACTIVATION_ENTERED)
                await self._store.update_job_activation_state(activation_id, ACTIVATION_ENTERED)

        def _admit() -> bool:
            """Admission scan: take the first enterable activation from the ready queue into the running set.

            - the forward wait decision is satisfied (join=any-triggered items are ready immediately);
            - serial waves keep one branch at a time (admit only when the running set is empty — T2 behavior kept verbatim);
            - parallel waves are limited by max_parallel (formatters count — a branch holds a slot while alive);
            - same-step re-entry queues up: when the step already has an in-flight job, wait for it to finish (§4.3.2).
            """
            for index, item in enumerate(queue):
                step = item["step"]
                # A namespaced step id arriving before its call's injection (a
                # restored activation): the namespace path carries everything
                # needed to reproduce the call's rewritten steps
                if step not in steps and SUB_NS_SEP in step:
                    _ensure_step_present(step)
                # Cancelled waves admit nothing more (except force_ready any-triggered items: they are the ones kept for entry after the cancellation they triggered)
                if item["wave_seq"] in cancelled_waves and not item.get("force_ready"):
                    continue
                if not _entry_satisfied(item):
                    continue
                # join=any: admit only when a completed arrival exists (clearing
                # an all-failed/all-cancelled set belongs to _void_any_all_failed;
                # otherwise X would be wrongly admitted once its wait set is
                # complete, decision #2)
                if (steps.get(step) or {}).get("join") == "any" and not any(
                    a["status"] == "completed" for a in (arrivals.get(step) or [])
                ):
                    continue
                wave = item["wave_seq"]
                mode = wave_modes.get(wave, "serial")
                if mode == "parallel":
                    if len(running) >= max_parallel:
                        continue
                elif running:
                    continue  # serial wave: enter only when completely empty
                if any(
                    (not task.done()) and info["step"] == step for task, info in running.items()
                ):
                    continue  # same-step re-entry queues up
                # Ready: consume all queue items of this step (merged into a single entry across waves) and the arrivals
                queue.pop(index)
                merged_items = [q for q in queue if q["step"] == step]
                merged_ids = tuple(
                    q["activation_id"] for q in merged_items if q["activation_id"] is not None
                )
                merged_startup_markers = [
                    marker
                    for queued_item in merged_items
                    for marker in queued_item.get("startup_markers") or []
                ]
                if merged_startup_markers:
                    item.setdefault("startup_markers", []).extend(merged_startup_markers)
                queue[:] = [q for q in queue if q["step"] != step]
                # The arrival payloads only serve the join decisions (the
                # completed-arrival check of join=any / the all-failed
                # clearing); prompt data no longer comes from them — the
                # entering step reads its declared input keys from the
                # artifact table
                arrivals.pop(step, None)
                info: dict = {
                    "item": item,
                    "step": step,
                    "wave": wave,
                    "ctl": {"cancelled": False},
                    "jctx": None,
                }
                task = asyncio.get_running_loop().create_task(
                    _run_branch(
                        item,
                        merged_ids,
                        info,
                        branch_resume_job=item.get("resume_job"),
                        apply_bridge=item.pop("apply_bridge", False),
                        snapshot_inputs=item.pop("snapshot_inputs", False),
                    )
                )
                running[task] = info
                return True
            return False

        async def _void_any_all_failed() -> bool:
            """join=any all-failed arrival clearing (§4.3.2 / decision #2): when the wait set is complete and
            all arrivals are non-completed, the pending activations of X are voided and the wave moves into
            the completion decision — otherwise X's activations would stay pending forever and falsely trip
            the deadlock guard."""
            changed = False
            for item in list(queue):
                step = item["step"]
                if (steps.get(step) or {}).get("join") != "any":
                    continue
                if not _entry_satisfied(item):
                    continue
                reached = arrivals.get(step) or []
                if any(a["status"] == "completed" for a in reached):
                    continue
                for other in [q for q in queue if q["step"] == step]:
                    await _void_queue_item(other)
                queue[:] = [q for q in queue if q["step"] != step]
                arrivals.pop(step, None)
                changed = True
            return changed

        async def _drive() -> None:
            """The scheduling loop (§4.3.2 running set + completion-event driven):
            reap completed branches -> register activations / trigger any -> admit -> wait for a completion event;
            with nothing in flight and nothing admittable, close out per the wave completion decision or the deadlock guard (§4.2.3)."""
            nonlocal success_seen
            halt: dict | None = (
                None  # the first settled terminal state (the first-finishing branch wins)
            )
            activation_rows: list[dict] = []
            start_steps: list[str] = [template["entry"]]
            resume_job = None
            if resume_job_id is not None:
                # C5 recovery: continue from the submitted waiting_human job (transition evaluation onward, no replay)
                resume_row = await self._store.get_job(resume_job_id)
                start_steps = [resume_row["step_id"]]
                jobs.extend(existing_jobs)
                resume_job = resume_job_id
            if resume_plan is not None:
                # Dimension-two continuation: start running from the broken step; the
                # "previous step output" section is rebuilt from the activation
                # registrations (multi-source list or single-source output; a broken
                # entry step has no source and the whole section is omitted).
                # Task #235: an interrupted parallel wave continues ALL its broken
                # branches — extra_starts become their own start items below
                start_steps = [resume_plan.start_step, *resume_plan.extra_starts]
                seen: set[str] = set()
                start_steps = [s for s in start_steps if not (s in seen or seen.add(s))]
            if resume_job is not None or resume_plan is not None:
                # Iteration counts are rebuilt along the continuation chain
                # (accumulated over every link; the loop-check steps read them)
                iterations.update(await resume_rebuild_iterations(self._store, chain))

                bases.update(await resume_rebuild_bases(self._store, chain))
                # The activation registration counter is rebuilt from this turn's
                # existing rows (subsequent transition hits of the continuation keep
                # writing rows); targets of unconsumed pending activations of the old
                # run appear as broken steps (resume.py extension) and enter the
                # scheduling queue as usual once running starts
                activation_rows = await self._store.list_job_activations_by_turn(turn_id)
                wave_box["value"] = max((row["wave_seq"] for row in activation_rows), default=0)
                activation_seq_box["value"] = len(activation_rows)
            # Pending activations not consumed by the old run (§4.2.4 / decision #21): dimension two
            # looks up each link turn of the continuation chain, C5 looks up this
            # turn; all are rebuilt into the ready queue by (chain position from
            # old to new, in-turn seq) (voided / entered do not count)
            stale_pending: list[dict] = []
            if resume_job is not None or resume_plan is not None:
                for stale_turn_id in reversed(chain):
                    rows = (
                        activation_rows
                        if stale_turn_id == turn_id
                        else await self._store.list_job_activations_by_turn(stale_turn_id)
                    )
                    stale_pending.extend(row for row in rows if row["state"] == ACTIVATION_PENDING)
            # Enqueue the start item(s) (entry step / continuation start steps): no
            # activation registration; a continuation start step reuses the wave
            # number of its activation row (including pending activation rows of the
            # old run); an ordinary entry is wave 0. Task #235: every broken branch
            # of an interrupted parallel wave gets its own start item, attributed to
            # its original wave; the wave's mode is seeded from the fan-out source
            # step's mode (the same seeding the pending restore below uses)
            for start_index, start_step in enumerate(start_steps):
                # A continuation may start inside a sub-template call (the
                # broken step is a child step): inject the call before the
                # start item can be scheduled
                _ensure_step_present(start_step)
                start_wave = 0
                start_wave_mode = "serial"
                for row in reversed(activation_rows + stale_pending):
                    if row["target_step_id"] == start_step and row["state"] in (
                        ACTIVATION_PENDING,
                        ACTIVATION_ENTERED,
                    ):
                        start_wave = row["wave_seq"]
                        source_job = (
                            await self._store.get_job(row["source_job_id"])
                            if row["source_job_id"]
                            else None
                        )
                        start_wave_mode = _step_mode(str((source_job or {}).get("step_id") or ""))
                        break
                wave_modes.setdefault(start_wave, start_wave_mode)
                start_item: dict = {
                    "activation_id": None,
                    "step": start_step,
                    "wave_seq": start_wave,
                    "apply_bridge": bridge is not None,
                    # The continuation start entry reads its declared inputs non-consuming
                    # (the broken step gets back exactly what it saw in the previous link
                    # turn; see _run_branch snapshot_inputs)
                    "snapshot_inputs": resume_plan is not None,
                }
                if resume_job is not None and start_index == 0:
                    start_item["resume_job"] = resume_job
                startup_path = startup_paths.get(start_index)
                if startup_path is not None and startup_path["input_activation_id"] is None:
                    start_item.update(
                        {
                            "startup_markers": [
                                {
                                    "path_index": start_index,
                                    "path": json.loads(startup_path["path_json"]),
                                }
                            ]
                        }
                    )
                queue.append(start_item)
            # All old pending activations are restored (decision #21: the ready
            # queue and the wait sets are rebuilt from the activation registrations):
            # the start steps' old activation rows are consumed by the start items
            # (backfilled entered, not enqueued again); the other targets are
            # enqueued in restoration order, with the arrival payloads and the
            # activation set back-queried from the source job (the forward-join
            # wait decision's view)
            start_set = set(start_steps)
            for row in stale_pending:
                target = row["target_step_id"]
                # Restored activations may target child steps of sub-template
                # calls; inject the calls they walk through
                if isinstance(target, str):
                    _ensure_step_present(target)
                source_job = (
                    await self._store.get_job(row["source_job_id"])
                    if row["source_job_id"]
                    else None
                )
                wave_modes.setdefault(
                    row["wave_seq"],
                    _step_mode(str((source_job or {}).get("step_id") or "")),
                )
                # Known approximation (T3 handover): activation registrations do
                # not persist wave parent-child relations; on recovery rebuild, a
                # child wave's parent is recorded as None — if a serial+any+nested
                # fan-out continuation later triggers a subtree cancellation, the
                # cancellation scope does not include these disconnected child
                # waves (the result still closes correctly, just with an
                # incomplete cancellation scope); see the plan document "Known
                # approximations" R2/R5
                wave_parent.setdefault(row["wave_seq"], None)
                if target in start_set:
                    # The start steps' old activation rows are consumed by the start items: backfill entered to
                    # avoid being misjudged as unconsumed on a later continuation
                    await self._store.update_job_activation_state(row["id"], ACTIVATION_ENTERED)
                    continue
                ledger.register(
                    row["id"],
                    wave_seq=row["wave_seq"],
                    target=target,
                    state=ACTIVATION_PENDING,
                )
                live_activation_ids.add(row["id"])
                queue.append(
                    {
                        "activation_id": row["id"],
                        "step": target,
                        "wave_seq": row["wave_seq"],
                    }
                )
                active_steps.add(target)
                # The arrival payload only feeds the join decisions (the
                # completed-arrival check of join=any); prompt data comes from
                # the artifact table, so the source response text is not fetched
                arrivals.setdefault(target, []).append(
                    {
                        "source_step": str((source_job or {}).get("step_id") or ""),
                        "status": str((source_job or {}).get("status") or "completed"),
                        "output": None,
                        "iteration": int((source_job or {}).get("iteration") or 1),
                    }
                )

            while True:
                # ---- pre-advancement check (P2: closes the cancel / timeout window — when it lands exactly
                # between two jobs, the next job is no longer spawned) ----
                if halt is None and handle.user_cancel_requested:
                    halt = {"kind": "cancel"}
                if halt is None and handle.deadline_exceeded:
                    halt = {"kind": "deadline"}
                # ---- reap completed branches (completion-event driven) ----
                done_tasks = [task for task in running if task.done()]
                if done_tasks:
                    for task in done_tasks:
                        info = running.pop(task)
                        result = task.result()
                        # A sub-template return completes its parent step as well as
                        # the scheduled return marker. Neither can block outer returns.
                        active_steps.discard(info["step"])
                        active_steps.discard(result["step"])
                        if result["skipped"]:
                            continue  # cancelled branch: not registered, not settled
                        if halt is not None:
                            continue  # the ending is settled: remaining results only close out
                        if (
                            result.get("human_request") is not None
                            and result["human_request"].get("action") == ON_HUMAN_REQUEST_TERMINATE
                        ):
                            # Human-request close (terminate): the wave ends, the turn terminal
                            # state = completed + stop_reason=human_request (no error code),
                            # the reply = the question text — the final_response rule does not
                            # apply under this stop_reason (the step that asked did not reach
                            # its goal: no artifact write, no transition evaluation; all
                            # other branches are closed together)
                            await _void_remaining_queue()
                            await asyncio.gather(
                                *(_cancel_branch(other_info) for other_info in running.values())
                            )
                            halt = {"kind": "human", "result": result}
                            continue
                        finish = result["finish"]
                        if finish is not None and finish[0] == "__branch_cancelled__":
                            # The branch was cancelled by a wave (join=any same-wave
                            # cancellation): closes as skipped, not settled, not registered
                            continue
                        if finish is not None:
                            # A failed ending (to:"failed" / no_transition / artifact or
                            # formatting phase failure) or a non-success terminal state of
                            # a terminal step: close immediately — remaining unconsumed
                            # activations in the queue are registered voided, all other
                            # in-flight branches are cancelled (fail-fast termination, §4.3.2)
                            await _void_remaining_queue()
                            await asyncio.gather(
                                *(_cancel_branch(other_info) for other_info in running.values())
                            )
                            if finish[0] == "__cancel__":
                                halt = {"kind": "cancel"}
                            elif finish[0] == "__deadline__":
                                halt = {"kind": "deadline"}
                            elif finish[0] == "failed":
                                message = finish[2]
                                if (
                                    finish[1] == "terminated"
                                    and wave_modes.get(result["wave"], "serial") == "parallel"
                                ):
                                    # Parallel wave: the error message names the first-finishing branch (§4.3.2)
                                    prefix = f"branch {result['step']} triggered the fail-fast termination"
                                    message = f"{prefix}: {message}" if message else prefix
                                halt = {"kind": "failed", "code": finish[1], "message": message}
                            else:  # ("status", terminal state) — a terminal-step job that is not completed
                                halt = {"kind": "status", "status": finish[1]}
                            continue
                        if result["success"]:
                            # Successful ending (a to:null hit or a terminal step finishing): registered,
                            # then advancement continues — in a fan-out template a single
                            # branch reaching a successful ending no longer decides the
                            # turn terminal state by itself (the wave completion decision, §4.2.3)
                            success_seen = True
                        target_activations = list(
                            zip(result["targets"], result["activation_ids"], strict=True)
                        )
                        target_startup_markers: list[list[dict]] = [[] for _ in target_activations]
                        for marker in result.get("startup_markers") or []:
                            base_path = list(marker["path"])
                            target_paths = [
                                [*base_path, target]
                                if not base_path or base_path[-1] != target
                                else base_path
                                for target, _ in target_activations
                            ]
                            if len(target_paths) == 1:
                                path_indices = [marker["path_index"]]
                            elif target_paths:
                                path_indices = await self._store.split_startup_path(
                                    turn_id=turn_id,
                                    path_index=marker["path_index"],
                                    paths=target_paths,
                                    created_at=now_ts(),
                                )
                            else:
                                path_indices = []
                            for index, path_index in enumerate(path_indices):
                                target_startup_markers[index].append(
                                    {
                                        "path_index": path_index,
                                        "path": target_paths[index],
                                        "activation_id": target_activations[index][1],
                                    }
                                )
                        for (target, activation_id), startup_markers in zip(
                            target_activations, target_startup_markers, strict=True
                        ):
                            wave = result["waves"][target]
                            if wave != result["wave"] and wave not in wave_modes:
                                # New wave: the execution mode inherits the source step's
                                # mode (§4.3.1: a wave's execution mode is declared at the
                                # step level), and the wave parent-child relation is
                                # registered (the scope basis of a subtree cancellation)
                                wave_modes[wave] = _step_mode(result["step"])
                                wave_parent[wave] = result["wave"]
                            new_item = {
                                "activation_id": activation_id,
                                "step": target,
                                "wave_seq": wave,
                            }
                            if startup_markers:
                                new_item["startup_markers"] = startup_markers
                            queue.append(new_item)
                            arrivals.setdefault(target, []).append(
                                {
                                    "source_step": result["step"],
                                    "status": result["status"],
                                    "output": result["prev_output"],
                                    "iteration": result["iteration"],
                                }
                            )
                            active_steps.add(target)
                            if (steps.get(target) or {}).get("join") == "any" and result[
                                "status"
                            ] == "completed":
                                # join=any: the first completed arrival within the wave enters,
                                # the other branches of the wave are cancelled (§4.3.2)
                                new_item["force_ready"] = True
                                await _cancel_round_siblings(new_item, wave)
                    continue
                if halt is not None:
                    # The ending is settled: wait for the remaining branches to close
                    # out (the reconciliation must land), then write the turn terminal state
                    if running:
                        await asyncio.gather(*running, return_exceptions=True)
                        for task in list(running):
                            info = running.pop(task)
                            active_steps.discard(info["step"])
                        continue
                    if halt["kind"] == "cancel":
                        # A shutdown stop lands the interrupted state, not a user
                        # cancel (Issue #231): the restart recovery and the startup
                        # auto-continue only pick up incomplete + server_restarted,
                        # and a turn the server itself stopped must never read as a
                        # user decision.
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status="incomplete" if handle.shutdown_requested else "cancelled",
                            error_code="server_restarted" if handle.shutdown_requested else None,
                            jobs=jobs,
                            template=template,
                        )
                    elif halt["kind"] == "deadline":
                        await _fail(
                            "turn_timeout",
                            f"the orchestration turn exceeded the total time limit ({template.get('timeout_seconds')}s)",
                        )
                    elif halt["kind"] == "failed":
                        await _fail(halt["code"], halt["message"])
                    elif halt["kind"] == "status":
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status=halt["status"],
                            jobs=jobs,
                            template=template,
                        )
                    else:  # human: human-request close (the reply = the question text)
                        request = halt["result"]["human_request"]
                        await self._finalize_turn(
                            handle=handle,
                            turn_id=turn_id,
                            session_id=session_id,
                            status="completed",
                            stop_reason=HUMAN_REQUEST_STOP_REASON,
                            response_text=await self.human_request_reply(
                                turn_id, halt["result"]["job_id"], request
                            ),
                            jobs=jobs,
                            template=template,
                        )
                    return
                # ---- admission: refill the running set ----
                if _admit():
                    continue
                if running:
                    # Branches in flight but nothing admittable: wait for any branch
                    # to complete (serial / parallel alike; human waits also happen inside branch tasks)
                    await asyncio.wait(set(running), return_when=asyncio.FIRST_COMPLETED)
                    continue
                # ---- nothing in flight, nothing admittable ----
                if self.has_human_waiter(turn_id):  # pragma: no cover - defense
                    await asyncio.sleep(0.02)
                    continue
                if await _void_any_all_failed():
                    continue
                if queue:
                    # Deadlock guard (the explicit preconditions hold: no in-flight
                    # job including formatters — the running set is empty; no job
                    # waiting for a human answer — human waits happen inside branch
                    # tasks): a mutual-wait cycle ends here (§4.2.3 / §4.3.2)
                    waiting_desc = []
                    for item in queue:
                        blockers = sorted(
                            s
                            for s in active_steps
                            if s != item["step"] and _points_to(s, item["step"])
                        )
                        waiting_desc.append(
                            f"{item['step']} (waiting for the transition evaluation of {'/'.join(blockers)})"
                            if blockers
                            else f"{item['step']} (no visible blocker; this looks like a wait cycle)"
                        )
                    await _void_remaining_queue()
                    await _fail(
                        "join_deadlock",
                        "the branched steps are waiting on each other and cannot proceed: "
                        + "; ".join(waiting_desc),
                    )
                    return
                # The queue is empty: close out per the wave completion decision (§4.2.3) — a
                # successful ending has been seen and no failed ending (failed endings
                # close immediately and never reach here)
                if success_seen:
                    await self._finalize_turn(
                        handle=handle,
                        turn_id=turn_id,
                        session_id=session_id,
                        status="completed",
                        jobs=jobs,
                        template=template,
                    )
                    return
                await _fail(
                    "no_transition",
                    "no branch reached a successful ending in this wave; the turn closes failed",
                )
                return

        turn_timeout = template.get("timeout_seconds")
        drive_task = asyncio.get_running_loop().create_task(_drive())
        if not turn_timeout:
            await drive_task
            return
        # A declared human wait may last days. Pause the template duration cap
        # while every active branch is waiting at such a step.
        remaining = float(turn_timeout)
        while remaining > 0:
            active_jobs = []
            for jctx in live_ctxs:
                if jctx.job_id is not None:
                    row = await self._store.get_job(jctx.job_id)
                    if row and row["status"] in ("pending", "running", "waiting_human"):
                        active_jobs.append(row)
            paused = bool(active_jobs) and all(
                row["status"] == "waiting_human" and row["wait_kind"] == WAIT_KIND_DECLARED
                for row in active_jobs
            )
            start = time.monotonic()
            interval = 1 if paused or active_jobs else 0.05
            done, _ = await asyncio.wait({drive_task}, timeout=min(interval, remaining))
            if drive_task in done:
                return
            if not paused:
                remaining -= time.monotonic() - start
        handle.deadline_exceeded = True
        self.abandon_human_waiters(turn_id)
        await asyncio.gather(
            *(self._stop_job(jctx, cause="turn_timeout") for jctx in list(live_ctxs))
        )
        await drive_task

    # ---- human-input waits (C5) ----

    async def _wait_human_submit(self, handle, turn_id: str, job_id: str) -> dict | None:
        """Wait for the human submit of a human step.

        Returns the submit payload ({"text", "verdict"}); None = the wait was
        terminated (cancel / wave cancellation / turn-level timeout -> the caller closes per
        the handle flags). T3: waiters are stored per job.
        """
        loop = asyncio.get_running_loop()
        future: asyncio.Future = loop.create_future()
        self._human_waiters[job_id] = (turn_id, future)
        try:
            return await future
        finally:
            self._human_waiters.pop(job_id, None)

    async def _extracted_from_outputs(
        self, turn_id: str, step: dict[str, Any]
    ) -> dict[str, Any] | None:
        """The routing-evaluation value source: the structured values of the step's output entries (read from the artifacts table). Object entries lift their fields to top-level names."""
        extracted: dict[str, Any] = {}
        for entry in step.get("outputs") or []:
            fmt = entry.get("format")
            if not isinstance(fmt, dict):
                continue  # malformed declarations never reach evaluation (validation reports)
            content = await artifacts_mod.read_artifact(self._store, turn_id, entry["name"])
            if content is None:
                continue
            try:
                value = json.loads(content)
            except json.JSONDecodeError:
                continue
            extracted[str(entry["name"])] = value
            if isinstance(value, dict):
                extracted.update(value)
        return extracted or None

    async def _job_response_text(self, turn_id: str, job_id: str) -> str | None:
        """The full final response text of a job.

        An agent step takes the final assistant message; a human step (§4.10.3)
        takes its materialized record (the attributed message with role=user,
        origin=human).
        """
        return await self._store.get_job_response_text(turn_id, job_id)

    # ---- execution and formatting ----

    async def _run_with_step_timeout(self, jctx, decider, timeout_seconds):
        """Run one job; a step-level timeout (§4.8) terminates the process through the existing cancel channel (the job cancelled can be routed by transition conditions) and never cancels the execution coroutine (the reconciliation writes must complete)."""
        if timeout_seconds is not None and timeout_seconds <= 0:
            if hasattr(jctx, "request_stop"):
                jctx.request_stop()
            else:
                jctx.stop_requested = True
        task = asyncio.get_running_loop().create_task(
            self._runner.run_job(jctx, retry_decider=decider)
        )
        if timeout_seconds is None:
            return await task
        done, _ = await asyncio.wait({task}, timeout=timeout_seconds)
        if task in done:
            return task.result()
        # Timeout: terminate the current baton process (graceful SIGTERM cancel) and let the reconciliation close naturally
        await self._stop_job(jctx, cause="step_timeout")
        return await task

    async def _stop_job(self, jctx: ActiveTurn, *, cause: str) -> None:
        """Remember a stop request before or after subprocess registration."""
        if hasattr(jctx, "request_stop"):
            jctx.request_stop(cause)
        else:
            jctx.stop_requested = True
            jctx.stop_cause = cause
        if hasattr(self._runner, "terminate_job"):
            await self._runner.terminate_job(jctx)
        elif jctx.process is not None and jctx.process.returncode is None:
            jctx.process.terminate()

    async def _process_output_entry(
        self,
        *,
        turn_id,
        session_id,
        turn_number,
        step_id,
        step,
        step_provider: str | None = None,
        entry: dict[str, Any],
        template,
        workdir,
        default_provider,
        orchestration,
        info,
        branch_ctxs,
        live_ctxs,
        response_text,
        iteration,
        job_position: _JobPosition,
        jobs,
        conversation: str | None = None,
    ) -> tuple[str | None, str | None]:
        """Process one structured output entry of a completed step (the semantic formatter, protocol v4).

        The channel is engine-selected (no template-level switch): the llm
        endpoint is configured → a direct OpenAI-compatible call with a forced
        tool_call (transport failures retry a bounded number of times inside
        the extraction request and then fail without consuming the budget;
        validation failures retry within the budget); otherwise the
        semantic formatter degrades to an ordinary formatter baton job whose
        prompt asks the agent to POST the extracted result to the receiving
        endpoint (the engine waits on a submit waiter; missing / invalid
        submits repair-rerun within the step's format_retries budget; the
        executor comes from the template-level formatter setting and falls
        back to the step's own provider — see _extract_via_formatter_job).

        Returns (result JSON text, None) or (None, failure reason); the caller turns
        a failure into the turn failure output_format_error.
        """
        if self._home is not None and load_llm_config(self._home) is not None:
            return await self._extract_via_llm_endpoint(
                entry, response_text, step.get("format_retries", 1)
            )
        return await self._extract_via_formatter_job(
            turn_id=turn_id,
            session_id=session_id,
            turn_number=turn_number,
            step_id=step_id,
            step=step,
            step_provider=step_provider,
            entry=entry,
            template=template,
            workdir=workdir,
            default_provider=default_provider,
            orchestration=orchestration,
            info=info,
            branch_ctxs=branch_ctxs,
            live_ctxs=live_ctxs,
            response_text=response_text,
            iteration=iteration,
            job_position=job_position,
            jobs=jobs,
            conversation=conversation,
        )

    async def _extract_via_llm_endpoint(
        self, entry: dict[str, Any], response_text: str, allowed: int
    ) -> tuple[str | None, str | None]:
        """The llm_endpoint channel: direct endpoint call with a forced tool_call; validation failures retry within the budget, transport failures retry a bounded number of times inside the extraction request and then fail without consuming the budget."""
        if self._home is None:
            return (
                None,
                "the server has no data directory configured; the llm_endpoint channel is unavailable",
            )
        config = load_llm_config(self._home)
        if config is None:
            return None, "no LLM endpoint configured (llm.json is missing or incomplete)"
        attempts = 0
        last_error = ""
        while True:
            outcome = await extract_via_tool_call(config, entry["format"], response_text)
            if outcome.error is None:
                error = check_format_value(entry["format"], outcome.value)
                if error is None:
                    return json.dumps(outcome.value, ensure_ascii=False), None
                last_error = error
            else:
                if outcome.error.startswith("http:"):
                    return None, outcome.error
                last_error = outcome.error
            attempts += 1
            if attempts > allowed:
                return (
                    None,
                    f"the extracted result does not satisfy the requirements (retry budget exhausted): {last_error}",
                )

    async def _extract_via_formatter_job(
        self,
        *,
        turn_id,
        session_id,
        turn_number,
        step_id,
        step,
        step_provider: str | None = None,
        entry: dict[str, Any],
        template,
        workdir,
        default_provider,
        orchestration,
        info,
        branch_ctxs,
        live_ctxs,
        response_text,
        iteration,
        job_position: _JobPosition,
        jobs,
        conversation: str | None = None,
    ) -> tuple[str | None, str | None]:
        """The formatter_job channel: an ordinary baton job (baton is unaware of the submit); the agent POSTs the extracted result back to the receiving endpoint.

        Returns (result JSON text, None) or (None, failure reason). Cancellations /
        turn-level timeouts during the formatter execution are reported through the
        handle flags and closed uniformly by the scheduling loop. The formatter job
        belongs to its branch and counts toward the max_parallel in-flight total;
        info is passed in to write the formatter's execution context back to the
        branch info — what a branch cancellation terminates is the formatter process.
        """
        format_spec = entry["format"]
        # The formatter conversation slot (the caller resolves it: a child step
        # of a sub-template call needs the hashed form)
        if conversation is None:
            conversation = f"{step_id}{FORMATTER_SLOT_SUFFIX}"
        fmt_config = template.get("formatter") or {}
        # The template-level formatter declares its provider (required at write time); a step-level
        # format without one reuses the step's own provider — the one that actually succeeded
        # (a multi-candidate step may have switched; guaranteed non-empty by the write-time
        # validation, Issue #201). Sub-template calls have no executor provider, so they
        # use the session provider when no template formatter was configured.
        provider = fmt_config.get("provider") or step_provider or step.get("provider")
        if provider is None and step.get("type") == SUB_TEMPLATE_TYPE:
            provider = default_provider
        if not provider:
            return (
                None,
                "No formatter provider is available; configure a template formatter or a session provider.",
            )
        agent = fmt_config.get("agent")
        submit_token = secrets.token_urlsafe(24)
        submit_url = f"{getattr(self._runner, 'server_base_url', '')}/api/internal/output-submit"
        waiter: dict[str, Any] = {
            "event": asyncio.Event(),
            "format_spec": format_spec,
            "value": None,
            "error": None,
        }
        self._submit_waiters[submit_token] = waiter
        async with job_position.reserve(step_id) as reservation:
            prompt = render_formatter_prompt(
                response_text=response_text,
                format_spec=format_spec,
                submit_url=submit_url,
                submit_token=submit_token,
            )
            # Execution environment hint (implicit injection): the formatter's
            # delivered blocks use the same reserved sequence that is written to
            # the job row. A formatter prompt rejected during assembly leaves the
            # turn position unchanged.
            job_prompt_blocks = append_environment_hint(
                [{"type": "text", "text": prompt}],
                session_id=session_id,
                turn_id=turn_id,
                provider=provider,
                server_base_url=getattr(self._runner, "server_base_url", ""),
                step_id=step_id,
                turn_number=turn_number,
                job_number=reservation.seq,
                previous_job_step_id=reservation.previous_step_id,
            )
            ensure_prompt_size("".join(str(block.get("text", "")) for block in job_prompt_blocks))
            job_id = new_job_id()
            formatter_job_number = reservation.seq
            formatter_previous_job_step_id = reservation.previous_step_id
            await self._insert_reserved_job(
                reservation=reservation,
                job_id=job_id,
                turn_id=turn_id,
                session_id=session_id,
                kind="formatter",
                step_id=step_id,
                iteration=iteration,
                provider=provider,
                agent=agent,
                workdir=step.get("workdir") or workdir,
                conversation=conversation,
                thought_level=None,
                prompt_json=json.dumps(job_prompt_blocks, ensure_ascii=False),
                status="pending",
                created_at=now_ts(),
            )
        jctx = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            workdir=step.get("workdir") or workdir,
            prompt_blocks=job_prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now_ts(),
            first_token_timeout_seconds=FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE,
            event_gap_timeout_seconds=EVENT_GAP_TIMEOUT_SECONDS,
            job_id=job_id,
            job_provider=provider,
            conversation=conversation,
            orchestration=orchestration,
            # The dispatch record hides the two values the formatter prompt
            # embeds: the receiving endpoint's submit credential and the
            # injected server address
            prompt_redaction_secrets=[
                ("submit_token", submit_token),
                ("server_address", getattr(self._runner, "server_base_url", "")),
            ],
        )
        orchestration.contexts.append(jctx)
        branch_ctxs.append(jctx)
        live_ctxs.append(jctx)
        # Write back to the branch info: the cancel path terminates the current process per info["jctx"]
        # (while the formatter is in flight, that is the formatter's context)
        info["jctx"] = jctx
        if self._manager is not None:
            self._manager.adopt_job_context(jctx)
        await self._publish_job_frame(job_id)
        watermark = {"count": 0}
        parsed_holder: dict = {}

        async def decide(c) -> bool:
            messages = await self._store.list_job_messages(turn_id, job_id, role="assistant")
            watermark["count"] = len(messages)
            # The agent may print its final message just before the POST lands: give the submit a grace window.
            # The submit may also arrive before any message (no assistant output at all), so the window is
            # waited regardless of whether new messages exist.
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(waiter["event"].wait(), timeout=self._submit_grace_seconds)
            if waiter["event"].is_set() and waiter["error"] is None:
                parsed_holder["value"] = waiter["value"]
                return False
            submitted = waiter["error"] is not None
            reason = waiter["error"] if submitted else "no result was submitted"
            # The repair-rerun budget is the step's format_retries
            allowed = step.get("format_retries", 1)
            if c.format_retry_count >= allowed:
                await self._store.update_job(
                    job_id,
                    status="failed",
                    error_code=OUTPUT_FORMAT_ERROR_CODE,
                    error_message=f"step {step_id}: entry {entry.get('name')!r} failed to submit its result: {reason}",
                )
                return False
            hint = SUBMIT_INVALID_HINT.format(reason=reason) if submitted else SUBMIT_MISSING_HINT
            waiter["error"] = None
            waiter["event"].clear()
            # The rerun's delivered blocks = the correction hint + the environment hint
            # (the turn id is unchanged); the prompt history keeps auditing the hint
            # text only — the environment hint is infrastructure noise, not part of it
            c.prompt_blocks = append_environment_hint(
                [{"type": "text", "text": hint}],
                session_id=session_id,
                turn_id=turn_id,
                provider=provider,
                server_base_url=getattr(self._runner, "server_base_url", ""),
                step_id=step_id,
                turn_number=turn_number,
                job_number=formatter_job_number,
                previous_job_step_id=formatter_previous_job_step_id,
            )
            await self._append_prompt_history(job_id, hint)
            return True

        try:
            outcome = await self._runner.run_job(jctx, retry_decider=decide)
        finally:
            self._submit_waiters.pop(submit_token, None)
        job_row = await self._store.get_job(job_id)
        if job_row is not None:
            jobs.append(job_row)
        if job_row is None or job_row["status"] != "completed":
            reason = (job_row or {}).get(
                "error_message"
            ) or f"formatter job ended in state {outcome.status}"
            return None, reason
        if "value" not in parsed_holder:
            return None, "the formatter produced no valid result"
        return json.dumps(parsed_holder["value"], ensure_ascii=False), None

    # ---- transition evaluation and terminal state ----

    async def _run_completed_path(
        self,
        *,
        turn_id,
        session_id,
        turn_number,
        template,
        workdir,
        default_provider,
        step,
        step_provider: str | None = None,
        current_step,
        job_id,
        status,
        job_error_code: str | None = None,
        extracted_output,
        prev_output,
        iteration,
        tables,
        iterations: dict[str, int],
        bases: dict[str, int],
        source_wave,
        wave_box,
        activation_seq_box,
        ledger,
        job_position: _JobPosition,
        jobs,
        chain,
        orchestration,
        info,
        branch_ctxs,
        live_ctxs,
        live_activation_ids,
    ) -> dict:
        """The completed path: artifact writes (formatter first, then transition evaluation, §4.4.3) + transition evaluation. Since T3, failures no longer close the turn on the spot — they uniformly hand a finish result to the scheduling loop (a fail-fast termination cancels the other in-flight branches, §4.3.2). finish values:
        - ("failed", error code, description): artifact / formatting phase failures;
        - ("__cancel__",) / ("__deadline__",): handle flags (a higher-level stop semantics);
        - ("__branch_cancelled__",): the branch was cancelled by a wave (join=any same-wave cancellation etc.),
          the scheduling loop closes it as skipped;
        the success path returns the transition evaluation result (finish/success/targets/waves/activation_ids).

        Local helpers: three result skeletons (no activations produced)."""

        def _fail_result(code: str, message: str) -> dict:
            return {
                "finish": ("failed", code, message),
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
            }

        def _sentinel(name: str) -> dict:
            return {
                "finish": (name,),
                "success": False,
                "targets": [],
                "waves": {},
                "activation_ids": [],
            }

        outputs = step.get("outputs") or []
        # The formatter conversation slot: the plain suffix form for the
        # template's own steps; a child step of a sub-template call cannot use
        # its namespaced id as a slot (the slot naming rule), so the slot is
        # hashed from the chain anchor and the namespaced id
        formatter_conversation = (
            f"{current_step}{FORMATTER_SLOT_SUFFIX}"
            if SUB_NS_SEP not in current_step
            else "sub_"
            + hashlib.blake2s(
                f"{chain[-1]}:{current_step}{FORMATTER_SLOT_SUFFIX}".encode(), digest_size=12
            ).hexdigest()
        )
        # The built-in execution-output entry (protocol v4): every completed
        # step's executor output (the job's final message; a human step's
        # submitted text) is written as the reserved <step_id>.step_response
        # string artifact — its consume setting defaults to always. Any step is referenceable
        # downstream without declaring an output entry.
        # An auto_reply step is the exception: its step_response (possibly the
        # empty string, which must still overwrite the previous reply) was
        # committed with the job record in one transaction, so the shared write
        # must not repeat it.
        if prev_output and step.get("type") != AUTO_REPLY_TYPE:
            try:
                await artifacts_mod.write_artifact(
                    self._store,
                    turn_id=turn_id,
                    session_id=session_id,
                    name=f"{current_step}{BUILTIN_RESPONSE_KEY_SUFFIX}",
                    job_id=job_id,
                    content=prev_output,
                    formatted=False,
                    format_spec=None,
                    update_mode="overwrite",
                    consume=(step.get("step_response") or {}).get("consume", "always"),
                    created_at=now_ts(),
                )
            except artifacts_mod.ArtifactOverflow as exc:
                # The agent already finished, but the built-in step response
                # write did not complete. Record that fact on this job row,
                # or the completed job would still read as a reached goal at
                # the next resume judgment (the turn keeps its
                # artifact_overflow failure code).
                await self._store.update_job(job_id, output_failed=1)
                return _fail_result("artifact_overflow", str(exc))
        if outputs and step.get("type") == "human":
            # Human step: the entry values were already written by the submit endpoint; only the
            # transition-evaluation values are built here (no formatter job for a human step).
            extracted_output = await self._extracted_from_outputs(turn_id, step)
            outputs = []
        if outputs and step.get("type") == LOOP_COUNT_DETECTOR_TYPE:
            # Detector: the binary value was written by the branch runner
            # (synchronous evaluation, no formatter); only routing follows
            outputs = []
        if outputs:
            if prev_output is None:
                # Outputs are declared but there is no writable response (a
                # runtime defense). The agent already finished; record the
                # goal-not-reached fact on this job row, or the completed job
                # would still read as a reached goal at the next resume
                # judgment (the turn keeps its artifact_not_found failure
                # code).
                await self._store.update_job(job_id, output_failed=1)
                return _fail_result(
                    "artifact_not_found",
                    f"step {current_step}: no assistant message to write into the outputs entries",
                )
            extracted: dict[str, Any] = {}
            for entry in outputs:
                value_text, error = await self._process_output_entry(
                    turn_id=turn_id,
                    session_id=session_id,
                    turn_number=turn_number,
                    step_id=current_step,
                    step=step,
                    step_provider=step_provider,
                    entry=entry,
                    template=template,
                    workdir=workdir,
                    default_provider=default_provider,
                    orchestration=orchestration,
                    info=info,
                    branch_ctxs=branch_ctxs,
                    live_ctxs=live_ctxs,
                    response_text=prev_output or "",
                    iteration=iteration,
                    job_position=job_position,
                    jobs=jobs,
                    conversation=formatter_conversation,
                )
                if error is not None:
                    # The agent already finished, but this entry's output
                    # processing did not complete. Record that fact on this
                    # job row at the failure location (Issue #282): the resume
                    # judgment later reads the saved flag instead of mistaking
                    # the completed job for a reached goal. The agent's own
                    # successful exit (status / stop_reason / exit_code) stays
                    # unchanged. A cancel / deadline landing here still counts —
                    # the extraction did not finish either way.
                    await self._store.update_job(job_id, output_failed=1)
                    # A cancellation / turn timeout during the formatter takes precedence over the failure
                    if orchestration.user_cancel_requested:
                        return _sentinel("__cancel__")
                    if orchestration.deadline_exceeded:
                        return _sentinel("__deadline__")
                    return _fail_result(
                        OUTPUT_FORMAT_ERROR_CODE,
                        f"step {current_step}: entry {entry.get('name')!r} failed to process: {error}",
                    )
                # The success path also checks the handle flags (a cancel / timeout may
                # land while the formatter is in flight, taking precedence over further advancement)
                if orchestration.user_cancel_requested:
                    return _sentinel("__cancel__")
                if orchestration.deadline_exceeded:
                    return _sentinel("__deadline__")
                if info["ctl"]["cancelled"]:
                    return _sentinel("__branch_cancelled__")
                content: str | None = value_text
                formatted = True
                format_spec = entry["format"]
                try:
                    value = json.loads(value_text or "null")
                except json.JSONDecodeError:
                    pass
                else:
                    extracted[str(entry["name"])] = value
                    if isinstance(value, dict):
                        extracted.update(value)
                try:
                    await artifacts_mod.write_artifact(
                        self._store,
                        turn_id=turn_id,
                        session_id=session_id,
                        name=entry["name"],
                        job_id=job_id,
                        content=content or "",
                        formatted=formatted,
                        format_spec=format_spec if formatted else None,
                        update_mode=entry.get("update_mode", "overwrite"),
                        consume=str(entry.get("consume") or "always"),
                        created_at=now_ts(),
                        # The accumulation scope of append: the turn itself for an
                        # ordinary turn, the continuation chain for a continuation turn
                        chain_turn_ids=chain,
                    )
                except artifacts_mod.ArtifactOverflow as exc:
                    # The entry's structured artifact write did not complete:
                    # the same goal-not-reached fact as a failed extraction —
                    # record the flag here too, or the completed job would
                    # still read as a reached goal at the next resume (the
                    # turn keeps its artifact_overflow failure code)
                    await self._store.update_job(job_id, output_failed=1)
                    return _fail_result("artifact_overflow", str(exc))
            if extracted:
                extracted_output = extracted
        if info["ctl"]["cancelled"]:
            return _sentinel("__branch_cancelled__")
        result = await self._evaluate_transition(
            turn_id=turn_id,
            session_id=session_id,
            from_step=current_step,
            from_job_id=job_id,
            job_status=status,
            job_error_code=job_error_code,
            extracted=extracted_output,
            response_text=prev_output,
            tables=tables,
            steps=template.get("steps") or {},
            iterations=iterations,
            bases=bases,
            source_wave=source_wave,
            wave_box=wave_box,
            activation_seq_box=activation_seq_box,
            ledger=ledger,
            live_activation_ids=live_activation_ids,
        )
        return result

    async def _evaluate_transition(
        self,
        *,
        turn_id,
        session_id,
        from_step,
        from_job_id,
        job_status,
        job_error_code: str | None = None,
        extracted,
        response_text,
        tables,
        steps: dict,
        iterations: dict[str, int],
        bases: dict[str, int],
        source_wave: int,
        wave_box: dict,
        activation_seq_box: dict,
        ledger: ActivationLedger,
        live_activation_ids: set[int],
    ) -> dict:
        """Routing-table evaluation (protocol v4, Issue #151 §4 — for each rule: if match: do; if stop: break).

        The step's single ordered rule table is evaluated in declaration
        order: a hit rule activates its targets; a hit rule with continue
        declared keeps evaluating the next rule, otherwise the evaluation
        stops. A rule's when holds when its routingCondition list fully
        matches the step's extracted entry values (conjunction); `true` is an
        unconditional hit; the default rule ("otherwise", necessarily last)
        hits only when no earlier rule hit. A to:"end" hit is a successful
        ending and stops the whole evaluation. The targets of all hit rules
        are unioned (deduplicated within the same wave and step) into the
        activation set; no hit at all (and no table-less terminal semantics)
        is the no_transition failure.

        Returns {"finish": tuple | None, "success": bool, "targets": list[str],
        "waves": dict[str, int], "activation_ids": list[int]}:
        - finish = ("failed", "no_transition", description) — the caller closes the turn immediately;
        - success = a successful ending was seen (a to:"end" hit or a step
          without routing tables completing) — only registered, not closed
          (the wave completion decision belongs to the scheduling loop);
        - targets / waves / activation_ids: the activations produced by this evaluation (registration order).
        The transition audit row and the activation registration rows are committed in the same
        transaction; the audit detail records matched per rule (a non-hit
        rule has matched=false, which can answer "why does the join not wait
        for a certain path"), and next_step_id records the first target in
        activation order. The audit detail also carries the loop-count reset
        events applied by this transition (Issue #158: detail.resets — the
        round base a detector starts counting from; the auto reset fires when
        a detector judged true and every target leaves the watched step, the
        explicit reset fires when a rule declaring reset:true hit).
        """
        detail_rules: list[dict] = []
        targets: list[str] = []  # activation targets (deduplicated, in activation order)
        waves: dict[str, int] = {}
        conversation_modes: dict[str, str] = {}
        matched_index: int | None = None  # the flat rule index of the first hit (audit)
        finish: tuple | None = None
        success = False
        any_hit = False
        fan_out = False  # whether this evaluation is a fan-out evaluation (produces a new wave)

        rules = [rule for table in tables for rule in table["rules"]]
        for index, rule in enumerate(rules):
            when = rule.get("when")
            # The default rule hits only when nothing hit before it
            matched = (
                not any_hit if when == "otherwise" else condition_matches(extracted or {}, when)
            )
            detail_rules.append(
                {
                    "index": index,
                    "when": when,
                    "to": rule.get("to"),
                    "matched": bool(matched),
                    "conversation": rule.get("conversation", "reuse"),
                }
            )
            if not matched:
                continue
            any_hit = True
            if matched_index is None:
                matched_index = index
            to = rule.get("to")
            if to == END_LITERAL:
                success = True
                break  # a successful ending stops the whole evaluation
            rule_targets = branch_step_targets(rule)
            if isinstance(to, list):
                fan_out = True
            for target in rule_targets:
                mode = rule.get("conversation")
                if mode is not None and conversation_modes.get(target) != "new":
                    conversation_modes[target] = mode
                if target not in targets:
                    targets.append(target)
            if not rule.get("continue", False):
                break  # a hit ends the evaluation (the default semantics)

        resets: list[dict] = []

        for detail_rule in detail_rules:
            if not detail_rule["matched"]:
                continue
            rule = rules[detail_rule["index"]]
            if rule.get("reset") is not True:
                continue
            rule_targets = branch_step_targets(rule)
            if len(rule_targets) != 1:
                continue
            for det_id, det in steps.items():
                if (
                    isinstance(det, dict)
                    and det.get("type") == LOOP_COUNT_DETECTOR_TYPE
                    and det.get("watch") == rule_targets[0]
                ):
                    watch = str(det.get("watch"))
                    bases[det_id] = iterations.get(watch, 0)
                    resets.append(
                        {
                            "detector": det_id,
                            "watch": watch,
                            "base": bases[det_id],
                            "kind": "explicit",
                        }
                    )

        from_def = steps.get(from_step)
        loop_value = (extracted or {}).get(DETECTOR_LOOP_ENTRY)
        if (
            isinstance(from_def, dict)
            and from_def.get("type") == LOOP_COUNT_DETECTOR_TYPE
            and loop_value is True
            and all(t != from_def.get("watch") for t in targets)
        ):
            watch = str(from_def.get("watch"))
            bases[from_step] = iterations.get(watch, 0)
            resets.append(
                {
                    "detector": from_step,
                    "watch": watch,
                    "base": bases[from_step],
                    "kind": "auto",
                }
            )

        if not tables:
            # A step without a routing table = a terminal step: completing is a
            # successful ending (handed to the wave completion decision)
            success = True
        elif not any_hit and finish is None:
            # Nothing matched and no default rule saved it -> no_transition
            finish = (
                "failed",
                "no_transition",
                f"step {from_step}: no routing rule matched after it finished "
                "(every routing rule missed and there is no otherwise default rule)",
            )

        # Wave numbering (T2 semantics): waves are only created by fan-out
        # evaluations (a target-list rule hits or the continuous evaluation
        # produces multiple hits); a single-target arrival belongs to the wave
        # of its source job
        wave = source_wave
        activations: list[dict] = []
        if targets:
            if fan_out or len(targets) > 1:
                wave_box["value"] += 1
                wave = wave_box["value"]
            for target in targets:
                waves[target] = wave
                activation_seq_box["value"] += 1
                activations.append(
                    {
                        **conversation_activation(
                            target, steps.get(target, {}), conversation_modes.get(target)
                        ),
                        "seq": activation_seq_box["value"],
                        "wave_seq": wave,
                        "source_job_id": from_job_id,
                        "target_step_id": target,
                        "state": ACTIVATION_PENDING,
                        "created_at": now_ts(),
                    }
                )

        activation_ids = await self._store.record_transition_with_activations(
            turn_id=turn_id,
            from_job_id=from_job_id,
            step_id=from_step,
            matched=matched_index,
            detail_json=json.dumps(
                {"job_status": job_status, "rules": detail_rules, "resets": resets},
                ensure_ascii=False,
            ),
            next_step_id=targets[0] if targets else None,
            created_at=now_ts(),
            activations=activations,
        )
        for activation_id, activation in zip(activation_ids, activations, strict=True):
            ledger.register(
                activation_id,
                wave_seq=activation["wave_seq"],
                target=activation["target_step_id"],
                state=activation["state"],
            )
            live_activation_ids.add(activation_id)
        return {
            "finish": finish,
            "success": success,
            "targets": targets,
            "waves": waves,
            "activation_ids": activation_ids,
        }

    async def _finalize_turn(
        self,
        *,
        handle,
        turn_id,
        session_id,
        status,
        jobs,
        template,
        error_code=None,
        error_message=None,
        stop_reason=None,
        response_text=None,
        chain: list[str] | None = None,
    ) -> None:
        """Write the turn terminal state (the reply is computed per the final_response rule, §4.2) + usage aggregation + frame.

        stop_reason: written as human_request on a human-request close (a
        podium-side decision value; different source from the stop_reason the
        agent reports itself).
        response_text: when a reply is given explicitly, it is used (human-request
        close: the question text; the final_response rule does not apply under
        that stop_reason); when not given, it is computed per the final_response rule.
        chain: the continuation chain (newest first); when not given, it is
        computed on the fly from this turn's resumed_from — artifacts referenced
        by final_response are read along the chain (artifacts inherit across
        turns within a chain only).
        """
        if chain is None:
            chain = await resume_chain_turn_ids(self._store, turn_id)
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if status == "completed":
            fields["response_text"] = (
                response_text
                if response_text is not None
                else await self._final_response_text(turn_id, jobs, template, chain)
            )
        else:
            fields["response_text"] = (
                None  # failed / interrupted terminal states always have an empty reply (§4.2)
            )
        if stop_reason:
            fields["stop_reason"] = stop_reason
        if error_code:
            fields["error_code"] = error_code
        elif stop_reason == HUMAN_REQUEST_STOP_REASON:
            # A human-request close carries no error code (the question was delivered, not an error)
            fields["error_code"] = None
        if error_message:
            fields["error_message"] = error_message[:4096]
        # Usage aggregation includes only jobs that execute a model. Duration
        # keeps its existing behavior until the timing work is implemented.
        persisted_jobs = await self._store.list_jobs_by_turn(turn_id)
        usage = aggregate_job_usage(persisted_jobs).total
        duration = 0
        for job_row in jobs:
            if job_row.get("duration_ms"):
                duration += job_row["duration_ms"]
        # Sub-template call jobs are engine-owned (no runner process reconciles
        # them): a call still open when the turn ends is closed to match the
        # turn's terminal state (completed calls are closed by their return
        # step; an open call on a completed turn means a human-request
        # terminate stopped the flow mid-call)
        open_sub_close = (
            "incomplete"
            if status == "incomplete"
            else "failed"
            if status == "failed"
            else "cancelled"
        )
        for row in jobs:
            if row.get("step_type") != SUB_TEMPLATE_TYPE:
                continue
            # The in-memory rows are stale (a call completed by its return step
            # appended a fresh row next to the entry-time one): the current
            # database state decides whether the call is still open
            current = await self._store.get_job(row["job_id"])
            if current is None or current.get("status") not in ("pending", "running"):
                continue
            await self._store.update_job(
                row["job_id"],
                status=open_sub_close,
                error_message=f"the sub-template call ended with the turn ({status})",
                finished_at=fields["finished_at"],
            )
        fields["usage_json"] = usage_json(usage)
        if duration:
            fields["duration_ms"] = duration
        else:
            turn_row = await self._store.get_turn(turn_id)
            if turn_row is not None and turn_row["duration_ms"] is None and turn_row["started_at"]:
                fields["duration_ms"] = duration_ms(turn_row["started_at"], fields["finished_at"])
        await self._store.update_turn(turn_id, **fields)
        # The turn just became terminal: its message_chunk rows lose their only
        # reader (the reconnect rebuild covers the running turn only; the
        # aggregated content lives in the messages table) and are deleted here
        # so the event history stops growing without bound (Issue #331).
        pruned = await self._store.delete_turn_chunk_events(turn_id)
        # The superseded tool_call patches go the same way (the fold reads only
        # the last patch per call; the rows stay during the turn so a resend
        # dedupes by event_id)
        tool_pruned = await self._store.delete_turn_tool_intermediate_rows(turn_id)
        if pruned or tool_pruned:
            logger.info(
                "turn %s: pruned %d chunk events and %d superseded tool_call patches"
                " at the terminal state (%s)",
                turn_id,
                pruned,
                tool_pruned,
                status,
            )

        # The second refresh point of the "most recent task activity" semantics: the turn terminal state write
        await self._store.touch_session_activity(session_id, fields["finished_at"])

        response = fields.get("response_text")
        if status == "completed" and response:
            envelope = await self._store.insert_podium_event(
                turn_id=turn_id,
                session_id=session_id,
                event="final_response",
                data={
                    "text": response,
                    "status": status,
                    "stop_reason": fields.get("stop_reason"),
                },
                ts=fields["finished_at"],
            )
            if envelope is not None:
                self._bus.publish(
                    session_id=session_id,
                    turn_id=turn_id,
                    frame={"frame": "event", "turn_id": turn_id, "event": envelope},
                )
        row = await self._store.get_turn(turn_id)
        if row is not None:
            self._bus.publish(
                session_id=session_id,
                turn_id=turn_id,
                frame={"frame": "turn", "turn_id": turn_id, "turn": turn_to_api(row)},
            )
        # Release the orchestration registrations (the placeholder context + the tokens and active mappings of all job contexts)
        if self._manager is not None:
            for jctx in handle.contexts:
                self._manager.release_job_context(jctx)
            self._manager.release_orchestration(turn_id)
            # The terminal-state hook of the queue (design §4.4): an orchestration turn terminal state also triggers a drain
            await self._manager.drain_session_queue(session_id)

    # ---- query helpers ----

    async def human_request_reply(self, turn_id: str, job_id: str | None, request: dict) -> str:
        """The reply text of a human-request close (the question text always reaches the user).

        Prefer the final assistant message of that job (use it directly when it
        contains the question); otherwise compose it from the title and body in
        the event — the event has the full question text and does not depend on
        agent cooperation.
        """
        title = str(request.get("title") or "")
        description = str(request.get("description") or "")
        assistant = await self._job_response_text(turn_id, job_id) if job_id else None
        return question_reply(assistant, title, description)

    async def _sub_template_final_response(self, chain: list[str], call: dict) -> str | None:
        """The reply of a finished sub-template call: the child's own final_response rule.

        A configured key is read from the call's isolated (namespaced)
        artifacts along the continuation chain; the default rule takes the
        output of the last executed step of the call (max seq, kind=step;
        formatters do not count) — the same shape as the turn-level rule,
        scoped to the call. The step jobs are read from the store along the
        chain (a call finished by a continuation's return step has its last
        child jobs in a previous link turn, not in this run's memory).
        """
        cfg = call["source"].get("final_response")
        if isinstance(cfg, dict) and isinstance(cfg.get("artifact"), str) and cfg["artifact"]:
            return await artifacts_mod.read_artifact_chain(
                self._store, chain, namespaced(call["namespace"], cfg["artifact"])
            )
        prefix = namespaced(call["namespace"], "")
        last_call_job: dict | None = None
        for prior_turn_id in reversed(chain):
            rows = await self._store.list_jobs_by_turn(prior_turn_id)
            for row in rows:
                if row.get("kind") == "step" and str(row.get("step_id") or "").startswith(prefix):
                    last_call_job = row
        if last_call_job is None:
            return None
        return await self._job_response_text(str(last_call_job["turn_id"]), last_call_job["job_id"])

    async def _locate_open_sub_job(self, chain: list[str], parent_step: str) -> str | None:
        """The newest still-open sub-template call job of a parent step along the chain.

        A call continued after an interruption completes the row the
        interrupted run opened (that run's terminal close was provisional; the
        row represents the call as a whole). None when no open row exists.
        """
        for prior_turn_id in chain:
            rows = await self._store.list_jobs_by_turn(prior_turn_id)
            candidates = [
                row
                for row in rows
                if row.get("step_id") == parent_step
                and row.get("step_type") == SUB_TEMPLATE_TYPE
                and row.get("status") != "completed"
            ]
            if candidates:
                return str(candidates[-1]["job_id"])
        return None

    async def _final_response_text(
        self, turn_id: str, jobs: list[dict], template: dict, chain: list[str]
    ):
        """The reply of a successful turn terminal state (§4.2): a referenced key takes its content; by default the output of the last executed step (max seq and kind=step; formatters do not count).

        A referenced key is read along the continuation chain: artifacts within
        a chain inherit across turns (an ordinary turn's chain is just itself,
        behavior unchanged).
        """
        cfg = template.get("final_response")
        if isinstance(cfg, dict) and "artifact" in cfg:
            return await artifacts_mod.read_artifact_chain(self._store, chain, cfg["artifact"])
        # The flow-level steps only: a child step of a sub-template call is
        # internal to its call and surfaces through the call step's reply
        step_jobs = sorted(
            (
                job
                for job in jobs
                if job.get("kind") == "step" and SUB_NS_SEP not in str(job.get("step_id") or "")
            ),
            key=lambda job: job.get("seq", 0),
        )
        if not step_jobs:
            return None
        last_step_job = step_jobs[-1]
        if last_step_job.get("step_type") == SUB_TEMPLATE_TYPE:
            # A sub-template step's response text is the referenced template's
            # final_response value (written as its built-in step_response)
            return await artifacts_mod.read_artifact_chain(
                self._store,
                chain,
                f"{last_step_job['step_id']}{BUILTIN_RESPONSE_KEY_SUFFIX}",
            )
        return await self._job_response_text(turn_id, last_step_job["job_id"])

    async def _append_prompt_history(self, job_id: str, hint: str) -> None:
        """Append the correction hint into prompt_history_json (§4.3: reproduction and audit)."""
        job_row = await self._store.get_job(job_id)
        if job_row is None:
            return
        history = (
            json.loads(job_row["prompt_history_json"]) if job_row["prompt_history_json"] else []
        )
        history.append(hint)
        await self._store.update_job(
            job_id, prompt_history_json=json.dumps(history, ensure_ascii=False)
        )

    async def _publish_job_frame(self, job_id: str) -> None:
        """The job frame (§8.4 C3): pushed as soon as it is created (pending); running / terminal states are pushed by JobRunner.

        The frame carries the execution fields. The saved completed transition
        determines whether the execution data is ready to read."""
        row = await self._store.get_job(job_id)
        if row is not None:
            view = await job_api_view(
                self._store,
                row,
                redaction_secrets=[
                    ("server_address", getattr(self._runner, "server_base_url", ""))
                ],
            )
            self._bus.publish(
                session_id=row["session_id"],
                turn_id=row["turn_id"],
                frame={"frame": "job", "turn_id": row["turn_id"], "job": view},
            )
