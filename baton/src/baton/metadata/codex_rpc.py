"""Codex rpc module."""

from __future__ import annotations

import asyncio

from baton.catalog import ProviderEntry, provider_binary_error, resolve_provider_binary
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    ChannelResult,
    ModelEntry,
    SkillEntry,
    ThoughtLevelEntry,
    normalize_text,
)
from baton.providers.acp.rpc import RpcConnection, RpcError
from baton.providers.acp.transport import AgentTransport

CHANNEL_CODEX_RPC = "codex-rpc"


DEFAULT_TIMEOUT_SECONDS = 10.0


CODEX_PROVIDER_ID = "openai"


_SKILLS_PAGE_LIMIT = 100


class CodexRpcCollector:
    """Codex Rpc Collector."""

    channel = CHANNEL_CODEX_RPC

    def __init__(
        self, entry: ProviderEntry, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                provider_binary_error(self._entry, resolution),
            )
        transport = AgentTransport(
            command=resolution.path,
            args=list(self._entry.args),
            cwd=cwd,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
        )
        rpc = RpcConnection(
            transport=transport,
            notification_handler=lambda method, params: None,
            server_request_handler=None,
        )
        try:
            await rpc.start()
            init_result = await asyncio.wait_for(
                rpc.request(
                    "initialize",
                    {
                        "clientInfo": {
                            "name": "baton",
                            "title": "baton",
                            "version": _baton_version(),
                        }
                    },
                ),
                timeout=self._timeout_seconds,
            )
            await rpc.notify("initialized", {})
            models, thought_levels = await self._collect_models(rpc)
            skills = await self._collect_skills(rpc, cwd)
        except (RpcError, ConnectionError, OSError, TimeoutError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"codex primary channel failed: {exc}"
            ) from exc
        finally:
            await rpc.close()

        return ChannelResult(
            channel=self.channel,
            models=models,
            skills=skills,
            thought_levels=thought_levels,
            agent_name="codex",
            agent_version=_user_agent_version(init_result),
            warnings=(
                []
                if models
                else [
                    "model list is empty: model/list returned no data "
                    "(not logged in or no models available)"
                ]
            ),
        )

    async def _collect_models(
        self, rpc: RpcConnection
    ) -> tuple[list[ModelEntry], list[ThoughtLevelEntry]]:
        """Collect models."""
        models: list[ModelEntry] = []
        thought_levels: list[ThoughtLevelEntry] = []
        cursor: str | None = None
        for _ in range(_MAX_MODEL_PAGES):
            params: dict = {}
            if cursor:
                params["cursor"] = cursor
            result = await asyncio.wait_for(
                rpc.request("model/list", params), timeout=self._timeout_seconds
            )
            data = result.get("data") if isinstance(result, dict) else None
            if isinstance(data, list):
                for item in data:
                    entry = _parse_model(item)
                    if entry is not None:
                        models.append(entry)
                    levels = _parse_efforts(item)
                    if levels is not None and not thought_levels:
                        thought_levels = levels
            next_cursor = result.get("nextCursor") if isinstance(result, dict) else None
            if not isinstance(next_cursor, str) or not next_cursor:
                break
            cursor = next_cursor
        return models, thought_levels

    async def _collect_skills(self, rpc: RpcConnection, cwd: str) -> list[SkillEntry]:
        """Collect skills."""
        result = await asyncio.wait_for(
            rpc.request("skills/list", {"cwds": [cwd]}), timeout=self._timeout_seconds
        )
        skills: list[SkillEntry] = []
        data = result.get("data") if isinstance(result, dict) else None
        if not isinstance(data, list):
            return skills
        for group in data:
            if not isinstance(group, dict):
                continue
            group_cwd = group.get("cwd")
            if isinstance(group_cwd, str) and group_cwd and group_cwd != cwd and len(data) > 1:
                continue
            items = group.get("skills")
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                name = item.get("name")
                if not isinstance(name, str) or not name:
                    continue
                description = item.get("description")
                skills.append(
                    SkillEntry(
                        id=normalize_text(name),
                        name=normalize_text(name),
                        description=normalize_text(description)
                        if isinstance(description, str)
                        else "",
                    )
                )
        return skills


_MAX_MODEL_PAGES = 100


def _baton_version() -> str:
    """Baton version."""
    from baton import __version__

    return __version__


def _user_agent_version(init_result: dict) -> str | None:
    """User agent version."""
    import re

    user_agent = str(init_result.get("userAgent") or "") if isinstance(init_result, dict) else ""
    match = re.search(r"/(\d+\.\d+\.\d+\S*)", user_agent)
    return match.group(1) if match else None


def _parse_model(item: object) -> ModelEntry | None:
    """Parse model."""
    if not isinstance(item, dict):
        return None
    model_id = item.get("id")
    if not isinstance(model_id, str) or not model_id:
        return None
    name = item.get("displayName")
    default = item.get("isDefault") is True
    variants: list[str] = []
    efforts = item.get("supportedReasoningEfforts")
    if isinstance(efforts, list):
        for effort in efforts:
            if isinstance(effort, dict) and isinstance(effort.get("reasoningEffort"), str):
                variants.append(effort["reasoningEffort"])
    return ModelEntry(
        id=f"{CODEX_PROVIDER_ID}/{model_id}",
        provider_id=CODEX_PROVIDER_ID,
        model_id=model_id,
        name=normalize_text(name) if isinstance(name, str) and name else model_id,
        default=default,
        variants=variants,
    )


def _parse_efforts(item: object) -> list[ThoughtLevelEntry] | None:
    """Parse efforts."""
    if not isinstance(item, dict) or item.get("isDefault") is not True:
        return None
    efforts = item.get("supportedReasoningEfforts")
    if not isinstance(efforts, list):
        return None
    default_effort = item.get("defaultReasoningEffort")
    levels: list[ThoughtLevelEntry] = []
    for effort in efforts:
        if not isinstance(effort, dict):
            continue
        value = effort.get("reasoningEffort")
        if not isinstance(value, str) or not value:
            continue
        description = effort.get("description")
        levels.append(
            ThoughtLevelEntry(
                value=value,
                name=normalize_text(description) if isinstance(description, str) else value,
                default=value == default_effort,
            )
        )
    return levels or None
