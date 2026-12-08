"""App module."""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import logging
import os
import signal
import sys
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from pathlib import Path
from typing import IO, Any, TextIO

import httpx

from baton.catalog import (
    CATALOG,
    ProviderEntry,
    StartupCheckError,
    apply_override,
    fidelity_of,
    provider_binary_error,
    resolve,
)
from baton.config import auth_token as config_auth_token
from baton.config import load_provider_overrides
from baton.config import server_url as config_server_url
from baton.debugcache import DebugCache, default_root
from baton.events import (
    EVENT_ERROR,
    EVENT_HUMAN_REQUEST,
    EVENT_MESSAGE_CHUNK,
    EVENT_PLAN,
    EVENT_SESSION_STARTED,
    EVENT_SESSION_TITLE,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    TOOL_STATUS_CANCELLED,
    TOOL_STATUS_COMPLETED,
    TOOL_STATUS_FAILED,
    BatonEvent,
    make_event,
)
from baton.logging_setup import configure_logging, log_dir_writable
from baton.metadata.collector import (
    MetadataCollectError,
    MetadataCollector,
    build_metadata_collectors,
)
from baton.metadata.merge import merge_results
from baton.metadata.model import (
    SCOPE_GLOBAL,
    SCOPE_PROJECT,
    ChannelResult,
    ProviderMetadata,
    Scope,
    make_failure,
)
from baton.metadata.render import render_human, render_json
from baton.protocol.prompt import validate_prompt_blocks
from baton.providers.acp.rpc import RpcError
from baton.providers.acp.session import new_baton_instance
from baton.providers.auth import (
    PROVIDER_AUTH_FAILED,
    managed_provider_error_message,
    managed_token_auth_enabled,
    provider_auth_rejected,
)
from baton.providers.base import Binding, TurnContext, kill_child_sync
from baton.providers.no_response import NoResponsePolicy
from baton.providers.registry import build_provider, probe_install
from baton.provision import config_layout_json
from baton.skill_token import translate_prompt_blocks
from baton.turn import TurnRunner, set_pdeathsig, watch_parent_die
from baton.upstream.buffer import BufferOverflow, EventBuffer
from baton.upstream.http import BindingClient, BindingHttpError
from baton.upstream.ws import AttachRejected, WsChannel

EXIT_OK = 0
EXIT_TURN_ERROR = 4
EXIT_ATTACH_REJECTED = 3
EXIT_STARTUP_CHECK = 2

# Pre-run deadline (Issue #229): a live-but-silent agent must not hang the turn
# forever. The whole phase before the turn starts running — binding exchange,
# provider.open_session (initialize / thread start / resume), the wait for the
# prompt command — is bounded by this deadline and is interruptible by a cancel.
# Generous on purpose: legitimate cold starts (login checks, metadata fetch)
# finish in seconds, so hitting this means the agent is genuinely stuck.
ESTABLISH_TIMEOUT_SECONDS = 120.0


STARTUP_TIMEOUT_STDOUT_MARKER = "no session_started within"


class _PreRunCancelled(Exception):
    """A cancel (SIGTERM or the cancel_turn command) interrupted the pre-run phase."""


class _PreRunTimedOut(Exception):
    """The pre-run phase exceeded ESTABLISH_TIMEOUT_SECONDS."""


EXIT_TARGET_FAILED = 4

_ROLE_TAGS = {"assistant": "[assistant] ", "reasoning": "[reasoning] ", "user": "[user] "}


def prepare_entry(provider_name: str) -> ProviderEntry:
    """Prepare entry."""
    entry = resolve(provider_name)
    override = load_provider_overrides().get(provider_name, {})
    entry = apply_override(entry, override)
    probe = probe_install(entry)
    if not probe.ok:
        if probe.binary is not None and not probe.binary.path:
            raise StartupCheckError(provider_binary_error(entry, probe.binary))
        raise StartupCheckError(
            f"provider {provider_name} is not installed or not usable: {probe.detail}"
        )
    if probe.binary is not None and probe.binary.path:
        entry = replace(entry, command=probe.binary.path)
    return entry


