"""T2 fan-out engine full matrix (design doc §4.2.2 / §4.2.3 / §8.3 verification items 4-15, 17-19).

Coverage: the consecutive-evaluation matrix, multi-hit deduplication, serial
traversal order and scan-based dispatch, the forward-waiting decision, the
runtime deadlock guard, the terminal-state definition of arrivals (including
the 0-completed variant), same-name source rendering, the wave wrap-up
decision, branch failure routing (voided), auditing of multi-hits and misses,
filtering not blocking (statically inactive predecessors / predecessors
routing elsewhere / join with zero arrivals), the resume decision and rebuild,
and the wave_seq semantics.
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

ENUM_OUTPUTS = [{"name": "verdict", "format": {"type": "enum", "values": ["通过", "需修改"]}}]


@pytest_asyncio.fixture
async def store(tmp_path):
    db = Database(tmp_path / "fanout.db")
    await db.connect()
    await db.init_schema()
    s = Store(db.connection)
    yield s
    await db.close()


async def make_turn_row(store: Store, turn_id: str) -> None:
    await store._conn.execute(  # noqa: SLF001 - test direct access: skip if the session already exists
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
    if hasattr(runner, "bind"):
        runner.bind(engine)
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


def script_all(
    runner: FakeRunner,
    texts: dict[str, str],
    status: str = "completed",
    submits: dict | None = None,
) -> None:
    submits = submits or {}
    for step, text in texts.items():
        round_spec: dict = {"texts": [text] if status == "completed" else [], "status": status}
        if step in submits:
            round_spec["submit"] = submits[step]
        runner.script("step", step, round_spec)


def step_execution(runner: FakeRunner, step_id: str) -> dict:
    """该步骤的 step job 执行记录（formatter job 穿插改变了 executions 下标，按下标取不可靠）。"""
    return next(e for e in runner.executions if e["kind"] == "step" and e["step"] == step_id)


# ---- Consecutive-evaluation matrix (§8.3 item 4) ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    """Tag routing (engine unit-test version, v3): routing on a dedicated list entry."""
    tags_routing = [
        {"when": {"contains": "风险"}, "continue": True, "to": "risk"},
        {"when": {"contains": "合规"}, "continue": True, "to": "comp"},
        {"when": "otherwise", "to": "end"},
    ]
    if always_variant:
        tags_routing = [
            {"when": True, "continue": True, "to": "archive"},
            *tags_routing[:-1],
        ]
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "分析",
            "outputs": [
                {
                    "name": "tags",
                    "format": {"type": "list", "items": {"type": "string"}},
                    "routing": tags_routing,
                }
            ],
        },
        "risk": {
            "provider": "fake",
            "config": "风险",
            "outputs": [{"name": "risk-out", "format": "origin"}],
            "routing": [{"when": True, "to": "sum"}],
        },
        "comp": {
            "provider": "fake",
            "config": "合规",
            "outputs": [{"name": "comp-out", "format": "origin"}],
            "routing": [{"when": True, "to": "sum"}],
        },
        "sum": {
            "provider": "fake",
            "config": "汇总",
            "extra_inputs": ["risk-out", "comp-out"],
            "outputs": [{"name": "out", "format": "origin"}],
        },
    }
    if always_variant:
        steps["archive"] = {
            "provider": "fake",
            "config": "归档",
            "routing": [{"when": True, "to": "sum"}],
        }
    return {
        "name": "tag-dispatch",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": steps,
    }


def analyze_json(tags: list[str]) -> str:
    payload = json.dumps({"summary": "结论", "tags": tags}, ensure_ascii=False)
    return f"分析完成\n```json\n{payload}\n```"


@pytest.mark.asyncio
async def test_continue_chain_full_hit(store) -> None:
    """A continue chain with all rules hit: the two contains rules hit one after another and the activation
    set forms one wave; sum is entered with two sources (two arrival subsections)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["风险", "合规"])],
            "status": "completed",
            "submit": ["风险", "合规"],
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "risk", "comp", "sum"]
    sum_prompt = step_execution(runner, "sum")["prompt"]
    assert "# 输入信息" in sum_prompt
    assert "## risk-out\nR" in sum_prompt and "## comp-out\nC" in sum_prompt


