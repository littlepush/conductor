"""Collector module."""

from __future__ import annotations

from typing import Protocol

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.model import ChannelResult


class MetadataCollectError(Exception):
    """Metadata Collect Error."""

    def __init__(self, channel: str, code: str, message: str) -> None:
        self.channel = channel
        self.code = code
        self.message = message
        super().__init__(f"[{channel}] {code}: {message}")


class MetadataCollector(Protocol):
    """Metadata Collector."""

    channel: str

    async def collect(self, cwd: str) -> ChannelResult:
        """Collect."""
        ...


def build_metadata_collectors(entry: ProviderEntry) -> list[MetadataCollector]:
    """Build metadata collectors."""
    channels = getattr(entry, "metadata_collectors", ())
    if not channels:
        raise StartupCheckError(
            f"provider {entry.name} declares no metadata collection channel "
            "(metadata not supported)"
        )
    return [_build_collector(entry, str(channel)) for channel in channels]


def _build_collector(entry: ProviderEntry, channel: str) -> MetadataCollector:
    """Build collector."""
    if channel == "acp":
        from baton.metadata.acp_collector import AcpMetadataCollector

        return AcpMetadataCollector(entry)
    if channel == "opencode-server":
        from baton.metadata.opencode_server import OpencodeServerCollector

        return OpencodeServerCollector(entry)
    if channel == "zcode-rpc":
        from baton.metadata.zcode_rpc import ZcodeRpcCollector

        return ZcodeRpcCollector(entry)
    if channel == "zcode-fs":
        from baton.metadata.zcode_fs import ZcodeFsCollector

        return ZcodeFsCollector(entry)
    if channel == "kimi-fs":
        from baton.metadata.kimi_fs import KimiFsCollector

        return KimiFsCollector(entry)
    if channel == "cursor-fs":
        from baton.metadata.cursor_fs import CursorFsCollector

        return CursorFsCollector(entry)
    if channel == "codex-rpc":
        from baton.metadata.codex_rpc import CodexRpcCollector

        return CodexRpcCollector(entry)
    if channel == "pi-rpc":
        from baton.metadata.pi_rpc import PiRpcCollector

        return PiRpcCollector(entry)
    if channel == "traex-acp":
        from baton.metadata.traex_acp import TraexAcpCollector

        return TraexAcpCollector(entry)
    if channel == "traex-models":
        from baton.metadata.traex_models import TraexModelsCollector

        return TraexModelsCollector(entry)
    raise StartupCheckError(
        f"provider {entry.name} declares an unknown or unimplemented metadata "
        f"collection channel: {channel}"
    )
