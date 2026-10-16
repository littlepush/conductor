"""e2e：真实 baton + fake agent 全链路（设计文档 §10 S1 交付物）。

链路：podium（进程内实例）→ spawn 真实 baton（uv venv 内二进制）→
fake agent（HOME 覆盖法：临时 HOME 下 .config/baton/baton.toml 把 opencode
的 command 指向 fake_agent 脚本）→ token 经 env 注入生效 → attach / prompt
时机 / 事件流 / binding 写回 / 退出码对账全走真实通道。

断言（通过标准）：完整 turn 跑通，events / turns / bindings 落库正确；
未知 agent 由真实 baton 拒绝（exit 2 → turn failed）。
"""

import asyncio
import os
import sys
from pathlib import Path

import pytest

from conftest import make_session, running_podium

TESTS_DIR = Path(__file__).parent  # podium/tests/e2e
REPO_ROOT = Path(__file__).parents[3]  # 仓库根
BATON_TESTS_DIR = REPO_ROOT / "baton" / "tests"
FAKE_AGENT = BATON_TESTS_DIR / "fake_agent" / "agent.py"
NEW_FLOW = BATON_TESTS_DIR / "fixtures" / "scenarios" / "new_flow.jsonl"
TURN_TIMEOUT = 60.0


def baton_executable() -> Path:
    """uv venv 内的 baton 二进制（uv run pytest 时 sys.executable 同目录）。"""
    candidate = Path(sys.executable).parent / "baton"
    if not candidate.exists():
        pytest.skip("baton 可执行文件不在虚拟环境（先 uv sync）")
    return candidate


def build_fake_home(tmp_path: Path) -> Path:
    """构造覆盖 opencode command 指向 fake_agent 的临时 HOME。

    catalog 条目 args=["acp"] 恒在前（覆盖只追加），fake_agent 以自身为 command
    （带 shebang 可直执），多出来的 "acp" 位置参数由其隐藏 _ignore 参数吸收。
    """
    # 前置断言：覆盖目标必须存在且可执行——否则 baton 静默回退真实 agent，
    # e2e 会在无 opencode 的环境误失败 / 在有 opencode 的环境假通过
    assert FAKE_AGENT.is_file(), f"fake_agent 不存在：{FAKE_AGENT}"
    assert os.access(FAKE_AGENT, os.X_OK), f"fake_agent 不可执行（e2e 覆盖会失效）：{FAKE_AGENT}"
    home = tmp_path / "agent-home"
    config_dir = home / ".config" / "baton"
    config_dir.mkdir(parents=True)
    config_file = config_dir / "baton.toml"
    config_file.write_text(
        "[providers.opencode]\n"
        f'command = "{FAKE_AGENT}"\n'
        f'extra_args = ["--script", "{NEW_FLOW}"]\n',
        encoding="utf-8",
    )
    # 覆盖文件已落盘（HOME 覆盖生效的必要条件）
    assert config_file.is_file() and config_file.stat().st_size > 0
    return home


def publish_kwargs(session_id: str, workdir: str) -> dict:
    return {
        "session_id": session_id,
        "provider": "opencode",
        "workdir": workdir,
        "prompt_blocks": [{"type": "text", "text": "把 README 里的安装步骤整理成表格"}],
    }


async def wait_terminal(pod, turn_id: str, timeout: float = TURN_TIMEOUT):
    """轮询等待 turn 进入终态（baton 子进程退出对账完成）。"""
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        row = await pod.store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError(f"turn {turn_id} 未在 {timeout}s 内进入终态")


