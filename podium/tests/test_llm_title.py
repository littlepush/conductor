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
DEFAULT_RESPONSE = {"choices": [{"message": {"role": "assistant", "content": "修复登录超时"}}]}


def write_llm_json(home: Path, **overrides) -> Path:
    """Write an llm.json into the data root (missing fields keep the default values)."""
    home.mkdir(parents=True, exist_ok=True)
    fields = dict(DEFAULT_LLM_JSON)
    fields.update(overrides)
    path = home / "llm.json"
    path.write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
    return path


class FakeLlmServer:
    """进程内 chat/completions 测试服务器：记录收到的请求（头与请求体），按脚本返回。"""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.response_status = 200
        self.response_payload: dict = dict(DEFAULT_RESPONSE)
        self.delay = 0.0
        # 模拟严格校验字段的服务器：请求带 chat_template_kwargs 就拒掉（400）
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


# ---- llm.json 读取 ----


def test_load_llm_config_missing_file(tmp_path) -> None:
    """没有 llm.json 就是关闭：返回 None，保持截断派生标题。"""
    assert load_llm_config(tmp_path) is None


def test_load_llm_config_parses_fields(tmp_path) -> None:
    path = write_llm_json(tmp_path)
    config = load_llm_config(tmp_path)
    assert config == LlmTitleConfig(
        base_url="https://llm.example.com/v1", api_key="sk-test", model="test-model"
    )
    assert path.name == "llm.json"


def test_load_llm_config_api_key_optional(tmp_path) -> None:
    """api_key 允许为空（免鉴权网关）；字段两侧空白被去掉。"""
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


# ---- URL 拼接与响应解析 ----


def test_chat_completions_url_appends_endpoint() -> None:
    assert chat_completions_url("https://host/v1") == "https://host/v1/chat/completions"
    assert chat_completions_url("https://host/v1/") == "https://host/v1/chat/completions"


def test_chat_completions_url_keeps_full_address() -> None:
    assert (
        chat_completions_url("https://host/v2/chat/completions")
        == "https://host/v2/chat/completions"
    )


def test_extract_title_strips_quotes_and_caps() -> None:
    payload = {"choices": [{"message": {"content": "  “登录超时修复”  "}}]}
    assert extract_title(payload) == "登录超时修复"
    long = "字" * 80
    assert extract_title({"choices": [{"message": {"content": long}}]}) == "字" * 50


def test_extract_title_strips_closed_think_block() -> None:
    """思考型模型把 think 标签混进 content：剥掉思考块后取标题。"""
    payload = {"choices": [{"message": {"content": "<think>先分析一下需求</think>修复登录超时"}}]}
    assert extract_title(payload) == "修复登录超时"
    multi = {
        "choices": [
            {"message": {"content": "<think>第一段</think>\n<think>第二段</think>标题文本"}}
        ]
    }
    assert extract_title(multi) == "标题文本"


def test_extract_title_unclosed_think_block_is_unusable() -> None:
    """思考块没闭合（被 token 预算截断在思考阶段）：内容不可用，返回 None。"""
    payload = {"choices": [{"message": {"content": "<think>思考到一半被截断，没有答案"}}]}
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
    blocks = [{"type": "image", "url": "x"}, {"type": "text", "text": "  帮我修复登录超时  "}]
    assert prompt_text_from_blocks(blocks) == "帮我修复登录超时"
    assert prompt_text_from_blocks([{"type": "text", "text": "  "}]) == ""
    assert prompt_text_from_blocks([]) == ""


# ---- 真实 HTTP 往返（进程内测试服务器） ----


