"""Session module."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
import time
from dataclasses import replace
from urllib.parse import unquote, urlparse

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
    EVENT_NOTICE,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    BatonEvent,
    make_event,
)
from baton.providers import kimi_telemetry
from baton.providers.acp.handshake import (
    AgentInfo,
    choose_recovery,
    extract_agent_info,
    request_initialize,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.patches import AgentCompatibilityPatch, match_patch
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport
from baton.providers.auth import (
    PROVIDER_AUTH_FAILED,
    managed_provider_error_code,
    managed_provider_error_message,
)
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.human_request import (
    ACP_ELICITATION_CREATE,
    ACP_REQUEST_PERMISSION,
    KIND_QUESTION,
    AnswerTranslator,
    DeclineTranslator,
    HumanRequest,
    HumanRequestAnswerInvalid,
    HumanRequestGate,
    HumanRequestTerminated,
    acp_allow_once_outcome,
    acp_free_text_direct,
    acp_multi_answer_content,
    answers_followup_text,
    decline_acp_elicitation,
    decline_acp_permission,
    decline_answer_decision,
    is_acp_mode_switch_permission,
    is_free_text_decision,
    is_opencode_question_permission,
    normalize_acp_elicitation,
    normalize_acp_request,
    translate_acp_answer,
    translate_acp_elicitation_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)

_SUMMARY_MAX = 50


WIRE_FLUSH_GRACE_SECONDS = 0.25

_STOP_ERROR = "error"

_LOG = logging.getLogger(__name__)


class AcpProvider:
    """Acp Provider."""

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self.name = entry.name
        self.mode = entry.mode

        self._decline_mode_switch = decline_mode_switch

        self._no_response = no_response

        self.current_phase: str | None = None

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
    ) -> AcpSession:
        """Open session."""
        transport = AgentTransport(
            command=self._entry.command,
            args=list(self._entry.args),
            cwd=workdir,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            server_request_handler=lambda method, params: _serve_server_request(
                rpc, method, params
            ),
        )
        await rpc.start()
        self.current_phase = "initialize"
        try:
            raw = await request_initialize(rpc)
            probe = extract_agent_info(raw)
        except (RpcError, ConnectionError):
            await rpc.close()
            raise

        patch = match_patch(self._entry.compat_patch, probe.agent_name, probe.agent_version)
        if patch is not None:
            raw = patch.rewrite_initialize_result(raw) or raw
        agent_info = extract_agent_info(raw)

        recovery = choose_recovery(agent_info, binding)
        session = AcpSession(
            entry=self._entry,
            rpc=rpc,
            agent_info=agent_info,
            patch=patch,
            workdir=workdir,
            human_request_wait=human_request_wait,
            decline_mode_switch=self._decline_mode_switch,
            no_response=self._no_response,
        )
        try:
            self.current_phase = "session/load"
            await session._establish(recovery, binding)
            if agent:
                self.current_phase = "agent_mode"
                await session.apply_agent_selection(agent)
            elif self._entry.default_mode:
                self.current_phase = "agent_mode"
                await session.apply_default_mode()
            if thought_level:
                await session.apply_thought_level(thought_level)
            if model:
                await session.apply_model(model)
            self.current_phase = None
        except BaseException:
            await session.close()
            raise
        return session

    async def stop(self) -> None:
        """Stop."""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """On notification."""
    session = getattr(rpc, "_baton_session", None)
    if method == "session/update" and session is not None:
        session.feed_update(params)
    else:
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_server_request(rpc: RpcConnection, method: str, params: dict):
    """Serve server request."""
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        raise LookupError(f"baton does not support {method}")
    return session.handle_server_request(method, params)


def _is_already_in_mode_rejection(exc: RpcError, mode_id: str) -> bool:
    """Whether the agent rejected a mode switch because it is already in that mode.

    kimi answers session/set_mode with -32603 and data={"details": "Already in
    plan mode"} when asked to enter the mode the session already holds; the
    mode persists with the session across processes. The match is deliberately
    narrow: both "already in" and the requested mode id must appear in the
    rendered error text, so any other failure keeps the existing fatal
    handling (Issue #211).
    """
    text = str(exc).lower()
    return "already in" in text and mode_id.lower() in text


def new_baton_instance() -> str:
    """New baton instance."""
    return f"baton@{socket.gethostname()}/{os.urandom(3).hex()}"


class AcpSession:
    """Acp Session."""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        agent_info: AgentInfo,
        patch: AgentCompatibilityPatch | None,
        workdir: str,
        *,
        human_request_wait: bool = True,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._agent_info = agent_info
        self._patch = patch
        self._workdir = workdir
        self._queue: asyncio.Queue = asyncio.Queue()
        self._swallow_replay = False
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"

        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None

        self._decline_mode_switch = decline_mode_switch

        self._pending_notices: list[dict] = []

        self._initial_title: dict | None = None

        self._human_gate = HumanRequestGate(waiting=human_request_wait)

        self._subagent_labels: dict[str, str] = {}

        self._turn_active = False

        self._followup_text: str | None = None
        self._followup_reasks = 0

        self._followup_abort = False

        self._user_cancelled = False

        self.thought_level_apply_error: str | None = None

        self.model_apply_error: str | None = None

        self.default_mode_apply_error: str | None = None
        rpc._baton_session = self

    def feed_update(self, params: dict) -> None:
        """Feed update."""
        update = params.get("update")
        if isinstance(update, dict):
            self._remember_subagent(update)
        if self._swallow_replay:
            return
        self._queue.put_nowait(params)

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """Handle server request."""
        if method == ACP_ELICITATION_CREATE:
            request = normalize_acp_elicitation(params, self._human_gate.next_request_id())
            return await self._await_human_decision(
                replace(request, subagent=self._request_subagent(params)),
                translate_acp_elicitation_answer,
                decline_acp_elicitation,
            )
        if method != ACP_REQUEST_PERMISSION:
            raise LookupError(f"baton does not support {method}")
        if self._decline_mode_switch and is_acp_mode_switch_permission(params):
            return self._auto_decline_mode_switch()
        if is_opencode_question_permission(params):
            return acp_allow_once_outcome(params)
        request = normalize_acp_request(params, self._human_gate.next_request_id())
        return await self._await_human_decision(
            replace(request, subagent=self._request_subagent(params)),
            translate_acp_answer,
            decline_acp_permission,
        )

    def _request_subagent(self, params: dict) -> str | None:
        """Request subagent."""
        if self._patch is not None:
            meta = params.get("_meta")
            if isinstance(meta, dict):
                label = self._patch.interpret_meta(meta)
                if label:
                    return label
        prefix = _tool_call_session_prefix(params)
        return self._subagent_labels.get(prefix) if prefix else None

    def _auto_decline_mode_switch(self) -> dict:
        """Auto decline mode switch."""
        _LOG.info(
            "auto-declined an ACP mode-switch approval request (ExitPlanMode, --decline-mode-switch)"
        )
        self._pending_notices.append(
            {
                "severity": "info",
                "title": "Auto-declined mode-switch approval",
                "description": (
                    "the agent asked to leave plan mode (ExitPlanMode); the request was "
                    "auto-declined by the default --decline-mode-switch behavior, "
                    "and the agent continues on its own path."
                ),
            }
        )
        return {"outcome": {"outcome": "cancelled"}}

    def _take_pending_notice(self) -> dict | None:
        """Take pending notice."""
        if self._pending_notices:
            return self._pending_notices.pop(0)
        return None

    def _notice_event(self, notice: dict, turn: TurnContext) -> BatonEvent:
        """Notice event."""
        return make_event(
            EVENT_NOTICE,
            {
                "severity": notice.get("severity"),
                "title": notice.get("title"),
                "description": notice.get("description"),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

    def _remember_subagent(self, update: dict) -> None:
        """Remember subagent."""
        if self._patch is None:
            return
        meta = update.get("_meta")
        if not isinstance(meta, dict):
            return
        pair = self._patch.child_session_of(meta)
        if pair is not None:
            self._subagent_labels[pair[0]] = pair[1]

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

    async def _await_human_decision(
        self,
        request: HumanRequest,
        translate: AnswerTranslator,
        decline_translate: DeclineTranslator,
    ) -> dict:
        """Await human decision."""
        if (
            self._followup_text is not None
            and request.kind == KIND_QUESTION
            and self._followup_reasks < 2
        ):
            self._followup_reasks += 1
            return decline_translate(request)
        if not self._human_gate.waiting:
            self._human_gate.report(request)
            raise HumanRequestTerminated()
        if not self._turn_active:
            raise HumanRequestTerminated()
        future = self._human_gate.register(request)
        try:
            decision = await future
        finally:
            self._human_gate.unregister(request.request_id)
        if decision.action == "terminate":
            raise HumanRequestTerminated()
        if decision.action == "decline":
            decision = decline_answer_decision(request)
        if decision.action != "answer":
            raise HumanRequestAnswerInvalid(f"unknown decision action: {decision.action}")
        if is_free_text_decision(decision):
            if request.kind != KIND_QUESTION:
                raise HumanRequestAnswerInvalid(
                    "permission requests do not support free-text responses; choose an option"
                )
            direct = acp_free_text_direct(request, decision.text)
            if direct is not None:
                return direct
            self._followup_text = decision.text
            self._followup_reasks = 0
            await self.abort_cycle_for_followup()
            return decline_translate(request)
        if decision.answers:
            content = acp_multi_answer_content(request, decision)
            if content is not None:
                return {"action": "accept", "content": content}
            self._followup_text = answers_followup_text(request, decision)
            self._followup_reasks = 0
            await self.abort_cycle_for_followup()
            return decline_translate(request)
        return translate(request, decision)

    async def _establish(self, recovery: str, binding: Binding | None) -> None:
        """Establish."""
        params = {"cwd": self._workdir, "mcpServers": []}
        if recovery == "new":
            result = await self._rpc.request("session/new", params)
            self.agent_session_id = str(result.get("sessionId", ""))
            self.resumed = "new"
            self._establish_result = result
            return

        assert binding is not None and binding.agent_session_id
        self.agent_session_id = binding.agent_session_id
        session_params = {**params, "sessionId": self.agent_session_id}
        if recovery == "resume":
            result = await self._rpc.request("session/resume", session_params)
            self.resumed = "resume"
            self._establish_result = result
            self._read_local_title()
            return

        self._swallow_replay = True
        try:
            result = await self._rpc.request("session/load", session_params)
        finally:
            self._swallow_replay = False
        self.resumed = "load"
        self._establish_result = result
        self._read_local_title()

    def _read_local_title(self) -> None:
        """Read local title."""
        if self._entry.title_read != "kimi-state" or not self.agent_session_id:
            return
        from baton.providers.kimi_title import read_initial_title

        self._initial_title = read_initial_title(self.agent_session_id)

    def initial_title(self) -> dict | None:
        """Initial title."""
        return self._initial_title

    async def apply_agent_selection(self, agent: str) -> None:
        """Apply agent selection."""
        await self._switch_mode(agent)

    async def apply_default_mode(self) -> None:
        """Apply default mode."""
        mode = self._entry.default_mode
        assert mode is not None
        if self.resumed == "new":
            await self._switch_mode(mode)
            return
        try:
            await self._switch_mode(mode)
        except (StartupCheckError, RpcError) as exc:
            self.default_mode_apply_error = f"default_mode_apply_failed: {exc}"

    async def _switch_mode(self, mode_id: str) -> None:
        """Switch mode."""
        result = getattr(self, "_establish_result", None)
        if not isinstance(result, dict):
            raise StartupCheckError(
                f"the provider reported no session capabilities, so the mode cannot be switched: {mode_id}"
            )

        modes = result.get("modes")
        if isinstance(modes, dict) and isinstance(modes.get("availableModes"), list):
            available_ids = [
                str(item.get("id"))
                for item in modes["availableModes"]
                if isinstance(item, dict) and item.get("id")
            ]
            if mode_id not in available_ids:
                raise StartupCheckError(
                    f"the mode is not in the list of available modes: {mode_id} "
                    f"(available: {available_ids or 'none'})"
                )
            await self._request_mode_switch(
                mode_id,
                "session/set_mode",
                {"sessionId": self.agent_session_id, "modeId": mode_id},
            )
            return

        mode_ids: list[str] = []
        config_id = ""
        config_options = result.get("configOptions")
        if isinstance(config_options, list):
            for group in config_options:
                if not isinstance(group, dict) or group.get("category") != "mode":
                    continue

                config_id = str(group.get("id", ""))
                options = group.get("options")
                if not isinstance(options, list):
                    continue
                for item in options:
                    if isinstance(item, dict) and isinstance(item.get("value"), str):
                        mode_ids.append(item["value"])
        if mode_ids:
            if mode_id not in mode_ids:
                raise StartupCheckError(
                    f"the mode is not in the list of available modes: {mode_id} "
                    f"(available: {mode_ids})"
                )

            params: dict = (
                {"sessionId": self.agent_session_id, "configId": config_id, "value": mode_id}
                if config_id
                else {"sessionId": self.agent_session_id, "category": "mode", "value": mode_id}
            )
            try:
                await self._request_mode_switch(mode_id, "session/set_config_option", params)
            except RpcError as exc:
                if exc.code != -32602 or "category" in params:
                    raise
                await self._request_mode_switch(
                    mode_id,
                    "session/set_config_option",
                    {
                        "sessionId": self.agent_session_id,
                        "category": "mode",
                        "value": mode_id,
                    },
                )
            return

        raise StartupCheckError(
            f"the provider declares no mode capability (no modes / no configOptions mode), "
            f"so the mode cannot be switched: {mode_id}"
        )

    async def _request_mode_switch(self, mode_id: str, method: str, params: dict) -> None:
        """Request mode switch."""
        try:
            await self._rpc.request(method, params)
        except RpcError as exc:
            if _is_already_in_mode_rejection(exc, mode_id):
                return
            raise

    async def apply_thought_level(self, thought_level: str) -> None:
        """Apply thought level."""
        result = getattr(self, "_establish_result", None)
        config_options = result.get("configOptions") if isinstance(result, dict) else None
        group: dict | None = None
        if isinstance(config_options, list):
            for item in config_options:
                if isinstance(item, dict) and item.get("category") == "thought_level":
                    group = item
                    break

        options = group.get("options") if isinstance(group, dict) else None
        config_id = str(group.get("id", "")) if isinstance(group, dict) else ""
        if not isinstance(options, list) or not options or not config_id:
            if group is None:
                self.thought_level_apply_error = (
                    "thought_level_apply_failed: the provider declares no thought_level "
                    f"option, so the level cannot be set: {thought_level}"
                )
            else:
                self.thought_level_apply_error = (
                    "thought_level_apply_failed: the thought_level option has an unexpected "
                    f"shape (missing id or options), so the level cannot be set: {thought_level}"
                )
            return

        values = [
            str(item.get("value"))
            for item in options
            if isinstance(item, dict) and item.get("value") is not None
        ]
        values_text = ", ".join(values)
        if thought_level not in values:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} is not in the list "
                f"of available values (available: {values_text})"
            )
            return

        try:
            await self._rpc.request(
                "session/set_config_option",
                {"sessionId": self.agent_session_id, "configId": config_id, "value": thought_level},
            )
        except RpcError as exc:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the agent rejected the setting ({exc}); "
                f"available values: {values_text}"
            )

    async def apply_model(self, model: str) -> None:
        """Apply model."""
        result = getattr(self, "_establish_result", None)
        config_options = result.get("configOptions") if isinstance(result, dict) else None
        group: dict | None = None
        if isinstance(config_options, list):
            for item in config_options:
                if isinstance(item, dict) and item.get("category") == "model":
                    group = item
                    break

        options = group.get("options") if isinstance(group, dict) else None
        config_id = str(group.get("id", "")) if isinstance(group, dict) else ""
        if not isinstance(options, list) or not options or not config_id:
            if group is None:
                self.model_apply_error = (
                    f"model_apply_failed: the provider declares no model option, "
                    f"so the model cannot be set: {model}"
                )
            else:
                self.model_apply_error = (
                    "model_apply_failed: the model option has an unexpected shape "
                    f"(missing id or options), so the model cannot be set: {model}"
                )
            return

        values = [
            str(item.get("value"))
            for item in options
            if isinstance(item, dict) and item.get("value") is not None
        ]
        values_text = ", ".join(values)
        if model not in values:
            self.model_apply_error = (
                f"model_apply_failed: the model {model} is not in the list of available "
                f"models (available: {values_text})"
            )
            return

        try:
            await self._rpc.request(
                "session/set_config_option",
                {"sessionId": self.agent_session_id, "configId": config_id, "value": model},
            )
        except RpcError as exc:
            self.model_apply_error = (
                f"model_apply_failed: the agent rejected the setting ({exc}); "
                f"available models: {values_text}"
            )

    @property
    def fidelity(self) -> str:
        """Fidelity."""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> AgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """Prompt."""
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            patch=self._patch,
        )

        self._human_gate.bind_session(turn.session_id)
        if self._patch is not None:
            blocks = self._patch.rewrite_prompt_blocks(blocks) or blocks

        blocks = _ensure_resource_link_names(blocks)
        yield make_event(
            EVENT_TURN_STARTED,
            {
                "prompt_summary": _prompt_summary(blocks),
                "block_count": len(blocks),
            },
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
        )

        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        usage: dict | None = None
        cycle_blocks = blocks
        while True:
            outcome: dict = {}
            async for event in self._run_prompt_cycle(normalizer, turn, cycle_blocks, outcome):
                yield event
            usage = _merge_cycle_usage(usage, outcome.get("usage"))
            cycle_failure = outcome.get("failure")
            if cycle_failure is not None:
                failure = cycle_failure
                break
            stop_reason = outcome.get("stop_reason")

            if self._followup_text is None:
                break
            if stop_reason == "cancelled" and not self._followup_abort:
                break
            self._followup_abort = False
            text = self._followup_text
            self._followup_text = None
            self._followup_reasks = 0

            normalizer.end_turn()
            for event in normalizer.synthetic_user_chunk(text, turn):
                yield event
            cycle_blocks = [{"type": "text", "text": text}]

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
            stop_reason = _STOP_ERROR

        data = {
            "stop_reason": stop_reason or _STOP_ERROR,
            # "cache_write_tokens"?, "reasoning_output_tokens"?, "used"?,
            "usage": usage,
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

    async def _run_prompt_cycle(
        self,
        normalizer: Normalizer,
        turn: TurnContext,
        blocks: list[dict],
        outcome: dict,
    ):
        """Run prompt cycle."""
        response_usage: dict | None = None

        telemetry_snapshot: dict[str, int] | None = None
        if self._entry.usage_telemetry:
            telemetry_snapshot = kimi_telemetry.snapshot_wire_offsets(self.agent_session_id)
        self._turn_active = True

        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        request_task = asyncio.create_task(
            self._rpc.request(
                "session/prompt", {"sessionId": self.agent_session_id, "prompt": blocks}
            )
        )
        stop_reason: str | None = None
        failure: Exception | None = None
        try:
            while True:
                expired = watch.expired()
                if expired is not None:
                    failure = NoResponseTimeout(expired)
                    break

                pending = self._take_pending_notice()
                if pending is not None:
                    watch.note_activity()
                    yield self._notice_event(pending, turn)
                    continue

                notice = self._human_gate.take_notice()
                if notice is not None:
                    watch.note_activity()
                    watch.suspend()
                    yield self._human_request_event(notice, turn)
                    continue
                if request_task.done():
                    while not self._queue.empty():
                        for event in self._normalize(normalizer, self._queue.get_nowait(), turn):
                            yield event
                    notice = self._human_gate.take_notice()
                    if notice is not None:
                        yield self._human_request_event(notice, turn)
                    pending = self._take_pending_notice()
                    if pending is not None:
                        yield self._notice_event(pending, turn)
                    try:
                        result = request_task.result()
                        stop_reason = str(result.get("stopReason", _STOP_ERROR))
                        if isinstance(result.get("usage"), dict):
                            response_usage = result["usage"]
                    except (RpcError, ConnectionError) as exc:
                        failure = exc
                    break
                try:
                    update = await asyncio.wait_for(self._queue.get(), timeout=0.05)
                except TimeoutError:
                    continue
                watch.note_activity()
                for event in self._normalize(normalizer, update, turn):
                    yield event
        finally:
            self._turn_active = False

            self._human_gate.release_all()

            while self._pending_notices:
                leftover = self._pending_notices.pop(0)
                self._rpc.transport.stderr_tail.append(
                    f"[baton:auto-decline] {leftover.get('title')}: {leftover.get('description')}"
                )

            if not request_task.done():
                request_task.cancel()

        usage = build_turn_usage(response_usage, normalizer.last_usage_update())

        if failure is None and self._entry.usage_telemetry and telemetry_snapshot is not None:
            usage = await self._supplement_turn_usage(usage, telemetry_snapshot)

        outcome["stop_reason"] = stop_reason
        outcome["failure"] = failure
        outcome["usage"] = usage

    async def cancel(self) -> None:
        """Cancel."""
        self._user_cancelled = True
        self._followup_abort = False
        await self._send_cancel()

    async def abort_cycle_for_followup(self) -> None:
        """Abort cycle for followup."""
        if self._closed or self._user_cancelled:
            return
        self._followup_abort = True
        await self._send_cancel()

    async def _send_cancel(self) -> None:
        if self._closed:
            return
        await self._rpc.notify("session/cancel", {"sessionId": self.agent_session_id})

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

    def _normalize(
        self, normalizer: Normalizer, params: dict, turn: TurnContext
    ) -> list[BatonEvent]:
        """Normalize."""
        update = params.get("update")
        if not isinstance(update, dict):
            return []
        if self._patch is not None:
            rewritten = self._patch.rewrite_session_update(update)
            if rewritten is None:
                pass
            elif isinstance(rewritten, list):
                events: list[BatonEvent] = []
                for item in rewritten:
                    if isinstance(item, dict):
                        events.extend(normalizer.handle_update(item, turn))
                return events
            elif isinstance(rewritten, dict):
                update = rewritten
        return normalizer.handle_update(update, turn)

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

    async def _supplement_turn_usage(
        self, usage: dict | None, snapshot: dict[str, int]
    ) -> dict | None:
        """Supplement turn usage."""
        try:
            await asyncio.sleep(WIRE_FLUSH_GRACE_SECONDS)
            supplement = kimi_telemetry.collect_turn_usage(self.agent_session_id, snapshot)
            if supplement is None:
                return usage
            merged = dict(usage) if usage else {}
            for key, value in supplement.items():
                if key not in merged:
                    merged[key] = value
            return merged or None
        except Exception:
            _LOG.warning(
                "kimi usage telemetry: the end-of-turn supplement failed; treating the keys as missing",
                exc_info=True,
            )
            return usage


def _tool_call_session_prefix(params: dict) -> str | None:
    """Tool call session prefix."""
    for holder in (params, params.get("toolCall")):
        if isinstance(holder, dict):
            tool_call_id = holder.get("toolCallId")
            if isinstance(tool_call_id, str) and ":" in tool_call_id:
                prefix = tool_call_id.split(":", 1)[0]
                if prefix:
                    return prefix
    return None


def _resource_link_name(uri: str) -> str:
    """Resource link name."""
    name = os.path.basename(unquote(urlparse(uri).path))
    return name or uri


def _ensure_resource_link_names(blocks: list[dict]) -> list[dict]:
    """Ensure resource link names."""
    patched: list[dict] | None = None
    for index, block in enumerate(blocks):
        if not isinstance(block, dict) or block.get("type") != "resource_link" or block.get("name"):
            continue
        if patched is None:
            patched = list(blocks)
        patched[index] = {
            **block,
            "name": _resource_link_name(str(block.get("uri", ""))),
        }
    return blocks if patched is None else patched


def _prompt_summary(blocks: list[dict]) -> str:
    """Prompt summary."""
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", "")).strip()
            if text:
                return text[:_SUMMARY_MAX]
    return ""


_USAGE_TOKEN_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
    "reasoning_output_tokens",
)


def _merge_cycle_usage(total: dict | None, add: dict | None) -> dict | None:
    """Merge cycle usage."""
    if total is None:
        return add
    if add is None:
        return total
    merged = dict(total)
    for key, value in add.items():
        if key in _USAGE_TOKEN_KEYS:
            base = merged.get(key)
            merged[key] = value if base is None else base + value
        else:
            merged[key] = value
    return merged
