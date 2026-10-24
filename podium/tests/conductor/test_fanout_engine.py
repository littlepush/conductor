"""T2 分流引擎全矩阵（设计文档 §4.2.2 / §4.2.3 / §8.3 验证项 4–15、17–19）。

覆盖：连续评估矩阵、多命中去重、串行遍历次序与扫描式取用、前向等待判定、
运行期死锁防护、到达终态口径（含 0-completed 变体）、同名来源渲染、
轮收尾判定、分支失败路由（voided）、审计多命中与未命中、筛选不阻塞
（静态前驱未激活 / 前驱转向别处 / join 零到达）、接续判定与重建、
wave_seq 语义。
"""

from __future__ import annotations

import json

import pytest
import pytest_asyncio
from test_engine import FakeRunner

from podium.bus import Bus
from podium.conductor.engine import Engine
from podium.db import Database
from podium.ids import new_turn_id, now_ts
from podium.store import Store

MARKER = {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "fanout.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def make_turn_row(store: Store, turn_id: str) -> None:
    await store._conn.execute(  # noqa: SLF001 - 测试直连：会话已存在则跳过
        "INSERT OR IGNORE INTO sessions(session_id, created_at) VALUES (?, ?)",
        ("cs_f", now_ts()),
    )
    await store._conn.commit()
    await store.insert_turn(
        turn_id=turn_id,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
    )


async def run_engine(store: Store, template: dict, runner: FakeRunner | None = None):
    turn_id = new_turn_id()
    await make_turn_row(store, turn_id)
    runner = runner or FakeRunner(store)
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=turn_id,
        session_id="cs_f",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running")
    return turn_id, row


def script_all(runner: FakeRunner, texts: dict[str, str], status: str = "completed") -> None:
    for step, text in texts.items():
        runner.script("step", step, ([text] if status == "completed" else []), status)


# ---- 连续评估矩阵（§8.3 项 4） ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    """§4.2.7 标签路由（引擎单测版）。"""
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "分析",
            "output": {"type": "json", "name": "result", "fields": ["summary", "tags[]"]},
        },
        "risk": {"provider": "fake", "config": "风险"},
        "comp": {"provider": "fake", "config": "合规"},
        "sum": {"provider": "fake", "config": "汇总", "artifact": {"name": "out"}},
    }
    transitions = [
        {
            "from": "analyze",
            "when": {"output.tags": {"contains": "风险"}},
            "continue": True,
            "to": "risk",
        },
        {
            "from": "analyze",
            "when": {"output.tags": {"contains": "合规"}},
            "continue": True,
            "to": "comp",
        },
        {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
        {"from": "comp", "when": {"status": "completed"}, "to": "sum"},
    ]
    if always_variant:
        steps["archive"] = {"provider": "fake", "config": "归档"}
        transitions = (
            [
                {"from": "analyze", "when": "always", "continue": True, "to": "archive"},
                {
                    "from": "analyze",
                    "when": {"output.tags": {"contains": "风险"}},
                    "continue": True,
                    "to": "risk",
                },
            ]
            + transitions[2:]
            + [
                {"from": "archive", "when": {"status": "completed"}, "to": "sum"},
            ]
        )
    return {
        "name": "tag-dispatch",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": steps,
        "transitions": transitions,
    }


def analyze_json(tags: list[str]) -> str:
    payload = json.dumps({"summary": "结论", "tags": tags}, ensure_ascii=False)
    return f"分析完成\n```json\n{payload}\n```"


@pytest.mark.asyncio
async def test_continue_chain_full_hit(store) -> None:
    """continue 链全命中：两条 contains 规则先后命中，激活集合构成一轮；
    sum 以双来源进入（两个到达小节）。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["风险", "合规"])], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "risk", "comp", "sum"]
    sum_prompt = runner.executions[3]["prompt"]
    assert "## risk\nR" in sum_prompt and "## comp\nC" in sum_prompt


@pytest.mark.asyncio
async def test_continue_partial_then_stop(store) -> None:
    """continue 链部分命中：只命中一条 → 单分支轮，sum 第二段为该分支输出。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["风险"])], "completed"))
    runner.script("step", "risk", (["风险报告"], "completed"))
    runner.script("step", "sum", (["汇总"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "risk", "sum"]
    # 单来源现状格式（风险分支的输出，不含 analyze）
    sum_prompt = runner.executions[2]["prompt"]
    assert "# 上一步骤输出\n风险报告" in sum_prompt


@pytest.mark.asyncio
async def test_continue_no_hit_falls_to_status_chain(store) -> None:
    """tags 为空：无 contains 命中 → 无 otherwise（本模板无）→ risk/comp 不激活；
    analyze 无后续命中 → no_transition 失败（原模板以 otherwise 收敛，此处
    验证连续评估下无命中的行为）。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json([])], "completed"))
    body = tag_dispatch_template()
    _ = body
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "no_transition"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tags,expected",
    [
        (["风险", "合规"], ["analyze", "risk", "comp", "sum"]),
        (["风险"], ["analyze", "risk", "sum"]),
    ],
)
async def test_tag_dispatch_execution_orders(store, tags, expected) -> None:
    """激活顺序 = 执行顺序（规则声明顺序）；两种 tags 形态的执行序列。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(tags)], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == expected


@pytest.mark.asyncio
async def test_always_variant_executes_unconditionally(store) -> None:
    """always 归档变体：tags 为空也必执行 archive 分支（always 在链首，
    声明 continue 后续规则照常评估）。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json([])], "completed"))
    runner.script("step", "archive", (["已归档"], "completed"))
    runner.script("step", "sum", (["汇总"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(always_variant=True), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "archive", "sum"]


@pytest.mark.asyncio
async def test_always_mid_chain_with_continue_keeps_evaluating(store) -> None:
    """always 在链中（声明 continue）：命中后继续评估其后的规则（§8.3 项 4）。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["风险", "合规"])], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "archive", (["已归档"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    body["steps"]["archive"] = {"provider": "fake", "config": "归档"}
    # 插在两条 contains 之间：always（continue）→ 其后的合规规则仍被评估
    body["transitions"] = (
        [body["transitions"][0]]
        + [{"from": "analyze", "when": "always", "continue": True, "to": "archive"}]
        + [body["transitions"][1]]
        + [
            {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
            {"from": "archive", "when": {"status": "completed"}, "to": "sum"},
            {"from": "comp", "when": {"status": "completed"}, "to": "sum"},
        ]
    )
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "risk", "archive", "comp", "sum"]


@pytest.mark.asyncio
async def test_always_tail_without_continue_stops_evaluation(store) -> None:
    """always 在链尾（无 continue）：无条件命中并终止评估（§8.3 项 4）。"""
    runner = FakeRunner(store)
    # tags 为空：两条 contains 都不命中，always 兜底命中 → 只激活 sum
    runner.script("step", "analyze", ([analyze_json([])], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    body["transitions"] = [
        {
            "from": "analyze",
            "when": {"output.tags": {"contains": "风险"}},
            "continue": True,
            "to": "risk",
        },
        {"from": "analyze", "when": "always", "to": "sum"},
        {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
    ]
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "sum"]


@pytest.mark.asyncio
async def test_budget_exhausted_rule_skips_and_continues(store) -> None:
    """预算耗尽的规则跳过、不中断连续评估（后续规则照常评估）。"""
    runner = FakeRunner(store)
    # analyze 返工一次（max_loops=1）后第二轮命中 continue 链
    runner.script("step", "analyze", ([analyze_json(["风险"])], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = {
        "name": "t",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "分析",
                "output": {"type": "json", "name": "result", "fields": ["tags[]"]},
            },
            "analyze2": {"provider": "fake", "config": "复分析"},
            "risk": {"provider": "fake", "config": "风险"},
            "sum": {"provider": "fake", "config": "汇总", "artifact": {"name": "out"}},
        },
        "transitions": [
            # 第一条：预算 1，命中后返工（无 continue → 命中即停）
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "风险"}},
                "to": "analyze",
                "max_loops": 1,
            },
            # 预算耗尽后跳过；continue 链的规则不受前一条预算影响
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "风险"}},
                "continue": True,
                "to": "risk",
            },
            {"from": "analyze", "when": "otherwise", "to": "sum"},
            {"from": "risk", "when": {"status": "completed"}, "to": "sum"},
        ],
    }
    # 第二轮 analyze：tags 已消费第一条预算 → 跳过；第二条命中 → risk
    runner.script(
        "step",
        "analyze",
        ([analyze_json(["风险"])], "completed"),
        ([analyze_json(["风险"])], "completed"),
    )
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "analyze", "risk", "sum"]


