"""激活登记测试（编排汇聚 T1，设计文档 §4.1 / §8.2）。

覆盖：每次转移命中写一行 job_activations（行数与转移进入次数一致）、
state 枚举（pending → entered）、wave_seq 与 seq 的登记顺序、转移审计行
与激活登记行同一事务（构造中途异常断言两笔都不在）、store 的 pending
激活查询助手（T2 接续重建的载体，T1 仅直连测试）。
"""

from __future__ import annotations

import pytest
import pytest_asyncio
from test_engine import FakeRunner

from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store


@pytest_asyncio.fixture
async def store(tmp_path):
    """存储夹具：测试结束关闭连接。"""
    db = Database(tmp_path / "activations.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def make_turn(store: Store, turn_id: str) -> None:
    await store.insert_session(session_id="cs_act", created_at=now_ts())
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_act",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )


async def run_engine(store: Store, template: dict) -> str:
    turn_id = new_turn_id()
    await make_turn(store, turn_id)
    engine = Engine(store=store, bus=Bus(), runner=FakeRunner(store), manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_act",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        default_provider="fake",
    )
    return turn_id


# ---- 事务性（store 层） ----


@pytest.mark.asyncio
async def test_transition_and_activations_commit_together(store) -> None:
    """正常路径：转移审计行与激活登记行同时落库，返回激活行 id。"""
    ids = await store.record_transition_with_activations(
        turn_id="turn_x",
        from_job_id="job_a",
        step_id="a",
        matched=0,
        detail_json="{}",
        next_step_id="b",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": "job_a",
                "target_step_id": "b",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    transitions = await store.list_job_transitions_by_turn("turn_x")
    activations = await store.list_job_activations_by_turn("turn_x")
    assert len(transitions) == 1
    assert len(activations) == 1
    assert ids == [activations[0]["id"]]
    assert activations[0]["state"] == "pending"
    assert activations[0]["target_step_id"] == "b"


@pytest.mark.asyncio
async def test_transition_and_activations_rollback_together(store) -> None:
    """事务性（§4.1）：激活写入中途异常时，审计行与激活行两笔都不在。"""
    with pytest.raises(KeyError):
        await store.record_transition_with_activations(
            turn_id="turn_y",
            from_job_id="job_a",
            step_id="a",
            matched=0,
            detail_json="{}",
            next_step_id="b",
            created_at=now_ts(),
            activations=[
                {
                    "seq": 1,
                    "wave_seq": 1,
                    "source_job_id": "job_a",
                    "target_step_id": "b",
                    "state": "pending",
                    "created_at": now_ts(),
                },
                # 缺字段 → 插入第二条时抛 KeyError，触发整体回滚
                {"seq": 2},
            ],
        )
    assert await store.list_job_transitions_by_turn("turn_y") == []
    assert await store.list_job_activations_by_turn("turn_y") == []


# ---- 引擎登记（行为不变，多出行） ----


@pytest.mark.asyncio
async def test_each_transition_hit_writes_one_activation(store) -> None:
    """线性两步：a→b 命中写一条激活（pending → entered）；b→null 收尾无激活。"""
    turn_id = await run_engine(
        store,
        {
            "name": "t",
            "entry": "a",
            "steps": {
                "a": {"provider": "fake", "config": "做 A"},
                "b": {"provider": "fake", "config": "做 B"},
            },
            "transitions": [
                {"from": "a", "when": {"status": "completed"}, "to": "b"},
                {"from": "b", "when": {"status": "completed"}, "to": None},
            ],
        },
    )
    activations = await store.list_job_activations_by_turn(turn_id)
    transitions = await store.list_job_transitions_by_turn(turn_id)
    # 两次转移评估、一次进入步骤的命中 → 激活一行
    assert len(transitions) == 2
    assert len(activations) == 1
    act = activations[0]
    # T2 wave 口径：单目标到达归属来源 job 所在轮（entry 首 job 为 wave 0）
    assert act["wave_seq"] == 0
    assert act["target_step_id"] == "b"
    assert act["state"] == "entered"
    assert act["source_job_id"] == transitions[0]["from_job_id"]
    assert transitions[0]["next_step_id"] == "b"


@pytest.mark.asyncio
async def test_activation_states_and_ordering_across_rework(store) -> None:
    """返工循环：每轮命中各写一行，seq 单调递增、state 全部 entered。"""
    turn_id = await run_engine(
        store,
        {
            "name": "t",
            "entry": "a",
            "steps": {
                "a": {"provider": "fake", "config": "做 A"},
                "b": {"provider": "fake", "config": "做 B"},
            },
            "transitions": [
                {"from": "a", "when": {"status": "completed"}, "to": "b"},
                {"from": "b", "when": {"status": "completed"}, "to": "a", "max_loops": 1},
                {"from": "b", "when": "otherwise", "to": None},
            ],
        },
    )
    # 脚本：a 完成 → b 第一轮完成（命中 max_loops=1 规则回 a）→ a 完成 →
    # b 第二轮（预算耗尽跳过，otherwise 收尾）
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [act["target_step_id"] for act in activations] == ["b", "a", "b"]
    assert [act["seq"] for act in activations] == [1, 2, 3]
    # T2 wave 口径：轮仅由分流评估创建；返工循环全是单目标命中，到达归属
    # 来源 job 所在轮（entry 链为 wave 0），不再逐次递增
    assert [act["wave_seq"] for act in activations] == [0, 0, 0]
    assert all(act["state"] == "entered" for act in activations)


@pytest.mark.asyncio
async def test_pending_activation_lookup_for_resume(store) -> None:
    """接续辅助查询：能按步骤找到最近一条 pending 激活，entered 后查不到。"""
    ids = await store.record_transition_with_activations(
        turn_id="turn_z",
        from_job_id="job_a",
        step_id="a",
        matched=0,
        detail_json="{}",
        next_step_id="b",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": "job_a",
                "target_step_id": "b",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    latest = await store.latest_pending_activation_for_step("turn_z", "b")
    assert latest is not None and latest["id"] == ids[0]
    assert await store.latest_pending_activation_for_step("turn_z", "a") is None
    await store.update_job_activation_state(ids[0], "entered")
    assert await store.latest_pending_activation_for_step("turn_z", "b") is None
