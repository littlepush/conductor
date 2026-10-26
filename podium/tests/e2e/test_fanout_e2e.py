"""T2 分流端到端测试（设计文档 §4.2.6 / §4.2.7 / §8.3 验证项 16）。

真实 baton 进程 + WS 版受控 baton 全链路：
- §4.2.6 竞争模式（to 列表固定分流）：brief → [plan_a, plan_b] → judge 汇聚
  （双来源第二段）→ 择优收尾；
- §4.2.7 标签路由（contains + continue，数据决定子集）：三种 tags 形态各跑
  一次（双命中 / 单命中 / 空清单落 otherwise）+ always 归档变体；
- four-party 审查场景改写为 fan-out 表达：archer 规划 → [faker_review,
  dalaran_review] → clara 仲裁。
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
    """step job 的 prompt_json 为下发块列表（W3 起）：全部文本块拼接后断言。"""
    blocks = json.loads(row["prompt_json"])
    return "\n".join(str(b.get("text", "")) for b in blocks if b.get("type") == "text")


# ---- §4.2.6 竞争模式 ----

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
            "artifact": {"name": "proposal_a"},
        },
        "plan_b": {
            "provider": "fake",
            "config": "大胆方案",
            "artifact": {"name": "proposal_b"},
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["proposal_a", "proposal_b"],
            "config": "评审并择优",
            "output": {"type": "marker", "name": "verdict", "pattern": "已选定|全部不合格"},
            "artifact": {"name": "chosen"},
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
    """竞争模式全流程：固定分流 → 串行执行两分支 → judge 双来源汇聚 → 择优。"""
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
        # final_response = judge 的产物（择优结论）
        assert detail["response"] == "评审：已选定方案 A\nVERDICT: 已选定"
        # 串行执行序 = 激活顺序（to 列表声明顺序：plan_a 先于 plan_b）
        jobs = await get_jobs(pod, session_id, turn_id)
        assert [(j["step_id"], j["iteration"]) for j in jobs] == [
            ("brief", 1),
            ("plan_a", 1),
            ("plan_b", 1),
            ("judge", 1),
        ]
        # 产物：两个候选方案 + 择优结论
        status, arts = await http_json(
            "GET", f"{pod.base_url}/api/sessions/{session_id}/turns/{turn_id}/artifacts"
        )
        by_name = {a["name"]: a for a in arts["items"]}
        assert by_name["proposal_a"]["content"] == "方案 A 全文"
        assert by_name["proposal_b"]["content"] == "方案 B 全文"
        # 激活登记：分流轮（wave 1）两目标 + judge 两次到达（每次一行）
        rows = await pod.store.list_job_activations_by_turn(turn_id)
        assert [(r["target_step_id"], r["wave_seq"], r["state"]) for r in rows] == [
            ("plan_a", 1, "entered"),
            ("plan_b", 1, "entered"),
            ("judge", 1, "entered"),
            ("judge", 1, "entered"),
        ]
        # judge 的 prompt（store 直查）：双来源第二段「上游步骤输出」
        judge_row = await pod.store.get_job(jobs[3]["job_id"])
        judge_prompt = job_prompt_text(judge_row)
        assert "# 上游步骤输出" in judge_prompt
        assert "## plan_a\n方案 A 全文" in judge_prompt
        assert "## plan_b\n方案 B 全文" in judge_prompt


# ---- §4.2.7 标签路由 ----


def tag_dispatch_template(always_variant: bool = False) -> dict:
    steps = {
        "analyze": {
            "provider": "fake",
            "config": "分析诉求并列出标签",
            "output": {"type": "json", "name": "result", "fields": ["summary", "tags[]"]},
        },
        "risk_check": {"provider": "fake", "config": "风险排查"},
        "compliance_review": {"provider": "fake", "config": "合规审查"},
        "summarize": {
            "provider": "fake",
            "config": "汇总输出最终建议",
            "artifact": {"name": "final"},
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
        # prompt 不进 API 帧（体积大），store 直查
        prompts = {
            job["step_id"]: job_prompt_text(await pod.store.get_job(job["job_id"])) for job in jobs
        }
        return detail, jobs, prompts


@pytest.mark.asyncio
async def test_tag_dispatch_both_tags(podium_config, tmp_path) -> None:
    """tags = [风险, 合规]：两条 contains 规则命中（continue），双分支一轮。"""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=["风险", "合规"])
    assert detail["status"] == "completed", detail
    assert detail["response"] == "最终处理建议"
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("compliance_review", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "# 上游步骤输出" in summarize_prompt
    assert "## risk_check\n风险报告" in summarize_prompt
    assert "## compliance_review\n合规结论" in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_single_tag(podium_config, tmp_path) -> None:
    """tags = [风险]：只激活 risk_check，summarize 单来源现状格式。"""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=["风险"])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [
        ("analyze", 1),
        ("risk_check", 1),
        ("summarize", 1),
    ]
    summarize_prompt = prompts["summarize"]
    assert "# 上一步骤输出\n风险报告" in summarize_prompt
    assert "上游步骤输出" not in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_empty_tags_otherwise(podium_config, tmp_path) -> None:
    """tags = []：无 contains 命中 → otherwise → summarize（第二段为 analyze）。"""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[])
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [("analyze", 1), ("summarize", 1)]
    summarize_prompt = prompts["summarize"]
    assert "分析完成" in summarize_prompt


@pytest.mark.asyncio
async def test_tag_dispatch_always_variant(podium_config, tmp_path) -> None:
    """always 归档变体：tags = [] 也必执行 archive 分支（无条件必执行分支）。"""
    detail, jobs, prompts = await run_tag_dispatch(podium_config, tmp_path, tags=[], always=True)
    assert detail["status"] == "completed", detail
    assert [(j["step_id"], j["iteration"]) for j in jobs] == [
        ("analyze", 1),
        ("archive", 1),
        ("summarize", 1),
    ]


# ---- four-party 改写为 fan-out 表达 ----


FOUR_PARTY_FANOUT = {
    "name": "four-party-fanout",
    "entry": "archer",
    "deliverables": ["verdict_report"],
    "final_response": {"artifact": "verdict_report"},
    "steps": {
        "archer": {
            "provider": "fake",
            "config": "请依据讨论纪要产出规划方案",
            "artifact": {"name": "plan"},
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
            "config": "「上游步骤输出」是两方审查意见，请仲裁并输出最终结论。",
            "artifact": {"name": "verdict_report"},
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
    """four-party 审查场景的 fan-out 改写：规划 → 双审查分流 → 仲裁汇聚。"""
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
        assert "## faker_review\n可行性意见" in clara_prompt
        assert "## dalaran_review\n严谨性意见" in clara_prompt


# ---- T3 并行（§8.4 项 1 / 2 / 10：真并发时间区间重叠） ----

COMPETE_PARALLEL = {
    "name": "compete-parallel",
    "entry": "brief",
    "max_parallel": 4,
    "deliverables": ["proposal_a", "proposal_b", "chosen"],
    "final_response": {"artifact": "chosen"},
    "steps": {
        # mode=parallel：brief 的分流轮内两分支同时在途（真实 baton 进程）
        "brief": {"provider": "fake", "config": "请整理任务书", "mode": "parallel"},
        "plan_a": {
            "provider": "fake",
            "config": "稳妥方案",
            "artifact": {"name": "proposal_a"},
        },
        "plan_b": {
            "provider": "fake",
            "config": "大胆方案",
            "artifact": {"name": "proposal_b"},
        },
        "judge": {
            "provider": "fake",
            "extra_inputs": ["proposal_a", "proposal_b"],
            "config": "评审并择优",
            "output": {"type": "marker", "name": "verdict", "pattern": "已选定|全部不合格"},
            "artifact": {"name": "chosen"},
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
    """并行版竞争模式（真实 baton 进程，§8.4 项 1 / 2）：两分支同时在途
    （started_at / finished_at 时间区间重叠）；多来源小节顺序非确定（预期
    行为，只断言两个来源都渲染，不作顺序断言——项 10）。"""
    script_dir = tmp_path / "parallel-scripts"
    write_scripts(
        script_dir,
        {
            "brief": [{"texts": ["任务书全文"], "usage": {"total_tokens": 5}}],
            # 两分支各睡 0.6 秒：真实进程的执行区间必然重叠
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
        by_step = {j["step_id"]: j for j in jobs}
        a_start = by_step["plan_a"]["started_at"]
        a_finish = by_step["plan_a"]["finished_at"]
        b_start = by_step["plan_b"]["started_at"]
        b_finish = by_step["plan_b"]["finished_at"]
        assert a_start < b_finish and b_start < a_finish  # 时间区间重叠 = 真并发
        # judge 双来源都渲染（并行下小节顺序 = 完成评估顺序，非确定）
        judge_row = await pod.store.get_job(by_step["judge"]["job_id"])
        judge_prompt = job_prompt_text(judge_row)
        assert "## plan_a\n方案 A 全文" in judge_prompt
        assert "## plan_b\n方案 B 全文" in judge_prompt