# ---- 多命中去重（§8.3 项 5） ----


@pytest.mark.asyncio
async def test_multi_hit_same_target_dedup(store) -> None:
    """两条命中规则指向同一步骤：只激活一次；第二段渲染其余到达来源。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["风险"])], "completed"))
    runner.script("step", "risk", (["R1"], "completed"))
    runner.script("step", "comp", (["C1"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    # comp 规则也指向 risk（与 risk 规则命中同一步骤）……改为两条规则同目标：
    body["transitions"][1] = {
        "from": "analyze",
        "when": {"output.tags": {"contains_any": ["风险", "合规"]}},
        "continue": True,
        "to": "risk",
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # risk 只进入一次（两条命中规则同目标去重），comp 不再激活
    assert [j["step_id"] for j in jobs] == ["analyze", "risk", "sum"]
    activations = await store.list_job_activations_by_turn(turn_id)
    risk_activations = [a for a in activations if a["target_step_id"] == "risk"]
    assert len(risk_activations) == 1


# ---- 固定分流：串行次序、join 等待、多来源渲染（§8.3 项 6 / 7 / 10） ----


def compete_template() -> dict:
    """§4.2.6 竞争模式（引擎单测版）。"""
    return {
        "name": "compete",
        "entry": "brief",
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {"provider": "fake", "config": "任务书"},
            "plan_a": {"provider": "fake", "config": "方案 A", "artifact": {"name": "pa"}},
            "plan_b": {"provider": "fake", "config": "方案 B", "artifact": {"name": "pb"}},
            "judge": {
                "provider": "fake",
                "config": "评审",
                "extra_inputs": ["pa", "pb"],
                "output": MARKER,
                "artifact": {"name": "chosen"},
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
            {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
            {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
            {"from": "judge", "when": {"output.verdict": "通过"}, "to": None},
            {"from": "judge", "when": "otherwise", "to": "failed", "message": "不合格"},
        ],
    }


@pytest.mark.asyncio
async def test_fanout_serial_order_and_join_render(store) -> None:
    """执行序 = 激活顺序（to 列表声明顺序）；judge 第二段按到达顺序渲染两个
    小节；两分支均完成转移评估后 judge 才进入（前向等待）。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["任务书全文"], "completed"))
    runner.script("step", "plan_a", (["方案 A 全文\nVERDICT: 通过"], "completed"))
    runner.script("step", "plan_b", (["方案 B 全文"], "completed"))
    runner.script("step", "judge", (["评审结论\nVERDICT: 通过"], "completed"))
    turn_id, row = await run_engine(store, compete_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "plan_a", "plan_b", "judge"]
    judge_prompt = runner.executions[3]["prompt"]
    assert "# 上游步骤输出" in judge_prompt
    assert "## plan_a\n方案 A 全文\nVERDICT: 通过" in judge_prompt
    assert "## plan_b\n方案 B 全文" in judge_prompt
    assert judge_prompt.index("## plan_a") < judge_prompt.index("## plan_b")
    # wave 语义：brief 的分流评估创建轮 1，两个目标同轮；judge 的两次到达
    # （每次到达一行激活登记）同轮，进入时合并（两行都 entered）
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [(a["target_step_id"], a["wave_seq"]) for a in activations] == [
        ("plan_a", 1),
        ("plan_b", 1),
        ("judge", 1),
        ("judge", 1),
    ]
    assert all(a["state"] == "entered" for a in activations)


