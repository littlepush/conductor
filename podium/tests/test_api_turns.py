"""turn 接口测试（设计文档 §8.3 / §10 S2）。

覆盖：追加（404 / 409 / 缺省回退 + 缺省值固定不刷新）、agent 透传（含与不含）、
turn 详情全字段、turn_id 归属校验、/api/turns* 不存在、会话 turn 列表倒序、
messages（user prompt 可见 + 跨 turn 排序）、取消矩阵（命令 / SIGTERM / 终态 409、
409 后可再追加）、tool_calls 的 ?include=raw 开关、events 翻页。
"""

import asyncio
import json
import os
from dataclasses import replace

import aiohttp
import pytest

from conftest import find_turn_by_prompt, make_session, running_podium, wait_turn_terminal

FAKE_BATON = __import__("pathlib").Path(__file__).parent / "fake_baton.py"
WORKDIR = os.getcwd()


def fake_config(podium_config):
    return replace(podium_config, baton_exec=str(FAKE_BATON))


def observe_path(pod, name: str):
    return pod.config.home / f"observe-{name}.json"


async def create_session_http(pod, **body_overrides) -> dict:
    """经 HTTP 创建会话，返回响应体（202）。"""
    body = {"provider": "opencode", "workdir": WORKDIR, "text": "第一个任务"}
    body.update(body_overrides)
    async with (
        aiohttp.ClientSession() as session,
        session.post(f"{pod.base_url}/api/sessions", json=body) as resp,
    ):
        assert resp.status == 202
        return await resp.json()


# ---- 追加：404 / 忙时入队（§4.9 破坏性变更：原 409 改 202 queued） ----


@pytest.mark.asyncio
async def test_append_turn_404_and_queued(podium_config) -> None:
    """追加：查无会话 404；忙时 202 queued 形态（不再 409）；当前任务完成后
    排队任务自动接续执行；空闲追加回归 202 pending 形态。"""
    async with running_podium(fake_config(podium_config)) as pod:
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/cs_ghost/turns", json={"text": "hi"}
            ) as resp,
        ):
            assert resp.status == 404
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        os.environ["FAKE_SLEEP"] = "2"
        try:
            ctx = await pod.turn_manager.publish_turn(
                session_id=session_id,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "占位"}],
            )
            # 忙时追加：202 queued 形态（202 + queue_id，无 turn_id）
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "第二个"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
                assert body["status"] == "queued"
                assert body["queue_id"].startswith("qu_")
                assert await pod.store.count_queued_tasks(session_id) == 1
            assert ctx.task is not None
            await asyncio.wait_for(ctx.task, timeout=15)
            # 原 turn 完成后排队任务自动接续执行（终态钩子排空）
            queued_turn = await find_turn_by_prompt(pod.store, session_id, "第二个")
            assert queued_turn is not None
            row = await wait_turn_terminal(pod.store, queued_turn["turn_id"])
            # 受控 baton 无 WS 握手直接退出（exit 0 无 turn_finished），对账
            # 可能落 incomplete——两种终态都算接续成功，时序不稳定非本用例关注点
            assert row["status"] in ("completed", "incomplete")
            assert await pod.store.count_queued_tasks(session_id) == 0
            # 空闲追加：回归 pending 形态（新 turn，与最初占位 turn 不同）
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "第三个"},
                ) as resp,
            ):
                assert resp.status == 202
                body = await resp.json()
                assert body["status"] == "pending"
                assert body["turn_id"].startswith("tn_")
                assert body["turn_id"] != ctx.turn_id
        finally:
            os.environ.pop("FAKE_SLEEP", None)


