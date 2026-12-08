from __future__ import annotations

import json
import sys
import tomllib
from pathlib import Path
from uuid import uuid4

import pytest

from podium.bus import Bus
from podium.conductor.jobs import ActiveTurn, JobRunner
from podium.ids import now_ts
from podium.provider_auth import (
    AUTH_SNAPSHOT_NAME,
    LLM_API_KEY_ENV,
    MANAGED_AUTH_MODE_ENV,
    ManagedProviderAuth,
    ProviderAuthError,
)


def provider_home(tmp_path: Path, name: str = "session") -> Path:
    home = tmp_path / name / "provider-home"
    for relative in (
        "home",
        "codex",
        "xdg/data",
        "xdg/state",
        "xdg/config",
        "xdg/cache",
    ):
        (home / relative).mkdir(parents=True, exist_ok=True)
    return home


def llm(
    *,
    protocol: str = "openai_responses",
    api_key: str | None = "session-secret",
    endpoint_id: str | None = None,
) -> dict:
    result = {
        "endpoint_id": endpoint_id or str(uuid4()),
        "revision": 3,
        "auth_mode": "token",
        "protocol": protocol,
        "base_url": "https://llm.example.test/v1/",
    }
    if api_key is not None:
        result["api_key"] = api_key
    return result


def test_codex_config_uses_environment_reference_without_persisting_token(
    tmp_path: Path,
) -> None:
    home = provider_home(tmp_path)
    preparation = ManagedProviderAuth().prepare(
        provider_home=home,
        workdir=tmp_path / "workspace",
        provider="codex",
        model="gpt-enterprise",
        llm=llm(),
        parent_environment={
            "PATH": "/usr/bin",
            "OPENAI_API_KEY": "image-account-secret",
            "OPENCODE_CONFIG_CONTENT": '{"provider":{"enterprise":{}}}',
            "PODIUM_MANAGED_DATABASE_URL": "postgresql://private",
            "PODIUM_MANAGED_TOKEN": "runtime-secret",
        },
    )

    config = tomllib.loads((home / "codex/config.toml").read_text(encoding="utf-8"))
    enterprise = config["model_providers"]["enterprise"]
    assert config["model_provider"] == "enterprise"
    assert config["model"] == "gpt-enterprise"
    assert enterprise == {
        "name": "Enterprise",
        "base_url": "https://llm.example.test/v1",
        "wire_api": "responses",
        "env_key": LLM_API_KEY_ENV,
        "requires_openai_auth": False,
    }
    assert preparation.environment[LLM_API_KEY_ENV] == "session-secret"
    assert preparation.environment[MANAGED_AUTH_MODE_ENV] == "token"
    assert preparation.runtime_model == "gpt-enterprise"
    assert "PODIUM_MANAGED_DATABASE_URL" in preparation.removed_environment
    assert "PODIUM_MANAGED_TOKEN" in preparation.removed_environment
    assert "OPENAI_API_KEY" in preparation.removed_environment
    assert "OPENCODE_CONFIG_CONTENT" in preparation.removed_environment
    assert "session-secret" not in (home / "codex/config.toml").read_text(encoding="utf-8")
    assert "session-secret" not in (home / AUTH_SNAPSHOT_NAME).read_text(encoding="utf-8")
    assert (home / "codex/config.toml").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("protocol", ["openai_responses", "openai_chat"])
