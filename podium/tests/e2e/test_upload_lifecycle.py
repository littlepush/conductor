"""W11 e2e：附件上传 → 发布时归属重写 → 暂存 / 会话目录生命周期。

断言口径与 W3 一致（test_attachment_hint.py）：下发 prompt 经 fake baton 写入文件
逐字断言；job 行 prompt_json 经 store 直查；turn 行 prompt_json 与 messages
经 store / 历史 API 断言（W11 唯一例外：三处一致使用重写后的 uri）。

覆盖（计划 §9 T12）：
- 简单 turn：上传（多文件）→ 发布引用暂存 uri → 文件移入
  uploads/sessions/<sid>/、暂存条目清空移除；turn 行 / messages / 下发块
  三处一致重写；W3 附加段引用最终路径（重写先于拼接的顺序断言）；
- 编排 turn：同一发布内核的归属重写（step 下发与历史三处一致）；
- 引用缺失暂存文件 → 400 bad_request（消息指名文件，不写入任何行）；
- 排队出队路径对称用例：入队时 prompt 引用暂存附件（队列项保持原始
  uri）→ 出队发布时归属重写同样生效（附加段引用最终路径）。
"""

from __future__ import annotations

import json
from pathlib import Path

import aiohttp
import pytest

from conftest import make_session, running_podium
from e2e.test_attachment_hint import http_json, wait_for, wait_turn
from e2e.test_c6_bridge import read_prompt, write_scripts_local
from e2e.test_orchestration_e2e import create_template, get_jobs, orch_config
from podium.textutil import ATTACHMENT_HINT_HEADER, ATTACHMENT_HINT_LEAD
from podium.uploads import UploadStore

ORCH_UPLOAD = {
    "name": "orch-upload",
    "entry": "a",
    "steps": {"a": {"provider": "fake", "config": "做 A"}},
    "transitions": [{"from": "a", "when": {"status": "completed"}, "to": None}],
}


def uploads_store(config) -> UploadStore:
    return UploadStore(Path(config.home) / "uploads")


async def upload_files(pod, fields: list[tuple[str, bytes, str]]) -> dict:
    """POST /api/uploads（multipart）→ 201 响应体。"""
    data = aiohttp.FormData()
    for name, content, filename in fields:
        data.add_field(name, content, filename=filename)
    status, body = await http_json("POST", f"{pod.base_url}/api/uploads", data=data)
    assert status == 201, body
    return body


async def publish_blocks(pod, session_id: str, workdir: Path, body: dict) -> tuple[int, dict]:
    return await http_json(
        "POST",
        f"{pod.base_url}/api/sessions/{session_id}/turns",
        json={"workdir": str(workdir), **body},
    )


async def get_user_message(pod, session_id: str, turn_id: str) -> dict:
    """该 turn 的最后一条 origin=podium 的 user 消息（历史 API）。"""
    status, msgs = await http_json(
        "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/messages"
    )
    assert status == 200
    users = [m for m in msgs["items"] if m["role"] == "user" and m["origin"] == "podium"]
    assert users, "缺少 user 消息"
    return users[-1]


async def find_turn_by_blocks_async(store, session_id: str, blocks: list[dict]):
    """按 prompt 块（JSON 归一后）找 turn 行（无则 None）。"""
    wanted = json.dumps(blocks, ensure_ascii=False)
    rows, _ = await store.list_turns(session_id, 50, 0)
    for row in rows:
        if row["prompt_json"] == wanted:
            return row
    return None


# ---- 简单 turn：上传 → 发布 → 归属重写 + 三处一致 + 拼接段引用最终路径 ----


