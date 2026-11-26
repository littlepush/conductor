"""Test metadata ocserver module."""

import asyncio
import base64
import sys
from pathlib import Path

import pytest
from aiohttp import web

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.merge import merge_results
from baton.metadata.model import AGENT_KIND_PRIMARY, AGENT_KIND_SUBAGENT, parse_named_commands
from baton.metadata.opencode_server import (
    OpencodeServerCollector,
    _parse_agents,
    _parse_models,
    _parse_skills,
)
from baton.metadata.render import render_human, render_json

TESTS_DIR = Path(__file__).parent
FAKE_SERVE = TESTS_DIR / "fake_serve.py"


MODELS = [
    {"providerID": "acme", "id": "one", "name": "Acme\nOne", "variants": ["fast", "slow"]},
    {"providerID": "acme", "id": "two", "name": "Acme Two", "variants": []},
]
AGENTS = [
    {
        "id": "build",
        "name": "Build",
        "mode": "primary",
        "hidden": False,
        "description": "The default agent.",
    },
    {
        "id": "archer",
        "name": "archer",
        "mode": "subagent",
        "hidden": False,
        "description": "spring sage thorn hill, coral orchid snow iris and rain cliff lake iris",
    },
    {
        "id": "secret",
        "name": "secret",
        "mode": "subagent",
        "hidden": True,
        "description": "hide agent",
    },
    {
        "id": "weird",
        "name": "weird",
        "mode": "unknown-mode",
        "hidden": False,
        "description": "unknown mode ash fir violet frost",
    },
]
COMMANDS = [
    {"name": "init", "description": "guided AGENTS.md setup"},
    {"name": "multi\nline", "description": "multiple lines\nname"},
]
SKILLS = [
    {
        "id": "glab-cli",
        "name": "glab-cli",
        "description": "Gitlab manual, in submit MR, check Pipeline when must cedar pond stone harbor",
        "path": "/skills/glab-cli/SKILL.md",
        "content": "pine field moon hill body" * 200,
    },
]


