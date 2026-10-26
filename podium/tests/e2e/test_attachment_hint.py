"""W3：附件路径拼接进提示词 e2e（docs/api.md §10.4 口径定稿）。

断言口径：下发 prompt 一律经 fake baton 落盘的 prompt 块逐字断言；job 行 /
turn 行 prompt_json 经 store 直查（job 全文不进 API 帧，§4.2c）；messages
经历史 API 断言。

覆盖（计划 §5.3 / §9 T3）：
- 简单 turn（非桥接）：下发 = 原始块 + 附加段；resource_link 原样保留；
  job 行 prompt_json = 下发全文；turn 行与 messages 记用户原始块；
- 简单 turn（桥接）：下发 = 桥接文本块 + 附加段（独立块，不并入桥接文本）；
- 编排 turn：下发 = 四段初始文本块 + 附加段（只随初始块列表下发）；
- 排队出队路径：入队时带附件 → 出队下发含附加段（入队期间队列项 prompt
  仍是用户原始块，反向断言）；
- 格式修复重跑的纠正提示不含附加段（同 job 续接，agent 此前已读过附件）；
- 无附件等价回归：本文件的无附件断言 + C6 用例（test_c6_bridge.py 的精确
  块断言）共同保证下发内容与旧版逐字节一致。
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from e2e.test_c6_bridge import read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import create_template, get_jobs, orch_config
from podium.conductor.contracts import STEP_CORRECTION_HINT
from podium.textutil import ATTACHMENT_HINT_HEADER, ATTACHMENT_HINT_LEAD

NOTES_URI = "file:///abs/path/to/notes.txt"
ORIGINAL_BLOCKS = [
    {"type": "resource_link", "uri": NOTES_URI},
    {"type": "text", "text": "读取附件并复述第一行"},
]
EXPECTED_HINT_BLOCK = {
    "type": "text",
    "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {NOTES_URI}",
}


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        return resp.status, await resp.json()


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(300):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.1)
    raise AssertionError("turn 未在期限内进入终态")


async def wait_for(check, timeout: float = 20.0):
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while True:
        result = await check()
        if result:
            return result
        if loop.time() > deadline:
            raise AssertionError("条件在期限内未满足")
        await asyncio.sleep(0.1)


async def find_turn_by_blocks(store, session_id: str, blocks: list[dict]) -> dict | None:
    """按用户原始块（JSON 归一后）找 turn 行（无则 None）。"""
    wanted = json.dumps(blocks, ensure_ascii=False)
    turns, _ = await store.list_turns(session_id, 50, 0)
    for row in turns:
        if row["prompt_json"] == wanted:
            return row
    return None


async def publish_blocks(pod, session_id: str, workdir: Path, body: dict) -> dict:
    status, resp = await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"workdir": str(workdir), **body},
    )
    assert status == 202, resp
    return resp


async def assert_history_keeps_original(pod, session_id: str, turn_id: str) -> None:
    """历史口径：turn 行 prompt_json 与 messages user 消息均为用户原始块。"""
    row = await pod.store.get_turn(turn_id)
    assert json.loads(row["prompt_json"]) == ORIGINAL_BLOCKS
    status, msgs = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
    )
    assert status == 200
    user_messages = [m for m in msgs["items"] if m["role"] == "user" and m["origin"] == "podium"]
    assert user_messages, "缺少 user 消息"
    assert user_messages[-1]["content"] == ORIGINAL_BLOCKS


# ---- 简单 turn（非桥接） ----


@pytest.mark.asyncio
async def test_simple_turn_with_attachment(podium_config, tmp_path) -> None:
    """简单 turn 带附件：下发 = 原始块 + 附加段（resource_link 原样保留）；
    job 行 = 下发全文；turn 行 / messages = 用户原始块。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["已读取附件"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "prompt": ORIGINAL_BLOCKS}
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # 下发：原始块原样保留 + 末尾追加附加段（独立文本块）
        dispatched = read_prompt(prompt_dir, "main")
        assert dispatched == [*ORIGINAL_BLOCKS, EXPECTED_HINT_BLOCK]
        # job 行 prompt_json = 下发全文
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        # turn 行与 messages 记用户原始块
        await assert_history_keeps_original(pod, session_id, turn_id)


@pytest.mark.asyncio
async def test_simple_turn_without_attachment_verbatim(podium_config, tmp_path) -> None:
    """无附件等价回归：下发块与旧版逐字节一致（无附加段）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["收到"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "纯文本输入"}
        )
        await wait_turn(pod.store, body["turn_id"])
        assert read_prompt(prompt_dir, "main") == [{"type": "text", "text": "纯文本输入"}]


# ---- 简单 turn（桥接） ----


@pytest.mark.asyncio
async def test_bridge_turn_with_attachment(podium_config, tmp_path) -> None:
    """single(A)→single(B) 桥接 + 附件：下发 = 桥接文本块 + 附加段（独立块，
    不并入桥接文本）；历史仍记用户原始块。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"texts": ["A 的工作结果"], "message_id_prefix": "msga-"},
                {"texts": ["B 已读附件"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        first = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "先行输入"}
        )
        await wait_turn(pod.store, first["turn_id"])
        body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": ORIGINAL_BLOCKS}
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        dispatched = read_prompt(prompt_dir, "main")
        # 桥接文本块在前，附加段是独立文本块（不并入桥接文本）
        assert len(dispatched) == 2
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        bridge_text = dispatched[0]["text"]
        assert bridge_text.startswith("# 用户输入\n读取附件并复述第一行")
        assert "# 上一轮任务的结果\nA 的工作结果" in bridge_text
        # 附加段未并入桥接文本
        assert ATTACHMENT_HINT_HEADER not in bridge_text
        # job 行 = 下发全文；历史 = 用户原始块
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- 编排 turn ----

