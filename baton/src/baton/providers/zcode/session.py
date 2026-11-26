"""Session module."""

from __future__ import annotations

import asyncio
import logging
import time
from pathlib import Path

from baton.catalog import ProviderEntry, StartupCheckError, fidelity_of
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_HUMAN_REQUEST_CLOSED,
    EVENT_NOTICE,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.providers.acp.normalizer import Normalizer
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.acp.transport import AgentTransport
from baton.providers.base import Binding, TurnContext, build_turn_usage
from baton.providers.human_request import (
    ZCODE_REQUEST_PERMISSION,
    ZCODE_REQUEST_USER_INPUT,
    HumanRequest,
    HumanRequestGate,
    decline_zcode_permission,
    decline_zcode_user_input,
    is_zcode_mode_switch_request,
    normalize_zcode_permission,
    normalize_zcode_user_input,
    translate_zcode_permission_answer,
    translate_zcode_user_input_answer,
)
from baton.providers.no_response import (
    NoResponsePolicy,
    NoResponseTimeout,
    NoResponseWatch,
)
from baton.providers.zcode.account import coding_plan_request_auth
from baton.providers.zcode.disk_models import _default_home
from baton.providers.zcode.events import TurnOutcome, ZcodeEventTranslator
from baton.providers.zcode.modes import DEFAULT_MODE, MODE_VOCABULARY
from baton.providers.zcode.patch import ZcodePatch
from baton.providers.zcode.resolve import (
    BUILTIN_PROVIDER_ENV,
    ZcodeLaunch,
    resolve_launch,
    supports_auto_resolution_off,
)

logger = logging.getLogger("baton.zcode.session")


_SUMMARY_MAX = 50

_STOP_ERROR = "error"


def _canonical_turn_usage(usage: dict | None) -> dict | None:
    """Canonical turn usage."""
    if not isinstance(usage, dict):
        return usage
    canonical = dict(usage)
    input_tokens = usage.get("inputTokens")
    cache_read = usage.get("cacheReadTokens")
    if isinstance(input_tokens, (int, float)) and isinstance(cache_read, (int, float)):
        fresh_input = input_tokens - cache_read
        if fresh_input >= 0:
            canonical["inputTokens"] = fresh_input
            canonical["cachedReadTokens"] = cache_read
    output_tokens = usage.get("outputTokens")
    reasoning = usage.get("reasoningTokens")
    if isinstance(output_tokens, (int, float)) and isinstance(reasoning, (int, float)):
        fresh_output = output_tokens - reasoning
        if fresh_output >= 0:
            canonical["outputTokens"] = fresh_output
    return canonical


_MAX_LEVEL_ATTEMPTS = 5


def _model_attempts(variants: list[str], thought_level: str | None) -> list[str | None]:
    """Model attempts."""
    attempts: list[str | None] = []
    if thought_level:
        attempts.append(thought_level)
    attempts.append(None)
    for variant in variants:
        if len(attempts) >= _MAX_LEVEL_ATTEMPTS:
            break
        if variant != thought_level:
            attempts.append(variant)
    return attempts


class ZcodeAgentInfo:
    """Zcode Agent Info."""

    agent_name = "zcode"
    agent_version: str | None = None

    def capability_summary(self) -> str:
        """Capability summary."""
        return f"send, resume, setMode({'/'.join(MODE_VOCABULARY)}), setThoughtLevel"


class ZcodeProvider:
    """Zcode Provider."""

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

        self._resolve = resolve_launch

    async def start(self) -> None:
        """Start."""
        self._resolve()

    async def open_session(
        self,
        workdir: str,
        binding: Binding | None,
        agent: str | None = None,
        thought_level: str | None = None,
        model: str | None = None,
        *,
        human_request_wait: bool = True,
    ) -> ZcodeSession:
        """Open session."""
        launch = self._resolve()
        builtin_path = launch.env.get(BUILTIN_PROVIDER_ENV)
        home = Path(_default_home())
        transport = AgentTransport(
            command=launch.argv[0],
            args=launch.argv[1:],
            cwd=workdir,
            env=launch.env or None,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: _on_notification(rpc, method, params),
            server_request_handler=lambda method, params: _serve_zcode_request(
                rpc, method, params, builtin_path, home, launch.cli_version
            ),
            omit_jsonrpc=True,
        )
        await rpc.start()
        session = ZcodeSession(
            entry=self._entry,
            rpc=rpc,
            workdir=workdir,
            builtin_path=builtin_path,
            home=home,
            human_request_wait=human_request_wait,
            cli_version=launch.cli_version,
            decline_mode_switch=self._decline_mode_switch,
            no_response=self._no_response,
        )
        try:
            await session._establish(launch, binding)
            if agent and session.resumed != "new":
                await session.apply_mode(agent)

            await session._settle_model(thought_level, model)
        except BaseException:
            await session.close()
            raise
        return session

    async def stop(self) -> None:
        """Stop."""