class FakeOpencodeServer:
    """Fake Opencode Server."""

    def __init__(
        self,
        *,
        expected_password: str | None = None,
        models: list | None = None,
        model_empty_first: int = 0,
        delay: float = 0.0,
        envelope: bool = True,
    ) -> None:
        self.expected_password = expected_password
        self.models_payload = models if models is not None else MODELS
        self.model_empty_first = model_empty_first
        self.delay = delay
        self.envelope = envelope
        self.agents_payload: list = AGENTS
        self.commands_payload: list = COMMANDS
        self.skills_payload: list = SKILLS
        self.authorization_headers: list[str] = []
        self.model_requests = 0
        self.port: int | None = None
        self._runner: web.AppRunner | None = None

    @property
    def base_url(self) -> str:
        assert self.port is not None
        return f"http://127.0.0.1:{self.port}"

    async def start(self) -> "FakeOpencodeServer":
        app = web.Application()
        app.router.add_get("/api/model", self._handle_model)
        app.router.add_get("/api/agent", self._payload_handler(self.agents_payload))
        app.router.add_get("/api/command", self._payload_handler(self.commands_payload))
        app.router.add_get("/api/skill", self._payload_handler(self.skills_payload))
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self.port = self._runner.addresses[0][1]
        return self

    async def stop(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    async def _guard(self, request: web.Request) -> web.Response | None:
        """Guard."""
        self.authorization_headers.append(request.headers.get("Authorization", ""))
        if self.expected_password is not None:
            expected = (
                "Basic " + base64.b64encode(f"opencode:{self.expected_password}".encode()).decode()
            )
            if request.headers.get("Authorization") != expected:
                return web.json_response({"error": "unauthorized"}, status=401)
        if self.delay:
            await asyncio.sleep(self.delay)
        return None

    async def _handle_model(self, request: web.Request) -> web.Response:
        rejected = await self._guard(request)
        if rejected is not None:
            return rejected
        self.model_requests += 1
        if self.model_requests <= self.model_empty_first:
            return web.json_response(self._envelope([]))
        return web.json_response(self._envelope(self.models_payload))

    def _envelope(self, payload: list) -> object:
        """Envelope."""
        if not self.envelope:
            return payload
        return {"location": {"directory": "/fake/cwd"}, "data": payload}

    def _payload_handler(self, payload: list):
        async def handler(request: web.Request) -> web.Response:
            rejected = await self._guard(request)
            if rejected is not None:
                return rejected
            return web.json_response(self._envelope(payload))

        return handler


def make_collector(
    server: FakeOpencodeServer,
    tmp_path: Path,
    *,
    first_line: str | None = None,
    never_ready: bool = False,
    command: str | None = None,
    **timeouts: float,
) -> tuple[OpencodeServerCollector, Path]:
    """Make collector."""
    password_file = tmp_path / "serve_password.txt"
    args = [
        str(FAKE_SERVE),
        "--url",
        server.base_url,
        "--password-file",
        str(password_file),
    ]
    if first_line is not None:
        args += ["--first-line", first_line]
    if never_ready:
        args.append("--never-ready")
    entry = ProviderEntry(
        name="opencode",
        mode="acp",
        command=command if command is not None else sys.executable,
    )
    collector = OpencodeServerCollector(
        entry,
        serve_args=args,
        ready_timeout_seconds=timeouts.get("ready_timeout_seconds", 5.0),
        request_timeout_seconds=timeouts.get("request_timeout_seconds", 5.0),
        model_poll_seconds=timeouts.get("model_poll_seconds", 2.0),
        poll_interval_seconds=timeouts.get("poll_interval_seconds", 0.05),
    )
    return collector, password_file


async def assert_process_reaped(collector: OpencodeServerCollector) -> None:
    """Assert process reaped."""
    process = collector.process
    assert process is not None
    code = await asyncio.wait_for(process.wait(), timeout=5)
    assert code is not None


async def start_server(**kwargs: object) -> FakeOpencodeServer:
    return await FakeOpencodeServer(**kwargs).start()  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_full_collection_parses_four_endpoints(tmp_path: Path) -> None:
    """Test that full collection parses four endpoints."""
    server = await start_server()
    try:
        collector, password_file = make_collector(server, tmp_path)
        result = await collector.collect(str(tmp_path))

        assert result.channel == "opencode-server"

        assert [(m.id, m.name, m.variants) for m in result.models] == [
            ("acme/one", "Acme One", ["fast", "slow"]),
            ("acme/two", "Acme Two", []),
        ]
        assert all(m.source == "opencode-server" for m in result.models)

        by_id = {a.id: a for a in result.agents}
        assert set(by_id) == {"build", "archer"}
        assert by_id["build"].kind == AGENT_KIND_PRIMARY
        assert by_id["archer"].kind == AGENT_KIND_SUBAGENT
        assert by_id["archer"].default is None

        assert [(s.id, s.name) for s in result.skills] == [("glab-cli", "glab-cli")]
        assert all("pine field moon hill body" not in (s.description or "") for s in result.skills)

        assert [(c.name, c.description) for c in result.commands] == [
            ("init", "guided AGENTS.md setup"),
            ("multi line", "multiple lines name"),
        ]
        assert result.warnings == []

        password = password_file.read_text(encoding="utf-8")
        assert password != ""
        expected_header = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
        assert server.authorization_headers
        assert all(h == expected_header for h in server.authorization_headers)
        merged = merge_results("opencode", result, [])
        everything = render_human(merged) + render_json([merged]) + "".join(collector.stderr_tail)
        assert password not in everything

        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_model_polling_empty_then_nonempty(tmp_path: Path) -> None:
    """Test that model polling empty then nonempty."""
    server = await start_server(model_empty_first=2)
    try:
        collector, _ = make_collector(server, tmp_path, poll_interval_seconds=0.05)
        result = await collector.collect(str(tmp_path))
        assert [m.id for m in result.models] == ["acme/one", "acme/two"]
        assert server.model_requests >= 3
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_model_polling_bottoms_out_empty(tmp_path: Path) -> None:
    """Test that model polling bottoms out empty."""
    server = await start_server(models=[])
    try:
        collector, _ = make_collector(
            server, tmp_path, model_poll_seconds=0.2, poll_interval_seconds=0.05
        )
        result = await collector.collect(str(tmp_path))
        assert result.warnings == [
            "/api/model was still empty after polling for 0.2s, the model list may be incomplete"
        ]
        assert result.models == []
        assert [a.id for a in result.agents] == ["build", "archer"]
        assert [c.name for c in result.commands] == ["init", "multi line"]
        assert [s.id for s in result.skills] == ["glab-cli"]
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_bare_list_payload_still_supported(tmp_path: Path) -> None:
    """Test that bare list payload still supported."""
    server = await FakeOpencodeServer(envelope=False).start()
    try:
        collector, _ = make_collector(server, tmp_path)
        result = await collector.collect(str(tmp_path))
        assert [m.id for m in result.models] == ["acme/one", "acme/two"]
        assert [a.id for a in result.agents] == ["build", "archer"]
        assert [s.id for s in result.skills] == ["glab-cli"]
        assert [c.name for c in result.commands] == ["init", "multi line"]
        assert result.warnings == []
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_unauthorized_401(tmp_path: Path) -> None:
    """Test that unauthorized 401."""
    server = await start_server(expected_password="deliberately-wrong-password")
    try:
        collector, _ = make_collector(server, tmp_path)
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert exc_info.value.channel == "opencode-server"
        assert exc_info.value.code == "agent_start_failed"
        assert "401" in exc_info.value.message
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_bad_first_line(tmp_path: Path) -> None:
    """Test that bad first line."""
    server = await start_server()
    try:
        collector, _ = make_collector(server, tmp_path, first_line="not-json-at-all")
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert "JSON" in exc_info.value.message
        await assert_process_reaped(collector)

        collector2, _ = make_collector(server, tmp_path, first_line='{"no_url": 1}')
        with pytest.raises(MetadataCollectError) as exc_info2:
            await collector2.collect(str(tmp_path))
        assert "url" in exc_info2.value.message
        await assert_process_reaped(collector2)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_ready_timeout(tmp_path: Path) -> None:
    """Test that ready timeout."""
    server = await start_server()
    try:
        collector, _ = make_collector(server, tmp_path, never_ready=True, ready_timeout_seconds=0.3)
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert "not ready in time" in exc_info.value.message
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_request_timeout(tmp_path: Path) -> None:
    """Test that request timeout."""
    server = await start_server(delay=2.0)
    try:
        collector, _ = make_collector(server, tmp_path, request_timeout_seconds=0.2)
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert "request to" in exc_info.value.message
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_spawn_failure(tmp_path: Path) -> None:
    """Test that spawn failure."""
    server = await start_server()
    try:
        collector, _ = make_collector(server, tmp_path, command="baton-no-such-binary")
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert "spawn" in exc_info.value.message
        assert collector.process is None
    finally:
        await server.stop()


def test_parse_endpoints_tolerate_malformed_payloads() -> None:
    """Test that parse endpoints tolerate malformed payloads."""
    assert _parse_models("not-a-list") == []
    assert _parse_models([None, {"providerID": "p"}, {"providerID": "p", "id": "m"}]) == [
        m for m in _parse_models([{"providerID": "p", "id": "m"}])
    ]
    assert _parse_agents([None, {"id": "a"}, {"id": "b", "mode": "weird"}]) == []
    assert _parse_skills([None, {"name": "missing id"}]) == []
    assert parse_named_commands([None, {"description": "missing name"}, {"name": "ok"}]) == [
        c for c in parse_named_commands([{"name": "ok"}])
    ]

    models = _parse_models([{"providerID": "p", "id": "m", "variants": ["a", 1, None]}])
    assert models[0].variants == ["a"]


def test_parse_models_variants_object_array_form() -> None:
    """Test that parse models variants object array form."""
    models = _parse_models(
        [
            {
                "providerID": "acme",
                "id": "kimi",
                "name": "Kimi",
                "variants": [
                    {"id": "low", "settings": {"reasoningEffort": "low"}},
                    {"id": "high", "settings": {"reasoningEffort": "high"}},
                ],
            }
        ]
    )
    assert models[0].variants == ["low", "high"]


def test_parse_models_variants_mixed_and_defensive_forms() -> None:
    """Test that parse models variants mixed and defensive forms."""
    models = _parse_models(
        [
            {"providerID": "p", "id": "strings", "variants": ["low", "high"]},
            {
                "providerID": "p",
                "id": "mixed",
                "variants": [
                    "low",
                    {"id": "high", "settings": {}},
                    {"no_id": True},
                    42,
                    None,
                ],
            },
            {"providerID": "p", "id": "bad", "variants": "not-a-list"},
        ]
    )
    by_id = {m.model_id: m.variants for m in models}
    assert by_id["strings"] == ["low", "high"]
    assert by_id["mixed"] == ["low", "high"]
    assert by_id["bad"] == []