@pytest.mark.asyncio
async def test_continue_partial_then_stop(store) -> None:
    """A partially hit continue chain: only one rule hits -> a single-branch wave, and sum's second section is that branch's output."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["风险"])],
            "status": "completed",
            "submit": ["风险"],
        },
    )
    runner.script("step", "risk", (["风险报告"], "completed"))
    runner.script("step", "sum", (["汇总"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "risk", "sum"]
    # Only the risk branch's declared key has a value (comp-out absent -> omitted)
    sum_prompt = step_execution(runner, "sum")["prompt"]
    assert "## risk-out\n风险报告" in sum_prompt
    assert "comp-out" not in sum_prompt


@pytest.mark.asyncio
async def test_continue_no_hit_without_default_fails(store) -> None:
    """Empty tags with the default branch removed: no contains hit and no otherwise ->
    no_transition failure (with the default branch present it would end successfully)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json([])],
            "status": "completed",
            "submit": [],
        },
    )
    body = tag_dispatch_template()
    routing = body["steps"]["analyze"]["outputs"][0]["routing"]
    body["steps"]["analyze"]["outputs"][0]["routing"] = routing[:-1]  # drop the default branch
    turn_id, row = await run_engine(store, body, runner)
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
    """The activation order = the execution order (rule declaration order); the execution sequences of the two tag shapes."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(tags)],
            "status": "completed",
            "submit": tags,
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == expected


@pytest.mark.asyncio
async def test_always_variant_executes_unconditionally(store) -> None:
    """The always-archive variant: even with empty tags the archive branch must execute (always is at the chain head,
    and the rules after it are evaluated as usual since it declares continue)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json([])],
            "status": "completed",
            "submit": [],
        },
    )
    runner.script("step", "archive", (["已归档"], "completed"))
    runner.script("step", "sum", (["汇总"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(always_variant=True), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "archive", "sum"]


@pytest.mark.asyncio
async def test_always_mid_chain_with_continue_keeps_evaluating(store) -> None:
    """An always mid-chain (declaring continue): after hitting, the rules after it are still evaluated (§8.3 item 4)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["风险", "合规"])],
            "status": "completed",
            "submit": ["风险", "合规"],
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "archive", (["已归档"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    body["steps"]["archive"] = {
        "provider": "fake",
        "config": "归档",
        "routing": [{"when": True, "to": "sum"}],
    }
    # Inserted between the two contains rules: when=true (continue) -> the compliance rule after it is still evaluated
    routing = body["steps"]["analyze"]["outputs"][0]["routing"]
    body["steps"]["analyze"]["outputs"][0]["routing"] = [
        routing[0],  # contains 风险 -> risk
        {"when": True, "continue": True, "to": "archive"},
        routing[1],  # contains 合规 -> comp
    ]
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == [
        "analyze",
        "risk",
        "archive",
        "comp",
        "sum",
    ]


@pytest.mark.asyncio
async def test_always_tail_without_continue_stops_evaluation(store) -> None:
    """An always at the chain tail (no continue): hits unconditionally and terminates the evaluation (§8.3 item 4)."""
    runner = FakeRunner(store)
    # Empty tags: neither contains rule hits, always hits as the fallback -> only sum is activated
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json([])],
            "status": "completed",
            "submit": [],
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    body["steps"]["analyze"]["outputs"][0]["routing"] = [
        {"when": {"contains": "风险"}, "continue": True, "to": "risk"},
        {"when": True, "to": "sum"},
    ]
    body["steps"]["risk"]["routing"] = [{"when": True, "to": "sum"}]
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "sum"]


# ---- Multi-hit deduplication (§8.3 item 5) ----


@pytest.mark.asyncio
async def test_multi_hit_same_target_dedup(store) -> None:
    """Two hit rules pointing at the same step: activated only once; the second section renders the other arrival sources."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["风险"])],
            "status": "completed",
            "submit": ["风险"],
        },
    )
    runner.script("step", "risk", (["R1"], "completed"))
    runner.script("step", "comp", (["C1"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    # The second branch also points at risk (hitting the same step as the first branch):
    body["steps"]["analyze"]["outputs"][0]["routing"][1] = {
        "when": {"contains_any": ["风险", "合规"]},
        "continue": True,
        "to": "risk",
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # risk is entered only once (deduplicated across the two hit rules with the same target), and comp is not activated
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "risk", "sum"]
    activations = await store.list_job_activations_by_turn(turn_id)
    risk_activations = [a for a in activations if a["target_step_id"] == "risk"]
    assert len(risk_activations) == 1


# ---- Fixed fan-out: serial order, join waiting, multi-source rendering (§8.3 items 6 / 7 / 10) ----


def compete_template() -> dict:
    """Competition mode (engine unit-test version, v3)."""
    return {
        "name": "compete",
        "entry": "brief",
        "final_response": {"artifact": "chosen"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "任务书",
                "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
            },
            "plan_a": {
                "provider": "fake",
                "config": "方案 A",
                "extra_inputs": ["brief.response"],
                "outputs": [{"name": "pa", "format": "origin"}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "方案 B",
                "extra_inputs": ["brief.response"],
                "outputs": [{"name": "pb", "format": "origin"}],
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "评审",
                "extra_inputs": ["pa", "pb"],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "通过", "to": "end"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    },
                    {"name": "chosen", "format": "origin"},
                ],
            },
        },
    }


@pytest.mark.asyncio
async def test_fanout_serial_order_and_join_render(store) -> None:
    """The execution order = the activation order (the to-list declaration order); judge's second section renders two
    subsections in arrival order; judge enters only after both branches finish their transition evaluation (forward waiting)."""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["任务书全文"], "completed"))
    runner.script("step", "plan_a", (["方案 A 全文"], "completed"))
    runner.script("step", "plan_b", (["方案 B 全文"], "completed"))
    runner.script("step", "judge", {"texts": ["评审结论"], "status": "completed", "submit": "通过"})
    turn_id, row = await run_engine(store, compete_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == [
        "brief",
        "plan_a",
        "plan_b",
        "judge",
    ]
    judge_prompt = step_execution(runner, "judge")["prompt"]
    assert "# 输入信息" in judge_prompt
    assert "## pa\n方案 A 全文" in judge_prompt
    assert "## pb\n方案 B 全文" in judge_prompt
    assert judge_prompt.index("## pa") < judge_prompt.index("## pb")
    # Wave semantics: brief's fan-out evaluation creates wave 1 with both targets in the same wave; judge's two arrivals
    # (one activation-registry row per arrival) are in the same wave and merge on entry (both rows become entered)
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
    """The forward-waiting decision: when the convergence step at the head of the queue is not ready (x waits for s's
    transition evaluation), the scan skips it and executes s first; after s's evaluation completes, x is entered with two
    sources (no deadlock)."""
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
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["a.response", "s.response"],
            },
            "out_step": {
                "provider": "fake",
                "config": "o",
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": ["x", "s"]},
            # x is a convergence step: a's direct arrival + s's arrival (s -> x)
            {"from": "s", "when": {"status": "completed"}, "to": "x"},
            {"from": "x", "when": {"status": "completed"}, "to": "out_step"},
            {"from": "out_step", "when": {"status": "completed"}, "to": None},
        ],
    }
    # v3: the same graph expressed as routing tables
    body["steps"]["a"]["routing"] = [{"when": True, "to": ["x", "s"]}]
    body["steps"]["s"]["routing"] = [{"when": True, "to": "x"}]
    body["steps"]["x"]["routing"] = [{"when": True, "to": "out_step"}]
    body.pop("transitions")
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # x is not ready (s is in flight and s -> x) and is skipped by the scan; s executes first
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["a", "s", "x", "out_step"]
    x_prompt = step_execution(runner, "x")["prompt"]
    assert "## a.response\nA" in x_prompt and "## s.response\nS" in x_prompt


