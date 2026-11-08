"""T2 fan-out end-to-end tests (design doc §4.2.6 / §4.2.7 / §8.3 verification item 16).

The real baton process + the WS-controlled baton full chain:
- §4.2.6 competition mode (fixed fan-out via to lists): brief -> [plan_a, plan_b] -> judge convergence
  (the two-source second section) -> best-pick wrap-up;
- §4.2.7 tag routing (contains + continue, the data decides the subset): each of the three tag shapes runs once
  (double hit / single hit / empty list falling to otherwise) + the always-archive variant;
- the four-party review scenario rewritten as a fan-out expression: archer plans -> [faker_review,
  dalaran_review] -> clara arbitrates.
"""

from __future__ import annotations

import json

import pytest

from conftest import make_session, running_podium

from .test_orchestration_e2e import (
    get_jobs,
    http_json,
    orch_config,
    publish,
    wait_turn_terminal,
    write_scripts,
)


def job_prompt_text(row: dict) -> str:
    """A step job's prompt_json is the list of delivered blocks (since W3): all text blocks are concatenated for the assertion.
    A formatter job's prompt_json is the plain prompt text (the output-submit model) — returned as-is."""
    try:
        blocks = json.loads(row["prompt_json"])
    except json.JSONDecodeError:
        return row["prompt_json"]
    return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")


# ---- §4.2.6 competition mode ----

COMPETE = {
    "name": "compete-serial",
    "entry": "brief",
    "deliverables": ["proposal_a", "proposal_b", "chosen"],
    "final_response": {"artifact": "chosen"},
    "steps": {
        "brief": {"provider": "fake", "config": "请整理任务书"},
        "plan_a": {
            "provider": "fake",
            "config": "稳妥方案",
            "outputs": [{"name": "proposal_a", "format": "origin"}],
        },
        "plan_b": {
            "provider": "fake",
            "config": "大胆方案",
            "outputs": [{"name": "proposal_b", "format": "origin"}],
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["proposal_a", "proposal_b"],
            "config": "评审并择优",
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["已选定", "全部不合格"]}},
                {"name": "chosen", "format": "origin"},
            ],
        },
        "manual_review": {"provider": "fake", "config": "人工处理汇总"},
    },
    "transitions": [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        {"from": "judge", "when": {"output.verdict": "已选定"}, "to": None},
        {"from": "judge", "when": "otherwise", "to": "manual_review"},
        {
            "from": "manual_review",
            "when": {"status": "completed"},
            "to": "failed",
            "message": "候选方案全部不合格，转入人工处理",
        },
    ],
}


