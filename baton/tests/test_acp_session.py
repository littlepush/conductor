"""ACP 会话交互集成测试：经真实子进程 + stdio JSON-RPC 全链路（fake_agent）。

覆盖设计文档 §6 P1 验证项：
- new / resume / load（吞 replay）三种会话建立；
- prompt 全链路：turn_started → chunk / tool_call → turn_finished；
- 恶意样本（坏 JSON、未知变体、缺 messageId）不崩溃、不丢事件流；
- cancel → turn_finished(stop_reason=cancelled)；
- agent 崩溃 → error + 合成 turn_finished(error)。
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.providers import kimi_telemetry
from baton.providers.acp.session import (
    AcpProvider,
    AcpSession,
    _ensure_resource_link_names,
    _resource_link_name,
)
from baton.providers.base import Binding, TurnContext

TESTS_DIR = Path(__file__).parent
AGENT = TESTS_DIR / "fake_agent" / "agent.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
WORKDIR = str(TESTS_DIR)
PROMPT = [{"type": "text", "text": "测试 prompt"}]


def make_provider(scenario: str) -> AcpProvider:
    """以 fake_agent 为 agent 构建 AcpProvider（走完整传输栈）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
    )
    return AcpProvider(entry)


def make_telemetry_provider(scenario: str) -> AcpProvider:
    """同 make_provider，但条目声明 usage_telemetry="kimi-wire"（接线测试用）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        usage_telemetry="kimi-wire",
    )
    return AcpProvider(entry)


def make_title_provider(scenario: str) -> AcpProvider:
    """同 make_provider，但条目声明 title_read="kimi-state"（接线测试用）。"""
    entry = ProviderEntry(
        name="fake",
        mode="acp",
        command=sys.executable,
        args=[str(AGENT), "--script", str(SCENARIOS / scenario)],
        title_read="kimi-state",
    )
    return AcpProvider(entry)


async def run_turn(
    provider: AcpProvider, binding: Binding | None, blocks: list[dict] | None = None
) -> tuple[AcpSession, list[Any]]:
    """open_session + 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(WORKDIR, binding)
    turn = TurnContext(session_id="cs_1", provider="fake")
    events: list[Any] = []
    async for event in session.prompt(turn, blocks if blocks is not None else PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.mark.asyncio
async def test_turn_usage_reported_in_turn_finished() -> None:
    """usage_update 累计 + prompt 应答 usage → turn_finished.usage 协议键形。

    对齐 opencode v2.1.2 实测形态：应答 usage 带 inputTokens / outputTokens，
    usage_update 通知带 used / size / cost。
    """
    provider = make_provider("acp_turn_usage.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "reasoning_output_tokens": 21,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }
    # usage 事件照常上报（既有行为不变）
    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[0].data["used"] == 8193


@pytest.mark.asyncio
async def test_turn_usage_partial_without_response_usage() -> None:
    """只有 usage_update、prompt 应答无 usage → usage 只含 used / size（cost 缺省不出键）。"""
    provider = make_provider("acp_usage_update_only.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] == {"used": 100, "size": 1000}


@pytest.mark.asyncio
async def test_turn_usage_none_when_agent_provides_nothing() -> None:
    """agent 不提供任何 usage（kimi 2.1.1 实测形态：应答只有 stopReason、
    无 usage_update 通知）→ turn_finished.usage 如实为 None。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["usage"] is None


@pytest.mark.asyncio
async def test_new_flow_end_to_end() -> None:
    """无 binding → new；事件流 turn_started → chunk/tool_call → turn_finished。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "sess_fake_1"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["role"] == "reasoning" for e in chunks)
    assert any(e.data["message_id"] == "m9" and e.data["role"] == "assistant" for e in chunks)
    # thought 无 messageId → 合成
    thought = next(e for e in chunks if e.data["role"] == "reasoning")
    assert thought.data["synthetic_message_id"] is True

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    assert tools[0].data["action"] == "read_file"
    assert tools[0].data["targets"] == [f"{WORKDIR}/README.md"]
    assert tools[-1].data["status"] == "completed"


@pytest.mark.asyncio
async def test_resume_without_replay() -> None:
    """binding 命中且 agent 支持 resume → session/resume，不产生重放事件。"""
    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "resume"
    assert session.agent_session_id == "sess_prev"
    assert events[-1].data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_resume_reads_local_title(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """title_read="kimi-state"：resume 后从 kimi 本地 state.json 读回标题。

    无头 ACP 模式 kimi 不生成标题（生成只在它的 UI 里发生），标题只能靠
    下一次 resume 读回——generated 标题可报，replaceable 占位不报。
    """
    state_dir = tmp_path / "sessions" / "wd_test" / "sess_prev"
    state_dir.mkdir(parents=True)
    (state_dir / "state.json").write_text(
        json.dumps(
            {"title": "修复登录超时", "titleKind": "generated", "isCustomTitle": False},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))

    provider = make_title_provider("new_flow.jsonl")
    await provider.start()
    session, _events = await run_turn(provider, Binding("sess_prev"))
    assert session.initial_title() == {"title": "修复登录超时", "source": "generated"}

    # 占位标题（titleKind=replaceable）不报：改 state 后再 resume
    (state_dir / "state.json").write_text(
        json.dumps(
            {"title": "用户输入的原始文本很长很长", "titleKind": "replaceable"},
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    provider2 = make_title_provider("new_flow.jsonl")
    await provider2.start()
    session2, _ = await run_turn(provider2, Binding("sess_prev"))
    assert session2.initial_title() is None


@pytest.mark.asyncio
async def test_new_session_skips_local_title(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """title_read 只在 resume / load 路径读；new 会话不读本地状态。"""
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))
    provider = make_title_provider("new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, Binding(None))
    assert session.resumed == "new"
    assert session.initial_title() is None


@pytest.mark.asyncio
async def test_no_title_read_flag_never_touches_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """未声明 title_read 的 provider（缺省）不读任何本地文件。"""
    state_dir = tmp_path / "sessions" / "wd_test" / "sess_prev"
    state_dir.mkdir(parents=True)
    (state_dir / "state.json").write_text(
        json.dumps({"title": "不该被读到", "titleKind": "generated"}), encoding="utf-8"
    )
    monkeypatch.setenv("KIMI_CODE_HOME", str(tmp_path))

    provider = make_provider("new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, Binding("sess_prev"))
    assert session.initial_title() is None


@pytest.mark.asyncio
async def test_load_swallows_replay() -> None:
    """仅支持 load → session/load；重放流就地吞掉，不产生事件。"""
    provider = make_provider("load_replay.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding("sess_prev"))

    assert session.resumed == "load"
    assert session.agent_session_id == "sess_prev"
    texts = [
        e.data["content"].get("text", "")
        for e in events
        if e.event == EVENT_MESSAGE_CHUNK and isinstance(e.data.get("content"), dict)
    ]
    assert "新内容" in texts
    assert all("历史重放" not in t for t in texts)


@pytest.mark.asyncio
async def test_malicious_stream_does_not_crash() -> None:
    """坏 JSON / 未知变体 / 缺字段：不崩溃，事件流完整走到 turn_finished。"""
    provider = make_provider("malformed_stream.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any("仍存活" in str(e.data.get("content")) for e in chunks)
    # 坏行被记进排障尾巴而非抛出
    assert any("malformed" in line for line in session._rpc.transport.stderr_tail)  # noqa: SLF001


@pytest.mark.asyncio
async def test_cancel_yields_cancelled_turn() -> None:
    """cancel → agent 收尾 → turn_finished(stop_reason=cancelled)。"""
    provider = make_provider("cancel_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_MESSAGE_CHUNK:
            await session.cancel()
    await session.close()

    finished = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_crash_synthesizes_error_turn() -> None:
    """agent 子进程中途死亡：error + 合成 turn_finished(error)，状态机不悬空。"""
    provider = make_provider("hang_until_cancel.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []

    async def consume() -> None:
        async for event in session.prompt(turn, PROMPT):
            events.append(event)

    consumer = asyncio.create_task(consume())
    # 等 turn 进行到第一条消息（agent 挂起等待中），注入故障：杀掉 agent 子进程
    deadline = asyncio.get_running_loop().time() + 10
    while not any(e.event == EVENT_MESSAGE_CHUNK for e in events):
        assert asyncio.get_running_loop().time() < deadline, "等第一条消息超时"
        await asyncio.sleep(0.02)
    assert session._rpc.transport._process is not None  # noqa: SLF001
    session._rpc.transport._process.kill()  # noqa: SLF001 - 故障注入
    await asyncio.wait_for(consumer, timeout=10)
    await session.close()

    codes = [e.data["code"] for e in events if e.event == "error"]
    assert codes, "必须合成 error 事件"
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


@pytest.mark.asyncio
async def test_provider_spawns_resolved_binary_path(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """环境变量解析出的绝对路径会被用来拉起 agent。

    PATH 里没有该命令时，靠 BATON_PROVIDER_BIN_<名字> 找到可执行文件就能起
    （设计决定 D-7 的第二层）。
    """
    from baton.catalog import provider_bin_env_name

    binary = tmp_path / "demo-bin"
    binary.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setenv(provider_bin_env_name("demo"), str(binary))
    entry = ProviderEntry(name="demo", mode="acp", command="demo-bin")
    provider = AcpProvider(entry)

    await provider.start()

    assert provider._entry.command == str(binary)  # noqa: SLF001 - 查解析结果


@pytest.mark.asyncio
async def test_open_session_records_failure_phase(tmp_path: Path) -> None:
    """会话建立失败时 provider.current_phase 保留失败所处阶段名（Issue #57）。

    用一个立即退出的假 agent（initialize 握手必然失败）验证：异常上抛后
    current_phase 停在"initialize"，app 层据此写带阶段名的 error 文件日志。
    """
    entry = ProviderEntry(name="dead", mode="acp", command="false")
    provider = AcpProvider(entry)
    await provider.start()

    from baton.providers.acp.rpc import RpcError

    with pytest.raises((RpcError, ConnectionError)):
        await provider.open_session(tmp_path.as_posix(), Binding(None))
    assert provider.current_phase == "initialize"


# ---- resource_link 缺 name 的通用补齐（ACP 校验必填，opencode / kimi 都拒绝） ----

_IMAGE_PROMPT = [
    {
        "type": "resource_link",
        "uri": "file:///Users/test/.conductor/podium/uploads/sessions/cs_x/image.png",
    },
    {"type": "text", "text": "看下这张图"},
]


@pytest.mark.asyncio
async def test_prompt_fills_missing_resource_link_name() -> None:
    """缺 name 的 resource_link 块在发送前从 uri 补文件名，turn 正常完成。

    server 组装的块可能只有 type + uri，而 ACP 校验要求该块必填 name，
    opencode / kimi 都会以 -32602 拒绝。fake agent 以 require_prompt 校验
    收到的块（模拟严格 schema 校验）：baton 补齐 name 后校验通过，
    stop_reason 为 end_turn。
    """
    provider = make_provider("acp_resource_link_name.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None), blocks=_IMAGE_PROMPT)

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["stop_reason"] == "end_turn"


@pytest.mark.asyncio
async def test_prompt_nameless_block_rejected_by_strict_agent() -> None:
    """反向对照：脚本期望未补 name 的块，实际收到补齐过的 → 校验拒绝。

    证明 require_prompt 校验真实生效，且 baton 确实在发送前补了 name
    （若 baton 没补，两边一致，turn 不会报错）。
    """
    provider = make_provider("acp_resource_link_name_negative.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None), blocks=_IMAGE_PROMPT)

    finished = events[-1]
    assert finished.event == EVENT_TURN_FINISHED
    assert finished.data["stop_reason"] == "error"
    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_error"


def test_ensure_resource_link_names_fills_from_uri() -> None:
    """缺 name 的块从 uri 提取文件名补齐；其余块与原始数据不被改动。"""
    blocks = [
        {"type": "resource_link", "uri": "file:///a/b/pic%201.png"},
        {"type": "text", "text": "hello"},
    ]
    patched = _ensure_resource_link_names(blocks)
    assert patched[0] == {
        "type": "resource_link",
        "uri": "file:///a/b/pic%201.png",
        "name": "pic 1.png",
    }
    assert patched[1] is blocks[1]
    # 原列表与原块字典保持原样（不原地改）
    assert blocks[0] == {"type": "resource_link", "uri": "file:///a/b/pic%201.png"}
    assert len(blocks) == 2


def test_ensure_resource_link_names_keeps_existing_name() -> None:
    """已有 name 的块保持原样（不覆盖调用方给的值）。"""
    blocks = [{"type": "resource_link", "uri": "file:///a/x.png", "name": "自定义.png"}]
    assert _ensure_resource_link_names(blocks) == [
        {"type": "resource_link", "uri": "file:///a/x.png", "name": "自定义.png"}
    ]


def test_ensure_resource_link_names_no_gap_returns_same_list() -> None:
    """没有缺口的列表原样返回（同一对象，不产生拷贝）。"""
    blocks = [{"type": "text", "text": "只有文本"}]
    assert _ensure_resource_link_names(blocks) is blocks


def test_resource_link_name_falls_back_to_uri() -> None:
    """uri 提取不出文件名时回退用 uri 本身，不补空 name。"""
    assert _resource_link_name("file:///") == "file:///"
    assert _resource_link_name("") == ""
    assert _resource_link_name("file:///a/b/图.png") == "图.png"


@pytest.mark.asyncio
async def test_agent_error_data_reaches_error_event_message() -> None:
    """agent 错误应答带 data 时，详情序列化进错误事件消息（改进项三）。

    现场口径（Issue #55）：opencode 的 -32602 应答 data 里指明第 0 个块缺
    name 字段，该详情此前在异常转字符串这一步丢失，podium 只能看到
    Invalid params。fake agent 按 reject 脚本回带 data 的错误应答，
    断言错误事件消息里能看到 data 内容。
    """
    provider = make_provider("acp_prompt_error_data.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_error"
    message = errors[0].data["message"]
    assert "code=-32602" in message
    assert "Invalid params" in message
    assert "data=" in message
    assert "expected string, received undefined" in message
    # turn 状态机照常收尾：stop_reason 仍为 error，退出码语义不变
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"


# ---- kimi 本地遥测补充接线（Issue #63 阶段 2；遥测模块用测试替身代替） ----


class _TelemetryDouble:
    """kimi_telemetry 快照 / 收集两个函数的测试替身：记录调用、返回预置结果。

    替身装在遥测模块上（session.py 经模块属性调用），快照与收集的调用次数
    和入参都可断言——触发与否、触发时机的验证依据。
    """

    def __init__(
        self,
        snapshot_result: dict[str, int] | None,
        supplement_result: dict[str, int] | None,
    ) -> None:
        self.snapshot_result = snapshot_result
        self.supplement_result = supplement_result
        self.snapshot_calls: list[str] = []
        self.collect_calls: list[tuple[str, dict[str, int] | None]] = []

    def snapshot_wire_offsets(
        self, agent_session_id: str, **_kwargs: object
    ) -> dict[str, int] | None:
        self.snapshot_calls.append(agent_session_id)
        return self.snapshot_result

    def collect_turn_usage(
        self, agent_session_id: str, snapshot: dict[str, int] | None, **_kwargs: object
    ) -> dict[str, int] | None:
        self.collect_calls.append((agent_session_id, snapshot))
        return self.supplement_result


def install_telemetry_double(monkeypatch: pytest.MonkeyPatch, double: _TelemetryDouble) -> None:
    """把替身装到遥测模块上，并把写入等待窗口调为 0（不拖慢测试）。"""
    monkeypatch.setattr(kimi_telemetry, "snapshot_wire_offsets", double.snapshot_wire_offsets)
    monkeypatch.setattr(kimi_telemetry, "collect_turn_usage", double.collect_turn_usage)
    monkeypatch.setattr("baton.providers.acp.session.WIRE_FLUSH_GRACE_SECONDS", 0.0)


@pytest.mark.asyncio
async def test_telemetry_fills_both_keys_without_response_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """kimi 形态（应答无 usage、无 usage_update）：turn_finished.usage 含
    遥测补充的 input_tokens / output_tokens 两个键。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    # 快照在 turn 开始（下发 session/prompt 前）记录，收集拿到的是同一份快照
    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == [("sess_fake_1", {"agents/main/wire.jsonl": 0})]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["usage"] == {"input_tokens": 123, "output_tokens": 45}


@pytest.mark.asyncio
async def test_telemetry_defers_to_response_usage(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """opencode 形态（应答带 inputTokens / outputTokens）：以应答数据为准，
    遥测结果不覆盖应答里已有的键。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 999, "output_tokens": 999},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_turn_usage.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.collect_calls
    assert events[-1].data["usage"] == {
        "input_tokens": 7132,
        "output_tokens": 16,
        "cache_read_tokens": 1024,
        "reasoning_output_tokens": 21,
        "used": 8193,
        "size": 1048576,
        "cost": {"amount": 0, "currency": "USD"},
    }


@pytest.mark.asyncio
async def test_telemetry_fills_only_missing_keys(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """只补缺失键：usage_update 已提供的 used / size 保持不动，遥测只补
    应答与通知里都没有的 input_tokens / output_tokens（设计 D4）。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_usage_update_only.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].data["usage"] == {
        "used": 100,
        "size": 1000,
        "input_tokens": 123,
        "output_tokens": 45,
    }


@pytest.mark.asyncio
async def test_error_turn_skips_telemetry_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """error 收尾的 turn 不补充：快照照常记录（turn 开始时无法预知结果），
    终态后不触发收集，usage 保持 None（与既有「error turn 无 usage」一致）。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("acp_prompt_error_data.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert events[-1].data["stop_reason"] == "error"
    assert events[-1].data["usage"] is None
    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == []


@pytest.mark.asyncio
async def test_cancelled_turn_still_supplemented(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """cancelled 收尾同样补充（走等待窗口 → 收集 → 合并）：
    取消的 turn 里已完成的 step 也要计入。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("cancel_flow.jsonl")
    await provider.start()
    session = await provider.open_session(WORKDIR, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="fake")

    events: list[Any] = []
    async for event in session.prompt(turn, PROMPT):
        events.append(event)
        if event.event == EVENT_MESSAGE_CHUNK:
            await session.cancel()
    await session.close()

    finished = [e for e in events if e.event == EVENT_TURN_FINISHED]
    assert len(finished) == 1
    assert finished[0].data["stop_reason"] == "cancelled"
    assert finished[0].data["usage"] == {"input_tokens": 123, "output_tokens": 45}
    assert double.collect_calls


@pytest.mark.asyncio
async def test_undeclared_telemetry_never_triggers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """catalog 未声明 usage_telemetry 的 provider 完全不触发：
    快照与收集都不调用，turn_finished.usage 保持既有行为。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_provider("new_flow.jsonl")  # 未声明 usage_telemetry
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.snapshot_calls == []
    assert double.collect_calls == []
    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_snapshot_failure_skips_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """快照失败（返回 None，没有归属依据）：终态后跳过收集，
    turn 照常收尾、usage 缺键（设计 D7：失败不阻断收尾）。"""
    double = _TelemetryDouble(
        snapshot_result=None,
        supplement_result={"input_tokens": 123, "output_tokens": 45},
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.snapshot_calls == ["sess_fake_1"]
    assert double.collect_calls == []
    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_collect_none_keeps_keys_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """遥测收集返回 None（失败 / 无合格记录）：缺键，不虚构 0（设计 D4）。"""
    double = _TelemetryDouble(
        snapshot_result={"agents/main/wire.jsonl": 0},
        supplement_result=None,
    )
    install_telemetry_double(monkeypatch, double)
    provider = make_telemetry_provider("new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, Binding(None))

    assert double.collect_calls
    assert events[-1].data["usage"] is None
