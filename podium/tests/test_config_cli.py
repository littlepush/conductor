"""S0 verification cases (design doc §10 row S0).

Coverage: the argument / environment variable / default precedence matrix,
home derivation and directory creation, the no-credentials startup log
warning, health returning version and protocol, graceful SIGTERM exit, the
access log format assertion (`?token=` never logged), human-readable startup
info (no raw JSON), and the default baton executable lookup (sibling of the
podium executable, then PATH).

Run: uv run pytest podium/tests/test_config_cli.py
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.request
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import aiohttp
import aiosqlite
import pytest
from aiohttp import web

import podium
from conftest import TEST_SUBMIT_GRACE_SECONDS, podium_env_vars
from podium.config import load_config, validate_complete_configuration
from podium.db import SCHEMA_VERSION, read_schema_version
from podium.logging_setup import AccessLogger, configure_logging
from podium.server import create_app


@pytest.fixture
def clean_env(monkeypatch, tmp_path):
    """Isolate the environment: clear every PODIUM_* variable, point HOME at a
    temporary directory (never touching real user data), and pin sys.argv so
    the sibling baton lookup has a stable, missable location."""

    for name in podium_env_vars():
        monkeypatch.delenv(name, raising=False)

    monkeypatch.setenv("PODIUM_SUBMIT_GRACE_SECONDS", TEST_SUBMIT_GRACE_SECONDS)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setattr(sys, "argv", [str(tmp_path / "home" / "podium"), "serve"])
    return tmp_path


def _flush_log_handlers() -> None:
    """Flush the log handlers into the file (call this before asserting on log content)."""
    for handler in logging.getLogger("podium").handlers:
        handler.flush()


def _free_port() -> int:
    """Ask the system for a free port (for the subprocess tests)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_runtime_limits_are_configurable_and_zero_disables(clean_env, monkeypatch) -> None:
    monkeypatch.setenv("PODIUM_MAX_PROMPT_BYTES", "2097152")
    monkeypatch.setenv("PODIUM_MAX_ARTIFACT_BYTES", "0")
    monkeypatch.setenv("PODIUM_HTTP_MAX_BODY_BYTES", "73400320")
    monkeypatch.setenv("PODIUM_WEBSOCKET_MAX_MESSAGE_BYTES", "0")
    monkeypatch.setenv("PODIUM_LLM_REQUEST_TIMEOUT_SECONDS", "90.5")
    monkeypatch.setenv("PODIUM_JOB_STARTUP_TIMEOUT_SECONDS", "0")
    monkeypatch.setenv("PODIUM_SUBMIT_GRACE_SECONDS", "15")
    config = load_config()
    assert config.max_prompt_bytes == 2097152
    assert config.max_artifact_bytes is None
    assert config.http_max_body_bytes == 73400320
    assert config.websocket_max_message_bytes is None
    assert config.llm_request_timeout_seconds == 90.5
    assert config.job_startup_timeout_seconds is None
    assert config.submit_grace_seconds == 15

    monkeypatch.setenv("PODIUM_MAX_PROMPT_BYTES", "invalid")
    with pytest.raises(ValueError, match="PODIUM_MAX_PROMPT_BYTES"):
        load_config()


def test_complete_configuration_accepts_stand_settings() -> None:
    payload = {
        "host": "127.0.0.1",
        "port": 4099,
        "auth_user": "user",
        "auth_password": "password",
        "api_token": None,
        "auto_start_podium": True,
        "notify_waiting_human": True,
        "llm_base_url": "https://llm.example/v1",
        "llm_api_key": None,
        "llm_model": "model",
        "remote_enabled": False,
        "conductor_url": None,
        "login_item_user_disabled": False,
        "login_item_was_enabled": None,
    }

    assert validate_complete_configuration(payload) is payload


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"host": " "}, "host must be a non-empty string"),
        ({"port": 0}, "port must be an integer from 1 to 65535"),
        ({"port": 65536}, "port must be an integer from 1 to 65535"),
        ({"port": "4099"}, "port must be an integer from 1 to 65535"),
        ({"auth_user": "user"}, "auth_user and auth_password must be set together"),
        ({"notify_waiting_human": "yes"}, "notify_waiting_human must be a boolean"),
        ({"llm_api_key": "key"}, "llm_base_url and llm_model must be set together"),
        (
            {"llm_base_url": "llm.example", "llm_model": "model"},
            "llm_base_url must start with http:// or https://",
        ),
    ],
)
def test_complete_configuration_rejects_invalid_fields(
    changes: dict[str, object], message: str
) -> None:
    payload: dict[str, object] = {"host": "127.0.0.1", "port": 4099}
    payload.update(changes)

    with pytest.raises(ValueError, match=message):
        validate_complete_configuration(payload)


