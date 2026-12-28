"""turn_manager: publish -> register -> delegate to JobRunner / Engine for execution (design doc D3 / D13 / D14 / D16 / §6.4).

Responsibility boundary (§5.2): this module owns the turn lifecycle — publish
validation, the per-session lock (D13), turn row registration, the token index
(D16), the cancel API, startup recovery, graceful shutdown; the execution
details of "spawn -> monitor -> reconcile -> flush" are delegated to
conductor.jobs.JobRunner at job granularity; orchestration turns (C3) are
driven by conductor.engine.Engine as the state machine.

- **Publish**: validate the prompt block whitelist -> inside the per-session
  lock, "check in-flight -> insert row -> register" (D13: the lock only covers
  a millisecond-scale critical section; a second concurrent request is then
  rejected by the in-flight check);
- **Implicit job**: each simple turn synchronously inserts one `_main` job row
  on registration (kind=step, conversation NULL equivalent to the main slot);
  messages / events are attributed by job_id;
- **Orchestration turn**: publish_orchestrated_turn (the conductor_template
  publish body) -> turn row (provider NULL + template snapshot) -> the Engine
  schedules step by step per the template; each job's context is registered
  into the token and active maps via adopt/release (shared by attach / cancel);
- **Startup recovery** (D14): before listening starts, batch-mark all
  non-terminal turns and non-terminal jobs as incomplete
  (error_code=server_restarted), preventing a session from being permanently
  409 after a crash restart;
- **Shutdown** (§6.7): SIGTERM to in-flight baton processes, reaping for at
  most 10 seconds (one of the two no-orphan safeguards).
"""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from baton.protocol.prompt import InvalidPromptBlock, validate_prompt_blocks
from podium.baton_limiter import BatonProcessLimiter
from podium.bus import Bus
from podium.conductor.engine import Engine, OrchestrationHandle
from podium.conductor.human_request import (
    ACTION_ANSWER,
    HUMAN_REQUEST_STOP_REASON,
    ON_HUMAN_REQUEST_TERMINATE,
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    SeenHumanRequests,
)
from podium.conductor.input_protocol import (
    TURN_INPUT_SOURCE_SYSTEM,
    TURN_INPUT_SOURCE_USER,
    template_declares_original_requirement,
)
from podium.conductor.jobs import (
    STDERR_TAIL_MAX,
    ActiveTurn,
    CommandChannel,
    JobOutcome,
    JobRunner,
    reconcile_exit,
    startup_failure_signature,
)
from podium.conductor.renderer import (
    append_environment_hint,
    render_fresh_session_context,
    render_sugared_single_prompt,
)
from podium.conductor.resume import decide_resume
from podium.conductor.subtemplate import has_name_references
from podium.conductor.templates import (
    EVENT_GAP_TIMEOUT_SECONDS,
    FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE,
    step_provider_candidates,
)
from podium.conductor.turn_exit import classify_turn_exit
from podium.deep_json import dumps_deep, loads_deep
from podium.ids import new_command_id, new_job_id, new_turn_id, now_ts
from podium.serializers import message_to_api, turn_to_api
from podium.store import NONTERMINAL_STATUSES, Store, duration_ms
from podium.textutil import append_attachment_hint, attachment_hint_blocks, text_content
from podium.uploads import StagingFileMissing, UploadStore
from podium.usage import aggregate_job_usage, usage_json

logger = logging.getLogger("podium.turn")


FRESH_SESSION_RESULT_CHARS = 4000

SHUTDOWN_GRACE_SECONDS = 10.0


CANCEL_COMMAND_ESCALATE_SECONDS = 1.0

_CANCEL_ESCALATE_POLL_SECONDS = 0.05
# The reconciliation task join cap of shutdown_gracefully (§4.3): the writes after a dead
# process are usually far faster than the 2-second event drain cap, 10 seconds is the ceiling
RECONCILE_TASK_TIMEOUT_SECONDS = 10.0
_DEFAULT_RUNTIME_TIMEOUT = object()

# Re-exports: ActiveTurn / CommandChannel moved from the former turn_manager
# location to conductor.jobs (existing import paths keep working)
__all__ = [
    "ActiveTurn",
    "CommandChannel",
    "InvalidPromptBlock",
    "ProviderMissing",
    "ServerShuttingDown",
    "SessionBusy",
    "SessionNotFound",
    "StagingFileMissing",
    "TurnManager",
    "STDERR_TAIL_MAX",
    "reconcile_exit",
    "validate_prompt_blocks",
]


class SessionBusy(Exception):
    """The session already has an in-flight turn (D13 mutual exclusion)."""


class SessionNotFound(Exception):
    """The session does not exist (validated inside the publish lock; the API layer turns it into 404, sealing the interleaving race with deletion)."""


class ProviderMissing(ValueError):
    """The provider is missing and the session has no default (fail-fast on enqueue, can be turned into 400; design §4.2)."""


class ServerShuttingDown(Exception):
    """The shutdown marker is set: every entry that can start a new turn rejects the request (the API layer turns it into 503 server_shutting_down).

    The default message is the single source of the rejection text.
    """

    def __init__(
        self, message: str = "the server is shutting down and no longer accepts new tasks"
    ) -> None:
        super().__init__(message)


@dataclass
class PublishStarted:
    """The result of publish_or_enqueue: starts executing directly (same shape as the existing direct publish)."""

    ctx: ActiveTurn


@dataclass
class PublishEnqueued:
    """The result of publish_or_enqueue: the session is busy (or the queue is non-empty) and the request has been enqueued."""

    queue_id: str


