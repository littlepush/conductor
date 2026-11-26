"""Runner module."""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import time
from dataclasses import replace

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.protocol.prompt import prompt_text
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.toolmap import clean_targets
from baton.providers.acp.toolmap import resolve as resolve_tool_action
from baton.providers.base import Binding, TurnContext
from baton.providers.exec_mode.parsers import KIND_ERROR, KIND_TEXT, KIND_TOOL, build_parser
from baton.providers.process_io import drain_stderr_lines
from baton.turn import _preexec_set_pdeathsig

_PROMPT_PLACEHOLDER = "{prompt}"
_STDERR_TAIL_LINES = 8


class ExecProvider:
    """Exec Provider."""

    def __init__(self, entry: ProviderEntry) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode

    async def start(self) -> None:
        """Start."""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)
        if self._entry.prompt_via not in ("stdin", "argv"):
            raise StartupCheckError(
                f"prompt_via for provider {self.name} only supports stdin / argv; "
                f"got: {self._entry.prompt_via}"
            )
        if self._entry.parser not in ("plain", "jsonl"):
            raise StartupCheckError(
                f"the parser for provider {self.name} only supports plain / jsonl; got: {self._entry.parser}"
            )
        if self._entry.timeout_seconds <= 0:
            raise StartupCheckError(
                f"timeout_seconds for provider {self.name} must be a positive number"
            )

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> ExecSession:
        """Open session."""
        if agent:
            raise StartupCheckError(
                f"provider {self.name} runs in exec mode (it has no agent concept), so --agent is not supported: {agent}"
            )
        session = ExecSession(
            entry=self._entry,
            workdir=workdir,
            baton_instance=new_baton_instance(),
        )
        if thought_level:
            session.thought_level_apply_error = (
                "thought_level_apply_failed: exec mode has no ACP session, "
                f"so the reasoning level cannot be set: {thought_level}"
            )
        if model:
            session.model_apply_error = f"model_apply_failed: exec mode has no ACP session, so the model cannot be set: {model}"
        return session

    async def stop(self) -> None:
        """Stop."""


