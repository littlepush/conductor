"""TraeX metadata collector tests."""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from types import SimpleNamespace

import pytest

from baton.catalog import CATALOG
from baton.metadata.collector import build_metadata_collectors
from baton.metadata.traex_acp import TraexAcpCollector
from baton.metadata.traex_models import TraexModelsCollector, _parse_model


def test_traex_collectors_route_in_declaration_order() -> None:
    """Catalog builds the TraeX ACP primary and model supplement channels."""
    collectors = build_metadata_collectors(CATALOG["traex"])
    assert [collector.channel for collector in collectors] == [
        "traex-acp",
        "traex-models",
    ]


def test_traex_command_parser_separates_skills() -> None:
    """The observed input hint distinguishes loaded skills from commands."""
    collector = TraexAcpCollector(CATALOG["traex"])
    updates = [
        {
            "availableCommands": [
                {"name": "review", "description": "Review changes"},
                {
                    "name": "csm-cody",
                    "description": "Write code",
                    "input": {"hint": "Optional skill instructions"},
                },
                {
                    "name": "explicit-skill",
                    "kind": "skill",
                    "description": "Explicit skill",
                },
            ]
        }
    ]
    commands = collector._parse_commands(updates)
    assert [entry.name for entry in commands] == ["review"]
    assert [entry.id for entry in collector._skills] == ["csm-cody", "explicit-skill"]


def test_parse_traex_model_variants() -> None:
    """Debug catalog config names remain exact ACP-selectable model ids."""
    entry = _parse_model(
        {
            "config_name": "gpt-5.6-sol",
            "slug": "GPT-5.6-Sol",
            "default_reasoning_level": "medium",
            "supported_reasoning_levels": [
                {"effort": "low"},
                {"effort": "medium"},
                {"effort": "ultra"},
            ],
        }
    )
    assert entry is not None
    assert entry.id == "gpt-5.6-sol"
    assert entry.provider_id == "trae"
    assert entry.variants == ["low", "medium"]


def test_traex_collector_classes_are_constructed() -> None:
    """Collector routing does not rely on generic ACP channel names."""
    entry = SimpleNamespace(
        name="traex",
        command="traex",
        args=["acp", "serve"],
        metadata_collectors=("traex-acp",),
    )
    assert isinstance(build_metadata_collectors(entry)[0], TraexAcpCollector)


@pytest.mark.asyncio
async def test_model_collector_runs_debug_catalog(tmp_path) -> None:
    """The supplement invokes the resolved binary and returns model variants."""
    payload = {
        "models": [
            {
                "config_name": "gpt-6.1-sol",
                "slug": "GPT-6.1-Sol",
                "supported_reasoning_levels": [
                    {"effort": "low"},
                    {"effort": "high"},
                ],
            }
        ]
    }
    executable = tmp_path / "traex"
    executable.write_text(
        "#!/bin/sh\n"
        'test "$1" = debug\n'
        'test "$2" = models\n'
        f"printf '%s' '{json.dumps(payload)}'\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    collector = TraexModelsCollector(replace(CATALOG["traex"], command=str(executable)))

    result = await collector.collect(str(tmp_path))

    assert result.channel == "traex-models"
    assert [(model.id, model.variants) for model in result.models] == [
        ("gpt-6.1-sol", ["low", "high"])
    ]


@pytest.mark.asyncio
async def test_model_collector_reaps_process_when_cancelled(tmp_path) -> None:
    """The outer metadata deadline cannot leave ``traex debug models`` running."""
    pid_file = tmp_path / "pid"
    executable = tmp_path / "traex"
    executable.write_text(
        f"#!/bin/sh\nprintf '%s' \"$$\" > '{pid_file}'\nexec sleep 30\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    collector = TraexModelsCollector(
        replace(CATALOG["traex"], command=str(executable)),
        timeout_seconds=60,
    )
    task = asyncio.create_task(collector.collect(str(tmp_path)))
    for _ in range(100):
        if pid_file.exists():
            break
        await asyncio.sleep(0.01)
    assert pid_file.exists()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    pid = int(pid_file.read_text(encoding="utf-8"))
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