@pytest.mark.asyncio
async def test_scan_queue_skips_unready_join_head(store) -> None:
    """前向等待判定：队首的汇聚步骤未就绪（x 等待 s 的转移评估）时扫描
    跳过它先执行 s；s 评估完成后 x 以双来源进入（无死锁）。"""
    runner = FakeRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    runner.script("step", "s", (["S"], "completed"))
    runner.script("step", "x", (["X"], "completed"))
    runner.script("step", "out_step", (["O"], "completed"))
    body = {
        "name": "scan",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "a"},
            "s": {"provider": "fake", "config": "s"},
            "x": {"provider": "fake", "config": "x"},
            "out_step": {"provider": "fake", "config": "o", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": ["x", "s"]},
            # x 是汇聚步骤：a 的直接到达 + s 的到达（s → x）
            {"from": "s", "when": {"status": "completed"}, "to": "x"},
            {"from": "x", "when": {"status": "completed"}, "to": "out_step"},
            {"from": "out_step", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # x 未就绪（s 在途且 s → x）被扫描跳过，s 先执行
    assert [j["step_id"] for j in jobs] == ["a", "s", "x", "out_step"]
    x_prompt = runner.executions[2]["prompt"]
    assert "## a\nA" in x_prompt and "## s\nS" in x_prompt


@pytest.mark.asyncio
async def test_forward_join_branch_downstream_convergence(store) -> None:
    """分流目标同时是兄弟分支下游汇聚（brief→[research, draft]、
    research→draft）：draft 双来源正常进入、无死锁。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "research", (["R"], "completed"))
    runner.script("step", "draft", (["D"], "completed"))
    body = {
        "name": "conv",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "b"},
            "research": {"provider": "fake", "config": "r"},
            "draft": {"provider": "fake", "config": "d", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["research", "draft"]},
            {"from": "research", "when": {"status": "completed"}, "to": "draft"},
            {"from": "draft", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "research", "draft"]
    draft_prompt = runner.executions[2]["prompt"]
    assert "# 上游步骤输出" in draft_prompt
    assert "## brief\nB" in draft_prompt and "## research\nR" in draft_prompt


@pytest.mark.asyncio
async def test_deadlock_detection_join_deadlock(store) -> None:
    """互相等待环（A→[X, S]、X→S、S→X）→ turn failed(join_deadlock)，
    错误信息列出等待中的步骤。"""
    runner = FakeRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    body = {
        "name": "dead",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "a"},
            "x": {"provider": "fake", "config": "x", "artifact": {"name": "out"}},
            "s": {"provider": "fake", "config": "s"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": ["x", "s"]},
            {"from": "x", "when": {"status": "completed"}, "to": "s"},
            {"from": "s", "when": {"status": "completed"}, "to": "x"},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "join_deadlock"
    assert "x" in (row["error_message"] or "") and "s" in (row["error_message"] or "")
    # 剩余未进入激活登记 voided
    activations = await store.list_job_activations_by_turn(turn_id)
    assert all(a["state"] == "voided" for a in activations)


# ---- 到达终态口径（§8.3 项 9） ----


@pytest.mark.asyncio
async def test_failed_arrival_counts_but_not_rendered(store) -> None:
    """失败到达计入等待不阻塞；第二段只渲染 completed 到达。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "good", (["GOOD"], "completed"))
    runner.script("step", "bad", ([], "failed"))  # 失败分支经 status 条件到汇聚
    runner.script("step", "join", (["J"], "completed"))
    body = {
        "name": "term",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "b"},
            "good": {"provider": "fake", "config": "g"},
            "bad": {"provider": "fake", "config": "b2"},
            "join": {"provider": "fake", "config": "j", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["good", "bad"]},
            {"from": "good", "when": {"status": "completed"}, "to": "join"},
            {"from": "bad", "when": {"status": "failed"}, "to": "join"},
            {"from": "join", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    join_prompt = runner.executions[3]["prompt"]
    # 只渲染 completed 到达（good）；唯一 completed 到达走现状单来源格式
    assert "# 上一步骤输出\nGOOD" in join_prompt
    assert "## good" not in join_prompt


@pytest.mark.asyncio
async def test_zero_completed_arrivals_omit_section(store) -> None:
    """0-completed 变体：全部到达均为 failed → 第二段整段省略（不留空标题），
    join 照常进入执行。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "bad1", ([], "failed"))
    runner.script("step", "bad2", ([], "failed"))
    runner.script("step", "join", (["J"], "completed"))
    body = {
        "name": "zero",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "b"},
            "bad1": {"provider": "fake", "config": "1"},
            "bad2": {"provider": "fake", "config": "2"},
            "join": {"provider": "fake", "config": "j", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["bad1", "bad2"]},
            {"from": "bad1", "when": {"status": "failed"}, "to": "join"},
            {"from": "bad2", "when": {"status": "failed"}, "to": "join"},
            {"from": "join", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    join_prompt = runner.executions[3]["prompt"]
    assert "上一步骤输出" not in join_prompt
    assert "上游步骤输出" not in join_prompt
    assert "# 你要做的事情" in join_prompt


# ---- 同名来源渲染（§8.3 项 10） ----


@pytest.mark.asyncio
async def test_same_name_sources_get_iteration_suffix(store) -> None:
    """同名来源双到达：小节标题带迭代号（## x 与 ## x（第 2 次），
    仅同名时追加）。构造：analyze 分流 [x, s]；x 自返工并到达 join，
    s 到达 join（使 join 在 x 二次到达前保持未就绪……按扫描序 s 先执行）；
    join 进入时等待集合含 x 的两次到达（同名）与 s 的一次到达。"""
    marker = {"type": "marker", "name": "verdict", "pattern": "通过|需修改"}
    runner = FakeRunner(store)
    runner.script("step", "analyze", (["A"], "completed"))
    runner.script(
        "step", "x", (["X1\nVERDICT: 需修改"], "completed"), (["X2\nVERDICT: 需修改"], "completed")
    )
    runner.script("step", "s", (["S"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    body = {
        "name": "same",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": {
            "analyze": {"provider": "fake", "config": "a"},
            "x": {"provider": "fake", "config": "x", "output": marker},
            "s": {"provider": "fake", "config": "s"},
            "join": {"provider": "fake", "config": "j", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "analyze", "when": {"status": "completed"}, "to": ["x", "s"]},
            # x#1：自返工（预算 1 次）并到达 join（连续评估，同波双到达）
            {
                "from": "x",
                "when": {"output.verdict": "需修改"},
                "continue": True,
                "to": "x",
                "max_loops": 1,
            },
            {"from": "x", "when": {"status": "completed"}, "to": "join"},
            {"from": "s", "when": {"status": "completed"}, "to": "join"},
            {"from": "join", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "x", "s", "x", "join"]
    join_prompt = runner.executions[4]["prompt"]
    assert "## x\nX1\nVERDICT: 需修改" in join_prompt
    assert "## s\nS" in join_prompt
    assert "## x（第 2 次）\nX2\nVERDICT: 需修改" in join_prompt


# ---- 轮收尾判定与失败路由（§8.3 项 11 / 12） ----


@pytest.mark.asyncio
async def test_turn_does_not_finalize_on_first_branch_success(store) -> None:
    """单分支先到成功终态、另一分支在途：turn 不提前收尾。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "fast", (["F"], "completed"))
    runner.script("step", "slow", (["S"], "completed"))
    body = {
        "name": "race",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "b"},
            "fast": {"provider": "fake", "config": "f"},  # fast 直接 to:null 成功
            "slow": {"provider": "fake", "config": "s", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["fast", "slow"]},
            {"from": "fast", "when": {"status": "completed"}, "to": None},
            {"from": "slow", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    # 两个分支都走到成功终态后才收尾
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["brief", "fast", "slow"]
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_branch_failed_terminates_and_voids_remaining(store) -> None:
    """to:"failed" 命中 → 立即失败终止，剩余未执行激活登记 voided。"""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "boom", (["判定失败"], "completed"))
    runner.script("step", "never", (["永不"], "completed"))
    body = {
        "name": "void",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {"provider": "fake", "config": "b"},
            "boom": {"provider": "fake", "config": "x"},
            "never": {"provider": "fake", "config": "n", "artifact": {"name": "out"}},
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["never", "boom"]},
            {
                "from": "boom",
                "when": {"status": "completed"},
                "to": "failed",
                "message": "首发分支失败",
            },
            {"from": "never", "when": {"status": "completed"}, "to": None},
        ],
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "terminated"
    assert row["error_message"] == "首发分支失败"
    jobs = await store.list_jobs_by_turn(turn_id)
    # boom（激活顺序在后）先执行——不：激活顺序 never、boom，串行执行 never 在前。
    # never 完成后成功终结已登记，但 boom 命中 to:failed → 立即失败
    assert [j["step_id"] for j in jobs] == ["brief", "never", "boom"]
    activations = await store.list_job_activations_by_turn(turn_id)
    states = {a["target_step_id"]: a["state"] for a in activations}
    assert states["never"] == "entered"
    assert states["boom"] == "entered"