class ExecSession:
    """Exec Session."""

    def __init__(self, entry: ProviderEntry, workdir: str, baton_instance: str) -> None:
        self._entry = entry
        self._workdir = workdir
        self._baton_instance = baton_instance
        self._proc: asyncio.subprocess.Process | None = None
        self._cancel_requested = False
        self._turn_seq = itertools.count(1)
        self._tool_seq = itertools.count(1)

        self.agent_session_id = ""
        self.resumed = "new"

        self.thought_level_apply_error: str | None = None

        self.model_apply_error: str | None = None

    @property
    def baton_instance(self) -> str:
        """Baton instance."""
        return self._baton_instance

    @property
    def fidelity(self) -> str:
        """Fidelity."""
        from baton.catalog import fidelity_of

        return fidelity_of(self._entry)

    def capability_summary(self) -> str:
        """Capability summary."""
        return f"prompt_via={self._entry.prompt_via}, parser={self._entry.parser}"

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """Prompt."""
        parser = build_parser(self._entry.parser)
        message_id = f"exec_{next(self._turn_seq):06d}"
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": _prompt_summary(blocks), "block_count": len(blocks)},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
        )

        started = time.monotonic()
        argv = self._render_argv(blocks)
        self._proc = await asyncio.create_subprocess_exec(
            self._entry.command,
            *argv,
            cwd=self._workdir,
            stdin=asyncio.subprocess.PIPE if self._entry.prompt_via == "stdin" else None,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            preexec_fn=_preexec_set_pdeathsig,
        )
        if self._entry.prompt_via == "stdin" and self._proc.stdin is not None:
            self._proc.stdin.write(prompt_text(blocks).encode("utf-8"))
            await self._proc.stdin.drain()
            self._proc.stdin.close()

        stderr_tail: list[str] = []
        stderr_task = asyncio.create_task(drain_stderr_lines(self._proc.stderr, stderr_tail))
        queue: asyncio.Queue = asyncio.Queue()
        stdout_task = asyncio.create_task(self._read_stdout(queue, parser))

        deadline = started + self._entry.timeout_seconds
        loop = asyncio.get_running_loop()
        proc = self._proc
        pending_wait = asyncio.create_task(proc.wait())
        timed_out = False
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0:
                timed_out = True
                break
            get_task = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait(
                {get_task, pending_wait},
                timeout=remaining,
                return_when=asyncio.FIRST_COMPLETED,
            )
            if get_task not in done:
                get_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await get_task
                if pending_wait in done:
                    while True:
                        item = await queue.get()
                        if item is None:
                            break
                        for event in self._item_events(item, turn, message_id):
                            yield event
                    break

                timed_out = True
                self._kill()
                break
            item = get_task.result()
            if item is None:
                break  # stdout EOF
            for event in self._item_events(item, turn, message_id):
                yield event
        pending_wait.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pending_wait
        await asyncio.gather(stdout_task, stderr_task, return_exceptions=True)

        rc = proc.returncode
        if rc is None:
            await proc.wait()
            rc = proc.returncode
        duration_ms = int((time.monotonic() - started) * 1000)
        stop_reason = self._map_exit_code(rc, timed_out)
        if stop_reason == "error":
            tail = " | ".join(stderr_tail[-_STDERR_TAIL_LINES:]) or "(empty)"
            yield self._error_event(
                turn,
                code="exec_exit_nonzero",
                message=f"the exec process exited non-zero (rc={rc}); stderr tail: {tail}",
            )
        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason,
                "usage": None,
                "duration_ms": duration_ms,
                "open_tool_calls": [],
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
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
    ) -> bool:
        """Resolve human request."""
        return False

    async def close(self) -> None:
        """Close."""
        self._kill()

    def kill_child(self) -> None:
        """Kill child."""
        self._kill()

    def _render_argv(self, blocks: list[dict]) -> list[str]:
        """Render argv."""
        if self._entry.prompt_via != "argv":
            return list(self._entry.args)
        prompt = prompt_text(blocks)
        rendered = [arg.replace(_PROMPT_PLACEHOLDER, prompt) for arg in self._entry.args]
        if not any(_PROMPT_PLACEHOLDER in arg for arg in self._entry.args):
            rendered.append(prompt)
        return rendered

    async def _read_stdout(self, queue: asyncio.Queue, parser) -> None:
        """Read stdout."""
        proc = self._proc
        assert proc is not None and proc.stdout is not None
        try:
            while True:
                raw = await proc.stdout.readline()
                if not raw:
                    break
                for item in parser.feed(raw.decode("utf-8", errors="replace")):
                    queue.put_nowait(item)
        except asyncio.CancelledError:
            raise
        finally:
            queue.put_nowait(None)

    def _kill(self) -> None:
        proc = self._proc
        if proc is not None and proc.returncode is None:
            proc.kill()

    def _map_exit_code(self, rc: int | None, timed_out: bool) -> str:
        """Map exit code."""
        if timed_out or self._cancel_requested:
            return "cancelled"
        if rc == 0:
            return "end_turn"
        return "error"

    def _item_events(self, item, turn: TurnContext, message_id: str) -> list[BatonEvent]:
        """Item events."""
        if item.kind == KIND_TEXT:
            return [
                make_event(
                    EVENT_MESSAGE_CHUNK,
                    {
                        "message_id": message_id,
                        "role": "assistant",
                        "block_index": 0,
                        "content": {"type": "text", "text": str(item.payload)},
                        "synthetic_message_id": True,
                    },
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        if item.kind == KIND_TOOL:
            payload = item.payload if isinstance(item.payload, dict) else {}
            name = str(payload.get("name") or payload.get("title") or "")
            raw_input = payload.get("rawInput")
            action, targets = resolve_tool_action(name, raw_input, None, self._workdir)
            targets = clean_targets(targets, self._workdir)
            return [
                make_event(
                    EVENT_TOOL_CALL,
                    {
                        "tool_call_id": f"exec_{next(self._tool_seq):06d}",
                        "title": str(payload.get("title") or name),
                        "name": name or None,
                        "kind": None,
                        "action": action,
                        "targets": targets,
                        "status": str(payload.get("status") or "completed"),
                        "background": None,
                        "content": None,
                        "locations": None,
                        "raw": {"rawInput": raw_input, "rawOutput": payload.get("rawOutput")},
                    },
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        if item.kind == KIND_ERROR:
            return [
                make_event(
                    EVENT_ERROR,
                    {"code": "exec_reported", "message": str(item.payload), "recoverable": False},
                    ctx_session_id=turn.session_id,
                    provider=self._entry.name,
                    baton_instance=self._baton_instance,
                )
            ]
        return []

    def _error_event(self, turn: TurnContext, code: str, message: str) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": False},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
        )


def _prompt_summary(blocks: list[dict]) -> str:
    """Prompt summary."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:50]
    return ""