def _on_notification(rpc: RpcConnection, method: str, params: dict) -> None:
    """On notification."""
    session: ZcodeSession | None = getattr(rpc, "_baton_session", None)
    if session is not None:
        session.feed_notification(method, params)
    elif method != "session/event":
        rpc.transport.stderr_tail.append(f"[baton:notification] {method}")


def _serve_zcode_request(
    rpc: RpcConnection,
    method: str,
    params: dict,
    builtin_path: str | None,
    home: Path,
    cli_version: str | None = None,
):
    """Serve zcode request."""
    session = getattr(rpc, "_baton_session", None)
    if session is None:
        return _serve_zcode_builtin(method, params, builtin_path, home, cli_version)
    return session.handle_server_request(method, params)


def _serve_zcode_builtin(
    method: str,
    params: dict,
    builtin_path: str | None,
    home: Path,
    cli_version: str | None = None,
) -> dict:
    """Serve zcode builtin."""
    if method == "interaction/requestProviderRuntimeHeaders":
        selection = params.get("modelSelection")
        provider_id = params.get("providerId")
        if isinstance(selection, dict) and isinstance(selection.get("providerId"), str):
            provider_id = selection["providerId"]
        auth = coding_plan_request_auth(provider_id, builtin_path, home)
        if auth is not None:
            return {"headersApplied": True, "requestAuth": auth}
        return {
            "headersApplied": False,
            "errorMessage": (
                "baton cannot supply runtime credentials for this provider (no plan API key found)"
            ),
        }
    if method == "session/requestRuntimePreferences":
        response: dict = {"nativeSearchEnhancementsEnabled": False}
        if supports_auto_resolution_off(cli_version):
            response["askUserQuestionAutoResolutionEnabled"] = False
        else:
            logger.info(
                "zcode CLI version %s is unverified for the question auto-answer "
                "switch; runtime preferences use the default behavior",
                cli_version if cli_version is not None else "unknown",
            )
        return response
    raise LookupError(method)


