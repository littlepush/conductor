"""Tests for Pi native RPC metadata collection."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from baton.catalog import resolve
from baton.metadata.pi_rpc import PiRpcCollector, _commands

FAKE_PI = Path(__file__).parent / "fixtures" / "pi" / "fake_pi.py"


@pytest.mark.asyncio
async def test_pi_metadata_collects_model_variants_without_session_history(tmp_path: Path):
    entry = replace(resolve("pi"), command=str(FAKE_PI))
    result = await PiRpcCollector(entry).collect(str(tmp_path))

    assert result.agent_name == "pi"
    assert result.agent_version == "1.8.0-test"
    assert [model.id for model in result.models] == ["test/model/one"]
    assert result.models[0].default is True
    assert result.models[0].variants == ["low", "high"]
    assert [level.value for level in result.thought_levels] == ["low", "high"]
    assert result.thought_levels[0].default is True
    assert result.agents == []
    assert not (tmp_path / ".fake-pi-session.jsonl").exists()


def test_pi_metadata_filters_private_command_fields_and_duplicates():
    skills, commands = _commands(
        [
            {
                "name": "skill:review",
                "description": "Review code",
                "source": "skill",
                "sourceInfo": {"path": "/private/skill/SKILL.md"},
            },
            {"name": "skill:review", "description": "duplicate", "source": "skill"},
            {
                "name": "/inspect",
                "description": "Inspect state",
                "source": "extension",
                "baseUrl": "https://secret.invalid",
            },
        ]
    )

    assert [skill.to_dict() for skill in skills] == [
        {
            "id": "review",
            "name": "review",
            "description": "Review code",
            "source": "",
        }
    ]
    assert [command.to_dict() for command in commands] == [
        {"name": "inspect", "description": "Inspect state", "source": ""}
    ]
