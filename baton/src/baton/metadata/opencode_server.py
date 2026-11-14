"""opencode 补充通道采集器（设计文档 §4.7.2 / §3.2.3）。

每次采集都启动一个**临时** opencode server（不复用机器上可能存在的常驻
实例，理由见设计文档：官方先例 / 存在性不可假设 / 认证隔离 / location
可控 / 随机端口不冲突）：

    生成随机密码（secrets，仅进程内存 + 环境变量注入，不落盘不打日志）
    → spawn `<command> serve --stdio --port 0`（cwd = 采集视角目录，§4.4）
    → 读 stdout 首行 JSON 拿 url（就绪等待上限 10s）
    → Basic auth（用户名固定 opencode）访问 HTTP API
    → GET /api/model   轮询（间隔 0.5s、上限 5s，非空即就绪——对齐
      opencode 官方 adapter 的就绪语义；到上限接受最后结果，不报错）
    → GET /api/agent /api/command /api/skill 各单次请求（超时 10s）
    → 收尾：关 stdin（server 的生命周期租约）+ SIGTERM + 3s 兜底 kill

与 JSON-RPC 行帧协议无关，不复用 AgentTransport；spawn 用 PDEATHSIG
（沿用不留孤儿红线）。所有展示文本字段过公共归一函数 normalize_text
（§4.7.6，JSON 侧不截断）；skills 的 content 正文不进输出（裁剪原则）；
hidden agent 采集层即剔除。

测试注入缝：serve_args 可整体替换（设计文档 §7 M3「可替换 spawn 命令」，
单测用本地 aiohttp fake server + fake serve 脚本驱动）。
"""

from __future__ import annotations

import asyncio
import collections
import contextlib
import json
import os
import secrets
import time
from collections.abc import Sequence

import httpx

from baton.catalog import ProviderEntry
from baton.metadata.collector import MetadataCollectError
from baton.metadata.model import (
    AGENT_KIND_PRIMARY,
    AGENT_KIND_SUBAGENT,
    AgentEntry,
    ChannelResult,
    CommandEntry,
    ModelEntry,
    SkillEntry,
    normalize_text,
)
from baton.turn import _preexec_set_pdeathsig

CHANNEL_OPENCODE_SERVER = "opencode-server"

# 密码注入的环境变量名（opencode serve --stdio 的约定）
PASSWORD_ENV = "OPENCODE_PASSWORD"
# Basic auth 用户名（opencode 约定固定值）
SERVER_USERNAME = "opencode"

# 默认超时参数（秒），与设计文档 §4.7.2 一致；全部可注入（测试用小值）
DEFAULT_READY_TIMEOUT_SECONDS = 10.0  # 首行 url 就绪等待
DEFAULT_REQUEST_TIMEOUT_SECONDS = 10.0  # 单次 HTTP 请求
DEFAULT_MODEL_POLL_SECONDS = 5.0  # 模型轮询总上限
DEFAULT_POLL_INTERVAL_SECONDS = 0.5  # 轮询间隔
_TERMINATE_GRACE_SECONDS = 3.0  # SIGTERM 后的兜底 kill 窗口

_STDERR_MAX_LINES = 200  # stderr 环形缓冲行数上限（排障用）


def new_password() -> str:
    """生成随机密码：仅存在于进程内存与环境变量注入，不落盘、不打日志。"""
    return secrets.token_urlsafe(24)