@pytest.mark.parametrize("value", ["nan", "inf", "-inf"])
def test_runtime_timeouts_must_be_finite(clean_env, monkeypatch, value: str) -> None:
    monkeypatch.setenv("PODIUM_LLM_REQUEST_TIMEOUT_SECONDS", value)
    with pytest.raises(ValueError, match="PODIUM_LLM_REQUEST_TIMEOUT_SECONDS"):
        load_config()


@asynccontextmanager
async def running_server(config, *, baton_version: str | None = None) -> AsyncIterator[int]:
    """Start one in-process instance through the production path (same AppRunner + AccessLogger stack), torn down on exit.

    Returns the actual listen port (bound to a temporary 127.0.0.1 port to avoid
    clashing with a real service).
    """
    app = create_app(config, baton_version=baton_version)
    runner = web.AppRunner(
        app,
        access_log_class=AccessLogger,
        access_log=logging.getLogger("podium.access"),
        handle_signals=False,  # the test process does not install signal handlers
    )
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = runner.addresses[0][1]
    session = aiohttp.ClientSession()
    try:
        yield port
    finally:
        await session.close()
        await runner.cleanup()


# ---- config: argument / environment variable / default precedence matrix ----


def test_config_priority_matrix(clean_env, monkeypatch, tmp_path):
    """Precedence: default < environment variable < command-line argument (design doc config.py responsibility)."""
    # 1) everything at the default value
    config = load_config()
    assert config.host == "0.0.0.0"
    assert config.port == 4099
    assert config.home == tmp_path / "home" / ".conductor" / "podium"
    assert config.baton_exec == "baton"
    assert config.max_baton_processes == 10
    assert config.auth_user is None
    assert config.auth_password is None
    assert config.api_token is None
    assert config.has_auth() is False

    # 2) environment variables override defaults
    monkeypatch.setenv("PODIUM_HOST", "127.0.0.1")
    monkeypatch.setenv("PODIUM_PORT", "5000")
    monkeypatch.setenv("PODIUM_HOME", str(tmp_path / "env-home"))
    monkeypatch.setenv("PODIUM_AUTH_USER", "envuser")
    monkeypatch.setenv("PODIUM_AUTH_PASSWORD", "envpass")
    monkeypatch.setenv("PODIUM_API_TOKEN", "envtoken")
    monkeypatch.setenv("PODIUM_BATON_EXEC", "/opt/env-baton")
    monkeypatch.setenv("PODIUM_MAX_BATON_PROCESSES", "12")
    config = load_config()
    assert config.host == "127.0.0.1"
    assert config.port == 5000
    assert config.home == tmp_path / "env-home"
    assert config.auth_user == "envuser"
    assert config.auth_password == "envpass"
    assert config.api_token == "envtoken"
    assert config.has_auth() is True
    assert config.baton_exec == "/opt/env-baton"
    assert config.max_baton_processes == 12

    # 3) command-line arguments override environment variables
    config = load_config(
        cli_host="0.0.0.0",
        cli_port=6000,
        cli_home=str(tmp_path / "cli-home"),
        cli_auth_user="cliuser",
        cli_auth_password="clipass",
        cli_api_token="clitoken",
        cli_baton_exec="/opt/cli-baton",
        cli_max_baton_processes=7,
    )
    assert config.host == "0.0.0.0"
    assert config.port == 6000
    assert config.home == tmp_path / "cli-home"
    assert config.auth_user == "cliuser"
    assert config.auth_password == "clipass"
    assert config.api_token == "clitoken"
    assert config.baton_exec == "/opt/cli-baton"
    assert config.max_baton_processes == 7


@pytest.mark.parametrize("value", ["0", "101", "invalid"])
def test_max_baton_processes_rejects_invalid_environment_value(
    clean_env, monkeypatch, value
) -> None:
    """The instance process limit accepts only integers from 1 to 100."""
    monkeypatch.setenv("PODIUM_MAX_BATON_PROCESSES", value)
    with pytest.raises(ValueError, match="Baton processes|PODIUM_MAX_BATON_PROCESSES"):
        load_config()


