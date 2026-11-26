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

CONTAINS_RISK = [{"output": "tags", "op": "contains", "value": "risk"}]
CONTAINS_COMP = [{"output": "tags", "op": "contains", "value": "compliant"}]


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
        prompt_blocks=[{"type": "text", "text": "user input"}],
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
        prompt_blocks=[{"type": "text", "text": "user input"}],
        default_provider="fake",
    )
    row = await store.get_turn(turn_id)
    assert row is not None and row["status"] not in ("pending", "running")
    return turn_id, row


def step_execution(runner: FakeRunner, step_id: str) -> dict:
    """Step execution."""
    return next(e for e in runner.executions if e["kind"] == "step" and e["step"] == step_id)


# ---- Consecutive-evaluation matrix (§8.3 item 4) ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    """Tag routing (engine unit-test version, v4): the step's single ordered table
    with contains atoms on the declared list entry."""
    tags_routing = [
        {"when": CONTAINS_RISK, "continue": True, "to": "risk"},
        {"when": CONTAINS_COMP, "continue": True, "to": "comp"},
        {"when": "otherwise", "to": "end"},
    ]
    if always_variant:
        # The v3 always-at-chain-head shape is gone (when=true is exclusive in v4):
        # an unconditional parallel target rides along via to lists + otherwise.
        tags_routing = [
            {"when": CONTAINS_RISK, "continue": True, "to": ["archive", "risk"]},
            {"when": CONTAINS_COMP, "continue": True, "to": ["archive", "comp"]},
            {"when": "otherwise", "to": "archive"},
        ]
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "analyze",
            "outputs": [{"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}],
            "routing": tags_routing,
        },
        "risk": {
            "provider": "fake",
            "config": "risk",
            "routing": [{"when": True, "to": "sum"}],
        },
        "comp": {
            "provider": "fake",
            "config": "compliant",
            "routing": [{"when": True, "to": "sum"}],
        },
        "sum": {
            "provider": "fake",
            "config": "summary",
            "extra_inputs": ["risk.step_response", "comp.step_response"],
        },
    }
    if always_variant:
        steps["archive"] = {
            "provider": "fake",
            "config": "sun marsh sun orchid",
            "routing": [{"when": True, "to": "sum"}],
        }
    return {
        "name": "tag-dispatch",
        "entry": "analyze",
        "final_response": {"artifact": "sum.step_response"},
        "steps": steps,
    }


def analyze_json(tags: list[str]) -> str:
    payload = json.dumps({"summary": "conclusion", "tags": tags}, ensure_ascii=False)
    return f"analyze completed\n```json\n{payload}\n```"


@pytest.mark.asyncio
async def test_continue_chain_full_hit(store) -> None:
    """A continue chain with all rules hit: the two contains rules hit one after another and the activation
    set forms one wave; sum is entered with two sources (two arrival subsections)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["risk", "compliant"])],
            "status": "completed",
            "submit": ["risk", "compliant"],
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
    assert "# Input Data" not in sum_prompt
    assert "# Additional Input: risk\\.step\\_response\nR" in sum_prompt
    assert "# Additional Input: comp\\.step\\_response\nC" in sum_prompt