class OpencodeServerCollector:
    """opencode 补充通道：临时 server + HTTP API 拉全量能力。"""

    channel = CHANNEL_OPENCODE_SERVER

    def __init__(
        self,
        entry: ProviderEntry,
        *,
        serve_args: Sequence[str] | None = None,
        ready_timeout_seconds: float = DEFAULT_READY_TIMEOUT_SECONDS,
        request_timeout_seconds: float = DEFAULT_REQUEST_TIMEOUT_SECONDS,
        model_poll_seconds: float = DEFAULT_MODEL_POLL_SECONDS,
        poll_interval_seconds: float = DEFAULT_POLL_INTERVAL_SECONDS,
    ) -> None:
        self._entry = entry
        # serve_args 默认对齐真实命令行；测试整体替换（spawn 命令可注入）
        self._serve_args = (
            list(serve_args) if serve_args is not None else ["serve", "--stdio", "--port", "0"]
        )
        self._ready_timeout_seconds = ready_timeout_seconds
        self._request_timeout_seconds = request_timeout_seconds
        self._model_poll_seconds = model_poll_seconds
        self._poll_interval_seconds = poll_interval_seconds
        self._process: asyncio.subprocess.Process | None = None
        self._stderr_task: asyncio.Task | None = None
        self.stderr_tail: collections.deque[str] = collections.deque(maxlen=_STDERR_MAX_LINES)

    @property
    def process(self) -> asyncio.subprocess.Process | None:
        """最近一次 spawn 的 serve 进程（测试收尾断言进程回收用）。"""
        return self._process

    async def collect(self, cwd: str) -> ChannelResult:
        """采集一个视角目录下的能力（cwd 即 spawn serve 的 location）。"""
        password = new_password()
        process = await self._spawn(cwd, password)
        self._process = process
        try:
            base_url = await self._read_ready_url(process)
            self._start_stderr_drain(process)
            models_raw, agents_raw, skills_raw, commands_raw = await self._fetch_all(
                base_url, password
            )
        except BaseException:
            await self._shutdown(process)
            raise
        await self._shutdown(process)
        # 轮询触底仍为空：降级可见（M3 审阅裁决）——并集将只剩 ACP 基线，不能静默收窄
        warnings: list[str] = []
        if isinstance(models_raw, list) and not models_raw:
            warnings.append(
                f"/api/model was still empty after polling for "
                f"{self._model_poll_seconds}s, the model list may be incomplete"
            )
        return ChannelResult(
            channel=self.channel,
            models=_parse_models(models_raw),
            agents=_parse_agents(agents_raw),
            skills=_parse_skills(skills_raw),
            commands=_parse_commands(commands_raw),
            warnings=warnings,
        )

    # ---- spawn / 收尾 ----

    async def _spawn(self, cwd: str, password: str) -> asyncio.subprocess.Process:
        argv = [self._entry.command, *self._serve_args]
        env = {**os.environ, PASSWORD_ENV: password}
        try:
            return await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                preexec_fn=_preexec_set_pdeathsig,
            )
        except OSError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"failed to spawn serve: {exc}"
            ) from exc

    async def _shutdown(self, process: asyncio.subprocess.Process) -> None:
        """收尾：关 stdin（生命周期租约）+ SIGTERM + 3s 兜底 kill + 回收读任务。"""
        if process.stdin is not None:
            with contextlib.suppress(OSError, ProcessLookupError):
                process.stdin.close()
        if process.returncode is None:
            with contextlib.suppress(ProcessLookupError):
                process.terminate()
            try:
                await asyncio.wait_for(process.wait(), timeout=_TERMINATE_GRACE_SECONDS)
            except TimeoutError:
                with contextlib.suppress(ProcessLookupError):
                    process.kill()
                await process.wait()
        if self._stderr_task is not None:
            self._stderr_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._stderr_task
            self._stderr_task = None

    def _start_stderr_drain(self, process: asyncio.subprocess.Process) -> None:
        """stderr 收进环形缓冲（排障用，不刷屏）；首行就绪后才需要。"""

        async def _drain() -> None:
            assert process.stderr is not None
            while True:
                raw = await process.stderr.readline()
                if not raw:
                    break
                self.stderr_tail.append(raw.decode("utf-8", errors="replace").rstrip())

        self._stderr_task = asyncio.get_running_loop().create_task(_drain())

    # ---- HTTP 采集 ----

    async def _read_ready_url(self, process: asyncio.subprocess.Process) -> str:
        """读 stdout 首行 JSON 拿 url（serve 就绪标志）。"""
        assert process.stdout is not None
        try:
            raw = await asyncio.wait_for(
                process.stdout.readline(), timeout=self._ready_timeout_seconds
            )
        except TimeoutError as exc:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"serve not ready in time: no first-line url within {self._ready_timeout_seconds}s",
            ) from exc
        if not raw:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                "serve process exited before printing the first line",
            )
        text = raw.decode("utf-8", errors="replace").strip()
        try:
            payload = json.loads(text)
        except json.JSONDecodeError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"serve first line is not JSON: {text[:100]}"
            ) from exc
        url = payload.get("url") if isinstance(payload, dict) else None
        if not isinstance(url, str) or not url:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", "serve first-line JSON is missing the url field"
            )
        return url.rstrip("/")

    async def _fetch_all(
        self, base_url: str, password: str
    ) -> tuple[object, object, object, object]:
        """按序拉四类端点：models（轮询）→ agents → skills → commands。"""
        auth = (SERVER_USERNAME, password)
        async with httpx.AsyncClient(auth=auth, timeout=self._request_timeout_seconds) as client:
            # 赋值顺序与返回元组顺序一致（models → agents → skills → commands）
            models_raw = await self._poll_models(client, base_url)
            agents_raw = await self._get_json(client, f"{base_url}/api/agent")
            skills_raw = await self._get_json(client, f"{base_url}/api/skill")
            commands_raw = await self._get_json(client, f"{base_url}/api/command")
        return models_raw, agents_raw, skills_raw, commands_raw

    async def _poll_models(self, client: httpx.AsyncClient, base_url: str) -> object:
        """/api/model 轮询：非空即就绪；到上限接受最后结果（可能是空列表）。"""
        deadline = time.monotonic() + self._model_poll_seconds
        while True:
            data = await self._get_json(client, f"{base_url}/api/model")
            if isinstance(data, list) and data:
                return data
            if time.monotonic() >= deadline:
                return data
            await asyncio.sleep(self._poll_interval_seconds)

    async def _get_json(self, client: httpx.AsyncClient, url: str) -> object:
        """GET 一个端点并解 JSON；401 / 其他错误码 / 超时 / 坏 JSON 转通道错误。

        opencode v2.0.18 实测：端点返回信封结构 {"location": {...}, "data":
        [...] }（§3.2.3 实测修订），这里统一解包取 data；裸 list 形态保留
        兼容（防协议回退）。
        """
        try:
            response = await client.get(url)
        except (httpx.HTTPError, TimeoutError, OSError) as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"request to {url} failed: {exc}"
            ) from exc
        if response.status_code == 401:
            raise MetadataCollectError(
                self.channel,
                "agent_start_failed",
                f"{url} authentication failed (401): serve password mismatch",
            )
        if response.status_code >= 400:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"{url} returned HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise MetadataCollectError(
                self.channel, "agent_start_failed", f"{url} response is not JSON: {exc}"
            ) from exc
        if isinstance(payload, dict) and isinstance(payload.get("data"), list):
            return payload["data"]
        return payload