@pytest.mark.asyncio
async def test_compete_fanout_e2e(podium_config, tmp_path) -> None:
    """The competition-mode full flow: fixed fan-out -> the two branches execute serially -> judge converges with two sources -> best pick."""
    script_dir = tmp_path / "compete-scripts"
    write_scripts(
        script_dir,
        {
            "brief": [{"texts": ["任务书全文"], "usage": {"total_tokens": 5}}],
            "plan_a": [{"texts": ["方案 A 全文"], "usage": {"total_tokens": 7}}],
            "plan_b": [{"texts": ["方案 B 全文"], "usage": {"total_tokens": 6}}],
            "judge": [
                {"texts": ["评审：已选定方案 A\nVERDICT: 已选定"], "usage": {"total_tokens": 9}}
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await http_json("POST", f"{pod.base_url}/api/templates", json=COMPETE)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "compete-serial")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        # final_response = judge's artifact (the best-pick conclusion)
        assert detail["response"] == "评审：已选定方案 A\nVERDICT: 已选定"
        # The serial execution order = the activation order (the to-list declaration order: plan_a before plan_b)
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
            ("brief", 1),
            ("plan_a", 1),
            ("plan_b", 1),
            ("judge", 1),
        ]
        # The artifacts: two candidate plans + the best-pick conclusion
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {a["name"]: a for a in arts["items"]}
        assert by_name["proposal_a"]["content"] == "方案 A 全文"
        assert by_name["proposal_b"]["content"] == "方案 B 全文"
        # The activation registry: the two targets of the fan-out wave (wave 1) + judge's two arrivals (one row each)
        rows = await pod.store.list_job_activations_by_turn(turn_id)
        assert [(r["target_step_id"], r["wave_seq"], r["state"]) for r in rows] == [
            ("plan_a", 1, "entered"),
            ("plan_b", 1, "entered"),
            ("judge", 1, "entered"),
            ("judge", 1, "entered"),
        ]
        # judge's prompt (queried directly from the store): the 输入信息 section with both declared keys
        judge_row = await pod.store.get_job(
            [j for j in jobs if j["kind"] == "step" and j["step_id"] == "judge"][0]["job_id"]
        )
        judge_prompt = job_prompt_text(judge_row)
        assert "# 输入信息" in judge_prompt
        assert "## proposal_a\n方案 A 全文" in judge_prompt
        assert "## proposal_b\n方案 B 全文" in judge_prompt


# ---- §4.2.7 tag routing ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "分析诉求并列出标签",
            "outputs": [
                {"name": "result", "format": {"type": "object", "fields": ["summary", "tags[]"]}}
            ],
        },
        "risk_check": {
            "provider": "fake",
            "config": "风险排查",
            "outputs": [{"name": "risk-out", "format": "origin"}],
        },
        "compliance_review": {
            "provider": "fake",
            "config": "合规审查",
            "outputs": [{"name": "comp-out", "format": "origin"}],
        },
        "summarize": {
            "provider": "fake",
            "config": "汇总输出最终建议",
            "extra_inputs": ["analyze.response", "risk-out", "comp-out"],
            "outputs": [{"name": "final", "format": "origin"}],
        },
    }
    transitions = [
        {
            "from": "analyze",
            "when": {"output.tags": {"contains": "风险"}},
            "continue": True,
            "to": "risk_check",
        },
        {
            "from": "analyze",
            "when": {"output.tags": {"contains": "合规"}},
            "continue": True,
            "to": "compliance_review",
        },
        {"from": "analyze", "when": "otherwise", "to": "summarize"},
        {"from": "risk_check", "when": {"status": "completed"}, "to": "summarize"},
        {"from": "compliance_review", "when": {"status": "completed"}, "to": "summarize"},
    ]
    if always_variant:
        steps["archive"] = {"provider": "fake", "config": "归档分析结论"}
        transitions = [
            {"from": "analyze", "when": "always", "continue": True, "to": "archive"},
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "风险"}},
                "continue": True,
                "to": "risk_check",
            },
            {
                "from": "analyze",
                "when": {"output.tags": {"contains": "合规"}},
                "continue": True,
                "to": "compliance_review",
            },
            {"from": "archive", "when": {"status": "completed"}, "to": "summarize"},
        ] + transitions[3:]
    name = "tag-dispatch" + ("-always" if always_variant else "")
    return {
        "name": name,
        "entry": "analyze",
        "final_response": {"artifact": "final"},
        "steps": steps,
        "transitions": transitions,
    }


def analyze_reply(tags: list[str]) -> list[str]:
    payload = json.dumps({"summary": "分析结论", "tags": tags}, ensure_ascii=False)
    return [f"分析完成\n```json\n{payload}\n```"]


async def run_tag_dispatch(podium_config, tmp_path, *, tags: list[str], always: bool = False):
    template = tag_dispatch_template(always_variant=always)
    script_dir = tmp_path / f"tag-scripts-{len(tags)}-{always}"
    scripts = {"analyze": [{"texts": analyze_reply(tags), "usage": {"total_tokens": 8}}]}
    if always:
        scripts["archive"] = [{"texts": ["已归档"], "usage": {"total_tokens": 2}}]
    if "风险" in tags:
        scripts["risk_check"] = [{"texts": ["风险报告"], "usage": {"total_tokens": 4}}]
    if "合规" in tags:
        scripts["compliance_review"] = [{"texts": ["合规结论"], "usage": {"total_tokens": 3}}]
    scripts["summarize"] = [{"texts": ["最终处理建议"], "usage": {"total_tokens": 2}}]
    write_scripts(script_dir, scripts)
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await http_json("POST", f"{pod.base_url}/api/templates", json=template)
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, template["name"])
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        jobs = await get_jobs(pod, session_id, turn_id)
        # The prompt does not enter an API frame (too large); query the store directly
        prompts = {
            job["step_id"]: job_prompt_text(await pod.store.get_job(job["job_id"])) for job in jobs
        }
        return detail, jobs, prompts