@pytest.mark.asyncio
async def test_simple_turn_upload_claims_and_rewrites(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["已读取附件"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        # 一次上传两个文件（同请求一个暂存条目）
        uploaded = await upload_files(
            pod,
            [("f1", "附件一".encode(), "notes.txt"), ("f2", b"PDF", "spec.pdf")],
        )
        notes_uri, spec_uri = (item["uri"] for item in uploaded["items"])
        staging_entry = Path(notes_uri.removeprefix("file://")).parent
        blocks = [
            {"type": "resource_link", "uri": notes_uri},
            {"type": "resource_link", "uri": spec_uri},
            {"type": "text", "text": "读取附件"},
        ]
        status, body = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "prompt": blocks}
        )
        assert status == 202, body
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"

        # 归属：文件移入会话目录，暂存条目清空移除
        store = uploads_store(podium_config)
        session_dir = store.sessions_dir / session_id
        final_notes = (session_dir / "notes.txt").resolve().as_uri()
        final_spec = (session_dir / "spec.pdf").resolve().as_uri()
        assert (session_dir / "notes.txt").read_bytes() == "附件一".encode()
        assert (session_dir / "spec.pdf").read_bytes() == b"PDF"
        assert not staging_entry.exists()

        # 三处一致：turn 行 / messages 使用重写后的 uri（W11 唯一例外）
        rewritten = [
            {"type": "resource_link", "uri": final_notes},
            {"type": "resource_link", "uri": final_spec},
            {"type": "text", "text": "读取附件"},
        ]
        row = await pod.store.get_turn(turn_id)
        assert json.loads(row["prompt_json"]) == rewritten
        message = await get_user_message(pod, session_id, turn_id)
        assert message["content"] == rewritten

        # 下发块 = 重写后的块 + 附加段；附加段引用最终路径（重写先于 W3 拼接）
        hint = {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}"
            f"\n- {final_notes}\n- {final_spec}",
        }
        dispatched = read_prompt(prompt_dir, "main")
        assert dispatched == [*rewritten, hint]
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched


# ---- 编排 turn：同一归属重写内核 ----


