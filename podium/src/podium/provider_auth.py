"""Token-only provider configuration for managed Podium sessions."""

from __future__ import annotations

import json
import os
import subprocess
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from baton.provision import strip_jsonc_comments

LLM_API_KEY_ENV = "CONDUCTOR_LLM_API_KEY"
MANAGED_AUTH_MODE_ENV = "CONDUCTOR_MANAGED_AUTH_MODE"
MANAGED_PROVIDER_ENV = "CONDUCTOR_MANAGED_PROVIDER"
MANAGED_BASE_URL_ENV = "CONDUCTOR_MANAGED_BASE_URL"
MANAGED_MODEL_ENV = "CONDUCTOR_MANAGED_MODEL"
MANAGED_PROTOCOL_ENV = "CONDUCTOR_MANAGED_PROTOCOL"
MANAGED_PROVIDER_HOME_ENV = "CONDUCTOR_MANAGED_PROVIDER_HOME"
PROVIDER_AUTH_EXEC_ENV = "PODIUM_PROVIDER_AUTH_EXEC"

AUTH_SNAPSHOT_NAME = ".conductor-token-auth.json"
OPENCODE_CHAT_PACKAGE = "@opencode/ai/providers/openai-compatible"
OPENCODE_RESPONSES_PACKAGE = "@opencode/ai/providers/openai-compatible/responses"

_SUPPORTED_PROTOCOLS = {
    "codex": frozenset({"openai_responses"}),
    "opencode": frozenset({"openai_responses", "openai_chat"}),
}
_FORBIDDEN_CREDENTIAL_NAMES = frozenset(
    {
        "accounts.json",
        "auth.json",
        "credentials.json",
        "oauth.json",
        "refresh-token.json",
        "refresh_token.json",
    }
)
_PLATFORM_ENVIRONMENT_NAMES = frozenset(
    {
        "DATABASE_URL",
        "CODEX_API_KEY",
        "OPENAI_ACCESS_TOKEN",
        "OPENAI_API_KEY",
        "OPENCODE_API_KEY",
        "OPENCODE_CONFIG",
        "OPENCODE_CONFIG_CONTENT",
        "OPENCODE_CONFIG_DIR",
        "PGDATABASE",
        "PGHOST",
        "PGPASSFILE",
        "PGPASSWORD",
        "PGPORT",
        "PGSERVICE",
        "PGUSER",
        "PODIUM_MANAGED_BOOT_ID",
        "PODIUM_MANAGED_DATABASE_URL",
        "PODIUM_MANAGED_ENTERPRISE_ID",
        "PODIUM_MANAGED_INSTANCE_ID",
        "PODIUM_MANAGED_TOKEN",
    }
)


