from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any
from uuid import uuid4

import pytest

from podium import provider_auth_cli
from podium.provider_auth import (
    LLM_API_KEY_ENV,
    MANAGED_AUTH_MODE_ENV,
    MANAGED_BASE_URL_ENV,
    MANAGED_MODEL_ENV,
    MANAGED_PROTOCOL_ENV,
    MANAGED_PROVIDER_ENV,
    MANAGED_PROVIDER_HOME_ENV,
    ManagedProviderAuth,
    ProviderAuthPreparation,
    validate_provider_start,
)


def _provider_home(tmp_path: Path) -> Path:
    home = tmp_path / "provider-home"
    for relative in ("home", "codex", "xdg/data", "xdg/state", "xdg/config", "xdg/cache"):
        (home / relative).mkdir(parents=True, exist_ok=True)
    return home


def test_prepare_reads_token_and_generates_valid_provider_config(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    home = _provider_home(tmp_path)
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    request = {
        "provider_home": str(home),
        "workdir": str(workdir),
        "provider": "opencode",
        "model": "managed-model",
        "llm": {
            "endpoint_id": str(uuid4()),
            "revision": 1,
            "auth_mode": "token",
            "protocol": "openai_responses",
            "base_url": "https://llm.example.test/v1",
            "api_key": "component-secret",
        },
        "parent_environment_names": ["PODIUM_MANAGED_TOKEN"],
    }
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(request)))

    assert provider_auth_cli.run("prepare", None, []) == 0

    response = json.loads(capsys.readouterr().out)
    assert response["ok"] is True
    preparation = response["preparation"]
    assert LLM_API_KEY_ENV not in preparation["environment"]
    assert "component-secret" not in json.dumps(response)
    environment = {**preparation["environment"], LLM_API_KEY_ENV: "component-secret"}
    validate_provider_start("opencode", environment=environment, workdir=workdir)
    config = json.loads((home / "xdg/config/opencode/opencode.jsonc").read_text(encoding="utf-8"))
    assert config["model"] == "enterprise/managed-model"


def test_check_runs_every_declared_provider_protocol(monkeypatch, capsys) -> None:
    observed: set[tuple[str, str]] = set()
    original_prepare = ManagedProviderAuth.prepare

    def prepare(self: ManagedProviderAuth, **kwargs: Any) -> ProviderAuthPreparation:
        observed.add((kwargs["provider"], kwargs["llm"]["protocol"]))
        return original_prepare(self, **kwargs)

    monkeypatch.setattr(ManagedProviderAuth, "prepare", prepare)

    assert provider_auth_cli.run("check", None, []) == 0
    capability = json.loads(capsys.readouterr().out)
    assert capability["auth_modes"] == ["token"]
    assert capability["provider_checkpoint_version"] == 1
    assert observed == {
        ("codex", "openai_responses"),
        ("opencode", "openai_chat"),
        ("opencode", "openai_responses"),
    }


def test_exec_validates_config_and_starts_fixed_provider(tmp_path: Path, monkeypatch) -> None:
    class ProviderStarted(RuntimeError):
        pass

    home = _provider_home(tmp_path)
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    endpoint_id = str(uuid4())
    preparation = ManagedProviderAuth(use_environment=False).prepare(
        provider_home=home,
        workdir=workdir,
        provider="codex",
        model="managed-model",
        llm={
            "endpoint_id": endpoint_id,
            "revision": 1,
            "auth_mode": "token",
            "protocol": "openai_responses",
            "base_url": "https://llm.example.test/v1",
            "api_key": "component-secret",
        },
        parent_environment={},
    )
    executable = tmp_path / "codex"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    monkeypatch.setitem(provider_auth_cli._PROVIDER_PATHS, "codex", executable)
    for name, value in preparation.environment.items():
        monkeypatch.setenv(name, value)
    monkeypatch.chdir(workdir)
    observed: dict[str, object] = {}

    def execve(path, argv, environment):
        observed.update(path=path, argv=argv, environment=environment)
        raise ProviderStarted

    monkeypatch.setattr(provider_auth_cli.os, "execve", execve)

    with pytest.raises(ProviderStarted):
        provider_auth_cli.run("exec", "codex", ["app-server"])

    assert observed["path"] == executable
    assert observed["argv"] == [str(executable), "app-server"]
    child_environment = observed["environment"]
    assert isinstance(child_environment, dict)
    assert child_environment[LLM_API_KEY_ENV] == "component-secret"
    assert MANAGED_PROVIDER_HOME_ENV not in child_environment
    assert child_environment[MANAGED_AUTH_MODE_ENV] == "token"
    assert child_environment[MANAGED_PROVIDER_ENV] == "codex"
    assert child_environment[MANAGED_BASE_URL_ENV] == "https://llm.example.test/v1"
    assert child_environment[MANAGED_MODEL_ENV] == "managed-model"
    assert child_environment[MANAGED_PROTOCOL_ENV] == "openai_responses"
