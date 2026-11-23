"""TraeX model catalog supplement from ``traex debug models``."""

from __future__ import annotations

import asyncio
import contextlib
import json

from baton.catalog import ProviderEntry, provider_binary_error, resolve_provider_binary
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import ChannelResult, ModelEntry, normalize_text

CHANNEL_TRAEX_MODELS = "traex-models"
DEFAULT_TIMEOUT_SECONDS = 15.0
TRAE_PROVIDER_ID = "trae"


class TraexModelsCollector:
    """Collect exact model variants from the TraeX runtime catalog."""

    channel = CHANNEL_TRAEX_MODELS

    def __init__(
        self, entry: ProviderEntry, timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._entry = entry
        self._timeout_seconds = timeout_seconds

    async def collect(self, cwd: str) -> ChannelResult:
        """Run the read-only model catalog command and parse its JSON output."""
        resolution = resolve_provider_binary(self._entry)
        if not resolution.path:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                provider_binary_error(self._entry, resolution),
            )
        process: asyncio.subprocess.Process | None = None
        try:
            process = await asyncio.create_subprocess_exec(
                resolution.path,
                "debug",
                "models",
                cwd=cwd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=self._timeout_seconds
            )
        except asyncio.CancelledError:
            await _stop_process(process)
            raise
        except (OSError, TimeoutError) as exc:
            await _stop_process(process)
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"TraeX model catalog failed: {exc}",
            ) from exc
        if process.returncode != 0:
            detail = stderr.decode("utf-8", errors="replace").strip()
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"TraeX model catalog exited with code {process.returncode}: {detail}",
            )
        try:
            payload = json.loads(stdout)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"TraeX model catalog returned invalid JSON: {exc}",
            ) from exc
        models = payload.get("models") if isinstance(payload, dict) else None
        return ChannelResult(
            channel=self.channel,
            models=[entry for item in models if (entry := _parse_model(item)) is not None]
            if isinstance(models, list)
            else [],
        )


def _parse_model(item: object) -> ModelEntry | None:
    """Parse one TraeX debug catalog model."""
    if not isinstance(item, dict):
        return None
    config_name = item.get("config_name")
    if not isinstance(config_name, str) or not config_name:
        return None
    slug = item.get("slug")
    levels = item.get("supported_reasoning_levels")
    variants: list[str] = []
    if isinstance(levels, list):
        for level in levels:
            effort = level.get("effort") if isinstance(level, dict) else level
            if isinstance(effort, str) and effort and effort != "ultra" and effort not in variants:
                variants.append(effort)
    return ModelEntry(
        id=config_name,
        provider_id=TRAE_PROVIDER_ID,
        model_id=config_name,
        name=normalize_text(slug) if isinstance(slug, str) and slug else config_name,
        variants=variants,
    )


async def _stop_process(process: asyncio.subprocess.Process | None) -> None:
    """Kill and reap a model subprocess after timeout or outer cancellation."""
    if process is None or process.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError):
        process.kill()
    with contextlib.suppress(ProcessLookupError):
        await process.wait()
