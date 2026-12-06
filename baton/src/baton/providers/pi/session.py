"""Pi provider and native RPC session."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from dataclasses import replace
from pathlib import Path
from typing import Any

from baton.catalog import (
    ProviderEntry,
    StartupCheckError,
    fidelity_of,
    provider_binary_error,
    resolve_provider_binary,
)
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_NOTICE,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext
from baton.providers.human_request import (
    DECISION_CLOSED,
    HumanRequest,
    HumanRequestDecision,
    decline_answer_decision,
)
from baton.providers.no_response import NoResponsePolicy, NoResponseTimeout, NoResponseWatch
from baton.providers.pi.events import PiEventTranslator
from baton.providers.pi.human_request import (
    decision_text,
    direct_response,
    is_dialog,
    normalize_dialog,
)
from baton.providers.pi.prompt import command_inventory, render_prompt
from baton.providers.pi.rpc import PiProtocolError, PiRpcConnection, PiRpcError

logger = logging.getLogger("baton.pi.session")

SESSION_RESUME_PHASE = "session/resume"
_SUMMARY_MAX = 50
_ACTIVE_RUN_EVENTS = frozenset(
    {
        "agent_start",
        "agent_end",
        "message_start",
        "message_update",
        "message_end",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
        "auto_retry_start",
        "auto_retry_end",
        "summarization_retry_scheduled",
        "summarization_retry_attempt_start",
        "summarization_retry_finished",
        "compaction_start",
        "compaction_end",
        "agent_settled",
    }
)
_OWNED_OPTIONS = frozenset(
    {
        "--mode",
        "--session",
        "--session-id",
        "--resume",
        "--continue",
        "--fork",
        "--no-session",
        "--session-dir",
    }
)


class PiAgentInfo:
    """Pi agent identity and adapter capabilities."""

    agent_name = "pi"

    def __init__(self, version: str | None) -> None:
        self.agent_version = version

    def capability_summary(self) -> str:
        """Describe the capabilities represented by existing Baton events."""
        return (
            "native RPC, exact-file resume, model and thinking selection, "
            "streamed text and reasoning, tools, extension dialogs; no input images, "
            "terminal-only extension UI, or subagent attribution"
        )


class PiProvider:
    """Provider that owns one Pi RPC child for each Baton session."""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._no_response = no_response
        self.name = entry.name
        self.mode = entry.mode
        self.current_phase: str | None = None
        self._version: str | None = None

    async def start(self) -> None:
        """Resolve and inspect the installed launcher."""
        _validate_args(self._entry.args)
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise StartupCheckError(provider_binary_error(self._entry, resolution))
        self._entry = replace(self._entry, command=resolution.path)
        self._version = await _read_version(resolution.path)

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> PiSession:
        """Open a new session or the exact bound Pi session file."""
        if agent:
            raise StartupCheckError(
                'agent is not supported here: provider "pi" has no agent selection; '
                "clear the step's agent field"
            )
        resume_path = binding.agent_session_id if binding else None
        if resume_path:
            _validate_resume_file(resume_path, workdir)
        args = list(self._entry.args)
        if resume_path:
            args.extend(("--session", resume_path))
        rpc: PiRpcConnection
        transport = AgentTransport(
            command=self._entry.command,
            args=args,
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = PiRpcConnection(transport)
        await rpc.start()
        session = PiSession(
            provider=self,
            entry=self._entry,
            rpc=rpc,
            workdir=workdir,
            version=self._version,
            thought_level=thought_level,
            model=model,
            human_request_wait=human_request_wait,
            no_response=self._no_response,
        )
        try:
            await session.establish(binding)
        except BaseException:
            await session.close()
            raise
        return session

    async def stop(self) -> None:
        """Stop provider-wide resources."""


class PiSession:
    """One persistent Pi process and exact session-file binding."""

    def __init__(
        self,
        *,
        provider: PiProvider,
        entry: ProviderEntry,
        rpc: PiRpcConnection,
        workdir: str,
        version: str | None,
        thought_level: str | None,
        model: str | None,
        human_request_wait: bool,
        no_response: NoResponsePolicy | None,
    ) -> None:
        from baton.providers.human_request import HumanRequestGate

        self._provider = provider
        self._entry = entry
        self._rpc = rpc
        self._workdir = os.path.realpath(workdir)
        self._model = model
        self._thought_level = thought_level
        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None
        self._human_gate = HumanRequestGate(waiting=human_request_wait)
        self._baton_instance = new_baton_instance()
        self._agent_info = PiAgentInfo(version)
        self._closed = False
        self._turn_active = False
        self._cancel_requested = asyncio.Event()
        self._settled = asyncio.Event()
        self._dialog_tasks: set[asyncio.Task[None]] = set()
        self._native_dialog_ids: set[str] = set()
        self._dialog_deadlines: dict[str, float] = {}
        self._closed_requests: asyncio.Queue[HumanRequest] = asyncio.Queue()
        self._dialog_failures: asyncio.Queue[Exception] = asyncio.Queue()
        self._continuations: asyncio.Queue[str] = asyncio.Queue()
        self._continuation_active = False
        self._continuation_reasks = 0
        self._continuation_question: tuple[str, str, str, tuple[str, ...]] | None = None
        self._commands: list[dict] = []
        self._state: dict[str, Any] = {}
        self._last_title: str | None = None
        self.current_phase: str | None = None
        self.agent_session_id = ""
        self.resumed = "new"
        self.thought_level_apply_error: str | None = None
        self.model_apply_error: str | None = None

    @property
    def fidelity(self) -> str:
        """Provider fidelity."""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> PiAgentInfo:
        """Native agent identity."""
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        """Process-local Baton identity."""
        return self._baton_instance

    def capability_line(self) -> str:
        """Return selected native settings for diagnostic output."""
        model = self._state.get("model")
        model_id = ""
        if isinstance(model, dict):
            model_id = f"{model.get('provider', '')}/{model.get('id', '')}".strip("/")
        level = self._state.get("thinkingLevel")
        return ", ".join(
            value
            for value in (
                f"model={model_id}" if model_id else "",
                f"thinking={level}" if level else "",
            )
            if value
        )

    async def establish(self, binding: Binding | None) -> None:
        """Confirm session identity, settings, and live command inventory."""
        resume = bool(binding and binding.agent_session_id)
        self.current_phase = SESSION_RESUME_PHASE if resume else "session/start"
        self._provider.current_phase = self.current_phase
        try:
            state = await self._rpc.request("get_state")
            self._validate_state(state, binding)
            self._state = state
            self.resumed = "resume" if resume else "new"
            if self._model:
                await self._apply_model(self._model)
            if self._thought_level:
                await self._apply_thought_level(self._thought_level)
            command_data = await self._rpc.request("get_commands")
            commands = command_data.get("commands")
            self._commands = (
                [item for item in commands if isinstance(item, dict)]
                if isinstance(commands, list)
                else []
            )
        except (PiRpcError, ConnectionError) as exc:
            command = exc.command if isinstance(exc, PiRpcError) else "RPC"
            message = exc.message if isinstance(exc, PiRpcError) else str(exc)
            raise StartupCheckError(
                f"Pi session setup command {command} failed: {_sanitize_native_error(message)}"
            ) from exc
        finally:
            self.current_phase = None
            self._provider.current_phase = None

    def _validate_state(self, state: dict, binding: Binding | None) -> None:
        session_id = state.get("sessionId")
        session_file = state.get("sessionFile")
        if not isinstance(session_id, str) or not session_id:
            raise StartupCheckError("Pi session setup returned no session id")
        if not isinstance(session_file, str) or not os.path.isabs(session_file):
            raise StartupCheckError("Pi session setup returned no absolute session file path")
        expected = binding.agent_session_id if binding else None
        if expected and os.path.realpath(session_file) != os.path.realpath(expected):
            raise StartupCheckError(
                "Pi opened a different session file from the stored binding; the existing binding was preserved"
            )
        if state.get("isStreaming") is True or state.get("isCompacting") is True:
            raise StartupCheckError("Pi session is already busy and cannot accept this turn")
        pending = state.get("pendingMessageCount", 0)
        if isinstance(pending, int) and pending:
            raise StartupCheckError("Pi session has queued messages and cannot accept this turn")
        self.agent_session_id = os.path.abspath(session_file)
        title = state.get("sessionName")
        self._last_title = title if isinstance(title, str) and title else None

    async def _apply_model(self, value: str) -> None:
        provider_id, separator, model_id = value.partition("/")
        if not separator or not provider_id or not model_id:
            self.model_apply_error = (
                f"model_apply_failed: Pi model must use provider/id, got {value}"
            )
            return
        try:
            selected = await self._rpc.request("set_model", provider=provider_id, modelId=model_id)
        except PiRpcError as exc:
            self.model_apply_error = (
                f"model_apply_failed: model {value} was rejected "
                f"({_sanitize_native_error(exc.message)})"
            )
            return
        if selected.get("provider") != provider_id or selected.get("id") != model_id:
            self.model_apply_error = (
                f"model_apply_failed: Pi selected a different model instead of {value}"
            )
            return
        self._state["model"] = selected

    async def _apply_thought_level(self, value: str) -> None:
        try:
            levels_data = await self._rpc.request("get_available_thinking_levels")
            levels = levels_data.get("levels")
            if not isinstance(levels, list) or value not in levels:
                self.thought_level_apply_error = f"thought_level_apply_failed: Pi does not offer the level {value} for the selected model"
                return
            await self._rpc.request("set_thinking_level", level=value)
            state = await self._rpc.request("get_state")
        except PiRpcError as exc:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {value} was rejected "
                f"({_sanitize_native_error(exc.message)})"
            )
            return
        if state.get("thinkingLevel") != value:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: Pi did not apply the requested level {value}"
            )
            return
        self._state = state

    def initial_title(self) -> dict[str, str] | None:
        """Return the native session title discovered during setup."""
        if not self._last_title:
            return None
        return {"title": self._last_title, "source": "custom"}

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """Resolve one pending Pi dialog through the shared gate."""
        if isinstance(request_id, str):
            deadline = self._dialog_deadlines.get(request_id)
            if deadline is not None and time.monotonic() >= deadline:
                closed = self._human_gate.close_self_resolved(request_id)
                if closed is not None:
                    self._closed_requests.put_nowait(closed)
                return False
        resolved = self._human_gate.resolve(request_id, action, choice, text, answers)
        if resolved and self._no_response_watch is not None:
            self._no_response_watch.note_activity()
            if self._human_gate.pending_questions():
                self._no_response_watch.suspend()
        return resolved

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """Run one external Baton turn, including native retries and continuations."""
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
        )
        translator = PiEventTranslator(
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )
        self._human_gate.bind_session(turn.session_id)
        self._continuation_active = False
        self._continuation_reasks = 0
        self._continuation_question = None
        skills, native_commands = command_inventory(self._commands)
        content, warnings = render_prompt(blocks, skills, native_commands)
        yield make_event(
            EVENT_TURN_STARTED,
            {"prompt_summary": content[:_SUMMARY_MAX], "block_count": len(blocks)},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )
        for warning in warnings:
            yield self._notice(turn, "warning", "Pi skill", warning)

        started = time.monotonic()
        failure: Exception | None = None
        stop_reason = "end_turn"
        self._turn_active = True
        try:
            while True:
                cycle: dict[str, Any] = {}
                async for event in self._run_cycle(turn, content, translator, normalizer, cycle):
                    yield event
                while not self._closed_requests.empty():
                    yield self._human_request_closed_event(self._closed_requests.get_nowait(), turn)
                failure = cycle.get("failure")
                if failure is not None:
                    break
                if self._cancel_requested.is_set() or (
                    cycle.get("aborted") is True and self._continuations.empty()
                ):
                    stop_reason = "cancelled"
                    break
                if self._continuations.empty():
                    self._continuation_active = False
                    self._continuation_question = None
                    stop_reason = "error" if translator.terminal_error else "end_turn"
                    break
                content = self._continuations.get_nowait()
                self._continuation_active = True
                self._continuation_reasks = 0
                normalizer.end_turn()
                for event in normalizer.synthetic_user_chunk(content, turn):
                    yield event
        finally:
            self._turn_active = False
            self._continuation_active = False
            self._continuation_reasks = 0
            self._continuation_question = None
            await self._close_pending_dialogs()
            self._human_gate.release_all()

        if failure is not None:
            if isinstance(failure, NoResponseTimeout):
                code = "agent_no_response"
                recoverable = False
            elif isinstance(failure, PiProtocolError):
                code = "agent_error"
                recoverable = False
            elif isinstance(failure, ConnectionError):
                code = "agent_connection_lost"
                recoverable = True
            else:
                code = "agent_error"
                recoverable = False
            yield self._error(turn, code, str(failure), recoverable)
            stop_reason = "error"
        elif translator.terminal_error and stop_reason == "error":
            yield self._error(
                turn,
                "agent_error",
                _sanitize_native_error(translator.terminal_error),
                False,
            )

        if stop_reason == "cancelled":
            for tool_call_id in normalizer.open_tool_calls():
                for event in normalizer.handle_update(
                    {
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": tool_call_id,
                        "status": "cancelled",
                    },
                    turn,
                ):
                    yield event

        normalizer.end_turn()
        yield make_event(
            EVENT_TURN_FINISHED,
            {
                "stop_reason": stop_reason,
                "usage": translator.usage.build(),
                "duration_ms": int((time.monotonic() - started) * 1000),
                "open_tool_calls": normalizer.open_tool_calls(),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    async def _run_cycle(
        self,
        turn: TurnContext,
        content: str,
        translator: PiEventTranslator,
        normalizer: Normalizer,
        outcome: dict[str, Any],
    ):
        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        self._settled.clear()
        prompt_task = asyncio.create_task(self._rpc.request("prompt", message=content))
        disposition: str | None = None
        observed_active_run = False
        handled_idle = False
        failure: Exception | None = None
        aborted = False
        while failure is None:
            expired = watch.expired()
            if expired is not None:
                failure = NoResponseTimeout(expired)
                await self._abort_native()
                break
            if not self._dialog_failures.empty():
                failure = self._dialog_failures.get_nowait()
                await self._abort_native()
                break
            notice = self._human_gate.take_notice()
            if notice is not None:
                watch.suspend()
                yield self._human_request_event(notice, turn)
                continue
            if not self._closed_requests.empty():
                request = self._closed_requests.get_nowait()
                yield self._human_request_closed_event(request, turn)
                continue
            if prompt_task.done() and disposition is None:
                try:
                    response = prompt_task.result()
                    disposition = response.get("disposition")
                except (PiRpcError, PiProtocolError, ConnectionError) as exc:
                    failure = exc
                    break
                if disposition == "queued":
                    await self._abort_native()
                    failure = PiProtocolError(
                        "Pi queued a prompt even though Baton opened an idle session"
                    )
                    break
                if self._settled.is_set():
                    break
                if disposition == "handled":
                    state = await self._rpc.request("get_state")
                    if (
                        not state.get("isStreaming")
                        and not state.get("isCompacting")
                        and not state.get("pendingMessageCount")
                        and not observed_active_run
                    ):
                        handled_idle = True
                        await asyncio.sleep(0)
                        if self._rpc.events.empty():
                            break
            if handled_idle and self._rpc.events.empty():
                break
            try:
                record = await asyncio.wait_for(self._rpc.events.get(), timeout=0.05)
            except TimeoutError:
                if self._cancel_requested.is_set() and self._settled.is_set():
                    aborted = True
                    break
                continue
            kind = record.get("type")
            if kind in _ACTIVE_RUN_EVENTS:
                observed_active_run = True
                handled_idle = False
            if kind in ("_baton_eof", "_baton_protocol_error"):
                cause = self._rpc.failure
                failure = (
                    cause
                    if isinstance(cause, Exception)
                    else ConnectionError("the Pi connection closed during the turn")
                )
                break
            if kind == "extension_ui_request":
                for event in self._handle_ui_record(record, turn, normalizer):
                    yield event
                continue
            if kind == "agent_settled":
                aborted = record.get("aborted") is True
                self._settled.set()
                await self._close_pending_dialogs()
                if disposition is not None:
                    break
                continue
            if kind in _ACTIVITY_EVENTS:
                watch.note_activity()
                if self._human_gate.pending_questions():
                    watch.suspend()
            for event in translator.handle(record, turn, normalizer):
                yield event
        if not prompt_task.done():
            prompt_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await prompt_task
        outcome["failure"] = failure
        outcome["aborted"] = aborted

    def _handle_ui_record(
        self, record: dict, turn: TurnContext, normalizer: Normalizer
    ) -> list[BatonEvent]:
        method = record.get("method")
        if is_dialog(record):
            native_id = record.get("id")
            if not isinstance(native_id, str) or not native_id:
                self._dialog_failures.put_nowait(
                    PiProtocolError("Pi dialog request has no nonempty id")
                )
                return []
            if native_id in self._native_dialog_ids:
                return []
            self._native_dialog_ids.add(native_id)
            try:
                request = normalize_dialog(record, self._human_gate.next_request_id())
            except ValueError as exc:
                task = asyncio.create_task(self._reject_malformed_dialog(native_id, exc))
            else:
                question = _dialog_question(str(method), request)
                if (
                    self._continuation_active
                    and question == self._continuation_question
                    and self._continuation_reasks < 2
                ):
                    self._continuation_reasks += 1
                    task = asyncio.create_task(
                        self._rpc.send_extension_response(native_id, cancelled=True)
                    )
                    self._dialog_tasks.add(task)
                    task.add_done_callback(
                        lambda completed, dialog_id=native_id: self._dialog_done(
                            dialog_id, completed
                        )
                    )
                    return []
                deadline = _dialog_deadline(record)
                if deadline is not None:
                    self._dialog_deadlines[request.request_id] = deadline
                task = asyncio.create_task(self._wait_dialog(record, request, deadline))
            self._dialog_tasks.add(task)
            task.add_done_callback(
                lambda completed, dialog_id=native_id: self._dialog_done(dialog_id, completed)
            )
            return []
        if method == "notify":
            severity = str(record.get("notifyType") or "info")
            if severity not in ("info", "warning", "error"):
                severity = "info"
            return [
                self._notice(
                    turn,
                    severity,
                    "Pi extension",
                    str(record.get("message") or ""),
                )
            ]
        if method in ("setStatus", "setWidget"):
            value = record.get("statusText") if method == "setStatus" else record.get("widgetLines")
            if value:
                return [self._notice(turn, "info", "Pi extension status", str(value)[:1000])]
            return []
        if method == "set_editor_text":
            return [
                self._notice(
                    turn,
                    "info",
                    "Unsupported Pi extension UI",
                    "an extension tried to edit the terminal input field, which Baton cannot display",
                )
            ]
        if method == "setTitle":
            return []
        native_id = record.get("id")
        if isinstance(native_id, str) and native_id:
            task = asyncio.create_task(self._rpc.send_extension_response(native_id, cancelled=True))
            self._dialog_tasks.add(task)
            task.add_done_callback(self._dialog_tasks.discard)
        return [
            self._notice(
                turn,
                "warning",
                "Unsupported Pi extension UI",
                f"the extension UI method {method} is not supported",
            )
        ]

    def _dialog_done(self, native_id: str, task: asyncio.Task[None]) -> None:
        """Release task and native-id ownership after a dialog handler ends."""
        self._dialog_tasks.discard(task)
        self._native_dialog_ids.discard(native_id)
        if not task.cancelled() and (error := task.exception()) is not None:
            self._dialog_failures.put_nowait(error)

    async def _reject_malformed_dialog(self, native_id: str, error: Exception) -> None:
        with contextlib.suppress(ConnectionError):
            await self._rpc.send_extension_response(native_id, cancelled=True)
        await self._dialog_failures.put(PiProtocolError(str(error)))

    async def _wait_dialog(
        self, record: dict, request: HumanRequest, deadline: float | None
    ) -> None:
        native_id = str(record["id"])
        future = self._human_gate.register(request)
        if not self._human_gate.waiting:
            await asyncio.sleep(0)
            with contextlib.suppress(ConnectionError):
                await self._rpc.send_extension_response(native_id, cancelled=True)
            self._dialog_deadlines.pop(request.request_id, None)
            self._cancel_requested.set()
            await self._abort_native()
            return
        try:
            if deadline is None:
                decision: HumanRequestDecision = await future
            else:
                try:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError
                    decision = await asyncio.wait_for(asyncio.shield(future), timeout=remaining)
                except TimeoutError:
                    closed = self._human_gate.close_self_resolved(request.request_id)
                    if closed is not None:
                        await self._closed_requests.put(closed)
                    elif future.done() and not future.cancelled():
                        resolved = future.result()
                        if resolved.action != DECISION_CLOSED:
                            await self._closed_requests.put(request)
                    return
        except asyncio.CancelledError:
            raise
        finally:
            self._human_gate.unregister(request.request_id)
            self._dialog_deadlines.pop(request.request_id, None)
        if deadline is not None and time.monotonic() >= deadline:
            if decision.action != DECISION_CLOSED:
                await self._closed_requests.put(request)
            return
        if decision.action in ("terminate", DECISION_CLOSED):
            if decision.action == "terminate":
                with contextlib.suppress(ConnectionError):
                    await self._rpc.send_extension_response(native_id, cancelled=True)
                self._cancel_requested.set()
                await self._abort_native()
            return
        if decision.action == "decline":
            decision = decline_answer_decision(request)
        response = direct_response(str(record.get("method")), decision)
        if response is not None:
            if "value" in response and request.options and response["value"] not in request.options:
                await self._dialog_failures.put(
                    ValueError("the chosen option is not one of the Pi dialog options")
                )
                return
            await self._rpc.send_extension_response(native_id, **response)
            return
        text = decision_text(decision)
        if not text:
            await self._dialog_failures.put(ValueError("the Pi dialog answer is empty"))
            return
        self._continuation_question = _dialog_question(str(record.get("method")), request)
        await self._rpc.send_extension_response(native_id, cancelled=True)
        await self._continuations.put(text)
        await self._abort_native()

    async def _close_pending_dialogs(self) -> None:
        for request in self._human_gate.close_all_self_resolved():
            await self._closed_requests.put(request)
        for native_id in list(self._native_dialog_ids):
            with contextlib.suppress(ConnectionError):
                await self._rpc.send_extension_response(native_id, cancelled=True)
            self._native_dialog_ids.discard(native_id)

    async def _abort_native(self) -> None:
        with contextlib.suppress(PiRpcError, ConnectionError, PiProtocolError, TimeoutError):
            await asyncio.wait_for(self._rpc.request("clear_queue"), timeout=5)
        with contextlib.suppress(PiRpcError, ConnectionError, PiProtocolError, TimeoutError):
            await asyncio.wait_for(self._rpc.request("abort"), timeout=5)

    async def cancel(self) -> None:
        """Cancel queued work, dialogs, and the active native run."""
        if self._closed:
            return
        self._cancel_requested.set()
        await self._close_pending_dialogs()
        await self._abort_native()

    def kill_child(self) -> None:
        """Kill the native child synchronously."""
        self._rpc.kill_child()

    async def close(self) -> None:
        """Close dialogs, stop owned tasks, and reap the Pi child."""
        if self._closed:
            return
        self._closed = True
        await self._close_pending_dialogs()
        for task in list(self._dialog_tasks):
            task.cancel()
        if self._dialog_tasks:
            await asyncio.gather(*self._dialog_tasks, return_exceptions=True)
        self._human_gate.release_all()
        await self._rpc.close()

    def _human_request_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        return make_event(
            EVENT_HUMAN_REQUEST,
            request.to_payload(),
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    def _human_request_closed_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        return make_event(
            EVENT_HUMAN_REQUEST_CLOSED,
            {"request_id": request.request_id, "reason": "agent_self_resolved"},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    def _notice(self, turn: TurnContext, severity: str, title: str, description: str) -> BatonEvent:
        return make_event(
            EVENT_NOTICE,
            {"severity": severity, "title": title, "description": description},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    def _error(self, turn: TurnContext, code: str, message: str, recoverable: bool) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )


_ACTIVITY_EVENTS = frozenset(
    {
        "agent_start",
        "agent_end",
        "agent_settled",
        "turn_start",
        "turn_end",
        "message_start",
        "message_update",
        "message_end",
        "tool_execution_start",
        "tool_execution_update",
        "tool_execution_end",
        "compaction_start",
        "compaction_end",
        "auto_retry_start",
        "auto_retry_end",
        "summarization_retry_scheduled",
        "summarization_retry_attempt_start",
        "summarization_retry_finished",
    }
)


def _dialog_deadline(record: dict) -> float | None:
    """Compute a native dialog expiry from the time its record is received."""
    timeout = record.get("timeout")
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0:
        return None
    return time.monotonic() + float(timeout) / 1000


def _dialog_question(method: str, request: HumanRequest) -> tuple[str, str, str, tuple[str, ...]]:
    """Return the fields that identify a repeated Pi dialog question."""
    return method, request.title, request.description, request.options


def _validate_args(args: list[str]) -> None:
    canonical_mode = False
    index = 0
    while index < len(args):
        value = args[index]
        option = value.split("=", 1)[0]
        if option not in _OWNED_OPTIONS:
            index += 1
            continue
        if option == "--mode" and not canonical_mode:
            if value == "--mode=rpc":
                canonical_mode = True
                index += 1
                continue
            if value == "--mode" and index + 1 < len(args) and args[index + 1] == "rpc":
                canonical_mode = True
                index += 2
                continue
        raise StartupCheckError(
            f"Pi option {option} is managed by Baton and cannot be set in extra_args"
        )
    if not canonical_mode:
        raise StartupCheckError("Pi provider arguments must select --mode rpc")


def _validate_resume_file(session_file: str, workdir: str) -> None:
    path = Path(session_file)
    if not path.is_absolute():
        raise StartupCheckError("the stored Pi session path is not absolute")
    if not path.is_file():
        raise StartupCheckError(
            f"the stored Pi session file is unavailable: {path}; the existing binding was preserved"
        )
    try:
        with path.open("r", encoding="utf-8") as handle:
            header = json.loads(handle.readline())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise StartupCheckError(
            f"the stored Pi session file cannot be read: {path}; the existing binding was preserved"
        ) from exc
    header_cwd = header.get("cwd") if isinstance(header, dict) else None
    if not isinstance(header_cwd, str) or os.path.realpath(header_cwd) != os.path.realpath(workdir):
        raise StartupCheckError(
            "the stored Pi session belongs to a different working directory; the existing binding was preserved"
        )


async def _read_version(command: str) -> str | None:
    process: asyncio.subprocess.Process | None = None
    try:
        process = await asyncio.create_subprocess_exec(
            command,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout, _ = await asyncio.wait_for(process.communicate(), timeout=5)
    except TimeoutError:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        return None
    except OSError:
        return None
    if process.returncode != 0:
        return None
    version = stdout.decode("utf-8", errors="replace").strip()
    return version or None


_URL_PATTERN = re.compile(r"https?://\S+", re.IGNORECASE)


def _sanitize_native_error(message: str) -> str:
    """Remove endpoint URLs and bound native diagnostic length."""
    return _URL_PATTERN.sub("[redacted URL]", message).replace("\n", " ")[:1000]