@pytest.mark.asyncio
async def test_orchestrated_turn_upload_claims(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"a": [{"texts": ["编排完成"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        await create_template(pod, ORCH_UPLOAD)
        session_id = await make_session(pod.store, default_provider="fake")
        uploaded = await upload_files(pod, [("f", "编排附件".encode(), "orch.txt")])
        staging_uri = uploaded["items"][0]["uri"]
        blocks = [
            {"type": "resource_link", "uri": staging_uri},
            {"type": "text", "text": "按模板推进"},
        ]
        status, body = await publish_blocks(
            pod, session_id, tmp_path, {"conductor_template": "orch-upload", "prompt": blocks}
        )
        assert status == 202, body
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"

        store = uploads_store(podium_config)
        final_uri = (store.sessions_dir / session_id / "orch.txt").resolve().as_uri()
        assert (store.sessions_dir / session_id / "orch.txt").read_bytes() == "编排附件".encode()
        # 三处一致
        rewritten = [
            {"type": "resource_link", "uri": final_uri},
            {"type": "text", "text": "按模板推进"},
        ]
        row = await pod.store.get_turn(turn_id)
        assert json.loads(row["prompt_json"]) == rewritten
        message = await get_user_message(pod, session_id, turn_id)
        assert message["content"] == rewritten
        # step 下发 = 四段初始文本块 + 附加段（引用最终路径）；用户输入段按
        # 重写后的 uri 渲染
        dispatched = read_prompt(prompt_dir, "a")
        assert len(dispatched) == 2
        assert dispatched[0]["text"].startswith(f"# 用户输入\n{final_uri}\n按模板推进")
        assert dispatched[1] == {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {final_uri}",
        }
        jobs = await get_jobs(pod, session_id, turn_id)
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched


# ---- 引用缺失暂存文件 → 400 ----


@pytest.mark.asyncio
async def test_publish_missing_staging_file_400(podium_config, tmp_path) -> None:
    prompt_dir = tmp_path / "prompts"
    podium_config = orch_config(podium_config)
    write_scripts_local(prompt_dir, {"main": [{"texts": ["不会被读到"]}]})
    async with running_podium(
        podium_config,
        spawn_env={"ORCH_SCRIPT_DIR": str(prompt_dir), "ORCH_PROMPT_DIR": str(prompt_dir)},
    ) as pod:
        session_id = await make_session(pod.store, default_provider="fake")
        uploaded = await upload_files(pod, [("f", "内容".encode(), "ghost.txt")])
        staging_path = Path(uploaded["items"][0]["uri"].removeprefix("file://"))
        # 模拟超时清理 / 被其他会话取走：暂存文件消失
        staging_path.unlink()
        status, body = await publish_blocks(
            pod,
            session_id,
            tmp_path,
            {
                "provider": "fake",
                "prompt": [
                    {"type": "resource_link", "uri": uploaded["items"][0]["uri"]},
                    {"type": "text", "text": "读取附件"},
                ],
            },
        )
        assert status == 400
        assert body["error"]["code"] == "bad_request"
        assert "ghost.txt" in body["error"]["message"]
        # 不写入任何行：无 turn、无消息
        turns, _ = await pod.store.list_turns(session_id, 50, 0)
        assert turns == []


# ---- 排队出队路径的对称用例 ----


@pytest.mark.asyncio
async def test_queue_dequeue_claims_staging_attachment(podium_config, tmp_path) -> None:
    """A（fake）运行中入队 B（fake2），B 的 prompt 引用暂存附件：
    入队期间队列项保持原始 uri；A 完成 → B 出队发布，归属重写同样生效
    （附加段引用最终路径，turn 行 / messages / 下发块三处一致）。"""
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
        status, a = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake", "text": "任务A"}
        )
        assert status == 202 and a["status"] == "pending"

        uploaded = await upload_files(pod, [("f", "排队附件".encode(), "queued.txt")])
        staging_uri = uploaded["items"][0]["uri"]
        blocks_b = [
            {"type": "resource_link", "uri": staging_uri},
            {"type": "text", "text": "任务B"},
        ]
        status, b = await publish_blocks(
            pod, session_id, tmp_path, {"provider": "fake2", "prompt": blocks_b}
        )
        assert status == 202 and b["status"] == "queued"
        # 反向断言：入队期间队列项保持用户原始块（含暂存 uri，未重写未拼接）
        status, listing = await http_json("GET", f"{pod.base_url}/api/sessions/{session_id}/queue")
        assert status == 200
        assert listing["items"][0]["prompt"] == blocks_b

        row_a = await wait_turn(pod.store, a["turn_id"])
        assert row_a["status"] == "completed"

        store = uploads_store(podium_config)
        final_uri = (store.sessions_dir / session_id / "queued.txt").resolve().as_uri()
        rewritten_b = [
            {"type": "resource_link", "uri": final_uri},
            {"type": "text", "text": "任务B"},
        ]
        turn_b = await wait_for(
            lambda: find_turn_by_blocks_async(pod.store, session_id, rewritten_b)
        )
        row_b = await wait_turn(pod.store, turn_b["turn_id"])
        assert row_b["status"] == "completed"

        # 出队发布：归属重写生效（文件已移入会话目录）
        assert (store.sessions_dir / session_id / "queued.txt").read_bytes() == "排队附件".encode()
        assert not Path(staging_uri.removeprefix("file://")).exists()
        # 下发：B 桥接（fake→fake2）= 桥接文本块 + 附加段（引用最终路径）
        dispatched = read_prompt(prompt_dir, "main")
        assert len(dispatched) == 2
        assert dispatched[0]["text"].startswith("# 用户输入\n任务B")
        assert "# 上一轮任务的结果\nA 的工作结果" in dispatched[0]["text"]
        assert dispatched[1] == {
            "type": "text",
            "text": f"{ATTACHMENT_HINT_HEADER}\n{ATTACHMENT_HINT_LEAD}\n- {final_uri}",
        }
        # 三处一致
        jobs = await get_jobs(pod, session_id, turn_b["turn_id"])
        job_row = await pod.store.get_job(jobs[0]["job_id"])
        assert json.loads(job_row["prompt_json"]) == dispatched
        row = await pod.store.get_turn(turn_b["turn_id"])
        assert json.loads(row["prompt_json"]) == rewritten_b
        message = await get_user_message(pod, session_id, turn_b["turn_id"])
        assert message["content"] == rewritten_b