class ProviderAuthError(RuntimeError):
    """A managed provider cannot start with the requested authentication."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class ProviderAuthPreparation:
    """Per-process environment and runtime model for one managed task."""

    environment: dict[str, str]
    removed_environment: frozenset[str]
    runtime_model: str

    def subprocess_environment(self, parent: Mapping[str, str]) -> dict[str, str]:
        """Build an isolated environment for a managed helper subprocess."""

        return {
            **{key: value for key, value in parent.items() if key not in self.removed_environment},
            **self.environment,
        }


def platform_environment_names(environment: Mapping[str, str]) -> frozenset[str]:
    """Return parent variables that managed provider processes must not receive."""

    blocked = set(_PLATFORM_ENVIRONMENT_NAMES)
    for name in environment:
        upper = name.upper()
        if upper.startswith("PODIUM_MANAGED_") or (
            upper.startswith("CONDUCTOR_SITE_")
            and any(marker in upper for marker in ("DATABASE", "PASSWORD", "SECRET", "TOKEN"))
        ):
            blocked.add(name)
    return frozenset(blocked)


def _strip_trailing_commas(text: str) -> str:
    output: list[str] = []
    in_string = False
    escaped = False
    index = 0
    while index < len(text):
        character = text[index]
        if in_string:
            output.append(character)
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                in_string = False
            index += 1
            continue
        if character == '"':
            in_string = True
            output.append(character)
            index += 1
            continue
        if character == ",":
            cursor = index + 1
            while cursor < len(text) and text[cursor].isspace():
                cursor += 1
            if cursor < len(text) and text[cursor] in "]}":
                index += 1
                continue
        output.append(character)
        index += 1
    return "".join(output)


def _read_jsonc(path: Path) -> dict[str, Any]:
    try:
        text = path.read_text(encoding="utf-8")
        value = json.loads(_strip_trailing_commas(strip_jsonc_comments(text)))
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise ProviderAuthError(
            "provider_config_conflict", f"provider config is not readable JSON: {path}"
        ) from exc
    if not isinstance(value, dict):
        raise ProviderAuthError(
            "provider_config_conflict", f"provider config must contain a JSON object: {path}"
        )
    return value


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    if path.parent.is_symlink() or (path.exists() and path.is_symlink()):
        raise ProviderAuthError(
            "provider_auth_unsupported", f"provider config path cannot be a symlink: {path}"
        )
    temporary = path.parent / f".{path.name}.tmp-{uuid4()}"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as target:
            target.write(content)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
        os.chmod(path, 0o600)
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    except ProviderAuthError:
        raise
    except OSError as exc:
        raise ProviderAuthError(
            "provider_config_conflict", f"provider config could not be written: {path}"
        ) from exc
    finally:
        temporary.unlink(missing_ok=True)


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _validate_base_url(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 2048:
        raise ProviderAuthError("provider_config_conflict", "LLM base URL is invalid")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise ProviderAuthError(
            "provider_config_conflict", "LLM base URL must be an HTTPS URL without credentials"
        )
    return value.rstrip("/")


def _snapshot(
    *, provider: str, model: str, llm: Mapping[str, Any], base_url: str
) -> dict[str, Any]:
    try:
        endpoint_id = str(UUID(str(llm.get("endpoint_id"))))
    except (TypeError, ValueError) as exc:
        raise ProviderAuthError("provider_config_conflict", "LLM endpoint ID is invalid") from exc
    revision = llm.get("revision")
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise ProviderAuthError("provider_config_conflict", "LLM endpoint revision is invalid")
    return {
        "schema_version": 1,
        "endpoint_id": endpoint_id,
        "revision": revision,
        "provider": provider,
        "auth_mode": "token",
        "protocol": llm["protocol"],
        "base_url": base_url,
        "model": model,
    }


def _check_snapshot(path: Path, expected: dict[str, Any]) -> None:
    if not path.exists():
        return
    if path.is_symlink() or not path.is_file():
        raise ProviderAuthError(
            "provider_auth_unsupported", "managed authentication snapshot is not a regular file"
        )
    current = _read_jsonc(path)
    if current != expected:
        raise ProviderAuthError(
            "provider_config_conflict",
            "managed session authentication does not match its endpoint snapshot",
        )


def _check_credential_files(provider_home: Path) -> None:
    roots = (
        provider_home / "codex",
        provider_home / "home/.codex",
        provider_home / "home/.local/share/opencode",
        provider_home / "xdg/config/opencode",
        provider_home / "xdg/data/opencode",
    )
    for root in roots:
        if not root.exists():
            continue
        if root.is_symlink() or not root.is_dir():
            raise ProviderAuthError(
                "provider_auth_unsupported", "provider credential directory is not isolated"
            )
        for path in root.rglob("*"):
            if path.name.casefold() in _FORBIDDEN_CREDENTIAL_NAMES and path.exists():
                raise ProviderAuthError(
                    "provider_auth_unsupported",
                    f"account authentication file is not allowed in managed mode: {path.name}",
                )


def _codex_config(provider_home: Path, expected: dict[str, Any]) -> None:
    path = provider_home / "codex/config.toml"
    desired_provider = {
        "name": "Enterprise",
        "base_url": expected["base_url"],
        "wire_api": "responses",
        "env_key": LLM_API_KEY_ENV,
        "requires_openai_auth": False,
    }
    if path.exists():
        if path.is_symlink() or not path.is_file():
            raise ProviderAuthError(
                "provider_auth_unsupported", "Codex config must be a regular file"
            )
        try:
            current = tomllib.loads(path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise ProviderAuthError(
                "provider_config_conflict", "Codex config is not valid TOML"
            ) from exc
        current_enterprise = (current.get("model_providers") or {}).get("enterprise")
        if current_enterprise is not None and current_enterprise != desired_provider:
            raise ProviderAuthError(
                "provider_config_conflict", "Codex enterprise provider config conflicts"
            )
        current_provider = current.get("model_provider")
        if current_provider is not None and current_provider != "enterprise":
            raise ProviderAuthError(
                "provider_config_conflict", "Codex config selects account authentication"
            )
    content = "\n".join(
        (
            f"model_provider = {_toml_string('enterprise')}",
            f"model = {_toml_string(expected['model'])}",
            "",
            "[model_providers.enterprise]",
            f"name = {_toml_string('Enterprise')}",
            f"base_url = {_toml_string(expected['base_url'])}",
            f"wire_api = {_toml_string('responses')}",
            f"env_key = {_toml_string(LLM_API_KEY_ENV)}",
            "requires_openai_auth = false",
            "",
        )
    )
    _atomic_write(path, content)


def _opencode_provider(expected: Mapping[str, Any]) -> dict[str, Any]:
    package = (
        OPENCODE_RESPONSES_PACKAGE
        if expected["protocol"] == "openai_responses"
        else OPENCODE_CHAT_PACKAGE
    )
    return {
        "name": "Enterprise",
        "package": package,
        "options": {
            "baseURL": expected["base_url"],
            "apiKey": f"{{env:{LLM_API_KEY_ENV}}}",
        },
        "models": {expected["model"]: {"name": expected["model"]}},
    }


def _merge_opencode_config(base: dict[str, Any], update: Mapping[str, Any]) -> dict[str, Any]:
    """Apply OpenCode's recursive object merge while preserving unrelated keys."""

    merged = dict(base)
    for key, value in update.items():
        existing = merged.get(key)
        if isinstance(existing, dict) and isinstance(value, Mapping):
            merged[key] = _merge_opencode_config(existing, value)
        else:
            merged[key] = value
    return merged


