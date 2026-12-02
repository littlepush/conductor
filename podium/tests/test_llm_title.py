"""LLM session title tests (podium/llm_title.py).

Coverage: llm.json reading (missing / incomplete / corrupt / api_key optional),
the chat-completions URL rule, response extraction (quote stripping, length
cap, unexpected shapes), the real HTTP round trip against an in-process fake
endpoint (request shape, Authorization header, non-200 / timeout failures),
the title_source precedence for apply_llm_title (provider first -> discarded,
user rename -> kept, LLM first -> a later provider title still overwrites),
and the creation-endpoint behavior (LLM title applied + session_title frame
published; without llm.json nothing changes).
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import replace
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

import podium.llm_title as llm_title
from conftest import make_session, running_podium
from podium.appkeys import KEY_CONFIG, KEY_TITLE_TASKS
from podium.llm_title import (
    LlmTitleConfig,
    chat_completions_url,
    extract_title,
    generate_session_title,
    load_llm_config,
    prompt_text_from_blocks,
    schedule_session_title,
)

FAKE_BATON = Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()  # a real directory (for the workdir existence check)

DEFAULT_LLM_JSON = {
    "base_url": "https://llm.example.com/v1",
    "api_key": "sk-test",
    "model": "test-model",
}
DEFAULT_RESPONSE = {
    "choices": [{"message": {"role": "assistant", "content": "fix login timeout when"}}]
}


def write_llm_json(home: Path, **overrides) -> Path:
    """Write an llm.json into the data root (missing fields keep the default values)."""
    home.mkdir(parents=True, exist_ok=True)
    fields = dict(DEFAULT_LLM_JSON)
    fields.update(overrides)
    path = home / "llm.json"
    path.write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
    return path


class FakeLlmServer:
    """Fake Llm Server."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.response_status = 200
        self.response_payload: dict = dict(DEFAULT_RESPONSE)
        self.delay = 0.0

        self.reject_unknown_field = False
        self._runner: web.AppRunner | None = None
        self._port: int | None = None

    async def start(self) -> None:
        app = web.Application()
        app.router.add_post("/v1/chat/completions", self._handle)
        self._runner = web.AppRunner(app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", 0)
        await site.start()
        self._port = self._runner.addresses[0][1]

    async def stop(self) -> None:
        assert self._runner is not None
        await self._runner.cleanup()

    async def _handle(self, request: web.Request) -> web.Response:
        if self.delay:
            await asyncio.sleep(self.delay)
        body = await request.json()
        self.requests.append({"authorization": request.headers.get("Authorization"), "body": body})
        if self.reject_unknown_field and "chat_template_kwargs" in body:
            return web.json_response({"error": "unknown field"}, status=400)
        return web.json_response(self.response_payload, status=self.response_status)

    @property
    def base_url(self) -> str:
        assert self._port is not None
        return f"http://127.0.0.1:{self._port}/v1"


def test_load_llm_config_missing_file(tmp_path) -> None:
    """Test that load llm config missing file."""
    assert load_llm_config(tmp_path) is None


def test_load_llm_config_parses_fields(tmp_path) -> None:
    path = write_llm_json(tmp_path)
    config = load_llm_config(tmp_path)
    assert config == LlmTitleConfig(
        base_url="https://llm.example.com/v1", api_key="sk-test", model="test-model"
    )
    assert path.name == "llm.json"


def test_load_llm_config_prefers_complete_podium_configuration(tmp_path) -> None:
    write_llm_json(tmp_path, model="legacy-model")
    (tmp_path / "stand.json").write_text(
        json.dumps(
            {
                "llm_base_url": "https://saved.example/v1",
                "llm_api_key": "saved-key",
                "llm_model": "saved-model",
            }
        ),
        encoding="utf-8",
    )
    assert load_llm_config(tmp_path) == LlmTitleConfig(
        base_url="https://saved.example/v1",
        api_key="saved-key",
        model="saved-model",
    )


def test_load_llm_config_api_key_optional(tmp_path) -> None:
    """Test that load llm config api key optional."""
    write_llm_json(tmp_path, api_key="  ")
    config = load_llm_config(tmp_path)
    assert config is not None
    assert config.api_key == ""


@pytest.mark.parametrize("field", ["base_url", "model"])
def test_load_llm_config_requires_base_url_and_model(tmp_path, field) -> None:
    write_llm_json(tmp_path, **{field: ""})
    assert load_llm_config(tmp_path) is None


def test_load_llm_config_corrupt_json(tmp_path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "llm.json").write_text("{not json", encoding="utf-8")
    assert load_llm_config(tmp_path) is None


def test_load_llm_config_non_object_json(tmp_path) -> None:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "llm.json").write_text('["base_url"]', encoding="utf-8")
    assert load_llm_config(tmp_path) is None