@pytest.mark.asyncio
async def test_tag_dispatch_both_tags(podium_config, tmp_path) -> None:
    """tags = [风险, 合规]: the two contains rules hit (continue), both branches in one wave."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=["风险", "合规"])
    assert detail["status"] == "completed", detail
    assert detail["response"] == "最终处理建议"
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("compliance_review", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "# 输入信息" in summarize_prompt
    assert "## risk-out\n风险报告" in summarize_prompt
    assert "## comp-out\n合规结论" in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_single_tag(podium_config, tmp_path) -> None:
    """tags = [风险]: only risk_check is activated, and summarize takes the single-source current format."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=["风险"])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "## risk-out\n风险报告" in summarize_prompt
    assert "comp-out" not in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_empty_tags_otherwise(podium_config, tmp_path) -> None:
    """tags = []: no contains hit -> otherwise -> summarize (the second section is analyze)."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "分析完成" in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_always_variant(podium_config, tmp_path) -> None:
    """The always-archive variant: even with tags = [] the archive branch must execute (an unconditional must-run branch)."""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[], always=True)
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs if j["kind"] == "step"] == [
        ("analyze", 1),
        ("archive", 1),
        ("summarize", 1),
    ]


# ---- The four-party scenario rewritten as a fan-out expression ----


FOUR_PARTY_FANOUT = {
    "name": "four-party-fanout",
    "entry": "archer",
    "deliverables": ["verdict_report"],
    "final_response": {"artifact": "verdict_report"},
    "steps": {
        "archer": {
            "provider": "fake",
            "config": "请依据讨论纪要产出规划方案",
            "outputs": [{"name": "plan", "format": "origin"}],
        },
        "faker_review": {
            "provider": "fake",
            "extra_inputs": ["plan"],
            "config": "请从可行性角度审查方案",
        },
        "dalaran_review": {
            "provider": "fake",
            "extra_inputs": ["plan"],
            "config": "请从严谨性角度审查方案",
        },
        "clara": {
            "provider": "fake",
            "extra_inputs": ["faker_review.response", "dalaran_review.response"],
            "config": "「输入信息」是两方审查意见，请仲裁并输出最终结论。",
            "outputs": [{"name": "verdict_report", "format": "origin"}],
        },
    },
    "transitions": [
        {
            "from": "archer",
            "when": {"status": "completed"},
            "to": ["faker_review", "dalaran_review"],
        },
        {"from": "faker_review", "when": {"status": "completed"}, "to": "clara"},
        {"from": "dalaran_review", "when": {"status": "completed"}, "to": "clara"},
        {"from": "clara", "when": {"status": "completed"}, "to": None},
    ],
}


@pytest.mark.asyncio
async def test_four_party_fanout_rewrite(podium_config, tmp_path) -> None:
    """The fan-out rewrite of the four-party review scenario: planning -> dual-review fan-out -> arbitration convergence."""
    script_dir = tmp_path / "four-party-scripts"
    write_scripts(
        script_dir,
        {
            "archer": [{"texts": ["规划方案全文"], "usage": {"total_tokens": 6}}],
            "faker_review": [{"texts": ["可行性意见"], "usage": {"total_tokens": 4}}],
            "dalaran_review": [{"texts": ["严谨性意见"], "usage": {"total_tokens": 5}}],
            "clara": [{"texts": ["仲裁结论"], "usage": {"total_tokens": 7}}],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await http_json(
            "POST", f"{pod.base_url}/api/templates", json=FOUR_PARTY_FANOUT
        )
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "four-party-fanout")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        assert detail["response"] == "仲裁结论"
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [j["step_id"] for j in jobs] == [
            "archer",
            "faker_review",
            "dalaran_review",
            "clara",
        ]
        clara_row = await pod.store.get_job(jobs[3]["job_id"])
        clara_prompt = job_prompt_text(clara_row)
        assert "## faker_review.response\n可行性意见" in clara_prompt
        assert "## dalaran_review.response\n严谨性意见" in clara_prompt


# ---- T3 parallelism (§8.4 items 1 / 2 / 10: overlapping true-concurrency intervals) ----

COMPETE_PARALLEL = {
    "name": "compete-parallel",
    "entry": "brief",
    "max_parallel": 4,
    "deliverables": ["proposal_a", "proposal_b", "chosen"],
    "final_response": {"artifact": "chosen"},
    "steps": {
        # mode=parallel: both branches of brief's fan-out wave are in flight at the same time (real baton processes)
        "brief": {"provider": "fake", "config": "请整理任务书", "mode": "parallel"},
        "plan_a": {
            "provider": "fake",
            "config": "稳妥方案",
            "outputs": [{"name": "proposal_a", "format": "origin"}],
        },
        "plan_b": {
            "provider": "fake",
            "config": "大胆方案",
            "outputs": [{"name": "proposal_b", "format": "origin"}],
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["proposal_a", "proposal_b"],
            "config": "评审并择优",
            "outputs": [
                {"name": "verdict", "format": {"type": "enum", "values": ["已选定", "全部不合格"]}},
                {"name": "chosen", "format": "origin"},
            ],
        },
    },
    "transitions": [
        {"from": "brief", "when": {"status": "completed"}, "to": ["plan_a", "plan_b"]},
        {"from": "plan_a", "when": {"status": "completed"}, "to": "judge"},
        {"from": "plan_b", "when": {"status": "completed"}, "to": "judge"},
        {"from": "judge", "when": {"output.verdict": "已选定"}, "to": None},
    ],
}


@pytest.mark.asyncio
async def test_compete_parallel_branches_overlap(podium_config, tmp_path) -> None:
    """The parallel version of competition mode (real baton processes, §8.4 items 1 / 2): both branches are in flight
    at the same time (the started_at / finished_at intervals overlap); the multi-source subsection order is
    nondeterministic (expected behavior — only assert that both sources are rendered, with no order assertion —
    item 10)."""
    script_dir = tmp_path / "parallel-scripts"
    write_scripts(
        script_dir,
        {
            "brief": [{"texts": ["任务书全文"], "usage": {"total_tokens": 5}}],
            # Each branch sleeps 0.6 seconds: the real processes' execution intervals must overlap
            "plan_a": [{"texts": ["方案 A 全文"], "sleep": 0.6, "usage": {"total_tokens": 7}}],
            "plan_b": [{"texts": ["方案 B 全文"], "sleep": 0.6, "usage": {"total_tokens": 6}}],
            "judge": [
                {"texts": ["评审：已选定方案 A\nVERDICT: 已选定"], "usage": {"total_tokens": 9}}
            ],
        },
    )
    podium_config = orch_config(podium_config)
    async with running_podium(podium_config, spawn_env={"ORCH_SCRIPT_DIR": str(script_dir)}) as pod:
        status, created = await http_json(
            "POST", f"{pod.base_url}/api/templates", json=COMPETE_PARALLEL
        )
        assert status == 201, created
        session_id = await make_session(pod.store, default_provider="fake")
        turn_id = await publish(pod, session_id, tmp_path, "compete-parallel")
        detail = await wait_turn_terminal(pod, session_id, turn_id)
        assert detail["status"] == "completed", detail
        assert detail["response"] == "评审：已选定方案 A\nVERDICT: 已选定"
        jobs = await get_jobs(pod, session_id, turn_id)
        by_step = {j["step_id"]: j for j in jobs if j["kind"] == "step"}
        a_start = by_step["plan_a"]["started_at"]
        a_finish = by_step["plan_a"]["finished_at"]
        b_start = by_step["plan_b"]["started_at"]
        b_finish = by_step["plan_b"]["finished_at"]
        assert a_start < b_finish and b_start < a_finish  # overlapping intervals = true concurrency
        # judge renders both sources (under parallelism the subsection order = the completion-evaluation order, nondeterministic)
        judge_row = await pod.store.get_job(by_step["judge"]["job_id"])
        judge_prompt = job_prompt_text(judge_row)
        assert "## proposal_a\n方案 A 全文" in judge_prompt
        assert "## proposal_b\n方案 B 全文" in judge_prompt