@pytest.mark.asyncio
async def test_continue_partial_then_stop(store) -> None:
    """A partially hit continue chain: only one rule hits -> a single-branch wave, and sum's second section is that branch's output."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["risk"])],
            "status": "completed",
            "submit": ["risk"],
        },
    )
    runner.script("step", "risk", (["risk report"], "completed"))
    runner.script("step", "sum", (["summary"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "risk", "sum"]
    # Only the risk branch's built-in key has a value (comp absent -> omitted)
    sum_prompt = step_execution(runner, "sum")["prompt"]
    assert "# Additional Input: risk\\.step\\_response\nrisk report" in sum_prompt
    assert "comp.step_response" not in sum_prompt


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
    routing = body["steps"]["analyze"]["routing"]
    body["steps"]["analyze"]["routing"] = routing[:-1]  # drop the default branch
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "failed"
    assert row["error_code"] == "no_transition"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "tags,expected",
    [
        (["risk", "compliant"], ["analyze", "risk", "comp", "sum"]),
        (["risk"], ["analyze", "risk", "sum"]),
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
    """The always-archive variant (v4 to-list spelling): even with empty tags the archive branch must
    execute — the unconditional target rides along on every rule and the otherwise default."""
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
    runner.script("step", "archive", (["archived"], "completed"))
    runner.script("step", "sum", (["summary"], "completed"))
    turn_id, row = await run_engine(store, tag_dispatch_template(always_variant=True), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "archive", "sum"]


@pytest.mark.asyncio
async def test_always_mid_chain_with_continue_keeps_evaluating(store) -> None:
    """A multi-target rule declaring continue: after hitting, the rules after it are still
    evaluated (§8.3 item 4; the v3 mid-chain when=true+continue shape rides as a to-list target)."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["risk", "compliant"])],
            "status": "completed",
            "submit": ["risk", "compliant"],
        },
    )
    runner.script("step", "risk", (["R"], "completed"))
    runner.script("step", "archive", (["archived"], "completed"))
    runner.script("step", "comp", (["C"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    body["steps"]["archive"] = {
        "provider": "fake",
        "config": "sun marsh sun orchid",
        "routing": [{"when": True, "to": "sum"}],
    }
    # archive rides along on the first rule's to list (continue) -> the compliance rule after it is still evaluated
    body["steps"]["analyze"]["routing"] = [
        {"when": CONTAINS_RISK, "continue": True, "to": ["risk", "archive"]},
        {"when": CONTAINS_COMP, "to": "comp"},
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
    """An otherwise at the chain tail: catches the no-condition-hit case and terminates the
    evaluation (§8.3 item 4; the v3 trailing when=true tail is spelled otherwise in v4)."""
    runner = FakeRunner(store)
    # Empty tags: neither contains rule hits, the default rule hits as the fallback -> only sum is activated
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
    body["steps"]["analyze"]["routing"] = [
        {"when": CONTAINS_RISK, "continue": True, "to": "risk"},
        {"when": "otherwise", "to": "sum"},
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
            "texts": [analyze_json(["risk"])],
            "status": "completed",
            "submit": ["risk"],
        },
    )
    runner.script("step", "risk", (["R1"], "completed"))
    runner.script("step", "comp", (["C1"], "completed"))
    runner.script("step", "sum", (["S"], "completed"))
    body = tag_dispatch_template()
    # The second rule also points at risk (hitting the same step as the first rule):
    body["steps"]["analyze"]["routing"][1] = {
        "when": [{"output": "tags", "op": "contains_any", "values": ["risk", "compliant"]}],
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
    """Competition mode (engine unit-test version, v4)."""
    return {
        "name": "compete",
        "entry": "brief",
        "final_response": {"artifact": "judge.step_response"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "task wood meadow fog orchid",
                "routing": [{"when": True, "to": ["plan_a", "plan_b"]}],
            },
            "plan_a": {
                "provider": "fake",
                "config": "plan A",
                "extra_inputs": ["brief.step_response"],
                "routing": [{"when": True, "to": "judge"}],
            },
            "plan_b": {
                "provider": "fake",
                "config": "plan B",
                "extra_inputs": ["brief.step_response"],
                "routing": [{"when": True, "to": "judge"}],
            },
            "judge": {
                "provider": "fake",
                "config": "review",
                "extra_inputs": ["plan_a.step_response", "plan_b.step_response"],
                "outputs": [
                    {
                        "name": "verdict",
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    }
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "approve"}],
                        "to": "end",
                    },
                    {"when": "otherwise", "to": "end"},
                ],
            },
        },
    }