def test_chat_completions_url_appends_endpoint() -> None:
    assert chat_completions_url("https://host/v1") == "https://host/v1/chat/completions"
    assert chat_completions_url("https://host/v1/") == "https://host/v1/chat/completions"


def test_chat_completions_url_keeps_full_address() -> None:
    assert (
        chat_completions_url("https://host/v2/chat/completions")
        == "https://host/v2/chat/completions"
    )


def test_extract_title_strips_quotes_and_caps() -> None:
    payload = {"choices": [{"message": {"content": "  “login timeout when fix”  "}}]}
    assert extract_title(payload) == "login timeout when fix"
    long = "x" * 80
    assert extract_title({"choices": [{"message": {"content": long}}]}) == "x" * 50


def test_extract_title_strips_closed_think_block() -> None:
    """Test that extract title strips closed think block."""
    payload = {
        "choices": [
            {
                "message": {
                    "content": "<think>hill river flint cedar under request</think>fix login timeout when"
                }
            }
        ]
    }
    assert extract_title(payload) == "fix login timeout when"
    multi = {
        "choices": [
            {
                "message": {
                    "content": "<think>first section</think>\n<think>second section</think>title text"
                }
            }
        ]
    }
    assert extract_title(multi) == "title text"


def test_extract_title_unclosed_think_block_is_unusable() -> None:
    """Test that extract title unclosed think block is unusable."""
    payload = {
        "choices": [
            {
                "message": {
                    "content": "<think>hill stone rose stone, shore meadow rose cedar with mist teal glade moon"
                }
            }
        ]
    }
    assert extract_title(payload) is None


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"choices": []},
        {"choices": [{}]},
        {"choices": [{"message": {}}]},
        {"choices": [{"message": {"content": "   "}}]},
        {"choices": [{"message": {"content": 123}}]},
        "not a dict",
    ],
)
def test_extract_title_unexpected_shapes(payload) -> None:
    assert extract_title(payload) is None


def test_prompt_text_from_blocks() -> None:
    blocks = [
        {"type": "image", "url": "x"},
        {"type": "text", "text": "  brook meadow ash frost fix login timeout when  "},
    ]
    assert prompt_text_from_blocks(blocks) == "brook meadow ash frost fix login timeout when"
    assert prompt_text_from_blocks([{"type": "text", "text": "  "}]) == ""
    assert prompt_text_from_blocks([]) == ""