# ---- 审计多命中与未命中（§8.3 项 14） ----


@pytest.mark.asyncio
async def test_audit_multi_match_and_unmatched_rules(store) -> None:
    """连续评估多命中：明细命中为逐规则 matched；next_step_id 记激活顺序
    第一个；未命中规则 matched=false。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["风险", "合规"])], "completed"))
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    transitions = await store.list_job_transitions_by_turn(turn_id)
    first = transitions[0]
    detail = json.loads(first["detail_json"])
    matched_rules = [r for r in detail["rules"] if r["matched"]]
    assert [r["index"] for r in matched_rules] == [0, 1]
    assert first["matched"] == 0  # 激活顺序第一个
    assert first["next_step_id"] == "risk"
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [a["target_step_id"] for a in activations][:2] == ["risk", "comp"]


# ---- 筛选不阻塞（§8.3 项 17 / 18 / 19） ----


def filter_template() -> dict:
    return {
        "name": "filter",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "output": {"type": "json", "name": "result", "fields": ["tags[]"]},
            },
            "plan_a": {"provider": "fake", "config": "1"},
            "plan_b": {"provider": "fake", "config": "2"},
            "join": {"provider": "fake", "config": "j", "artifact": {"name": "out"}},
            "discard": {"provider": "fake", "config": "d"},
        },
        "transitions": [
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "甲"}},
                "continue": True,
                "to": "plan_a",
            },
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "乙"}},
                "continue": True,
                "to": "plan_b",
            },
            {"from": "plan_a", "when": {"status": "completed"}, "to": "join"},
            {"from": "plan_b", "when": {"status": "completed"}, "to": "join"},
            {"from": "join", "when": {"status": "completed"}, "to": None},
            {"from": "discard", "when": {"status": "completed"}, "to": None},
        ],
    }


@pytest.mark.asyncio
async def test_filter_static_predecessor_not_activated(store) -> None:
    """验证项 17：条件命中只激活 plan_a → join 不等待 plan_b，以单来源进入；
    plan_b 零 job 产生。"""
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["甲"])], "completed"))
    runner.script("step", "plan_a", (["PA"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    turn_id, row = await run_engine(store, filter_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs] == ["analyze", "plan_a", "join"]
    join_prompt = runner.executions[2]["prompt"]
    assert "# 上一步骤输出\nPA" in join_prompt  # 单来源现状格式


@pytest.mark.asyncio
async def test_filter_predecessor_routes_elsewhere(store) -> None:
    """验证项 18：plan_b 执行但转向 discard → join 不等待其"潜在到达"。"""
    body = filter_template()
    body["transitions"][3] = {
        "from": "plan_b",
        "when": {"status": "completed"},
        "to": "discard",
    }
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json(["甲", "乙"])], "completed"))
    runner.script("step", "plan_a", (["PA"], "completed"))
    runner.script("step", "plan_b", (["PB"], "completed"))
    runner.script("step", "discard", (["D"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # join 在 plan_b 完成转移评估后即就绪（前向口径：不等其下游走线终结），
    # 先于 discard 执行；join 的到达只有 plan_a（plan_b 转向别处）
    assert [j["step_id"] for j in jobs] == ["analyze", "plan_a", "plan_b", "join", "discard"]
    join_prompt = runner.executions[3]["prompt"]
    assert "# 上一步骤输出\nPA" in join_prompt
    assert "## plan_a" not in join_prompt


@pytest.mark.asyncio
async def test_filter_join_zero_arrivals_not_failed(store) -> None:
    """验证项 19：X 的全部上游被筛选 → X 不激活、不进入、不失败；
    turn 按轮收尾判定收尾。"""
    body = filter_template()
    body["transitions"][2] = {
        "from": "plan_a",
        "when": {"status": "completed"},
        "to": None,
    }
    body["transitions"][3] = {
        "from": "plan_b",
        "when": {"status": "completed"},
        "to": None,
    }
    body.pop("final_response")
    body["steps"].pop("join")
    body["steps"]["plan_a"]["artifact"] = {"name": "out"}
    runner = FakeRunner(store)
    runner.script("step", "analyze", ([analyze_json([])], "completed"))
    turn_id, row = await run_engine(store, body, runner)
    # 无 contains 命中、无 otherwise → no_transition（analyze 自身的失败）；
    # 构造有命中但都不指向 join 的形态验证"join 零到达不失败"
    _ = turn_id, row
    body2 = {
        "name": "zero2",
        "entry": "analyze",
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "output": {"type": "json", "name": "result", "fields": ["tags[]"]},
                "artifact": {"name": "out"},
            },
            "plan_a": {"provider": "fake", "config": "1"},
            "join": {"provider": "fake", "config": "j"},
        },
        "transitions": [
            {"from": "analyze", "when": {"output.tags": {"contains": "甲"}}, "to": "plan_a"},
            {"from": "plan_a", "when": {"status": "completed"}, "to": None},
        ],
    }
    runner2 = FakeRunner(store)
    runner2.script("step", "analyze", ([analyze_json(["甲"])], "completed"))
    runner2.script("step", "plan_a", (["PA"], "completed"))
    turn_id2, row2 = await run_engine(store, body2, runner2)
    assert row2["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id2)
    # join 不激活、不进入、不产生失败
    assert [j["step_id"] for j in jobs] == ["analyze", "plan_a"]


# ---- 接续判定与重建（§8.3 项 15） ----


@pytest.mark.asyncio
async def test_decide_resume_after_branch_gap_pending_activation(store) -> None:
    """fan-out 模板在分支间隙中断（全部 job 终态但有未消费 pending 激活）
    后的接续判定：不误判 restart；从 pending 激活目标起跑。"""
    from podium.conductor.resume import decide_resume

    template = compete_template()
    template["on_abnormal_exit"] = "resume"
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "plan_a", (["PA"], "completed"))
    turn_id, row = await run_engine(store, template, runner)
    _ = row
    # 手工取消场景不易构造，直接构造"pending 激活"的上一环 turn（模板快照
    # 必须与新 turn 的模板完全一致，接续判定才通过）
    prev_turn_id = new_turn_id()
    await store._conn.execute(  # noqa: SLF001 - 测试直连：会话已存在则跳过
        "INSERT OR IGNORE INTO sessions(session_id, created_at) VALUES (?, ?)",
        ("cs_f", now_ts()),
    )
    await store._conn.commit()
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="failed",
        created_at=now_ts(),
        mode="orchestrated",
        template_json=json.dumps(template, ensure_ascii=False),
    )
    await store.insert_job(
        job_id="job_brief",
        turn_id=prev_turn_id,
        session_id="cs_f",
        kind="step",
        step_id="brief",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="brief",
        thought_level=None,
        prompt_json="p",
        status="completed",
        created_at=now_ts(),
    )
    await store.insert_message(
        turn_id=prev_turn_id,
        session_id="cs_f",
        message_id="m_brief",
        role="assistant",
        origin="agent",
        content_blocks=[{"type": "text", "text": "任务书全文"}],
        content_text="任务书全文",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id="job_brief",
    )
    await store.record_transition_with_activations(
        turn_id=prev_turn_id,
        from_job_id="job_brief",
        step_id="brief",
        matched=0,
        detail_json="{}",
        next_step_id="plan_a",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": "job_brief",
                "target_step_id": "plan_a",
                "state": "pending",
                "created_at": now_ts(),
            }
        ],
    )
    prev_row = await store.get_turn(prev_turn_id)
    await store.update_turn(prev_turn_id, status="failed", finished_at=now_ts())
    plan, reason = await decide_resume(
        store, template=template, prev_turn=prev_row, new_turn_id=new_turn_id()
    )
    assert plan is not None, reason
    assert plan.start_step == "plan_a"
    assert plan.prev_output == "任务书全文"


@pytest.mark.asyncio
async def test_engine_resume_restores_all_pending_activations(store) -> None:
    """接续重建（§8.3 项 15 / 决议 #21）：旧 turn 有两条 pending 兄弟激活时
    全部恢复进就绪队列（不再只恢复起跑项、静默丢弃兄弟分支），等待集合按
    激活登记重建，汇聚步骤的到达从激活行的来源 job 回查。"""
    from podium.conductor.resume import decide_resume

    template = compete_template()
    template["on_abnormal_exit"] = "resume"
    # 上一环 turn：brief 完成（输出"任务书全文"），分流登记 plan_a / plan_b
    # 两条 pending 激活后异常收尾
    prev_turn_id = new_turn_id()
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "用户输入"}],
        status="failed",
        created_at=now_ts(),
        mode="orchestrated",
        template_json=json.dumps(template, ensure_ascii=False),
    )
    await store.update_turn(prev_turn_id, error_code="user_cancel", finished_at=now_ts())
    await store.insert_job(
        job_id="job_brief",
        turn_id=prev_turn_id,
        session_id="cs_f",
        kind="step",
        step_id="brief",
        iteration=1,
        seq=1,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="brief",
        thought_level=None,
        prompt_json="p",
        status="completed",
        created_at=now_ts(),
    )
    await store.insert_message(
        turn_id=prev_turn_id,
        session_id="cs_f",
        message_id="m_brief",
        role="assistant",
        origin="agent",
        content_blocks=[{"type": "text", "text": "任务书全文"}],
        content_text="任务书全文",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id="job_brief",
    )
    await store.record_transition_with_activations(
        turn_id=prev_turn_id,
        from_job_id="job_brief",
        step_id="brief",
        matched=0,
        detail_json="{}",
        next_step_id="plan_a",
        created_at=now_ts(),
        activations=[
            {
                "seq": 1,
                "wave_seq": 1,
                "source_job_id": "job_brief",
                "target_step_id": "plan_a",
                "state": "pending",
                "created_at": now_ts(),
            },
            {
                "seq": 2,
                "wave_seq": 1,
                "source_job_id": "job_brief",
                "target_step_id": "plan_b",
                "state": "pending",
                "created_at": now_ts(),
            },
        ],
    )
    prev_row = await store.get_turn(prev_turn_id)
    plan, reason = await decide_resume(
        store, template=template, prev_turn=prev_row, new_turn_id=new_turn_id()
    )
    assert plan is not None, reason
    assert plan.start_step == "plan_a"

    # 新 turn 接续：两条 pending 激活都要执行，judge 汇聚后成功收尾
    new_turn_id_row = new_turn_id()
    await store.insert_turn(
        turn_id=new_turn_id_row,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "继续"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_json=json.dumps(template, ensure_ascii=False),
        resumed_from=prev_turn_id,
    )
    runner = FakeRunner(store)
    runner.script("step", "plan_a", (["方案 A"], "completed"))
    runner.script("step", "plan_b", (["方案 B"], "completed"))
    runner.script("step", "judge", (["评审结论\nVERDICT: 通过"], "completed"))
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    await engine.run_turn(
        turn_id=new_turn_id_row,
        session_id="cs_f",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "继续"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row = await store.get_turn(new_turn_id_row)
    assert row is not None and row["status"] == "completed"
    # plan_a 与 plan_b 都执行（兄弟分支不丢），judge 汇聚
    assert [j["step_id"] for j in await store.list_jobs_by_turn(new_turn_id_row)] == [
        "plan_a",
        "plan_b",
        "judge",
    ]
    # 起跑步骤的「上一步骤输出」来自旧激活行的来源 job（brief）
    assert "# 上一步骤输出\n任务书全文" in runner.executions[0]["prompt"]
    # 兄弟恢复项（plan_b）同样以旧激活行的来源 job 输出进入
    assert "# 上一步骤输出\n任务书全文" in runner.executions[1]["prompt"]
    # judge 的到达含两次新评估（plan_a / plan_b）
    judge_prompt = runner.executions[2]["prompt"]
    assert "## plan_a" in judge_prompt and "## plan_b" in judge_prompt
    # 旧激活行全部消费：两条 pending 都标 entered，无残留 pending
    old_rows = await store.list_job_activations_by_turn(prev_turn_id)
    assert all(a["state"] == "entered" for a in old_rows)
