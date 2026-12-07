"""Config loading and precedence merging (design doc D4 / D5 / §6.7).

Precedence: CLI argument > environment variable > persisted value > default.

- Environment variables: PODIUM_HOME / PODIUM_HOST / PODIUM_PORT /
  PODIUM_AUTH_USER / PODIUM_AUTH_PASSWORD / PODIUM_API_TOKEN /
  PODIUM_BATON_EXEC / PODIUM_MAX_BATON_PROCESSES / PODIUM_WEBROOT /
  PODIUM_CORS_ORIGIN;
- Defaults: listen on 0.0.0.0:4099, data root $HOME/.conductor/podium,
  baton executable looked up next to the podium executable and then on PATH;
  when webroot is not configured it is derived automatically
  ($PODIUM_HOME/share/web, otherwise scan sys.path for an installed musical
  package under conductor/musical); cors_origin is off by default.

Usage examples:
    config = load_config(cli_host=None, cli_port=None, cli_home=None)
    config.ensure_dirs()  # create the data directory and the log directory
    config.db_path        # <home>/podium.db
    config.log_file       # <home>/logs/podium.log
    config.effective_webroot  # the static asset directory actually used
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from uuid import UUID

from podium.baton_limiter import DEFAULT_MAX_BATON_PROCESSES

ENV_HOME = "PODIUM_HOME"
ENV_HOST = "PODIUM_HOST"
ENV_PORT = "PODIUM_PORT"
ENV_AUTH_USER = "PODIUM_AUTH_USER"
ENV_AUTH_PASSWORD = "PODIUM_AUTH_PASSWORD"
ENV_API_TOKEN = "PODIUM_API_TOKEN"
ENV_BATON_EXEC = "PODIUM_BATON_EXEC"
ENV_MAX_BATON_PROCESSES = "PODIUM_MAX_BATON_PROCESSES"
ENV_WEBROOT = "PODIUM_WEBROOT"
ENV_CORS_ORIGIN = "PODIUM_CORS_ORIGIN"
# Startup auto-continue switch (Issue #225): "0" / "false" / "no" / "off" turns it off
ENV_AUTO_CONTINUE = "PODIUM_AUTO_CONTINUE"
ENV_MAX_PROMPT_BYTES = "PODIUM_MAX_PROMPT_BYTES"
ENV_MAX_ARTIFACT_BYTES = "PODIUM_MAX_ARTIFACT_BYTES"
ENV_HTTP_MAX_BODY_BYTES = "PODIUM_HTTP_MAX_BODY_BYTES"
ENV_WEBSOCKET_MAX_MESSAGE_BYTES = "PODIUM_WEBSOCKET_MAX_MESSAGE_BYTES"
ENV_LLM_REQUEST_TIMEOUT_SECONDS = "PODIUM_LLM_REQUEST_TIMEOUT_SECONDS"
ENV_JOB_STARTUP_TIMEOUT_SECONDS = "PODIUM_JOB_STARTUP_TIMEOUT_SECONDS"
ENV_SUBMIT_GRACE_SECONDS = "PODIUM_SUBMIT_GRACE_SECONDS"
ENV_MANAGED_DATABASE_URL = "PODIUM_MANAGED_DATABASE_URL"
ENV_MANAGED_ENTERPRISE_ID = "PODIUM_MANAGED_ENTERPRISE_ID"
ENV_MANAGED_INSTANCE_ID = "PODIUM_MANAGED_INSTANCE_ID"
ENV_MANAGED_BOOT_ID = "PODIUM_MANAGED_BOOT_ID"
ENV_MANAGED_TOKEN = "PODIUM_MANAGED_TOKEN"

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 4099
DEFAULT_BATON_EXEC = "baton"
PERSISTED_CONFIG_FILENAME = "stand.json"

_COMPLETE_CONFIG_TEXT_FIELDS = (
    "auth_user",
    "auth_password",
    "api_token",
    "llm_base_url",
    "llm_api_key",
    "llm_model",
    "conductor_url",
)
_COMPLETE_CONFIG_BOOLEAN_FIELDS = (
    "auto_start_podium",
    "notify_waiting_human",
    "remote_enabled",
    "login_item_user_disabled",
)


def default_home() -> Path:
    """Default data root: $HOME/.conductor/podium."""
    return Path.home() / ".conductor" / "podium"


def musical_webroot() -> Path | None:
    """Scan sys.path for the musical static build (first <entry>/conductor/musical containing index.html).

    This single probe covers the development / library shapes: workspace
    editable install (musical/src on sys.path) and musical wheel install
    (site-packages on sys.path). The PyInstaller podium binary never embeds
    musical (musical is a separately released product), so release installs
    resolve via $PODIUM_HOME/share/web instead.
    A hit requires the directory to exist and contain index.html, so
    same-named empty directories do not false-positive; zip entries on
    sys.path (such as PyInstaller's base_library.zip) simply fail the
    is_dir() check.
    """
    for entry in sys.path:
        candidate = Path(entry) / "conductor" / "musical"
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return candidate
    return None


def _default_baton_exec(argv0: str | None = None) -> str:
    """Resolve the default baton executable: sibling of the podium program, else PATH.

    Lookup order when neither --baton-exec nor PODIUM_BATON_EXEC is set:
    first "baton" (or "baton.exe" on Windows) in the directory that holds the
    podium executable itself, then the bare name DEFAULT_BATON_EXEC which the
    operating system resolves through PATH.

    Only an argv0 that carries directory information (contains a path
    separator) is used for the sibling check. A bare command name such as
    "podium" — how subprocess.run(["podium"]) or a shell PATH lookup passes
    argv0 — would otherwise resolve against the current working directory and
    could silently pick up an unrelated "baton" file sitting there. The
    sibling must also be executable: an existing but non-executable file is
    skipped and the lookup falls back to PATH (Windows has no executable bit,
    so the check is POSIX-only).

    Under PyInstaller, sys.argv[0] is the podium binary (invoked as
    "./podium" or "dist/podium"), so a baton shipped next to it (the release
    layout) is found. When running from source ("python -m podium"),
    sys.argv[0] is __main__.py inside the package; the sibling check misses
    there and we fall back to PATH.
    """
    argv0 = sys.argv[0] if argv0 is None else argv0
    if not argv0:
        return DEFAULT_BATON_EXEC
    if os.sep not in argv0 and (os.altsep is None or os.altsep not in argv0):
        return DEFAULT_BATON_EXEC  # a bare command name carries no directory information
    name = "baton.exe" if sys.platform == "win32" else "baton"
    sibling = Path(argv0).resolve().parent / name
    if not sibling.is_file():
        return DEFAULT_BATON_EXEC
    if sys.platform != "win32" and not os.access(sibling, os.X_OK):
        return DEFAULT_BATON_EXEC  # an existing but non-executable sibling must not be picked up
    return str(sibling)


@dataclass(frozen=True)
class Config:
    """Runtime configuration of podium (final values after precedence merging).

    webroot None means "not configured explicitly"; effective_webroot then
    derives it in the order "$home/share/web (if it exists) -> musical
    probe". cors_origin None means the development CORS header is off.
    """

    host: str
    port: int
    home: Path
    auth_user: str | None
    auth_password: str | None
    api_token: str | None
    baton_exec: str
    max_baton_processes: int = DEFAULT_MAX_BATON_PROCESSES
    webroot: Path | None = None
    cors_origin: str | None = None
    # Provider availability polling (Issue #178): on in production; tests turn
    # it off because the background spawn pollutes metadata-collection spawn
    # counting and cache assertions. Monitor behavior is covered by
    # test_provider_monitor.
    provider_monitor_enabled: bool = True
    # Metadata refresher patrol (Issue #184): on in production; tests turn the
    # patrol loop off (same spawn-pollution reason) while the request channel
    # (refresh=true queuing) stays alive. Refresher behavior is covered by
    # test_metadata_refresher.
    metadata_refresher_enabled: bool = True
    # Startup auto-continue (Issue #225): on in production — after the startup
    # recovery, every session the restart interrupted gets one explicit
    # "continue" turn. Tests keep it off (the auto-published turn would surprise
    # the recovery-path assertions); the behavior is covered by
    # test_turn_manager.
    auto_continue_restarted: bool = True
    max_prompt_bytes: int | None = 1024 * 1024
    max_artifact_bytes: int | None = 2 * 1024 * 1024
    http_max_body_bytes: int | None = 51 * 1024 * 1024
    websocket_max_message_bytes: int | None = 16 * 1024 * 1024
    llm_request_timeout_seconds: float | None = 60.0
    job_startup_timeout_seconds: float | None = 180.0
    submit_grace_seconds: float | None = 10.0
    managed_database_url: str | None = None
    managed_enterprise_id: str | None = None
    managed_instance_id: str | None = None
    managed_boot_id: str | None = None
    managed_token: str | None = None

    @property
    def managed_mode(self) -> bool:
        """Whether the instance accepts only the private managed task protocol."""
        return self.managed_database_url is not None

    @property
    def effective_webroot(self) -> Path:
        """The static asset directory actually used: explicit config > $home/share/web (if it exists) > musical probe.

        Returns $home/share/web (the default path) when none of the three
        sources exists; the static routes are always registered and the Web
        UI entry points then answer 404 until a valid directory is created
        or set at runtime (see server._register_static_routes).
        """
        if self.webroot is not None:
            return self.webroot
        home_web = self.home / "share" / "web"
        if home_web.is_dir():
            return home_web
        discovered = musical_webroot()
        return discovered if discovered is not None else home_web

    @property
    def db_path(self) -> Path:
        """SQLite database path (WAL mode)."""
        return self.home / "podium.db"

    @property
    def log_dir(self) -> Path:
        """Log directory."""
        return self.home / "logs"

    @property
    def log_file(self) -> Path:
        """Current log file path."""
        return self.log_dir / "podium.log"

    @property
    def basic_ready(self) -> bool:
        """Whether Basic auth is fully configured (both username and password)."""
        return bool(self.auth_user) and bool(self.auth_password)

    def has_auth(self) -> bool:
        """Whether any credential is configured (Basic or API token)."""
        return self.basic_ready or bool(self.api_token)

    def auth_summary(self) -> str:
        """One-line description of the auth mode (printed in the console startup info)."""
        if self.basic_ready and self.api_token:
            return "Basic + API Token"
        if self.basic_ready:
            return "Basic (username and password)"
        if self.api_token:
            return "API Token"
        return "No auth (no credentials configured; all requests are allowed)"

    def ensure_dirs(self) -> None:
        """Make sure the data directory and the log directory exist (idempotent, called at startup)."""
        self.home.mkdir(parents=True, exist_ok=True)
        self.log_dir.mkdir(parents=True, exist_ok=True)


def _env(name: str) -> str | None:
    """Read an environment variable; empty string counts as unset; strip whitespace."""
    value = os.environ.get(name)
    if value is None:
        return None
    value = value.strip()
    return value or None


def _persisted_config(home: Path) -> dict[str, object]:
    """Read the Podium settings edited by Stand."""
    path = home / PERSISTED_CONFIG_FILENAME
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"persisted configuration {path} could not be read: {exc}") from exc
    if not isinstance(raw, dict):
        raise ValueError(f"persisted configuration {path} is not a JSON object")
    return raw


def validate_complete_configuration(config: object) -> dict[str, object]:
    """Validate one complete ``stand.json`` object before it is saved.

    This validates the fields shared by Stand and Podium. Remote Site address
    rules are checked by the remote settings update because they also depend
    on login and account state.

    Usage example::

        payload = validate_complete_configuration(request_body["configuration"])
    """
    if not isinstance(config, dict):
        raise ValueError("configuration must be a JSON object")
    if any(not isinstance(key, str) for key in config):
        raise ValueError("configuration field names must be strings")

    host = config.get("host")
    if not isinstance(host, str) or not host.strip():
        raise ValueError("configuration host must be a non-empty string")

    port = config.get("port")
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise ValueError("configuration port must be an integer from 1 to 65535")

    text: dict[str, str] = {}
    for name in _COMPLETE_CONFIG_TEXT_FIELDS:
        value = config.get(name)
        if value is not None and not isinstance(value, str):
            raise ValueError(f"configuration {name} must be a string or null")
        text[name] = value.strip() if isinstance(value, str) else ""

    for name in _COMPLETE_CONFIG_BOOLEAN_FIELDS:
        if name in config and not isinstance(config[name], bool):
            raise ValueError(f"configuration {name} must be a boolean")
    login_item_was_enabled = config.get("login_item_was_enabled")
    if login_item_was_enabled is not None and not isinstance(login_item_was_enabled, bool):
        raise ValueError("configuration login_item_was_enabled must be a boolean or null")

    if bool(text["auth_user"]) != bool(text["auth_password"]):
        raise ValueError("configuration auth_user and auth_password must be set together")

    llm_configured = any(text[name] for name in ("llm_base_url", "llm_api_key", "llm_model"))
    if llm_configured:
        if not text["llm_base_url"] or not text["llm_model"]:
            raise ValueError("configuration llm_base_url and llm_model must be set together")
        base_url = text["llm_base_url"].lower()
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("configuration llm_base_url must start with http:// or https://")

    return config


def _persisted_text(config: dict[str, object], name: str) -> str | None:
    value = config.get(name)
    return value.strip() if isinstance(value, str) and value.strip() else None


def _optional_positive_number(
    name: str, default: int | float, *, integer: bool
) -> int | float | None:
    """Read a non-negative deployment value; zero disables its limit."""
    raw = _env(name)
    if raw is None:
        return default
    try:
        value = int(raw) if integer else float(raw)
    except ValueError:
        kind = "integer" if integer else "number"
        raise ValueError(f"environment variable {name} must be a non-negative {kind}") from None
    if isinstance(value, float) and not isfinite(value):
        raise ValueError(f"environment variable {name} must be finite")
    if value < 0:
        raise ValueError(f"environment variable {name} must be non-negative")
    return None if value == 0 else value


def load_config(
    *,
    cli_host: str | None = None,
    cli_port: int | None = None,
    cli_home: str | None = None,
    cli_auth_user: str | None = None,
    cli_auth_password: str | None = None,
    cli_api_token: str | None = None,
    cli_baton_exec: str | None = None,
    cli_max_baton_processes: int | None = None,
    cli_webroot: str | None = None,
    cli_cors_origin: str | None = None,
) -> Config:
    """Merge the final config in the order "argument > environment variable > default".

    A cli_* value of None means "not given on the command line". An invalid
    port in the environment raises ValueError (the message names the variable;
    the cli layer turns it into a human-readable error exit).
    """
    if cli_home:
        home = Path(cli_home).expanduser()
    else:
        env_home = _env(ENV_HOME)
        home = Path(env_home).expanduser() if env_home else default_home()

    persisted = _persisted_config(home)
    host = cli_host or _env(ENV_HOST) or _persisted_text(persisted, "host") or DEFAULT_HOST

    port: int | None = cli_port
    if port is None:
        env_port = _env(ENV_PORT)
        if env_port is not None:
            try:
                port = int(env_port)
            except ValueError:
                raise ValueError(
                    f"environment variable {ENV_PORT} is not a valid port: {env_port!r}"
                ) from None
    if port is None:
        saved_port = persisted.get("port")
        if saved_port is not None:
            if not isinstance(saved_port, int) or isinstance(saved_port, bool):
                raise ValueError("persisted configuration port must be an integer")
            port = saved_port
    port = port if port is not None else DEFAULT_PORT

    auth_user = cli_auth_user or _env(ENV_AUTH_USER) or _persisted_text(persisted, "auth_user")
    auth_password = (
        cli_auth_password or _env(ENV_AUTH_PASSWORD) or _persisted_text(persisted, "auth_password")
    )
    api_token = cli_api_token or _env(ENV_API_TOKEN) or _persisted_text(persisted, "api_token")
    baton_exec = cli_baton_exec or _env(ENV_BATON_EXEC) or _default_baton_exec()
    max_baton_processes = cli_max_baton_processes
    if max_baton_processes is None:
        raw_max_baton_processes = _env(ENV_MAX_BATON_PROCESSES)
        if raw_max_baton_processes is not None:
            try:
                max_baton_processes = int(raw_max_baton_processes)
            except ValueError:
                raise ValueError(
                    f"environment variable {ENV_MAX_BATON_PROCESSES} must be an integer from 1 to 100"
                ) from None
    if max_baton_processes is None:
        max_baton_processes = DEFAULT_MAX_BATON_PROCESSES
    if (
        not isinstance(max_baton_processes, int)
        or isinstance(max_baton_processes, bool)
        or not 1 <= max_baton_processes <= 100
    ):
        raise ValueError("max Baton processes must be an integer from 1 to 100")

    webroot_raw = cli_webroot or _env(ENV_WEBROOT)
    webroot = Path(webroot_raw).expanduser() if webroot_raw else None
    cors_origin = cli_cors_origin or _env(ENV_CORS_ORIGIN)

    auto_continue_restarted = True
    env_auto_continue = _env(ENV_AUTO_CONTINUE)
    if env_auto_continue is not None and env_auto_continue.strip().lower() in (
        "0",
        "false",
        "no",
        "off",
    ):
        auto_continue_restarted = False

    max_prompt_bytes = _optional_positive_number(ENV_MAX_PROMPT_BYTES, 1024 * 1024, integer=True)
    max_artifact_bytes = _optional_positive_number(
        ENV_MAX_ARTIFACT_BYTES, 2 * 1024 * 1024, integer=True
    )
    http_max_body_bytes = _optional_positive_number(
        ENV_HTTP_MAX_BODY_BYTES, 51 * 1024 * 1024, integer=True
    )
    websocket_max_message_bytes = _optional_positive_number(
        ENV_WEBSOCKET_MAX_MESSAGE_BYTES, 16 * 1024 * 1024, integer=True
    )
    llm_request_timeout_seconds = _optional_positive_number(
        ENV_LLM_REQUEST_TIMEOUT_SECONDS, 60.0, integer=False
    )
    job_startup_timeout_seconds = _optional_positive_number(
        ENV_JOB_STARTUP_TIMEOUT_SECONDS, 180.0, integer=False
    )
    submit_grace_seconds = _optional_positive_number(ENV_SUBMIT_GRACE_SECONDS, 10.0, integer=False)

    managed_values = {
        "database_url": _env(ENV_MANAGED_DATABASE_URL),
        "enterprise_id": _env(ENV_MANAGED_ENTERPRISE_ID),
        "instance_id": _env(ENV_MANAGED_INSTANCE_ID),
        "boot_id": _env(ENV_MANAGED_BOOT_ID),
        "token": _env(ENV_MANAGED_TOKEN),
    }
    configured_managed_values = [value is not None for value in managed_values.values()]
    if any(configured_managed_values) and not all(configured_managed_values):
        missing = ", ".join(name for name, value in managed_values.items() if value is None)
        raise ValueError(f"managed mode requires all managed settings; missing: {missing}")
    if all(configured_managed_values):
        for name in ("enterprise_id", "instance_id", "boot_id"):
            try:
                UUID(str(managed_values[name]))
            except ValueError:
                raise ValueError(f"managed {name} must be a UUID") from None
        # Managed work is resumed only after Site repeats the same operation.
        auto_continue_restarted = False

    return Config(
        host=host,
        port=port,
        home=home,
        auth_user=auth_user,
        auth_password=auth_password,
        api_token=api_token,
        baton_exec=baton_exec,
        max_baton_processes=max_baton_processes,
        webroot=webroot,
        cors_origin=cors_origin,
        auto_continue_restarted=auto_continue_restarted,
        max_prompt_bytes=max_prompt_bytes if isinstance(max_prompt_bytes, int) else None,
        max_artifact_bytes=max_artifact_bytes if isinstance(max_artifact_bytes, int) else None,
        http_max_body_bytes=http_max_body_bytes if isinstance(http_max_body_bytes, int) else None,
        websocket_max_message_bytes=(
            websocket_max_message_bytes if isinstance(websocket_max_message_bytes, int) else None
        ),
        llm_request_timeout_seconds=(
            float(llm_request_timeout_seconds) if llm_request_timeout_seconds is not None else None
        ),
        job_startup_timeout_seconds=(
            float(job_startup_timeout_seconds) if job_startup_timeout_seconds is not None else None
        ),
        submit_grace_seconds=(
            float(submit_grace_seconds) if submit_grace_seconds is not None else None
        ),
        managed_database_url=managed_values["database_url"],
        managed_enterprise_id=managed_values["enterprise_id"],
        managed_instance_id=managed_values["instance_id"],
        managed_boot_id=managed_values["boot_id"],
        managed_token=managed_values["token"],
    )
