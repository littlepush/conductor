"""Collect Pi metadata through its native RPC mode."""

from __future__ import annotations

import asyncio
import contextlib

from baton.catalog import ProviderEntry, provider_binary_error, resolve_provider_binary
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    ChannelResult,
    CommandEntry,
    ModelEntry,
    SkillEntry,
    ThoughtLevelEntry,
    normalize_text,
    truncate_for_display,
)
from baton.providers.acp.transport import AgentTransport
from baton.providers.pi.rpc import PiProtocolError, PiRpcConnection, PiRpcError

CHANNEL_PI_RPC = "pi-rpc"


class PiRpcCollector:
    """Read models, thinking levels, commands, and skills from a temporary Pi process."""

    channel = CHANNEL_PI_RPC

    def __init__(self, entry: ProviderEntry) -> None:
        self._entry = entry

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect public Pi metadata without creating session history."""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                provider_binary_error(self._entry, resolution),
            )
        version = await _version(resolution.path)
        rpc: PiRpcConnection
        transport = AgentTransport(
            command=resolution.path,
            args=[*self._entry.args, "--no-session"],
            cwd=cwd,
            on_line=lambda message: rpc.handle_message(message),
            on_malformed=lambda raw: rpc.handle_malformed(raw),
            on_exit=lambda code: rpc.handle_exit(code),
            on_overlong=lambda limit: rpc.handle_overlong_line(limit),
        )
        rpc = PiRpcConnection(transport)
        try:
            await rpc.start()
            state = await rpc.request("get_state")
            model_data = await rpc.request("get_available_models")
            command_data = await rpc.request("get_commands")
            models, thought_levels, warnings = await self._models(rpc, state, model_data)
            skills, commands = _commands(command_data.get("commands"))
        except (OSError, ConnectionError, PiRpcError, PiProtocolError) as exc:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"Pi primary channel failed while reading {getattr(exc, 'command', 'RPC data')}",
            ) from exc
        finally:
            await rpc.close()
        if not models:
            warnings.append(
                "model list is empty: Pi returned no configured models or no models are available"
            )
        return ChannelResult(
            channel=self.channel,
            models=models,
            skills=skills,
            commands=commands,
            thought_levels=thought_levels,
            agent_name="pi",
            agent_version=version,
            warnings=warnings,
        )

    async def _models(
        self,
        rpc: PiRpcConnection,
        state: dict,
        model_data: dict,
    ) -> tuple[list[ModelEntry], list[ThoughtLevelEntry], list[str]]:
        raw_models = model_data.get("models")
        initial = state.get("model") if isinstance(state.get("model"), dict) else {}
        initial_provider = initial.get("provider")
        initial_id = initial.get("id")
        initial_key = (
            f"{initial_provider}/{initial_id}"
            if isinstance(initial_provider, str) and isinstance(initial_id, str)
            else ""
        )
        initial_level = state.get("thinkingLevel")
        models: list[ModelEntry] = []
        warnings: list[str] = []
        initial_levels: list[str] = []
        for item in raw_models if isinstance(raw_models, list) else []:
            if not isinstance(item, dict):
                continue
            provider_id = item.get("provider")
            model_id = item.get("id")
            if not isinstance(provider_id, str) or not provider_id:
                continue
            if not isinstance(model_id, str) or not model_id:
                continue
            key = f"{provider_id}/{model_id}"
            levels: list[str] = []
            try:
                await rpc.request("set_model", provider=provider_id, modelId=model_id)
                level_data = await rpc.request("get_available_thinking_levels")
                raw_levels = level_data.get("levels")
                if isinstance(raw_levels, list):
                    levels = [value for value in raw_levels if isinstance(value, str) and value]
            except (PiRpcError, ConnectionError, PiProtocolError):
                warnings.append(f"thinking levels could not be read for model {key}")
            name = item.get("name")
            models.append(
                ModelEntry(
                    id=key,
                    provider_id=provider_id,
                    model_id=model_id,
                    name=normalize_text(name) if isinstance(name, str) and name else model_id,
                    default=key == initial_key,
                    variants=levels,
                )
            )
            if key == initial_key:
                initial_levels = levels
        if initial_key:
            with contextlib.suppress(PiRpcError, ConnectionError, PiProtocolError):
                await rpc.request(
                    "set_model", provider=str(initial_provider), modelId=str(initial_id)
                )
                if isinstance(initial_level, str) and initial_level:
                    await rpc.request("set_thinking_level", level=initial_level)
        thought_levels = [
            ThoughtLevelEntry(
                value=value,
                name=value,
                default=value == initial_level,
            )
            for value in initial_levels
        ]
        return models, thought_levels, warnings


def _commands(items: object) -> tuple[list[SkillEntry], list[CommandEntry]]:
    skills: list[SkillEntry] = []
    commands: list[CommandEntry] = []
    seen_skills: set[str] = set()
    seen_commands: set[str] = set()
    for item in items if isinstance(items, list) else []:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        if not isinstance(name, str) or not name:
            continue
        description = item.get("description")
        public_description = (
            truncate_for_display(normalize_text(description))
            if isinstance(description, str)
            else ""
        )
        if item.get("source") == "skill" and name.startswith("skill:"):
            skill_name = normalize_text(name.removeprefix("skill:"))
            if skill_name and skill_name not in seen_skills:
                seen_skills.add(skill_name)
                skills.append(
                    SkillEntry(
                        id=skill_name,
                        name=skill_name,
                        description=public_description,
                    )
                )
        elif item.get("source") in ("extension", "prompt"):
            command_name = normalize_text(name.removeprefix("/"))
            if command_name and command_name not in seen_commands:
                seen_commands.add(command_name)
                commands.append(CommandEntry(name=command_name, description=public_description))
    return skills, commands


async def _version(command: str) -> str | None:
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
    value = stdout.decode("utf-8", errors="replace").strip()
    return value or None
