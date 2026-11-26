"""Acp collector module."""

from __future__ import annotations

import asyncio
import contextlib

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    ThoughtLevelEntry,
    normalize_text,
)
from baton.providers.acp.handshake import extract_agent_info, request_initialize
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport

CHANNEL_ACP = "acp"


DEFAULT_TIMEOUT_SECONDS = 10.0

_CLOSE_TIMEOUT_SECONDS = 2.0


COMMAND_NOTIFICATION_GRACE_SECONDS = 1.5


class AcpMetadataCollector:
    """Acp Metadata Collector."""

    channel = CHANNEL_ACP

    def __init__(
        self, entry: ProviderEntry, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds
        self._transport: AgentTransport | None = None

    @property
    def transport(self) -> AgentTransport | None:
        """Transport."""
        return self._transport

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        command_updates: list[dict] = []

        def on_notification(method: str, params: dict) -> None:

            if method != "session/update":
                return
            update = params.get("update")
            if (
                isinstance(update, dict)
                and update.get("sessionUpdate") == "available_commands_update"
            ):
                command_updates.append(update)

        transport = AgentTransport(
            command=self._entry.command,
            args=list(getattr(self._entry, "metadata_acp_args", None) or self._entry.args),
            cwd=cwd,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        self._transport = transport
        rpc = RpcConnection(
            transport=transport,
            notification_handler=on_notification,
            server_request_handler=None,
        )
        session_id: str | None = None
        try:
            await rpc.start()
            raw_init = await asyncio.wait_for(
                request_initialize(rpc), timeout=self._timeout_seconds
            )
            agent_info = extract_agent_info(raw_init)

            auth_method = getattr(self._entry, "auth_method", None)
            if auth_method:
                await asyncio.wait_for(
                    rpc.request("authenticate", {"methodId": auth_method}),
                    timeout=self._timeout_seconds,
                )
            result = await asyncio.wait_for(
                rpc.request("session/new", {"cwd": cwd, "mcpServers": []}),
                timeout=self._timeout_seconds,
            )
            session_id = str(result.get("sessionId") or "")
            if not command_updates:
                await asyncio.sleep(COMMAND_NOTIFICATION_GRACE_SECONDS)
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"ACP primary channel failed: {exc}"
            ) from exc
        finally:
            await _close(rpc, session_id)

        models, agents, thought_levels = _parse_config_options(result.get("configOptions"))
        return ChannelResult(
            channel=self.channel,
            models=models,
            agents=agents,
            commands=self._parse_commands(command_updates),
            thought_levels=thought_levels,
            agent_name=agent_info.agent_name,
            agent_version=agent_info.agent_version,
        )

    def _parse_commands(self, command_updates: list[dict]) -> list[CommandEntry]:
        """Parse ACP command notifications.

        Provider-specific ACP collectors may override this classification hook
        without changing the generic ACP collection sequence.
        """
        return _parse_commands(command_updates)


async def _close(rpc: RpcConnection, session_id: str | None) -> None:
    """Close."""
    if session_id:
        with contextlib.suppress(Exception):
            await asyncio.wait_for(
                rpc.request("session/close", {"sessionId": session_id}),
                timeout=_CLOSE_TIMEOUT_SECONDS,
            )
    await rpc.close()


def _parse_config_options(
    config_options: object,
) -> tuple[list[ModelEntry], list[AgentEntry], list[ThoughtLevelEntry]]:
    """Parse config options."""
    models: list[ModelEntry] = []
    agents: list[AgentEntry] = []
    thought_levels: list[ThoughtLevelEntry] = []
    if not isinstance(config_options, list):
        return models, agents, thought_levels
    for group in config_options:
        if not isinstance(group, dict):
            continue
        category = group.get("category")
        if category not in ("model", "mode", "thought_level"):
            continue
        options = group.get("options")
        if not isinstance(options, list):
            continue
        current_value = group.get("currentValue")
        for item in options:
            if not isinstance(item, dict):
                continue
            value = item.get("value")
            if not isinstance(value, str) or not value:
                continue
            is_default = value == current_value
            raw_name = item.get("name")
            name = (
                normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
            )
            if category == "model":
                provider_id, _, model_id = value.rpartition("/")
                models.append(
                    ModelEntry(
                        id=value,
                        provider_id=provider_id or value,
                        model_id=model_id or value,
                        name=name or model_id or value,
                        default=is_default,
                    )
                )
            elif category == "thought_level":
                thought_levels.append(
                    ThoughtLevelEntry(value=value, name=name or value, default=is_default)
                )
            else:
                raw_description = item.get("description")
                agents.append(
                    AgentEntry(
                        id=value,
                        name=name or value,
                        kind=AGENT_KIND_PRIMARY,
                        description=normalize_text(raw_description)
                        if isinstance(raw_description, str)
                        else "",
                        default=True if is_default else None,
                    )
                )
    return models, agents, thought_levels


def _parse_commands(command_updates: list[dict]) -> list[CommandEntry]:
    """Parse commands."""
    commands: list[CommandEntry] = []
    for update in command_updates:
        if not isinstance(update, dict):
            continue
        items = update.get("commands")
        if not isinstance(items, list):
            items = update.get("availableCommands")
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            raw_name = item.get("name")
            if not isinstance(raw_name, str) or not raw_name:
                continue
            raw_description = item.get("description")
            commands.append(
                CommandEntry(
                    name=normalize_text(raw_name),
                    description=normalize_text(raw_description)
                    if isinstance(raw_description, str)
                    else "",
                )
            )
    return commands