@pytest.mark.asyncio
async def test_append_default_fallback_fixed_not_refreshed(podium_config) -> None:
    """缺省回退 + 缺省值固定不刷新（D6 回归）：
    首 turn opencode → 第二 turn 显式 claude → 第三 turn 省略 → 仍为 opencode。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod, provider="opencode")
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        # 第二 turn 显式换 provider
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"provider": "claude", "text": "第二个"},
            ) as resp,
        ):
            assert resp.status == 202
            second_turn = (await resp.json())["turn_id"]
        await wait_turn_terminal(pod.store, second_turn)
        first_row = await pod.store.get_turn(created["turn_id"])
        second_row = await pod.store.get_turn(second_turn)
        # 第三 turn 省略 provider → 回退会话缺省值（仍为 opencode，不被 claude 刷新）
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns", json={"text": "第三个"}
            ) as resp,
        ):
            assert resp.status == 202
            third_turn = (await resp.json())["turn_id"]
        third = await pod.store.get_turn(third_turn)
        assert [r["provider"] for r in (first_row, second_row)] == ["opencode", "claude"]
        assert third["provider"] == "opencode"
        # 会话缺省值固定：session 行未被第二 turn 刷新
        session_row = await pod.store.get_session(session_id)
        assert session_row["default_provider"] == "opencode"


@pytest.mark.asyncio
async def test_append_validation(podium_config) -> None:
    """追加校验：workdir 不存在 400；text 与 prompt 同给 400。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id = created["session_id"]
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"workdir": "/nonexistent-dir-xyz", "text": "hi"},
            ) as resp:
                assert resp.status == 400
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "hi", "prompt": [{"type": "text", "text": "hi"}]},
            ) as resp:
                assert resp.status == 400


# ---- agent 透传（决策 11 的 HTTP 层体现） ----


@pytest.mark.asyncio
async def test_agent_passthrough_via_http(podium_config) -> None:
    """带 agent 的创建 / 追加 → spawn argv 含 --agent 且 turns.agent 落库；
    不带 → argv 无该参数、turns.agent 为 NULL。"""
    async with running_podium(fake_config(podium_config)) as pod:
        observe = observe_path(pod, "create")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe)
        try:
            created = await create_session_http(pod, agent="plan")
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        row = await pod.store.get_turn(created["turn_id"])
        assert row["agent"] == "plan"
        assert observe.exists()
        argv = json.loads(observe.read_text(encoding="utf-8"))["argv"]
        assert argv[argv.index("--agent") + 1] == "plan"

        # 不带 agent 的追加
        observe2 = observe_path(pod, "append")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe2)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "第二个"},
                ) as resp,
            ):
                assert resp.status == 202
                second = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, second)
        row2 = await pod.store.get_turn(second)
        assert row2["agent"] is None
        assert observe2.exists()
        argv2 = json.loads(observe2.read_text(encoding="utf-8"))["argv"]
        assert "--agent" not in argv2


# ---- 详情 / 归属校验 / 列表 / /api/turns 不存在 ----


@pytest.mark.asyncio
async def test_thought_level_passthrough_via_http(podium_config) -> None:
    """thought_level（设计 D5/D7）：创建/追加 → spawn argv 含等号形式参数且落库回显；
    不带 → argv 无该参数、turns.thought_level 为 NULL。"""
    async with running_podium(fake_config(podium_config)) as pod:
        observe = observe_path(pod, "tl-create")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe)
        try:
            created = await create_session_http(pod, thought_level="high")
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        session_id = created["session_id"]
        await wait_turn_terminal(pod.store, created["turn_id"])
        row = await pod.store.get_turn(created["turn_id"])
        assert row["thought_level"] == "high"
        observation = json.loads(observe.read_text(encoding="utf-8"))
        argv = observation["argv"]
        # 等号形式（硬指标，设计 D5）
        assert "--thought-level=high" in argv
        # fake_baton 侧按等号语义解析正确
        assert observation["thought_level"] == "high"

        # 追加带值 → 详情回显；不带 → argv 无参数、列为 NULL
        observe2 = observe_path(pod, "tl-append")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe2)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "第二个", "thought_level": "low"},
                ) as resp,
            ):
                assert resp.status == 202
                second = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, second)
        row2 = await pod.store.get_turn(second)
        assert row2["thought_level"] == "low"
        observation2 = json.loads(observe2.read_text(encoding="utf-8"))
        assert "--thought-level=low" in observation2["argv"]

        observe3 = observe_path(pod, "tl-omit")
        os.environ["FAKE_OBSERVE_FILE"] = str(observe3)
        try:
            async with (
                aiohttp.ClientSession() as session,
                session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns",
                    json={"text": "第三个"},
                ) as resp,
            ):
                assert resp.status == 202
                third = (await resp.json())["turn_id"]
        finally:
            os.environ.pop("FAKE_OBSERVE_FILE", None)
        await wait_turn_terminal(pod.store, third)
        row3 = await pod.store.get_turn(third)
        assert row3["thought_level"] is None
        observation3 = json.loads(observe3.read_text(encoding="utf-8"))
        assert not any(a.startswith("--thought-level=") for a in observation3["argv"])