async def probe_main(
    provider_name: str,
    session_id: str,
    workdir: str,
    prompt: str,
    fresh: bool,
    out: TextIO | None = None,
    agent_cli: str | None = None,
    thought_level: str | None = None,
    model: str | None = None,
    decline_mode_switch: bool = True,
) -> int:
    """Probe main."""
    blocks = [{"type": "text", "text": prompt}]
    validate_prompt_blocks(blocks)
    configure_logging()
    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        print(f"startup check failed: {exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code

    cache = DebugCache()
    if fresh:
        cache.clear(session_id)
    cached_id = cache.load(session_id).get(provider_name)

    provider = build_provider(entry, decline_mode_switch=decline_mode_switch)
    try:
        await provider.start()

        session = await provider.open_session(
            workdir,
            Binding(cached_id),
            agent=agent_cli,
            thought_level=thought_level,
            model=model,
            human_request_wait=False,
        )
    except StartupCheckError as exc:
        print(f"startup check failed: {exc}", file=out or sys.stdout, flush=True)
        return exc.exit_code
    except (RpcError, ConnectionError) as exc:
        _log_session_failure(provider, exc)
        print(f"agent session setup failed: {exc}", file=out or sys.stdout, flush=True)
        return EXIT_TURN_ERROR

    stream = out if out is not None else sys.stdout
    renderer = _Renderer(
        stream=stream,
        fidelity=fidelity_of(entry),
        capabilities=session.agent_info.capability_summary(),
    )

    renderer.line(
        _binding_line(session_id, provider_name, session.resumed, session.agent_session_id)
    )

    tl_event = thought_level_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if tl_event is not None:
        renderer.render(tl_event)

    model_event = model_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if model_event is not None:
        renderer.render(model_event)

    sandbox_event = sandbox_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if sandbox_event is not None:
        renderer.render(sandbox_event)
    dm_event = default_mode_error_event(
        session, session_id, provider_name, session.baton_instance, session.agent_session_id
    )
    if dm_event is not None:
        renderer.render(dm_event)

    turn = TurnContext(session_id=session_id, provider=provider_name)
    stop_reason: str | None = None
    started = time.monotonic()

    try:
        async for event in session.prompt(turn, blocks):
            renderer.render(event)
            if event.event == EVENT_TURN_FINISHED:
                stop_reason = str(event.data.get("stop_reason"))
    except (RpcError, ConnectionError) as exc:
        renderer.line(f"agent communication failed: {exc}")
        return EXIT_TURN_ERROR
    except Exception as exc:
        renderer.line(f"probe run error: {type(exc).__name__}: {exc}")
        return EXIT_TURN_ERROR
    finally:
        await session.close()

    if stop_reason == "error":
        renderer.line(f"turn ended with error, took {time.monotonic() - started:.1f}s")
        return EXIT_TURN_ERROR

    cache.store(session_id, provider_name, session.agent_session_id)
    return EXIT_OK


def _binding_line(session_id: str, provider: str, resumed: str, agent_session_id: str) -> str:
    """Binding line."""
    if resumed == "new":
        return (
            f"[session] {session_id}: no binding found -> new (agent session: {agent_session_id})"
        )
    action_label = "resume" if resumed == "resume" else "load (replay suppressed)"
    return (
        f"[session] {session_id}: debug cache hit -> {action_label}"
        f" (agent session: {agent_session_id}, same as the previous turn)"
    )


def thought_level_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """Thought level error event."""
    reason = getattr(session, "thought_level_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "thought_level_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def model_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
    *,
    recoverable: bool = True,
) -> BatonEvent | None:
    """Model error event."""
    reason = getattr(session, "model_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "model_apply_failed", "message": reason, "recoverable": recoverable},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def sandbox_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """Sandbox error event."""
    reason = getattr(session, "sandbox_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "sandbox_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


def default_mode_error_event(
    session: Any,
    session_id: str,
    provider: str,
    baton_instance: str,
    agent_session_id: str,
) -> BatonEvent | None:
    """Default mode error event."""
    reason = getattr(session, "default_mode_apply_error", None)
    if not reason:
        return None
    return make_event(
        EVENT_ERROR,
        {"code": "default_mode_apply_failed", "message": reason, "recoverable": True},
        ctx_session_id=session_id,
        provider=provider,
        baton_instance=baton_instance,
        agent_session_id=agent_session_id,
    )


class _Renderer:
    """Renderer."""

    def __init__(self, stream: TextIO, fidelity: str, capabilities: str) -> None:
        self._stream: IO[str] = stream
        self._fidelity = fidelity
        self._capabilities = capabilities
        self._last_message_id: str | None = None
        self._line_dirty = False
        self._tool_seen: set[str] = set()
        self._tool_seen_terminal: set[str] = set()

    def line(self, text: str) -> None:
        """Line."""
        if self._line_dirty:
            self._piece("\n")
            self._line_dirty = False
        print(text, file=self._stream, flush=True)

    def render(self, event: BatonEvent) -> None:
        name = event.event
        data = event.data

        if name == EVENT_TURN_STARTED:
            self.line(
                f"[turn] start (fidelity {self._fidelity}, capabilities: {self._capabilities})"
            )
        elif name == EVENT_MESSAGE_CHUNK:
            self._render_chunk(event)
        elif name == EVENT_TOOL_CALL:
            self._render_tool_call(data)
        elif name == EVENT_PLAN:
            entries = data.get("entries") or []
            self.line(f"[plan] {len(entries)} items")
        elif name == EVENT_HUMAN_REQUEST:
            kind_label = "permission" if data.get("kind") == "permission" else "question"
            self.line(f"[human_request] {kind_label}: {data.get('title')}")
        elif name == EVENT_ERROR:
            self.line(f"[error] {data.get('code')}: {data.get('message')}")
        elif name == EVENT_TURN_FINISHED:
            duration = data.get("duration_ms")
            seconds = f"{duration / 1000:.1f}s" if isinstance(duration, (int, float)) else "?"
            open_calls = data.get("open_tool_calls") or []
            suffix = f" (open tool calls: {len(open_calls)})" if open_calls else ""
            self.line(
                f"[turn] finished stop_reason={data.get('stop_reason')} took {seconds}{suffix}"
            )

    def _render_chunk(self, event: BatonEvent) -> None:
        """Render chunk."""
        data = event.data
        message_id = data.get("message_id")
        if message_id != self._last_message_id:
            if self._line_dirty:
                self._piece("\n")
            self._piece(_ROLE_TAGS.get(data.get("role"), ""))
            self._last_message_id = message_id
            self._line_dirty = True
        content = data.get("content")
        if isinstance(content, dict) and content.get("type") == "text":
            self._piece(str(content.get("text", "")))
        else:
            block_type = content.get("type") if isinstance(content, dict) else "unknown"
            self._piece(f"[non-text block: {block_type}]\n")

    def _render_tool_call(self, data: dict) -> None:
        """Render tool call."""
        status = data.get("status")
        tool_call_id = str(data.get("tool_call_id"))
        terminal = status in (TOOL_STATUS_COMPLETED, TOOL_STATUS_FAILED, TOOL_STATUS_CANCELLED)
        if not terminal and tool_call_id in self._tool_seen:
            return
        if terminal and tool_call_id in self._tool_seen_terminal:
            return
        if terminal:
            self._tool_seen_terminal.add(tool_call_id)
        else:
            self._tool_seen.add(tool_call_id)
        targets = ", ".join(data.get("targets") or [])
        head = f"[tool_call] {data.get('title')} (action={data.get('action')}"
        if targets:
            head += f" -> {targets}"
        head += ")"
        if status == TOOL_STATUS_COMPLETED:
            self.line(f"{head}... completed")
        elif status == TOOL_STATUS_FAILED:
            self.line(f"{head}... failed")
        elif status == TOOL_STATUS_CANCELLED:
            self.line(f"{head}... cancelled")
        else:
            self.line(f"{head} started")

    def _piece(self, text: str) -> None:
        print(text, file=self._stream, end="", flush=True)


def probe_entry(args: argparse.Namespace) -> int:
    """Probe entry."""
    return asyncio.run(
        probe_main(
            provider_name=args.provider,
            session_id=args.session,
            workdir=args.workdir,
            prompt=args.prompt,
            fresh=bool(args.fresh),
            agent_cli=getattr(args, "agent", None),
            thought_level=getattr(args, "thought_level", None),
            model=getattr(args, "model", None),
            decline_mode_switch=getattr(args, "decline_mode_switch", True),
        )
    )


async def run_main(
    provider_name: str,
    session_id: str,
    workdir: str,
    server_url_cli: str | None,
    agent_cli: str | None = None,
    thought_level_cli: str | None = None,
    model_cli: str | None = None,
    conversation_cli: str | None = None,
    decline_mode_switch: bool = True,
    first_token_timeout_cli: float | None = None,
    event_gap_timeout_cli: float | None = None,
    new_session: bool = False,
) -> int:
    """Run main."""
    conversation = conversation_cli or "main"

    def out_print(text: str) -> None:
        print(text, file=sys.stdout, flush=True)

    configure_logging()
    logging.getLogger("baton.app").info(
        "run starting: provider=%s session=%s workdir=%s", provider_name, session_id, workdir
    )

    try:
        entry = prepare_entry(provider_name)
    except StartupCheckError as exc:
        out_print(f"startup check failed: {exc}")
        return exc.exit_code
    server_url = config_server_url(server_url_cli)
    if not server_url:
        out_print(
            "startup check failed: server address missing "
            "(--server-url or the BATON_SERVER_URL environment variable)"
        )
        return EXIT_STARTUP_CHECK

    auth_token = config_auth_token()

    no_response = NoResponsePolicy(
        first_token_seconds=first_token_timeout_cli,
        event_gap_seconds=event_gap_timeout_cli,
    )
    provider = build_provider(
        entry, decline_mode_switch=decline_mode_switch, no_response=no_response
    )
    try:
        await provider.start()
    except StartupCheckError as exc:
        out_print(f"startup check failed: {exc}")
        return exc.exit_code

    baton_instance = new_baton_instance()
    ctx = TurnContext(session_id=session_id, provider=provider_name, conversation=conversation)
    channel = WsChannel(
        server_url,
        session_id=session_id,
        provider=provider_name,
        baton_instance=baton_instance,
        buffer=EventBuffer(),
        auth_token=auth_token,
    )
    runner = TurnRunner(channel=channel, ctx=ctx, baton_instance=baton_instance)

    loop = asyncio.get_running_loop()
    holder: dict = {}
    parent_gone = asyncio.Event()

    def _on_sigterm() -> None:
        logging.getLogger("baton.app").info(
            "SIGTERM received: cancelling the running turn gracefully"
        )
        runner.request_cancel()

    install_sigterm(_on_sigterm, loop)

    def _on_parent_gone() -> None:

        logging.getLogger("baton.app").critical("parent process (server) died, baton exits now")
        session = holder.get("session")
        if session is not None:
            kill_child_sync(session)
        parent_gone.set()
        os._exit(EXIT_TURN_ERROR)

    set_pdeathsig()
    parent_watch = asyncio.create_task(watch_parent_die(_on_parent_gone, initial_ppid=os.getppid()))

    try:
        await runner.attach()
    except AttachRejected as exc:
        out_print(f"attach rejected: {exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED

    binding_state = {"written": False, "client": None}

    async def establish() -> AsyncIterator[BatonEvent]:
        managed_token_auth = managed_token_auth_enabled()
        client = BindingClient(server_url, auth_token=auth_token)
        binding_state["client"] = client

        logging.getLogger("baton.app").info(
            "establish: querying the session binding (provider=%s)", provider_name
        )
        if entry.mode == "exec":
            with contextlib.suppress(BindingHttpError):
                await client.get(session_id, provider_name, conversation)
            agent_session_id = None
        elif new_session:
            logging.getLogger("baton.app").info(
                "establish: --new-session given, skipping the binding query "
                "and starting a new agent session"
            )
            agent_session_id = None
        else:
            try:
                agent_session_id = await client.get(session_id, provider_name, conversation)
            except BindingHttpError as exc:
                yield make_event(
                    EVENT_ERROR,
                    {"code": "binding_query_failed", "message": str(exc), "recoverable": True},
                    ctx_session_id=session_id,
                    provider=provider_name,
                    baton_instance=baton_instance,
                )
                agent_session_id = None
        logging.getLogger("baton.app").info(
            "establish: opening the agent session (provider=%s)", provider_name
        )
        try:
            session = await provider.open_session(
                workdir,
                Binding(agent_session_id),
                agent=agent_cli,
                thought_level=thought_level_cli,
                model=model_cli,
            )
        except RpcError as exc:
            if managed_token_auth and provider_auth_rejected(exc):
                message = managed_provider_error_message(exc)
                yield make_event(
                    EVENT_ERROR,
                    {
                        "code": PROVIDER_AUTH_FAILED,
                        "message": message,
                        "recoverable": False,
                    },
                    ctx_session_id=session_id,
                    provider=provider_name,
                    baton_instance=baton_instance,
                )
                raise StartupCheckError(message) from exc
            raise
        holder["session"] = session
        logging.getLogger("baton.app").info(
            "establish: agent session opened (resumed=%s)", session.resumed
        )
        if entry.mode == "exec":
            capabilities = session.capability_summary()
        else:
            capabilities = session.agent_info.capability_summary()

        tl_event = thought_level_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if tl_event is not None:
            yield tl_event

        model_event = model_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
            recoverable=not managed_token_auth,
        )
        if model_event is not None:
            yield model_event
            if managed_token_auth:
                raise StartupCheckError("the managed provider rejected the selected model")

        if entry.mode != "exec" and session.resumed == "new" and session.agent_session_id:
            written = await client.put(
                session_id, provider_name, session.agent_session_id, conversation
            )
            binding_state["written"] = written
            if not written:
                yield make_event(
                    EVENT_ERROR,
                    {
                        "code": "binding_write_failed",
                        "message": "binding write-back failed (already retried)",
                        "recoverable": True,
                    },
                    ctx_session_id=session_id,
                    provider=provider_name,
                    baton_instance=baton_instance,
                    agent_session_id=session.agent_session_id,
                )

        sandbox_event = sandbox_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if sandbox_event is not None:
            yield sandbox_event
        dm_event = default_mode_error_event(
            session,
            session_id,
            provider_name,
            baton_instance,
            session.agent_session_id,
        )
        if dm_event is not None:
            yield dm_event
        yield make_event(
            EVENT_SESSION_STARTED,
            {
                "agent_session_id": session.agent_session_id,
                "fidelity": fidelity_of(entry),
                "capabilities": capabilities,
                "resumed": session.resumed,
            },
            ctx_session_id=session_id,
            provider=provider_name,
            baton_instance=baton_instance,
            agent_session_id=session.agent_session_id,
        )

        initial_title = getattr(session, "initial_title", None)
        title_info = initial_title() if callable(initial_title) else None
        if title_info:
            yield make_event(
                EVENT_SESSION_TITLE,
                {
                    "title": title_info.get("title"),
                    "source": title_info.get("source"),
                },
                ctx_session_id=session_id,
                provider=provider_name,
                baton_instance=baton_instance,
                agent_session_id=session.agent_session_id,
            )

    try:
        _cmd_id, blocks = await _guarded_pre_run(runner, establish())
    except AttachRejected as exc:
        out_print(f"attach rejected: {exc}")
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except StartupCheckError as exc:
        out_print(f"startup check failed: {exc}")
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_STARTUP_CHECK
    except (RpcError, ConnectionError) as exc:
        _log_session_failure(provider, exc)
        out_print(f"agent session setup failed: {exc}")
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_TURN_ERROR
    except _PreRunCancelled:
        logging.getLogger("baton.app").info(
            "turn cancelled before the agent started running, exiting (phase: pre-run)"
        )
        await runner.abort_cancelled()
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_OK
    except _PreRunTimedOut:
        phase = getattr(provider, "current_phase", None) or "unknown"
        logging.getLogger("baton.app").error(
            "pre-run phase (binding exchange + session setup + prompt wait) did not "
            "complete within %.0fs, giving up (phase: %s)",
            ESTABLISH_TIMEOUT_SECONDS,
            phase,
        )
        out_print(
            f"agent session setup failed: {STARTUP_TIMEOUT_STDOUT_MARKER} "
            f"{ESTABLISH_TIMEOUT_SECONDS:.0f}s, giving up (phase: {phase})"
        )
        await runner.abort_startup_timeout(ESTABLISH_TIMEOUT_SECONDS)
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)
        return EXIT_TURN_ERROR

    blocks = await translate_prompt_blocks(entry, provider_name, workdir, blocks)

    stop_reason: str
    try:
        stop_reason = await runner.run_turn(
            holder["session"], blocks, output_mode=entry.output_mode
        )
    except AttachRejected as exc:
        out_print(f"attach rejected: {exc}")
        await runner.finish()
        await _stop_parent_watch(parent_watch)
        return EXIT_ATTACH_REJECTED
    except BufferOverflow:
        logging.getLogger("baton.app").error("event buffer over the limit, giving up this turn")
        await runner.abort_overflow()
        stop_reason = "error"
    finally:
        await _shutdown(runner, holder)
        await _stop_parent_watch(parent_watch)

    if (
        entry.mode != "exec"
        and not binding_state["written"]
        and (session := holder.get("session")) is not None
        and getattr(session, "agent_session_id", "")
        and isinstance(binding_state["client"], BindingClient)
    ):
        with contextlib.suppress(BindingHttpError):
            await binding_state["client"].put(
                session_id, provider_name, session.agent_session_id, conversation
            )

    logging.getLogger("baton.app").info("turn finished: stop_reason=%s", stop_reason)
    return EXIT_OK if stop_reason != "error" else EXIT_TURN_ERROR


async def _pre_run(
    runner: TurnRunner, events: AsyncIterator[BatonEvent]
) -> tuple[str | None, list[dict]]:
    """Pre run."""
    await runner.establish(events)
    return await runner.wait_prompt()


async def _guarded_pre_run(
    runner: TurnRunner, events: AsyncIterator[BatonEvent]
) -> tuple[str | None, list[dict]]:
    """Run establish + wait_prompt under the cancel race and the deadline (Issue #229).

    Why the guard exists: an agent process that stays alive but never answers
    leaves open_session awaiting an RPC reply forever. session_started then
    never goes up, the server never sends the prompt, and both sides wait on
    each other while the turn shows running. The guard bounds this phase by
    ESTABLISH_TIMEOUT_SECONDS and lets a cancel (SIGTERM / cancel_turn)
    interrupt it. Cancelling the coroutine is enough for cleanup: providers
    close their agent child in open_session's except BaseException path.
    """
    pre_run = asyncio.create_task(_pre_run(runner, events))
    cancel = asyncio.create_task(runner.wait_cancel())
    try:
        done, _pending = await asyncio.wait(
            {pre_run, cancel},
            timeout=ESTABLISH_TIMEOUT_SECONDS,
            return_when=asyncio.FIRST_COMPLETED,
        )
        if pre_run in done:
            return pre_run.result()
        pre_run.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await pre_run
        if cancel in done:
            raise _PreRunCancelled
        raise _PreRunTimedOut
    finally:
        cancel.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cancel


def _log_session_failure(provider: object, exc: Exception) -> None:
    """Log session failure."""
    phase = getattr(provider, "current_phase", None) or "unknown phase"
    logging.getLogger("baton.app").error("agent session setup failed (phase: %s): %s", phase, exc)


async def _shutdown(runner: TurnRunner, holder: dict) -> None:
    """Shutdown."""
    session = holder.get("session")
    if session is not None:
        with contextlib.suppress(Exception):
            await session.close()
    with contextlib.suppress(Exception):
        await runner.finish()


async def _stop_parent_watch(parent_watch: asyncio.Task) -> None:
    """Stop parent watch."""
    parent_watch.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await parent_watch


def install_sigterm(handler: Callable[[], None], loop: asyncio.AbstractEventLoop) -> bool:
    """Install sigterm."""
    try:
        loop.add_signal_handler(signal.SIGTERM, handler)
        return True
    except (NotImplementedError, RuntimeError, OSError):
        return False


def run_entry(args: argparse.Namespace) -> int:
    """Run entry."""
    return asyncio.run(
        run_main(
            provider_name=args.provider,
            session_id=args.session,
            workdir=args.workdir,
            server_url_cli=args.server_url,
            agent_cli=getattr(args, "agent", None),
            thought_level_cli=getattr(args, "thought_level", None),
            model_cli=getattr(args, "model", None),
            conversation_cli=getattr(args, "conversation", None),
            decline_mode_switch=getattr(args, "decline_mode_switch", True),
            first_token_timeout_cli=getattr(args, "first_token_timeout", None),
            event_gap_timeout_cli=getattr(args, "event_gap_timeout", None),
            new_session=getattr(args, "new_session", False),
        )
    )


def doctor_entry(args: argparse.Namespace) -> int:
    """Doctor entry."""
    failures = 0
    print("== provider availability ==")
    for entry in sorted(CATALOG.values(), key=lambda e: e.name):
        probe = probe_install(entry)
        mark = "OK  " if probe.ok else "INFO"
        resolution = probe.binary
        if resolution is not None and resolution.path:
            where = f"{resolution.source} -> {resolution.path}"
        elif resolution is not None:
            where = f"executable not found (command: {entry.command})"
        elif probe.ok:
            where = probe.detail
        else:
            where = "unavailable (run with this provider fails with exit code 2)"
        print(f"[{mark}] {entry.name} ({entry.mode}): {where}")
        if resolution is not None and not resolution.path:
            for line in provider_binary_error(entry, resolution).splitlines():
                print(f"        {line}")

    print("== log directory writability ==")
    ok, detail = log_dir_writable()
    print(f"[{'OK  ' if ok else 'FAIL'}] {detail}")
    if not ok:
        failures += 1

    print("== server reachability ==")
    server_url = config_server_url(getattr(args, "server_url", None))
    if not server_url:
        print(
            "[SKIP] server address not configured (--server-url / BATON_SERVER_URL) "
            "-- required by run mode"
        )
    else:
        try:
            resp = httpx.get(
                f"{server_url.rstrip('/')}/sessions/__doctor__/providers/__doctor__/binding",
                timeout=3.0,
            )
            reachable = resp.status_code < 500
            detail = f"HTTP {resp.status_code}"
        except httpx.HTTPError as exc:
            reachable = False
            detail = str(exc)
        print(f"[{'OK  ' if reachable else 'FAIL'}] {server_url} ({detail})")
        if not reachable:
            failures += 1

    print(f"== result: {'all passed' if failures == 0 else f'{failures} failed'} ==")
    return EXIT_OK if failures == 0 else 1


def providers_list_entry(as_json: bool = False) -> int:
    """Providers list entry."""
    entries = sorted(CATALOG.values(), key=lambda e: e.name)
    if as_json:
        rows = []
        for entry in entries:
            probe = probe_install(entry)
            rows.append(
                {
                    "name": entry.name,
                    "mode": entry.mode,
                    "command": entry.command,
                    "available": probe.ok,
                    "source": probe.binary.source if probe.binary else "",
                    "path": (probe.binary.path if probe.binary else "") or probe.detail,
                }
            )
        print(json.dumps({"providers": rows}, ensure_ascii=False))
        return EXIT_OK
    width = max([len(e.name) for e in entries] + [4])
    print(f"{'NAME'.ljust(width)}  MODE  COMMAND     AVAILABLE")
    for entry in entries:
        probe = probe_install(entry)
        where = (
            probe.detail
            if probe.ok
            else f"unavailable ({probe.detail}; startup check failed, exit code 2)"
        )
        print(f"{entry.name.ljust(width)}  {entry.mode:<5}  {entry.command:<10}  {where}")
    return EXIT_OK


METADATA_DEADLINE_SECONDS = 20.0


def metadata_sandbox_dir() -> Path:
    """Metadata sandbox dir."""
    path = default_root() / "metadata-sandbox"
    path.mkdir(parents=True, exist_ok=True)
    return path


async def _collect_provider(
    entry: ProviderEntry,
    cwd: str,
    scope: Scope,
    *,
    deadline_seconds: float,
) -> ProviderMetadata:
    """Collect provider."""
    name = entry.name
    started = time.monotonic()
    deadline_at = started + deadline_seconds
    try:
        collectors = build_metadata_collectors(entry)
    except StartupCheckError as exc:
        return make_failure(name, "startup_check_failed", str(exc))

    primary, supplements = collectors[0], collectors[1:]

    async def _run(channel_collector: MetadataCollector) -> ChannelResult:
        remaining = deadline_at - time.monotonic()
        return await asyncio.wait_for(channel_collector.collect(cwd), timeout=max(remaining, 0.01))

    try:
        primary_result = await _run(primary)
    except TimeoutError:
        return make_failure(
            name,
            "deadline_exceeded",
            f"primary channel {primary.channel} passed the total deadline "
            f"({deadline_seconds}s), collection stopped",
        )
    except MetadataCollectError as exc:
        return make_failure(name, exc.code, exc.message)

    degraded_warnings: list[str] = []
    supplement_results: list[ChannelResult] = []
    for supplement in supplements:
        if deadline_at - time.monotonic() <= 0:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} passed the total deadline "
                f"({deadline_seconds}s), skipped"
            )
            continue
        try:
            supplement_results.append(await _run(supplement))
        except TimeoutError:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} passed the total deadline "
                f"({deadline_seconds}s), skipped"
            )
        except MetadataCollectError as exc:
            degraded_warnings.append(
                f"supplement channel {supplement.channel} not usable, degraded: {exc.message}"
            )

    merged = merge_results(
        name,
        primary_result,
        supplement_results,
        scope=scope,
        duration_ms=int((time.monotonic() - started) * 1000),
    )
    merged.warnings.extend(degraded_warnings)
    return merged


def _emit_metadata_output(results: list[ProviderMetadata], as_json: bool, stream: TextIO) -> None:
    """Emit metadata output."""
    text = render_json(results) if as_json else "\n\n".join(render_human(item) for item in results)
    print(text, file=stream, flush=True)


async def metadata_main(
    provider_name: str | None,
    workdir: str | None,
    as_json: bool,
    out: TextIO | None = None,
    *,
    deadline_seconds: float = METADATA_DEADLINE_SECONDS,
) -> int:
    """Metadata main."""
    stream = out if out is not None else sys.stdout

    if workdir is not None:
        cwd = str(Path(workdir).resolve())
        scope = Scope(mode=SCOPE_PROJECT, workdir=cwd)
    else:
        cwd = str(metadata_sandbox_dir())
        scope = Scope(mode=SCOPE_GLOBAL, workdir=None)

    names = [provider_name] if provider_name is not None else sorted(CATALOG)
    results: list[ProviderMetadata] = []
    exit_code = EXIT_OK

    for name in names:
        try:
            entry = prepare_entry(name)
        except StartupCheckError as exc:
            if provider_name is not None:
                if as_json:
                    _emit_metadata_output(
                        [make_failure(name, "startup_check_failed", str(exc))], True, stream
                    )
                else:
                    print(f"startup check failed: {exc}", file=stream, flush=True)
                return EXIT_STARTUP_CHECK
            results.append(make_failure(name, "startup_check_failed", str(exc)))
            continue

        if not entry.metadata_collectors:
            failure = make_failure(
                name,
                "metadata_not_supported",
                f"provider {name} declares no metadata collection channel (metadata not supported)",
            )
            if provider_name is not None:
                if as_json:
                    _emit_metadata_output([failure], True, stream)
                else:
                    print(f"startup check failed: {failure.error_message}", file=stream, flush=True)
                return EXIT_STARTUP_CHECK
            results.append(failure)
            continue

        meta = await _collect_provider(entry, cwd, scope, deadline_seconds=deadline_seconds)
        results.append(meta)
        if provider_name is not None and not meta.ok:
            exit_code = EXIT_TURN_ERROR

    for meta in results:
        meta.config_layout = config_layout_json(meta.provider)

    _emit_metadata_output(results, as_json, stream)
    return exit_code


def metadata_entry(args: argparse.Namespace) -> int:
    """Metadata entry."""
    return asyncio.run(
        metadata_main(
            provider_name=args.provider,
            workdir=args.workdir,
            as_json=bool(args.json),
        )
    )


def sync_entry(args: argparse.Namespace) -> int:
    """Sync entry."""
    import json

    from baton.provision import SyncError, load_manifest, render_sync_human, run_sync

    stream = sys.stdout
    try:
        manifest, base_dir = load_manifest(args.manifest)
        result, any_failed = run_sync(
            manifest,
            base_dir,
            provider_filter=list(args.provider) if args.provider else None,
            dry_run=bool(args.dry_run),
            home=args.home,
        )
    except SyncError as exc:
        print(f"invalid manifest: {exc}", file=sys.stderr, flush=True)
        return EXIT_STARTUP_CHECK
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2), file=stream, flush=True)
    else:
        print(render_sync_human(result), file=stream, flush=True)
    return EXIT_TARGET_FAILED if any_failed else EXIT_OK