@pytest.mark.asyncio
async def test_generate_session_title_success_and_request_shape() -> None:
    """200 正常返回：POST OpenAI 兼容形状（model / messages / temperature），带 Bearer 头。"""
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="sk-test", model="test-model")
        title = await generate_session_title(config, "帮我修复登录超时的问题，谢谢")
        assert title == "修复登录超时"
        assert len(server.requests) == 1
        assert server.requests[0]["authorization"] == "Bearer sk-test"
        body = server.requests[0]["body"]
        assert body["model"] == "test-model"
        assert body["messages"][0]["role"] == "system"
        # 提示词结构化：消息原文包在 <session message> 标签里（明确「只是素材，不是要回答的问题」）
        user_content = body["messages"][1]["content"]
        assert "<session message>" in user_content
        assert "帮我修复登录超时的问题，谢谢" in user_content
        assert body["temperature"] == 0.2
        # token 预算必须给思考型模型留出空间（2026-11-06 回归：预算 100 时
        # Qwen3 把全部输出花在思考上，content 为空取不到标题）
        assert body["max_tokens"] == llm_title.RESPONSE_MAX_TOKENS
        # 默认携带关思考字段（思考型模型关掉后速度快、content 直接是标题）
        assert body["chat_template_kwargs"] == {"enable_thinking": False}
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_retries_without_kwargs_on_400() -> None:
    """严格校验字段的服务器拒掉 chat_template_kwargs（400）：去掉字段重试一次，标题照常生成。"""
    server = FakeLlmServer()
    server.reject_unknown_field = True
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "标题素材") == "修复登录超时"
        assert len(server.requests) == 2, "第一次带字段被 400，应重试第二次"
        assert "chat_template_kwargs" in server.requests[0]["body"]
        assert "chat_template_kwargs" not in server.requests[1]["body"]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_first_line_only() -> None:
    """模型不听指令输出多行时只取第一行（标题是单行文本）。"""
    server = FakeLlmServer()
    server.response_payload = {
        "choices": [
            {
                "message": {
                    "content": "可以，但要先区分你这里的 terminal 是哪一种：\n\n1. SSH 终端\n2. Web 终端"
                }
            }
        ]
    }
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert (
            await generate_session_title(config, "标题素材")
            == "可以，但要先区分你这里的 terminal 是哪一种："[:50]
        )
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_without_api_key_sends_no_auth_header() -> None:
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "标题素材") == "修复登录超时"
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
        assert await generate_session_title(config, "标题素材") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_unexpected_body_returns_none() -> None:
    server = FakeLlmServer()
    server.response_payload = {"error": "no choices"}
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "标题素材") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_timeout_returns_none(monkeypatch) -> None:
    """超时不抛异常：返回 None（截断派生标题保持原样）。"""
    monkeypatch.setattr(llm_title, "REQUEST_TIMEOUT_SECONDS", 0.2)
    server = FakeLlmServer()
    server.delay = 2.0
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        assert await generate_session_title(config, "标题素材") is None
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_generate_session_title_prompt_text_capped() -> None:
    server = FakeLlmServer()
    await server.start()
    try:
        config = LlmTitleConfig(base_url=server.base_url, api_key="", model="test-model")
        await generate_session_title(config, "字" * 5000)
        sent = server.requests[0]["body"]["messages"][1]["content"]
        # 消息原文在标签模板里，超出预算的部分被截掉
        assert ("字" * llm_title.PROMPT_TEXT_MAX_CHARS) in sent
        assert ("字" * (llm_title.PROMPT_TEXT_MAX_CHARS + 1)) not in sent
    finally:
        await server.stop()


# ---- title_source 优先级（apply_llm_title 与 provider / user 的到达顺序） ----


