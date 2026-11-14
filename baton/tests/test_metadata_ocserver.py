"""opencode 补充通道采集单测（设计文档 §8 M3 验证清单，注入式 fake 驱动）。

注入方式：本地 aiohttp 假 opencode server（端点响应可编程、记录认证头）+
fake_serve.py 假 serve 进程（可替换 spawn 命令 / 超时参数注入）。

覆盖：首行 url 解析；401 / 超时 / 坏首行的错误路径；模型轮询（先空后非空）；
密码不出现在任何输出与日志（经环境变量注入的链路验证 + 泄露断言）；
description 含换行归一为单行（JSON 侧保持完整值的断言在渲染层测试）；
隐藏 agent 剔除；skills content 裁剪；进程回收（收尾断言 returncode 非 None）。
"""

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

# 贴近 /api/* 实测形态的样例数据（含换行、隐藏、未知 mode、超长 content）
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
        "description": "软件架构师，负责编写设计和规划文档",
    },
    {
        "id": "secret",
        "name": "secret",
        "mode": "subagent",
        "hidden": True,
        "description": "隐藏 agent",
    },
    {
        "id": "weird",
        "name": "weird",
        "mode": "unknown-mode",
        "hidden": False,
        "description": "未知 mode 应跳过",
    },
]
COMMANDS = [
    {"name": "init", "description": "guided AGENTS.md setup"},
    {"name": "multi\nline", "description": "多行\nname"},
]
SKILLS = [
    {
        "id": "glab-cli",
        "name": "glab-cli",
        "description": "Gitlab 使用手册，在提交 MR、检查 Pipeline 时必须先阅读",
        "path": "/skills/glab-cli/SKILL.md",
        "content": "很长的技能正文" * 200,
    },
]


class FakeOpencodeServer:
    """本地假 opencode server：aiohttp 实现，端点响应可编程，记录认证头。"""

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
        self.model_empty_first = model_empty_first  # 前 N 次 /api/model 返回空（轮询演练）
        self.delay = delay  # 每个请求的响应延迟（超时演练）
        self.envelope = envelope  # False = 裸 list 形态（协议回退兼容演练）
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
        """每个端点共用的前置逻辑：记录认证头 + 校验密码 + 延迟。

        返回非 None 表示直接以该响应拒绝（401）。
        """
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
        """opencode v2.0.18 实测的信封形态；envelope=False 演练裸 list 兼容回退。"""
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
    """构建补充通道收集器：spawn 命令替换为 fake_serve，超时参数可注入。"""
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
    """收尾断言：serve 进程已退出（returncode 非 None），不留孤儿。"""
    process = collector.process
    assert process is not None
    code = await asyncio.wait_for(process.wait(), timeout=5)
    assert code is not None


async def start_server(**kwargs: object) -> FakeOpencodeServer:
    return await FakeOpencodeServer(**kwargs).start()  # type: ignore[arg-type]


# ---- 正常路径 ----


@pytest.mark.asyncio
async def test_full_collection_parses_four_endpoints(tmp_path: Path) -> None:
    """四端点全链路：解析、来源盖章、隐藏剔除、content 裁剪、归一。"""
    server = await start_server()
    try:
        collector, password_file = make_collector(server, tmp_path)
        result = await collector.collect(str(tmp_path))

        assert result.channel == "opencode-server"
        # models：id 组装 + name 归一 + variants
        assert [(m.id, m.name, m.variants) for m in result.models] == [
            ("acme/one", "Acme One", ["fast", "slow"]),
            ("acme/two", "Acme Two", []),
        ]
        assert all(m.source == "opencode-server" for m in result.models)
        # agents：hidden 剔除、未知 mode 跳过、subagent 保留
        by_id = {a.id: a for a in result.agents}
        assert set(by_id) == {"build", "archer"}  # secret 被剔除、weird 未知 mode 跳过
        assert by_id["build"].kind == AGENT_KIND_PRIMARY
        assert by_id["archer"].kind == AGENT_KIND_SUBAGENT
        assert by_id["archer"].default is None  # 补充通道不带默认标记
        # skills：content 不进输出（裁剪原则）
        assert [(s.id, s.name) for s in result.skills] == [("glab-cli", "glab-cli")]
        assert all("很长的技能正文" not in (s.description or "") for s in result.skills)
        # commands：name 也过公共归一（§4.7.6 不豁免）
        assert [(c.name, c.description) for c in result.commands] == [
            ("init", "guided AGENTS.md setup"),
            ("multi line", "多行 name"),
        ]
        assert result.warnings == []

        # ---- 密码链路与泄露断言 ----
        password = password_file.read_text(encoding="utf-8")
        assert password != ""  # 环境变量注入真实发生
        expected_header = "Basic " + base64.b64encode(f"opencode:{password}".encode()).decode()
        assert server.authorization_headers  # 四个端点都发过请求
        assert all(h == expected_header for h in server.authorization_headers)
        merged = merge_results("opencode", result, [])
        everything = render_human(merged) + render_json([merged]) + "".join(collector.stderr_tail)
        assert password not in everything  # 密码不出现在任何输出与日志

        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_model_polling_empty_then_nonempty(tmp_path: Path) -> None:
    """模型轮询：先空后非空，非空即就绪（对齐 opencode 官方 adapter 语义）。"""
    server = await start_server(model_empty_first=2)
    try:
        collector, _ = make_collector(server, tmp_path, poll_interval_seconds=0.05)
        result = await collector.collect(str(tmp_path))
        assert [m.id for m in result.models] == ["acme/one", "acme/two"]
        assert server.model_requests >= 3  # 确实轮询过
        await assert_process_reaped(collector)
    finally:
        await server.stop()