@pytest.mark.asyncio
async def test_full_turn_with_real_baton(podium_config, tmp_path) -> None:
    """完整 turn：发布 → 真实 baton（token 注入）→ 事件流 → 对账落库。"""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    # spawn 注入 HOME 覆盖（fake agent 接管 opencode provider）；baton 用真实二进制
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))
    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        ctx = await pod.turn_manager.publish_turn(**publish_kwargs(session_id, str(workdir)))
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)

        # 对账：baton exit 0 + turn_finished(end_turn) → completed
        assert row["status"] == "completed"
        assert row["stop_reason"] == "end_turn"
        assert row["exit_code"] == 0
        assert row["started_at"] is not None
        assert row["finished_at"] is not None
        # attach 信息落库（真实 baton 的 instance / 版本 / provider 会话 id）
        assert row["baton_instance"] and row["baton_instance"].startswith("baton@")
        assert row["agent_session_id"] == "sess_fake_1"
        # binding 写回（baton 经 PUT，带令牌，走真实 binding 端点）
        assert await pod.store.get_binding(session_id, "opencode") == "sess_fake_1"
        # 事件流落库：session_started 打头、turn_finished 收尾、含工具调用与分片
        events = await pod.store.get_events(ctx.turn_id)
        types = [e["event"] for e in events]
        assert types[0] == "session_started"
        assert types[-1] == "turn_finished"
        assert "message_chunk" in types
        assert "tool_call" in types
        # 聚合落库（S3）：user prompt 在首位、reasoning 合成行 + assistant 直供行
        messages, total = await pod.store.list_messages_by_turn(ctx.turn_id, 50, 0)
        assert total == 3
        assert messages[0]["role"] == "user"
        assert messages[0]["origin"] == "podium"
        # reasoning：无 messageId → baton 合成（synthetic true），thought 分片拼接
        reasoning = messages[1]
        assert reasoning["role"] == "reasoning"
        assert reasoning["message_id"] == "baton_000001"
        assert reasoning["synthetic_message_id"] == 1
        assert reasoning["content_text"] == "先看一眼"
        # assistant：agent 直供 message_id m9 → synthetic false；分片拼接完整字符串
        assistant = messages[2]
        assert assistant["role"] == "assistant"
        assert assistant["origin"] == "agent"
        assert assistant["message_id"] == "m9"
        assert assistant["synthetic_message_id"] == 0
        assert assistant["content_text"] == "搞定"
        assert assistant["started_at"] is not None
        assert assistant["ended_at"] is not None
        # 工具调用快照（tool_call 事件覆盖写）
        tool_calls = await pod.store.list_tool_calls(ctx.turn_id)
        assert len(tool_calls) == 1
        assert tool_calls[0]["tool_call_id"] == "t1"
        assert tool_calls[0]["status"] == "completed"
        assert tool_calls[0]["action"] == "read_file"
        assert tool_calls[0]["ended_at"] is not None  # 终态记账
        # 令牌不在任何原始事件 payload 里（令牌不落库）
        assert ctx.token not in "".join(e["payload_json"] for e in events)


@pytest.mark.asyncio
async def test_thought_level_passthrough_with_real_baton(podium_config, tmp_path) -> None:
    """thought_level（设计 D5/D7）：发布带值 → spawn argv 等号形式透传真实 baton →
    turn 详情与 WS turn 帧回显该字段；fake agent 无该选项 → baton 降级不阻断，
    turn 仍 completed 且事件流含 thought_level_apply_failed。"""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))

    class FrameCapture:
        """bus 订阅者替身：收帧入列表（WS turn 帧断言用）。"""

        def __init__(self) -> None:
            from podium.bus import Subscriber

            self._subscriber = Subscriber(maxsize=100, on_overflow=lambda: None)
            self.frames: list[dict] = []

        async def drain(self) -> list[dict]:
            while not self._subscriber.queue.empty():
                self.frames.append(self._subscriber.queue.get_nowait())
            return self.frames

    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        capture = FrameCapture()
        pod.bus.subscribe(subscriber=capture._subscriber, session_id=session_id, sub_id="cap-tl")
        kwargs = publish_kwargs(session_id, str(workdir))
        kwargs["thought_level"] = "low"
        ctx = await pod.turn_manager.publish_turn(**kwargs)
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)

        # 降级不阻断（D4）：fake agent 无 thought_level 选项，turn 仍 completed
        assert row["status"] == "completed"
        assert row["exit_code"] == 0
        # 详情回显发布值（turns.thought_level 落列，SELECT * 透传）
        assert row["thought_level"] == "low"
        # 事件流含降级 error（先于 session_started）与 session_started
        events = await pod.store.get_events(ctx.turn_id)
        types = [e["event"] for e in events]
        assert "error" in types
        assert types.index("error") < types.index("session_started")
        assert "turn_finished" in types

        # WS turn 帧（bus 扇出与 WS 同源）含 thought_level 字段
        frames = await capture.drain()
        turn_frames = [f for f in frames if f.get("frame") == "turn"]
        assert turn_frames, "应至少广播一次 turn 帧"
        assert all("thought_level" in f["turn"] for f in turn_frames)
        assert turn_frames[-1]["turn"]["thought_level"] == "low"


@pytest.mark.asyncio
async def test_unknown_agent_rejected_by_real_baton(podium_config, tmp_path) -> None:
    """未知 agent：真实 baton 启动自检失败（exit 2）→ turn failed(startup_check_failed)。"""
    fake_home = build_fake_home(tmp_path)
    workdir = tmp_path / "project"
    workdir.mkdir()
    from dataclasses import replace

    config = replace(podium_config, baton_exec=str(baton_executable()))
    async with running_podium(config, spawn_env={"HOME": str(fake_home)}) as pod:
        session_id = await make_session(
            pod.store, default_provider="opencode", default_workdir=str(workdir)
        )
        kwargs = publish_kwargs(session_id, str(workdir))
        kwargs["agent"] = "no-such-agent"
        ctx = await pod.turn_manager.publish_turn(**kwargs)
        assert ctx.task is not None
        row = await wait_terminal(pod, ctx.turn_id)
        assert row["status"] == "failed"
        assert row["error_code"] == "startup_check_failed"
        assert row["exit_code"] == 2
