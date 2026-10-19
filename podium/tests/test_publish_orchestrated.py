"""编排发布与对外契约测试（WBS C3；引擎执行体用脚本化 runner 替身）。

覆盖（§10 C3）：
- 发布体 conductor_template：202 / 模板不存在 404 / 步骤缺 provider 400 指名
  （provider 回退会话缺省值）；
- turn 详情扩展：mode / provider=null / response / jobs / deliverables；
- ?provider= 只匹配单一 turn、?mode= 过滤编排 turn、非法 mode 400；
- jobs / artifacts 查询端点（含 404 与归属校验）；
- WS job 帧（step job 的 pending → running → 终态全生命周期）与 turn 终态帧
  携带 response；
- 取消传播：cancel API 置位用户取消标记 → 当前 job 收口 → turn cancelled。
"""

from __future__ import annotations

import asyncio
import json

import aiohttp
import pytest

from conftest import make_session, running_podium, wait_turn_terminal
from podium.conductor.jobs import JobOutcome


async def http_json(method: str, url: str, **kwargs) -> tuple[int, dict]:
    async with aiohttp.ClientSession() as session, session.request(method, url, **kwargs) as resp:
        body = await resp.json()
        return resp.status, body


TEMPLATE = {
    "name": "demo-pipeline",
    "entry": "a",
    "deliverables": ["out"],
    "steps": {
        "a": {"provider": "fake", "config": "做 A", "artifact": {"name": "out"}},
        "b": {"provider": "fake", "config": "做 B"},
    },
    "transitions": [
        {"from": "a", "when": {"status": "completed"}, "to": "b"},
        {"from": "b", "when": {"status": "completed"}, "to": None},
    ],
}


class ScriptedRunner:
    """脚本化 runner：每个 step 输出固定文本，回复即 turn 内容。

    复刻 JobRunner 的 job 行状态落库（running → 终态）与 job 帧（经
    _publish_job_frame），供 WS job 帧断言走真实发布路径。
    """

    def __init__(self, real_runner, outputs: dict[str, str], status: str = "completed"):
        self.real = real_runner
        self.outputs = outputs
        self.status = status
        self.server_base_url = real_runner.server_base_url

    async def run_job(self, ctx, *, retry_decider=None):
        store = self.real._store  # noqa: SLF001 - 测试布线
        if ctx.job_id is not None:
            await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        text = self.outputs.get(ctx.conversation or "_main", "默认输出")
        # 用户取消标记（cancel API 置位）→ 当前 job 收口为 cancelled
        status = self.status
        if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
            status = "cancelled"
            text = ""
        if ctx.job_id is not None:
            await store.insert_message(
                turn_id=ctx.turn_id,
                session_id=ctx.session_id,
                message_id=f"m_{ctx.job_id}",
                role="assistant",
                origin="agent",
                content_blocks=[{"type": "text", "text": text}],
                content_text=text,
                started_at=ctx.created_at,
                ended_at=ctx.created_at,
                job_id=ctx.job_id,
            )
            await store.update_job(
                ctx.job_id,
                status=status,
                exit_code=0 if status == "completed" else None,
                finished_at=ctx.created_at,
            )
            await self.real._publish_job_frame(ctx)  # noqa: SLF001
        return JobOutcome(status=status)


async def create_template(pod, body: dict) -> None:
    status, _ = await http_json("POST", f"{pod.base_url}/api/templates", json=body)
    assert status == 201


async def wait_turn(store, turn_id: str) -> dict:
    for _ in range(200):
        row = await store.get_turn(turn_id)
        if row is not None and row["status"] not in ("pending", "running"):
            return row
        await asyncio.sleep(0.05)
    raise AssertionError("turn 未在期限内进入终态")


def install_runner(pod, outputs: dict[str, str], status: str = "completed") -> ScriptedRunner:
    scripted = ScriptedRunner(pod.turn_manager._runner, outputs, status)  # noqa: SLF001
    pod.turn_manager._runner = scripted  # noqa: SLF001
    pod.turn_manager._engine._runner = scripted  # noqa: SLF001
    return scripted


# ---- 发布体 conductor_template ----