@pytest.mark.asyncio
async def test_turn_detail_and_ownership(podium_config) -> None:
    """turn 详情返回全部业务字段；tid 不属于该会话 → 404；会话不存在 → 404。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        other_session = await make_session(pod.store)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                for key in (
                    "turn_id",
                    "session_id",
                    "provider",
                    "agent",
                    "workdir",
                    "status",
                    "stop_reason",
                    "exit_code",
                    "baton_instance",
                    "agent_session_id",
                    "error_code",
                    "error_message",
                    "created_at",
                    "started_at",
                    "finished_at",
                    "duration_ms",
                    "usage",
                    "prompt_summary",
                ):
                    assert key in detail, f"缺字段：{key}"
                assert detail["turn_id"] == turn_id
            # tid 属于其他会话 → 404
            async with session.get(
                f"{pod.base_url}/api/sessions/{other_session}/turns/{turn_id}"
            ) as resp:
                assert resp.status == 404
            # 会话不存在 → 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}") as resp:
                assert resp.status == 404


@pytest.mark.asyncio
async def test_api_turns_path_does_not_exist(podium_config) -> None:
    """/api/turns 路径不存在（评审决策 8）：任意 /api/turns* → 404。"""
    async with (
        running_podium(fake_config(podium_config)) as pod,
        aiohttp.ClientSession() as session,
    ):
        for method, path in (
            ("GET", "/api/turns"),
            ("POST", "/api/turns"),
            ("GET", "/api/turns/tn_x"),
            ("GET", "/api/turns?session_id=cs_x"),
        ):
            async with session.request(
                method, f"{pod.base_url}{path}", json={"text": "hi"}
            ) as resp:
                assert resp.status == 404, f"{method} {path}"
                body = await resp.json()
                assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_session_turns_list_ordered_desc(podium_config) -> None:
    """会话 turn 列表：只返回该会话的 turn、按创建时间倒序；查无会话 → 404。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, first_turn = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        async with aiohttp.ClientSession() as session:
            async with session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns", json={"text": "第二个"}
            ) as resp:
                assert resp.status == 202
                second_turn = (await resp.json())["turn_id"]
            # 其他会话的 turn 不应混入
            other = await make_session(pod.store)
            await pod.turn_manager.open_turn(
                session_id=other,
                provider="fake",
                workdir=WORKDIR,
                prompt_blocks=[{"type": "text", "text": "别的会话"}],
            )
            async with session.get(f"{pod.base_url}/api/sessions/{session_id}/turns") as resp:
                assert resp.status == 200
                body = await resp.json()
                ids = [item["turn_id"] for item in body["items"]]
                assert body["total"] == 2
                assert ids == [second_turn, first_turn]  # 倒序
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/turns") as resp:
                assert resp.status == 404


# ---- messages（user prompt 可见 / 跨 turn 排序） ----