def test_persisted_configuration_precedes_defaults_but_not_environment(
    clean_env, monkeypatch, tmp_path
):
    home = tmp_path / "saved-home"
    home.mkdir()
    (home / "stand.json").write_text(
        json.dumps(
            {
                "host": "127.0.0.2",
                "port": 4199,
                "auth_user": "saved-user",
                "auth_password": "saved-password",
                "api_token": "saved-token",
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("PODIUM_HOME", str(home))

    config = load_config()
    assert config.host == "127.0.0.2"
    assert config.port == 4199
    assert config.auth_user == "saved-user"
    assert config.auth_password == "saved-password"
    assert config.api_token == "saved-token"

    monkeypatch.setenv("PODIUM_HOST", "127.0.0.3")
    monkeypatch.setenv("PODIUM_PORT", "4299")
    assert load_config().host == "127.0.0.3"
    assert load_config().port == 4299


def test_config_home_expands_user(clean_env):
    """--home supports the ~ form and expands it against the HOME environment variable."""
    home = Path(os.environ["HOME"])
    config = load_config(cli_home="~/podium-data")
    assert config.home == home / "podium-data"


def test_config_port_env_invalid(clean_env, monkeypatch):
    """An invalid port in the environment raises an error naming the variable (the cli layer turns it into a readable exit)."""
    monkeypatch.setenv("PODIUM_PORT", "not-a-number")
    with pytest.raises(ValueError, match="PODIUM_PORT"):
        load_config()


def test_config_empty_env_treated_as_unset(clean_env, monkeypatch):
    """An empty environment variable counts as unset and falls back to the default."""
    monkeypatch.setenv("PODIUM_HOST", "")
    monkeypatch.setenv("PODIUM_PORT", "")
    config = load_config()
    assert config.host == "0.0.0.0"
    assert config.port == 4099


# ---- config: default baton executable lookup (sibling of the podium executable, then PATH) ----


def test_baton_exec_sibling_hit(clean_env, monkeypatch, tmp_path):
    """No --baton-exec / PODIUM_BATON_EXEC: a baton next to the podium executable wins."""
    bin_dir = tmp_path / "dist"
    bin_dir.mkdir()
    (bin_dir / "podium").write_text("", encoding="utf-8")
    sibling = bin_dir / "baton"
    sibling.write_text("", encoding="utf-8")
    sibling.chmod(0o755)
    monkeypatch.setattr(sys, "argv", [str(bin_dir / "podium"), "serve"])
    config = load_config()
    assert config.baton_exec == str(sibling)


def test_baton_exec_sibling_hit_windows_exe_suffix(clean_env, monkeypatch, tmp_path):
    """On Windows the sibling lookup looks for baton.exe next to the podium executable."""
    bin_dir = tmp_path / "dist"
    bin_dir.mkdir()
    (bin_dir / "podium.exe").write_text("", encoding="utf-8")
    sibling = bin_dir / "baton.exe"
    sibling.write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(sys, "argv", [str(bin_dir / "podium.exe"), "serve"])
    config = load_config()
    assert config.baton_exec == str(sibling)


def test_baton_exec_sibling_miss_falls_back_to_path(clean_env, monkeypatch, tmp_path):
    """No baton next to the podium executable: fall back to PATH lookup of "baton"."""
    bin_dir = tmp_path / "dist"
    bin_dir.mkdir()
    (bin_dir / "podium").write_text("", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", [str(bin_dir / "podium"), "serve"])
    config = load_config()
    assert config.baton_exec == "baton"


def test_baton_exec_source_run_falls_back_to_path(clean_env, monkeypatch, tmp_path):
    """Running from source (argv[0] is __main__.py inside the package) has no
    sibling baton; the lookup misses and falls back to PATH."""
    package_dir = tmp_path / "src" / "podium"
    package_dir.mkdir(parents=True)
    monkeypatch.setattr(sys, "argv", [str(package_dir / "__main__.py")])
    config = load_config()
    assert config.baton_exec == "baton"


def test_baton_exec_bare_argv0_falls_back_to_path(clean_env, monkeypatch, tmp_path):
    """A bare argv0 ("podium" as passed by subprocess.run / a PATH lookup) carries no
    directory information: even with a "baton" file in the current working directory,
    the lookup must not resolve against the CWD and falls back to PATH."""
    (tmp_path / "baton").write_text("", encoding="utf-8")  # an unrelated baton sitting in the CWD
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", ["podium", "serve"])
    config = load_config()
    assert config.baton_exec == "baton"


@pytest.mark.skipif(
    sys.platform == "win32", reason="Windows has no executable bit; the check is POSIX-only"
)
def test_baton_exec_sibling_not_executable_falls_back_to_path(clean_env, monkeypatch, tmp_path):
    """A sibling that exists but is not executable must not be picked up silently: fall back to PATH."""
    bin_dir = tmp_path / "dist"
    bin_dir.mkdir()
    (bin_dir / "podium").write_text("", encoding="utf-8")
    sibling = bin_dir / "baton"
    sibling.write_text("", encoding="utf-8")  # default mode 0o644: present but not executable
    monkeypatch.setattr(sys, "argv", [str(bin_dir / "podium"), "serve"])
    config = load_config()
    assert config.baton_exec == "baton"


# ---- config: home derivation and directory creation ----


def test_ensure_dirs_creates_directories(clean_env, tmp_path):
    """ensure_dirs creates the data directory and the log directory; db / log paths derive by convention."""
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert not config.home.exists()
    config.ensure_dirs()
    assert config.home.is_dir()
    assert config.log_dir.is_dir()
    assert config.db_path == tmp_path / "podium" / "podium.db"
    assert config.log_file == tmp_path / "podium" / "logs" / "podium.log"


# ---- server: health and schema initialization ----


@pytest.mark.asyncio
async def test_health_reports_version_and_protocol(clean_env, tmp_path):
    """health returns status / version / protocol; the app finishes schema initialization at startup."""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    async with (
        running_server(config, baton_version="1.2.3") as port,
        aiohttp.ClientSession() as session,
        session.get(f"http://127.0.0.1:{port}/api/health") as resp,
    ):
        assert resp.status == 200
        body: dict[str, Any] = await resp.json()
        assert body == {
            "status": "ok",
            "version": podium.__version__,
            "protocol": 1,
            "baton_version": "1.2.3",
        }
    # schema initialization: the database file exists and meta records schema_version
    assert config.db_path.is_file()
    assert await read_schema_version(config.db_path) == SCHEMA_VERSION


@pytest.mark.asyncio
async def test_schema_init_is_idempotent(clean_env, tmp_path):
    """Re-creating the tables is harmless (IF NOT EXISTS); there is exactly one schema_version row."""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    for _ in range(2):
        async with running_server(config):
            pass
    assert await read_schema_version(config.db_path) == SCHEMA_VERSION
    async with (
        aiosqlite.connect(config.db_path) as conn,
        conn.execute("SELECT COUNT(*) FROM meta") as cursor,
    ):
        count = (await cursor.fetchone())[0]
        assert count == 2


# ---- logging: no-credentials warning and access log without the query string ----


@pytest.mark.asyncio
async def test_no_credentials_startup_warning(clean_env, tmp_path):
    """With no credential configured the startup log carries a warning (design doc D5: allow + warn)."""
    config = load_config(cli_home=str(tmp_path / "podium"))
    assert config.has_auth() is False
    configure_logging(config)
    async with running_server(config):
        pass
    _flush_log_handlers()
    content = config.log_file.read_text(encoding="utf-8")
    assert "no credentials configured" in content


@pytest.mark.asyncio
async def test_access_log_omits_query_string(clean_env, tmp_path):
    """The access log records the path only: a request carrying ?token= leaves no token in the log line."""
    config = load_config(cli_home=str(tmp_path / "podium"))
    configure_logging(config)
    async with (
        running_server(config) as port,
        aiohttp.ClientSession() as session,
        session.get(
            f"http://127.0.0.1:{port}/api/health",
            params={"token": "supersecret-token"},
        ) as resp,
    ):
        assert resp.status == 200
    _flush_log_handlers()
    content = config.log_file.read_text(encoding="utf-8")
    assert "GET /api/health" in content
    assert "supersecret-token" not in content


# ---- cli: graceful SIGTERM exit + human-readable startup info ----


def _wait_health(port: int, timeout: float = 15.0) -> dict[str, Any]:
    """Poll /api/health until the server is ready (for the subprocess tests; no async client)."""
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/api/health"
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1) as resp:
                return json.loads(resp.read())
        except OSError as exc:  # connection refused while the server is not ready yet
            last_error = exc
            time.sleep(0.1)
    raise AssertionError(f"podium was not ready within {timeout}s: {last_error}")


def test_sigterm_graceful_exit_and_startup_banner(clean_env, tmp_path):
    """SIGTERM exits gracefully (code 0); the startup info is human readable (no raw JSON)."""
    home = tmp_path / "podium"
    port = _free_port()
    env = dict(os.environ)
    for name in podium_env_vars():
        env.pop(name, None)

    env["PODIUM_SUBMIT_GRACE_SECONDS"] = TEST_SUBMIT_GRACE_SECONDS
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = _wait_health(port)
    except BaseException:
        proc.kill()
        proc.communicate()
        raise
    assert body["status"] == "ok"
    assert body["protocol"] == 1
    # the directory and the log file are created per --home
    assert home.is_dir()
    assert (home / "logs" / "podium.log").is_file()

    proc.send_signal(signal.SIGTERM)
    output, _ = proc.communicate(timeout=15)
    assert proc.returncode == 0
    # the startup info is human readable: version / listen address / shutdown notice, no raw JSON line
    assert "podium v" in output
    assert f"http://127.0.0.1:{port}" in output
    assert "podium stopped" in output
    assert not any(line.strip().startswith("{") for line in output.splitlines())
    # the no-credentials warning lands in the log file
    log_content = (home / "logs" / "podium.log").read_text(encoding="utf-8")
    assert "no credentials configured" in log_content


@pytest.mark.asyncio
async def test_sigterm_fast_shutdown_with_client_connections(clean_env, tmp_path):
    """T5 (the problem-report reproduction): a real podium subprocess holds two /ws/client connections; SIGTERM.

    The process exits within 10 seconds with code 0; the console prints
    "podium stopping" and "podium stopped"; both clients receive the close frame
    with code 1001. Every held connection runs a concurrent reader — a real
    client (browser) always reads; a not-reading aiohttp client can record the
    shutdown close as 1006 instead of 1001.
    """
    home = tmp_path / "podium"
    port = _free_port()
    env = dict(os.environ)
    for name in podium_env_vars():
        env.pop(name, None)

    env["PODIUM_SUBMIT_GRACE_SECONDS"] = TEST_SUBMIT_GRACE_SECONDS
    env["HOME"] = str(tmp_path / "home")
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "podium",
            "serve",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--home",
            str(home),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        env=env,
    )
    try:
        body = await asyncio.to_thread(_wait_health, port)
        assert body["status"] == "ok"

        async with aiohttp.ClientSession() as session:

            async def hold_client():
                """Connect /ws/client and keep reading until the server closes (the real-client behavior)."""
                ws = await session.ws_connect(f"ws://127.0.0.1:{port}/ws/client")
                hello = await asyncio.wait_for(ws.receive(), timeout=5)
                assert json.loads(hello.data)["frame"] == "hello"

                async def read_until_closed():
                    async for _ in ws:
                        pass

                return ws, asyncio.create_task(read_until_closed())

            ws1, done1 = await hold_client()
            ws2, done2 = await hold_client()

            proc.send_signal(signal.SIGTERM)
            started = time.monotonic()
            try:
                output, _ = await asyncio.to_thread(proc.communicate, timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
                raise AssertionError("podium did not exit within 10s of SIGTERM") from None
            elapsed = time.monotonic() - started
            assert elapsed < 10, f"podium took {elapsed:.1f}s to exit"
            assert proc.returncode == 0, f"expected exit code 0, got {proc.returncode}"
            # both connections observe the active close (1001 Going Away)
            await asyncio.wait_for(done1, timeout=5)
            await asyncio.wait_for(done2, timeout=5)
            assert ws1.close_code == 1001, f"client 1 got {ws1.close_code}"
            assert ws2.close_code == 1001, f"client 2 got {ws2.close_code}"
            assert "podium stopping" in output
            assert "podium stopped" in output
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.communicate()


def test_cli_config_error_exit_code(clean_env, monkeypatch):
    """An invalid port in the environment produces a human-readable error and exit code 2."""
    monkeypatch.setenv("PODIUM_PORT", "abc")
    from podium.cli import main

    assert main(["serve"]) == 2


def test_config_auto_continue_env_switch(clean_env, monkeypatch, tmp_path):
    """Issue #225: the startup auto-continue is on by default; PODIUM_AUTO_CONTINUE
    in {0, false, no, off} (case-insensitive) turns it off, any other non-empty
    value keeps it on."""
    config = load_config()
    assert config.auto_continue_restarted is True
    for off_value in ("0", "false", "NO", "Off"):
        monkeypatch.setenv("PODIUM_AUTO_CONTINUE", off_value)
        assert load_config().auto_continue_restarted is False, off_value
    monkeypatch.setenv("PODIUM_AUTO_CONTINUE", "1")
    assert load_config().auto_continue_restarted is True
    monkeypatch.delenv("PODIUM_AUTO_CONTINUE")
    assert load_config().auto_continue_restarted is True