def test_opencode_config_preserves_mcp_and_selects_endpoint(tmp_path: Path, protocol: str) -> None:
    home = provider_home(tmp_path)
    config_path = home / "xdg/config/opencode/opencode.jsonc"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(
        '{\n  // platform tools\n  "mcp": {"files": {"type": "local"}},\n}\n',
        encoding="utf-8",
    )

    preparation = ManagedProviderAuth().prepare(
        provider_home=home,
        workdir=tmp_path / "workspace",
        provider="opencode",
        model="enterprise-model",
        llm=llm(protocol=protocol),
    )

    config = json.loads(config_path.read_text(encoding="utf-8"))
    enterprise = config["provider"]["enterprise"]
    expected_package = "@opencode/ai/providers/openai-compatible"
    if protocol == "openai_responses":
        expected_package += "/responses"
    assert config["mcp"] == {"files": {"type": "local"}}
    assert config["model"] == "enterprise/enterprise-model"
    assert enterprise["package"] == expected_package
    assert enterprise["options"] == {
        "baseURL": "https://llm.example.test/v1",
        "apiKey": "{env:CONDUCTOR_LLM_API_KEY}",
    }
    assert enterprise["models"] == {"enterprise-model": {"name": "enterprise-model"}}
    assert preparation.runtime_model == "enterprise/enterprise-model"
    assert "session-secret" not in config_path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("provider", "protocol"),
    [("codex", "openai_chat"), ("cursor", "openai_responses")],
)
def test_unsupported_provider_authentication_is_rejected(
    tmp_path: Path, provider: str, protocol: str
) -> None:
    with pytest.raises(ProviderAuthError) as unsupported:
        ManagedProviderAuth().prepare(
            provider_home=provider_home(tmp_path),
            workdir=tmp_path / "workspace",
            provider=provider,
            model="model",
            llm=llm(protocol=protocol),
        )

    assert unsupported.value.code == "provider_auth_unsupported"


def test_missing_token_is_reported_before_config_write(tmp_path: Path) -> None:
    home = provider_home(tmp_path)
    with pytest.raises(ProviderAuthError) as missing:
        ManagedProviderAuth().prepare(
            provider_home=home,
            workdir=tmp_path / "workspace",
            provider="codex",
            model="model",
            llm=llm(api_key=None),
        )

    assert missing.value.code == "provider_auth_missing"
    assert not (home / "codex/config.toml").exists()


@pytest.mark.parametrize(
    "relative",
    ["codex/auth.json", "xdg/data/opencode/auth.json", "home/.local/share/opencode/oauth.json"],
)
def test_account_authentication_files_are_rejected(tmp_path: Path, relative: str) -> None:
    home = provider_home(tmp_path)
    credential = home / relative
    credential.parent.mkdir(parents=True, exist_ok=True)
    credential.write_text('{"refresh_token":"forbidden"}', encoding="utf-8")

    with pytest.raises(ProviderAuthError) as unsupported:
        ManagedProviderAuth().prepare(
            provider_home=home,
            workdir=tmp_path / "workspace",
            provider="codex",
            model="model",
            llm=llm(),
        )

    assert unsupported.value.code == "provider_auth_unsupported"


def test_session_endpoint_snapshot_cannot_change(tmp_path: Path) -> None:
    home = provider_home(tmp_path)
    endpoint = str(uuid4())
    component = ManagedProviderAuth()
    component.prepare(
        provider_home=home,
        workdir=tmp_path / "workspace",
        provider="codex",
        model="model-a",
        llm=llm(endpoint_id=endpoint),
    )

    with pytest.raises(ProviderAuthError) as conflict:
        component.prepare(
            provider_home=home,
            workdir=tmp_path / "workspace",
            provider="codex",
            model="model-b",
            llm=llm(endpoint_id=endpoint),
        )

    assert conflict.value.code == "provider_config_conflict"


def test_tokens_stay_in_their_own_process_environment(tmp_path: Path) -> None:
    component = ManagedProviderAuth()
    first = component.prepare(
        provider_home=provider_home(tmp_path, "first"),
        workdir=tmp_path / "workspace",
        provider="codex",
        model="model",
        llm=llm(api_key="token-one"),
    )
    second = component.prepare(
        provider_home=provider_home(tmp_path, "second"),
        workdir=tmp_path / "workspace",
        provider="codex",
        model="model",
        llm=llm(api_key="token-two"),
    )

    assert first.environment[LLM_API_KEY_ENV] == "token-one"
    assert second.environment[LLM_API_KEY_ENV] == "token-two"
    assert first.environment is not second.environment


def test_protected_authentication_program_prepares_provider_config(tmp_path: Path) -> None:
    helper = tmp_path / "token-auth"
    podium_source = Path(__file__).resolve().parents[1] / "src"
    helper.write_text(
        f"#!{sys.executable}\n"
        "import sys\n"
        f"sys.path.insert(0, {str(podium_source)!r})\n"
        "from podium.cli import main\n"
        "raise SystemExit(main(['managed-provider-auth', 'prepare']))\n",
        encoding="utf-8",
    )
    helper.chmod(0o755)
    home = provider_home(tmp_path)

    preparation = ManagedProviderAuth(helper_exec=helper).prepare(
        provider_home=home,
        workdir=tmp_path / "workspace",
        provider="codex",
        model="managed-model",
        llm=llm(api_key="component-secret"),
        parent_environment={"PODIUM_MANAGED_TOKEN": "private-runtime-token"},
    )

    config = tomllib.loads((home / "codex/config.toml").read_text(encoding="utf-8"))
    assert config["model"] == "managed-model"
    assert preparation.environment[LLM_API_KEY_ENV] == "component-secret"
    assert "PODIUM_MANAGED_TOKEN" in preparation.removed_environment
    assert "component-secret" not in (home / "codex/config.toml").read_text(encoding="utf-8")