@pytest.mark.asyncio
async def test_turn_and_session_messages(podium_config) -> None:
    """turn 历史：首位是 user prompt（origin=podium）；会话历史跨 turn 按 id 排序。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod, text="第一个问题")
        session_id, first_turn = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, first_turn)
        # 附一条 assistant 消息（模拟聚合结果，S3 前直接落库）
        await pod.store.insert_message(
            turn_id=first_turn,
            session_id=session_id,
            message_id="m1",
            role="assistant",
            origin="agent",
            content_blocks=[{"type": "text", "text": "第一个回答"}],
            content_text="第一个回答",
            started_at="2026-10-16T00:00:01.000Z",
        )
        # 第二个 turn 的 user prompt
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns",
                json={"text": "第二个问题"},
            ) as resp,
        ):
            assert resp.status == 202
            second_turn = (await resp.json())["turn_id"]

        async with aiohttp.ClientSession() as session:
            # turn 历史：user prompt 在首位，assistant 在后
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{first_turn}/messages"
            ) as resp:
                assert resp.status == 200
                items = (await resp.json())["items"]
                assert [m["role"] for m in items] == ["user", "assistant"]
                assert items[0]["origin"] == "podium"
                assert items[0]["text"] == "第一个问题"
                assert items[0]["content"] == [{"type": "text", "text": "第一个问题"}]
                assert items[0]["synthetic_message_id"] is False
            # 会话全量历史：跨 turn 按消息 id 排序（user1, assistant1, user2）
            async with session.get(f"{pod.base_url}/api/sessions/{session_id}/messages") as resp:
                assert resp.status == 200
                items = (await resp.json())["items"]
                assert [m["text"] for m in items] == [
                    "第一个问题",
                    "第一个回答",
                    "第二个问题",
                ]
                assert items[-1]["turn_id"] == second_turn
            # 查无会话 → 404
            async with session.get(f"{pod.base_url}/api/sessions/cs_ghost/messages") as resp:
                assert resp.status == 404
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{first_turn}/messages"
            ) as resp:
                assert resp.status == 404


# ---- 取消矩阵（命令 / SIGTERM / 终态 409） ----


@pytest.mark.asyncio
async def test_cancel_via_command_with_active_connection(podium_config) -> None:
    """取消：有活动 baton 连接 → 走 cancel_turn 命令（202 cancel_via=command）。"""
    async with running_podium(fake_config(podium_config)) as pod:
        session_id = await make_session(pod.store, default_workdir=WORKDIR)
        # 直接 open_turn（不 spawn）：专注验证「有连接 → 命令」这一段
        ctx = await pod.turn_manager.open_turn(
            session_id=session_id,
            provider="fake",
            workdir=WORKDIR,
            prompt_blocks=[{"type": "text", "text": "hi"}],
        )
        turn_id = ctx.turn_id

        class _FakeConn:
            sent: list = []

            async def send_json(self, frame: dict) -> None:
                _FakeConn.sent.append(frame)

        pod.turn_manager.attach_connection(ctx, _FakeConn())
        async with (
            aiohttp.ClientSession() as session,
            session.post(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
            ) as resp,
        ):
            assert resp.status == 202
            body = await resp.json()
            assert body["cancel_via"] == "command"
            assert body["turn_id"] == turn_id
        assert _FakeConn.sent[0]["cmd"] == "cancel_turn"
        assert _FakeConn.sent[0]["session_id"] == session_id


@pytest.mark.asyncio
async def test_cancel_via_sigterm_without_connection(podium_config) -> None:
    """取消：无活动连接 → SIGTERM 兜底 → turn 终态 cancelled；终态后再取消 → 409。"""
    os.environ["FAKE_SLEEP"] = "30"
    try:
        async with running_podium(fake_config(podium_config)) as pod:
            created = await create_session_http(pod)
            session_id, turn_id = created["session_id"], created["turn_id"]
            row = await pod.store.get_turn(turn_id)
            assert row["status"] == "running"
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
                ) as resp:
                    assert resp.status == 202
                    assert (await resp.json())["cancel_via"] == "sigterm"
                # 等待对账完成：baton 收到 SIGTERM 优雅收尾 → exit 0 + 无 turn_finished
                # → incomplete？——fake 脚本被 SIGTERM 杀死 → 退出码 -15 → incomplete
                deadline = asyncio.get_running_loop().time() + 15
                status = None
                while asyncio.get_running_loop().time() < deadline:
                    row = await pod.store.get_turn(turn_id)
                    if row["status"] not in ("pending", "running"):
                        status = row["status"]
                        break
                    await asyncio.sleep(0.05)
                assert status in ("cancelled", "incomplete")
                # 终态后再取消 → 409 turn_not_cancellable
                async with session.post(
                    f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
                ) as resp:
                    assert resp.status == 409
                    assert (await resp.json())["error"]["code"] == "turn_not_cancellable"
    finally:
        os.environ.pop("FAKE_SLEEP", None)


# ---- tool_calls 的 ?include=raw 开关 / events 翻页 ----


@pytest.mark.asyncio
async def test_tool_calls_include_raw_switch(podium_config) -> None:
    """tool_calls：默认不含 raw；?include=raw 才含。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        await pod.store._conn.execute(  # noqa: SLF001 - 测试直接造工具调用行
            "INSERT INTO tool_calls(turn_id, tool_call_id, session_id, name, status,"
            " raw_json) VALUES (?, ?, ?, ?, ?, ?)",
            (
                turn_id,
                "t1",
                session_id,
                "Read",
                "completed",
                json.dumps({"rawInput": {"file_path": "x"}}),
            ),
        )
        await pod.store._conn.commit()
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/tool_calls"
            ) as resp:
                assert resp.status == 200
                item = (await resp.json())["items"][0]
                assert "raw" not in item
                assert item["name"] == "Read"
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/tool_calls?include=raw"
            ) as resp:
                item = (await resp.json())["items"][0]
                assert item["raw"] == {"rawInput": {"file_path": "x"}}
            # 归属校验
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}/tool_calls"
            ) as resp:
                assert resp.status == 404