ORCH_SIMPLE = {
    "name": "orch-att",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


@pytest.mark.asyncio
async def test_orchestrated_turn_with_attachment(podium_config, tmp_path) -> None:
    """编排 turn 带附件：下发 = 四段初始文本块 + 附加段；job 行 = 下发全文；
    turn 行 / messages = 用户原始块。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"a": [{"texts": ["编排完成"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_SIMPLE)
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {"conductor_template": "orch-att", "prompt": ORIGINAL_BLOCKS},
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        dispatched = read_prompt(prompt_dir, "a")
        # 初始块 = 单文本块（四段式）；附加段追加其后（独立文本块）
        assert len(dispatched) == 2
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        step_text = dispatched[0]["text"]
        # 用户输入段按块顺序渲染（resource_link 渲染为 file:// 路径行）
        assert step_text.startswith(
            "# 用户输入\nfile:///abs/path/to/notes.txt\n读取附件并复述第一行"
        )
        assert step_text.endswith("# 你要做的事情\n做 A")
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- 格式修复重跑：纠正提示不含附加段 ----

MARKER_TEMPLATE = {
    "name": "marker-fix",
    "entry": "a",
    "steps": {
        "a": {
            "provider": "fake",
            "config": "做 A",
            "output": {"type": "marker", "name": "verdict", "pattern": "通过|不通过"},
        }
    },
    "transitions": [
        {"from": "a", "when": {"output.verdict": "通过"}, "to": None},
        {"from": "a", "when": "otherwise", "to": "failed", "message": "校验未通过"},
    ],
}


@pytest.mark.asyncio
async def test_correction_rerun_prompt_without_attachment(podium_config, tmp_path) -> None:
    """编排 turn 带附件 + 首轮输出缺标记 → 同 job 纠正重跑：重跑收到的
    prompt 只有纠正提示（不含附加段——同槽位续接，agent 此前已读过附件）；
    job 行 prompt_json 仍是初始下发全文。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "a": [
                {"texts": ["第一次没有标记"]},
                {"texts": ["修复后的完整回复", "VERDICT: 通过"]},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, MARKER_TEMPLATE)
        session_id = await make_session(pod.store, default_provider="fake")
        body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {"conductor_template": "marker-fix", "prompt": ORIGINAL_BLOCKS},
        )
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # 落盘的最后一份 prompt = 重跑（第二次 spawn）收到的纠正提示：
        # 只有纠正提示一个文本块，不含附加段
        last_prompt = read_prompt(prompt_dir, "a")
        assert last_prompt == [{"type": "text", "text": STEP_CORRECTION_HINT}]
        assert ATTACHMENT_HINT_HEADER not in STEP_CORRECTION_HINT
        # job 行 prompt_json 仍是初始下发全文（附加段只随初始块列表下发，
        # 纠正提示只追加进 prompt_history_json）
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        dispatched = json.loads(job_row["prompt_json"])
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert jobs[0]["format_retry_count"] == 1
        await assert_history_keeps_original(pod, session_id, turn_id)


# ---- 排队出队路径 ----


@pytest.mark.asyncio
async def test_queue_dequeue_with_attachment(podium_config, tmp_path) -> None:
    """A（fake）运行中入队 B（fake2）带附件 → A 完成 → B 出队执行：
    下发含附加段（B 走桥接分支：桥接文本块 + 附加段）；入队期间队列项
    prompt 仍是用户原始块（无拼接内容，反向断言）。"""
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(
        prompt_dir,
        {
            "main": [
                {"sleep": 3, "texts": ["A 的工作结果"], "message_id_prefix": "msga-"},
                {"texts": ["B 已读附件"], "message_id_prefix": "msgb-"},
            ]
        },
    )
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        a = await publish_blocks(pod, session_id, tmp_path, {"provider": "fake", "text": "任务A"})
        assert a["status"] == "pending"
        b = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": ORIGINAL_BLOCKS}
        )
        assert b["status"] == "queued"
        # 反向断言：队列项 prompt = 用户原始块（无附加段）
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["items"][0]["prompt"] == ORIGINAL_BLOCKS
        # A 自然完成 → B 出队执行
        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"
        turn_b = await wait_for(lambda: find_turn_by_blocks(pod.store, session_id, ORIGINAL_BLOCKS))
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"
        # 出队下发含附加段：B 桥接（fake→fake2）= 桥接文本块 + 附加段
        dispatched = read_prompt(prompt_dir, "main")
        assert len(dispatched) == 2
        assert dispatched[1] == EXPECTED_HINT_BLOCK
        assert "# 上一轮任务的结果\nA 的工作结果" in dispatched[0]["text"]
        # job 行 = 下发全文；历史 = 用户原始块
        jobs = await get_jobs(pod, session_id, row_b["turn_id"])
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        await assert_history_keeps_original(pod, session_id, row_b["turn_id"])