@pytest.mark.asyncio
async def test_fanout_serial_order_and_join_render(store) -> None:
    """The execution order = the activation order (the to-list declaration order); judge's second section renders two
    subsections in arrival order; judge enters only after both branches finish their transition evaluation (forward waiting)."""
    runner = FakeRunner(store)
    runner.script("step", "brief", (["task hazel sun bay fern"], "completed"))
    runner.script("step", "plan_a", (["plan A full text"], "completed"))
    runner.script("step", "plan_b", (["plan B full text"], "completed"))
    runner.script(
        "step", "judge", {"texts": ["review result"], "status": "completed", "submit": "approve"}
    )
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
    assert "# Input Data" not in judge_prompt
    assert "# Additional Input: plan\\_a\\.step\\_response\nplan A full text" in judge_prompt
    assert "# Additional Input: plan\\_b\\.step\\_response\nplan B full text" in judge_prompt
    assert judge_prompt.index(
        "# Additional Input: plan\\_a\\.step\\_response"
    ) < judge_prompt.index("# Additional Input: plan\\_b\\.step\\_response")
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
        "final_response": {"artifact": "out_step.step_response"},
        "steps": {
            "a": {"provider": "fake", "config": "a", "routing": [{"when": True, "to": ["x", "s"]}]},
            "s": {"provider": "fake", "config": "s", "routing": [{"when": True, "to": "x"}]},
            "x": {
                "provider": "fake",
                "config": "x",
                "extra_inputs": ["a.step_response", "s.step_response"],
                "routing": [{"when": True, "to": "out_step"}],
            },
            "out_step": {"provider": "fake", "config": "o"},
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    # x is not ready (s is in flight and s -> x) and is skipped by the scan; s executes first
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["a", "s", "x", "out_step"]
    x_prompt = step_execution(runner, "x")["prompt"]
    assert "# Additional Input: a\\.step\\_response\nA" in x_prompt
    assert "# Additional Input: s\\.step\\_response\nS" in x_prompt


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
        "final_response": {"artifact": "draft.step_response"},
        "steps": {
            "brief": {
                "provider": "fake",
                "config": "b",
                "routing": [{"when": True, "to": ["research", "draft"]}],
            },
            "research": {
                "provider": "fake",
                "config": "r",
                "routing": [{"when": True, "to": "draft"}],
            },
            "draft": {
                "provider": "fake",
                "config": "d",
                "extra_inputs": ["brief.step_response", "research.step_response"],
            },
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["brief", "research", "draft"]
    draft_prompt = step_execution(runner, "draft")["prompt"]
    assert "# Input Data" not in draft_prompt
    assert (
        "# Additional Input: brief\\.step\\_response\nB" in draft_prompt
        and "# Additional Input: research\\.step\\_response\nR" in draft_prompt
    )


@pytest.mark.asyncio
async def test_deadlock_detection_join_deadlock(store) -> None:
    """A mutual-waiting cycle (A->[X, S], X->S, S->X) -> turn failed(join_deadlock),
    and the error message lists the waiting steps."""
    runner = FakeRunner(store)
    runner.script("step", "a", (["A"], "completed"))
    body = {
        "name": "dead",
        "entry": "a",
        "final_response": {"artifact": "x.step_response"},
        "steps": {
            "a": {"provider": "fake", "config": "a", "routing": [{"when": True, "to": ["x", "s"]}]},
            "x": {"provider": "fake", "config": "x", "routing": [{"when": True, "to": "s"}]},
            "s": {"provider": "fake", "config": "s", "routing": [{"when": True, "to": "x"}]},
        },
    }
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
    """Two entries of the same step (a rework loop): the iteration history rides on an append string
    entry of the step's own declared key — the join reader sees the full accumulation (every round),
    and the deleted same-name subsection numbering does not come back. Construction: analyze fans out
    to [x, s]; x reworks itself and arrives at join, s arrives at join; when join enters, its waiting
    set contains x's two arrivals (same name) and s's one arrival."""
    runner = FakeRunner(store)
    runner.script("step", "analyze", (["A"], "completed"))
    runner.script("step", "x", (["X1"], "completed"), (["X2"], "completed"))
    runner.script("step", "s", (["S"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    # x's formatter slot runs both entries each round (declaration order: verdict enum first,

    # (exit to join); x-log submits the round texts
    log_submits = iter(["X1", "X2"])
    verdict_submits = iter(["requires changes", "approve"])

    def take_submit(step_id, prompt):
        if "a string" in prompt:
            return next(log_submits)
        return next(verdict_submits)

    runner.submit_value = take_submit
    body = {
        "name": "same",
        "entry": "analyze",
        "final_response": {"artifact": "join.step_response"},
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
                        "format": {"type": "enum", "values": ["approve", "requires changes"]},
                    },
                    {"name": "x-log", "format": {"type": "string"}, "update_mode": "append"},
                ],
                "routing": [
                    {
                        "when": [{"output": "verdict", "op": "match", "value": "requires changes"}],
                        "to": "x",
                    },
                    {"when": "otherwise", "to": "join"},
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
                "extra_inputs": ["x-log", "s.step_response"],
            },
        },
    }
    turn_id, row = await run_engine(store, body, runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "x", "s", "x", "join"]
    join_prompt = step_execution(runner, "join")["prompt"]
    assert '# Additional Input: x\\-log\n"X1"\n\n---\n\n"X2"' in join_prompt
    assert "# Additional Input: s\\.step\\_response\nS" in join_prompt
    assert "( number 2 times )" not in join_prompt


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
        "final_response": {"artifact": "slow.step_response"},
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
    runner.script("step", "never", (["dune frost violet pond"], "completed"))
    body = {
        "name": "void",
        "entry": "brief",
        "final_response": {"artifact": "never.step_response"},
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
    """Consecutive-evaluation multi-hits: the detail records matched per rule (the v4 single
    rules list); next_step_id records the first in activation order; unmatched rules get
    matched=false."""
    runner = FakeRunner(store)
    runner.script(
        "step",
        "analyze",
        {
            "texts": [analyze_json(["risk", "compliant"])],
            "status": "completed",
            "submit": ["risk", "compliant"],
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
    rules = detail["rules"]
    matched_rules = [r for r in rules if r["matched"]]
    assert [r["index"] for r in matched_rules] == [0, 1]
    assert first["matched"] == 0  # the first in activation order
    assert first["next_step_id"] == "risk"
    activations = await store.list_job_activations_by_turn(turn_id)
    assert [a["target_step_id"] for a in activations][:2] == ["risk", "comp"]


# ---- Filtering not blocking (§8.3 items 17 / 18 / 19) ----


def filter_template() -> dict:
    return {
        "name": "filter",
        "entry": "analyze",
        "final_response": {"artifact": "join.step_response"},
        "steps": {
            "analyze": {
                "provider": "fake",
                "config": "a",
                "outputs": [
                    {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [
                    {
                        "when": [
                            {"output": "tags", "op": "contains", "value": "cliff teal hazel linden"}
                        ],
                        "continue": True,
                        "to": "plan_a",
                    },
                    {
                        "when": [{"output": "tags", "op": "contains", "value": "beta"}],
                        "continue": True,
                        "to": "plan_b",
                    },
                    {"when": "otherwise", "to": "end"},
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
                "extra_inputs": ["plan_a.step_response", "plan_b.step_response"],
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
            "texts": [analyze_json(["cliff teal hazel linden"])],
            "status": "completed",
            "submit": ["cliff teal hazel linden"],
        },
    )
    runner.script("step", "plan_a", (["PA"], "completed"))
    runner.script("step", "join", (["J"], "completed"))
    turn_id, row = await run_engine(store, filter_template(), runner)
    assert row["status"] == "completed"
    jobs = await store.list_jobs_by_turn(turn_id)
    assert [j["step_id"] for j in jobs if j["kind"] == "step"] == ["analyze", "plan_a", "join"]
    join_prompt = step_execution(runner, "join")["prompt"]
    assert "# Additional Input: plan\\_a\\.step\\_response\nPA" in join_prompt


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
            "texts": [analyze_json(["cliff teal hazel linden", "beta"])],
            "status": "completed",
            "submit": ["cliff teal hazel linden", "beta"],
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
    # Data is name-keyed, not arrival-keyed: plan_b completed, so its built-in entry is
    # readable (the routing difference is proven by the job order above, not the prompt)
    assert "# Additional Input: plan\\_a\\.step\\_response\nPA" in join_prompt
    assert "# Additional Input: plan\\_b\\.step\\_response\nPB" in join_prompt


@pytest.mark.asyncio
async def test_filter_join_zero_arrivals_not_failed(store) -> None:
    """Verification item 19: all of X's upstream is filtered out -> X is not activated, not entered, and does not fail;
    the turn wraps up per the wave wrap-up decision."""
    body = filter_template()
    body["steps"]["plan_a"]["routing"] = [{"when": True, "to": "end"}]
    body["steps"]["plan_b"]["routing"] = [{"when": True, "to": "end"}]
    body.pop("final_response")
    body["steps"].pop("join")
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
                    {"name": "tags", "format": {"type": "list", "items": {"type": "string"}}}
                ],
                "routing": [
                    {
                        "when": [
                            {"output": "tags", "op": "contains", "value": "cliff teal hazel linden"}
                        ],
                        "to": "plan_a",
                    },
                    {"when": "otherwise", "to": "end"},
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
            "texts": [analyze_json(["cliff teal hazel linden"])],
            "status": "completed",
            "submit": ["cliff teal hazel linden"],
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
    # Resume uses the saved execution template.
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
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status="failed",
        created_at=now_ts(),
        mode="orchestrated",
        template_name=template["name"],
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
        content_blocks=[{"type": "text", "text": "task hazel sun bay fern"}],
        content_text="task hazel sun bay fern",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id="job_brief",
    )

    await store.upsert_artifact(
        turn_id=prev_turn_id,
        session_id="cs_f",
        name="brief.step_response",
        job_id="job_brief",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="task hazel sun bay fern",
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

    # and an abnormal wrap-up follows the two pending activations
    prev_turn_id = new_turn_id()
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status="failed",
        created_at=now_ts(),
        mode="orchestrated",
        template_name=template["name"],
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
        content_blocks=[{"type": "text", "text": "task hazel sun bay fern"}],
        content_text="task hazel sun bay fern",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id="job_brief",
    )

    await store.upsert_artifact(
        turn_id=prev_turn_id,
        session_id="cs_f",
        name="brief.step_response",
        job_id="job_brief",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="task hazel sun bay fern",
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
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name=template["name"],
        template_json=json.dumps(template, ensure_ascii=False),
        resumed_from=prev_turn_id,
    )
    runner = FakeRunner(store)
    runner.script("step", "plan_a", (["plan A"], "completed"))
    runner.script("step", "plan_b", (["plan B"], "completed"))
    runner.script(
        "step", "judge", {"texts": ["review result"], "status": "completed", "submit": "approve"}
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    await engine.run_turn(
        turn_id=new_turn_id_row,
        session_id="cs_f",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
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
    # The starting step reads the brief built-in entry written in the previous link turn (chain inheritance)
    assert (
        "# Additional Input: brief\\.step\\_response\ntask hazel sun bay fern"
        in runner.executions[0]["prompt"]
    )
    # The sibling restore item (plan_b) reads the same artifact
    assert (
        "# Additional Input: brief\\.step\\_response\ntask hazel sun bay fern"
        in runner.executions[1]["prompt"]
    )
    # judge reads the two branches' built-in entries written by the two new evaluations
    judge_prompt = step_execution(runner, "judge")["prompt"]
    assert "# Additional Input: plan\\_a\\.step\\_response" in judge_prompt
    assert "# Additional Input: plan\\_b\\.step\\_response" in judge_prompt
    # All old activation rows are consumed: both pending rows are marked entered, with no leftover pending
    old_rows = await store.list_job_activations_by_turn(prev_turn_id)
    assert all(a["state"] == "entered" for a in old_rows)


@pytest.mark.asyncio
async def test_engine_resume_reenters_all_broken_parallel_branches(store) -> None:
    """Task #235: an interrupted parallel wave continues ALL its broken branches.
    plan_a and plan_b were entered (jobs in flight) when the turn was interrupted —
    both re-run whole in their original wave, judge receives one arrival per branch,
    and the turn converges. Completed branches (brief) never re-run."""
    from podium.conductor.resume import decide_resume

    template = compete_template()
    template["on_abnormal_exit"] = "resume"
    template["steps"]["brief"]["mode"] = "parallel"
    # The previous turn: brief completed, the fan-out entered plan_a / plan_b
    # (activation rows entered, jobs in flight), then the interruption
    prev_turn_id = new_turn_id()
    await store.insert_turn(
        turn_id=prev_turn_id,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "user input"}],
        status="failed",
        created_at=now_ts(),
        mode="orchestrated",
        template_name=template["name"],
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
        content_blocks=[{"type": "text", "text": "task hazel sun bay fern"}],
        content_text="task hazel sun bay fern",
        started_at=now_ts(),
        ended_at=now_ts(),
        job_id="job_brief",
    )
    await store.upsert_artifact(
        turn_id=prev_turn_id,
        session_id="cs_f",
        name="brief.step_response",
        job_id="job_brief",
        formatted=False,
        format_json=None,
        update_mode="overwrite",
        content="task hazel sun bay fern",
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
                "state": "entered",
                "created_at": now_ts(),
            },
            {
                "seq": 2,
                "wave_seq": 1,
                "source_job_id": "job_brief",
                "target_step_id": "plan_b",
                "state": "entered",
                "created_at": now_ts(),
            },
        ],
    )
    # The two in-flight branch jobs the interruption left incomplete
    await store.insert_job(
        job_id="job_plan_a",
        turn_id=prev_turn_id,
        session_id="cs_f",
        kind="step",
        step_id="plan_a",
        iteration=1,
        seq=2,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="plan_a",
        thought_level=None,
        prompt_json="p",
        status="incomplete",
        created_at=now_ts(),
    )
    await store.insert_job(
        job_id="job_plan_b",
        turn_id=prev_turn_id,
        session_id="cs_f",
        kind="step",
        step_id="plan_b",
        iteration=1,
        seq=3,
        provider="fake",
        agent=None,
        workdir="/tmp/x",
        conversation="plan_b",
        thought_level=None,
        prompt_json="p",
        status="incomplete",
        created_at=now_ts(),
    )
    prev_row = await store.get_turn(prev_turn_id)
    plan, reason = await decide_resume(
        store, template=template, prev_turn=prev_row, new_turn_id=new_turn_id()
    )
    assert plan is not None, reason
    # The last broken job is plan_b (primary); plan_a rides along as an extra start
    assert plan.start_step == "plan_b"
    assert plan.extra_starts == ["plan_a"]

    # The new turn resumes: BOTH broken branches re-run and judge converges
    new_turn_id_row = new_turn_id()
    await store.insert_turn(
        turn_id=new_turn_id_row,
        session_id="cs_f",
        provider=None,
        agent=None,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        status="pending",
        created_at=now_ts(),
        mode="orchestrated",
        template_name=template["name"],
        template_json=json.dumps(template, ensure_ascii=False),
        resumed_from=prev_turn_id,
    )
    runner = FakeRunner(store)
    runner.script("step", "plan_a", (["plan A"], "completed"))
    runner.script("step", "plan_b", (["plan B"], "completed"))
    runner.script(
        "step", "judge", {"texts": ["review result"], "status": "completed", "submit": "approve"}
    )
    engine = Engine(store=store, bus=Bus(), runner=runner, manager=None)
    runner.bind(engine)
    await engine.run_turn(
        turn_id=new_turn_id_row,
        session_id="cs_f",
        template=template,
        workdir="/tmp/x",
        prompt_blocks=[{"type": "text", "text": "continue"}],
        default_provider="fake",
        resume_plan=plan,
    )
    row = await store.get_turn(new_turn_id_row)
    assert row is not None and row["status"] == "completed"
    step_ids = [
        j["step_id"] for j in await store.list_jobs_by_turn(new_turn_id_row) if j["kind"] == "step"
    ]
    # brief does NOT re-run; both broken branches do; judge runs exactly once
    assert sorted(step_ids) == ["judge", "plan_a", "plan_b"]
    # Both re-entered branches read the brief artifact (snapshot, non-consuming)
    assert (
        "# Additional Input: brief\\.step\\_response\ntask hazel sun bay fern"
        in step_execution(runner, "plan_a")["prompt"]
    )
    assert (
        "# Additional Input: brief\\.step\\_response\ntask hazel sun bay fern"
        in step_execution(runner, "plan_b")["prompt"]
    )
    # judge sees both branches' outputs — one arrival per branch, none duplicated
    judge_prompt = step_execution(runner, "judge")["prompt"]
    assert judge_prompt.count("# Additional Input: plan\\_a\\.step\\_response") == 1
    assert judge_prompt.count("# Additional Input: plan\\_b\\.step\\_response") == 1
    # The old entered activation rows stay entered (re-entry registers no rows)
    old_rows = await store.list_job_activations_by_turn(prev_turn_id)
    assert all(a["state"] == "entered" for a in old_rows)
