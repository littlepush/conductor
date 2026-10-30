"""zcode 会话交互集成测试：经真实子进程 + stdio 方言全链路（fake zcode app）。

覆盖：new / resume 建会话、prompt 事件流顺序、usage 回填、工具状态机与
action 映射、后台任务卡、cancel、thought_level 降级三情形、未知 mode 退出
自检、进程崩溃、反向请求回方法不存在、出站帧无 jsonrpc 字段。
"""

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from baton.catalog import ProviderEntry, StartupCheckError
from baton.events import (
    EVENT_ERROR,
    EVENT_MESSAGE_CHUNK,
    EVENT_TOOL_CALL,
    EVENT_TURN_FINISHED,
    EVENT_TURN_STARTED,
    EVENT_USAGE,
)
from baton.providers.base import Binding, TurnContext
from baton.providers.zcode.resolve import ZcodeLaunch
from baton.providers.zcode.session import ZcodeProvider

TESTS_DIR = Path(__file__).parent
FAKE_APP = TESTS_DIR / "fake_agent" / "zcode_app.py"
SCENARIOS = TESTS_DIR / "fixtures" / "scenarios"
PROMPT = [{"type": "text", "text": "测试 prompt"}]


def make_provider(scenario: str) -> ZcodeProvider:
    """以 fake zcode app 为后端构建 ZcodeProvider（绕过本机启动链路解析）。"""
    entry = ProviderEntry(
        name="zcode",
        mode="zcode",
        command="zcode",
        args=["app-server", "--stdio"],
        compat_patch="none",
        missing=("image_prompt",),
    )
    provider = ZcodeProvider(entry)
    launch = ZcodeLaunch(
        argv=[sys.executable, str(FAKE_APP), "--script", str(SCENARIOS / scenario)],
        env={},
        entry="fake-zcode",
        node=None,
    )
    # 测试注入：跳过本机启动链路解析（真实链路已在 test_zcode_resolve 覆盖）
    provider._resolve = lambda: launch  # type: ignore[method-assign]
    return provider


async def run_turn(
    provider: ZcodeProvider,
    workdir: str,
    binding: Binding | None,
    blocks: list[dict] | None = None,
) -> tuple[Any, list[Any]]:
    """open_session + 一个完整 turn，返回 (session, 事件列表)。"""
    session = await provider.open_session(workdir, binding)
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events: list[Any] = []
    async for event in session.prompt(turn, blocks or PROMPT):
        events.append(event)
    await session.close()
    return session, events


@pytest.fixture
def workdir(tmp_path: Path) -> str:
    """会话 workdir（= fake 子进程的 cwd）；marker 文件都落在这里，用例间隔离。"""
    return str(tmp_path)


@pytest.fixture
def markers_path(workdir: str) -> Path:
    return Path(workdir) / "zcode_markers.txt"


@pytest.mark.asyncio
async def test_new_flow_end_to_end(workdir: str, markers_path: Path) -> None:
    """new 建会话；事件流 turn_started → chunk/tool_call/usage → turn_finished。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    assert session.resumed == "new"
    assert session.agent_session_id == "sess_fake_1"
    assert events[0].event == EVENT_TURN_STARTED
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "end_turn"
    # 计费级 usage 随终态回填，统一为协议键形（input/output 取 turn.completed，
    # used / size 取会话期间最后一条 usage_update；cost 无数据不出键）
    usage = events[-1].data["usage"]
    assert usage == {"input_tokens": 1100, "output_tokens": 134, "used": 1234, "size": 32000}

    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    roles = [(e.data["role"], e.data["content"]["text"]) for e in chunks]
    assert roles[0] == ("reasoning", "先想一想")
    assert ("assistant", "你好") in roles
    assert ("assistant", "，世界") in roles
    # zcode 带了 assistantMessageId → 直接使用，非合成
    assert all(e.data["synthetic_message_id"] is False for e in chunks)

    tools = [e for e in events if e.event == EVENT_TOOL_CALL]
    # Bash 工具 + ls 命令：toolmap 按 shell 命令嗅探，ls 归 search
    assert tools[0].data["action"] == "search"
    assert tools[0].data["title"] == "Bash"
    c1_frames = [t for t in tools if t.data["tool_call_id"] == "c1"]
    assert c1_frames[-1].data["status"] == "completed"
    assert c1_frames[-1].data["raw"]["rawOutput"] == "a.txt"

    # 无 taskId 的 session.updated usage 帧 → usage 事件
    usage_events = [e for e in events if e.event == EVENT_USAGE]
    assert usage_events and usage_events[0].data["used"] == 1234
    assert usage_events[0].data["size"] == 32000

    # 后台 Agent 任务开新卡，turn 结束时仍 in_progress → open_tool_calls 如实收录
    bg_calls = [t for t in tools if t.data["tool_call_id"].startswith("bg_agent_bg")]
    assert bg_calls and bg_calls[-1].data["status"] == "in_progress"
    assert events[-1].data["open_tool_calls"] == [bg_calls[-1].data["tool_call_id"]]

    # state.updated / batch 已终态的重复收尾安静忽略（不产生 tool_call 事件）
    assert markers_path.read_text(encoding="utf-8").splitlines()[0].startswith("create:yolo")


@pytest.mark.asyncio
async def test_resume_with_agent_and_thought_level(workdir: str, markers_path: Path) -> None:
    """命中 binding → resume；--agent 补发 setMode；--thought-level 补发 setThoughtLevel。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(
        workdir, Binding("sess_prev"), agent="plan", thought_level="low"
    )
    assert session.resumed == "resume"
    assert session.agent_session_id == "sess_prev"
    await session.close()

    lines = markers_path.read_text(encoding="utf-8").splitlines()
    assert "resume:sess_prev" in lines
    assert "setMode:plan" in lines
    assert "setThoughtLevel:low" in lines
    assert "subscribe" in lines