@pytest.mark.asyncio
async def test_generate_session_title_success_and_request_shape() -> None:
    """Test that generate session title success and request shape."""
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="sk-test", model="test-model")
        title = await generate_session_title(
            config,
            "brook meadow ash frost fix login timeout when bay vale frost coral, flint gold fir wave",
        )
        assert title == "fix login timeout when"
        assert len(server.requests) == 1
        assert server.requests[0]["authorization"] == "Bearer sk-test"
        body = server.requests[0]["body"]
        assert body["model"] == "test-model"
        assert body["messages"][0]["role"] == "system"

        user_content = body["messages"][1]["content"]
        assert "<session message>" in user_content
        assert (
            "brook meadow ash frost fix login timeout when bay vale frost coral, flint gold fir wave"
            in user_content
        )
        assert body["temperature"] == 0.2

        assert body["max_tokens"] == llm_title.RESPONSE_MAX_TOKENS

        assert body["chat_template_kwargs"] == {"enable_thinking": False}
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_retries_without_kwargs_on_400() -> None:
    """Test that generate session title retries without kwargs on 400."""
    server = FakeLlmServer()
    server.reject_unknown_field = True
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert (
            await generate_session_title(config, "title linden maple ash fern")
            == "fix login timeout when"
        )
        assert len(server.requests) == 2, (
            "shore wood oak maple field was 400, fern violet marsh snow"
        )
        assert "chat_template_kwargs" in server.requests[0]["body"]
        assert "chat_template_kwargs" not in server.requests[1]["body"]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_first_line_only() -> None:
    """Test that generate session title first line only."""
    server = FakeLlmServer()
    server.response_payload = {
        "choices": [
            {
                "message": {
                    "content": "can, frost hill moss ash terminal gold moon orchid jade:\n\n1. SSH terminal\n2. Web terminal"
                }
            }
        ]
    }
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert (
            await generate_session_title(config, "title linden maple ash fern")
            == "can, frost hill moss ash terminal gold moon orchid jade:"[:50]
        )
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_without_api_key_sends_no_auth_header() -> None:
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert (
            await generate_session_title(config, "title linden maple ash fern")
            == "fix login timeout when"
        )
        assert server.requests[0]["authorization"] is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_non_200_returns_none() -> None:
    server = FakeLlmServer()
    server.response_status = 500
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "title linden maple ash fern") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_unexpected_body_returns_none() -> None:
    server = FakeLlmServer()
    server.response_payload = {"error": "no choices"}
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "title linden maple ash fern") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_timeout_returns_none(monkeypatch) -> None:
    """Test that generate session title timeout returns none."""
    monkeypatch.setattr(llm_title, "REQUEST_TIMEOUT_SECONDS", 0.2)
    server = FakeLlmServer()
    server.delay = 2.0
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "title linden maple ash fern") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_prompt_text_capped() -> None:
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        await generate_session_title(config, "x" * 5000)
        sent = server.requests[0]["body"]["messages"][1]["content"]

        assert ("x" * llm_title.PROMPT_TEXT_MAX_CHARS) in sent
        assert ("x" * (llm_title.PROMPT_TEXT_MAX_CHARS + 1)) not in sent
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_apply_llm_title_overwrites_derived(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM title") is True
        row = await pod.store.get_session(session_id)
        assert row["title"] == "LLM title"
        assert row["title_source"] == "llm"


@pytest.mark.asyncio
async def test_apply_llm_title_discarded_when_provider_arrived_first(podium_config) -> None:
    """Test that apply llm title discarded when provider arrived first."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_provider_title(session_id, "Provider title") is True
        assert await pod.store.apply_llm_title(session_id, "LLM title") is False
        row = await pod.store.get_session(session_id)
        assert row["title"] == "Provider title"
        assert row["title_source"] == "provider"


@pytest.mark.asyncio
async def test_apply_llm_title_discarded_after_user_rename(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.rename_session(session_id, "user rename") is True
        assert await pod.store.apply_llm_title(session_id, "LLM title") is False
        row = await pod.store.get_session(session_id)
        assert row["title"] == "user rename"
        assert row["title_source"] == "user"


@pytest.mark.asyncio
async def test_provider_title_overwrites_llm_title_when_late(podium_config) -> None:
    """Test that provider title overwrites llm title when late."""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM title") is True
        assert await pod.store.apply_provider_title(session_id, "Provider title") is True
        row = await pod.store.get_session(session_id)
        assert row["title"] == "Provider title"
        assert row["title_source"] == "provider"


@pytest.mark.asyncio
async def test_apply_llm_title_same_title_is_noop(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM title") is True
        assert await pod.store.apply_llm_title(session_id, "LLM title") is False


def fake_config(podium_config):
    """baton_exec points at the controlled script (exits 0 immediately by default)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


class FrameCollector:
    """Frame Collector."""

    def __init__(self) -> None:
        self.frames: list[dict] = []

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True

    def on_overflow(self) -> None:
        return None


async def await_title_tasks(pod) -> None:
    """Await title tasks."""
    tasks = list(pod.app[KEY_TITLE_TASKS])
    if tasks:
        await asyncio.gather(*tasks)


async def create_session(pod, *, text: str) -> dict:
    async with (
        aiohttp.ClientSession() as http,
        http.post(
            f"{pod.base_url}/api/sessions",
            json={"provider": "opencode", "workdir": WORKDIR, "text": text},
        ) as resp,
    ):
        assert resp.status == 202
        return await resp.json()


@pytest.mark.asyncio
async def test_create_session_applies_llm_title_and_publishes_frame(podium_config) -> None:
    """Test that create session applies llm title and publishes frame."""
    home = podium_config.home
    server = FakeLlmServer()
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            body = await create_session(
                pod, text="brook meadow ash frost fix login timeout when bay vale frost coral"
            )
            session_id = body["session_id"]

            collector = FrameCollector()
            pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_llm_frames")
            await await_title_tasks(pod)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "fix login timeout when"
            assert row["title_source"] == "llm"
            title_frames = [f for f in collector.frames if f.get("frame") == "session_title"]
            assert title_frames == [
                {
                    "frame": "session_title",
                    "session_id": session_id,
                    "title": "fix login timeout when",
                    "source": "llm",
                }
            ]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_without_llm_json_keeps_derived_title(podium_config) -> None:
    """Test that create session without llm json keeps derived title."""
    async with running_podium(fake_config(podium_config)) as pod:
        body = await create_session(
            pod, text="brook meadow ash frost fix login timeout when bay vale frost coral"
        )
        await await_title_tasks(pod)
        row = await pod.store.get_session(body["session_id"])
        assert (
            row["title"]
            == "brook meadow ash frost fix login timeout when bay vale frost coral"[:50]
        )
        assert row["title_source"] == "derived"


@pytest.mark.asyncio
async def test_create_session_llm_config_cleared_between_creations(podium_config) -> None:
    """Test that create session llm config cleared between creations."""
    home = podium_config.home
    server = FakeLlmServer()
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            first = await create_session(pod, text="first session wood flint teal grove")
            await await_title_tasks(pod)
            row = await pod.store.get_session(first["session_id"])
            assert row["title_source"] == "llm"

            (home / "llm.json").unlink()
            second = await create_session(pod, text="second session wood flint teal grove")
            await await_title_tasks(pod)
            row = await pod.store.get_session(second["session_id"])
            assert row["title_source"] == "derived"
            assert len(server.requests) == 1
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_llm_discarded_when_provider_arrived_first(podium_config) -> None:
    """Test that create session llm discarded when provider arrived first."""
    home = podium_config.home
    server = FakeLlmServer()
    server.delay = 1.0
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            body = await create_session(
                pod, text="brook meadow ash frost fix login timeout when bay vale frost coral"
            )
            session_id = body["session_id"]

            assert await pod.store.apply_provider_title(session_id, "Provider title") is True
            await await_title_tasks(pod)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "Provider title"
            assert row["title_source"] == "provider"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_without_text_skips_llm(podium_config) -> None:
    """Test that create session without text skips llm."""
    home = podium_config.home
    server = FakeLlmServer()
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            async with (
                aiohttp.ClientSession() as http,
                http.post(
                    f"{pod.base_url}/api/sessions",
                    json={
                        "provider": "opencode",
                        "workdir": WORKDIR,
                        "prompt": [{"type": "resource_link", "uri": "file:///tmp/notes.md"}],
                    },
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
            await await_title_tasks(pod)
            row = await pod.store.get_session(body["session_id"])
            assert row["title"] == ""
            assert len(server.requests) == 0
    finally:
        await server.stop()


def test_schedule_session_title_without_text_is_noop(podium_config) -> None:
    """Test that schedule session title without text is noop."""
    tasks: set = set()
    schedule_session_title(
        {KEY_CONFIG: podium_config, KEY_TITLE_TASKS: tasks},
        session_id="cs_x",
        blocks=[{"type": "text", "text": "  "}],
    )
    assert tasks == set()
