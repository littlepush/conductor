"""Zcode rpc module."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from pathlib import Path

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AgentEntry,
    ChannelResult,
    ModelEntry,
    ThoughtLevelEntry,
    parse_named_commands,
)
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport
from baton.providers.zcode.account import push_account_config
from baton.providers.zcode.disk_models import _default_home
from baton.providers.zcode.modes import DEFAULT_MODE, MODE_VOCABULARY, mode_display
from baton.providers.zcode.resolve import BUILTIN_PROVIDER_ENV, ZcodeLaunch, resolve_launch

CHANNEL_ZCODE_RPC = "zcode-rpc"


DEFAULT_TIMEOUT_SECONDS = 10.0


AccountPusher = Callable[[RpcConnection, str | None, Path], Awaitable[bool]]


_EMPTY_MODELS_WARNING = (
    "model list is empty: the account snapshot push did not take effect, "
    "or this machine has no usable models (no logged-in plan and no "
    "third-party provider)"
)


class ZcodeRpcCollector:
    """Zcode Rpc Collector."""

    channel = CHANNEL_ZCODE_RPC

    def __init__(
        self,
        entry: ProviderEntry,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        launch_resolver: object | None = None,
        account_pusher: AccountPusher | None = None,
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds

        self._launch_resolver = launch_resolver if launch_resolver is not None else resolve_launch

        self._account_pusher = account_pusher if account_pusher is not None else push_account_config

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        launch: ZcodeLaunch = self._launch_resolver()  # type: ignore[assignment]
        builtin_path = launch.env.get(BUILTIN_PROVIDER_ENV)
        home = Path(_default_home())
        transport = AgentTransport(
            command=launch.argv[0],
            args=launch.argv[1:],
            cwd=cwd,
            env=launch.env or None,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: None,
            server_request_handler=None,
            omit_jsonrpc=True,
        )
        try:
            await rpc.start()

            await asyncio.wait_for(
                self._account_pusher(rpc, builtin_path, home),
                timeout=self._timeout_seconds,
            )
            result = await asyncio.wait_for(
                rpc.request(
                    "session/create",
                    {
                        "workspace": {"workspacePath": cwd, "workspaceKey": cwd},
                        "mode": DEFAULT_MODE,
                    },
                ),
                timeout=self._timeout_seconds,
            )
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"zcode primary channel failed: {exc}"
            ) from exc
        finally:
            await rpc.close()

        settings = result.get("settings") if isinstance(result, dict) else None
        models, thought_levels = _parse_models(settings)
        return ChannelResult(
            channel=self.channel,
            models=models,
            agents=_parse_agents(settings),
            commands=parse_named_commands(
                result.get("slashCommands") if isinstance(result, dict) else None
            ),
            thought_levels=thought_levels,
            agent_name="zcode",
            warnings=[] if isinstance(models, list) and models else [_EMPTY_MODELS_WARNING],
        )


def _parse_models(settings: object) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
    """Parse models."""
    models: list[ModelEntry] = []
    thought_levels: list[ThoughtLevelEntry] = []
    if not isinstance(settings, dict):
        return models, thought_levels
    model = settings.get("model")
    if not isinstance(model, dict):
        return models, thought_levels
    current = model.get("current")
    current_ref = (
        (current.get("providerId"), current.get("modelId")) if isinstance(current, dict) else None
    )
    available = model.get("available")
    if not isinstance(available, list):
        return models, thought_levels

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
        reasoning = item.get("reasoning")
        levels: list[str] = []
        default_level = ""
        if isinstance(reasoning, dict):
            default_level = (
                reasoning.get("defaultLevel")
                if isinstance(reasoning.get("defaultLevel"), str)
                else ""
            )
            raw_levels = reasoning.get("levels")
            if isinstance(raw_levels, list):
                for level in raw_levels:
                    if (
                        isinstance(level, dict)
                        and isinstance(level.get("value"), str)
                        and level["value"]
                    ):
                        levels.append(level["value"])
        models.append(
            ModelEntry(
                id=f"{provider_id}/{model_id}",
                provider_id=provider_id,
                model_id=model_id,
                name=model_id,
                variants=levels,
                default=bool(current_ref and current_ref == (provider_id, model_id)),
            )
        )

        if current_ref and current_ref == (provider_id, model_id) and levels:
            thought_current = settings.get("thoughtLevel")
            thought_current_value = (
                thought_current.get("current")
                if isinstance(thought_current, dict)
                and isinstance(thought_current.get("current"), str)
                else ""
            )
            for value in levels:
                thought_levels.append(
                    ThoughtLevelEntry(
                        value=value,
                        name=value,
                        default=value in (default_level, thought_current_value),
                    )
                )
    return models, thought_levels


def _parse_agents(settings: object) -> list[AgentEntry]:
    """Parse agents."""
    current_mode = ""
    if isinstance(settings, dict):
        mode = settings.get("mode")
        if isinstance(mode, dict) and isinstance(mode.get("current"), str):
            current_mode = mode["current"]
    return [
        AgentEntry(
            id=mode_id,
            name=mode_display(mode_id),
            kind=AGENT_KIND_PRIMARY,
            description="",
            default=True if mode_id == current_mode else None,
        )
        for mode_id in MODE_VOCABULARY
    ]