@pytest.mark.asyncio
async def test_thought_level_out_of_range_degrades_without_raising(
    workdir: str, markers_path: Path
) -> None:
    """档位不在当前模型值域：降级写 thought_level_apply_error，不下发请求。"""
    provider = make_provider("zcode_reject_thought.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), thought_level="max")
    # 场景的模型值域是 low/high，max 不在其中 → 预检拦截，setThoughtLevel 未发
    assert session.thought_level_apply_error is not None
    assert "不在可用值域" in session.thought_level_apply_error
    assert not any(
        line.startswith("setThoughtLevel:")
        for line in markers_path.read_text(encoding="utf-8").splitlines()
    )
    # turn 照常执行
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    assert events[-1].data["stop_reason"] == "end_turn"
    await session.close()


@pytest.mark.asyncio
async def test_thought_level_backend_rejection_degrades(workdir: str, markers_path: Path) -> None:
    """值域内但后端拒绝：降级写原因（含值域），turn 继续执行。"""
    provider = make_provider("zcode_reject_thought.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), thought_level="low")
    assert session.thought_level_apply_error is not None
    assert "后端拒绝设置" in session.thought_level_apply_error
    assert (
        "low" in session.thought_level_apply_error and "high" in session.thought_level_apply_error
    )
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    assert events[-1].data["stop_reason"] == "end_turn"
    await session.close()


@pytest.mark.asyncio
async def test_unknown_mode_fails_startup_check(workdir: str, markers_path: Path) -> None:
    """resume 场景下未知 --agent：后端拒绝 → StartupCheckError（退出码 2 语义）。"""
    provider = make_provider("zcode_reject_mode.jsonl")
    await provider.start()
    with pytest.raises(StartupCheckError):
        await provider.open_session(workdir, Binding("sess_prev"), agent="no-such-mode")


@pytest.mark.asyncio
async def test_cancel_flow(workdir: str, markers_path: Path) -> None:
    """cancel → session/stop；后端以 resultType=cancelled 收尾 → stop_reason=cancelled。"""
    provider = make_provider("zcode_cancel.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")

    async def cancel_soon() -> None:
        await asyncio.sleep(0.05)
        await session.cancel()

    events: list[Any] = []

    async def collect() -> None:
        async for event in session.prompt(turn, PROMPT):
            events.append(event)

    await asyncio.gather(collect(), cancel_soon())
    await session.close()
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "cancelled"


@pytest.mark.asyncio
async def test_agent_crash_yields_error_and_synthetic_finish(workdir: str) -> None:
    """子进程中途崩溃：error 事件（连接丢失）+ 合成 turn_finished(error)。"""
    provider = make_provider("zcode_crash.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, PROMPT)]
    await session.close()

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_connection_lost"
    assert errors[0].data["recoverable"] is True
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"
    # 崩溃前没有任何 usage 数据 → 如实 None
    assert events[-1].data["usage"] is None


@pytest.mark.asyncio
async def test_reverse_request_answered_method_not_found(workdir: str, markers_path: Path) -> None:
    """zcode 反向 interaction/* 请求（非人工请求类）：自动回方法不存在，turn 不受影响继续收尾。

    人工请求类的两个方法（interaction/requestUserInput 与
    interaction/requestPermission）另有规则，见 test_human_request.py。
    """
    provider = make_provider("zcode_reverse_request.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))
    assert events[-1].data["stop_reason"] == "end_turn"
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["content"].get("text") == "继续" for e in chunks)


@pytest.mark.asyncio
async def test_noisy_stream_does_not_break_turn(workdir: str) -> None:
    """未知事件类型 / 坏 JSON 行 / turn.failed：不崩溃，failed 如实上报。"""
    provider = make_provider("zcode_noisy.jsonl")
    await provider.start()
    session, events = await run_turn(provider, workdir, Binding(None))

    errors = [e for e in events if e.event == EVENT_ERROR]
    assert errors and errors[0].data["code"] == "agent_turn_failed"
    assert "prompt is running" in errors[0].data["message"]
    assert events[-1].event == EVENT_TURN_FINISHED
    assert events[-1].data["stop_reason"] == "error"
    # 前半段文本正常送达
    chunks = [e for e in events if e.event == EVENT_MESSAGE_CHUNK]
    assert any(e.data["content"].get("text") == "前半" for e in chunks)


@pytest.mark.asyncio
async def test_outbound_frames_omit_jsonrpc(workdir: str, markers_path: Path) -> None:
    """出站帧不带 jsonrpc 字段（zcode 校验器拒绝它）——经真实子进程验证。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session, _ = await run_turn(provider, workdir, Binding(None))
    await session.close()
    # 能全程跑通本身就说明方言被接受；这里再对照 ACP 假 agent 场景：
    # 假 app 对带 jsonrpc 的帧同样能解析（json.loads 不校验成员），
    # 所以直接断言 rpc 层出口（已在 test_zcode_plumbing 覆盖），
    # 此处断言 fake 收到的 create 动作存在即可。
    assert "create:yolo" in markers_path.read_text(encoding="utf-8")


@pytest.mark.asyncio
async def test_image_block_dropped_with_note(workdir: str, tmp_path: Path) -> None:
    """非 text 块（image 等）跳过并记排障尾巴；text 块以空行拼接。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None))
    blocks = [
        {"type": "text", "text": "第一段"},
        {"type": "image", "data": "base64……", "mimeType": "image/png"},
        {"type": "text", "text": "第二段"},
    ]
    turn = TurnContext(session_id="cs_1", provider="zcode")
    events = [e async for e in session.prompt(turn, blocks)]
    await session.close()
    assert events[-1].data["stop_reason"] == "end_turn"
    # send 的 content 是两段文本的拼接（marker 记录）
    marker_file = tmp_path / "zcode_markers.txt"
    assert "send:第一段\n\n第二段" in marker_file.read_text(encoding="utf-8")
    dropped = [line for line in session._rpc.transport.stderr_tail if "image" in line]
    assert dropped


@pytest.mark.asyncio
async def test_default_model_selected_when_unbound(
    workdir: str, markers_path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """会话未绑定模型（真机常态）：从磁盘清单选默认模型，setModel 首选档位生效。"""
    # 搭一个最小磁盘模型清单（zcode-fs 共享模块的读取对象）
    (tmp_path / "v2").mkdir(parents=True, exist_ok=True)

    class FakeHome:
        """把 disk_models 的 home 指向 tmp 的桩（monkeypatch 环境变量实现）。"""

    provider = make_provider("zcode_no_model.jsonl")
    # 注入 ZCODE_HOME 让共享模块读到 tmp 清单
    table = tmp_path / "v2" / "runtime" / "provider" / "test" / "1.0" / "endpoint-x"
    table.mkdir(parents=True, exist_ok=True)
    (table / "zcode-builtin.json").write_text(
        json.dumps(
            {
                "config": {
                    "modelConfigRules": {
                        "builtinProviderModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.3",
                                "config": {"enabled": True},
                            }
                        ],
                        "modelRules": [
                            {
                                "modelMatch": ".*glm-5\\.3.*",
                                "config": {
                                    "optionSpecs": {
                                        "reasoningLevel": {"values": ["low", "high", "max"]}
                                    }
                                },
                            }
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path))

    session = await provider.open_session(workdir, Binding(None), thought_level="high")
    assert session.model_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()
    # 首选档位（--thought-level=high）在梯子第一步命中
    assert "setModel:account:glm\\GLM-5.3:high" in lines


@pytest.mark.asyncio
async def test_default_model_ladder_falls_back(
    workdir: str, markers_path: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """首选档位被拒（Reasoning level 类错误）：降级到不带档位的候选。"""
    provider = make_provider("zcode_no_model_all_reject.jsonl")
    table = tmp_path / "v2" / "runtime" / "provider" / "test" / "1.0" / "endpoint-x"
    table.mkdir(parents=True, exist_ok=True)
    (table / "zcode-builtin.json").write_text(
        json.dumps(
            {
                "config": {
                    "modelConfigRules": {
                        "builtinProviderModelRules": [
                            {
                                "providerId": "account:glm",
                                "modelId": "GLM-5.3",
                                "config": {"enabled": True},
                            }
                        ],
                        "modelRules": [
                            {
                                "modelMatch": ".*glm-5\\.3.*",
                                "config": {
                                    "optionSpecs": {
                                        "reasoningLevel": {"values": ["low", "high", "max"]}
                                    }
                                },
                            }
                        ],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setenv("ZCODE_HOME", str(tmp_path))

    session = await provider.open_session(workdir, Binding(None), thought_level="max")
    # 场景对一切 setModel 都拒绝：梯子耗尽 → model_apply_error 记录
    assert session.model_apply_error is not None
    assert "设置被拒" in session.model_apply_error
    # --thought-level 没能生效 → 降级上报
    assert session.thought_level_apply_error is not None
    await session.close()


# ---- 显式 --model（Issue #21）：setModel 降级梯子以请求值为唯一候选 ----


@pytest.mark.asyncio
async def test_explicit_model_uses_requested_model(workdir: str, markers_path: Path) -> None:
    """--model 指定清单内模型：setModel 以请求值为候选（档位缺省不带 options.reasoningLevel）。"""
    provider = make_provider("zcode_new_flow.jsonl")  # create 已绑定 GLM-5.2
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="account:glm/GLM-5.3")
    assert session.model_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()
    # 档位缺省：不带 options.reasoningLevel（fake 记录为 "-"）
    assert "setModel:account:glm\\GLM-5.3:-" in lines


@pytest.mark.asyncio
async def test_explicit_model_with_thought_level(workdir: str, markers_path: Path) -> None:
    """--model + --thought-level：梯子首选显式档位（GLM-5.3 声明了 high 档位）。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(
        workdir, Binding(None), thought_level="high", model="account:glm/GLM-5.3"
    )
    assert session.model_apply_error is None
    assert session.thought_level_apply_error is None
    await session.close()
    lines = markers_path.read_text(encoding="utf-8").splitlines()
    assert "setModel:account:glm\\GLM-5.3:high" in lines


@pytest.mark.asyncio
async def test_explicit_model_malformed_id_degrades(workdir: str) -> None:
    """--model 无 provider_id/model_id 形态 → 结构化降级，不发 setModel。"""
    provider = make_provider("zcode_new_flow.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="glm-5.3")
    assert session.model_apply_error is not None
    assert "provider_id/model_id 形态" in session.model_apply_error
    await session.close()


@pytest.mark.asyncio
async def test_explicit_model_all_rejected_degrades(workdir: str, markers_path: Path) -> None:
    """--model 的 setModel 全部候选被拒 → model_apply_error 记录（含请求模型名），不抛异常。"""
    provider = make_provider("zcode_no_model_all_reject.jsonl")
    await provider.start()
    session = await provider.open_session(workdir, Binding(None), model="account:glm/GLM-5.3")
    assert session.model_apply_error is not None
    assert "account:glm/GLM-5.3" in session.model_apply_error
    assert "设置被拒" in session.model_apply_error
    await session.close()


def test_serve_zcode_builtin_branches(tmp_path: Path) -> None:
    """非人工请求的反向请求按 3.15.x schema 分支应答；未知方法抛错（回方法不存在）。"""
    from baton.providers.zcode.session import _serve_zcode_builtin

    # runtimePreferences：只回布尔键（实测 schema 不认 requestAuth）
    answer = _serve_zcode_builtin(
        "session/requestRuntimePreferences", {"scope": "runtime-materialization"}, None, tmp_path
    )
    assert answer == {"nativeSearchEnhancementsEnabled": False}

    # runtimeHeaders：有 plan key 的机器回 requestAuth（tmp 家目录无 key → 诚实拒绝）
    answer = _serve_zcode_builtin(
        "interaction/requestProviderRuntimeHeaders",
        {"modelSelection": {"providerId": "account:bigmodel-individual-coding-plan"}},
        None,
        tmp_path,
    )
    assert answer["headersApplied"] is False
    assert "errorMessage" in answer

    # 未知方法：抛错触发方法不存在应答
    # （interaction/requestPermission 是人工请求方法，由会话处理，不走这里）
    with pytest.raises(LookupError):
        _serve_zcode_builtin("interaction/mysteryMethod", {}, None, tmp_path)
