"""等待类型（wait_kind）的两类等待与恢复规则（WBS P3；设计文档 §4.4）。

覆盖：
- 重启恢复按 wait_kind 分流——declared 保持等待（没有进程，可跨重启保持）、
  agent_question 置 incomplete（有进程，重启必然死亡）；
- 序列化层的解析映射——库里的 waiting_request_json 对外是 waiting_request
  对象（问题原文与选项）。
"""

from __future__ import annotations

import json

import pytest

from conftest import make_session, running_podium
from podium.conductor.human_request import (
    WAIT_KIND_AGENT_QUESTION,
    WAIT_KIND_DECLARED,
    waiting_request_payload,
)
from podium.ids import new_job_id, new_turn_id, now_ts
from podium.serializers import job_to_api


async def _insert_waiting_job(store, session_id: str, wait_kind: str) -> tuple[str, str]:
    """造一条等待中的 job（及其 turn），返回 (turn_id, job_id)。"""
    turn_id = new_turn_id()
    job_id = new_job_id()
    now = now_ts()
    await store.insert_turn(
        turn_id=turn_id,
        session_id=session_id,
        provider="fake",
        agent=None,
        thought_level=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "x"}],
        status="running",
        created_at=now,
    )
    payload = waiting_request_payload(
        request_id="hr_1",
        kind="question",
        title="请确认数据库类型",
        description="PostgreSQL 还是 MySQL",
        options=["PostgreSQL", "MySQL"],
    )
    await store.insert_job(
        job_id=job_id,
        turn_id=turn_id,
        session_id=session_id,
        kind="step",
        step_id="ask",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="ask",
        prompt_json="[]",
        status="waiting_human",
        created_at=now,
        wait_kind=wait_kind,
    )
    await store.update_job(job_id, waiting_request_json=json.dumps(payload, ensure_ascii=False))
    return turn_id, job_id


@pytest.mark.asyncio
async def test_restart_recovery_splits_by_wait_kind(podium_config) -> None:
    """重启恢复按 wait_kind 分流：declared 保持等待；agent_question 置
    incomplete（有进程，重启必然死亡）。"""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        declared_turn, declared_job = await _insert_waiting_job(
            store, session_id, WAIT_KIND_DECLARED
        )
        question_turn, question_job = await _insert_waiting_job(
            store, session_id, WAIT_KIND_AGENT_QUESTION
        )
        # 启动恢复（与真实启动走同一条路径）
        await pod.turn_manager.recover_on_startup()
        # declared：等待保持，turn 继续 running（人工仍可提交）
        declared_job_row = await store.get_job(declared_job)
        assert declared_job_row["status"] == "waiting_human"
        assert declared_job_row["wait_kind"] == WAIT_KIND_DECLARED
        declared_turn_row = await store.get_turn(declared_turn)
        assert declared_turn_row["status"] == "running"
        # agent_question：置 incomplete，等待信息清空
        question_job_row = await store.get_job(question_job)
        assert question_job_row["status"] == "incomplete"
        assert question_job_row["error_code"] == "server_restarted"
        assert question_job_row["wait_kind"] is None
        assert question_job_row["waiting_request_json"] is None
        question_turn_row = await store.get_turn(question_turn)
        assert question_turn_row["status"] == "incomplete"


@pytest.mark.asyncio
async def test_legacy_waiting_job_without_wait_kind_keeps_waiting(podium_config) -> None:
    """老数据没有 wait_kind（NULL）的等待：按 declared 处理，保持等待。"""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        turn_id, job_id = await _insert_waiting_job(store, session_id, WAIT_KIND_DECLARED)
        await store.update_job(job_id, wait_kind=None)
        await pod.turn_manager.recover_on_startup()
        job_row = await store.get_job(job_id)
        assert job_row["status"] == "waiting_human"
        turn_row = await store.get_turn(turn_id)
        assert turn_row["status"] == "running"


@pytest.mark.asyncio
async def test_job_to_api_maps_waiting_request(podium_config) -> None:
    """序列化层的解析映射：库里的 waiting_request_json 对外是
    waiting_request 对象（kind / title / description / options）。"""
    async with running_podium(podium_config) as pod:
        store = pod.store
        session_id = await make_session(store)
        _, job_id = await _insert_waiting_job(store, session_id, WAIT_KIND_AGENT_QUESTION)
        row = await store.get_job(job_id)
        api = job_to_api(row)
        # 对外是对象，不是 JSON 文本；内部用的 request_id 不对外呈现
        assert api["waiting_request"] == {
            "kind": "question",
            "title": "请确认数据库类型",
            "description": "PostgreSQL 还是 MySQL",
            "options": ["PostgreSQL", "MySQL"],
        }
        assert "waiting_request_json" not in api
        assert api["wait_kind"] == WAIT_KIND_AGENT_QUESTION