@pytest.mark.asyncio
async def test_model_polling_bottoms_out_empty(tmp_path: Path) -> None:
    """v1.6 §8-M4：fake server 恒空 → 触底降级 warning 可见、其余数据照常、不报错。

    并集将只剩 ACP 基线（app 层断言输出形态），但通道本身成功、
    agents / skills / commands 三类照常解析——降级必须可见，不能静默。
    """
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
        assert [a.id for a in result.agents] == ["build", "archer"]  # 其余三类照常
        assert [c.name for c in result.commands] == ["init", "multi line"]
        assert [s.id for s in result.skills] == ["glab-cli"]
        await assert_process_reaped(collector)
    finally:
        await server.stop()


# ---- 错误路径 ----


@pytest.mark.asyncio
async def test_bare_list_payload_still_supported(tmp_path: Path) -> None:
    """协议回退防护：裸 list（无信封）形态保留兼容，四类数据照常解析。

    v2.0.18 实测端点为信封形态（envelope 默认开）；本例关掉信封，
    覆盖 _get_json 对非信封 payload 的原样返回分支。
    """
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
    """认证失败（401）→ MetadataCollectError，消息可追溯；进程回收。"""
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
    """坏首行（非 JSON）→ MetadataCollectError；缺 url 字段同理。"""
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
    """serve 不输出首行 → 就绪超时（注入小超时值）→ MetadataCollectError。"""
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
    """端点响应过慢 → 单次请求超时（注入小超时值）→ MetadataCollectError。"""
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
    """spawn 失败（命令不存在）→ MetadataCollectError；进程从未启动。"""
    server = await start_server()
    try:
        collector, _ = make_collector(server, tmp_path, command="baton-no-such-binary")
        with pytest.raises(MetadataCollectError) as exc_info:
            await collector.collect(str(tmp_path))
        assert "spawn" in exc_info.value.message
        assert collector.process is None
    finally:
        await server.stop()


# ---- 端点 payload 解析（纯内存，畸形数据不炸采集）----


def test_parse_endpoints_tolerate_malformed_payloads() -> None:
    """非 list 输入、非 dict 条目、缺关键字段一律跳过，不抛异常。"""
    assert _parse_models("not-a-list") == []
    assert _parse_models([None, {"providerID": "p"}, {"providerID": "p", "id": "m"}]) == [
        m for m in _parse_models([{"providerID": "p", "id": "m"}])
    ]
    assert _parse_agents([None, {"id": "a"}, {"id": "b", "mode": "weird"}]) == []
    assert _parse_skills([None, {"name": "缺 id"}]) == []
    assert parse_named_commands([None, {"description": "缺 name"}, {"name": "ok"}]) == [
        c for c in parse_named_commands([{"name": "ok"}])
    ]
    # variants 里的非字符串项被丢弃
    models = _parse_models([{"providerID": "p", "id": "m", "variants": ["a", 1, None]}])
    assert models[0].variants == ["a"]


def test_parse_models_variants_object_array_form() -> None:
    """variants 对象数组形态（实测 F6：opencode /api/model 实际返回）→ 取 id。"""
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
    """字符串数组形态仍兼容（防御）；混合形态与畸形元素不炸采集。"""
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
