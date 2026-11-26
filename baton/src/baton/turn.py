"""Turn module."""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import os
from collections.abc import AsyncIterator, Callable
from enum import Enum
from typing import Any

from baton.events import (
    EVENT_ERROR,
    EVENT_TURN_FINISHED,
    BatonEvent,
    make_event,
)
from baton.providers.base import TurnContext
from baton.upstream.buffer import BufferOverflow
from baton.upstream.ws import WsChannel

PARENT_POLL_INTERVAL = 1.0
_PR_SET_PDEATHSIG = 1
_SIGTERM = 15
_SIGKILL = 9


class TurnState(Enum):
    """Turn State."""

    INIT = "init"
    ATTACHED = "attached"
    ESTABLISHED = "established"
    WAIT_PROMPT = "wait_prompt"
    RUNNING = "running"
    FINISHED = "finished"
    FAILED = "failed"


class TurnRunner:
    """Turn Runner."""

    def __init__(
        self,
        channel: WsChannel,
        ctx: TurnContext,
        baton_instance: str,
    ) -> None:
        self._channel = channel
        self._ctx = ctx
        self._baton_instance = baton_instance
        self.state = TurnState.INIT
        self._command_queue: asyncio.Queue = asyncio.Queue()
        self._valid_prompt_received = False
        self._cancel_event = asyncio.Event()

        self._session: Any = None
        channel.on_command = self.handle_command

    def handle_command(self, cmd: dict) -> None:
        """Handle command."""
        name = cmd.get("cmd")
        if name == "cancel_turn":
            self._cancel_event.set()
            return
        if name == "prompt":
            if self._valid_prompt_received or self.state in (
                TurnState.RUNNING,
                TurnState.FINISHED,
                TurnState.FAILED,
            ):
                self._fire_error(
                    "duplicate_prompt",
                    "prompt already received for this turn",
                    recoverable=False,
                    cmd_id=cmd.get("cmd_id"),
                )
                return
            self._command_queue.put_nowait(cmd)
            return
        if name == "human_request_resolve":
            self._handle_human_request_resolve(cmd)
            return
        self._fire_error(
            "unknown_command",
            f"unknown command: {name}",
            recoverable=False,
            cmd_id=cmd.get("cmd_id"),
        )

    async def attach(self) -> dict:
        """Attach."""
        if self.state is not TurnState.INIT:
            raise RuntimeError(
                f"attach can only be called in the INIT state (current {self.state})"
            )
        ack = await self._channel.connect_and_attach()
        self.state = TurnState.ATTACHED
        return ack

    async def establish(self, events: AsyncIterator[BatonEvent]) -> None:
        """Establish."""
        if self.state is not TurnState.ATTACHED:
            raise RuntimeError(
                f"establish can only be called in the ATTACHED state (current {self.state})"
            )
        async for event in events:
            await self.send_event(event)
        self.state = TurnState.ESTABLISHED

    async def wait_prompt(self) -> tuple[str | None, list[dict]]:
        """Receive accepted prompt blocks after checking command identity and shape.

        The producer owns prompt resource validation. This receiver checks the
        session, command state, and required frame fields without another block allowlist.
        """
        if self.state is not TurnState.ESTABLISHED:
            raise RuntimeError(
                f"wait_prompt can only be called in the ESTABLISHED state (current {self.state})"
            )
        self.state = TurnState.WAIT_PROMPT
        while True:
            cmd = await self._command_queue.get()
            cmd_id = cmd.get("cmd_id")
            if cmd.get("session_id") != self._ctx.session_id:
                self._send_error_nowait(
                    "session_mismatch", "session does not match the connection", cmd_id
                )
                continue
            blocks = cmd.get("prompt")
            if not isinstance(blocks, list) or not blocks:
                self._send_error_nowait(
                    "bad_params", "prompt is missing or is not a list of blocks", cmd_id
                )
                continue
            self._valid_prompt_received = True

            while not self._command_queue.empty():
                extra = self._command_queue.get_nowait()
                self._fire_error(
                    "duplicate_prompt",
                    "prompt already received for this turn",
                    recoverable=False,
                    cmd_id=extra.get("cmd_id"),
                )
            return cmd_id if isinstance(cmd_id, str) else None, blocks

    async def run_turn(self, session, blocks: list[dict], output_mode: str = "stream") -> str:
        """Run turn."""
        if self.state is not TurnState.WAIT_PROMPT:
            raise RuntimeError(
                f"run_turn can only be called in the WAIT_PROMPT state (current {self.state})"
            )
        self.state = TurnState.RUNNING
        self._session = session
        stop_reason: str | None = None

        async def watcher() -> None:
            """Watcher."""
            await self._cancel_event.wait()
            with contextlib.suppress(Exception):
                await session.cancel()

        watcher_task = asyncio.create_task(watcher())
        try:
            stream = session.prompt(self._ctx, blocks)
            if output_mode == "message":
                from baton.output_mode import apply_output_mode

                stream = apply_output_mode(stream)
            async for event in stream:
                await self.send_event(event)
                if event.event == EVENT_TURN_FINISHED:
                    stop_reason = str(event.data.get("stop_reason"))
        finally:
            watcher_task.cancel()

        if stop_reason is None:
            await self.send_event(self._synthetic_finished())
            stop_reason = "error"

        self.state = TurnState.FAILED if stop_reason == "error" else TurnState.FINISHED
        return stop_reason

    async def send_event(self, event: BatonEvent) -> None:
        """Send event."""
        await self._channel.send_event_frame(event.to_dict())

    def _handle_human_request_resolve(self, cmd: dict) -> None:
        """Handle human request resolve."""
        cmd_id = cmd.get("cmd_id")
        if cmd.get("session_id") != self._ctx.session_id:
            self._fire_error(
                "session_mismatch",
                "session does not match the connection",
                recoverable=False,
                cmd_id=cmd_id,
            )
            return
        session = self._session
        if session is None:
            self._fire_error(
                "bad_params",
                "no running session for this turn, the human request decision cannot run",
                recoverable=False,
                cmd_id=cmd_id,
            )
            return
        resolved = session.resolve_human_request(
            cmd.get("request_id"),
            cmd.get("action"),
            cmd.get("choice"),
            cmd.get("text"),
            cmd.get("answers"),
        )
        if not resolved:
            self._fire_error(
                "bad_params",
                f"the human request decision found no matching suspended request: "
                f"request_id={cmd.get('request_id')}",
                recoverable=True,
                cmd_id=cmd_id,
            )

    def request_cancel(self) -> None:
        """Request cancel."""
        self._cancel_event.set()

    async def wait_cancel(self) -> None:
        """Await a cancel request (the SIGTERM handler or the cancel_turn command).

        The pre-run guard in app.py races this against session establishment
        (Issue #229): without the race, a cancel that arrives while the
        provider is still being set up is only observed inside run_turn,
        which is never reached — the process waits forever.
        """
        await self._cancel_event.wait()

    async def abort_cancelled(self) -> None:
        """Best-effort report of a cancel that arrived before run_turn (Issue #229).

        The run_turn path emits turn_finished(cancelled) through the event
        stream; before run_turn there is no stream running, so the same frame
        is synthesized over the raw channel (unbuffered, best effort). The
        server reconciles exit 0 + stop_reason=cancelled into the cancelled
        terminal state, keeping the graceful SIGTERM path over all phases.
        """
        await self._send_raw_turn_finished("cancelled")

    async def abort_startup_timeout(self, timeout_seconds: float) -> None:
        """Best-effort report of a pre-run timeout: error + synthetic turn_finished (Issue #229).

        Raw (unbuffered) sends — the process exits right after with code 4;
        the server carries the stdout line into the error message and
        reconciles the turn to the error terminal state.
        """
        error = make_event(
            EVENT_ERROR,
            {
                "code": "startup_timeout",
                "message": (
                    "the agent did not complete session establishment within "
                    f"{timeout_seconds:.0f}s"
                ),
                "recoverable": False,
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(error.to_dict())
        await self._send_raw_turn_finished("error")

    async def _send_raw_turn_finished(self, stop_reason: str) -> None:
        event = make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason,
                "usage": None,
                "duration_ms": None,
                "open_tool_calls": [],
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(event.to_dict())

    async def abort_overflow(self) -> None:
        """Abort overflow."""
        error = make_event(
            EVENT_ERROR,
            {
                "code": "buffer_overflow",
                "message": "event buffer over the limit, giving up this turn",
                "recoverable": False,
            },
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )
        with contextlib.suppress(Exception):
            await self._channel.send_raw(error.to_dict())
        with contextlib.suppress(Exception):
            await self._channel.send_raw(self._synthetic_finished().to_dict())

    async def finish(self) -> None:
        """Finish."""
        await self._channel.close()

    def _synthetic_finished(self) -> BatonEvent:
        return make_event(
            EVENT_TURN_FINISHED,
            {"stop_reason": "error", "usage": None, "duration_ms": None, "open_tool_calls": []},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
        )

    def _send_error_nowait(self, code: str, message: str, cmd_id: object) -> None:
        """Send error nowait."""
        event = make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": code == "bad_params"},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
            cmd_id=cmd_id if isinstance(cmd_id, str) else None,
        )
        self._schedule_send(event)

    def _fire_error(self, code: str, message: str, recoverable: bool, cmd_id: object) -> None:
        event = make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=self._ctx.session_id,
            provider=self._ctx.provider,
            baton_instance=self._baton_instance,
            cmd_id=cmd_id if isinstance(cmd_id, str) else None,
        )
        self._schedule_send(event)

    def _schedule_send(self, event: BatonEvent) -> None:
        async def _send() -> None:
            with contextlib.suppress(BufferOverflow, ConnectionError):
                await self.send_event(event)

        asyncio.get_running_loop().create_task(_send())


def set_pdeathsig(sig: int = _SIGTERM) -> bool:
    """Set pdeathsig."""
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.prctl(_PR_SET_PDEATHSIG, sig, 0, 0, 0) == 0
    except Exception:
        return False


async def watch_parent_die(
    on_death: Callable[[], None],
    *,
    interval: float = PARENT_POLL_INTERVAL,
    initial_ppid: int | None = None,
    get_ppid: Callable[[], int] = os.getppid,
) -> None:
    """Watch parent die."""
    baseline = initial_ppid if initial_ppid is not None else get_ppid()
    while True:
        await asyncio.sleep(interval)
        if get_ppid() != baseline:
            on_death()
            return


def _preexec_set_pdeathsig(sig: int = _SIGKILL) -> None:
    """Preexec set pdeathsig."""
    try:
        libc = ctypes.CDLL(None)
        libc.prctl(_PR_SET_PDEATHSIG, sig, 0, 0, 0)
    except Exception:
        pass
