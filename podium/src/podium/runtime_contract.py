"""Managed container runtime capabilities exposed to the official image."""

from __future__ import annotations

from podium.provider_checkpoint import CHECKPOINT_SCHEMA_VERSION


def managed_runtime_capability() -> dict[str, object]:
    """Return the capabilities required by managed runtime contract version 1.

    Example::

        capability = managed_runtime_capability()
        assert capability["auth_modes"] == ["token"]
    """

    return {
        "auth_modes": ["token"],
        "managed_database": "postgres",
        "provider_checkpoint_version": CHECKPOINT_SCHEMA_VERSION,
        "provider_protocols": {
            "codex": ["openai_responses"],
            "opencode": ["openai_chat", "openai_responses"],
        },
        "runtime_contract_version": 1,
    }