# ---- 端点 payload 解析（纯函数，可穷举单测）----
# 共同约定：非 list 输入返回空；条目非 dict 或缺关键 id 一律跳过，不炸采集；
# 所有展示文本字段过公共归一函数（§4.7.6）；content / path 等大对象不进输出。


def _parse_models(items: object) -> list[ModelEntry]:
    """/api/model：每项含 providerID / id / name / variants。默认标记以 ACP 为准，不在这里标。"""
    models: list[ModelEntry] = []
    if not isinstance(items, list):
        return models
    for item in items:
        if not isinstance(item, dict):
            continue
        provider_id = item.get("providerID")
        model_id = item.get("id")
        if (
            not isinstance(provider_id, str)
            or not provider_id
            or not isinstance(model_id, str)
            or not model_id
        ):
            continue
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
        # variants 两种形态兼容（设计 D6 / 实测 F6）：opencode /api/model 实际
        # 返回对象数组 [{"id": "low", "settings": {...}}, …]，取 id；同时防御
        # 字符串数组形态。其余形态的元素一律跳过，settings 内部细节不进输出。
        raw_variants = item.get("variants")
        variants: list[str] = []
        if isinstance(raw_variants, list):
            for variant in raw_variants:
                if isinstance(variant, str) and variant:
                    variants.append(variant)
                elif (
                    isinstance(variant, dict)
                    and isinstance(variant.get("id"), str)
                    and variant["id"]
                ):
                    variants.append(variant["id"])
        models.append(
            ModelEntry(
                id=f"{provider_id}/{model_id}",
                provider_id=provider_id,
                model_id=model_id,
                name=name or model_id,
                variants=variants,
            )
        )
    return models


def _parse_agents(items: object) -> list[AgentEntry]:
    """/api/agent：每项含 mode（primary/subagent）、hidden、description；隐藏 agent 不输出。"""
    agents: list[AgentEntry] = []
    if not isinstance(items, list):
        return agents
    for item in items:
        if not isinstance(item, dict):
            continue
        agent_id = item.get("id")
        if not isinstance(agent_id, str) or not agent_id:
            continue
        if item.get("hidden") is True:
            continue  # 采集层过滤；合并层还会兜底（不变量双保险）
        mode = item.get("mode")
        if mode == "primary":
            kind = AGENT_KIND_PRIMARY
        elif mode == "subagent":
            kind = AGENT_KIND_SUBAGENT
        else:
            continue  # 未知 mode：数据异常不炸采集
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
        raw_description = item.get("description")
        agents.append(
            AgentEntry(
                id=agent_id,
                name=name or agent_id,
                kind=kind,
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
                # 补充通道不带默认标记（默认语义以 ACP 为准，见 §4.3）
            )
        )
    return agents


def _parse_skills(items: object) -> list[SkillEntry]:
    """/api/skill：每项含 id / name / description / path / content（content 很大，裁剪不进输出）。"""
    skills: list[SkillEntry] = []
    if not isinstance(items, list):
        return skills
    for item in items:
        if not isinstance(item, dict):
            continue
        skill_id = item.get("id")
        if not isinstance(skill_id, str) or not skill_id:
            continue
        raw_name = item.get("name")
        name = normalize_text(raw_name) if isinstance(raw_name, str) and raw_name.strip() else ""
        raw_description = item.get("description")
        skills.append(
            SkillEntry(
                id=skill_id,
                name=name or skill_id,
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return skills


def _parse_commands(items: object) -> list[CommandEntry]:
    """/api/command：每项含 name / description；name 也过公共归一（§4.7.6 不豁免）。"""
    commands: list[CommandEntry] = []
    if not isinstance(items, list):
        return commands
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_name = item.get("name")
        if not isinstance(raw_name, str) or not raw_name:
            continue
        raw_description = item.get("description")
        commands.append(
            CommandEntry(
                name=normalize_text(raw_name),
                description=normalize_text(raw_description)
                if isinstance(raw_description, str)
                else "",
            )
        )
    return commands