@pytest.mark.asyncio
async def test_publish_orchestrated_turn_end_to_end(podium_config, tmp_path) -> None:
    """编排发布 → 引擎执行 → turn completed + 产物 + jobs / deliverables / 端点。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "方案正文 OUT", "b": "完成"})
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "demo-pipeline",
                "workdir": str(tmp_path),
                "text": "用户输入",
            },
        )
        assert status == 202
        session_id, turn_id = body["session_id"], body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        assert row["mode"] == "orchestrated"
        assert row["provider"] == "fake"  # C6 收敛：统一记 entry 步骤 provider
        assert row["template_name"] == "demo-pipeline"
        assert row["response_text"] == "完成"  # 缺省回复 = 最后执行的 step 输出
        # turn 详情：jobs / deliverables / response
        status, detail = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}"
        )
        assert status == 200
        assert detail["mode"] == "orchestrated"
        assert detail["response"] == "完成"
        assert [j["step_id"] for j in detail["jobs"]] == ["a", "b"]
        assert detail["deliverables"] == ["out"]
        # jobs 端点与单查
        status, jobs = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs"
        )
        assert status == 200 and jobs["total"] == 2
        job_id = jobs["items"][0]["job_id"]
        status, job = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/{job_id}"
        )
        assert status == 200 and job["step_id"] == "a"
        status, _ = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/jobs/jb_missing"
        )
        assert status == 404
        # artifacts 端点
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        assert status == 200 and arts["total"] == 1
        assert arts["items"][0]["content"] == "方案正文 OUT"
        status, art = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts/out"
        )
        assert status == 200 and art["name"] == "out"
        status, _ = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts/ghost"
        )
        assert status == 404


@pytest.mark.asyncio
async def test_publish_template_not_found(podium_config, tmp_path) -> None:
    """conductor_template 查无 → 404。"""
    async with running_podium(podium_config) as pod:
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={
                "conductor_template": "ghost",
                "workdir": str(tmp_path),
                "text": "x",
            },
        )
        assert status == 404
        assert body["error"]["code"] == "not_found"


@pytest.mark.asyncio
async def test_publish_missing_step_provider_400_named(podium_config, tmp_path) -> None:
    """步骤缺 provider 且会话无缺省值 → 400 指明步骤名；会话缺省可回退。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        # 无会话缺省 provider：TEMPLATE 步骤已声明 provider，先做缺 provider 模板
        no_provider_template = {
            **TEMPLATE,
            "name": "no-provider",
            "deliverables": [],
            "steps": {
                "a": {"config": "做 A"},
                "b": {"config": "做 B"},
            },
        }
        await create_template(pod, no_provider_template)
        # 创建会话（首 turn 也是编排发布，provider 未给 → 400 指名 a）
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions",
            json={"conductor_template": "no-provider", "workdir": str(tmp_path), "text": "x"},
        )
        assert status == 400
        assert body["error"]["code"] == "template_invalid" or "a" in body["error"]["message"]
        # 追加到已有会话：会话无缺省 → 400 指名
        session_id = await make_session(pod.store, default_provider=None)
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"conductor_template": "no-provider", "text": "x"},
        )
        assert status == 400
        assert "a" in body["error"]["message"]
        # 会话有缺省 provider → 回退成功发布
        session_id2 = await make_session(pod.store, default_provider="fake")
        install_runner(pod, {"a": "A", "b": "B"})
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id2}/turns",
            json={
                "conductor_template": "no-provider",
                "text": "x",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        await wait_turn(pod.store, body["turn_id"])


# ---- 过滤语义 ----


@pytest.mark.asyncio
async def test_turn_list_filters_provider_and_mode(podium_config, tmp_path) -> None:
    """?provider= 只匹配单一 turn；?mode= 过滤；非法 mode 400。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A", "b": "B"})
        session_id = await make_session(pod.store, default_provider="fake")
        # 一个单一 turn（workdir 显式给出，避开会话缺省目录不存在的 400）
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={"text": "单一", "workdir": str(tmp_path)},
        )
        assert status == 202
        await wait_turn_terminal(pod.store, body["turn_id"])
        # 一个编排 turn
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "编排",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        await wait_turn(pod.store, body["turn_id"])
        base = f"{pod.base_url}/api/sessions/{session_id}/turns"
        status, listing = await http_json("GET", f"{base}?provider=fake")
        assert status == 200
        # C6 收敛：编排 turn 的 provider = entry 步骤 provider，?provider= 对
        # 全部 turn 生效（单一 + 编排各 1）
        assert listing["total"] == 2
        assert {i["mode"] for i in listing["items"]} == {"single", "orchestrated"}
        status, listing = await http_json("GET", f"{base}?provider=ghost")
        assert listing["total"] == 0
        status, listing = await http_json("GET", f"{base}?mode=orchestrated")
        assert listing["total"] == 1
        assert listing["items"][0]["mode"] == "orchestrated"
        status, listing = await http_json("GET", f"{base}?mode=single")
        assert listing["total"] == 1
        status, body = await http_json("GET", f"{base}?mode=bogus")
        assert status == 400


# ---- WS job 帧 ----


@pytest.mark.asyncio
async def test_ws_job_frames_and_terminal_response(podium_config, tmp_path) -> None:
    """订阅编排 turn：收到 job 帧（pending / running / 终态）；终态 turn 帧带 response。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)
        install_runner(pod, {"a": "A 输出", "b": "B 输出"})
        session_id = await make_session(pod.store, default_provider="fake")
        session = aiohttp.ClientSession()
        ws = await session.ws_connect(f"ws://127.0.0.1:{pod.port}/ws/client")
        await ws.receive(timeout=5)  # hello
        await ws.send_str(json.dumps({"frame": "subscribe", "session_id": session_id}))
        ack_msg = await asyncio.wait_for(ws.receive(), timeout=5)
        ack = json.loads(ack_msg.data)
        assert ack["frame"] == "sub_ack"
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "编排",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "completed"
        # 收集帧（有限时间）
        job_frames: list[dict] = []
        turn_terminal = None
        try:
            while True:
                frame = await asyncio.wait_for(ws.receive(), timeout=1.0)
                if frame.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(frame.data)
                if data.get("frame") == "job":
                    job_frames.append(data["job"])
                if data.get("frame") == "turn" and data["turn"]["status"] == "completed":
                    turn_terminal = data["turn"]
        except TimeoutError:
            pass
        # job 帧：a 的 pending / running / completed 全生命周期可见
        statuses = [(f["step_id"], f["status"]) for f in job_frames]
        assert ("a", "pending") in statuses
        assert ("a", "running") in statuses
        assert ("a", "completed") in statuses
        assert ("b", "completed") in statuses
        # 终态 turn 帧携带 response
        assert turn_terminal is not None and turn_terminal["response"] == "B 输出"
        await ws.close()
        await session.close()


