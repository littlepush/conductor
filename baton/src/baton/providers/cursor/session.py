"""Session module."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from dataclasses import replace
from typing import TYPE_CHECKING

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    fidelity_of,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.protocol.prompt import prompt_text
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.session import new_baton_instance
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.cursor.events import (
    TURN_TIMEOUT_SECONDS,
    CursorEventTranslator,
    TurnOutcome,
)
from baton.providers.no_response import NoResponsePolicy, NoResponseWatch
from baton.providers.process_io import drain_stderr_lines
from baton.turn import _preexec_set_pdeathsig

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = logging.getLogger("baton.cursor.session")


_SUMMARY_MAX = 50


_KNOWN_MODES = ("agent", "plan", "ask")

_STOP_ERROR = "error"


class CursorAgentInfo:
    """Cursor Agent Info."""

    agent_name = "cursor"
    agent_version: str | None = None

    def capability_summary(self) -> str:
        """Capability summary."""
        return "stream-json events, resume, mode(agent/plan/ask), model, per-turn usage"


class CursorProvider:
    """Cursor Provider."""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode

        self._no_response = no_response

    async def start(self) -> None:
        """Start."""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> CursorSession:
        """Open session."""
        if agent is not None and agent not in _KNOWN_MODES:
            known = "/".join(_KNOWN_MODES)
            raise StartupCheckError(
                f"agent is not accepted: {agent} is not in the list of agents available "
                f'in provider "{self.name}" ({known})'
            )
        session = CursorSession(
            entry=self._entry,
            workdir=workdir,
            baton_instance=new_baton_instance(),
            resume_session_id=binding.agent_session_id if binding is not None else None,
            mode=agent,
            model=model,
            no_response=self._no_response,
        )
        if thought_level:
            session.thought_level_apply_error = (
                "thought_level_apply_failed: the provider declares no thought_level option "
                "(the level is encoded in the model id's bracket arguments), "
                f"so the level cannot be set: {thought_level}"
            )
        return session

    async def stop(self) -> None:
        """Stop."""


class CursorSession:
    """Cursor Session."""

    def __init__(
        self,
        entry: ProviderEntry,
        workdir: str,
        baton_instance: str,
        resume_session_id: str | None = None,
        mode: str | None = None,
        model: str | None = None,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._workdir = workdir
        self._baton_instance = baton_instance
        self._resume_session_id = resume_session_id
        self._mode = mode
        self._model = model
        self._proc: asyncio.subprocess.Process | None = None
        self._cancel_requested = False

        self.resumed = "resume" if resume_session_id else "new"

        self.agent_session_id = resume_session_id or ""

        self.thought_level_apply_error: str | None = None

        self.model_apply_error: str | None = None

        self._no_response = no_response
        self._agent_info = CursorAgentInfo()

    @property
    def fidelity(self) -> str:
        """Fidelity."""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> CursorAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    async def prompt(self, turn: TurnContext, blocks: list[dict]) -> AsyncIterator[BatonEvent]:
        """Prompt."""
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
            workdir=self._workdir,
        )
        content = prompt_text(blocks)
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": content[:_SUMMARY_MAX], "block_count": len(blocks)},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )

        argv = list(self._entry.args)
        if self._resume_session_id:
            argv.extend(["--resume", self._resume_session_id])
        if self._mode and self._mode != "agent":
            argv.extend(["--mode", self._mode])
        if self._model:
            argv.extend(["--model", self._model])
        self._proc = await asyncio.create_subprocess_exec(
            self._entry.command,
            *argv,
            cwd=self._workdir,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_preexec_set_pdeathsig,
        )
        assert self._proc.stdin is not None
        self._proc.stdin.write(content.encode("utf-8"))
        await self._proc.stdin.drain()
        self._proc.stdin.close()

        stderr_tail: list[str] = []
        stderr_task = asyncio.create_task(drain_stderr_lines(self._proc.stderr, stderr_tail))
        queue: asyncio.Queue = asyncio.Queue()
        stdout_task = asyncio.create_task(self._read_stdout(queue))
        proc = self._proc
        pending_wait = asyncio.create_task(proc.wait())

        translator = CursorEventTranslator()
        started = time.monotonic()
        deadline = started + TURN_TIMEOUT_SECONDS
        terminal: TurnOutcome | None = None
        failure: str | None = None
        timed_out = False

        watch = NoResponseWatch(self._no_response)
        no_response_reason: str | None = None
        try:
            while True:
                expired = watch.expired()
                if expired is not None:
                    timed_out = True
                    no_response_reason = expired
                    self._kill()
                    break
                get_task = asyncio.create_task(queue.get())

                wait_timeout = max(0.05, deadline - time.monotonic())
                until_expiry = watch.seconds_until_expiry()
                if until_expiry is not None:
                    wait_timeout = max(0.05, min(wait_timeout, until_expiry))
                done, _ = await asyncio.wait(
                    {get_task, pending_wait},
                    timeout=wait_timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                if get_task not in done:
                    get_task.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await get_task
                    if pending_wait in done:
                        while True:
                            item = queue.get_nowait()
                            if item is None:
                                break
                            for event in self._feed(translator, normalizer, item, turn):
                                yield event
                        if terminal is None and translator.last_outcome is not None:
                            terminal = translator.last_outcome
                        break

                    expired = watch.expired()
                    if expired is not None:
                        timed_out = True
                        no_response_reason = expired
                        self._kill()
                        break

                    timed_out = True
                    self._kill()
                    break
                item = get_task.result()
                if item is None:
                    break
                watch.note_activity()
                for event in self._feed(translator, normalizer, item, turn):
                    yield event
                if terminal is None and translator.last_outcome is not None:
                    terminal = translator.last_outcome
        finally:
            pending_wait.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pending_wait
            await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        rc = proc.returncode
        if rc is None:
            await proc.wait()
            rc = proc.returncode
        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if terminal is None and failure is None and not timed_out and not self._cancel_requested:
            failure = "the agent output stream ended early; no result event was received"

        stop_reason: str | None = None
        if terminal is not None:
            stop_reason = terminal.stop_reason or _STOP_ERROR
            if terminal.failed:
                yield self._error_event(
                    turn,
                    code="agent_turn_failed",
                    message=terminal.error_message or "cursor turn failed",
                )
        if no_response_reason is not None:
            stop_reason = "error"
            yield self._error_event(
                turn,
                code="agent_no_response",
                message=no_response_reason,
            )
        elif timed_out:
            stop_reason = "error"
            yield self._error_event(
                turn,
                code="agent_timeout",
                message=(
                    f"the turn did not finish within {TURN_TIMEOUT_SECONDS:.0f}s; "
                    "the process was terminated"
                ),
            )
        elif self._cancel_requested:
            stop_reason = "cancelled"
        elif failure is not None:
            stop_reason = _STOP_ERROR
            tail = " | ".join(stderr_tail[-8:]) or "(empty)"
            yield self._error_event(
                turn,
                code="agent_connection_lost",
                message=f"{failure} (rc={rc}; stderr tail: {tail})",
            )

        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason or _STOP_ERROR,
                "usage": build_turn_usage(terminal.usage if terminal is not None else None, None),
                "duration_ms": duration_ms,
                "open_tool_calls": normalizer.open_tool_calls(),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )

    async def cancel(self) -> None:
        """Cancel."""
        self._cancel_requested = True
        self._kill()

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """Resolve human request."""
        return False

    async def close(self) -> None:
        """Close."""
        self._kill()

    def kill_child(self) -> None:
        """Kill child."""
        self._kill()

    def _feed(
        self,
        translator: CursorEventTranslator,
        normalizer: Normalizer,
        event: dict,
        turn: TurnContext,
    ) -> list[BatonEvent]:
        """Feed."""
        events: list[BatonEvent] = []
        session_id = event.get("session_id")
        if self.agent_session_id != session_id and isinstance(session_id, str) and session_id:
            self.agent_session_id = session_id
        outcome = translator.handle(event)
        if outcome.message_closed:
            normalizer.end_turn()
        for update in outcome.updates:
            events.extend(normalizer.handle_update(update, turn))
        return events

    async def _read_stdout(self, queue: asyncio.Queue) -> None:
        """Read stdout."""
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                try:
                    queue.put_nowait(json.loads(raw))
                except ValueError:
                    logger.warning("skipping a malformed cursor stdout line: %s", raw[:200])
        except asyncio.CancelledError:
            raise
        finally:
            queue.put_nowait(None)

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()

    def _error_event(self, turn: TurnContext, code: str, message: str) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": False},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id or None,
        )