def _opencode_project_candidates(workdir: Path) -> list[Path]:
    """Return project configuration files from the filesystem root to the workdir."""

    candidates: list[Path] = []
    directories = list(reversed((workdir, *workdir.parents)))
    for directory in directories:
        candidates.extend(
            (
                directory / "opencode.json",
                directory / "opencode.jsonc",
                directory / ".opencode/opencode.json",
                directory / ".opencode/opencode.jsonc",
            )
        )
    return candidates


def _validate_effective_opencode_config(
    effective: Mapping[str, Any], desired_provider: Mapping[str, Any], expected_model: str
) -> None:
    """Check the provider and model that OpenCode will use after source merging."""

    providers = effective.get("provider")
    enterprise = providers.get("enterprise") if isinstance(providers, Mapping) else None
    if not isinstance(enterprise, Mapping) or effective.get("model") != expected_model:
        raise ProviderAuthError(
            "provider_config_conflict",
            "effective OpenCode provider or model does not match the session snapshot",
        )
    options = enterprise.get("options") if isinstance(enterprise, Mapping) else None
    models = enterprise.get("models") if isinstance(enterprise, Mapping) else None
    expected_options = desired_provider["options"]
    expected_models = desired_provider["models"]
    if (
        enterprise.get("name") != desired_provider["name"]
        or enterprise.get("package") != desired_provider["package"]
        or options != expected_options
        or models != expected_models
    ):
        raise ProviderAuthError(
            "provider_config_conflict",
            "effective OpenCode endpoint, token source, package, or model conflicts",
        )