class TurnManager:
    """Turn lifecycle management: publish / register / cancel / recover / shutdown (execution delegated to JobRunner / Engine)."""

    def __init__(
        self,
        store: Store,
        bus: Bus,
        baton_exec: str,
        *,
        reconcile_task_timeout: float = RECONCILE_TASK_TIMEOUT_SECONDS,
        spawn_env: dict[str, str] | None = None,
        uploads_home: Path | None = None,
        llm_home: Path | None = None,
        startup_timeout_seconds: float | None | object = _DEFAULT_RUNTIME_TIMEOUT,
        submit_grace_seconds: float | None | object = _DEFAULT_RUNTIME_TIMEOUT,
        baton_limiter: BatonProcessLimiter | None = None,
    ) -> None:
        self._store = store
        self._reconcile_task_timeout = reconcile_task_timeout
        self._bus = bus
        runner_kwargs: dict[str, object] = {"spawn_env": spawn_env}
        if startup_timeout_seconds is not _DEFAULT_RUNTIME_TIMEOUT:
            runner_kwargs["startup_timeout_seconds"] = startup_timeout_seconds
        self._runner = JobRunner(
            store, bus, baton_exec, baton_limiter=baton_limiter, **runner_kwargs
        )
        # llm_home: the podium home directory for the llm_endpoint channel to read llm.json (None disables the channel)
        self._engine = Engine(
            store=store,
            bus=bus,
            runner=self._runner,
            manager=self,
            home=llm_home,
            **(
                {"submit_grace_seconds": submit_grace_seconds}
                if submit_grace_seconds is not _DEFAULT_RUNTIME_TIMEOUT
                else {}
            ),
        )
        # W11 attachment ownership rewrite: None = not wired (directly constructed
        # test instances etc.), the staging ownership logic is skipped at publish;
        # the server assembly passes config.home / "uploads"
        self._uploads = UploadStore(uploads_home) if uploads_home is not None else None
        # The queue manager (design §4): self reference injected (same as Engine, to avoid circular imports)
        from podium.queue_manager import QueueManager

        self.queue_manager = QueueManager(store, bus, manager=self)
        self._locks: dict[str, asyncio.Lock] = {}
        # T3 multiple in flight (§4.3.3): session -> set of in-flight contexts
        # (one simple turn; an orchestration turn is the placeholder + each
        # branch job context); adopt appends, release removes
        self._active: dict[str, set[ActiveTurn]] = {}
        self._tokens: dict[str, ActiveTurn] = {}  # token -> ctx (the D16 handshake comparison set)
        # The placeholder contexts of orchestration turns (turn_id -> ctx; where cancel propagation and terminal-state release are registered)
        self._orchestrations: dict[str, ActiveTurn] = {}
        # Human requests already handled (per turn registration; resend protection only, no count cap)
        self._human_requests = SeenHumanRequests()
        # The shutdown marker (set by shutdown_gracefully at entry): while True, every
        # entry that can start a new turn rejects with ServerShuttingDown, and the
        # queue stays untouched (queued rows survive to the next startup drain)
        self._shutting_down = False
        # Turn rows the startup recovery found non-terminal (filled by
        # recover_on_startup before the batch mark; feeds auto_continue_restarted)
        self._restarted_turns: list[dict[str, Any]] = []

    @property
    def shutting_down(self) -> bool:
        """The shutdown marker (QueueManager reads it at the drain / run-now checkpoints)."""
        return self._shutting_down

    def _raise_if_shutting_down(self) -> None:
        """The common checkpoint of the new-task entries: reject while the shutdown marker is set."""
        if self._shutting_down:
            raise ServerShuttingDown()

    @property
    def server_base_url(self) -> str:
        """The server address injected into spawns (passed through to JobRunner)."""
        return self._runner.server_base_url

    @server_base_url.setter
    def server_base_url(self, value: str) -> None:
        self._runner.server_base_url = value

    # ---- D16: tokens ----

    def resolve_token(self, token: str | None) -> ActiveTurn | None:
        """Token -> turn context (constant-time comparison against every in-flight turn token)."""
        if not token:
            return None
        for expected, ctx in self._tokens.items():
            if hmac.compare_digest(expected, token):
                return ctx
        return None

    # ---- registration / release of orchestration job contexts (called by the Engine) ----

    def adopt_job_context(self, jctx: ActiveTurn) -> None:
        """An orchestration job's context enters the token and active maps (WS handshake pre-association / reachable for cancellation).
        T3 multiple in flight: appended to the session's context set (parallel branches do not overwrite each other)."""
        self._tokens[jctx.token] = jctx
        self._active.setdefault(jctx.session_id, set()).add(jctx)

    def release_job_context(self, jctx: ActiveTurn) -> None:
        """A job context leaves the maps (idempotent; released uniformly by the engine after the terminal state)."""
        self._tokens.pop(jctx.token, None)
        contexts = self._active.get(jctx.session_id)
        if contexts is not None:
            contexts.discard(jctx)
            if not contexts:
                self._active.pop(jctx.session_id, None)
        self._cleanup_lock_if_idle(jctx.session_id)

    def release_orchestration(self, turn_id: str) -> None:
        """Orchestration terminal state: release the placeholder context and clean up the lock dictionary (D13 prevents unbounded growth)."""
        self._human_requests.forget_turn(turn_id)
        placeholder = self._orchestrations.pop(turn_id, None)
        if placeholder is None:
            return
        self._tokens.pop(placeholder.token, None)
        contexts = self._active.get(placeholder.session_id)
        if contexts is not None:
            contexts.discard(placeholder)
            if not contexts:
                self._active.pop(placeholder.session_id, None)
        self._cleanup_lock_if_idle(placeholder.session_id)

    def _cleanup_lock_if_idle(self, session_id: str) -> None:
        lock = self._locks.get(session_id)
        if lock is not None and not lock.locked() and not self._active.get(session_id):
            self._locks.pop(session_id, None)

    # ---- connection management (for /ws/baton) ----

    def attach_connection(self, ctx: ActiveTurn, connection) -> None:
        """Hang the active connection after attach completes (the channel for command delivery)."""
        ctx.connection = connection

    def detach_connection(self, ctx: ActiveTurn, connection) -> None:
        """Remove after the connection drops (idempotent; a reconnect hangs a new connection)."""
        if ctx.connection is connection:
            ctx.connection = None

    async def send_command(self, ctx: ActiveTurn, cmd: str, extra: dict | None = None) -> bool:
        """Deliver a command frame over the active connection (returns False when there is no active connection; the caller goes down the fallback path)."""
        connection = ctx.connection
        if connection is None:
            return False
        frame: dict[str, Any] = {
            "frame": "command",
            "cmd": cmd,
            "cmd_id": new_command_id(),
            "session_id": ctx.session_id,
        }
        frame.update(extra or {})
        await connection.send_json(frame)
        return True

    async def cancel_turn(self, ctx: ActiveTurn) -> bool:
        """Deliver the cancel_turn command (the command path of the S2 cancel API; the caller falls back to SIGTERM when there is no connection)."""
        return await self.send_command(ctx, "cancel_turn")

    # ---- cancel API (§6.5: command first / SIGTERM fallback; T3 multicast) ----

    def active_contexts_by_turn(self, turn_id: str) -> list[ActiveTurn]:
        """All in-flight contexts of one turn (T3 multiple in flight: placeholder + each branch job)."""
        result: list[ActiveTurn] = []
        for contexts in self._active.values():
            for ctx in contexts:
                if ctx.turn_id == turn_id:
                    result.append(ctx)
        return result

    def job_context(self, turn_id: str, job_id: str) -> ActiveTurn | None:
        """Find the in-flight context by turn + job (for the attribution of agent answer submits)."""
        for ctx in self.active_contexts_by_turn(turn_id):
            if ctx.job_id == job_id:
                return ctx
        return None

    def active_turn_by_id(self, turn_id: str) -> ActiveTurn | None:
        """Find an in-flight context by turn id (the in-flight count is tiny; a linear scan is fine)."""
        contexts = self.active_contexts_by_turn(turn_id)
        return contexts[0] if contexts else None

    async def cancel(self, ctx: ActiveTurn) -> str:
        """Cancel an in-flight turn (§6.5): with an active connection, deliver the command first; without one, SIGTERM the process. T3 multicast (§4.3.3): deliver the cancel command / terminate the process to every in-flight context of the turn one by one; for an orchestration turn, set the user-cancel flag and abandon all its human waiters (the engine stops advancing after the current jobs reach their terminal states, and the turn ends as cancelled).
        Returns the means actually taken: "command" | "sigterm" | "none" (multicast takes the highest priority: if any context went down the command channel it reports "command", regardless of the context traversal order).

        Escalation ladder (see CANCEL_COMMAND_ESCALATE_SECONDS): whatever the
        multicast took, as long as the turn still has a live process it is
        given a 1-second window to reach its terminal state; if not, the live
        processes are SIGTERMed, given another 1-second window, and finally
        SIGKILLed. The return value still reports the means the cancel was
        issued through — the escalation is a reliability measure of this layer
        (visible in the logs).
        """
        orchestration = ctx.orchestration
        if orchestration is not None:
            orchestration.user_cancel_requested = True
            # Human wait state (C5): without a submit or a timeout, a cancel does
            # not wake by itself — wake all waiters of the turn with the sentinel
            # value and the engine closes per user_cancel_requested
            self._engine.cancel_human_wait(ctx.turn_id)
        used_command = False
        used_sigterm = False
        for target in self.active_contexts_by_turn(ctx.turn_id):
            target.request_stop("user_cancel")
            if target.connection is not None and await self.cancel_turn(target):
                used_command = True
                continue
            proc = target.process
            if proc is not None and proc.returncode is None:
                proc.terminate()
                logger.info(
                    "turn %s cancel: no active connection, SIGTERM sent to baton", ctx.turn_id
                )
                used_sigterm = True
        await self._escalate_until_terminal(ctx.turn_id)
        if used_command:
            return "command"
        if used_sigterm:
            return "sigterm"
        return "none"

    async def _escalate_until_terminal(self, turn_id: str) -> None:
        """The escalation ladder after a cancel: SIGTERM, then SIGKILL, until the turn is no longer in flight.

        Whatever the multicast took (command or SIGTERM), the agent may ignore
        it silently. Each level gets a 1-second window; a re-SIGTERM of a
        process that already received one is harmless (the signal is
        idempotent, and the returncode check skips reaped processes either
        way). SIGKILL is the last resort: the process dies, the exit
        reconciles to the incomplete terminal state, and the turn is guaranteed
        to end — the queue preempt / the stop button can no longer hang.
        """
        if not self._has_live_process(turn_id):
            return
        if await self._await_turn_left_active(turn_id, CANCEL_COMMAND_ESCALATE_SECONDS):
            return
        logger.warning(
            "turn %s cancel: not honored within %.1fs, escalating to SIGTERM",
            turn_id,
            CANCEL_COMMAND_ESCALATE_SECONDS,
        )
        self._signal_live_processes(turn_id, kill=False)
        if await self._await_turn_left_active(turn_id, CANCEL_COMMAND_ESCALATE_SECONDS):
            return
        logger.warning(
            "turn %s cancel: SIGTERM also not honored within %.1fs, escalating to SIGKILL",
            turn_id,
            CANCEL_COMMAND_ESCALATE_SECONDS,
        )
        self._signal_live_processes(turn_id, kill=True)

    def _has_live_process(self, turn_id: str) -> bool:
        """Whether the turn still has an un-reaped baton process (the escalation only makes sense with one)."""
        return any(
            target.process is not None and target.process.returncode is None
            for target in self.active_contexts_by_turn(turn_id)
        )

    def _signal_live_processes(self, turn_id: str, *, kill: bool) -> None:
        """Send a signal to every live baton process of the turn (kill=False -> SIGTERM, kill=True -> SIGKILL).

        Reaped processes (returncode set) are skipped; signalling a process
        that just exited is harmless either way (the asyncio transport
        ignores it).
        """
        for target in self.active_contexts_by_turn(turn_id):
            proc = target.process
            if proc is not None and proc.returncode is None:
                if kill:
                    proc.kill()
                else:
                    proc.terminate()
                logger.info(
                    "turn %s cancel: %s sent to baton", turn_id, "SIGKILL" if kill else "SIGTERM"
                )

    async def _await_turn_left_active(self, turn_id: str, timeout: float) -> bool:
        """Wait for the turn to leave the in-flight map (True = left within the timeout, i.e. the terminal-state write has completed).

        Polls the in-memory _active map only, no database involvement —
        _finalize discards the contexts right after the terminal-state write,
        which is exactly the condition "the turn has ended".
        """
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while self.active_contexts_by_turn(turn_id):
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            await asyncio.sleep(min(_CANCEL_ESCALATE_POLL_SECONDS, remaining))
        return True

    # ---- publish ----

    # ---- orchestration identity and cross-orchestration bridging (C6 §4.11.3) ----

    @staticmethod
    def turn_identity(row) -> str:
        """The orchestration identity of a turn = template name + entry-step provider (§4.11.3;
        the version component was removed together with the template version number, Issue #82).

        The identity special case of a sugared single = `__single__:<provider>`
        (only as an identity, never lands in the templates table).
        """
        if row["mode"] == "orchestrated":
            name = row["template_name"] or ""
            return f"{name}:{row['provider']}"
        return f"__single__:{row['provider']}"

    @staticmethod
    def original_requirement_turn_id(
        *, previous: dict[str, Any] | None, template_name: str, turn_id: str
    ) -> str | None:
        """Choose the source turn for an orchestration task's original requirement.

        A restart or continuation after an abnormal ending stays in the same
        task only when the previous row already identifies its source. Legacy
        rows without that identity remain unknown instead of treating a later
        ``again`` or ``continue`` input as the original requirement. A normally
        completed task or a template change starts a new task whose source is
        the new turn.
        """
        if (
            previous is not None
            and previous.get("template_name") == template_name
            and classify_turn_exit(previous) is not None
        ):
            source = previous.get("original_requirement_turn_id")
            return str(source) if source else None
        return turn_id

    def bridge_payload_for(self, prev_row) -> dict | None:
        """Decide whether this turn bridges relative to the previous turn (a different identity means bridging).

        Returns the bridge payload {"prev_response", "history_url"}; None when not bridging.
        prev_response is the final response of the previous turn (empty for
        failed / interrupted terminal states; the result section is omitted
        entirely while the background explanation is still provided).
        """
        prev_response = prev_row.get("response_text") or None
        return {
            "prev_response": prev_response,
            "history_url": (
                f"{self.server_base_url}/api/sessions/{prev_row['session_id']}/messages"
            ),
        }

    async def publish_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> ActiveTurn:
        """Publish one turn: validate -> register (inside the lock) -> execute asynchronously. Returns the in-flight context.

        C6 bridging: when the orchestration identity differs from the previous
        turn (such as provider-switched single->single), the prompt is sugared
        into the bridge format (user input + the previous task's result +
        background explanation); with the same identity (same-provider
        consecutive singles), the prompt blocks are delivered as-is, byte-for-byte
        equivalent.
        """
        self._raise_if_shutting_down()
        validate_prompt_blocks(prompt_blocks)
        ctx = await self.open_turn(
            session_id=session_id,
            provider=provider,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            agent=agent,
            thought_level=thought_level,
            model=model,
            single_identity=f"__single__:{provider}",
            input_source=input_source,
        )
        ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
        return ctx

    def resolve_human_input(self, turn_id: str, payload: dict, job_id: str | None = None) -> bool:
        """A human submit wakes an in-flight wait (C5). False = no waiter (after a restart, goes down the resume path).

        T3: with a job_id given, exactly that job's waiter is woken (parallel
        double human steps each submit and each get woken; see the engine's
        same-named method for details)."""
        return self._engine.resolve_human_input(turn_id, payload, job_id=job_id)

    def resolve_output_submit(self, token: str, value: Any) -> tuple[bool, str | None]:
        """A formatter job's POST submit hands the extracted result to the waiting engine (False = unknown token)."""
        return self._engine.resolve_output_submit(token, value)

    # ---- agent human requests (dimension one) ----

    def mark_human_request_seen(self, *, turn_id: str, job_id: str | None, request_id: str) -> bool:
        """Register one human request -> whether this is its first arrival in this turn.

        Only a resend guard (baton resends the same request event on a
        disconnect-and-reconnect); nothing is counted — questions are not
        budgeted.
        """
        return self._human_requests.mark_seen(turn_id=turn_id, job_id=job_id, request_id=request_id)

    async def deliver_human_answer(
        self,
        ctx: ActiveTurn,
        *,
        request_id: str,
        choice: str,
        text: str,
        action: str = ACTION_ANSWER,
        answers: list[str] | None = None,
    ) -> bool:
        """Deliver the decision command (answer / decline): send the human's decision back to the waiting agent.

        action defaults to answer (choice + text; answers carries the per-
        question list of a multi-question request — protocol doc §3, optional
        key, included only when present); a decline carries neither (all passed
        empty) — baton replies with the provider's decline form (protocol doc
        §7.1.3). Returns False = no active connection (WS dropped); the
        decision is stored in the context and resent by flush_pending_answer
        after reconnect.
        """
        extra = {
            "job_id": ctx.job_id,
            "request_id": request_id,
            "action": action,
            "choice": choice,
            "text": text,
        }
        if answers is not None:
            extra["answers"] = list(answers)
        return await self.send_command(ctx, "human_request_resolve", extra=extra)

    async def flush_pending_answer(self, ctx: ActiveTurn) -> bool:
        """Resend an answer that has not been delivered yet after a reconnect (an answer submitted while the WS was down must not be lost).

        Returns True = this resend was delivered. When the job has already ended
        (cancelled / timed out / the agent closed by itself), it is not delivered
        anymore — a late answer is idempotently rejected by baton.
        """
        answer = ctx.human_answer
        if not answer or answer.get("delivered"):
            return False
        if ctx.job_id is not None:
            job_row = await self._store.get_job(ctx.job_id)
            if job_row is None or job_row["status"] != "running":
                return False
        stored_answers = answer.get("answers")
        delivered = await self.deliver_human_answer(
            ctx,
            request_id=str(answer.get("request_id") or ""),
            choice=str(answer.get("choice") or ""),
            text=str(answer.get("text") or ""),
            action=str(answer.get("action") or ACTION_ANSWER),
            answers=list(stored_answers) if isinstance(stored_answers, list) else None,
        )
        if delivered:
            answer["delivered"] = True
            request = ctx.human_request
            if request and request.get("request_id") == answer.get("request_id"):
                request["delivered"] = True
        return delivered

    async def resume_orchestrated_turn(self, turn_id: str, resume_job_id: str) -> bool:
        """Continue from a submitted human job after a restart (C5 §4.10.3, called by the submit endpoint).

        Rebuild the placeholder context (where cancel / terminal-state release
        is registered) and start the resume task. Returns False = the turn does
        not meet the continuation conditions (not a running orchestration /
        still waiting for the submit).
        """
        self._raise_if_shutting_down()
        row = await self._store.get_turn(turn_id)
        if row is None or row["status"] != "running" or row["mode"] != "orchestrated":
            return False
        waiting = await self._store.get_waiting_human_job(turn_id)
        if waiting is not None:
            return False  # still waiting (the submit has not landed), no continuation
        session = await self._store.get_session(row["session_id"])
        # ---- the following is a synchronous section (no await), ruling out continuation races ----
        if turn_id in self._orchestrations:
            if self._engine.has_human_waiter(turn_id):
                return True  # in flight and waiting: reject a duplicate continuation
            # The in-flight registration exists but the engine has no waiter anymore
            # (scenarios like the engine being replaced in the same process) ->
            # takeover: clear the leftover registration, the old task is cancelled
            # shortly, and the resume starts
            stale = self._orchestrations.pop(turn_id)
            self._tokens.pop(stale.token, None)
            contexts = self._active.get(stale.session_id)
            if contexts is not None:
                contexts.discard(stale)
                if not contexts:
                    self._active.pop(stale.session_id, None)
            stale_task = stale.task
        else:
            stale_task = None
        session_id = row["session_id"]
        handle = OrchestrationHandle()
        placeholder = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider="",
            agent=None,
            workdir=row["workdir"],
            prompt_blocks=json.loads(row["prompt_json"]),
            token=secrets.token_urlsafe(32),
            created_at=now_ts(),
            orchestration=handle,
        )
        self._active.setdefault(session_id, set()).add(placeholder)
        self._tokens[placeholder.token] = placeholder
        self._orchestrations[turn_id] = placeholder
        placeholder.task = asyncio.get_running_loop().create_task(
            self._engine.resume_turn(
                turn_id=turn_id,
                session_id=session_id,
                template=loads_deep(row["template_json"]),
                workdir=row["workdir"],
                prompt_blocks=json.loads(row["prompt_json"]),
                default_provider=session.get("default_provider") if session else None,
                resume_job_id=resume_job_id,
                handle=handle,
            )
        )
        if stale_task is not None and not stale_task.done():
            stale_task.cancel()
        return True

    async def publish_orchestrated_turn(
        self,
        *,
        session_id: str,
        workdir: str,
        prompt_blocks: list[dict],
        template_row: dict,
        default_provider: str | None = None,
        auto_choose_enabled: bool = False,
        startup_recovery: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> ActiveTurn:
        """Publish an orchestration turn (§4.5 / §6.1, the conductor_template publish body).

        Registration inside the lock: the turn row (mode=orchestrated + template
        snapshot + provider=the resolved entry-step provider, C6 §4.11.4
        eliminating NULL) + the user message (not attributed to any job); the
        placeholder context registers the active map (cancel / session-occupied
        semantics identical to a simple turn), the orchestration task starts
        asynchronously (driven by the Engine). C6 bridging: when the
        orchestration identity differs from the previous turn, the entry step
        receives the previous turn's delivery through the bridge sections
        (§4.11.3).

        Dimension-two continuation: when the template declares
        `on_abnormal_exit: "resume"` and the previous link turn ended abnormally,
        the new turn keeps running from the broken step (`resumed_from` points
        at the previous link turn), with artifacts and loop budgets inherited
        along the continuation chain; whenever the conditions are not met, it is
        handled as restart. startup_recovery=True (the startup auto-continue of
        a restart-interrupted turn, Issue #234) skips the declaration gate: a
        service restart is an infrastructure event, so recovery always tries to
        continue from the broken step regardless of the template's user-re-entry
        mode; the objective conditions (snapshot / broken step / chain cap / no
        parallel steps) still fall back to restart.
        """
        self._raise_if_shutting_down()
        validate_prompt_blocks(prompt_blocks)
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._publish_orchestrated_locked(
                session_id=session_id,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                template_row=template_row,
                default_provider=default_provider,
                auto_choose_enabled=auto_choose_enabled,
                startup_recovery=startup_recovery,
                input_source=input_source,
            )

    async def _publish_orchestrated_locked(
        self,
        *,
        session_id: str,
        workdir: str,
        prompt_blocks: list[dict],
        template_row: dict,
        default_provider: str | None = None,
        turn_id: str | None = None,
        auto_choose_enabled: bool = False,
        startup_recovery: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> ActiveTurn:
        """The lock-free kernel of publish_orchestrated_turn (the caller must already hold the session's publish lock, D13).

        The behavior is fully identical to the public method: check the session
        -> check in-flight -> insert row -> materialize message -> register the
        placeholder -> start the engine task. Split out so that a later queued
        publish entry can reuse the registration logic within the same lock
        (this phase changes no external behavior). turn_id may be pre-generated
        by the caller (a queue dequeue broadcasts the dequeue frame with the
        turn_id first); generated in-process by default. startup_recovery is
        forwarded to decide_resume as ignore_mode_declaration (Issue #234).
        """
        if not await self._store.session_exists(session_id):
            raise SessionNotFound(f"session not found: {session_id}")
        active = await self._store.get_active_turn(session_id)
        if active is not None:
            raise SessionBusy(f"session already has an in-flight turn: {active['turn_id']}")
        turn_id = turn_id or new_turn_id()
        now = now_ts()
        # The previous turn (for the bridge decision and the continuation decision; must be read before inserting this turn)
        prev = await self._store.get_last_turn(session_id)
        body: dict = loads_deep(template_row["body_json"])
        # Select the saved execution template before resolving providers or claiming uploads.
        # startup_recovery (the startup auto-continue) skips the on_abnormal_exit gate: a
        # service restart is not a user decision, so recovery tries to resume regardless
        # of the template's user-re-entry mode (Issue #234)
        resume_plan, resume_reason = await decide_resume(
            self._store,
            template=body,
            prev_turn=prev,
            new_turn_id=turn_id,
            ignore_mode_declaration=startup_recovery,
        )
        logger.info("turn %s continuation decision: %s", turn_id, resume_reason)
        if resume_plan is not None:
            # A continuation keeps executing the previous link turn's snapshot
            # (already expanded at its own accept time), so a referenced
            # template being edited or deleted in between cannot affect it
            body = resume_plan.template
        elif has_name_references(body):
            # A fresh flow accepts the task now: every sub-template name
            # reference is resolved into an embedded copy (TemplateRefMissing
            # rejects the accept when a referenced template no longer exists)
            body = loads_deep(await self._store.expand_template_snapshot(dumps_deep(body)))
        # The entry provider recorded on the turn row (C6): the entry agent step's first
        # provider candidate (the old single format reads as its own single candidate), or an
        # empty-string placeholder for built-in entry steps. Publishing does not validate
        # templates (write time is the only validation point, Issue #201); an entry step of a
        # legacy template without a provider fails at execution with provider_missing, not here.
        # A mid-turn switch to a later candidate never rewrites this value: the cross-orchestration
        # identity stays pinned to the first candidate, so republishing the same template
        # resolves the same identity and adds no bridge background.
        entry_candidates = step_provider_candidates(
            (body.get("steps") or {}).get(body.get("entry")) or {}
        )
        entry_provider = (
            (entry_candidates[0]["provider"] if entry_candidates else None)
            or default_provider
            or ""
        )
        startup_steps = (
            [resume_plan.start_step, *resume_plan.extra_starts]
            if resume_plan is not None
            else [body["entry"]]
            if isinstance(body.get("entry"), str) and body["entry"]
            else []
        )
        original_requirement_turn_id = self.original_requirement_turn_id(
            previous=prev,
            template_name=template_row["name"],
            turn_id=turn_id,
        )
        create_original_requirement_artifact = (
            original_requirement_turn_id is not None
            and not template_declares_original_requirement(body)
        )
        # W11 ownership rewrite: staged attachments move into this session's directory and the uris in the blocks are rewritten to the final paths.
        # After the in-flight check and before the row insertion — a busy session
        # does not move files; a missing staging entry (cleaned up by timeout or
        # already taken) raises StagingFileMissing for the API layer to turn into
        # 400, and no row is written.
        # From here on, insert_turn / insert_message / the engine's initial blocks
        # and the delivered blocks are same-source, consistent in all three places;
        # the rewrite precedes the W3 attachment assembly (the attachment section references the final paths).
        if self._uploads is not None:
            prompt_blocks = self._uploads.claim(session_id, prompt_blocks)
        await self._store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider=entry_provider,  # C6 §4.11.4: uniformly record the entry provider
            agent=None,
            thought_level=None,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            status="pending",
            created_at=now,
            mode="orchestrated",
            template_name=template_row["name"],
            template_json=dumps_deep(body),
            # Continuation chain: points at the previous link turn (NULL = not a continuation turn)
            resumed_from=prev["turn_id"] if resume_plan is not None else None,
            auto_choose_enabled=auto_choose_enabled,
            input_source=input_source,
            original_requirement_turn_id=original_requirement_turn_id,
            create_original_requirement_artifact=create_original_requirement_artifact,
            startup_paths=[[step_id] for step_id in startup_steps],
        )
        # The first refresh point of the "most recent task activity" semantics: the turn publish (pending established)
        await self._store.touch_session_activity(session_id, now)
        # The user prompt lands in the database (not attributed to any job: an orchestration turn has no implicit _main job)
        message_row_id = await self._store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"p_{turn_id}",
            role="user",
            origin="podium",
            content_blocks=prompt_blocks,
            content_text=text_content(prompt_blocks),
            started_at=now,
            ended_at=now,
        )

        user_input_envelope = await self._store.insert_podium_event(
            turn_id=turn_id,
            session_id=session_id,
            event="user_input",
            data={
                "text": text_content(prompt_blocks),
                "blocks": prompt_blocks,
                "source": input_source,
            },
            ts=now,
        )
        # Placeholder context: session occupation / cancel entry (real baton contexts
        # are registered and released per job by the Engine). The handle is created
        # and hung at publish time — a cancel between publishing and engine start
        # takes effect through it (the engine loop checks the flag before every advance)
        handle = OrchestrationHandle()
        bridge = None
        if prev is not None:
            this_identity = f"{template_row['name']}:{entry_provider}"
            if self.turn_identity(prev) != this_identity:
                bridge = self.bridge_payload_for(prev)
        placeholder = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider="",
            agent=None,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now,
            orchestration=handle,
        )
        self._active.setdefault(session_id, set()).add(placeholder)
        self._tokens[placeholder.token] = placeholder
        self._orchestrations[turn_id] = placeholder
        await self._publish_turn_frame(placeholder)
        # The user_input event frame: right after the turn frame (the client has the turn entry first)
        if user_input_envelope is not None:
            self._bus.publish(
                session_id=session_id,
                turn_id=turn_id,
                frame={"frame": "event", "turn_id": turn_id, "event": user_input_envelope},
            )
        # The user-input message frame: pushed right after the turn frame, so a live
        # subscriber renders the user input without waiting for a reconnect or refresh
        await self._publish_user_message_frame(session_id, turn_id, message_row_id)
        placeholder.task = asyncio.get_running_loop().create_task(
            self._engine.run_turn(
                turn_id=turn_id,
                session_id=session_id,
                template=body,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                default_provider=default_provider,
                handle=handle,
                bridge=bridge,
                resume_plan=resume_plan,
            )
        )
        return placeholder

    async def publish_or_enqueue(
        self,
        *,
        session_id: str,
        provider: str | None,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        template_row: dict | None = None,
        default_provider: str | None = None,
        auto_choose_enabled: bool = False,
        startup_recovery: bool = False,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> PublishStarted | PublishEnqueued:
        """The unified publish entry (design §4.3): run directly when idle; enqueue when busy or the queue is non-empty.

        Judged inside the lock: with an in-flight turn -> enqueue (the 202 queued
        semantics); idle but the queue non-empty -> keep FIFO — latecomers go to
        the tail and the head starts immediately (sealing the race window
        "between the terminal-state write and the drain"); idle and the queue
        empty -> go through the existing lock-free kernel for a direct publish,
        behavior fully identical to the original publish_turn /
        publish_orchestrated_turn. With a template_row given it is an
        orchestration publish (a publish `model` is not consumed — the step
        configuration carries the model choice, Issue #21). Templates are not
        validated here: validation happens only at write time (Issue #201), and
        a step provider of a legacy template is resolved (or fails with
        provider_missing) by the engine at execution. Only a single task still
        resolves its provider upfront (the publish argument or the session
        default); when neither exists the enqueue fails fast (ProviderMissing,
        the API layer turns it into 400) and no queue row is produced.
        """
        self._raise_if_shutting_down()
        validate_prompt_blocks(prompt_blocks)
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            if not await self._store.session_exists(session_id):
                raise SessionNotFound(f"session not found: {session_id}")
            active = await self._store.get_active_turn(session_id)
            if active is None and await self._store.count_queued_tasks(session_id) == 0:
                # Idle and the queue empty: direct publish (the existing path, behavior unchanged).
                # startup_recovery only reaches this branch: the startup auto-continue skips
                # busy / queued sessions beforehand, and a queued row does not carry the
                # resume intent — a rare race-enqueued continuation then follows the normal
                # declaration semantics (logged by the continuation decision)
                if template_row is not None:
                    ctx = await self._publish_orchestrated_locked(
                        session_id=session_id,
                        workdir=workdir,
                        prompt_blocks=prompt_blocks,
                        template_row=template_row,
                        default_provider=default_provider,
                        auto_choose_enabled=auto_choose_enabled,
                        startup_recovery=startup_recovery,
                        input_source=input_source,
                    )
                else:
                    ctx = await self._open_turn_locked(
                        session_id=session_id,
                        provider=provider or "",
                        workdir=workdir,
                        prompt_blocks=prompt_blocks,
                        agent=agent,
                        thought_level=thought_level,
                        model=model,
                        single_identity=f"__single__:{provider}",
                        input_source=input_source,
                    )
                    ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
                return PublishStarted(ctx)
            # Busy, or idle but the queue non-empty: enqueue (the template snapshot is frozen at enqueue time).
            # Only a single task resolves its provider upfront (the publish argument or the session default,
            # design §4.2): when neither exists the enqueue fails fast and no queue row is produced; the
            # resolution result is stored into the queue row (the dequeue path does not resolve again).
            # Orchestration tasks are not validated here (write time is the only validation point, Issue #201):
            # the queue row keeps the resolved provider as-is (NULL for template-mode sessions without a default).
            resolved_provider = provider
            if not resolved_provider:
                session = await self._store.get_session(session_id)
                resolved_provider = session.get("default_provider") if session else None
            if not resolved_provider and template_row is None:
                raise ProviderMissing(
                    "provider is missing (neither the publish parameters nor the session default has one)"
                )
            if template_row is not None and has_name_references(
                loads_deep(template_row["body_json"])
            ):
                # The queue freezes the snapshot at enqueue time, so the name
                # references are resolved into embedded copies right here (a
                # dequeue never reads the templates table again)
                template_row = {
                    **template_row,
                    "body_json": await self._store.expand_template_snapshot(
                        template_row["body_json"]
                    ),
                }
            queue_id = await self.queue_manager.enqueue(
                session_id=session_id,
                provider=resolved_provider,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                agent=agent,
                thought_level=thought_level,
                model=model,
                template_row=template_row,
                auto_choose_enabled=auto_choose_enabled,
                input_source=input_source,
            )
            if active is None:
                # The race branch of idle-but-queue-non-empty (§4.3): the head starts immediately, the FIFO invariant holds
                await self.queue_manager.drain_locked(session_id)
            return PublishEnqueued(queue_id)

    async def drain_session_queue(self, session_id: str) -> bool:
        """The drain delegation at an orchestration turn terminal state (called at the end of Engine._finalize_turn, §4.4)."""
        return await self.queue_manager.drain_queue(session_id)

    async def drain_startup_queues(self) -> int:
        """Startup drain (§4.4-3): drain once for every session that "has queued rows and no in-flight turn".

        Called after the startup recovery (D14): sessions interrupted by the
        restart are idle now, and the queue head starts automatically. Returns
        the number of sessions that started executing at startup.
        """
        started = 0
        for session_id in await self._store.list_queued_task_sessions():
            if await self.queue_manager.drain_queue(session_id):
                started += 1
        return started

    async def open_turn(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        ensure_session: bool = True,
        single_identity: str | None = None,
        input_source: str = TURN_INPUT_SOURCE_USER,
        turn_id: str | None = None,
    ) -> ActiveTurn:
        """Register an in-flight turn (no spawn): "check session -> check in-flight -> insert row -> register" inside the lock.

        Also inserts the implicit `_main` job row (C1: the execution unit of a
        simple turn; messages / events are attributed by its job_id). With
        ensure_session=True, the session existence is validated inside the lock
        (SessionNotFound) — sharing the same lock with DELETE (D13), sealing the
        interleaving race between "validate existence / no in-flight" and
        deletion. Tests and the /ws/baton unit tests can call it directly to get
        the token and context (bypassing real subprocesses).
        """
        lock = self._locks.setdefault(session_id, asyncio.Lock())
        async with lock:
            return await self._open_turn_locked(
                session_id=session_id,
                provider=provider,
                workdir=workdir,
                prompt_blocks=prompt_blocks,
                agent=agent,
                thought_level=thought_level,
                model=model,
                ensure_session=ensure_session,
                single_identity=single_identity,
                input_source=input_source,
                turn_id=turn_id,
            )

    def start_turn(self, ctx: ActiveTurn) -> asyncio.Task:
        """Start a turn that was registered with :meth:`open_turn`."""
        if ctx.task is not None:
            raise RuntimeError(f"turn already started: {ctx.turn_id}")
        ctx.task = asyncio.get_running_loop().create_task(self._run_turn(ctx))
        return ctx.task

    async def cancel_unstarted_turn(self, ctx: ActiveTurn) -> None:
        """Cancel a registered turn without entering the process runner."""
        if ctx.task is not None:
            raise RuntimeError(f"turn already started: {ctx.turn_id}")
        ctx.request_stop("user_cancel")
        finished_at = now_ts()
        if ctx.job_id is not None:
            await self._store.update_job(
                ctx.job_id,
                status="cancelled",
                finished_at=finished_at,
            )
        await self._finalize(ctx, status="cancelled")

    async def _open_turn_locked(
        self,
        *,
        session_id: str,
        provider: str,
        workdir: str,
        prompt_blocks: list[dict],
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        ensure_session: bool = True,
        single_identity: str | None = None,
        turn_id: str | None = None,
        input_source: str = TURN_INPUT_SOURCE_USER,
    ) -> ActiveTurn:
        """The lock-free kernel of open_turn (the caller must already hold the session's publish lock, D13).

        The behavior is fully identical to open_turn: check the session -> check
        in-flight -> insert row -> register. Split out so that a later queued
        publish entry can reuse the registration logic within the same lock (this
        phase changes no external behavior). turn_id may be pre-generated by the
        caller (a queue dequeue broadcasts the dequeue frame with the turn_id
        first); generated in-process by default.
        """
        if ensure_session and not await self._store.session_exists(session_id):
            raise SessionNotFound(f"session not found: {session_id}")
        active = await self._store.get_active_turn(session_id)
        if active is not None:
            raise SessionBusy(f"session already has an in-flight turn: {active['turn_id']}")
        # W11 ownership rewrite: staged attachments move into this session's directory and the uris in the blocks are rewritten to the final paths.
        # After the in-flight check and before the row insertion — a busy session
        # does not move files; a missing staging entry (cleaned up by timeout or
        # already taken) raises StagingFileMissing for the API layer to turn into
        # 400, and no row is written.
        # From here on insert_turn / insert_message and the delivered blocks are same-source
        # (consistent in all three places); the rewrite precedes the W3 attachment
        # assembly (the attachment section references the final paths).
        if self._uploads is not None:
            prompt_blocks = self._uploads.claim(session_id, prompt_blocks)
        turn_id = turn_id or new_turn_id()
        job_id = new_job_id()
        now = now_ts()
        # C6 bridge decision (inside the lock, same reading as the orchestration publish): when the
        # orchestration identity differs from the previous turn, the delivered prompt is sugared into the
        # bridge format (user input + the previous task's result + background explanation); the user
        # message still records the user's original input (the history API records the user's own words,
        # prompt_json / the delivery is the full bridge text, same decoupling as §4.10.3)
        # W3 attachment path assembly: the non-bridge branch appends attachment
        # blocks after the original block list; the bridge branch appends them
        # after the bridge text block (independent text blocks, not merged into
        # the bridge text; the attachment section is generated from the file://
        # resource_link blocks in the original blocks). The turn row and the user
        # message record the user blocks (see insert_turn / insert_message below);
        # only the job row and ctx use the processed delivery blocks (the §10.4
        # reading); the only exception: after the W11 ownership rewrite above,
        # the uris of uploaded attachments are the final paths in all three places
        job_prompt_blocks = append_attachment_hint(prompt_blocks)
        prev = await self._store.get_last_turn(session_id)
        if (
            single_identity is not None
            and prev is not None
            and self.turn_identity(prev) != single_identity
        ):
            bridge = self.bridge_payload_for(prev)
            prompt_text = render_sugared_single_prompt(
                user_input=text_content(prompt_blocks),
                prev_response=bridge["prev_response"],
                history_url=bridge["history_url"],
            )
            job_prompt_blocks = [
                {"type": "text", "text": prompt_text},
                *attachment_hint_blocks(prompt_blocks),
            ]
        # Execution environment hint (implicit injection): appended to the end of
        # every delivered prompt (after the attachment section, keeping the user's
        # original block the first text block); a simple turn carries no step line.
        # Injected before the job row insert so prompt_json keeps the
        # "job row = delivered full text" reading.
        job_prompt_blocks = append_environment_hint(
            job_prompt_blocks,
            session_id=session_id,
            turn_id=turn_id,
            provider=provider,
            server_base_url=self.server_base_url,
        )
        await self._store.insert_turn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            thought_level=thought_level,
            model=model,
            workdir=workdir,
            prompt_blocks=prompt_blocks,
            status="pending",
            created_at=now,
            input_source=input_source,
        )
        # The first refresh point of the "most recent task activity" semantics: the turn publish (pending established)
        await self._store.touch_session_activity(session_id, now)
        # The implicit `_main` job (§4.0 invariant: every turn has at least one job; conversation is NULL, equivalent to the main slot)
        await self._store.insert_job(
            job_id=job_id,
            turn_id=turn_id,
            session_id=session_id,
            kind="step",
            step_id="_main",
            iteration=1,
            seq=1,
            provider=provider,
            agent=agent,
            workdir=workdir,
            conversation=None,
            thought_level=thought_level,
            model=model,
            prompt_json=json.dumps(job_prompt_blocks, ensure_ascii=False),
            status="pending",
            created_at=now,
        )
        # The user prompt lands in the database (§7.3: completed synchronously within the publish request, guaranteeing history visibility;
        # origin=podium, the message_id is synthesized by podium, closed at publish time;
        # attributed to the implicit _main job)
        message_row_id = await self._store.insert_message(
            turn_id=turn_id,
            session_id=session_id,
            message_id=f"p_{turn_id}",
            role="user",
            origin="podium",
            content_blocks=prompt_blocks,
            content_text=text_content(prompt_blocks),
            started_at=now,
            ended_at=now,
            job_id=job_id,
        )

        user_input_envelope = await self._store.insert_podium_event(
            turn_id=turn_id,
            session_id=session_id,
            event="user_input",
            data={
                "text": text_content(prompt_blocks),
                "blocks": prompt_blocks,
                "source": input_source,
            },
            job_id=job_id,
            ts=now,
        )
        ctx = ActiveTurn(
            turn_id=turn_id,
            session_id=session_id,
            provider=provider,
            agent=agent,
            workdir=workdir,
            prompt_blocks=job_prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now,
            thought_level=thought_level,
            model=model,
            first_token_timeout_seconds=FIRST_TOKEN_TIMEOUT_LAST_CANDIDATE,
            event_gap_timeout_seconds=EVENT_GAP_TIMEOUT_SECONDS,
            job_id=job_id,
            job_provider=provider,
        )
        self._active.setdefault(session_id, set()).add(ctx)
        self._tokens[ctx.token] = ctx
        # The turn frame: pushed as soon as pending (created) (subscribers receive the creation snapshot before the spawn)
        await self._publish_turn_frame(ctx)
        # The user_input event frame: right after the turn frame (the client has the turn entry first)
        if user_input_envelope is not None:
            self._bus.publish(
                session_id=session_id,
                turn_id=turn_id,
                frame={"frame": "event", "turn_id": turn_id, "event": user_input_envelope},
            )
        # The user-input message frame: pushed right after the turn frame, so a live
        # subscriber renders the user input without waiting for a reconnect or refresh
        await self._publish_user_message_frame(session_id, turn_id, message_row_id)
        return ctx

    def session_lock(self, session_id: str) -> asyncio.Lock:
        """The session's publish lock (D13: shared by DELETE and publish, the caller uses explicit async with)."""
        return self._locks.setdefault(session_id, asyncio.Lock())

    async def _publish_user_message_frame(self, session_id: str, turn_id: str, row_id: int) -> None:
        """The user-input message frame broadcast.

        Pushed right after that turn's pending turn frame: the client builds
        the turn entry from the turn frame first, so the message frame can
        attach to an existing turn (a message frame for an unknown turn would
        be dropped by the client). Same payload shape as the history endpoint
        entry; without it a live subscriber would only see the user input
        after the next reconnect or page refresh.
        """
        row = await self._store.get_message(row_id)
        if row is None:
            return
        self._bus.publish(
            session_id=session_id,
            turn_id=turn_id,
            frame={"frame": "message", "turn_id": turn_id, "message": message_to_api(row)},
        )

    # ---- execution (delegated to JobRunner) and terminal state ----

    async def _run_turn(self, ctx: ActiveTurn) -> None:
        """Execute the implicit _main job (spawn/monitor/reconcile/flush in JobRunner) -> write the turn terminal state."""
        outcome: JobOutcome = await self._runner.run_job(ctx)
        # The one fresh-native-session fallback (Issue #289): when the job died
        # during agent-session startup (nothing executed), retry once in a
        # brand-new native session — same provider, same delivered prompt, as a
        # second job row linked by previous_job_id. Cancels, shutdowns and
        # anything that got past startup never enter the fallback.
        fallback = await self._fresh_session_fallback(ctx)
        if fallback is not None:
            ctx, outcome = fallback
        request = ctx.human_request
        if request is not None and request.get("action") == ON_HUMAN_REQUEST_TERMINATE:
            # Human-request close (terminate): the turn terminal state = completed +
            # stop_reason=human_request (no error code), the reply = the question text.
            # A simple turn has no template; terminate is the default.
            await self._finalize(
                ctx,
                status="completed",
                stop_reason=HUMAN_REQUEST_STOP_REASON,
                response_text=await self._engine.human_request_reply(
                    ctx.turn_id, ctx.job_id, request
                ),
            )
            return
        status, error_code = outcome.status, outcome.error_code
        if (
            getattr(ctx, "shutdown_requested", False)
            and getattr(ctx, "stop_cause", None) != "user_cancel"
            and status in ("cancelled", "incomplete")
        ):
            # Issue #242: the graceful shutdown stopped this simple turn — the
            # baton's exit report reads cancelled (graceful) or the exit lands
            # incomplete (signal-killed), but a restart is not a user decision.
            # Land the interrupted state either way so graceful shutdowns and
            # hard kills leave identical data, and the startup auto-continue
            # picks the turn up exactly like orchestrated turns (the engine's
            # shutdown_requested branch). A user cancel in flight (stop_cause
            # user_cancel) keeps its user-decision cancel.
            status, error_code = "incomplete", "server_restarted"
        await self._finalize(
            ctx,
            status=status,
            error_code=error_code,
            error_message=outcome.error_message,
            exit_code=outcome.exit_code,
        )

    async def _fresh_session_fallback(
        self, ctx: ActiveTurn
    ) -> tuple[ActiveTurn, JobOutcome] | None:
        """One fresh-native-session retry for a simple turn's startup failure (Issue #289).

        The failed attempt's own user input is re-sent to a brand-new native
        session of the same provider, composed with the conversation's saved
        progress: the previous turn's input, its recorded result, and both
        turns' attachment sections — a continuation input like "again" alone
        cannot drive a fresh session. The failed attempt's job row keeps its
        error and the new row links back through previous_job_id. Returns the
        fallback context and its outcome, or None when the conditions are not
        met: the failure must match the startup-failure signature
        (session_started never arrived — the prompt was never delivered,
        nothing executed — and a stored binding existed, so baton was resuming
        the old native session), and a user cancel / graceful shutdown keeps
        its own path.
        """
        if getattr(ctx, "stop_requested", False) or getattr(ctx, "shutdown_requested", False):
            return None
        if ctx.job_id is None:
            return None
        row = await self._store.get_job(ctx.job_id)
        if row is None:
            return None
        if not startup_failure_signature(
            status=row["status"],
            error_code=row["error_code"],
            exit_code=row["exit_code"],
            session_started=ctx.session_started.is_set(),
            # The fallback covers a failure to RESUME the stored native session
            # (the binding existed): that is the failure the report confirmed.
            # Whether a first-ever start should also retry is not confirmed yet.
            resumed_native_session=(
                await self._store.get_binding(
                    ctx.session_id, row["provider"], row["conversation"] or "main"
                )
                is not None
            ),
            failure_message=row["error_message"],
        ):
            return None
        logger.info(
            "turn %s: job %s failed while resuming the native session, retrying once "
            "in a fresh native session (provider %s)",
            ctx.turn_id,
            ctx.job_id,
            row["provider"],
        )
        fallback_id = new_job_id()
        now = now_ts()
        # The fallback prompt (Issue #289 review): a simple continuation input
        # like "again" alone cannot drive a brand-new session. The failed
        # attempt's own user input stays the task (first block, verbatim —
        # baton's skill-token translation reads the first text block). The
        # context delivers two pieces, possibly from different earlier turns:
        # the nearest earlier turn's input (the requirement of the failed
        # episode, with its attachment section), and the most recent earlier
        # turn that actually produced a result — an intermediate turn that
        # itself died during startup has nothing to give (the confirmed
        # episode: finished turn -> startup-failed turn -> "again").
        turn_row = await self._store.get_turn(ctx.turn_id)
        current_blocks = (
            loads_deep(str(turn_row["prompt_json"]))
            if turn_row is not None
            else list(ctx.prompt_blocks)
        )
        prompt_blocks = append_attachment_hint(current_blocks)
        prev_row = await self._store.get_previous_turn(ctx.session_id, ctx.turn_id)
        if prev_row is not None:
            result_row = await self._store.get_previous_turn_with_result(
                ctx.session_id, ctx.turn_id
            )
            saved_result: str | None = None
            saved_result_turn_id: str | None = None
            if result_row is not None:
                saved_result_turn_id = str(result_row["turn_id"])
                saved_result = str(result_row.get("response_text") or "").strip()
                if len(saved_result) > FRESH_SESSION_RESULT_CHARS:
                    saved_result = (
                        saved_result[:FRESH_SESSION_RESULT_CHARS]
                        + "\n... (truncated; the full text is readable via the history)"
                    )
            prev_blocks = loads_deep(str(prev_row["prompt_json"] or "[]"))
            prompt_blocks.append(
                {
                    "type": "text",
                    "text": render_fresh_session_context(
                        prev_input=text_content(prev_blocks),
                        saved_result=saved_result,
                        saved_result_turn_id=saved_result_turn_id,
                    ),
                }
            )
            prompt_blocks.extend(attachment_hint_blocks(prev_blocks))
        prompt_blocks = append_environment_hint(
            prompt_blocks,
            session_id=ctx.session_id,
            turn_id=ctx.turn_id,
            provider=row["provider"],
            server_base_url=self.server_base_url,
        )
        fallback_prompt_json = json.dumps(prompt_blocks, ensure_ascii=False)
        # The fallback row mirrors the failed one (same step slot) and links
        # back to it; it carries the composed fallback prompt, so the record
        # stays "job row = delivered full text". The old row keeps the first
        # failure and its original prompt verbatim.
        await self._store.insert_job(
            job_id=fallback_id,
            turn_id=ctx.turn_id,
            session_id=ctx.session_id,
            kind=row["kind"],
            step_id=row["step_id"],
            iteration=row["iteration"],
            seq=row["seq"],
            provider=row["provider"],
            agent=row["agent"],
            workdir=row["workdir"],
            conversation=row["conversation"],
            thought_level=row["thought_level"],
            model=row["model"],
            prompt_json=fallback_prompt_json,
            status="pending",
            created_at=now,
            attempt_no=(row["attempt_no"] or 0) + 1,
            previous_job_id=ctx.job_id,
        )
        fallback_ctx = ActiveTurn(
            turn_id=ctx.turn_id,
            session_id=ctx.session_id,
            provider=row["provider"],
            agent=row["agent"],
            workdir=row["workdir"],
            prompt_blocks=prompt_blocks,
            token=secrets.token_urlsafe(32),
            created_at=now,
            thought_level=row["thought_level"],
            model=row["model"],
            first_token_timeout_seconds=ctx.first_token_timeout_seconds,
            event_gap_timeout_seconds=ctx.event_gap_timeout_seconds,
            job_id=fallback_id,
            job_provider=row["provider"],
            conversation=row["conversation"],
            # The whole point of the fallback: baton ignores the stored binding
            # and starts a new native session
            new_session=True,
        )
        # Swap the active context registration: the failed attempt's context is
        # done (its aggregator flushed at reconcile), the fallback takes over
        # the session slot and the token map.
        contexts = self._active.get(ctx.session_id)
        if contexts is not None:
            contexts.discard(ctx)
            contexts.add(fallback_ctx)
        self._tokens.pop(ctx.token, None)
        self._tokens[fallback_ctx.token] = fallback_ctx
        outcome = await self._runner.run_job(fallback_ctx)
        return fallback_ctx, outcome

    async def _publish_turn_frame(self, ctx: ActiveTurn) -> None:
        """The turn frame broadcast (§8.4: a full snapshot pushed on every create / run / terminal-state change)."""
        row = await self._store.get_turn(ctx.turn_id)
        if row is not None:
            self._bus.publish(
                session_id=ctx.session_id,
                turn_id=ctx.turn_id,
                frame={"frame": "turn", "turn_id": ctx.turn_id, "turn": turn_to_api(row)},
            )

    async def _finalize(
        self,
        ctx: ActiveTurn,
        *,
        status: str,
        error_code: str | None = None,
        error_message: str | None = None,
        exit_code: int | None = None,
        stop_reason: str | None = None,
        response_text: str | None = None,
    ) -> None:
        """Terminal-state write + release of the active map / token + bus broadcast (the only release exit).

        stop_reason: written as human_request on a human-request close (a
        podium-side decision value; different source from the stop_reason the
        agent reports itself).
        response_text: when a reply is given explicitly, it is used (human-request
        close: the question text); when not given, the turn's final assistant
        message is taken per the existing rule.
        """
        fields: dict[str, Any] = {"status": status, "finished_at": now_ts()}
        if exit_code is not None:
            fields["exit_code"] = exit_code
        if error_code is not None:
            fields["error_code"] = error_code
        if error_message is not None:
            fields["error_message"] = error_message
        if stop_reason:
            fields["stop_reason"] = stop_reason
        if response_text is not None:
            fields["response_text"] = response_text
        elif status == "completed" and ctx.job_id is not None:
            # C6 convergence (§4.11.4): the default final_response of a simple turn
            # aligns automatically — the reply = the full final assistant message of
            # the turn (empty for failed / interrupted terminal states)
            messages = await self._store.list_job_messages(
                ctx.turn_id, ctx.job_id, role="assistant"
            )
            if messages:
                fields["response_text"] = messages[-1]["content_text"]

        turn_row = await self._store.get_turn(ctx.turn_id)
        if turn_row is not None and turn_row["duration_ms"] is None and turn_row["started_at"]:
            fields["duration_ms"] = duration_ms(turn_row["started_at"], fields["finished_at"])
        jobs = await self._store.list_jobs_by_turn(ctx.turn_id)
        fields["usage_json"] = usage_json(aggregate_job_usage(jobs).total)
        await self._store.update_turn(ctx.turn_id, **fields)
        # The turn just became terminal: its message_chunk rows lose their only
        # reader (the reconnect rebuild covers the running turn only; the
        # aggregated content lives in the messages table) and are deleted here
        # so the event history stops growing without bound (Issue #331).
        pruned = await self._store.delete_turn_chunk_events(ctx.turn_id)
        # The superseded tool_call patches go the same way (the fold reads only
        # the last patch per call; the rows stay during the turn so a resend
        # dedupes by event_id)
        tool_pruned = await self._store.delete_turn_tool_intermediate_rows(ctx.turn_id)
        if pruned or tool_pruned:
            logger.info(
                "turn %s: pruned %d chunk events and %d superseded tool_call patches"
                " at the terminal state (%s)",
                ctx.turn_id,
                pruned,
                tool_pruned,
                status,
            )

        # The second refresh point of the "most recent task activity" semantics: the turn terminal-state write
        await self._store.touch_session_activity(ctx.session_id, fields["finished_at"])

        response = fields.get("response_text")
        if status == "completed" and response:
            envelope = await self._store.insert_podium_event(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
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
                    session_id=ctx.session_id,
                    turn_id=ctx.turn_id,
                    frame={"frame": "event", "turn_id": ctx.turn_id, "event": envelope},
                )

        contexts = self._active.get(ctx.session_id)
        if contexts is not None:
            contexts.discard(ctx)
            if not contexts:
                self._active.pop(ctx.session_id, None)
        self._tokens.pop(ctx.token, None)
        # D13: clean up the lock dictionary entry once the session has no in-flight turn (prevents unbounded growth)
        self._cleanup_lock_if_idle(ctx.session_id)

        # The turn frame: terminal state (full snapshot after the reconciliation)
        await self._publish_turn_frame(ctx)

        # The terminal-state hook of the queue (design §4.4): after the
        # terminal-state write, the map release, and the terminal-state frame
        # broadcast, drain once — if the queue is non-empty, its head (or the
        # preempt-priority item) starts executing automatically
        await self.queue_manager.drain_queue(ctx.session_id)

    # ---- lifecycle ----

    async def recover_on_startup(self) -> int:
        """Startup recovery (D14): mark all non-terminal turns and non-terminal jobs as incomplete.

        Must be called before listening starts. After the batch mark, the
        interrupted turns are selected (incomplete + server_restarted, the
        newest per session — this covers both the turns the mark just wrote and
        the ones a graceful shutdown already wrote itself, Issue #231) and
        remembered — auto_continue_restarted republishes those sessions after
        the server is ready.
        """
        recovered_at = now_ts()
        await self._store.mark_nonterminal_timing_interrupted(recovered_at)
        count = await self._store.mark_nonterminal_incomplete("server_restarted", recovered_at)
        job_count = await self._store.mark_nonterminal_jobs_incomplete(
            "server_restarted", recovered_at
        )
        self._restarted_turns = await self._store.select_interrupted_turns()

        if count or job_count:
            logger.warning(
                "startup recovery: %s non-terminal turns and %s non-terminal jobs marked"
                " incomplete (server_restarted)",
                count,
                job_count,
            )
        return count

    async def auto_continue_restarted(self) -> int:
        """Startup auto-continue (Issue #225): republish every session the restart interrupted.

        For each session whose turn the recovery just marked incomplete
        (server_restarted), publish one explicit "continue" input through the
        normal publish path — a template turn always tries to continue from the
        broken step (startup_recovery skips the on_abnormal_exit declaration:
        a service restart is an infrastructure event, not a user decision,
        Issue #234; the saved template is reused and exceeding its chain cap
        stops recovery without starting over),
        a simple turn re-invokes the agent on the same conversation. The input
        is a real user turn, visible in the timeline.

        Skip conditions: a session that is busy again (a preserved declared wait
        from this restart, or a queue row the startup drain just started) gets
        no second input — publishing would only pile onto its queue. A template
        that no longer exists is skipped with a warning. Per-session failures
        are logged and never abort the loop. Returns the number of sessions
        continued.
        """
        if self._shutting_down:
            return 0
        # One entry per session: the newest interrupted turn (at most one
        # non-terminal turn per session exists; the newest wins defensively)
        latest: dict[str, dict[str, Any]] = {}
        for row in self._restarted_turns:
            prev = latest.get(row["session_id"])
            if prev is None or (row.get("created_at") or "") > (prev.get("created_at") or ""):
                latest[row["session_id"]] = row
        started = 0
        for session_id, row in latest.items():
            try:
                if await self._store.get_active_turn(session_id) is not None:
                    continue
                if await self._store.count_queued_tasks(session_id) > 0:
                    continue
                template_row = None
                if row.get("template_name"):
                    template_row = await self._store.get_template(str(row["template_name"]))
                    if template_row is None:
                        logger.warning(
                            "startup auto-continue: session %s skipped (template %s not found)",
                            session_id,
                            row["template_name"],
                        )
                        continue
                await self.publish_or_enqueue(
                    session_id=session_id,
                    provider=row.get("provider"),
                    workdir=str(row["workdir"]),
                    prompt_blocks=[{"type": "text", "text": "continue"}],
                    agent=row.get("agent"),
                    thought_level=row.get("thought_level"),
                    model=None if template_row is not None else row.get("model"),
                    template_row=template_row,
                    default_provider=row.get("provider"),
                    auto_choose_enabled=bool(row.get("auto_choose_enabled")),
                    input_source=TURN_INPUT_SOURCE_SYSTEM,
                    # A service restart is an infrastructure event, not a user decision:
                    # recovery always tries to continue from the broken step regardless of
                    # the template's on_abnormal_exit declaration (Issue #234)
                    startup_recovery=True,
                )
                started += 1
                logger.info(
                    "startup auto-continue: session %s continued from interrupted turn %s",
                    session_id,
                    row["turn_id"],
                )
            except Exception:
                logger.exception("startup auto-continue: session %s failed, skipping", session_id)
        return started

    async def _is_pure_declared_wait(self, turn_id: str) -> bool:
        """Whether the turn's only in-flight jobs are declared human-step waits.

        The §4.10.3 restart-survival shape: no process to terminate, no
        reconciliation to wait for — the parked branch tasks stay parked and the
        rows survive to the next startup, where the recovery exception keeps
        them waiting (Issue #225).
        """
        jobs = await self._store.list_jobs_by_turn(turn_id)
        has_declared_wait = any(
            job["status"] == "waiting_human" and job.get("wait_kind") in (None, WAIT_KIND_DECLARED)
            for job in jobs
        )
        if not has_declared_wait:
            return False
        return not any(
            job["status"] in NONTERMINAL_STATUSES
            or (
                job["status"] == "waiting_human"
                and job.get("wait_kind") == WAIT_KIND_AGENT_QUESTION
            )
            for job in jobs
        )

    async def shutdown_gracefully(self, timeout: float = SHUTDOWN_GRACE_SECONDS) -> None:
        """Shutdown (§6.7): set the shutdown marker, SIGTERM to in-flight baton processes, reap for at most `timeout` seconds, hard-kill on timeout.

        The marker rejects every new-task entry (publish / resume / run-now throw
        ServerShuttingDown, the queue stops draining — queued rows survive to the
        next startup drain) and makes a second call return immediately
        (idempotent). Orchestration turns additionally get user_cancel_requested
        on their handles: after the current job's reconciliation the engine stops
        evaluating transitions. The stop lands as the interrupted state
        (incomplete + error_code=server_restarted, Issue #231) — a restart is
        not a user decision, so it must never read as one, and the startup
        auto-continue picks these turns up exactly like hard-kill recoveries.
        Simple turns carry the same intent on their context (shutdown_requested,
        Issue #242): their finalize overrides the baton's cancelled exit report
        with the identical interrupted state, so graceful shutdowns and hard
        kills leave the same data for every turn kind.
        Exception (Issue #225): a turn whose only in-flight jobs are declared
        human-step waits is left untouched — it survives the restart still
        waiting (the documented §4.10.3 behavior), continued by a human submit.

        After the processes exit, the reconciliation tasks must still finish
        (the finalize write must complete before the database closes), joined
        with a cap of RECONCILE_TASK_TIMEOUT_SECONDS; on timeout the unfinished
        turn ids are logged and the shutdown continues — the leftover non-terminal
        turns are marked incomplete by the next startup recovery (D14), and the
        data integrity is guaranteed by the SQLite WAL.
        """
        if self._shutting_down:
            return  # idempotent: the second call returns immediately
        self._shutting_down = True
        active = [ctx for contexts in self._active.values() for ctx in contexts]
        if not active:
            return
        procs = [
            ctx.process
            for ctx in active
            if ctx.process is not None and ctx.process.returncode is None
        ]
        for proc in procs:
            proc.terminate()
        # Human waits (C5) split by wait kind (Issue #225): a turn whose only
        # in-flight jobs are declared human-step waits has no process and is
        # designed to survive a restart (templates.md §8.3 startup-recovery
        # exception). Such turns are left untouched at shutdown — the turn stays
        # running, the job stays waiting_human, and after the restart the human
        # can still submit (the engine's no-waiter resume path). Every other
        # turn (a live process or an agent_question wait) is stopped and lands
        # the interrupted state, not a user cancel (Issue #231): the engine
        # stops advancing through the same cancel flag, but shutdown_requested
        # makes the terminal write incomplete + server_restarted, so a restart
        # leaves identical data whether the process died gracefully or was
        # killed, and the startup auto-continue picks every interrupted session
        # up (a cancelled turn reads as a user decision and is never continued)
        preserved: set[str] = set()
        for turn_id in {ctx.turn_id for ctx in active if ctx.orchestration is not None}:
            if await self._is_pure_declared_wait(turn_id):
                preserved.add(turn_id)
        interrupted: set[str] = set()
        for ctx in active:
            if ctx.orchestration is not None and ctx.turn_id not in preserved:
                ctx.orchestration.user_cancel_requested = True
                ctx.orchestration.shutdown_requested = True
                interrupted.add(ctx.turn_id)
                self._engine.abandon_human_waiters(ctx.turn_id)
            elif ctx.orchestration is None and not ctx.stop_requested:
                # Issue #242: a simple turn has no orchestration handle to carry
                # the shutdown flag — mark the context, so its finalize overrides
                # the baton's cancelled exit report with the interrupted state.
                # A turn the user is already cancelling keeps its user cancel.
                ctx.shutdown_requested = True
        try:
            async with asyncio.timeout(timeout):
                await asyncio.gather(*(proc.wait() for proc in procs))
        except TimeoutError:
            logger.warning(
                "shutdown timed out after %.0fs, hard-killing remaining baton processes", timeout
            )
            for proc in procs:
                if proc.returncode is None:
                    proc.kill()
        # Reconciliation task close-out (proc.wait returns immediately after the kill, the tasks finish quickly).
        # asyncio.wait with a cap instead of a cancellable gather: on timeout the unfinished tasks are not
        # cancelled (their finalize writes still land, or the next startup recovery marks the turns incomplete),
        # and the warning can still name them. Preserved declared-wait turns are excluded: their branch
        # tasks stay parked on the human wait on purpose and would always hit the cap
        pairs = [
            (ctx, ctx.task)
            for ctx in active
            if ctx.task is not None and not ctx.task.done() and ctx.turn_id not in preserved
        ]
        if pairs:
            done, _pending = await asyncio.wait(
                [task for _, task in pairs], timeout=self._reconcile_task_timeout
            )
            # Consume the results the way gather(return_exceptions=True) did before (no "never retrieved" noise)
            for task in done:
                if not task.cancelled():
                    task.exception()
            unfinished = sorted({ctx.turn_id for ctx, task in pairs if not task.done()})
            if unfinished:
                logger.warning(
                    "shutdown: reconciliation tasks did not finish within %.0fs, unfinished turns: %s",
                    self._reconcile_task_timeout,
                    ", ".join(unfinished),
                )
        # Uniform interrupted-state bookkeeping (Issue #231): jobs of the
        # shutdown-interrupted turns that the process-exit reconciliation landed
        # as incomplete carry no error code — give them server_restarted so the
        # shutdown path leaves exactly the data a hard kill + recovery would
        # (scoped to this shutdown's turn ids, never touching history rows)
        if interrupted:
            await self._store.mark_interrupted_jobs_error_code(
                sorted(interrupted), error_code="server_restarted"
            )

    # ---- queries ----

    def active_turn(self, session_id: str) -> ActiveTurn | None:
        """The session's in-flight context (None when absent; with multiple in flight any one is returned — the placeholder or some branch context, only for "is the session occupied" style judgments)."""
        contexts = self._active.get(session_id)
        return next(iter(contexts)) if contexts else None

    def active_contexts(self, session_id: str) -> list[ActiveTurn]:
        """All in-flight contexts of the session (T3 multiple in flight)."""
        return list(self._active.get(session_id) or ())

    @property
    def active_count(self) -> int:
        """The total number of in-flight contexts (accumulated across sessions)."""
        return sum(len(contexts) for contexts in self._active.values())

    @property
    def active_turn_count(self) -> int:
        """The number of in-flight turns (distinct turn ids; an orchestration turn counts once no matter how many branch contexts it holds — the stopping banner uses it)."""
        return len({ctx.turn_id for contexts in self._active.values() for ctx in contexts})

    @staticmethod
    def nonterminal_statuses() -> tuple[str, ...]:
        return NONTERMINAL_STATUSES