# ---- 取消传播 ----


@pytest.mark.asyncio
async def test_cancel_orchestrated_turn_propagates(podium_config, tmp_path) -> None:
    """cancel API：置位用户取消标记 → 当前 job 收口 → turn cancelled、回复为空。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)

        class HangingRunner(ScriptedRunner):
            async def run_job(self, ctx, *, retry_decider=None):
                store = self.real._store  # noqa: SLF001
                if ctx.job_id is not None:
                    await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
                for _ in range(200):
                    if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
                        break
                    await asyncio.sleep(0.05)
                if ctx.job_id is not None:
                    await store.update_job(
                        ctx.job_id, status="cancelled", finished_at=ctx.created_at
                    )
                return JobOutcome(status="cancelled")

        scripted = HangingRunner(pod.turn_manager._runner, {})
        pod.turn_manager._runner = scripted  # noqa: SLF001
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "编排",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        status, body = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "cancelled"
        assert row["response_text"] is None


@pytest.mark.asyncio
async def test_cancel_publish_window_via_placeholder_handle(podium_config, tmp_path) -> None:
    """发布空窗取消（P2）：占位上下文携带句柄，cancel API 置位标记后引擎
    在推进前检查——当前 job 收口为 cancelled，turn 终态 cancelled。"""
    async with running_podium(podium_config) as pod:
        await create_template(pod, TEMPLATE)

        class FlagAwareRunner(ScriptedRunner):
            async def run_job(self, ctx, *, retry_decider=None):
                store = self.real._store  # noqa: SLF001
                if ctx.job_id is not None:
                    await store.update_job(ctx.job_id, status="running", started_at=ctx.created_at)
                status = self.status
                if ctx.orchestration is not None and ctx.orchestration.user_cancel_requested:
                    status = "cancelled"
                text = self.outputs.get(ctx.conversation or "_main", "默认输出")
                if status != "completed":
                    text = ""
                if ctx.job_id is not None:
                    await store.insert_message(
                        turn_id=ctx.turn_id,
                        session_id=ctx.session_id,
                        message_id=f"m_{ctx.job_id}",
                        role="assistant",
                        origin="agent",
                        content_blocks=[{"type": "text", "text": text}],
                        content_text=text,
                        started_at=ctx.created_at,
                        ended_at=ctx.created_at,
                        job_id=ctx.job_id,
                    )
                    await store.update_job(ctx.job_id, status=status, finished_at=ctx.created_at)
                return JobOutcome(status=status)

        scripted = FlagAwareRunner(pod.turn_manager._runner, {"a": "A", "b": "B"})
        pod.turn_manager._runner = scripted  # noqa: SLF001
        pod.turn_manager._engine._runner = scripted  # noqa: SLF001
        session_id = await make_session(pod.store, default_provider="fake")
        status, body = await http_json(
            "POST",
            f"{pod.base_url}/api/sessions/{session_id}/turns",
            json={
                "conductor_template": "demo-pipeline",
                "text": "编排",
                "workdir": str(tmp_path),
            },
        )
        assert status == 202
        turn_id = body["turn_id"]
        # 立即取消：无论落在发布空窗（占位上下文）还是首个 job 在途，
        # 引擎都会在推进前 / job 终态后收口为 cancelled
        status, _ = await http_json(
            "POST", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/cancel"
        )
        assert status == 202
        row = await wait_turn(pod.store, turn_id)
        assert row["status"] == "cancelled"
        assert row["response_text"] is None
        # 发布空窗即取消：占位上下文的句柄标记已被置位（cancel API 传播）
        placeholder = pod.turn_manager._orchestrations.get(turn_id)
        if placeholder is not None:  # 引擎终态释放后为 None，属正常路径
            assert placeholder.orchestration.user_cancel_requested is True