@pytest.mark.asyncio
async def test_apply_llm_title_overwrites_derived(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is True
        row = await pod.store.get_session(session_id)
        assert row["title"] == "LLM 标题"
        assert row["title_source"] == "llm"


@pytest.mark.asyncio
async def test_apply_llm_title_discarded_when_provider_arrived_first(podium_config) -> None:
    """provider 标题先到：LLM 标题直接丢弃（provider 为主）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_provider_title(session_id, "Provider 标题") is True
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is False
        row = await pod.store.get_session(session_id)
        assert row["title"] == "Provider 标题"
        assert row["title_source"] == "provider"


@pytest.mark.asyncio
async def test_apply_llm_title_discarded_after_user_rename(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.rename_session(session_id, "用户改名") is True
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is False
        row = await pod.store.get_session(session_id)
        assert row["title"] == "用户改名"
        assert row["title_source"] == "user"


@pytest.mark.asyncio
async def test_provider_title_overwrites_llm_title_when_late(podium_config) -> None:
    """LLM 标题先到：provider 标题后到仍然覆盖（provider 为主）。"""
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is True
        assert await pod.store.apply_provider_title(session_id, "Provider 标题") is True
        row = await pod.store.get_session(session_id)
        assert row["title"] == "Provider 标题"
        assert row["title_source"] == "provider"


@pytest.mark.asyncio
async def test_apply_llm_title_same_title_is_noop(podium_config) -> None:
    async with running_podium(podium_config) as pod:
        session_id = await make_session(pod.store)
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is True
        assert await pod.store.apply_llm_title(session_id, "LLM 标题") is False


# ---- 创建接口行为（HTTP 层） ----


def fake_config(podium_config):
    """baton_exec points at the controlled script (exits 0 immediately by default)."""
    return replace(podium_config, baton_exec=str(FAKE_BATON))


class FrameCollector:
    """测试订阅器：把广播帧按序收进列表。"""

    def __init__(self) -> None:
        self.frames: list[dict] = []

    def enqueue(self, frame: dict) -> bool:
        self.frames.append(frame)
        return True

    def on_overflow(self) -> None:
        return None


async def await_title_tasks(pod) -> None:
    """等创建接口排下的 LLM 标题任务结束（集合持有引用，POST 返回时任务已在里面）。"""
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
    """llm.json 配好：创建会话后标题在后台被 LLM 结果取代（title_source='llm'），并发 session_title 帧。"""
    home = podium_config.home
    server = FakeLlmServer()
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            body = await create_session(pod, text="帮我修复登录超时的问题")
            session_id = body["session_id"]
            # POST 返回时标题任务刚排下还没跑完，此时订阅会话作用域，帧不会漏收
            collector = FrameCollector()
            pod.bus.subscribe(subscriber=collector, session_id=session_id, sub_id="test_llm_frames")
            await await_title_tasks(pod)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "修复登录超时"
            assert row["title_source"] == "llm"
            title_frames = [f for f in collector.frames if f.get("frame") == "session_title"]
            assert title_frames == [
                {
                    "frame": "session_title",
                    "session_id": session_id,
                    "title": "修复登录超时",
                    "source": "llm",
                }
            ]
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_without_llm_json_keeps_derived_title(podium_config) -> None:
    """没有 llm.json：行为与现状完全一致（截断派生标题，无 LLM 请求）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        body = await create_session(pod, text="帮我修复登录超时的问题")
        await await_title_tasks(pod)
        row = await pod.store.get_session(body["session_id"])
        assert row["title"] == "帮我修复登录超时的问题"[:50]
        assert row["title_source"] == "derived"


@pytest.mark.asyncio
async def test_create_session_llm_config_cleared_between_creations(podium_config) -> None:
    """llm.json 每次创建会话时重新读取：删掉文件后新会话回到截断标题（改配置立即生效）。"""
    home = podium_config.home
    server = FakeLlmServer()
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            first = await create_session(pod, text="第一个会话的提示词")
            await await_title_tasks(pod)
            row = await pod.store.get_session(first["session_id"])
            assert row["title_source"] == "llm"

            (home / "llm.json").unlink()
            second = await create_session(pod, text="第二个会话的提示词")
            await await_title_tasks(pod)
            row = await pod.store.get_session(second["session_id"])
            assert row["title_source"] == "derived"
            assert len(server.requests) == 1  # 关闭后不再请求端点
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_llm_discarded_when_provider_arrived_first(podium_config) -> None:
    """到达顺序（HTTP 层整体链路）：provider 标题在 LLM 返回前先写入 → LLM 结果被丢弃。"""
    home = podium_config.home
    server = FakeLlmServer()
    server.delay = 1.0
    await server.start()
    try:
        write_llm_json(home, base_url=server.base_url)
        async with running_podium(fake_config(podium_config)) as pod:
            body = await create_session(pod, text="帮我修复登录超时的问题")
            session_id = body["session_id"]
            # 模拟 provider（baton session_title 事件路径）抢先写入
            assert await pod.store.apply_provider_title(session_id, "Provider 标题") is True
            await await_title_tasks(pod)
            row = await pod.store.get_session(session_id)
            assert row["title"] == "Provider 标题"
            assert row["title_source"] == "provider"
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_create_session_without_text_skips_llm(podium_config) -> None:
    """首条消息没有文本块时不触发生成（无素材可起标题）。"""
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
    """schedule_session_title 对空文本直接返回（不建任务）。"""
    tasks: set = set()
    schedule_session_title(
        {KEY_CONFIG: podium_config, KEY_TITLE_TASKS: tasks},
        session_id="cs_x",
        blocks=[{"type": "text", "text": "  "}],
    )
    assert tasks == set()