def test_project_cannot_redefine_managed_opencode_provider(tmp_path: Path) -> None:
    home = provider_home(tmp_path)
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    (workdir / "opencode.json").write_text(
        json.dumps({"provider": {"enterprise": {"package": "other"}}}),
        encoding="utf-8",
    )

    with pytest.raises(ProviderAuthError) as conflict:
        ManagedProviderAuth().prepare(
            provider_home=home,
            workdir=workdir,
            provider="opencode",
            model="model",
            llm=llm(),
        )

    assert conflict.value.code == "provider_config_conflict"


def test_project_cannot_replace_managed_opencode_model(tmp_path: Path) -> None:
    home = provider_home(tmp_path)
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    (workdir / "opencode.json").write_text(
        json.dumps({"model": "other/model", "mcp": {"files": {"type": "local"}}}),
        encoding="utf-8",
    )

    with pytest.raises(ProviderAuthError) as conflict:
        ManagedProviderAuth().prepare(
            provider_home=home,
            workdir=workdir,
            provider="opencode",
            model="model",
            llm=llm(),
        )

    assert conflict.value.code == "provider_config_conflict"


def test_project_opencode_config_may_add_unrelated_settings(tmp_path: Path) -> None:
    home = provider_home(tmp_path)
    workdir = tmp_path / "workspace"
    workdir.mkdir()
    (workdir / "opencode.json").write_text(
        json.dumps({"mcp": {"files": {"type": "local"}}}),
        encoding="utf-8",
    )

    ManagedProviderAuth().prepare(
        provider_home=home,
        workdir=workdir,
        provider="opencode",
        model="model",
        llm=llm(),
    )

    config = json.loads((home / "xdg/config/opencode/opencode.jsonc").read_text(encoding="utf-8"))
    assert config["model"] == "enterprise/model"
    assert config["provider"]["enterprise"]["options"]["apiKey"] == ("{env:CONDUCTOR_LLM_API_KEY}")


@pytest.mark.asyncio
async def test_job_process_receives_token_without_platform_credentials() -> None:
    class CapturingLimiter:
        def __init__(self) -> None:
            self.environment: dict[str, str] | None = None

        async def spawn(self, _turn_id, *_args, **kwargs):
            self.environment = kwargs["env"]
            return object()

    limiter = CapturingLimiter()
    runner = JobRunner(
        store=None,
        bus=Bus(),
        baton_exec="baton",
        spawn_env={
            "PODIUM_MANAGED_DATABASE_URL": "postgresql://private",
            "PODIUM_MANAGED_TOKEN": "instance-secret",
            "SAFE_RUNTIME_VALUE": "kept",
        },
        baton_limiter=limiter,
    )
    context = ActiveTurn(
        turn_id="turn-1",
        session_id="session-1",
        provider="codex",
        agent=None,
        workdir="/workspace",
        prompt_blocks=[],
        token="internal-turn-token",
        created_at=now_ts(),
        spawn_env={LLM_API_KEY_ENV: "session-token"},
        removed_environment=frozenset({"PODIUM_MANAGED_DATABASE_URL", "PODIUM_MANAGED_TOKEN"}),
    )

    process, error = await runner.spawn(context)

    assert process is not None
    assert error is None
    assert limiter.environment is not None
    assert limiter.environment[LLM_API_KEY_ENV] == "session-token"
    assert limiter.environment["BATON_AUTH_TOKEN"] == "internal-turn-token"
    assert limiter.environment["SAFE_RUNTIME_VALUE"] == "kept"
    assert "PODIUM_MANAGED_DATABASE_URL" not in limiter.environment
    assert "PODIUM_MANAGED_TOKEN" not in limiter.environment
