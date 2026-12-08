from __future__ import annotations

import json

from podium.cli import main
from podium.provider_checkpoint import CHECKPOINT_SCHEMA_VERSION
from podium.runtime_contract import managed_runtime_capability


def test_managed_runtime_capability_is_token_only() -> None:
    assert managed_runtime_capability() == {
        "auth_modes": ["token"],
        "managed_database": "postgres",
        "provider_checkpoint_version": 1,
        "provider_protocols": {
            "codex": ["openai_responses"],
            "opencode": ["openai_chat", "openai_responses"],
        },
        "runtime_contract_version": 1,
    }


def test_managed_runtime_capability_command(capsys) -> None:
    assert main(["managed-runtime-capability"]) == 0
    assert json.loads(capsys.readouterr().out) == managed_runtime_capability()


def test_checkpoint_capability_uses_checkpoint_implementation_version() -> None:
    assert managed_runtime_capability()["provider_checkpoint_version"] == (
        CHECKPOINT_SCHEMA_VERSION
    )