# ---- job 详情的 ?include=prompt_history 开关（W10 / G10） ----


@pytest.mark.asyncio
async def test_job_include_prompt_history_switch(podium_config) -> None:
    """job 详情：默认不含 prompt_history；?include=prompt_history 才附加。

    库里 prompt_history_json 为 NULL（从未纠正）时含参返回 []；
    有纠正记录时按序返回字符串数组。列表接口与缺省形态不受参数影响。
    """
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        await wait_turn_terminal(pod.store, turn_id)
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
            ) as resp:
                assert resp.status == 200
                job_id = (await resp.json())["items"][0]["job_id"]

            # 缺省：详情不含 prompt_history；列表条目同样不含
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert "prompt_history" not in detail
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
            ) as resp:
                item = (await resp.json())["items"][0]
                assert "prompt_history" not in item

            # 从未纠正（NULL）+ include → []
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
                "?include=prompt_history"
            ) as resp:
                assert resp.status == 200
                detail = await resp.json()
                assert detail["prompt_history"] == []

            # 模拟两次格式修复重跑的纠正提示（与 engine._append_prompt_history 同口径）
            await pod.store.update_job(
                job_id,
                prompt_history_json=json.dumps(["第一次纠正提示", "第二次纠正提示"]),
            )
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
                "?include=prompt_history"
            ) as resp:
                detail = await resp.json()
                assert detail["prompt_history"] == ["第一次纠正提示", "第二次纠正提示"]
            # 无参依旧不含（写库后回归）
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
            ) as resp:
                detail = await resp.json()
                assert "prompt_history" not in detail


@pytest.mark.asyncio
async def test_events_paging_after_seq(podium_config) -> None:
    """events：?after_seq= 顺序翻页；归属校验 404。"""
    async with running_podium(fake_config(podium_config)) as pod:
        created = await create_session_http(pod)
        session_id, turn_id = created["session_id"], created["turn_id"]
        for i in range(3):
            await pod.store.insert_event(
                event_id=f"ev_{i}",
                turn_id=turn_id,
                session_id=session_id,
                event="notice",
                ts="2026-10-16T00:00:00.000Z",
                payload={"n": i},
            )
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events?limit=2"
            ) as resp:
                body = await resp.json()
                assert [item["payload"]["n"] for item in body["items"]] == [0, 1]
            async with session.get(
                f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/events"
                "?after_seq=1&limit=10"
            ) as resp:
                body = await resp.json()
                assert [item["payload"]["n"] for item in body["items"]] == [1, 2]
                assert body["items"][0]["seq"] > 1
            async with session.get(
                f"{pod.base_url}/api/sessions/cs_ghost/turns/{turn_id}/events"
            ) as resp:
                assert resp.status == 404
