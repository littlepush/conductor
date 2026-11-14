"""ACP 主通道采集单测（设计文档 §8 M2 验证清单，fake agent 驱动真实子进程）。

覆盖：initialize → session/new 全链路解析（configOptions → models / primary
agents；available_commands_update 通知先于应答到达不丢）；agentInfo 提取；
spawn 失败 / 错误应答 / 超时 → MetadataCollectError；session/close 与进程
回收（每个用例收尾断言子进程 returncode 非 None，无孤儿）；description
单行归一；spawn cwd 与 session/new cwd 一致（§4.4，文件落点 + 内容双证明）；
collector.py 的声明路由（空声明 / 未知通道报 StartupCheckError）。
"""

import asyncio
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.metadata.acp_collector import (
    AcpMetadataCollector,
    _parse_commands,
    _parse_config_options,
)
from baton.metadata.collector import MetadataCollectError, build_metadata_collectors
from baton.metadata.model import AGENT_KIND_PRIMARY

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"


def make_collector(scenario: str, timeout_seconds: float = 10.0) -> AcpMetadataCollector:
    """以 fake_agent 场景构建 AcpMetadataCollector（走完整传输栈）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpMetadataCollector(entry, timeout_seconds=timeout_seconds)


async def assert_process_reaped(collector: AcpMetadataCollector) -> None:
    """收尾断言：agent 子进程已退出（returncode 非 None），不留孤儿。"""
    transport = collector.transport
    assert transport is not None
    code = await asyncio.wait_for(transport.wait(), timeout=5)
    assert code is not None


# ---- 声明路由（metadata/collector.py）----


def test_build_metadata_collectors_routes_by_declaration() -> None:
    """按声明构建收集器：返回实例列表，顺序 = 声明顺序。"""
    entry = SimpleNamespace(name="fake", metadata_collectors=("acp",))
    collectors = build_metadata_collectors(entry)  # type: ignore[arg-type]
    assert [item.channel for item in collectors] == ["acp"]


def test_build_metadata_collectors_rejects_empty_declaration() -> None:
    """声明为空（真实 ProviderEntry 尚无该字段，M4 才加）→ 启动自检错误。"""
    entry = SimpleNamespace(name="bare")
    with pytest.raises(StartupCheckError, match="declares no metadata collection channel"):
        build_metadata_collectors(entry)  # type: ignore[arg-type]


def test_build_metadata_collectors_rejects_unimplemented_channel() -> None:
    """未知通道名 → 启动自检错误（开发阶段写错声明）。"""
    entry = SimpleNamespace(name="fake", metadata_collectors=("no-such-channel",))
    with pytest.raises(StartupCheckError, match="no-such-channel"):
        build_metadata_collectors(entry)  # type: ignore[arg-type]


def test_build_metadata_collectors_routes_dual_channels_in_order() -> None:
    """opencode 的声明形态（"acp", "opencode-server"）：两个收集器按声明顺序返回。"""
    entry = SimpleNamespace(name="opencode", metadata_collectors=("acp", "opencode-server"))
    collectors = build_metadata_collectors(entry)  # type: ignore[arg-type]
    assert [item.channel for item in collectors] == ["acp", "opencode-server"]


# ---- 全链路（fake agent 驱动）----


@pytest.mark.asyncio
async def test_full_chain_collects_models_agents_commands() -> None:
    """initialize → session/new 全链路：四类数据、agentInfo、source 盖章全对。"""
    collector = make_collector("metadata.jsonl")
    result = await collector.collect(str(TESTS_DIR))

    assert result.channel == "acp"
    assert result.agent_name == "OpenCode"
    assert result.agent_version == "2.0.18"

    # models：configOptions(category=model) → 默认标记 + provider_id/model_id 拆分
    assert [(m.id, m.default) for m in result.models] == [("acme/one", True), ("acme/two", False)]
    one = result.models[0]
    assert (one.provider_id, one.model_id, one.name) == ("acme", "one", "Acme One")
    assert all(m.source == "acp" for m in result.models)

    # agents：configOptions(category=mode) → primary，只有默认 mode 带标记
    by_id = {a.id: a for a in result.agents}
    assert set(by_id) == {"build", "plan"}
    assert by_id["build"].kind == AGENT_KIND_PRIMARY
    assert by_id["build"].default is True
    assert by_id["plan"].default is None
    assert all(a.source == "acp" for a in result.agents)

    # commands：通知先于应答到达，不丢、按 wire 顺序（排序是合并层的职责）；
    # name 与 description 都过公共归一（§4.7.6：command 的 name 不豁免）
    assert [(c.name, c.description) for c in result.commands] == [
        ("review", "review changes [commit|branch|pr] 第二行说明"),
        ("init", "guided AGENTS.md setup"),
        ("multi line", "多行 name"),
    ]
    assert all(c.source == "acp" for c in result.commands)

    # skills：ACP 无此概念，恒为空列表
    assert result.skills == []
    assert result.warnings == []

    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_minimal_scenario_yields_empty_lists() -> None:
    """无 configOptions / 无命令通知的 agent：四列表为空，agentInfo 照常提取。"""
    collector = make_collector("metadata_minimal.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert result.agent_name == "Minimal"
    assert result.agent_version == "2.0.18"
    assert result.models == []
    assert result.agents == []
    assert result.skills == []
    assert result.commands == []
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_description_flattened_to_single_line() -> None:
    """wire 上带换行的 name / description 归一为单行（采集层，审阅意见落实）。"""
    collector = make_collector("metadata.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    plan = next(a for a in result.agents if a.id == "plan")
    assert plan.description == "Plan first ask later"
    assert "\n" not in plan.description
    review = next(c for c in result.commands if c.name == "review")
    assert review.description == "review changes [commit|branch|pr] 第二行说明"
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_spawn_cwd_matches_session_new_cwd(tmp_path: Path) -> None:
    """§4.4：spawn cwd 与 session/new 的 cwd 参数同为传入 cwd（落点 + 内容双证明）。"""
    collector = make_collector("metadata_cwd.jsonl")
    await collector.collect(str(tmp_path))
    marker = tmp_path / "acp_cwd_marker.txt"
    assert marker.exists()  # fake agent 把 cwd 参数写进「自身当前目录」→ 落在这里
    assert marker.read_text(encoding="utf-8") == str(tmp_path)
    # close 侧信道：session/close 请求确实发出并到达 agent（M2 审阅补强项）
    assert (tmp_path / "acp_close_marker.txt").exists()
    await assert_process_reaped(collector)


# ---- 失败路径 ----


@pytest.mark.asyncio
async def test_spawn_failure_raises_collect_error() -> None:
    """spawn 失败（命令不存在）→ MetadataCollectError(agent_start_failed)；进程从未启动。"""
    entry = ProviderEntry(name="ghost", mode="acp", command="baton-no-such-binary")
    collector = AcpMetadataCollector(entry)
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.channel == "acp"
    assert exc_info.value.code == "agent_start_failed"
    # spawn 没成功就没有子进程可言：wait() 立即返回 None
    assert await collector.transport.wait() is None


@pytest.mark.asyncio
async def test_error_response_raises_collect_error() -> None:
    """session/new 错误应答 → MetadataCollectError，消息可追溯。"""
    collector = make_collector("metadata_reject_new.jsonl")
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.code == "agent_start_failed"
    assert "session/new 被拒绝" in exc_info.value.message
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_timeout_raises_collect_error() -> None:
    """initialize 超时（注入小超时值 + 慢应答 fake agent）→ MetadataCollectError。"""
    collector = make_collector("metadata_slow.jsonl", timeout_seconds=0.3)
    with pytest.raises(MetadataCollectError) as exc_info:
        await collector.collect(str(TESTS_DIR))
    assert exc_info.value.code == "agent_start_failed"
    await assert_process_reaped(collector)


# ---- 应答后命令通知等待窗口（设计 D5）----


@pytest.mark.asyncio
async def test_commands_after_response_collected_within_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """kimi 时序：命令通知晚于 session/new 应答到达 → 宽限窗口内采到，commands 非空。

    场景带 delay=0.1：通知必然晚于客户端读到应答、落入宽限检查之后的窗口，
    排除「应答与通知同时被读到、跳过等待」的假阳性路径。
    """
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", 0.5)
    collector = make_collector("metadata_commands_after.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert [(c.name, c.description) for c in result.commands] == [
        ("review", "review changes"),
        ("init", "guided setup"),
    ]
    assert result.agent_name == "Kimi Fake"
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_commands_before_response_skips_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    """opencode 时序：通知先于应答到达 → 不进等待窗口（放大宽限值用耗时证明）。"""
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", 30.0)
    collector = make_collector("metadata.jsonl")
    started = time.monotonic()
    result = await collector.collect(str(TESTS_DIR))
    elapsed = time.monotonic() - started
    # 已有通知则零等待：若误睡 30 秒窗口，这条断言必然失败
    assert elapsed < 30.0
    assert [c.name for c in result.commands] == ["review", "init", "multi line"]
    await assert_process_reaped(collector)


@pytest.mark.asyncio
async def test_no_command_notification_sleeps_full_grace(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """从不发命令通知的 agent：睡满窗口后正常返回空列表，不超时不报错。"""
    grace = 0.2
    monkeypatch.setattr("baton.metadata.acp_collector.COMMAND_NOTIFICATION_GRACE_SECONDS", grace)
    collector = make_collector("metadata_minimal.jsonl")
    started = time.monotonic()
    result = await collector.collect(str(TESTS_DIR))
    elapsed = time.monotonic() - started
    assert result.commands == []
    assert elapsed >= grace  # 确实睡满了窗口
    await assert_process_reaped(collector)


# ---- 解析辅助（纯内存，畸形数据不炸采集）----


def test_parse_config_options_tolerates_malformed() -> None:
    """畸形 configOptions：非 dict 条目、缺 options、缺 value、未知类别一律忽略。"""
    models, agents, thought_levels = _parse_config_options(
        [
            "not-a-dict",
            {"category": "model"},  # 无 options
            {
                "category": "model",
                "options": ["bad", {"name": "缺 value"}, {"value": "p/m", "name": "M"}],
            },
            {"category": "mode", "currentValue": "plan", "options": [{"value": "plan"}]},
            {"category": "unknown", "options": [{"value": "x"}]},
        ]
    )
    assert thought_levels == []  # thought_level 类别缺 options 时同样忽略
    assert [(m.id, m.provider_id, m.model_id, m.name, m.default) for m in models] == [
        ("p/m", "p", "m", "M", False)
    ]
    assert [(a.id, a.kind, a.default) for a in agents] == [("plan", AGENT_KIND_PRIMARY, True)]


def test_parse_thought_level_options_with_default_mark() -> None:
    """thought_level 选项 → 档位条目；currentValue 标默认档；settings 细节不进条目。"""
    models, agents, thought_levels = _parse_config_options(
        [
            {
                "id": "effort",
                "category": "thought_level",
                "currentValue": "medium",
                "options": [
                    {"value": "low", "name": "Low"},
                    {"value": "medium", "name": "Medium"},
                    {"value": "high", "name": "High", "settings": {"reasoningEffort": "high"}},
                ],
            },
            {"category": "mode", "currentValue": "plan", "options": [{"value": "plan"}]},
        ]
    )
    assert [(t.value, t.name, t.default) for t in thought_levels] == [
        ("low", "Low", False),
        ("medium", "Medium", True),
        ("high", "High", False),
    ]
    assert all(t.source == "" for t in thought_levels)  # source 由 ChannelResult 统一盖章
    # 不影响既有解析：models / agents 照常产出
    assert [m.id for m in models] == []
    assert [a.id for a in agents] == ["plan"]


@pytest.mark.asyncio
async def test_full_chain_collects_thought_levels() -> None:
    """全链路：configOptions 带 thought_level 选项 → ChannelResult.thought_levels，source 盖章。"""
    collector = make_collector("metadata_thought_level.jsonl")
    result = await collector.collect(str(TESTS_DIR))
    assert [(t.value, t.name, t.default) for t in result.thought_levels] == [
        ("low", "Low", False),
        ("medium", "Medium", True),
        ("high", "High", False),
    ]
    assert all(t.source == "acp" for t in result.thought_levels)
    assert [(m.id, m.default) for m in result.models] == [("acme/one", True), ("acme/two", False)]
    await assert_process_reaped(collector)


def test_parse_commands_merges_multiple_updates_and_tolerates_malformed() -> None:
    """多条 available_commands_update 累计合并；畸形条目跳过；描述压成单行。"""
    commands = _parse_commands(
        [
            {
                "sessionUpdate": "available_commands_update",
                "commands": [
                    {"name": "init", "description": "a\nb"},
                    "bad",
                    {"description": "无 name"},
                ],
            },
            {"commands": [{"name": "review"}]},
            "not-a-dict",
        ]
    )
    assert [(c.name, c.description) for c in commands] == [("init", "a b"), ("review", "")]


def test_parse_commands_accepts_available_commands_field() -> None:
    """kimi 的通知用 ACP 规范字段 `availableCommands`（真机实测），同样要采到；
    `commands` 字段的既有形态不受影响。两个字段都没有 → 安静跳过。"""
    commands = _parse_commands(
        [
            {
                "sessionUpdate": "available_commands_update",
                "availableCommands": [
                    {"name": "review", "description": "review\nchanges"},
                    {"name": "init"},
                ],
            },
            {"sessionUpdate": "available_commands_update", "commands": [{"name": "legacy"}]},
            {"sessionUpdate": "available_commands_update"},
        ]
    )
    assert [(c.name, c.description) for c in commands] == [
        ("review", "review changes"),
        ("init", ""),
        ("legacy", ""),
    ]
