"""Session module."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
from dataclasses import replace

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
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.auth import (
    PROVIDER_AUTH_FAILED,
    managed_provider_error_code,
    managed_provider_error_message,
    managed_token_auth_enabled,
    provider_auth_rejected_data,
)
from baton.providers.base import Binding, TurnContext
from baton.providers.codex.events import CodexEventTranslator, TurnOutcome
from baton.providers.codex.patch import CodexPatch
from baton.providers.human_request import (
    DECISION_CLOSED,
    DECLINE_TEXT,
    HumanRequest,
    HumanRequestDecision,
    HumanRequestGate,
    HumanRequestTerminated,
    decline_answer_decision,
    decline_codex_permission,
    decline_codex_user_input,
    normalize_codex_async_questions,
    normalize_codex_permission,
    normalize_codex_user_input,
    translate_codex_permission_answer,
    translate_codex_user_input_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)
from baton.usage import (
    TOKEN_KEYS,
    USAGE_ERROR_MISSING,
    USAGE_STATUS_COMPLETE,
    USAGE_STATUS_PARTIAL,
    USAGE_STATUS_UNAVAILABLE,
    build_usage_v2,
    with_usage_metadata,
)

logger = logging.getLogger("baton.codex.session")


_SUMMARY_MAX = 50


_FORCE_BLOCKING_QUESTION_ARGS: tuple[str, ...] = (
    "-c",
    "features.default_mode_request_user_input=true",
)

_MANAGED_AUTH_MODE_ENV = "CONDUCTOR_MANAGED_AUTH_MODE"
_MANAGED_PROVIDER_ENV = "CONDUCTOR_MANAGED_PROVIDER"
_MANAGED_BASE_URL_ENV = "CONDUCTOR_MANAGED_BASE_URL"
_MANAGED_MODEL_ENV = "CONDUCTOR_MANAGED_MODEL"
_MANAGED_PROTOCOL_ENV = "CONDUCTOR_MANAGED_PROTOCOL"


def managed_codex_args(environment: dict[str, str] | None = None) -> list[str]:
    """Build explicit Codex overrides for one managed token session."""

    values = environment if environment is not None else os.environ
    if (
        values.get(_MANAGED_AUTH_MODE_ENV) != "token"
        or values.get(_MANAGED_PROVIDER_ENV) != "codex"
    ):
        return []
    base_url = values.get(_MANAGED_BASE_URL_ENV, "")
    model = values.get(_MANAGED_MODEL_ENV, "")
    if not base_url or not model or values.get(_MANAGED_PROTOCOL_ENV) != "openai_responses":
        raise StartupCheckError("managed Codex endpoint configuration is incomplete")
    overrides = (
        ("model_provider", "enterprise"),
        ("model", model),
        ("model_providers.enterprise.name", "Enterprise"),
        ("model_providers.enterprise.base_url", base_url),
        ("model_providers.enterprise.wire_api", "responses"),
        ("model_providers.enterprise.env_key", "CONDUCTOR_LLM_API_KEY"),
    )
    result: list[str] = []
    for key, value in overrides:
        result.extend(("-c", f"{key}={json.dumps(value, ensure_ascii=False)}"))
    result.extend(("-c", "model_providers.enterprise.requires_openai_auth=false"))
    return result


_USER_AGENT_VERSION = re.compile(r"/(\d+\.\d+\.\d+\S*)")


SESSION_RESUME_PHASE = "session/resume"
RESUME_PHASE_STDOUT_MARKER = f"phase: {SESSION_RESUME_PHASE}"


def _native_model_id(model: str) -> str:
    """Native model id."""
    _, sep, model_id = model.rpartition("/")
    return model_id if sep else model


class CodexAgentInfo:
    """Codex Agent Info."""

    agent_name = "codex"

    def __init__(self, agent_version: str | None = None) -> None:
        self.agent_version = agent_version

    def capability_summary(self) -> str:
        """Capability summary."""
        return "stream events, resume(threadId), model, effort, tokenUsage, human requests"


class CodexProvider:
    """Codex Provider."""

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
    ) -> CodexSession:
        """Open session."""
        if agent:
            raise StartupCheckError(
                'agent is not supported here: provider "codex" has no agent selection '
                "(its execution shape is fixed by the unattended preset); clear the "
                "step's agent field or use a provider that supports agents"
            )
        command = self._entry.command
        transport = AgentTransport(
            command=command,
            args=[
                *_FORCE_BLOCKING_QUESTION_ARGS,
                *managed_codex_args(),
                *self._entry.args,
            ],
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            server_request_handler=lambda method, params: _serve_codex_request(rpc, method, params),
        )
        await rpc.start()
        session = CodexSession(
            entry=self._entry,
            rpc=rpc,
            workdir=workdir,
            thought_level=thought_level,
            model=model,
            human_request_wait=human_request_wait,
            no_response=self._no_response,
        )
        try:
            await session._establish(binding)
        except BaseException:
            await session.close()
            raise
        return session

    async def stop(self) -> None:
        """Stop."""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """On notification."""
    session: CodexSession | None = getattr(rpc, "_baton_session", None)
    if session is not None:
        session.feed_notification(method, params)
    else:
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_codex_request(rpc: RpcConnection, method: str, params: dict):
    """Serve codex request."""
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        raise LookupError(method)
    return session.handle_server_request(method, params)


class CodexSession:
    """Codex Session."""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        workdir: str,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._workdir = workdir

        self._thought_level = thought_level
        self._model = model

        self.current_phase: str | None = None
        self._queue: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"

        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None

        self._thread_info: dict = {}

        self._codex_turn_id: str | None = None

        self._human_gate = HumanRequestGate(waiting=human_request_wait)

        self._turn_active = False

        self._holding_async = False
        self._hold_cancel = asyncio.Event()

        self.thought_level_apply_error: str | None = None
        self.model_apply_error: str | None = None
        self.sandbox_apply_error: str | None = None
        self._agent_info = CodexAgentInfo()
        rpc._baton_session = self

    def feed_notification(self, method: str, params: dict) -> None:
        """Feed notification."""
        self._queue.put_nowait((method, params))

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """Handle server request."""
        if method == "item/tool/requestUserInput":
            request = normalize_codex_user_input(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_codex_user_input_answer,
                decline_codex_user_input,
                turn_active=self._turn_active,
            )
        if method in ("item/commandExecution/requestApproval", "item/fileChange/requestApproval"):
            request = normalize_codex_permission(method, params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_codex_permission_answer,
                decline_codex_permission,
                turn_active=self._turn_active,
            )

        raise HumanRequestTerminated()

    def resolve_human_request(
        self,
        request_id: object,
        action: object,
        choice: object,
        text: object,
        answers: object = None,
    ) -> bool:
        """Resolve human request."""
        resolved = self._human_gate.resolve(request_id, action, choice, text, answers)
        if resolved and self._no_response_watch is not None:
            self._no_response_watch.note_activity()
        return resolved

    async def _establish(self, binding: Binding | None) -> None:
        """Establish."""

        self.current_phase = "initialize"
        logger.info("establish: sending initialize")
        result = await self._rpc.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "baton",
                    "title": "baton",
                    "version": self._baton_version(),
                }
            },
        )
        await self._rpc.notify("initialized", {})

        user_agent = str(result.get("userAgent") or "")
        match = _USER_AGENT_VERSION.search(user_agent)
        self._agent_info = CodexAgentInfo(match.group(1) if match else None)
        logger.info(
            "establish: initialize done (codex version: %s)", self._agent_info.agent_version
        )

        thread_result: dict = {}
        if binding is None or not binding.agent_session_id:
            self.current_phase = "session/start"
            logger.info("establish: sending thread/start (new conversation)")
            thread_result = await self._rpc.request(
                "thread/start",
                {
                    "cwd": self._workdir,
                    "approvalPolicy": "never",
                    "sandbox": "danger-full-access",
                },
            )
            self.resumed = "new"
        else:
            self.agent_session_id = binding.agent_session_id
            self.current_phase = SESSION_RESUME_PHASE
            logger.info("establish: sending thread/resume (threadId=%s)", binding.agent_session_id)
            thread_result = await self._rpc.request(
                "thread/resume", {"threadId": binding.agent_session_id}
            )
            self.resumed = "resume"

        self.current_phase = None
        logger.info("establish: thread ready (id=%s)", self.agent_session_id)
        thread = thread_result.get("thread") if isinstance(thread_result, dict) else None
        if isinstance(thread, dict):
            self.agent_session_id = str(thread.get("id") or self.agent_session_id)
            self._thread_info = {
                key: thread.get(key)
                for key in ("model", "modelProvider", "reasoningEffort")
                if thread.get(key) is not None
            }
        if not self.agent_session_id:
            raise ConnectionError(
                "codex session setup failed: the thread/start response has no thread id"
            )

    def _baton_version(self) -> str:
        """Baton version."""
        from baton import __version__

        return __version__

    @property
    def fidelity(self) -> str:
        """Fidelity."""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> CodexAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    def capability_line(self) -> str:
        """Capability line."""
        parts = [f"{key}={value}" for key, value in self._thread_info.items()]
        return ", ".join(parts)

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """Prompt."""
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            patch=CodexPatch(),
        )
        self._human_gate.bind_session(turn.session_id)
        content, dropped = _input_from_blocks(blocks)
        for block_type in dropped:
            self._rpc.transport.stderr_tail.append(
                f"[baton:dropped-block] codex does not support {block_type} blocks yet; skipped"
            )

        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": content[:_SUMMARY_MAX],
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        translator = CodexEventTranslator(
            thread_id=self.agent_session_id,
            resumed=self.resumed == "resume",
        )
        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        merged_usage: dict | None = None
        self._turn_active = True
        try:
            while True:
                round_outcome: dict = {}
                async for event in self._run_round(
                    translator, normalizer, turn, content, round_outcome
                ):
                    yield event
                merged_usage = _merge_round_usage(merged_usage, round_outcome.get("usage"))
                failure = round_outcome.get("failure")
                if failure is not None:
                    break
                async_items = round_outcome.get("async_questions") or []
                if not async_items:
                    stop_reason = round_outcome.get("stop_reason")
                    failed_message = round_outcome.get("failed_message")
                    if failed_message:
                        auth_rejected = bool(round_outcome.get("auth_rejected"))
                        yield self._error_event(
                            turn,
                            code=(PROVIDER_AUTH_FAILED if auth_rejected else "agent_turn_failed"),
                            message=(
                                "the provider rejected the managed API token"
                                if auth_rejected
                                else failed_message
                            ),
                            recoverable=False,
                        )
                    break

                request = normalize_codex_async_questions(
                    async_items, self._human_gate.next_request_id()
                )
                self._holding_async = True
                self._hold_cancel.clear()
                future = self._human_gate.register(request)

                notice = self._human_gate.take_notice()
                if notice is not None:
                    yield self._human_request_event(notice, turn)
                decision: HumanRequestDecision | None = None
                cancelled = False
                try:
                    wait_task = asyncio.ensure_future(future)
                    while True:
                        done, _ = await asyncio.wait({wait_task}, timeout=0.2)
                        if done:
                            decision = wait_task.result()
                            break
                        if self._hold_cancel.is_set():
                            wait_task.cancel()
                            cancelled = True
                            break
                        if self._rpc.closed:
                            wait_task.cancel()
                            failure = ConnectionError(
                                "the connection dropped while waiting for the human decision"
                            )
                            break
                finally:
                    self._human_gate.unregister(request.request_id)
                    self._holding_async = False
                if failure is not None or cancelled:
                    if cancelled:
                        stop_reason = "cancelled"
                    break
                if decision is None or decision.action in ("terminate", DECISION_CLOSED):
                    stop_reason = "cancelled"
                    break
                if decision.action == "decline":
                    decision = decline_answer_decision(request)
                if decision.action != "answer":
                    stop_reason = "cancelled"
                    break
                text = _continuation_text(request, decision)

                normalizer.end_turn()
                for event in normalizer.synthetic_user_chunk(text, turn):
                    yield event
                content = text
        finally:
            self._turn_active = False

            self._human_gate.release_all()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if failure is not None:
            recoverable = isinstance(failure, ConnectionError)

            if isinstance(failure, NoResponseTimeout):
                code = "agent_no_response"
            elif recoverable:
                code = "agent_connection_lost"
            else:
                code = managed_provider_error_code(failure, "agent_error")
            if code == PROVIDER_AUTH_FAILED:
                recoverable = False
            yield self._error_event(
                turn,
                code=code,
                message=managed_provider_error_message(failure),
                recoverable=recoverable,
            )
            stop_reason = "error"

        if merged_usage is None:
            merged_usage = build_usage_v2(
                None,
                status=USAGE_STATUS_UNAVAILABLE,
                error=USAGE_ERROR_MISSING,
            )
        data = {
            "stop_reason": stop_reason or "error",
            "usage": with_usage_metadata(merged_usage, normalizer.last_usage_update()),
            "duration_ms": duration_ms,
            "open_tool_calls": normalizer.open_tool_calls(),
        }
        yield make_event(
            EVENT_TURN_FINISHED,
            data,
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    async def _run_round(
        self,
        translator: CodexEventTranslator,
        normalizer: Normalizer,
        turn: TurnContext,
        content: str,
        outcome: dict,
    ):
        """Run round."""
        failure: Exception | None = None
        terminal: TurnOutcome | None = None
        async_items: list[dict] = []
        interrupt_sent = False
        self._codex_turn_id = None

        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch

        params = await self._turn_start_params(content)
        try:
            result = await self._rpc.request("turn/start", params)
        except RpcError as exc:
            try:
                result, degraded = await self._retry_turn_start(params, exc)
                self._record_degradations(degraded)
            except RpcError as retry_error:
                failure = retry_error
                result = {}
        except ConnectionError as conn_error:
            failure = conn_error
            result = {}
        turn_obj = result.get("turn") if isinstance(result, dict) else None
        turn_id = turn_obj.get("id") if isinstance(turn_obj, dict) else None
        self._codex_turn_id = turn_id if isinstance(turn_id, str) and turn_id else None

        while failure is None:
            expired = watch.expired()
            if expired is not None:
                failure = NoResponseTimeout(expired)
                break

            notice = self._human_gate.take_notice()
            if notice is not None:
                watch.note_activity()
                watch.suspend()
                yield self._human_request_event(notice, turn)
                continue

            if self._queue.empty():
                if terminal is not None:
                    break
                if self._rpc.closed:
                    failure = ConnectionError(
                        "the agent connection closed before the turn terminal event arrived"
                    )
                    break
                try:
                    frame = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
            else:
                frame = self._queue.get_nowait()
            watch.note_activity()
            method, frame_params = frame
            translated = translator.handle(method, frame_params)
            for update in translated.updates:
                for event in normalizer.handle_update(update, turn):
                    yield event

            if translated.async_questions:
                if self._human_gate.pending_questions():
                    logger.warning(
                        "an async question item arrived while a blocking question is "
                        "already pending; ignoring it (item=%s)",
                        translated.async_questions[0].get("item_id"),
                    )
                else:
                    async_items.extend(translated.async_questions)
                    if terminal is None and not interrupt_sent:
                        interrupt_sent = True
                        await self._interrupt_round()

            if translated.completed_item_ids:
                closed_batch = self._close_self_resolved_questions(translated.completed_item_ids)
                if closed_batch:
                    yield self._human_request_closed_event(closed_batch[0], turn)
            if translated.turn is not None and translated.turn.done:
                terminal = translated.turn

        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        outcome["stop_reason"] = terminal.stop_reason if terminal else None
        outcome["usage"] = terminal.usage if terminal else None
        outcome["failed_message"] = (
            terminal.error_message if terminal is not None and terminal.failed else None
        )
        outcome["auth_rejected"] = bool(
            terminal is not None
            and terminal.failed
            and managed_token_auth_enabled()
            and provider_auth_rejected_data(terminal.error_data)
        )
        outcome["failure"] = failure
        outcome["async_questions"] = async_items

    async def _interrupt_round(self) -> None:
        """Interrupt round."""
        if not self._codex_turn_id:
            return
        try:
            await self._rpc.request(
                "turn/interrupt",
                {"threadId": self.agent_session_id, "turnId": self._codex_turn_id},
            )
        except (RpcError, ConnectionError):
            logger.warning(
                "the async-question turn/interrupt was not accepted (the turn may already be finished)"
            )

    async def _turn_start_params(self, content: str) -> dict:
        """Turn start params."""
        params: dict = {
            "threadId": self.agent_session_id,
            "input": [{"type": "text", "text": content}],
            "sandboxPolicy": {"type": "dangerFullAccess"},
        }
        if self._model:
            params["model"] = _native_model_id(self._model)
        if self._thought_level:
            params["effort"] = self._thought_level
        return params

    async def _retry_turn_start(
        self, failed_params: dict, first_error: RpcError
    ) -> tuple[dict, dict[str, Exception]]:
        """Retry turn start."""
        degraded: dict[str, Exception] = {}
        last_error = first_error
        for key in ("effort", "model", "sandboxPolicy"):
            if key not in failed_params:
                continue
            params = {k: v for k, v in failed_params.items() if k != key}
            try:
                result = await self._rpc.request("turn/start", params)
            except RpcError as exc:
                last_error = exc
                continue
            degraded[key] = last_error
            return result, degraded
        raise last_error

    def _record_degradations(self, degraded: dict[str, Exception]) -> None:
        """Record degradations."""
        if "effort" in degraded:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {self._thought_level} was not "
                f"accepted ({degraded['effort']}) (not applied)"
            )
        if "model" in degraded:
            self.model_apply_error = (
                f"model_apply_failed: model {self._model} was rejected ({degraded['model']})"
            )
        if "sandboxPolicy" in degraded:
            self.sandbox_apply_error = (
                "sandbox_apply_failed: the sandbox policy (danger-full-access) was "
                f"rejected ({degraded['sandboxPolicy']}) (not applied for this turn - "
                "falling back to the sandbox set when the thread was created; new "
                "threads are equally unrestricted)"
            )

    async def cancel(self) -> None:
        """Cancel."""
        if self._closed:
            return
        if self._holding_async:
            self._hold_cancel.set()
            return
        if not self._codex_turn_id:
            await self.close()
            return
        try:
            await self._rpc.request(
                "turn/interrupt",
                {"threadId": self.agent_session_id, "turnId": self._codex_turn_id},
            )
        except (RpcError, ConnectionError):
            await self.close()

    def kill_child(self) -> None:
        """Kill child."""
        self._rpc.transport.kill_child()

    async def close(self) -> None:
        """Close."""
        if self._closed:
            return
        self._closed = True
        await self._rpc.close()

    def _human_request_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        """Human request event."""
        return make_event(
            EVENT_HUMAN_REQUEST,
            request.to_payload(),
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            subagent=request.subagent,
        )

    def _close_self_resolved_questions(self, completed_item_ids: list[str]) -> list[HumanRequest]:
        """Close self resolved questions."""
        if not self._human_gate.waiting:
            return []
        pending_ids = set(completed_item_ids)
        for pending in self._human_gate.pending_questions():
            if pending.tool_call_id and pending.tool_call_id in pending_ids:
                return self._human_gate.close_all_self_resolved()
        return []

    def _human_request_closed_event(self, request: HumanRequest, turn: TurnContext) -> BatonEvent:
        """Human request closed event."""
        return make_event(
            EVENT_HUMAN_REQUEST_CLOSED,
            {"request_id": request.request_id, "reason": "agent_self_resolved"},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            subagent=request.subagent,
        )

    def _error_event(
        self, turn: TurnContext, code: str, message: str, recoverable: bool
    ) -> BatonEvent:
        return make_event(
            EVENT_ERROR,
            {"code": code, "message": message, "recoverable": recoverable},
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )


def _merge_round_usage(total: dict | None, add: dict | None) -> dict | None:
    """Merge native Codex rounds without summing schema or status fields."""

    if total is None:
        return dict(add) if add is not None else None
    if add is None:
        return dict(total)

    tokens: dict[str, int] = {}
    for key in TOKEN_KEYS:
        values = [usage.get(key) for usage in (total, add) if isinstance(usage.get(key), int)]
        if values:
            tokens[key] = sum(values)

    statuses = {total.get("usage_status"), add.get("usage_status")}
    error = total.get("usage_error") or add.get("usage_error") or USAGE_ERROR_MISSING
    if statuses == {USAGE_STATUS_COMPLETE}:
        return build_usage_v2(
            tokens,
            status=USAGE_STATUS_COMPLETE,
            error=None,
        )
    if tokens:
        return build_usage_v2(
            tokens,
            status=USAGE_STATUS_PARTIAL,
            error=str(error),
        )
    return build_usage_v2(
        None,
        status=USAGE_STATUS_UNAVAILABLE,
        error=str(error),
    )


def _continuation_text(request: HumanRequest, decision: HumanRequestDecision) -> str:
    """Continuation text."""
    if decision.answers and request.questions:
        lines = []
        for question, answer in zip(request.questions, decision.answers, strict=False):
            lines.append(f"{question.header}: {answer.display()}")
        if lines:
            return "\n".join(lines)
    if decision.choice and decision.text:
        return f"{decision.choice}\n{decision.text}"
    return decision.choice or decision.text or DECLINE_TEXT


def _input_from_blocks(blocks: list[dict]) -> tuple[str, list[str]]:
    """Input from blocks."""
    texts: list[str] = []
    dropped: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", ""))
            if text.strip():
                texts.append(text)
        else:
            dropped.append(str(block.get("type")) if isinstance(block, dict) else "non-dict block")
    return "\n\n".join(texts), dropped