def _opencode_config(provider_home: Path, workdir: Path, expected: dict[str, Any]) -> None:
    path = provider_home / "xdg/config/opencode/opencode.jsonc"
    current = _read_jsonc(path) if path.exists() else {}
    providers = current.get("provider")
    if providers is None:
        providers = {}
    if not isinstance(providers, dict):
        raise ProviderAuthError(
            "provider_config_conflict", "OpenCode provider config must be an object"
        )
    desired_provider = _opencode_provider(expected)
    enterprise = providers.get("enterprise")
    if enterprise is not None and enterprise != desired_provider:
        raise ProviderAuthError(
            "provider_config_conflict", "OpenCode enterprise provider config conflicts"
        )

    system_candidates = [
        Path("/etc/opencode/opencode.json"),
        Path("/etc/opencode/opencode.jsonc"),
    ]
    project_candidates = _opencode_project_candidates(workdir)
    effective: dict[str, Any] = {}
    for candidate in system_candidates:
        if not candidate.is_file():
            continue
        external = _read_jsonc(candidate)
        external_providers = external.get("provider")
        if isinstance(external_providers, dict) and "enterprise" in external_providers:
            raise ProviderAuthError(
                "provider_config_conflict",
                "system or project config cannot redefine the managed OpenCode provider",
            )
        effective = _merge_opencode_config(effective, external)

    providers["enterprise"] = desired_provider
    current["provider"] = providers
    current["model"] = f"enterprise/{expected['model']}"
    effective = _merge_opencode_config(effective, current)
    for candidate in project_candidates:
        if not candidate.is_file():
            continue
        external = _read_jsonc(candidate)
        external_providers = external.get("provider")
        if isinstance(external_providers, dict) and "enterprise" in external_providers:
            raise ProviderAuthError(
                "provider_config_conflict",
                "system or project config cannot redefine the managed OpenCode provider",
            )
        effective = _merge_opencode_config(effective, external)
    _validate_effective_opencode_config(
        effective,
        desired_provider,
        f"enterprise/{expected['model']}",
    )
    _atomic_write(path, json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


class ManagedProviderAuth:
    """Prepare token-only Codex and OpenCode processes without changing global state."""

    def __init__(
        self,
        helper_exec: str | Path | None = None,
        *,
        use_environment: bool = True,
    ) -> None:
        configured = helper_exec
        if configured is None and use_environment:
            configured = os.environ.get(PROVIDER_AUTH_EXEC_ENV)
        self.helper_exec = Path(configured) if configured else None

    def prepare(
        self,
        *,
        provider_home: Path,
        workdir: Path,
        provider: str,
        model: str,
        llm: Mapping[str, Any],
        parent_environment: Mapping[str, str] | None = None,
    ) -> ProviderAuthPreparation:
        """Validate one session snapshot and write credential-free provider config."""

        if self.helper_exec is not None:
            return self._prepare_external(
                provider_home=provider_home,
                workdir=workdir,
                provider=provider,
                model=model,
                llm=llm,
                parent_environment=parent_environment,
            )
        return self._prepare_local(
            provider_home=provider_home,
            workdir=workdir,
            provider=provider,
            model=model,
            llm=llm,
            parent_environment=parent_environment,
        )

    def _prepare_external(
        self,
        *,
        provider_home: Path,
        workdir: Path,
        provider: str,
        model: str,
        llm: Mapping[str, Any],
        parent_environment: Mapping[str, str] | None,
    ) -> ProviderAuthPreparation:
        """Ask the protected image component to prepare one provider process."""

        helper = self.helper_exec
        if helper is None or not helper.is_absolute() or not os.access(helper, os.X_OK):
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication component is unavailable"
            )
        parent = parent_environment if parent_environment is not None else os.environ
        request = {
            "provider_home": str(provider_home),
            "workdir": str(workdir),
            "provider": provider,
            "model": model,
            "llm": dict(llm),
            "parent_environment_names": sorted(parent),
        }
        try:
            completed = subprocess.run(
                [str(helper), "prepare"],
                input=json.dumps(request, separators=(",", ":")),
                capture_output=True,
                text=True,
                timeout=15,
                env={},
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication component failed"
            ) from exc
        if len(completed.stdout) > 65536:
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication response is too large"
            )
        try:
            response = json.loads(completed.stdout)
        except json.JSONDecodeError as exc:
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication response is invalid"
            ) from exc
        if not isinstance(response, dict):
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication response is invalid"
            )
        if completed.returncode != 0 or response.get("ok") is not True:
            error = response.get("error")
            if isinstance(error, dict):
                code = error.get("code")
                message = error.get("message")
                if isinstance(code, str) and isinstance(message, str):
                    raise ProviderAuthError(code, message)
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication component rejected the task"
            )
        raw = response.get("preparation")
        if not isinstance(raw, dict):
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication response is incomplete"
            )
        environment = raw.get("environment")
        removed = raw.get("removed_environment")
        runtime_model = raw.get("runtime_model")
        expected_environment_keys = {
            MANAGED_AUTH_MODE_ENV,
            MANAGED_PROVIDER_ENV,
            MANAGED_BASE_URL_ENV,
            MANAGED_MODEL_ENV,
            MANAGED_PROTOCOL_ENV,
            MANAGED_PROVIDER_HOME_ENV,
        }
        if (
            not isinstance(environment, dict)
            or set(environment) != expected_environment_keys
            or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in environment.items()
            )
            or environment.get(MANAGED_AUTH_MODE_ENV) != "token"
            or environment.get(MANAGED_PROVIDER_ENV) != provider
            or environment.get(MANAGED_PROVIDER_HOME_ENV) != str(provider_home)
            or not isinstance(removed, list)
            or any(not isinstance(name, str) for name in removed)
            or set(removed) != set(platform_environment_names(parent))
            or not isinstance(runtime_model, str)
            or not runtime_model
        ):
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed authentication response is incomplete"
            )
        token = llm.get("api_key")
        if not isinstance(token, str):
            raise ProviderAuthError("provider_auth_missing", "managed provider token is missing")
        environment[LLM_API_KEY_ENV] = token
        return ProviderAuthPreparation(
            environment=environment,
            removed_environment=frozenset(removed),
            runtime_model=runtime_model,
        )

    def _prepare_local(
        self,
        *,
        provider_home: Path,
        workdir: Path,
        provider: str,
        model: str,
        llm: Mapping[str, Any],
        parent_environment: Mapping[str, str] | None,
    ) -> ProviderAuthPreparation:
        """Run the shared token authentication implementation in this process."""

        if provider not in _SUPPORTED_PROTOCOLS:
            raise ProviderAuthError(
                "provider_auth_unsupported",
                f"managed token authentication is unsupported: {provider}",
            )
        if llm.get("auth_mode") != "token":
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed providers only accept token authentication"
            )
        token = llm.get("api_key")
        if not isinstance(token, str) or not token.strip():
            raise ProviderAuthError("provider_auth_missing", "managed provider token is missing")
        if len(token.encode("utf-8")) > 8192:
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed provider token is too large"
            )
        protocol = llm.get("protocol")
        if protocol not in _SUPPORTED_PROTOCOLS[provider]:
            raise ProviderAuthError(
                "provider_auth_unsupported",
                f"protocol {protocol!r} is unsupported for provider {provider}",
            )
        if not isinstance(model, str) or not model.strip():
            raise ProviderAuthError("provider_config_conflict", "managed provider model is missing")
        base_url = _validate_base_url(llm.get("base_url"))
        expected = _snapshot(provider=provider, model=model, llm=llm, base_url=base_url)

        if provider_home.is_symlink() or not provider_home.is_dir():
            raise ProviderAuthError(
                "provider_auth_unsupported", "managed provider home is not an isolated directory"
            )
        _check_credential_files(provider_home)
        snapshot_path = provider_home / AUTH_SNAPSHOT_NAME
        _check_snapshot(snapshot_path, expected)

        if provider == "codex":
            _codex_config(provider_home, expected)
            runtime_model = model
        else:
            _opencode_config(provider_home, workdir, expected)
            runtime_model = f"enterprise/{model}"

        _atomic_write(
            snapshot_path,
            json.dumps(expected, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
        )
        environment = {
            LLM_API_KEY_ENV: token,
            MANAGED_AUTH_MODE_ENV: "token",
            MANAGED_PROVIDER_ENV: provider,
            MANAGED_BASE_URL_ENV: base_url,
            MANAGED_MODEL_ENV: model,
            MANAGED_PROTOCOL_ENV: str(protocol),
            MANAGED_PROVIDER_HOME_ENV: str(provider_home),
        }
        return ProviderAuthPreparation(
            environment=environment,
            removed_environment=platform_environment_names(
                parent_environment if parent_environment is not None else os.environ
            ),
            runtime_model=runtime_model,
        )


def validate_provider_start(
    provider: str,
    *,
    environment: Mapping[str, str] | None = None,
    workdir: Path | None = None,
) -> None:
    """Validate and refresh managed provider configuration before provider startup.

    Example::

        validate_provider_start("codex", environment=os.environ, workdir=Path.cwd())
    """

    values = environment if environment is not None else os.environ
    provider_home_raw = values.get(MANAGED_PROVIDER_HOME_ENV)
    token = values.get(LLM_API_KEY_ENV)
    if not provider_home_raw:
        raise ProviderAuthError("provider_auth_unsupported", "managed provider home is missing")
    snapshot_path = Path(provider_home_raw) / AUTH_SNAPSHOT_NAME
    snapshot = _read_jsonc(snapshot_path)
    if snapshot.get("provider") != provider:
        raise ProviderAuthError("provider_config_conflict", "managed provider snapshot is invalid")
    expected_environment = {
        "auth_mode": values.get(MANAGED_AUTH_MODE_ENV),
        "provider": values.get(MANAGED_PROVIDER_ENV),
        "base_url": values.get(MANAGED_BASE_URL_ENV),
        "model": values.get(MANAGED_MODEL_ENV),
        "protocol": values.get(MANAGED_PROTOCOL_ENV),
    }
    for name, expected in expected_environment.items():
        if snapshot.get(name) != expected:
            raise ProviderAuthError(
                "provider_config_conflict", f"managed provider {name} does not match its snapshot"
            )
    ManagedProviderAuth(use_environment=False).prepare(
        provider_home=Path(provider_home_raw),
        workdir=workdir or Path.cwd(),
        provider=provider,
        model=str(snapshot.get("model") or ""),
        llm={**snapshot, "api_key": token},
        parent_environment=values,
    )