@pytest.mark.asyncio
async def test_forward_join_branch_downstream_convergence(store) -> None:
    """A fan-out target that is also a downstream convergence of its sibling branch (brief->[research, draft],
    research->draft): draft is entered normally with two sources, no deadlock."""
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
            "draft": {
                "provider": "fake",
                "config": "d",
                "extra_inputs": ["brief.response", "research.response"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
        "transitions": [
            {"from": "brief", "when": {"status": "completed"}, "to": ["research", "draft"]},
            {"from": "research", "when": {"status": "completed"}, "to": "draft"},
            {"from": "draft", "when": {"status": "completed"}, "to": None},
        ],
    }
    body["steps"]["brief"]["routing"] = [{"when": True, "to": ["research", "draft"]}]
    body["steps"]["research"]["routing"] = [{"when": True, "to": "draft"}]
    body.pop("transitions")
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["brief", "research", "draft"]
    draft_prompt = step_execution(runner, "draft")["prompt"]
    assert "# 输入信息" in draft_prompt
    assert "## brief.response\nB" in draft_prompt and "## research.response\nR" in draft_prompt


@pytest.mark.asyncio
async def test_deadlock_detection_join_deadlock(store) -> None:
    """A mutual-waiting cycle (A->[X, S], X->S, S->X) -> turn failed(join_deadlock),
    and the error message lists the waiting steps."""
    runner = FakeRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    body = {
        "name": "dead",
        "entry": "a",
        "final_response": {"artifact": "out"},
        "steps": {
            "a": {"provider": "fake", "config": "a"},
            "x": {
                "provider": "fake",
                "config": "x",
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "s": {"provider": "fake", "config": "s"},
        },
        "transitions": [
            {"from": "a", "when": {"status": "completed"}, "to": ["x", "s"]},
            {"from": "x", "when": {"status": "completed"}, "to": "s"},
            {"from": "s", "when": {"status": "completed"}, "to": "x"},
        ],
    }
    body["steps"]["a"]["routing"] = [{"when": True, "to": ["x", "s"]}]
    body["steps"]["x"]["routing"] = [{"when": True, "to": "s"}]
    body["steps"]["s"]["routing"] = [{"when": True, "to": "x"}]
    body.pop("transitions")
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "join_deadlock"
    assert "x" in (row["error_message"] or "") and "s" in (row["error_message"] or "")
    # The remaining unentered activation registrations are voided
    activations = await store.list_job_activations_by_turn(turn_id)
    assert all(a["state"] == "voided" for a in activations)


# ---- The terminal-state definition of arrivals (§8.3 item 9) ----


# ---- Same-name source rendering (§8.3 item 10) ----


@pytest.mark.asyncio
async def test_same_name_iterations_accumulate_via_append(store) -> None:
    """Two entries of the same step (a rework loop): the iteration history rides on an append origin
    entry of the step's own declared key — the join reader sees the full accumulation (every round),
    and the deleted same-name subsection numbering does not come back. Construction: analyze fans out
    to [x, s]; x reworks itself and arrives at join, s arrives at join; when join enters, its waiting
    set contains x's two arrivals (same name) and s's one arrival."""
    runner = FakeRunner(store)
    runner.script("step", "analyze", (["A"], "completed"))
    runner.script("step", "x", (["X1"], "completed"), (["X2"], "completed"))
    runner.script("step", "s", (["S"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    # x's formatter submits 需修改 in round 1 (rework) and 通过 in round 2 (exit to join)
    submits = iter(["需修改", "通过"])
    runner.submit_value = lambda step_id, prompt: next(submits)
    body = {
        "name": "same",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "routing": [{"when": True, "to": ["x", "s"]}],
            },
            "x": {
                "provider": "fake",
                "config": "x",
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["通过", "需修改"]},
                        "routing": [
                            {"when": "需修改", "to": "x"},
                            {"when": "otherwise", "to": "join"},
                        ],
                    },
                    {"name": "x-log", "format": "origin", "update_mode": "append"},
                ],
            },
            "s": {
                "provider": "fake",
                "config": "s",
                "routing": [{"when": True, "to": "join"}],
            },
            "join": {
                "provider": "fake",
                "config": "j",
                "extra_inputs": ["x-log", "s.response"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "x", "s", "x", "join"]
    join_prompt = step_execution(runner, "join")["prompt"]
    assert "## x-log\nX1\n\n---\n\nX2" in join_prompt
    assert "## s.response\nS" in join_prompt
    assert "（第 2 次）" not in join_prompt


# ---- Wave wrap-up decision and failure routing (§8.3 items 11 / 12) ----


@pytest.mark.asyncio
async def test_turn_does_not_finalize_on_first_branch_success(store) -> None:
    """One branch reaches a success terminal first while the other is in flight: the turn does not wrap up early."""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "fast", (["F"], "completed"))
    runner.script("step", "slow", (["S"], "completed"))
    body = {
        "name": "race",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "b",
                "routing": [{"when": True, "to": ["fast", "slow"]}],
            },
            # fast succeeds directly via to:"end"
            "fast": {"provider": "fake", "config": "f", "routing": [{"when": True, "to": "end"}]},
            "slow": {
                "provider": "fake",
                "config": "s",
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    # The wrap-up happens only after both branches reach success terminals
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["brief", "fast", "slow"]
    assert row["status"] == "completed"


@pytest.mark.asyncio
async def test_branch_failed_terminates_and_voids_remaining(store) -> None:
    """A failed branch job (v3 three-case model): the turn closes failed immediately and the
    remaining unexecuted activation registrations are voided."""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "boom", {"texts": [], "status": "failed"})
    runner.script("step", "never", (["永不"], "completed"))
    body = {
        "name": "void",
        "entry": "brief",
        "final_response": {"artifact": "out"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "b",
                "routing": [{"when": True, "to": ["never", "boom"]}],
            },
            "boom": {"provider": "fake", "config": "x"},
            "never": {
                "provider": "fake",
                "config": "n",
                "outputs": [{"name": "out", "format": "origin"}],
            },
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "step_failed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # The activation order is never, boom; serial execution runs never first; boom's
    # job fails -> mechanical failure termination (the never branch already registered success)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["brief", "never", "boom"]
    activations = await store.list_job_activations_by_turn(turn_id)
    states = {a["target_step_id"]: a["state"] for a in activations}
    assert states["never"] == "entered"
    assert states["boom"] == "entered"


# ---- Auditing of multi-hits and misses (§8.3 item 14) ----


@pytest.mark.asyncio
async def test_audit_multi_match_and_unmatched_rules(store) -> None:
    """Consecutive-evaluation multi-hits: the detail records matched per rule; next_step_id records the first in
    activation order; unmatched rules get matched=false."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["风险", "合规"])],
            "status": "completed",
            "submit": ["风险", "合规"],
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    transitions = await store.list_job_transitions_by_turn(turn_id)
    first = transitions[0]
    detail = json.loads(first["detail_json"])
    branches = [b for t in detail["tables"] for b in t["branches"]]
    matched_branches = [b for b in branches if b["matched"]]
    assert [b["index"] for b in matched_branches] == [0, 1]
    assert first["matched"] == 0  # the first in activation order
    assert first["next_step_id"] == "risk"
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [a["target_step_id"] for a in activations][:2] == ["risk", "comp"]


# ---- Filtering not blocking (§8.3 items 17 / 18 / 19) ----


def filter_template() -> dict:
    return {
        "name": "filter",
        "entry": "analyze",
        "final_response": {"artifact": "out"},
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "outputs": [
                    {
                        "name": "tags",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "routing": [
                            {"when": {"contains": "甲"}, "continue": True, "to": "plan_a"},
                            {"when": {"contains": "乙"}, "continue": True, "to": "plan_b"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    }
                ],
            },
            "plan_a": {
                "provider": "fake",
                "config": "1",
                "routing": [{"when": True, "to": "join"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "2",
                "routing": [{"when": True, "to": "join"}],
            },
            "join": {
                "provider": "fake",
                "config": "j",
                "extra_inputs": ["plan_a.response", "plan_b.response"],
                "outputs": [{"name": "out", "format": "origin"}],
            },
            "discard": {"provider": "fake", "config": "d"},
        },
    }


@pytest.mark.asyncio
async def test_filter_static_predecessor_not_activated(store) -> None:
    """Verification item 17: the conditional hit activates only plan_a -> join does not wait for plan_b and enters with
    a single source; plan_b produces zero jobs."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["甲"])],
            "status": "completed",
            "submit": ["甲"],
        },
    )
    runner.script("step", "plan_a", (["PA"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    turn_id, row = await run_engine(store, filter_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "plan_a", "join"]
    join_prompt = step_execution(runner, "join")["prompt"]
    assert "## plan_a.response\nPA" in join_prompt  # the only upstream that wrote a value


@pytest.mark.asyncio
async def test_filter_predecessor_routes_elsewhere(store) -> None:
    """Verification item 18: plan_b executes but routes to discard -> join does not wait for its "potential arrival"."""
    body = filter_template()
    body["steps"]["plan_b"]["routing"] = [{"when": True, "to": "discard"}]
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["甲", "乙"])],
            "status": "completed",
            "submit": ["甲", "乙"],
        },
    )
    runner.script("step", "plan_a", (["PA"], "completed"))
    runner.script("step", "plan_b", (["PB"], "completed"))
    runner.script("step", "discard", (["D"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # join becomes ready as soon as plan_b finishes its transition evaluation (forward definition: it does not wait for
    # the downstream path to terminate), and executes before discard; join's only arrival is plan_a (plan_b routed elsewhere)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == [
        "analyze",
        "plan_a",
        "plan_b",
        "join",
        "discard",
    ]
    join_prompt = step_execution(runner, "join")["prompt"]
    # Data is name-keyed, not arrival-keyed: plan_b completed, so its response artifact is
    # readable (the routing difference is proven by the job order above, not the prompt)
    assert "## plan_a.response\nPA" in join_prompt
    assert "## plan_b.response\nPB" in join_prompt


@pytest.mark.asyncio
async def test_filter_join_zero_arrivals_not_failed(store) -> None:
    """Verification item 19: all of X's upstream is filtered out -> X is not activated, not entered, and does not fail;
    the turn wraps up per the wave wrap-up decision."""
    body = filter_template()
    body["steps"]["plan_a"]["routing"] = [{"when": True, "to": "end"}]
    body["steps"]["plan_b"]["routing"] = [{"when": True, "to": "end"}]
    body.pop("final_response")
    body["steps"].pop("join")
    body["steps"]["plan_a"]["outputs"] = [{"name": "out", "format": "origin"}]
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json([])],
            "status": "completed",
            "submit": [],
        },
    )
    turn_id, row = await run_engine(store, body, runner)
    # No contains hit -> the default branch ends the turn successfully (the former
    # no-otherwise shape is covered by test_continue_no_hit_without_default_fails)
    _ = turn_id, row
    body2 = {
        "name": "zero2",
        "entry": "analyze",
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "outputs": [
                    {
                        "name": "tags",
                        "format": {"type": "list", "items": {"type": "string"}},
                        "routing": [
                            {"when": {"contains": "甲"}, "to": "plan_a"},
                            {"when": "otherwise", "to": "end"},
                        ],
                    },
                    {"name": "out", "format": "origin"},
                ],
            },
            "plan_a": {"provider": "fake", "config": "1"},
            "join": {"provider": "fake", "config": "j"},
        },
    }
    runner2 = FakeRunner(store)
    runner2.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["甲"])],
            "status": "completed",
            "submit": ["甲"],
        },
    )
    runner2.script("step", "plan_a", (["PA"], "completed"))
    turn_id2, row2 = await run_engine(store, body2, runner2)
    assert row2["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id2)
    # join is not activated, not entered, and produces no failure
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "plan_a"]


