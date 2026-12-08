"""JobRunner: execute one baton process per job (design doc §4.0 / §5.2 / WBS C1).

The "spawn -> monitor -> reconcile -> flush" execution body extracted from
turn_manager; one job = one continuous execution (the initial execution + up
to format_retries format-repair reruns; a rerun is another execution of the
same job and does not add a job row). The implicit `_main` job of a simple
turn also goes through the same path (behavior preserved: the turn state
machine, the exit-code reconciliation matrix, and the WS frame order are
fully identical to before the refactor).

- **spawn**: one `baton run` subprocess per job, injecting the job-level
  one-time token (BATON_AUTH_TOKEN, D16) and the loopback server-url,
  attaching `--agent` as needed (decision 11);
- **reconciliation** (§6.4): the process exit is the authoritative terminal
  signal — the turn_finished event sets the state first (stop_reason), and
  reconcile_exit does the final validation and backfill. Before reconciling,
  wait for the baton event stream to drain (connection detached), avoiding
  mistaking "the events have not been handled yet" for "the events never
  came";
- **The execution framework of format-repair reruns**: the rerun loop of
  run_job is in place (same-job rerun, format_retry_count increments); the
  rerun trigger decision (output contract parsing) belongs to the C3
  delivery, and the retry_decider never triggers in the C1 phase. **The full
  semantics of reruns are delivered with C3**: the correction hint delivered
  incrementally (the full original text is not resent), the
  prompt_history_json record, and the usage accumulation — the C1 rerun only
  validates the execution framework itself of "executing the same job again"
  (state reset, counting, no new rows).

Usage examples:
    runner = JobRunner(store=store, bus=bus, baton_exec="baton")
    outcome = await runner.run_job(ctx)   # ctx: ActiveTurn (with job_id)
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

from baton.app import STARTUP_TIMEOUT_STDOUT_MARKER
from baton.providers.acp.rpc import RESPONSE_LINE_TOO_LARGE_MARKER
from baton.providers.codex.session import RESUME_PHASE_STDOUT_MARKER
from podium.aggregator import AggregatedMessage, TurnAggregator, message_origin
from podium.baton_limiter import BatonProcessLimiter
from podium.bus import Bus
from podium.ids import now_ts
from podium.serializers import job_api_view, turn_to_api
from podium.store import Store

logger = logging.getLogger("podium.jobs")

# The stderr tail cap carried by error_message on exit code 2 (§6.4: ≤4KB)
STDERR_TAIL_MAX = 4096
# The cumulative cap of the continuous stderr / stdout draining (prevents the pipe from filling up and blocking the subprocess)
STDERR_DRAIN_CAP = 64 * 1024

EXIT4_NO_CAPTURE_MESSAGE = (
    "baton exited with code 4 and no error output was captured (both stdout and stderr are empty)"
)

EXIT2_NO_CAPTURE_MESSAGE = (
    "baton exited with code 2 and no error output was captured (both stdout and stderr are empty)"
)
# The cap in seconds of waiting for the baton event stream to drain before the exit-code reconciliation (a connection anomaly must not deadlock the reconciliation)
EVENT_STREAM_DRAIN_TIMEOUT = 2.0
# The poll interval in seconds while waiting for the event stream to drain (connection detachment is a millisecond-scale event; a smaller interval is more accurate)
EVENT_STREAM_DRAIN_POLL_INTERVAL = 0.01
# Startup guard window (Issue #229): a spawned baton must report session_started
# within this window; otherwise the job is terminated and lands as
# failed(startup_timeout). Deliberately above baton's establish deadline
# (120s) so a new baton's own clean failure (exit 4 + error event) wins, and
# this check stays the last line of defense for old batons or a lost event.
STARTUP_TIMEOUT_SECONDS = 180.0
_DEFAULT_STARTUP_TIMEOUT = object()


class CommandChannel(Protocol):
    """A connection channel that command frames can be delivered over (implemented by internal/baton_ws.BatonConnection)."""

    async def send_json(self, frame: dict) -> None:
        """Serialize one command frame and write it into the WS (protocol §3 command downlink)."""
        ...


# eq=False: contexts participate in sets / dictionaries by object identity (the session ->
# context set of T3 multiple in flight needs them hashable); field equality does not make the same context
@dataclass(eq=False)
class ActiveTurn:
    """The in-memory context of an in-flight turn / in-flight job (token / connection / process live in memory only, never landing in the database).

    The in-flight execution of a simple turn is its implicit `_main` job:
    job_id points at the jobs table row, and job_provider is the provider of
    the current in-flight job (the attach validation basis; the same as the
    turn's provider for a simple turn). conversation is the conversation slot
    (§4.7, None = the main slot main; the slot of an orchestration step = the
    step id). orchestration points at the owning orchestration's handle (the
    user-cancel flag of an orchestration turn is passed through it, and the
    engine checks after the job terminal state).
    """

    turn_id: str
    session_id: str
    provider: str
    agent: str | None
    workdir: str
    prompt_blocks: list[dict]
    token: str
    created_at: str
    thought_level: str | None = None
    # The resolved model of a single turn (Issue #21): non-empty -> the spawn argv carries
    # --model=<value> (equals form, same injection-protection reading as --thought-level); None -> not passed,
    # baton settles the provider default. Orchestration step jobs keep it None (the step-level model
    # field is a later template-DSL extension).
    model: str | None = None
    # Per-turn native provider directories. Managed execution sets these after
    # restoring the selected provider checkpoint and before any process starts.
    spawn_env: dict[str, str] = field(default_factory=dict, repr=False)
    # Managed jobs remove Podium and Site credentials inherited by the parent.
    removed_environment: frozenset[str] = field(default_factory=frozenset, repr=False)

    first_token_timeout_seconds: float | None = None
    event_gap_timeout_seconds: float | None = None
    job_id: str | None = None
    job_provider: str | None = None
    # Conversation slot (design §4.7, C2): None = the main slot main (a simple turn, no argument passed on spawn,
    # behavior byte-identical to the old version); the slot of an orchestration step = the step id
    conversation: str | None = None
    # Format-repair rerun count (a same-job rerun adds no row; the rerun trigger decision is in JobRunner)
    format_retry_count: int = 0
    # Fresh-native-session execution (Issue #289): True -> the spawn argv carries
    # --new-session=true, so baton ignores the stored binding and starts a new
    # native agent session (codex thread/start) instead of resuming the old one;
    # the new session id replaces the stored binding through baton's normal
    # write-back. Off by default: normal runs still resume the stored session.
    new_session: bool = False
    baton_instance: str | None = None
    # The identity of the current successful process launch. launch_id is
    # generated before spawn and persisted only after spawn succeeds;
    # execution_index is allocated by the timing write transaction.
    launch_id: str | None = None
    execution_index: int | None = None
    process: asyncio.subprocess.Process | None = None
    stop_requested: bool = False
    stop_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    stop_cause: str | None = None
    # Set by shutdown_gracefully on contexts without an orchestration handle
    # (simple turns, Issue #242): their finalize must override the baton's
    # cancelled exit report with the interrupted state — a restart is not a
    # user decision. Orchestration turns carry the same flag on their handle.
    shutdown_requested: bool = False
    stop_reason: str | None = None  # the turn_finished event sets the state first
    fatal_error_code: str | None = None
    fatal_error_message: str | None = None
    # One process execution contributes usage once. A distinct event ID may
    # still repeat turn_finished, so event deduplication alone is insufficient.
    turn_finished_received: bool = False
    task: asyncio.Task | None = field(default=None, repr=False)
    # The active WS connection (hung by baton_ws after a /ws/baton attach)
    connection: CommandChannel | None = None
    # The message aggregator (§5.5; the job lifecycle = the aggregator lifecycle, with a fallback flush on process exit)
    aggregator: TurnAggregator = field(default_factory=TurnAggregator, repr=False)
    # The owning orchestration handle (carried by the job contexts of an orchestration turn; None for a simple turn)
    orchestration: Any | None = None
    # The contract extraction result (written by the decider, read by the engine's transition evaluation; §4.3)
    # A human request (initiated by the agent mid-run, needing a human answer): the decision and the request text.
    # After baton_ws receives the human_request event, it decides per the step attribute and delivers the command;
    # the decision and the text are recorded here; the engine and the turn manager write the terminal state
    # (stop_reason=human_request) and the reply (the question text) accordingly.
    human_request: dict[str, Any] | None = None
    # An answer that has been submitted but not yet delivered to baton (stored while the WS is down during a pause wait;
    # resent after reconnect, the delivered flag marks whether it has been delivered)
    human_answer: dict[str, Any] | None = None

    human_answer_recorded: bool = False
    # The latest event_id from baton that has been persisted for this turn (advanced batch by batch by the write confirmation pipeline
    # internal/ingest.py; the attach_ack on reconnect carries it, and baton only resends frames after this
    # position). Only covers frames baton sent; podium's own events are not included; stored in memory,
    # lost on restart — and on restart baton has already exited via parent process death detection, and the turn is reconciled and re-dispatched, so no correctness issue.
    last_persisted_event_id: str | None = None
    # Set once this execution's session_started event has been ingested
    # (baton_ws._apply_event). The startup guard of _run_and_reconcile waits on
    # it; cleared at each execution so a same-job format-repair rerun is guarded
    # again (Issue #229: a live-but-silent baton must not stay running forever).
    session_started: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    # The known injected values to hide in the execution record's display copy of
    # this job's prompts, as (kind, value) pairs: the formatter's submit token and
    # the loopback server address from the environment hint. Set where the prompt
    # is assembled (the engine) and applied at the dispatch capture (baton_ws);
    # the real delivered prompt stays verbatim, only the recorded display copy is
    # masked. Empty for jobs without a prompt dispatch record (the simple turn).
    prompt_redaction_secrets: list[tuple[str, str]] = field(default_factory=list, repr=False)

    def request_stop(self, cause: str | None = None) -> None:
        """Record a stop request and wake a process waiting for capacity."""
        self.stop_requested = True
        if cause is not None:
            self.stop_cause = cause
        self.stop_event.set()


def reconcile_exit(
    exit_code: int,
    stop_reason: str | None,
    stderr_tail: str,
    stdout_tail: str = "",
    *,
    fatal_error_code: str | None = None,
    fatal_error_message: str | None = None,
) -> tuple[str, str | None, str | None]:
    """The exit-code reconciliation matrix (§6.4 authoritative table). Returns (terminal state, error_code, error_message).

    The process exit is the authoritative terminal signal: the turn_finished
    event sets the state first (stop_reason), and this does the final
    validation and backfill.
    """
    if fatal_error_code is not None:
        return "failed", fatal_error_code, fatal_error_message
    if exit_code == 0:
        if stop_reason == "cancelled":
            return "cancelled", None, None
        if stop_reason == "error":
            return "error", None, None
        if stop_reason is not None:
            return "completed", None, None
        # exit 0 but turn_finished never arrived (reconciliation fallback)
        return "incomplete", None, None
    if exit_code == 2:
        message = stdout_tail.strip() or stderr_tail.strip()
        return "failed", "startup_check_failed", (message or EXIT2_NO_CAPTURE_MESSAGE)
    if exit_code == 3:
        return "failed", "attach_rejected", None

    if exit_code == 4:
        message = stdout_tail.strip() or stderr_tail.strip()
        return "error", None, (message or EXIT4_NO_CAPTURE_MESSAGE)
    # 130 (killed by a signal) / other abnormal exits: the result is unknown, pending manual adjudication
    return "incomplete", None, None


def startup_failure_signature(
    *,
    status: str,
    error_code: str | None,
    exit_code: int | None,
    session_started: bool,
    resumed_native_session: bool,
    failure_message: str | None = None,
) -> bool:
    """Whether a finished execution failed while resuming the stored native session (Issue #289).

    This is the "startup failed, the task never executed" discriminator that
    gates the one fresh-native-session fallback. All of the following must
    hold:

    - session_started was never ingested for this execution (the prompt was
      never delivered, nothing ran);
    - a stored binding existed for this (session, provider, conversation);
      whether a first-ever start should also retry is not confirmed yet, so
      it stays outside this signature;
    - and baton itself reported a failure the report confirmed as the
      resume-failure problem: it exited by itself with status == "error",
      no error_code and exit code 4, and the captured stdout reason carries
      one of the two stable markers baton prints for these shapes — the
      dropped over-long response line (RESPONSE_LINE_TOO_LARGE_MARKER; at
      establish time the only plausibly oversized response is the resume
      replay, the report's confirmed cause), or the establish-deadline lapse
      with the printed phase naming the resume step ("(phase:
      session/resume)"; the 120s window covers binding query + establishment
      + prompt wait, so the bare timeout text alone cannot prove a resume
      was attempted — the codex session sets its phase right before each
      RPC). A turn-level error always arrives with the turn_finished event
      first, which would have set stop_reason and required a started
      session, so the exit-4 shape can only be the establishment phase.

    Podium's own startup guard outcome (error_code == "startup_timeout") is
    deliberately NOT accepted: when the guard terminates a live-but-silent
    baton there is no printed reason, so the failing establish step cannot
    be confirmed — the resume could have happened, or baton could have been
    stuck at binding query or initialize (report §6.1 requires confirming
    the resume request failed first). Such a turn stays terminal-failed.

    The caller supplies session_started from the execution context (unset =
    nothing ran), reads the binding existence from the store, and passes the
    job row's error_message (baton's captured stdout reason) as
    failure_message.
    """
    if session_started or not resumed_native_session:
        return False
    if status == "error" and error_code is None and exit_code == 4:
        message = failure_message or ""
        if RESPONSE_LINE_TOO_LARGE_MARKER in message:
            return True
        # The deadline shape counts only when the printed phase names the
        # resume step: initialize / session/start / binding-query / prompt
        # wait failures read differently and are not the confirmed problem.
        return STARTUP_TIMEOUT_STDOUT_MARKER in message and RESUME_PHASE_STDOUT_MARKER in message
    return False


async def drain_stderr(stream: asyncio.StreamReader | None, cap: int = STDERR_DRAIN_CAP) -> bytes:
    """Drain one output stream (stdout / stderr) continuously (prevents the pipe from filling up and blocking the subprocess), keeping the last `cap` bytes."""
    if stream is None:
        return b""
    tail = bytearray()
    while True:
        chunk = await stream.read(4096)
        if not chunk:
            break
        tail.extend(chunk)
        if len(tail) > cap:
            del tail[:-cap]
    return bytes(tail)


@dataclass
class JobOutcome:
    """The reconciliation result of one job execution (the caller lands the terminal state from it)."""

    status: str
    error_code: str | None = None
    error_message: str | None = None
    exit_code: int | None = None


class _JobLike(Protocol):
    """The minimal surface of an execution context visible to the rerun decision (ActiveTurn satisfies this shape)."""

    job_id: str | None
    format_retry_count: int


class JobRunner:
    """The per-job execution body: spawn / monitor / reconcile / flush (the only place that spawns and reconciles)."""

    def __init__(
        self,
        store: Store,
        bus: Bus,
        baton_exec: str,
        *,
        spawn_env: dict[str, str] | None = None,
        startup_timeout_seconds: float | None | object = _DEFAULT_STARTUP_TIMEOUT,
        baton_limiter: BatonProcessLimiter | None = None,
    ) -> None:
        self._store = store
        self._bus = bus
        self._baton_exec = baton_exec
        self._spawn_env = dict(spawn_env or {})
        self._startup_timeout_seconds = startup_timeout_seconds
        self._baton_limiter = baton_limiter or BatonProcessLimiter()
        # The server address injected into spawns (set by serve() to the actual loopback address after listening starts)
        self.server_base_url = ""
        # The rerun trigger decision of format-repair reruns (the contract parsing wiring point of C3): the signature is
        # async def decide(ctx) -> bool; always None in the C1 phase (no rerun triggered)
        self.retry_decider: Callable[[_JobLike], Awaitable[bool]] | None = None

    def _effective_startup_timeout(self) -> float | None:
        """Return the configured timeout while preserving the test and library default hook."""
        if self._startup_timeout_seconds is _DEFAULT_STARTUP_TIMEOUT:
            return STARTUP_TIMEOUT_SECONDS
        if self._startup_timeout_seconds is None:
            return None
        return float(self._startup_timeout_seconds)

    # ---- spawn ----

    def build_spawn_argv(self, ctx) -> list[str]:
        """Assemble the spawn argv (--agent / --thought-level / --model attached as needed; the loopback address injected as server-url).

        --thought-level is always in the equals form (design D5): for --opt=value
        argparse treats everything after = as the value, so a value starting with
        - (like -x, --foo) will not be parsed as a flag either, ruling out argv
        value injection. --model follows the same equals-form rule (Issue #21).
        """
        argv = [
            self._baton_exec,
            "run",
            "--provider",
            ctx.provider,
            "--session",
            ctx.session_id,
            "--workdir",
            ctx.workdir,
        ]
        if ctx.agent:
            argv += ["--agent", ctx.agent]
        if ctx.thought_level:
            argv.append(f"--thought-level={ctx.thought_level}")
        if getattr(ctx, "model", None):
            argv.append(f"--model={ctx.model}")

        if getattr(ctx, "first_token_timeout_seconds", None):
            argv.append(f"--first-token-timeout={ctx.first_token_timeout_seconds:g}")
        if getattr(ctx, "event_gap_timeout_seconds", None):
            argv.append(f"--event-gap-timeout={ctx.event_gap_timeout_seconds:g}")
        # Conversation slot (design §4.7): only an explicit slot is passed (omitting it = the main slot main,
        # byte-identical to the old baton / the old argv)
        if getattr(ctx, "conversation", None):
            argv += ["--conversation", ctx.conversation]
        # Fresh-native-session execution (Issue #289): equals form like --model,
        # so the value can never be read as a flag (injection-safe reading)
        if getattr(ctx, "new_session", False):
            argv.append("--new-session=true")
        argv += ["--server-url", self.server_base_url]
        return argv

    async def spawn(self, ctx) -> tuple[asyncio.subprocess.Process | None, str | None]:
        """Spawn the baton subprocess (injecting the job-level token). On failure returns (None, error message)."""
        if getattr(ctx, "stop_requested", False):
            return None, None
        removed_environment = getattr(ctx, "removed_environment", frozenset())
        inherited_environment = {**os.environ, **self._spawn_env}
        env = {
            **{
                key: value
                for key, value in inherited_environment.items()
                if key not in removed_environment
            },
            **getattr(ctx, "spawn_env", {}),
            "BATON_AUTH_TOKEN": ctx.token,
        }
        spawn_task = asyncio.create_task(
            self._baton_limiter.spawn(
                ctx.turn_id,
                *self.build_spawn_argv(ctx),
                env=env,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        )
        stop_event = getattr(ctx, "stop_event", None)
        stop_task = asyncio.create_task(stop_event.wait()) if stop_event is not None else None
        try:
            if stop_task is not None:
                done, _ = await asyncio.wait(
                    {spawn_task, stop_task}, return_when=asyncio.FIRST_COMPLETED
                )
                if stop_task in done:
                    if spawn_task.done():
                        proc = spawn_task.result()
                        await self._baton_limiter.terminate(proc)
                    else:
                        spawn_task.cancel()
                        with contextlib.suppress(asyncio.CancelledError):
                            await spawn_task
                    return None, None
            proc = await spawn_task
        except asyncio.CancelledError:
            spawn_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await spawn_task
            raise
        except OSError as exc:
            return None, str(exc)
        finally:
            if stop_task is not None:
                stop_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await stop_task
        return proc, None

    # ---- execution (spawn -> set running -> wait for exit -> reconcile) ----

    async def run_job(self, ctx, *, retry_decider=None) -> JobOutcome:
        """Execute one job and the same-job reruns requested by its retry decider.

        A rerun adds no job row (the same job_id) and format_retry_count
        increments; whether to rerun is decided by retry_decider (the parameter
        wins, falling back to the instance attribute — injected via the
        attribute for C1 tests; the C3 engine passes it per call to avoid
        concurrent orchestrations overwriting each other's decider).
        """
        decider = retry_decider if retry_decider is not None else self.retry_decider
        outcome = await self._execute_once(ctx)
        while (
            not getattr(ctx, "stop_requested", False) and decider is not None and await decider(ctx)
        ):
            ctx.format_retry_count += 1
            # Reset the mutable execution state left by the previous round before rerunning: stop_reason is a
            # set-first signal, and not clearing it would make the second round's reconcile_exit misjudge it as the
            # previous round's terminal state; process / baton_instance belong to the previous round's process and connection ownership
            ctx.stop_reason = None
            ctx.process = None
            ctx.baton_instance = None
            if ctx.job_id is not None:
                await self._store.update_job(ctx.job_id, format_retry_count=ctx.format_retry_count)
            logger.info("job %s format-repair rerun (round %s)", ctx.job_id, ctx.format_retry_count)
            outcome = await self._execute_once(ctx)
        return outcome

    async def terminate_job(self, ctx: ActiveTurn) -> None:
        """Stop a job, including a process registered after the stop request.

        Example: await runner.terminate_job(ctx)
        """
        if hasattr(ctx, "request_stop"):
            ctx.request_stop()
        else:
            ctx.stop_requested = True
        proc = ctx.process
        if proc is None or proc.returncode is not None:
            return
        try:
            proc.terminate()
        except ProcessLookupError:
            return
        exit_task = asyncio.create_task(proc.wait())
        try:
            await asyncio.wait_for(asyncio.shield(exit_task), timeout=5.0)
        except TimeoutError:
            if proc.returncode is None:
                with contextlib.suppress(ProcessLookupError):
                    proc.kill()
            await exit_task

    async def _finish_unstarted_cancel(self, ctx: ActiveTurn) -> JobOutcome:
        """Persist cancellation when no subprocess was registered."""
        if ctx.job_id is not None:
            await self._store.update_job(
                ctx.job_id,
                status="cancelled",
                finished_at=now_ts(),
                error_code=None,
                error_message=None,
            )
            await self._publish_job_frame(ctx)
        return JobOutcome(status="cancelled")

    async def _execute_once(self, ctx) -> JobOutcome:
        """A single execution: spawn -> set running -> wait for exit -> wait for the event stream to drain -> flush -> reconcile.

        See the note on _wait_event_stream_drained for why the reconciliation waits for the event stream to drain.
        """
        if getattr(ctx, "stop_requested", False):
            return await self._finish_unstarted_cancel(ctx)
        ctx.launch_id = str(uuid.uuid4())
        ctx.execution_index = None
        ctx.turn_finished_received = False
        ctx.fatal_error_code = None
        ctx.fatal_error_message = None
        # Fresh startup guard per execution: a same-job format-repair rerun must
        # be guarded again (the previous round's session_started stays set otherwise).
        # Tolerant access: minimal test doubles may omit the flag — the guard is
        # simply skipped then; every real ActiveTurn carries the field.
        started_flag = getattr(ctx, "session_started", None)
        if started_flag is not None:
            started_flag.clear()
        proc, spawn_error = await self.spawn(ctx)
        if proc is None:
            if getattr(ctx, "stop_requested", False):
                return await self._finish_unstarted_cancel(ctx)
            logger.warning("job %s spawn failed: %s", ctx.job_id, spawn_error)
            if ctx.job_id is not None:
                await self._store.update_job(
                    ctx.job_id,
                    status="failed",
                    error_code="spawn_failed",
                    error_message=(spawn_error or "")[:STDERR_TAIL_MAX],
                    finished_at=now_ts(),
                )
                await self._publish_job_frame(ctx)
            return JobOutcome(
                status="failed",
                error_code="spawn_failed",
                error_message=(spawn_error or "")[:STDERR_TAIL_MAX],
            )
        ctx.process = proc

        stdout_task = asyncio.get_running_loop().create_task(drain_stderr(proc.stdout))
        stderr_task = asyncio.get_running_loop().create_task(drain_stderr(proc.stderr))
        try:
            if getattr(ctx, "stop_requested", False):
                await self.terminate_job(ctx)
            return await self._run_and_reconcile(ctx, proc, stdout_task, stderr_task)
        finally:
            baton_limiter = getattr(self, "_baton_limiter", None)
            if baton_limiter is not None:
                if proc.returncode is None:
                    await self.terminate_job(ctx)
                # Stop any descendant that kept a Baton output descriptor open
                # before waiting for the output readers to reach EOF.
                await baton_limiter.ensure_exited(proc)
                await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)
                await baton_limiter.complete(proc, output_complete=True)

    async def _run_and_reconcile(
        self,
        ctx,
        proc: asyncio.subprocess.Process,
        stdout_task: asyncio.Task,
        stderr_task: asyncio.Task,
    ) -> JobOutcome:
        """Run and reconcile."""
        if ctx.job_id is not None:
            started_at = now_ts()
            launch_id = ctx.launch_id
            if launch_id is None:
                raise RuntimeError("the job execution has no launch identifier")
            ctx.execution_index = await self._store.start_job_execution(
                turn_id=ctx.turn_id,
                job_id=ctx.job_id,
                launch_id=launch_id,
                started_at=started_at,
            )
            await self._publish_job_frame(ctx)
        else:
            await self._store.update_turn(ctx.turn_id, status="running")
        # The turn frame: running (spawn succeeded)
        await self._publish_turn_frame(ctx)
        # Startup guard (Issue #229): bound the wait for session_started —
        # without it a live-but-silent baton leaves the job running forever
        await self._wait_startup(ctx, proc)
        exit_code = await proc.wait()
        # Observing the process exit does not mean the events reported by baton have been
        # handled: event frames may still be sitting in the socket waiting to be read. Wait
        # for the event stream to drain first, then do the exit-code reconciliation (see
        # the note on _wait_event_stream_drained).
        await self._wait_event_stream_drained(ctx)
        stderr_tail = (await stderr_task).decode("utf-8", errors="replace")
        stdout_tail = (await stdout_task).decode("utf-8", errors="replace")
        # Fallback flush on process exit (§7.3: the aggregation buffer is not lost; unclosed -> ended_at=None)
        await self.flush_aggregator(ctx, None)
        status, error_code, error_message = reconcile_exit(
            exit_code,
            ctx.stop_reason,
            stderr_tail,
            stdout_tail,
            fatal_error_code=ctx.fatal_error_code,
            fatal_error_message=ctx.fatal_error_message,
        )
        if getattr(ctx, "stop_cause", None) == "step_timeout":
            status, error_code, error_message = "cancelled", None, None
        if getattr(ctx, "stop_cause", None) == "startup_timeout":
            # The startup guard terminated the job (Issue #229): nothing ever
            # ran, so this is a failure with a code the UI can name, not a
            # generic signal-death incomplete
            status, error_code, error_message = (
                "failed",
                "startup_timeout",
                f"the agent did not report session_started within "
                f"{self._effective_startup_timeout():.0f}s and the job was terminated; retry the "
                f"turn, and if it repeats check the provider CLI",
            )
        if (
            status == "cancelled"
            and getattr(ctx, "orchestration", None) is not None
            and ctx.orchestration.shutdown_requested
        ):
            # A restart is not a user decision (Issue #231): a suspended baton
            # reports a cancelled stop_reason as the server kills it — land the
            # interrupted state instead, so the shutdown leaves exactly the
            # data a hard kill + recovery would and the startup auto-continue
            # picks the turn up.
            status, error_code, error_message = "incomplete", "server_restarted", None
        logger.info(
            "job %s process exited: exit=%s -> %s (stop_reason=%s)",
            ctx.job_id,
            exit_code,
            status,
            ctx.stop_reason,
        )
        if ctx.job_id is not None:
            execution_index = ctx.execution_index
            if execution_index is None:
                raise RuntimeError("the finished job has no execution index")
            await self._store.finish_job_execution(
                turn_id=ctx.turn_id,
                job_id=ctx.job_id,
                execution_index=execution_index,
                status=status,
                exit_code=exit_code,
                error_code=error_code,
                error_message=None if error_message is None else error_message[:STDERR_TAIL_MAX],
                finished_at=now_ts(),
            )
            await self._publish_job_frame(ctx)
        return JobOutcome(
            status=status,
            error_code=error_code,
            error_message=error_message,
            exit_code=exit_code,
        )

    # ---- startup guard ----

    async def _wait_startup(self, ctx: ActiveTurn, proc: asyncio.subprocess.Process) -> None:
        """Bound the wait for the job's session_started event (Issue #229).

        session_started is the only signal that the baton side finished
        establishing the agent session and that the prompt was (or is about to
        be) delivered. When the window lapses with neither session_started nor
        a process exit, the job is terminated with stop_cause=startup_timeout
        and reconciles to failed(startup_timeout). A user cancel that arrived
        in the meantime keeps its own stop_cause and takes precedence (the
        turn should end as cancelled, not failed).
        """
        started_flag = getattr(ctx, "session_started", None)
        startup_timeout = self._effective_startup_timeout()
        # Same tolerant access as _execute_once: contexts without the flag skip the guard
        if startup_timeout is None or started_flag is None or started_flag.is_set():
            return
        started = asyncio.create_task(started_flag.wait())
        exited = asyncio.create_task(proc.wait())
        try:
            await asyncio.wait(
                {started, exited},
                timeout=startup_timeout,
                return_when=asyncio.FIRST_COMPLETED,
            )
        finally:
            for task in (started, exited):
                task.cancel()
        if started_flag.is_set() or proc.returncode is not None:
            return
        if getattr(ctx, "stop_requested", False):
            # The user already asked to stop: the cancel path owns the outcome
            return
        logger.warning(
            "job %s startup timeout: no session_started within %.0fs, terminating the job",
            ctx.job_id,
            startup_timeout,
        )
        ctx.stop_cause = "startup_timeout"
        await self.terminate_job(ctx)

    # ---- event stream drain ----

    async def _wait_event_stream_drained(
        self, ctx, timeout: float = EVENT_STREAM_DRAIN_TIMEOUT
    ) -> None:
        """Wait for the baton event stream to drain (connection detached) before doing the exit-code reconciliation.

        Why the wait is necessary: baton reports `turn_finished` over the
        WebSocket, and only when podium receives this event does it write the
        stop_reason into the context (the "set state first" of the design doc).
        Observing the process exit (proc.wait() returning) does not mean this
        event has been handled — the event frame may still be sitting in the
        socket waiting to be read. Without this step, "not handled yet" is
        mistaken for "never came": the stop_reason read is empty, exit code 0
        is judged as incomplete, transitions routed on cancelled in templates
        do not hit, and the turn is recorded as failed(no_transition).

        How to know the stream has drained: the server's WebSocket connection
        is detached in the event loop close-out (in the finally of
        internal/baton_ws), and the connection being detached means every
        frame on this connection has been fully handled, so waiting for the
        connection detachment is enough.

        Edge cases:
        - the wait must have a cap: a connection anomaly must not deadlock the reconciliation; on timeout, reconcile as-is;
        - when baton never connected at all, there is no connection in the context and the wait is skipped;
        - on reconnect the connection is swapped for a new one, and the wait ends naturally once the last connection closes.
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while ctx.connection is not None:
            if loop.time() >= deadline:
                logger.warning(
                    "job %s waiting for the baton event stream to drain exceeded %.1f seconds, continuing to reconcile as-is",
                    ctx.job_id,
                    timeout,
                )
                return
            await asyncio.sleep(EVENT_STREAM_DRAIN_POLL_INTERVAL)

    # ---- flush and frames ----

    async def flush_aggregator(self, ctx, ts: str | None) -> None:
        """Flush the aggregation buffer into the database (turn_finished / fallback flush on process exit; §7.3 no message loss).

        Messages are attributed by job (job_id = the in-flight job; a simple turn's implicit _main job).
        """
        closed = ctx.aggregator.flush(ts)
        if closed is not None:
            row_id = await self._store.insert_message(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                message_id=closed.message_id,
                role=closed.role,
                origin=message_origin(closed.role, closed.human_input),
                subagent=closed.subagent,
                content_blocks=closed.content,
                content_text=closed.text,
                synthetic=closed.synthetic,
                started_at=closed.started_at,
                ended_at=closed.ended_at,
                job_id=ctx.job_id,
            )
            # The message frame: pushed as soon as the aggregation closes (fallback-flushed messages are pushed to subscribers too)
            self._publish_message_frame(ctx, row_id, closed)

    async def _publish_turn_frame(self, ctx) -> None:
        """The turn frame broadcast (§8.4: a full snapshot pushed on every create / run / terminal-state change)."""
        row = await self._store.get_turn(ctx.turn_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "turn", "turn_id": ctx.turn_id, "turn": turn_to_api(row)},
            )

    async def _publish_job_frame(self, ctx) -> None:
        """The job frame broadcast (§8.4 C3: a full snapshot pushed on every job status change, including formatter jobs).

        The frame carries the execution fields (summary and revision), so a
        summary change alone is worth a frame — the dispatch recorder publishes
        after appending records for exactly that reason.
        """
        if ctx.job_id is None:
            return
        row = await self._store.get_job(ctx.job_id)
        if row is not None:
            view = await job_api_view(
                self._store,
                row,
                redaction_secrets=[("server_address", self.server_base_url)],
            )
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "job", "turn_id": ctx.turn_id, "job": view},
            )

    def _publish_message_frame(self, ctx, row_id: int, msg: AggregatedMessage) -> None:
        """The message frame broadcast (§8.4: pushed as soon as the aggregation closes, same shape as a history endpoint entry)."""
        self._bus.publish(
            session_id=ctx.session_id,
            turn_id=ctx.turn_id,
            frame={
                "frame": "message",
                "turn_id": ctx.turn_id,
                "message": msg.to_api(
                    id=row_id,
                    turn_id=ctx.turn_id,
                    session_id=ctx.session_id,
                    origin=message_origin(msg.role, msg.human_input),
                ),
            },
        )