class ZcodeSession:
    """Zcode Session."""

    def __init__(
        self,
        entry: ProviderEntry,
        rpc: RpcConnection,
        workdir: str,
        builtin_path: str | None = None,
        home: Path | None = None,
        *,
        human_request_wait: bool = True,
        cli_version: str | None = None,
        decline_mode_switch: bool = True,
        no_response: NoResponsePolicy | None = None,
    ) -> None:
        self._entry = entry
        self._rpc = rpc
        self._workdir = workdir
        self._builtin_path = builtin_path
        self._home = home if home is not None else Path(_default_home())

        self._cli_version = cli_version
        self._queue: asyncio.Queue = asyncio.Queue()
        self._closed = False
        self._baton_instance = new_baton_instance()
        self.agent_session_id = ""
        self.resumed = "new"

        self._no_response = no_response
        self._no_response_watch: NoResponseWatch | None = None
        self._create_result: dict = {}

        self._initial_title: dict | None = None

        self._human_gate = HumanRequestGate(waiting=human_request_wait)

        self._decline_mode_switch = decline_mode_switch

        self._pending_notices: list[dict] = []

        self._turn_active = False

        self.thought_level_apply_error: str | None = None

        self.model_apply_error: str | None = None
        self._agent_info = ZcodeAgentInfo()
        rpc._baton_session = self

    def feed_notification(self, method: str, params: dict) -> None:
        """Feed notification."""
        self._queue.put_nowait((method, params))

    async def handle_server_request(self, method: str, params: dict) -> dict:
        """Handle server request."""
        if method == ZCODE_REQUEST_USER_INPUT:
            if self._decline_mode_switch and is_zcode_mode_switch_request(params):
                return self._auto_decline_mode_switch()
            request = normalize_zcode_user_input(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_zcode_user_input_answer,
                decline_zcode_user_input,
                turn_active=self._turn_active,
            )
        if method == ZCODE_REQUEST_PERMISSION:
            request = normalize_zcode_permission(params, self._human_gate.next_request_id())
            return await self._human_gate.await_decision(
                request,
                translate_zcode_permission_answer,
                decline_zcode_permission,
                turn_active=self._turn_active,
            )
        return _serve_zcode_builtin(
            method, params, self._builtin_path, self._home, self._cli_version
        )

    def _auto_decline_mode_switch(self) -> dict:
        """Auto decline mode switch."""
        logger.info(
            "auto-declined a zcode mode-switch approval request (ExitPlanMode, --decline-mode-switch)"
        )
        self._pending_notices.append(
            {
                "severity": "info",
                "title": "Auto-declined mode-switch approval",
                "description": (
                    "zcode asked to leave plan mode (ExitPlanMode); the request was "
                    "auto-declined by the default --decline-mode-switch behavior, "
                    "and the agent continues on its own path."
                ),
            }
        )
        return {"action": "decline"}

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

    async def _establish(self, launch: ZcodeLaunch, binding: Binding | None) -> None:
        """Establish."""
        await self._push_account_config(launch)
        workspace = {"workspacePath": self._workdir, "workspaceKey": self._workdir}
        if binding is None or not binding.agent_session_id:
            result = await self._rpc.request(
                "session/create",
                {"workspace": workspace, "mode": DEFAULT_MODE},
            )
            session_info = result.get("session")
            self.agent_session_id = str(
                session_info.get("sessionId", "") if isinstance(session_info, dict) else ""
            )
            self.resumed = "new"
            self._create_result = result
        else:
            self.agent_session_id = binding.agent_session_id
            await self._rpc.request(
                "session/resume", {"sessionId": self.agent_session_id, "workspace": workspace}
            )
            self.resumed = "resume"

            result = await self._rpc.request("session/read", {"sessionId": self.agent_session_id})
            self._create_result = result

            session_info = result.get("session")
            if isinstance(session_info, dict):
                title = str(session_info.get("title") or "")
                title_source = str(session_info.get("titleSource") or "")
                if title and title_source in ("generated", "custom"):
                    self._initial_title = {"title": title, "source": title_source}

        await self._rpc.request(
            "session/subscribe",
            {
                "sessionId": self.agent_session_id,
                "deliveryKind": "desktop-continuous",
                "includeSnapshot": False,
            },
        )

    async def _push_account_config(self, launch: ZcodeLaunch) -> None:
        """Push account config."""
        from baton.providers.zcode.account import push_account_config

        await push_account_config(
            self._rpc, launch.env.get(BUILTIN_PROVIDER_ENV), Path(_default_home())
        )

    async def apply_mode(self, agent: str) -> None:
        """Apply mode."""
        try:
            await self._rpc.request(
                "session/setMode", {"sessionId": self.agent_session_id, "mode": agent}
            )
        except RpcError as exc:
            known = ", ".join(MODE_VOCABULARY)
            raise StartupCheckError(
                f"agent is not accepted: {agent} is not in the list of agents available "
                f'in provider "zcode" ({known}); backend reason: {exc}'
            ) from exc

    async def _settle_model(self, thought_level: str | None, model: str | None = None) -> None:
        """Settle model."""
        if model:
            await self._apply_requested_model(model, thought_level)
            return
        current = self._current_model_ref()
        if current is not None:
            if thought_level:
                await self.apply_thought_level(thought_level)
            return

        candidates = self._available_models()
        if not candidates:
            from baton.providers.zcode.disk_models import _default_home, disk_models

            models, _ = disk_models(Path(_default_home()))
            candidates = [(m.provider_id, m.model_id, m.variants) for m in models]
        if not candidates:
            self.model_apply_error = (
                "model_apply_failed: the session has no model bound, and no model could be "
                "found from the backend or on disk (no provider/model rules found under "
                "the zcode data directory)"
            )
            return
        provider_id, model_id, variants = candidates[0]
        await self._set_model_ladder(provider_id, model_id, variants, thought_level, explicit=False)

    async def _apply_requested_model(self, model: str, thought_level: str | None) -> None:
        """Apply requested model."""
        provider_id, sep, model_id = model.rpartition("/")
        if not sep or not provider_id or not model_id:
            self.model_apply_error = f"model_apply_failed: the model id must look like provider_id/model_id; got: {model}"
            return
        variants: list[str] = []
        for pid, mid, levels in self._available_models():
            if pid == provider_id and mid == model_id:
                variants = levels
                break
        await self._set_model_ladder(provider_id, model_id, variants, thought_level, explicit=True)

    async def _set_model_ladder(
        self,
        provider_id: str,
        model_id: str,
        variants: list[str],
        thought_level: str | None,
        *,
        explicit: bool,
    ) -> None:
        """Set model ladder."""
        chosen_level: str | None = None
        last_error: Exception | None = None
        for attempt in _model_attempts(variants, thought_level):
            model: dict = {"providerId": provider_id, "modelId": model_id}
            if attempt is not None:
                model["options"] = {"reasoningLevel": attempt}
            try:
                await self._rpc.request(
                    "session/setModel",
                    {
                        "sessionId": self.agent_session_id,
                        "model": model,
                        "persistAsWorkspaceLastUsed": False,
                    },
                )
            except RpcError as exc:
                if "reasoning level" not in str(exc).lower():
                    last_error = exc
                    break
                last_error = exc
                continue
            chosen_level = attempt
            break

        if chosen_level is None and last_error is not None:
            if explicit:
                self.model_apply_error = f"model_apply_failed: model {provider_id}/{model_id} was rejected ({last_error})"
            else:
                self.model_apply_error = (
                    f"model_apply_failed: the default model {provider_id}/{model_id} "
                    f"was rejected ({last_error})"
                )
        if thought_level and thought_level != chosen_level:
            suffix = f" (effective: {chosen_level})" if chosen_level else " (not applied)"
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} was not accepted{suffix}"
            )

    def _available_models(self) -> list[tuple[str, str, list[str]]]:
        """Available models."""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return []
        model = settings.get("model")
        if not isinstance(model, dict):
            return []
        available = model.get("available")
        if not isinstance(available, list):
            return []
        result: list[tuple[str, str, list[str]]] = []
        for item in available:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not isinstance(ref, dict):
                continue
            provider_id = ref.get("providerId")
            model_id = ref.get("modelId")
            if not isinstance(provider_id, str) or not provider_id:
                continue
            if not isinstance(model_id, str) or not model_id:
                continue
            levels: list[str] = []
            reasoning = item.get("reasoning")
            if isinstance(reasoning, dict) and isinstance(reasoning.get("levels"), list):
                levels = [
                    str(level.get("value"))
                    for level in reasoning["levels"]
                    if isinstance(level, dict) and level.get("value") is not None
                ]
            result.append((provider_id, model_id, levels))
        return result

    def _current_model_ref(self) -> dict | None:
        """Current model ref."""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return None
        model = settings.get("model")
        if not isinstance(model, dict):
            return None
        current = model.get("current")
        if not isinstance(current, dict):
            return None
        if not isinstance(current.get("providerId"), str):
            return None
        if not isinstance(current.get("modelId"), str):
            return None
        return current

    async def apply_thought_level(self, thought_level: str) -> None:
        """Apply thought level."""
        values = self._thought_level_values()
        if values is not None and thought_level not in values:
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the level {thought_level} is not in the list "
                f"of available values (available: {', '.join(values)})"
            )
            return
        try:
            await self._rpc.request(
                "session/setThoughtLevel",
                {"sessionId": self.agent_session_id, "thoughtLevel": thought_level},
            )
        except RpcError as exc:
            suffix = f" (available: {', '.join(values)})" if values is not None else ""
            self.thought_level_apply_error = (
                f"thought_level_apply_failed: the backend rejected the setting ({exc}){suffix}"
            )

    def _thought_level_values(self) -> list[str] | None:
        """Thought level values."""
        settings = self._create_result.get("settings")
        if not isinstance(settings, dict):
            return None
        model = settings.get("model")
        if not isinstance(model, dict):
            return None
        current = model.get("current")
        if not isinstance(current, dict):
            return None
        provider_id = current.get("providerId")
        model_id = current.get("modelId")
        available = model.get("available")
        if not isinstance(available, list):
            return None
        for item in available:
            if not isinstance(item, dict):
                continue
            ref = item.get("ref")
            if not isinstance(ref, dict):
                continue
            if ref.get("providerId") != provider_id or ref.get("modelId") != model_id:
                continue
            reasoning = item.get("reasoning")
            if not isinstance(reasoning, dict):
                return None
            levels = reasoning.get("levels")
            if not isinstance(levels, list):
                return None
            return [
                str(level.get("value"))
                for level in levels
                if isinstance(level, dict) and level.get("value") is not None
            ]
        return None

    @property
    def fidelity(self) -> str:
        """Fidelity."""
        return fidelity_of(self._entry)

    @property
    def agent_info(self) -> ZcodeAgentInfo:
        return self._agent_info

    @property
    def baton_instance(self) -> str:
        return self._baton_instance

    def initial_title(self) -> dict | None:
        """Initial title."""
        return self._initial_title

    async def prompt(self, turn: TurnContext, blocks: list[dict]):
        """Prompt."""
        normalizer = Normalizer(
            ctx_session_id=turn.session_id,
            provider=self._entry.name,
            baton_instance=self._baton_instance,
            agent_session_id=self.agent_session_id,
            workdir=self._workdir,
            patch=ZcodePatch(),
        )

        self._human_gate.bind_session(turn.session_id)
        content, dropped = _content_from_blocks(blocks)
        for block_type in dropped:
            self._rpc.transport.stderr_tail.append(
                f"[baton:dropped-block] zcode does not support {block_type} blocks yet; skipped"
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

        translator = ZcodeEventTranslator()
        started = time.monotonic()
        stop_reason: str | None = None
        failure: Exception | None = None
        turn_usage: dict | None = None
        terminal: TurnOutcome | None = None
        self._turn_active = True

        watch = NoResponseWatch(self._no_response)
        self._no_response_watch = watch
        send_task = asyncio.create_task(
            self._rpc.request(
                "session/send", {"sessionId": self.agent_session_id, "content": content}
            )
        )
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

                if self._queue.empty():
                    if terminal is not None and (send_task.done() or self._rpc.closed):
                        break
                    if send_task.done():
                        try:
                            send_task.result()
                        except (RpcError, ConnectionError) as exc:
                            failure = exc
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
                method, params = frame
                if method != "session/event":
                    continue
                outcome = translator.handle(params)
                for update in outcome.updates:
                    for event in normalizer.handle_update(update, turn):
                        yield event

                        closed_batch = self._close_self_resolved_question(event)
                        if closed_batch:
                            yield self._human_request_closed_event(closed_batch[0], turn)
                if outcome.turn is not None and outcome.turn.done:
                    terminal = outcome.turn
        finally:
            self._turn_active = False

            self._human_gate.release_all()

            while self._pending_notices:
                leftover = self._pending_notices.pop(0)
                self._rpc.transport.stderr_tail.append(
                    f"[baton:auto-decline] {leftover.get('title')}: {leftover.get('description')}"
                )

            if not send_task.done():
                send_task.cancel()

        duration_ms = int((time.monotonic() - started) * 1000)
        normalizer.end_turn()

        if terminal is not None:
            stop_reason = terminal.stop_reason or _STOP_ERROR
            turn_usage = terminal.usage
            if terminal.failed:
                yield self._error_event(
                    turn,
                    code="agent_turn_failed",
                    message=terminal.error_message or "zcode turn failed",
                    recoverable=False,
                )
        if failure is not None:
            recoverable = isinstance(failure, ConnectionError)

            if isinstance(failure, NoResponseTimeout):
                code = "agent_no_response"
            elif recoverable:
                code = "agent_connection_lost"
            else:
                code = "agent_error"
            yield self._error_event(
                turn,
                code=code,
                message=str(failure),
                recoverable=recoverable,
            )
            stop_reason = _STOP_ERROR

        data = {
            "stop_reason": stop_reason or _STOP_ERROR,
            # "cache_write_tokens"?, "reasoning_output_tokens"?, "used"?,
            "usage": build_turn_usage(
                _canonical_turn_usage(turn_usage), normalizer.last_usage_update()
            ),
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

    async def cancel(self) -> None:
        """Cancel."""
        if self._closed:
            return
        await self._rpc.notify("session/stop", {"sessionId": self.agent_session_id})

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

    def _close_self_resolved_question(self, event: BatonEvent) -> list[HumanRequest]:
        """Close self resolved question."""
        if not self._human_gate.waiting or event.event != EVENT_TOOL_CALL:
            return []
        if event.data.get("title") != "AskUserQuestion":
            return []
        if event.data.get("status") not in (
            TOOL_STATUS_COMPLETED,
            TOOL_STATUS_FAILED,
            TOOL_STATUS_CANCELLED,
        ):
            return []
        return self._human_gate.close_all_self_resolved()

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


def _content_from_blocks(blocks: list[dict]) -> tuple[str, list[str]]:
    """Content from blocks."""
    parts: list[str] = []
    dropped: list[str] = []
    for block in blocks:
        if isinstance(block, dict) and block.get("type") == "text":
            text = str(block.get("text", ""))
            if text.strip():
                parts.append(text)
        else:
            dropped.append(str(block.get("type")) if isinstance(block, dict) else "non-dict block")
    return "\n\n".join(parts), dropped