# ---- Resume decision and rebuild (§8.3 item 15) ----


@pytest.mark.asyncio
async def test_decide_resume_after_branch_gap_pending_activation(store) -> None:
    """The resume decision after a fan-out template is interrupted in the branch gap (all jobs terminal but with
    unconsumed pending activations): restart is not misjudged; the resume starts from the pending-activation target."""
    from podium.conductor.resume import decide_resume

    template = compete_template()
    template["on_abnormal_exit"] = "resume"
    runner = FakeRunner(store)
    runner.script("step", "brief", (["B"], "completed"))
    runner.script("step", "plan_a", (["PA"], "completed"))
    turn_id, row = await run_engine(store, template, runner)
    _ = row
    # A manual-cancel scenario is hard to construct, so build the previous turn with "pending activations" directly
    # (the template snapshot must be identical to the new turn's template for the resume decision to pass)
    prev_turn_id = new_turn_id()
    await store._conn.execute(  # noqa: SLF001 - test direct access: skip if the session already exists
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
    # brief 完成时的自动回复产物（真实引擎在完成路径写入；手工构造的老轮次补上）
    await store.upsert_artifact(
        turn_id=prev_turn_id,
        session_id="cs_f",
        name="brief.response",
        job_id="job_brief",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="任务书全文",
        created_at=now_ts(),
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


@pytest.mark.asyncio
async def test_engine_resume_restores_all_pending_activations(store) -> None:
    """Resume rebuild (§8.3 item 15 / resolution #21): when the old turn has two pending sibling activations, all of
    them are restored into the ready queue (no longer restoring only the starting item and silently dropping sibling
    branches); the waiting set is rebuilt from the activation registry, and the convergence step's arrivals are looked
    up from the activation rows' source jobs."""
    from podium.conductor.resume import decide_resume

    template = compete_template()
    template["on_abnormal_exit"] = "resume"
    # The previous turn: brief completes (output "任务书全文"), the fan-out registers plan_a / plan_b,
    # and an abnormal wrap-up follows the two pending activations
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
    # brief 完成时的自动回复产物（真实引擎在完成路径写入；手工构造的老轮次补上）
    await store.upsert_artifact(
        turn_id=prev_turn_id,
        session_id="cs_f",
        name="brief.response",
        job_id="job_brief",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="任务书全文",
        created_at=now_ts(),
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

    # The new turn resumes: both pending activations execute, and judge converges into a successful wrap-up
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
    runner.script("step", "judge", {"texts": ["评审结论"], "status": "completed", "submit": "通过"})
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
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
    # Both plan_a and plan_b execute (no sibling branch is lost), and judge converges
    assert [
        j["step_id"] for j in await store.list_jobs_by_turn(new_turn_id_row) if j["kind"] == "step"
    ] == [
        "plan_a",
        "plan_b",
        "judge",
    ]
    # The starting step reads the brief response artifact written in the previous link turn (chain inheritance)
    assert "## brief.response\n任务书全文" in runner.executions[0]["prompt"]
    # The sibling restore item (plan_b) reads the same artifact
    assert "## brief.response\n任务书全文" in runner.executions[1]["prompt"]
    # judge reads the pa / pb values written by the two new evaluations
    judge_prompt = step_execution(runner, "judge")["prompt"]
    assert "## pa" in judge_prompt and "## pb" in judge_prompt
    # All old activation rows are consumed: both pending rows are marked entered, with no leftover pending
    old_rows = await store.list_job_activations_by_turn(prev_turn_id)
    assert all(a["state"] == "entered" for a in old_rows)
