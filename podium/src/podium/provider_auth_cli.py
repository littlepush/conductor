"""Commands used by the protected managed provider authentication program."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from uuid import UUID

from podium.provider_auth import (
    LLM_API_KEY_ENV,
    ManagedProviderAuth,
    ProviderAuthError,
    validate_provider_start,
)
from podium.runtime_contract import managed_runtime_capability

_PROVIDER_PATHS = {
    "codex": Path("/opt/conductor/providers/codex"),
    "opencode": Path("/opt/conductor/providers/opencode"),
}


def _provider_home(root: Path) -> Path:
    home = root / "provider-home"
    for relative in ("home", "codex", "xdg/data", "xdg/state", "xdg/config", "xdg/cache"):
        (home / relative).mkdir(parents=True, mode=0o700, exist_ok=True)
    return home


def _prepare(request: object) -> dict[str, object]:
    if not isinstance(request, dict):
        raise ProviderAuthError("provider_auth_unsupported", "authentication request is invalid")
    expected_keys = {
        "provider_home",
        "workdir",
        "provider",
        "model",
        "llm",
        "parent_environment_names",
    }
    if set(request) != expected_keys:
        raise ProviderAuthError("provider_auth_unsupported", "authentication request is invalid")
    provider_home = request.get("provider_home")
    workdir = request.get("workdir")
    provider = request.get("provider")
    model = request.get("model")
    llm = request.get("llm")
    names = request.get("parent_environment_names")
    if (
        not isinstance(provider_home, str)
        or not isinstance(workdir, str)
        or not isinstance(provider, str)
        or not isinstance(model, str)
        or not isinstance(llm, dict)
        or not isinstance(names, list)
        or any(not isinstance(name, str) for name in names)
    ):
        raise ProviderAuthError("provider_auth_unsupported", "authentication request is invalid")
    preparation = ManagedProviderAuth(use_environment=False).prepare(
        provider_home=Path(provider_home),
        workdir=Path(workdir),
        provider=provider,
        model=model,
        llm=llm,
        parent_environment={name: "" for name in names},
    )
    environment = {
        name: value for name, value in preparation.environment.items() if name != LLM_API_KEY_ENV
    }
    return {
        "environment": environment,
        "removed_environment": sorted(preparation.removed_environment),
        "runtime_model": preparation.runtime_model,
    }


def _read_request() -> object:
    content = sys.stdin.read(65537)
    if len(content) > 65536:
        raise ProviderAuthError("provider_auth_unsupported", "authentication request is too large")
    try:
        return json.loads(content)
    except json.JSONDecodeError as exc:
        raise ProviderAuthError(
            "provider_auth_unsupported", "authentication request is invalid JSON"
        ) from exc


def _check() -> None:
    with tempfile.TemporaryDirectory(prefix="conductor-auth-check-") as temporary:
        root = Path(temporary)
        workdir = root / "workspace"
        workdir.mkdir()
        checks = (
            ("codex", "openai_responses"),
            ("opencode", "openai_chat"),
            ("opencode", "openai_responses"),
        )
        for provider, protocol in checks:
            home = _provider_home(root / f"{provider}-{protocol}")
            preparation = ManagedProviderAuth(use_environment=False).prepare(
                provider_home=home,
                workdir=workdir,
                provider=provider,
                model="capability-check",
                llm={
                    "endpoint_id": str(UUID(int=1)),
                    "revision": 1,
                    "auth_mode": "token",
                    "protocol": protocol,
                    "base_url": "https://example.invalid/v1",
                    "api_key": "capability-check",
                },
                parent_environment={},
            )
            validate_provider_start(
                provider,
                environment=preparation.environment,
                workdir=workdir,
            )


def run(command: str, provider: str | None, provider_args: list[str]) -> int:
    """Run a protected authentication command for the official image."""

    try:
        if command == "check":
            _check()
            print(json.dumps(managed_runtime_capability(), separators=(",", ":"), sort_keys=True))
            return 0
        if command == "prepare":
            preparation = _prepare(_read_request())
            print(
                json.dumps(
                    {"ok": True, "preparation": preparation},
                    separators=(",", ":"),
                    sort_keys=True,
                )
            )
            return 0
        if command != "exec" or provider not in _PROVIDER_PATHS:
            raise ProviderAuthError(
                "provider_auth_unsupported", "authentication command is invalid"
            )
        validate_provider_start(provider)
        executable = _PROVIDER_PATHS[provider]
        if not executable.is_file() or not os.access(executable, os.X_OK):
            raise ProviderAuthError(
                "provider_auth_unsupported", "official provider executable is unavailable"
            )
        environment = dict(os.environ)
        environment.pop("CONDUCTOR_MANAGED_PROVIDER_HOME", None)
        os.execve(executable, [str(executable), *provider_args], environment)
    except ProviderAuthError as exc:
        if command == "prepare":
            print(
                json.dumps(
                    {"ok": False, "error": {"code": exc.code, "message": str(exc)}},
                    separators=(",", ":"),
                    sort_keys=True,
                )
            )
        else:
            print(f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    return 0
